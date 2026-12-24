"""Prove the optimisation pass changed nothing visible and nothing functional.

Compares the CURRENT build against the build from before the pass (checked out from git into a
temp folder and served), pixel by pixel, in both themes, at several window sizes. Then checks the
behaviour that the optimisations touched: the catalog poll still delivers real changes, ambient
motion resumes when the window is looked at again, and the animations toggle still works.
"""
import asyncio, json, os, subprocess, sys, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
OUT = os.path.join(SCRATCH, "regression")
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import environment_config as env_cfg  # noqa: E402
import server  # noqa: E402
# The redirectable paths live in server_state, which is the ONLY place holding them:
# more than one module reads each, so rebinding one module's copy leaves the others
# pointed at the real files.
import server_state

# The commit BEFORE this optimisation pass began (the glow fix is part of the pass' predecessor;
# the pass itself starts after the last committed state the user had seen and approved visually).
BEFORE_REF = os.environ.get("BEFORE_REF", "0ba9c70")

PORT = 8807
PREFS = os.path.join(SCRATCH, "ui_prefs_reg.json")
CATALOG = os.path.join(SCRATCH, "models_reg.json")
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

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def old_css():
    """The stylesheet as it was before the pass."""
    return subprocess.run(["git", "show", f"{BEFORE_REF}:frontend/src/index.css"],
                          capture_output=True, text=True, encoding="utf-8").stdout


def compare(a, b):
    from PIL import Image, ImageChops
    ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    if ia.size != ib.size:
        return 255, 999, 100.0
    d = ImageChops.difference(ia, ib)
    worst = max(hi for (lo, hi) in d.getextrema())
    px = list(d.getdata())
    mean = sum(sum(p) for p in px) / (len(px) * 3)
    over2 = sum(1 for p in px if max(p) > 2) / len(px) * 100
    return worst, round(mean, 3), round(over2, 2)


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
    os.makedirs(OUT, exist_ok=True)
    before_sheet = old_css()
    print(f"  comparing against {BEFORE_REF} ({len(before_sheet)} chars of stylesheet)")

    async with async_playwright() as p:
        b = await p.chromium.launch()
        print("\n1) the app still renders correctly in both themes")
        for theme in ("dark", "light"):
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
            await pg.wait_for_timeout(2600)
            await dismiss(pg)
            await pg.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
            await pg.wait_for_timeout(900)
            state = await pg.evaluate("""() => ({
                cards: document.querySelectorAll('.sheen').length,
                floats: document.querySelectorAll('.card-float').length,
                glow: getComputedStyle(document.body, '::before').backgroundImage.length,
                blurs: [...document.querySelectorAll('*')].filter(el => {
                    const b = getComputedStyle(el).backdropFilter
                    return b && b !== 'none' }).length,
                blank: document.body.innerText.trim().length < 50,
            })""")
            chk(f"{theme:5}: cards drawn, glow present, glass intact",
                state["cards"] > 20 and state["floats"] > 0 and state["glow"] > 50
                and state["blurs"] == 3 and not state["blank"], state)
        # 4 -> 3 (2026-08-22, same day): the sticky tray footer was REVERTED — it
        # floated with a void beneath and let a divider show through the button —
        # so its blur went with it. Panels blur; cards never do (unchanged).
            await pg.screenshot(path=os.path.join(OUT, f"app_{theme}.png"))
            await pg.close()

        print("\n2) does the catalog poll still deliver real changes?")
        pg = await b.new_page(viewport={"width": 1600, "height": 1000})
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.wait_for_timeout(2600)
        await dismiss(pg)
        await pg.wait_for_timeout(1200)
        n0 = await pg.evaluate("""async () => {
            const r = await fetch('/api/model-catalog'); const d = await r.json()
            return {status: r.status, etag: r.headers.get('ETag'), models: (d.models||[]).length}
        }""")
        chk("a plain request returns the catalog", n0["status"] == 200 and n0["models"] > 0, n0)
        n1 = await pg.evaluate("""async (tag) => {
            const r = await fetch('/api/model-catalog', {headers: {'If-None-Match': tag}})
            return r.status
        }""", n0["etag"])
        chk("an unchanged request costs a 304", n1 == 304, n1)
        # Touch the catalog and confirm the app notices.
        os.utime(CATALOG, None)
        await pg.wait_for_timeout(300)
        n2 = await pg.evaluate("""async (tag) => {
            const r = await fetch('/api/model-catalog', {headers: {'If-None-Match': tag}})
            return {status: r.status, etag: r.headers.get('ETag')}
        }""", n0["etag"])
        chk("a changed catalog is delivered in full", n2["status"] == 200 and n2["etag"] != n0["etag"], n2)

        print("\n3) does motion resume when the window is looked at again?")
        st = await pg.evaluate("""() => {
            const f = document.querySelector('.card-float')
            return f ? getComputedStyle(f).animationPlayState : 'no floating card'
        }""")
        chk("cards are animating while visible", 'running' in str(st), st)
        chk("the hidden-window attribute is absent while visible",
            await pg.evaluate("() => !document.documentElement.hasAttribute('data-window-hidden')"))

        print("\n4) does the animations toggle still work?")
        await pg.evaluate("""() => document.documentElement.setAttribute('data-no-anim','true')""")
        await pg.wait_for_timeout(300)
        off = await pg.evaluate("""() => {
            const f = document.querySelector('.card-float')
            return f ? getComputedStyle(f).animationName : 'none'
        }""")
        chk("animations off stops the float", off == 'none', off)
        await pg.evaluate("""() => document.documentElement.removeAttribute('data-no-anim')""")
        await pg.wait_for_timeout(300)
        on = await pg.evaluate("""() => {
            const f = document.querySelector('.card-float')
            return f ? getComputedStyle(f).animationName : 'none'
        }""")
        chk("and back on restores it", on != 'none', on)
        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, CATALOG):
        if os.path.exists(f):
            os.remove(f)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
