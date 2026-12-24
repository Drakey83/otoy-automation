"""Full weight audit of the running app — what it costs and where.

Reports the things that actually make a page heavy, rather than guesses: how many elements
carry a continuous animation, how many reserve a GPU layer, how many blur their backdrop, how
big the DOM is, and how many frames each interaction misses. Baseline for an optimisation pass
that must not change the look, the theme, or any behaviour.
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

PORT = int(os.environ.get("AUDIT_PORT", "8801"))
PREFS = os.path.join(SCRATCH, "ui_prefs_audit.json")
CATALOG = os.path.join(SCRATCH, "models_audit.json")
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

AUDIT = """() => {
  const all = [...document.querySelectorAll('*')]
  const tally = (pred) => {
    const m = new Map()
    for (const el of all) {
      const cs = getComputedStyle(el)
      const key = pred(el, cs)
      if (key) m.set(key, (m.get(key) || 0) + 1)
    }
    return [...m.entries()].sort((a, b) => b[1] - a[1])
  }
  const vis = el => el.offsetParent !== null || getComputedStyle(el).position === 'fixed'
  return {
    elements: all.length,
    visible: all.filter(vis).length,
    // Continuous animations: the ones that never stop are what cost while idle.
    animations: tally((el, cs) => {
      const n = cs.animationName
      if (!n || n === 'none') return null
      return cs.animationIterationCount === 'infinite' ? 'INFINITE ' + n : 'once ' + n
    }),
    // Each of these reserves a compositor layer for as long as it applies.
    willChange: tally((el, cs) => cs.willChange !== 'auto' ? cs.willChange : null),
    // The expensive one: reads and blurs whatever is behind it.
    backdrop: tally((el, cs) => {
      const b = cs.backdropFilter || cs.webkitBackdropFilter
      return (b && b !== 'none') ? b : null
    }),
    filters: tally((el, cs) => (cs.filter && cs.filter !== 'none') ? cs.filter : null),
    // Transitions on many elements are cheap until something changes them all at once.
    transitions: all.filter(el => {
      const d = getComputedStyle(el).transitionDuration
      return d && d !== '0s'
    }).length,
    shadows: all.filter(el => {
      const s = getComputedStyle(el).boxShadow
      return s && s !== 'none'
    }).length,
  }
}"""

FRAMES = """(args) => new Promise(resolve => {
  const {mode, steps} = args
  const frames = []
  let last = performance.now(), i = 0
  const slider = document.querySelector('input[type=range][title*="run log"]')
  const scroller = [...document.querySelectorAll('*')].filter(el => {
    const cs = getComputedStyle(el)
    return el.scrollHeight > el.clientHeight + 40 && el.clientHeight > 200 &&
           (cs.overflowY === 'auto' || cs.overflowY === 'scroll')
  }).sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))[0]
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
  if (mode === 'drag' && slider) slider.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))
  function tick(now) {
    frames.push(now - last); last = now
    if (i < steps) {
      const t = i / steps
      const p = t < 0.5 ? t * 2 : 1 - (t - 0.5) * 2
      if (mode === 'drag' && slider) {
        const v = Number(slider.min) + (Number(slider.max) - Number(slider.min)) * p
        setter.call(slider, String(Math.round(v / 10) * 10))
        slider.dispatchEvent(new Event('input', {bubbles: true}))
        slider.dispatchEvent(new Event('change', {bubbles: true}))
      } else if (mode === 'scroll' && scroller) {
        scroller.scrollTop = (scroller.scrollHeight - scroller.clientHeight) * p
      }
      i++
      requestAnimationFrame(tick)
    } else {
      if (mode === 'drag' && slider) slider.dispatchEvent(new PointerEvent('pointerup', {bubbles: true}))
      const s = frames.slice(2).sort((a, b) => a - b)
      resolve({median: +s[Math.floor(s.length / 2)].toFixed(1),
               p90: +s[Math.floor(s.length * 0.9)].toFixed(1),
               late: s.filter(f => f > 32).length, n: s.length})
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
        await pg.wait_for_timeout(2500)

        a = await pg.evaluate(AUDIT)
        print(f"  DOM: {a['elements']} elements ({a['visible']} laid out)")
        print(f"  elements with a transition: {a['transitions']}    with a shadow: {a['shadows']}")
        print("\n  CONTINUOUS / one-shot animations:")
        for name, n in a["animations"]:
            print(f"    {n:4d} x  {name}")
        print("\n  reserving a GPU layer (will-change):")
        for name, n in a["willChange"] or [("none", 0)]:
            print(f"    {n:4d} x  {name}")
        print("\n  blurring their backdrop:")
        for name, n in a["backdrop"] or [("none", 0)]:
            print(f"    {n:4d} x  {name}")
        print("\n  own filters:")
        for name, n in a["filters"] or [("none", 0)]:
            print(f"    {n:4d} x  {name}")

        print("\n  FRAME TIMES (animations on, then off):")
        for mode in ("scroll", "drag"):
            for label, off in (("on ", False), ("off", True)):
                await pg.evaluate(
                    "(off) => off ? document.documentElement.setAttribute('data-no-anim','true')"
                    "            : document.documentElement.removeAttribute('data-no-anim')", off)
                await pg.wait_for_timeout(700)
                r = await pg.evaluate(FRAMES, {"mode": mode, "steps": 100})
                print(f"    {mode:6} anim {label}:  median {r['median']:5.1f}ms  "
                      f"p90 {r['p90']:5.1f}ms  late {r['late']:3d}/{r['n']}")
        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, CATALOG):
        if os.path.exists(f):
            os.remove(f)
