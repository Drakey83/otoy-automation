"""How much does the app cost while nobody is touching it?

Two loops re-measure layout every 400ms forever (hairline snapping, sidebar density). Before
changing anything, find out whether they actually cost enough to matter — optimising on
suspicion is how look-changes get made for no benefit.
"""
import asyncio, json, os, sys, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import environment_config as env_cfg
import server
# The redirectable paths live in server_state, which is the ONLY place holding them:
# more than one module reads each, so rebinding one module's copy leaves the others
# pointed at the real files.
import server_state

PORT = 8805
PREFS = os.path.join(SCRATCH, "ui_prefs_idle.json")
CATALOG = os.path.join(SCRATCH, "models_idle.json")
prefs = json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8"))
prefs["animationsEnabled"] = True
json.dump(prefs, open(PREFS, "w", encoding="utf-8"))
data = json.load(open(env_cfg.models_file_path(), encoding="utf-8"))
models = [m for m in data.get("models", []) if not m.get("hidden")]
for i, m in enumerate(models):
    m["active"] = i < 70
data["models"] = models
json.dump(data, open(CATALOG, "w", encoding="utf-8"))
env_cfg.models_file_path = lambda *a, **k: CATALOG
server_state._UI_PREFS = PREFS
server.PORT = PORT

# Watch the main thread for long tasks over a quiet period.
IDLE = """(seconds) => new Promise(resolve => {
  const long = []
  const po = new PerformanceObserver(list => {
    for (const e of list.getEntries()) long.push(+e.duration.toFixed(1))
  })
  try { po.observe({entryTypes: ['longtask']}) } catch (e) {}
  // Also sample frame intervals, so a stall shows up even if it isn't a "long task".
  const gaps = []
  let last = performance.now()
  const tick = (now) => { gaps.push(now - last); last = now; if (!done) requestAnimationFrame(tick) }
  let done = false
  requestAnimationFrame(tick)
  setTimeout(() => {
    done = true
    try { po.disconnect() } catch (e) {}
    const s = gaps.slice(2).sort((a, b) => a - b)
    resolve({
      seconds,
      longTasks: long.length,
      longTaskTotal: +long.reduce((a, b) => a + b, 0).toFixed(1),
      worstLongTask: long.length ? Math.max(...long) : 0,
      frames: s.length,
      medianGap: +s[Math.floor(s.length / 2)].toFixed(1),
      lateFrames: s.filter(g => g > 32).length,
    })
  }, seconds * 1000)
})"""


async def dismiss(pg):
    for _ in range(5):
        if await pg.locator("div.fixed.inset-0").count() == 0:
            break
        await pg.evaluate("""() => {
            const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
            if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
        }""")
        await pg.wait_for_timeout(600)


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1600, "height": 1000})
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.wait_for_timeout(3000)
        await dismiss(pg)
        await pg.wait_for_timeout(2500)
        r = await pg.evaluate(IDLE, 8)
        print("  8 seconds of doing nothing:")
        print(f"    long tasks (>50ms):   {r['longTasks']}   totalling {r['longTaskTotal']}ms   "
              f"worst {r['worstLongTask']}ms")
        print(f"    frames:               {r['frames']}   median gap {r['medianGap']}ms   "
              f"late {r['lateFrames']}")
        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, CATALOG):
        if os.path.exists(f):
            os.remove(f)
