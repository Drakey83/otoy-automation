"""What does the dashboard cost once a BIG run has finished? Measured, not guessed.

The run of 30 August queued 165 models, finished 89/76, and the dashboard's renderer then died
with "Error code: Out of Memory" — a completed run that could not be looked at, after 19,770
credits of work. The crash is not idle drift: memory sat flat for minutes beforehand. It is what
the screen holds once every card has a RESULT to show.

So this reproduces exactly that — the real finished run log, every one of its models queued — and
reports where the weight is: elements, media elements, decoded pixels, and the JS heap. Nothing
here asserts; it prints. The budget goes in whichever check the numbers justify.

Runs on its own port against copies in tests/_tmp, so the installed app can stay open.
"""
import asyncio
import json
import os
import shutil
import sys
import threading
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import environment_config as env_cfg   # noqa: E402
import server                          # noqa: E402
import server_state                    # noqa: E402

PORT = int(os.environ.get("AUDIT_PORT", "8803"))
INSTALL = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation")

# The real finished run, if this machine has one — that is the whole point. Falls back to
# whatever is beside the source, so the script still runs on a machine that has never run.
SRC_LOG = next((p for p in (os.path.join(INSTALL, "run_log.json"),
                            os.path.join(BASE, "run_log.json")) if os.path.exists(p)), None)
SRC_CAT = next((p for p in (os.path.join(INSTALL, "models_discovered_dev.json"),
                            env_cfg.models_file_path()) if os.path.exists(p)), None)

LOG = os.path.join(SCRATCH, "run_log_audit.json")
CATALOG = os.path.join(SCRATCH, "models_bigrun.json")
PREFS = os.path.join(SCRATCH, "ui_prefs_bigrun.json")

log = json.load(open(SRC_LOG, encoding="utf-8")) if SRC_LOG else {"results": {}}
results = log.get("results") or {}
ran = [n for n in (log.get("model_list") or list(results))]
json.dump(log, open(LOG, "w", encoding="utf-8"))

data = json.load(open(SRC_CAT, encoding="utf-8"))
models = [m for m in data.get("models", []) if not m.get("hidden")]
want = set(ran)
for m in models:
    m["active"] = m.get("name") in want
data["models"] = models
json.dump(data, open(CATALOG, "w", encoding="utf-8"))

prefs = json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8"))
prefs["animationsEnabled"] = True
json.dump(prefs, open(PREFS, "w", encoding="utf-8"))

env_cfg.models_file_path = lambda *a, **k: CATALOG
server_state._UI_PREFS = PREFS
for attr in ("RUN_LOG", "RUN_LOG_FILE", "_RUN_LOG"):
    if hasattr(server_state, attr):
        setattr(server_state, attr, LOG)
server.PORT = PORT

WEIGH = """() => {
  const all = [...document.querySelectorAll('*')]
  const vids = [...document.querySelectorAll('video')]
  const imgs = [...document.querySelectorAll('img')]
  // Decoded pixels are what a picture actually costs in memory — four bytes each — and it is
  // the RENDERED size that is small, not the file the browser decoded.
  const px = imgs.reduce((n, i) => n + (i.naturalWidth || 0) * (i.naturalHeight || 0), 0)
  const mem = performance.memory || {}
  return {
    elements: all.length,
    cards: document.querySelectorAll('[data-name]').length,
    videos: vids.length,
    videoSrcs: vids.filter(v => v.currentSrc).length,
    images: imgs.length,
    imagesLoaded: imgs.filter(i => i.naturalWidth > 0).length,
    decodedMB: +(px * 4 / 1048576).toFixed(1),
    heapMB: mem.usedJSHeapSize ? +(mem.usedJSHeapSize / 1048576).toFixed(1) : null,
    heapLimitMB: mem.jsHeapSizeLimit ? +(mem.jsHeapSizeLimit / 1048576).toFixed(0) : null,
    // The heaviest pictures, by what they cost DECODED, with where they came from.
    heaviest: imgs.filter(i => i.naturalWidth)
      .map(i => ({ mb: +(i.naturalWidth * i.naturalHeight * 4 / 1048576).toFixed(1),
                   px: i.naturalWidth + 'x' + i.naturalHeight,
                   shown: Math.round(i.clientWidth) + 'x' + Math.round(i.clientHeight),
                   src: (i.currentSrc || '').replace(/^https?:\/\//, '').slice(0, 54) }))
      .sort((a, b) => b.mb - a.mb).slice(0, 6),
  }
}"""


async def dismiss(pg):
    for _ in range(5):
        if await pg.locator("div.fixed.inset-0").count() == 0:
            break
        await pg.evaluate("""() => {
            const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
            if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
        }""")
        await pg.wait_for_timeout(500)


async def run():
    from playwright.async_api import async_playwright
    done = sum(1 for v in results.values() if v.get("status") in ("success", "failed"))
    print(f"  reproducing: {len(want)} models queued, {done} of them with a finished result")
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1720, "height": 1384})
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.wait_for_timeout(3500)
        await dismiss(pg)
        await pg.wait_for_timeout(2500)

        first = await pg.evaluate(WEIGH)
        print("\n  ON ARRIVAL")
        for k, v in first.items():
            if k == "heaviest":
                print("    heaviest pictures (decoded cost, natural size, drawn size, source):")
                for h in v:
                    print(f"      {h['mb']:6} MB  {h['px']:>11}  drawn {h['shown']:>9}  {h['src']}")
                continue
            print(f"    {k:14} {v}")

        # Scrolling is what the person does next, and it is what mounts every remaining card.
        scroller = """() => {
            const s = [...document.querySelectorAll('*')].find(e =>
                e.scrollHeight > e.clientHeight + 200 && getComputedStyle(e).overflowY !== 'visible')
            return !!s
        }"""
        if await pg.evaluate(scroller):
            for frac in (0.25, 0.5, 0.75, 1.0):
                await pg.evaluate("""(p) => {
                    const s = [...document.querySelectorAll('*')].find(e =>
                        e.scrollHeight > e.clientHeight + 200 && getComputedStyle(e).overflowY !== 'visible')
                    if (s) s.scrollTop = (s.scrollHeight - s.clientHeight) * p
                }""", frac)
                await pg.wait_for_timeout(1800)
            after = await pg.evaluate(WEIGH)
            print("\n  AFTER SCROLLING THE WHOLE GRID")
            for k, v in after.items():
                arrow = ""
                if isinstance(v, (int, float)) and isinstance(first.get(k), (int, float)):
                    d = v - first[k]
                    arrow = f"   ({'+' if d >= 0 else ''}{round(d, 1)})"
                print(f"    {k:14} {v}{arrow}")
        await b.close()


srv = threading.Thread(target=server.run, daemon=True)
srv.start()
time.sleep(3)
try:
    asyncio.run(run())
finally:
    for f in (LOG, CATALOG, PREFS):
        try:
            os.remove(f)
        except OSError:
            pass
    shutil.rmtree(os.path.join(SCRATCH, "__pycache__"), ignore_errors=True)
