"""Measure SCROLLING the card grid, and A/B the things that could make it cheap.

The Rows drag was ATTEMPTED by fading the background glow while dragging — recorded here because index.css notes that change was visible and was rejected as a trade nobody wanted, but scrolling gets no
such treatment — the glow is live, so every glass card's blur is recomputed as content moves
under it. The user's point stands: moving a scroll wheel should not need high-end hardware.

Each candidate is injected as CSS and measured, so the verdict is evidence. The ones marked
INVISIBLE change nothing about how the app looks; the one marked LOOK is a real design
trade-off and needs a decision, not a unilateral change.
"""
import asyncio, json, os, sys, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import environment_config as env_cfg  # noqa: E402
import server  # noqa: E402
# The redirectable paths live in server_state, which is the ONLY place holding them:
# more than one module reads each, so rebinding one module's copy leaves the others
# pointed at the real files.
import server_state

PORT = 8797
CARDS = 70
PREFS = os.path.join(SCRATCH, "ui_prefs_scroll.json")
CATALOG = os.path.join(SCRATCH, "models_scroll.json")

prefs = json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8"))
prefs["animationsEnabled"] = True
json.dump(prefs, open(PREFS, "w", encoding="utf-8"))
data = json.load(open(env_cfg.models_file_path(), encoding="utf-8"))
models = [m for m in data.get("models", []) if not m.get("hidden")]
for i, m in enumerate(models):
    m["active"] = i < CARDS
data["models"] = models
json.dump(data, open(CATALOG, "w", encoding="utf-8"))
env_cfg.models_file_path = lambda *a, **k: CATALOG
server_state._UI_PREFS = PREFS
server.PORT = PORT

# Scrolls the tallest scrollable region up and down, recording real frame intervals.
SCROLL = """(steps) => new Promise(resolve => {
  const scrollers = [...document.querySelectorAll('*')].filter(el => {
    const cs = getComputedStyle(el)
    return el.scrollHeight > el.clientHeight + 40 && el.clientHeight > 200 &&
           (cs.overflowY === 'auto' || cs.overflowY === 'scroll')
  }).sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))
  const box = scrollers[0] || document.scrollingElement
  const span = Math.max(1, box.scrollHeight - box.clientHeight)
  const frames = []
  let last = performance.now(), i = 0
  function tick(now) {
    frames.push(now - last); last = now
    if (i < steps) {
      const t = i / steps
      box.scrollTop = span * (t < 0.5 ? t * 2 : 1 - (t - 0.5) * 2)
      i++
      requestAnimationFrame(tick)
    } else {
      const s = frames.slice(2).sort((a, b) => a - b)
      const pct = p => s[Math.min(s.length - 1, Math.floor(s.length * p))]
      resolve({frames: s.length, median: +pct(0.5).toFixed(1), p90: +pct(0.9).toFixed(1),
               late: s.filter(f => f > 32).length,
               blurred: [...document.querySelectorAll('*')].filter(
                   el => (getComputedStyle(el).backdropFilter || 'none') !== 'none').length})
    }
  }
  requestAnimationFrame(tick)
})"""

AURORA = 'body::before, body::after'
GLASS = '.bg-panel, [class*="backdrop-blur"]'
CANDIDATES = [
    ("as it is now", ""),
    ("REF animations off", None),
]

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

        first = True
        for label, css in CANDIDATES:
            await pg.evaluate("""(css) => {
                document.getElementById('__probe')?.remove()
                document.documentElement.removeAttribute('data-no-anim')
                if (css === null) { document.documentElement.setAttribute('data-no-anim','true'); return }
                if (css) { const s = document.createElement('style'); s.id = '__probe'
                           s.textContent = css; document.head.appendChild(s) }
            }""", css)
            await pg.wait_for_timeout(900)
            r = await pg.evaluate(SCROLL, 110)
            if first:
                print(f"  elements with their own blur: {r['blurred']}")
                first = False
            print(f"  {label:30} median {r['median']:5.1f}ms   p90 {r['p90']:6.1f}ms   "
                  f"late>32ms: {r['late']:3d}/{r['frames']}")
        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, CATALOG):
        if os.path.exists(f):
            os.remove(f)
