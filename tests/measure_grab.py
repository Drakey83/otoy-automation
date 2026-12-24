"""Measure the stall on FIRST grabbing the Rows slider, and what removes it.

Reported: the drag itself is fast now, but grabbing the slider takes about a second to respond,
especially mid-generation. Suspect: pressing the slider sets data-resizing on <html>, and the
stylesheet has rules matching `:root[data-resizing="true"] *` — a UNIVERSAL selector. Toggling an
attribute that a universal selector depends on invalidates styles for EVERY element in the
document, and that recalculation lands on the pointer-down.

Measures the gap between the press and the first frame the page manages afterwards, which is what
"takes a second to grab onto" actually is.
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

PORT = 8799
PREFS = os.path.join(SCRATCH, "ui_prefs_grab.json")
CATALOG = os.path.join(SCRATCH, "models_grab.json")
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

# Press the slider, then time how long until the page paints again, and how long the style
# recalculation itself takes.
GRAB = """() => new Promise(resolve => {
  const el = document.querySelector('input[type=range][title*="run log"]')
  if (!el) { resolve({error: 'slider not found'}); return }
  // Settle first, so we are measuring the press and not leftover work.
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const t0 = performance.now()
    el.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))
    // Force the style/layout work the press causes to happen NOW and time it.
    const t1 = performance.now()
    document.documentElement.offsetHeight
    getComputedStyle(document.querySelector('.sheen') || document.body).opacity
    const t2 = performance.now()
    requestAnimationFrame(() => {
      const t3 = performance.now()
      el.dispatchEvent(new PointerEvent('pointerup', {bubbles: true}))
      resolve({dispatch: +(t1 - t0).toFixed(1),
               recalc: +(t2 - t1).toFixed(1),
               toFirstFrame: +(t3 - t0).toFixed(1),
               elements: document.querySelectorAll('*').length})
    })
  }))
})"""

VARIANTS = [
    ("as it is now", ""),
    # Drop ONLY the universal selector, keeping the aurora pause.
    ("without the `*` rule",
     ':root[data-resizing="true"] *,:root[data-resizing="true"] *::before,'
     ':root[data-resizing="true"] *::after{transition-duration:revert!important;'
     'transition-delay:revert!important}'),
    # Drop the whole resizing mechanism — is it needed at all now the glow is cheap?
    ("no resizing rules at all",
     ':root[data-resizing="true"] *,:root[data-resizing="true"] *::before,'
     ':root[data-resizing="true"] *::after{transition-duration:revert!important;'
     'transition-delay:revert!important}'
     ':root[data-resizing="true"] body::before,:root[data-resizing="true"] body::after'
     '{animation-play-state:running!important}'),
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
        for label, css in VARIANTS:
            await pg.evaluate("""(css) => {
                document.getElementById('__probe')?.remove()
                if (css) { const s = document.createElement('style'); s.id = '__probe'
                           s.textContent = css; document.head.appendChild(s) }
            }""", css)
            await pg.wait_for_timeout(700)
            # Three presses: the FIRST is the one the user feels.
            runs = []
            for _i in range(3):
                r = await pg.evaluate(GRAB)
                if r.get("error"):
                    print("  " + r["error"]); return
                runs.append(r)
                await pg.wait_for_timeout(500)
            if first:
                print(f"  elements in the page: {runs[0]['elements']}")
                first = False
            print(f"  {label:26} 1st grab: recalc {runs[0]['recalc']:6.1f}ms  "
                  f"to first frame {runs[0]['toFirstFrame']:6.1f}ms   |   "
                  f"later grabs: {runs[1]['toFirstFrame']:5.1f} / {runs[2]['toFirstFrame']:5.1f}ms")
        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, CATALOG):
        if os.path.exists(f):
            os.remove(f)
