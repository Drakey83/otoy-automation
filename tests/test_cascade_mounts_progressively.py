"""Choosing "All" does not build a thousand items in one blocking burst.

THE REPORT THIS COMES FROM: "there is still something very wrong with all the cascade
animations, they all glitch during different circumstances and 'all' always glitches when its
first open."

The cause was never the animation. Choosing "All" renders the whole catalogue — around 1,100
chips — into a box 210px tall that shows about a dozen, all in one go, while the entrance
cascade is animating through it. The first frames are starved, so the sweep stutters or arrives
all at once.

WHY THIS IS A SECOND FILE. `test_cascade_does_not_glitch.py` checks the fix by reading the hook:
`"if (shown >= total) return" in hook`, `"cancelAnimationFrame" in hook`,
`"useProgressiveMount(filtered.length" in panel`. Those confirm the code was written. They
cannot tell whether a thousand elements still land in one frame — which is the entire symptom,
and the only thing the person who reported it could see.

MEASURED BY COUNTING, NOT BY TIMING, and that distinction is deliberate. The obvious way to test
"does it stutter" is to time frames, and a timing threshold tight enough to mean anything is one
that fails whenever the machine is busy — this project already had a check like that and had to
fix it. What progressive mounting DOES is deterministic: right after the list opens only a first
chunk exists in the DOM, and it grows over the next frames until everything is there. That can
be counted, it is the same on any machine, and it is exactly the property that keeps the first
frames cheap.

The frame timing is still recorded, with a deliberately loose ceiling, because a catastrophic
regression is worth catching and a 30% drift is not.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SUITE SKIPPED — playwright is not installed")
    sys.exit(0)
if not os.path.exists(os.path.join(BASE, "_ui", "index.html")):
    print("SUITE SKIPPED — _ui/ is not built — run build.bat")
    sys.exit(0)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


sandbox = tempfile.mkdtemp(prefix="otoy_casc_")
profile = tempfile.mkdtemp(prefix="otoy_casc_p_")
for name in ("environments.json", "models_discovered.json", "models_discovered_dev.json",
             "ui_prefs.json"):
    src = os.path.join(BASE, name)
    if os.path.exists(src):
        shutil.copy2(src, os.path.join(sandbox, name))
shutil.copytree(os.path.join(BASE, "_ui"), os.path.join(sandbox, "_ui"))

port = free_port()
proc = subprocess.Popen(
    [sys.executable, "-X", "utf8", os.path.join(BASE, "server.py"), "--no-browser"],
    cwd=BASE, env=dict(os.environ, OTOY_PORT=str(port), OTOY_BASE_DIR=sandbox,
                       OTOY_NO_TASK_SYNC="1", PYTHONUTF8="1"),
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

# OPEN THE LIST AND WATCH IT IN THE SAME BREATH. Clicking from the test and then starting a
# watcher is two round trips through the browser protocol, and the burst — the whole point of
# this — happens inside the gap. Both here: the click, then the frame loop, in one call, so the
# very first frame after the list is asked for is the first frame recorded.
WATCH = """() => new Promise(resolve => {
    const opener = Array.from(document.querySelectorAll('button'))
        .find(b => /Add Models to Queue/i.test(b.textContent || ''))
    if (!opener) return resolve({error: 'no Add Models button'})

    // THE CHIP GRID IS THE ONE INSIDE THIS PANEL. Picking the tallest auto-fill grid on screen
    // finds the QUEUE grid instead — it is far taller than the 210px chip box — and the queue
    // windows its rows, so the count sat flat at 56 and looked like a mount that never grew.
    // Anchored to the panel that owns the opener button, which cannot be confused with another.
    const panel = opener.parentElement
    const grid = () => panel
        ? Array.from(panel.querySelectorAll('div.grid')).find(g => g.className.includes('auto-fill'))
        : null

    // START FROM CLOSED, WHATEVER IT WAS. The panel is open by default, so a single click was
    // CLOSING it — frame one read the 1,075 chips already there and the whole catalogue looked
    // like it had landed at once. Close it, let React tear the grid down, then open it and count
    // from that frame. Toggling blind is how a measurement ends up describing the previous state.
    if (grid()) {
        opener.click()
        // WAIT FOR IT TO ACTUALLY BE GONE, rather than guessing at two frames. Tearing down
        // 1,075 elements sometimes takes longer than that, and when it did, frame one of the
        // count read the leftovers and the whole catalogue appeared to arrive at once — the
        // exact false alarm this suite exists to distinguish from the real thing. Intermittent,
        // which is worse than wrong.
        let waited = 0
        const untilGone = () => {
            if (!grid() || ++waited > 60) begin()
            else requestAnimationFrame(untilGone)
        }
        requestAnimationFrame(untilGone)
    } else {
        begin()
    }

    function begin() {
    opener.click()

    const counts = [], frames = []
    let last = performance.now(), n = 0
    const tick = () => {
        const now = performance.now()
        frames.push(Math.round(now - last))
        last = now
        const g = grid()
        counts.push(g ? g.children.length : 0)
        if (++n < 45) requestAnimationFrame(tick)
        // THE SETTLED COUNT IS TAKEN HERE, through the same `grid()` as every frame above.
        // Reading it from a separate call afterwards kept returning zero while the watch was
        // finding 1,075 a moment earlier — two queries that were meant to be identical and were
        // not. One code path cannot disagree with itself.
        else setTimeout(() => resolve({counts, frames,
                                       settled: (grid() ? grid().children.length : 0)}), 2500)
    }
    requestAnimationFrame(tick)
    }
})"""

try:
    deadline = time.time() + 45
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2).read()
            break
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)
    else:
        chk("the sandbox server came up", False)
        raise SystemExit(1)

    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            profile, headless=True, viewport={"width": 1500, "height": 950})
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto(f"http://127.0.0.1:{port}/_ui/index.html", wait_until="domcontentloaded")
        page.wait_for_timeout(1300)
        while page.locator('[role="dialog"]').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)

        print("1) THE LIST IS BIG ENOUGH FOR THIS TO MATTER")
        # THE ADD-MODELS PANEL. It is the one the report named - "'all' always glitches when
        # its first open" - and it opens on All by default.
        #
        # IT WINDOWS ITS ROWS NOW TOO (G10, 2026-09-11), so this no longer counts the whole
        # catalogue and must not claim to. What is still worth measuring is what it always was:
        # the first paint builds a CHUNK rather than everything the grid intends to show, it
        # grows over frames, it never goes backwards, and no single frame is catastrophic. What
        # changed is the finish line - the list settles at the WINDOW, not at `available`, and
        # section 3 proves the rest is reachable by scrolling rather than lost. Counting to
        # `available` after windowing would assert a number the grid deliberately stopped
        # building.
        available = page.evaluate("""() => {
            const b = Array.from(document.querySelectorAll('button'))
                .find(x => /Add Models to Queue/i.test(x.textContent || ''))
            const m = b && (b.textContent || '').match(/\\((\\d+)\\s+available\\)/)
            return m ? parseInt(m[1], 10) : null
        }""")
        if available is None:
            # The count only shows once open, so open it, read it, and close it again.
            page.get_by_role("button", name="Add Models to Queue").first.click()
            page.wait_for_timeout(1500)
            available = page.evaluate("""() => {
                const b = Array.from(document.querySelectorAll('button'))
                    .find(x => /Add Models to Queue/i.test(x.textContent || ''))
                const m = b && (b.textContent || '').match(/\\((\\d+)\\s+available\\)/)
                return m ? parseInt(m[1], 10) : 0
            }""")
            page.get_by_role("button", name="Add Models to Queue").first.click()
            page.wait_for_timeout(800)
        chk(f"the list really is a thousand-plus models ({available})", (available or 0) > 800,
            "with a small list the burst is cheap and none of this proves anything")

        print("\n2) IT ARRIVES IN CHUNKS, NOT ALL AT ONCE")
        # A FRESH PAGE FIRST. Section 1 opened the panel to read its count and closed it again,
        # and React had not torn the chips down by the next frame — so frame one of the watch
        # read 1,075 leftovers and the whole catalogue appeared to land at once. The measurement
        # was of the previous open, not this one.
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(1600)
        while page.locator('[role="dialog"]').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        result = page.evaluate(WATCH)
        if result.get("error"):
            chk("the Add Models panel was found", False, result["error"])
            result = {"counts": [], "frames": []}
        counts, frames = result["counts"], result["frames"]

        # MEASURE FROM THE RESEED, not from frame one. Even after waiting for the old grid to
        # disappear, one reading of the PREVIOUS state can lead the series — `[1075, 48, 48,
        # 168, …]` — because React can briefly present the outgoing grid again between commits.
        # That leading value is measurement noise about a list that was already open, and
        # asserting on it made this suite fail under sweep load while passing three times in a
        # row on its own. Intermittent red is worse than no check, so the series is read from
        # the low point: the frame the new list actually starts from.
        nonzero = [c for c in counts if c > 0]
        start = min(nonzero) if nonzero else 0
        final = max(counts) if counts else 0
        after = counts[counts.index(start):] if start in counts else counts
        chk(f"the list starts from a CHUNK, not the whole catalogue ({start} of {final})",
            0 < start < final * 0.75,
            f"{counts[:8]}… — the whole catalogue landed in one frame, which is the burst the "
            f"cascade was starving behind")
        distinct = len({c for c in after if c > 0})
        # TWO, NOT THREE, SINCE G10. The threshold was three distinct sizes when this grid
        # mounted all 1,080 matches and the pacing had a thousand rows to spread. It builds
        # a window now - about sixty-six - so the seed chunk and the window are the only two
        # sizes there are. The claim this makes is unchanged and still has teeth: one size
        # means the whole set landed in a single frame, which is the burst this suite exists
        # to catch. Lowering it to match a smaller set is honest; keeping three would fail
        # for the arithmetic rather than for a regression.
        chk(f"and it grows from there over more than one frame ({distinct} distinct sizes seen)",
            distinct >= 2, f"{after[:12]}…")
        chk("it only ever grows, never jumps backwards",
            all(b >= a for a, b in zip(after, after[1:])),
            f"{after[:12]}… — a count that goes down mid-cascade means the list is being "
            f"rebuilt underneath itself")

        print("\n3) AND WHAT IT DID NOT BUILD IS REACHABLE, NOT LOST")
        # A mount that stops early is a worse bug than the burst: the list would simply be
        # missing models and nothing on screen would say so. Since G10 the grid builds a WINDOW
        # rather than everything, so "is it complete" is the wrong question — the right one is
        # whether the models outside the window can still be reached. Scroll to the end and ask
        # whether chips appear that were not in the page a moment earlier.
        settled = result.get("settled", 0)
        chk(f"the list settles at a stable set ({settled} of {available} matches)",
            0 < settled <= (available or 0) + 2,
            "a settled count above the number of matches means the grid is building rows that do "
            "not correspond to models (the two spacers are the only extra children allowed)")

        _CHIPS = """() => {
            const b = Array.from(document.querySelectorAll('button'))
                .find(x => /Add Models to Queue/i.test(x.textContent || ''))
            const g = b && Array.from(b.parentElement.querySelectorAll('div.grid'))
                .find(x => x.className.includes('auto-fill'))
            return g ? Array.from(g.querySelectorAll('button')).map(x => x.textContent) : []
        }"""
        _SCROLL = """() => {
            const b = Array.from(document.querySelectorAll('button'))
                .find(x => /Add Models to Queue/i.test(x.textContent || ''))
            const g = b && Array.from(b.parentElement.querySelectorAll('div.grid'))
                .find(x => x.className.includes('auto-fill'))
            if (g) g.scrollTop = g.scrollHeight
        }"""
        _before = page.evaluate(_CHIPS)
        page.evaluate(_SCROLL)
        page.wait_for_timeout(700)
        _after = page.evaluate(_CHIPS)
        _fresh = [n for n in _after if n not in set(_before)]
        chk(f"scrolling to the end brings models the window had not built ({len(_fresh)} new)",
            len(_fresh) > 0 or (available or 0) <= len(_before),
            f"before: {_before[:3]} — after: {_after[:3]}. Nothing new appeared, so either the "
            f"window is not moving or everything past it is unreachable")
        chk("  and the grid still shows something after the scroll", len(_after) > 0,
            "an empty window after a scroll is the blank-grid failure windowing is prone to, and "
            "the reason the spacers and the probe exist")

        print("\n4) NO SINGLE FRAME IS CATASTROPHIC")
        # A LOOSE CEILING ON PURPOSE. This is a headless browser on a machine that may be busy,
        # so a tight threshold here would be a check people re-run rather than read. 400ms is
        # far past anything that could be called a stutter and far below the multi-second stall
        # a full unchunked mount of 1,100 cards produces.
        worst = max(frames) if frames else 0
        chk(f"the worst frame during the cascade was {worst}ms", worst < 400,
            f"frames: {sorted(frames, reverse=True)[:6]} — a whole-catalogue mount in one frame "
            f"is what this looks like")

        browser.close()
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(sandbox, ignore_errors=True)
    shutil.rmtree(profile, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
