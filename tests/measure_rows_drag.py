"""Measure how smoothly the ROWS slider drags, with a queue as big as the user's.

Seeds an ISOLATED copy of the catalog with ~70 active models (the user has 67 cards, all
with thumbnails) so the cost is realistic, then drags the slider while recording every
frame interval the browser actually produced. Reports the frames that took too long — that
is what "choppy" is.

Touches no real data: its own catalog copy, its own prefs, its own port.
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

PORT = int(os.environ.get("ROWS_PORT", "8795"))
CARDS = int(os.environ.get("ROWS_CARDS", "70"))
PREFS = os.path.join(SCRATCH, "ui_prefs_rows.json")
CATALOG = os.path.join(SCRATCH, "models_rows.json")

prefs = json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8"))
prefs["animationsEnabled"] = True
json.dump(prefs, open(PREFS, "w", encoding="utf-8"))

src = env_cfg.models_file_path()
data = json.load(open(src, encoding="utf-8"))
models = [m for m in data.get("models", []) if not m.get("hidden")]
for i, m in enumerate(models):
    m["active"] = i < CARDS
data["models"] = models
json.dump(data, open(CATALOG, "w", encoding="utf-8"))
env_cfg.models_file_path = lambda *a, **k: CATALOG      # isolated catalog
server_state._UI_PREFS = PREFS
server.PORT = PORT

# Drags the slider across its range while recording real frame intervals.
DRAG = """(steps) => new Promise(resolve => {
  const el = document.querySelector('input[type=range][title*="run log"]')
  if (!el) { resolve({error: 'slider not found'}); return }
  const min = Number(el.min), max = Number(el.max)
  const frames = []
  let last = performance.now()
  let i = 0
  const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype, 'value').set
  el.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))
  // Did the app actually enter its quiet resizing state, and did the cards stop moving?
  window.__sawResizing = false; window.__floatsPaused = false
  const watch = () => {
    if (document.documentElement.getAttribute('data-resizing') === 'true') {
      window.__sawResizing = true
      const f = document.querySelector('.card-float')
      if (f && getComputedStyle(f).animationPlayState.includes('paused')) window.__floatsPaused = true
    }
  }
  function tick(now) {
    watch()
    frames.push(now - last)
    last = now
    if (i < steps) {
      // Sweep down then back up, the way a hand does.
      const t = i / steps
      const v = t < 0.5 ? min + (max - min) * (t * 2) : max - (max - min) * ((t - 0.5) * 2)
      setter.call(el, String(Math.round(v / 10) * 10))
      el.dispatchEvent(new Event('input', {bubbles: true}))
      el.dispatchEvent(new Event('change', {bubbles: true}))
      i++
      requestAnimationFrame(tick)
    } else {
      el.dispatchEvent(new PointerEvent('pointerup', {bubbles: true}))
      const sorted = frames.slice(1).sort((a, b) => a - b)
      const pct = p => sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * p))]
      resolve({
        resizingSeen: window.__sawResizing || false,
        floatsPaused: window.__floatsPaused || false,
        floating: document.querySelectorAll('.card-float').length,
        frames: sorted.length,
        cards: document.querySelectorAll('[data-queue-card], .animate-card-in, .card-float').length,
        median: +pct(0.5).toFixed(1),
        p90: +pct(0.9).toFixed(1),
        worst: +sorted[sorted.length - 1].toFixed(1),
        janky: sorted.filter(f => f > 32).length,          // missed 2+ frames at 60Hz
        badly: sorted.filter(f => f > 64).length,
      })
    }
  }
  requestAnimationFrame(tick)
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
        await pg.wait_for_timeout(2500)          # let entrances finish

        n = await pg.evaluate(
            "() => document.querySelectorAll('.sheen, .card-float').length")
        print(f"  cards on screen (approx): {n}")

        # Each candidate is injected as CSS and measured, so the verdict is evidence rather
        # than reasoning. "animations OFF" is the target to reach: that is the smooth case.
        CANDIDATES = [
            ("as it is now (112vw)", ""),
            ("half size, scale 2", 'body::before,body::after{width:56.0vw!important;height:56.0vw!important;transform:scale(2)!important}body::before{top:-21.0vw!important;left:-13.0vw!important}body::after{bottom:-23.0vw!important;right:-15.0vw!important}'),
            ("quarter size, scale 4", 'body::before,body::after{width:28.0vw!important;height:28.0vw!important;transform:scale(4)!important}body::before{top:-7.0vw!important;left:1.0vw!important}body::after{bottom:-9.0vw!important;right:-1.0vw!important}'),
            ("no will-change", 'body::before,body::after{will-change:auto!important}'),
            ("drift: translate only", '@keyframes aurora-a{to{transform:translate(16vw,12vh)}}'
                                     '@keyframes aurora-b{to{transform:translate(-14vw,-14vh)}}'),
            ("REF animations off", None),
        ]
        for label, css in CANDIDATES:
            await pg.evaluate("""(css) => {
                document.getElementById('__probe')?.remove()
                document.documentElement.removeAttribute('data-no-anim')
                if (css === null) { document.documentElement.setAttribute('data-no-anim','true'); return }
                if (css) { const s = document.createElement('style'); s.id='__probe'; s.textContent = css
                           document.head.appendChild(s) }
            }""", css)
            await pg.wait_for_timeout(900)
            r = await pg.evaluate(DRAG, 90)
            if r.get("error"):
                print("  " + r["error"]); break
            print(f"  {label:24} median {r['median']:5.1f}ms   p90 {r['p90']:6.1f}ms   "
                  f"late>32ms: {r['janky']:3d}/{r['frames']}")

        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, CATALOG):
        if os.path.exists(f):
            os.remove(f)
