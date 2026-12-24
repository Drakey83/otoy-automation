"""The frame-count slider actually moves now.

It never did. The live log gave it away: the heal reported reducing the frames "from 134",
then "from 133", then "from 135" on consecutive attempts — the value was springing straight
back, so every generation asked for about 136 frames (the site's default, itself outside the
range that model accepts) and was refused for having less audio than that.

Two causes, reproduced faithfully below:
  * dozens of arrow-key events dispatched in ONE JavaScript turn are collapsed by React into
    a single step, because every handler reads the same starting value
  * the old step maths assumed one press moves 1% of the range, when it moves one step

The stand-in is a Radix-shaped slider (role=slider on a thumb, aria-valuenow/min/max, a track
that responds to dragging) whose handler deliberately reads a value captured at the start of
the turn — exactly the batching behaviour that defeated us.

HARNESS TRAP, and it cost real time here: page.set_content() only EXECUTES inline <script> on
the first call. Call it again and you get the markup with no handlers attached, so the stand-in
silently does nothing and the code under test looks broken. Every case below navigates to
about:blank first, which restores script execution. Worth remembering for any test that
re-sets content containing script.
"""
import asyncio, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import otoy_automation as o  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False

PAGE = """
<div><button>Clear</button><button>Sample</button></div>
<label>Slider thumb 1</label>
<div id="track" data-orientation="horizontal"
     style="position:relative;width:420px;height:18px;background:#223;margin:20px">
  <div role="slider" id="thumb"
       style="position:absolute;left:180px;top:-3px;width:22px;height:24px;background:#6fd"
       aria-valuemin="41" aria-valuemax="251" aria-valuenow="136" aria-valuestep="1" tabindex="0"></div>
</div>
<script>
  const MIN = 41, MAX = 251;
  const track = document.getElementById('track'), thumb = document.getElementById('thumb');
  let value = 136;
  // React's batching, modelled at the point React actually flushes: within ONE task every
  // handler sees the value as it was when that task began, and the snapshot refreshes on the
  // microtask turn. A synchronous burst of dispatched events therefore all compute the same
  // result — the original bug — while real key presses, each its own task, each see the
  // updated value.
  let turnValue = value, scheduled = false;
  function commit(v) {
    value = Math.max(MIN, Math.min(MAX, Math.round(v)));
    thumb.setAttribute('aria-valuenow', String(value));
    thumb.style.left = ((value - MIN) / (MAX - MIN) * (track.clientWidth - 22)) + 'px';
  }
  function scheduleFlush() {
    if (scheduled) return;
    scheduled = true;
    Promise.resolve().then(() => { scheduled = false; turnValue = value; });
  }
  thumb.addEventListener('keydown', e => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    commit(turnValue + (e.key === 'ArrowRight' ? 1 : -1));
    scheduleFlush();
  });
  let dragging = false;
  const fromX = x => {
    const r = track.getBoundingClientRect();
    return MIN + (MAX - MIN) * Math.max(0, Math.min(1, (x - r.left) / r.width));
  };
  thumb.addEventListener('pointerdown', () => { dragging = true; });
  window.addEventListener('pointermove', e => {
    if (dragging) { commit(fromX(e.clientX)); turnValue = value; } });
  window.addEventListener('pointerup', () => { dragging = false; turnValue = value; });
</script>
"""

MARK = """() => {
  document.querySelectorAll('[data-otoy-slider]').forEach(e => e.removeAttribute('data-otoy-slider'))
  document.querySelector('[role=slider]').setAttribute('data-otoy-slider', '1')
  return true
}"""
READ = """() => parseFloat(document.querySelector('[role=slider]').getAttribute('aria-valuenow'))"""


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 900, "height": 400})

        print("0) confirm the stand-in reproduces the original failure")
        await pg.goto("about:blank")
        await pg.set_content(PAGE)
        await pg.evaluate("""() => {
            const t = document.querySelector('[role=slider]')
            t.focus()
            for (let i = 0; i < 55; i++)
                t.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowLeft', bubbles: true}))
        }""")
        await pg.wait_for_timeout(120)
        burst = await pg.evaluate(READ)
        chk("55 dispatched presses move it only one step (the real bug)",
            burst == 135, burst)

        print("\n1) the new way lands on the value asked for")
        for target in (81, 129, 100, 251, 41):
            await pg.goto("about:blank")
            await pg.set_content(PAGE)
            await pg.evaluate(MARK)
            landed = await o._set_radix_slider(pg, target)
            got = await pg.evaluate(READ)
            chk(f"asked for {target} → landed on {got}", got == target, (target, got, landed))
            chk("  and it reports what it landed on", landed == got, (landed, got))

        print("\n2) it survives being asked for a value it is already on")
        await pg.goto("about:blank")
        await pg.set_content(PAGE)
        await pg.evaluate(MARK)
        landed = await o._set_radix_slider(pg, 136)
        chk("136 stays 136", await pg.evaluate(READ) == 136, landed)

        print("\n3) out-of-range asks are clamped, not refused")
        await pg.goto("about:blank")
        await pg.set_content(PAGE)
        await pg.evaluate(MARK)
        await o._set_radix_slider(pg, 9999)
        chk("above the maximum clamps to 251", await pg.evaluate(READ) == 251)
        await pg.evaluate(MARK)
        await o._set_radix_slider(pg, -50)
        chk("below the minimum clamps to 41", await pg.evaluate(READ) == 41)

        print("\n4) the marker attribute is always cleaned up")
        left = await pg.evaluate("() => document.querySelectorAll('[data-otoy-slider]').length")
        chk("no marker left behind", left == 0, left)
        await b.close()


asyncio.run(run())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
