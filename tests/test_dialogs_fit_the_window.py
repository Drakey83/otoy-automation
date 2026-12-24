"""Every dialog fits the window the app actually opens at — and scrolls when it cannot.

WHY THIS IS NOT A CORNER CASE. The shell resizes itself to the RIGHT HALF of the monitor on
every launch (`frontend/src-tauri/src/main.rs`), in physical pixels. So the CSS viewport a user
really gets is half the screen width divided by their display scaling:

    1920x1080 @100%  ->  ~960 x ~1032
    1920x1080 @125%  ->  ~768 x  ~825
    1920x1080 @150%  ->  ~640 x  ~681

Half-screen at 640 CSS px is the SHIPPED DEFAULT on an ordinary Windows laptop, not something to
be defended against.

WHAT WAS WRONG. The shared dialog had no maximum height and its overlay did not scroll, so a
panel taller than the viewport was centred — and therefore clipped equally at the top AND the
bottom, with no way to reach either end.

MEASURED, AND ONE OF THE TWO ESTIMATES WAS HIGH. The review that found this put the calendar at
around 790px and the schedule form at around 970px. Rendered, the calendar is 598px and fits
comfortably even at 150% scaling; the form is 707px and is the one that genuinely clipped —
without the fix it sits at top -13 on a 681px window and top -54 on a 600px one, its title cut
off the top. The defect is real and the calendar was not part of it, which is worth recording so
nobody re-derives the wrong reason for this file.

It matters more for the calendar than the numbers suggest, though: it deliberately carries no
Close button, so if it ever did outgrow the window the only exits would be Escape or a backdrop
click on whatever strip was still showing.

WHAT IS ASSERTED. Not "it looks right" — that every dialog's box lies inside the viewport, and
that when its content is taller than the space available, the BODY scrolls rather than the panel
overflowing. Both are read off the rendered page, at the two viewport sizes that matter.

THE TITLE AND THE BUTTONS MUST NOT SCROLL AWAY, which is the second half: scrolling the whole
panel would also work, and would mean losing sight of Save while scrolling a long form.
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


sandbox = tempfile.mkdtemp(prefix="otoy_fit_")
profile = tempfile.mkdtemp(prefix="otoy_fit_p_")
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

MEASURE = """() => {
    const d = document.querySelector('[role="dialog"]')
    if (!d) return {none: true}
    const r = d.getBoundingClientRect()
    // The scrolling body is the flex child that owns the overflow.
    const body = Array.from(d.children).find(c => {
        const s = getComputedStyle(c)
        return s.overflowY === 'auto' || s.overflowY === 'scroll'
    })
    const title = d.querySelector('[id]')
    return {
        top: Math.round(r.top), bottom: Math.round(r.bottom),
        left: Math.round(r.left), right: Math.round(r.right),
        h: Math.round(r.height), w: Math.round(r.width),
        vh: window.innerHeight, vw: window.innerWidth,
        insideVertically:   r.top >= -1 && r.bottom <= window.innerHeight + 1,
        insideHorizontally: r.left >= -1 && r.right <= window.innerWidth + 1,
        hasScrollingBody: !!body,
        bodyOverflows: body ? body.scrollHeight > body.clientHeight + 1 : false,
        titleVisible: title ? title.getBoundingClientRect().top >= r.top - 1 : null,
    }
}"""

# The two sizes that matter, plus the smallest the shell will allow.
SIZES = [
    (960, 1032, "half of a 1080p screen at 100%"),
    (768, 825, "…at 125% scaling"),
    (640, 681, "…at 150% scaling — the tightest ordinary case"),
    (500, 600, "the smallest window the shell permits"),
]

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
            profile, headless=True, viewport={"width": 960, "height": 1032})
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto(f"http://127.0.0.1:{port}/_ui/index.html", wait_until="domcontentloaded")
        page.wait_for_timeout(1300)

        def shut():
            for _ in range(4):
                if not page.locator('[role="dialog"]').count():
                    return
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)

        # The two tallest dialogs in the app, opened the way a user reaches them.
        # BY THEIR ACCESSIBLE LABELS, found by dumping the sidebar rather than guessed. My first
        # attempt matched on visible text — the calendar's opener reads "August 2026" and the new
        # -schedule button is a bare "+" — so three of the four sizes silently opened nothing and
        # the suite reported a cheerful pass having measured one dialog at one size.
        DIALOGS = [
            ("the schedule form", "[aria-label='Schedule a new run']"),
            ("the month calendar", "[aria-label='Open the full calendar']"),
        ]

        # COUNTED, because a `continue` measures nothing and says PASS. The note above records
        # that this suite once "reported a cheerful pass having measured one dialog at one size";
        # the selectors were fixed, and the counting was not — so the same silence was still one
        # flaky click away. Every skip below is now tallied, the total is asserted at the end,
        # and any shortfall prints the marker that stops the sweep recording this code as
        # covered. A dialog that will not open is a fact about the app, not a reason to go quiet.
        measured, missed = 0, []

        for w, h, label in SIZES:
            print(f"\nAT {w}x{h} — {label}")
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(500)
            shut()
            for what, selector in DIALOGS:
                loc = page.locator(selector).first
                if not loc.count():
                    print(f"     ({what}: no opener at this size — skipped)")
                    missed.append(f"{what} @{w}x{h}: no opener")
                    continue
                try:
                    loc.click(timeout=6000)
                except Exception:
                    print(f"     ({what}: could not be opened here — skipped)")
                    missed.append(f"{what} @{w}x{h}: would not open")
                    shut()
                    continue
                page.wait_for_timeout(700)
                m = page.evaluate(MEASURE)
                if m.get("none"):
                    print(f"     ({what}: nothing opened — skipped)")
                    missed.append(f"{what} @{w}x{h}: opened nothing")
                    continue
                measured += 1
                chk(f"{what} is inside the window "
                    f"({m['w']}x{m['h']} at top {m['top']}, bottom {m['bottom']} of {m['vh']})",
                    m["insideVertically"] and m["insideHorizontally"],
                    "centred and taller than the viewport means clipped at BOTH ends with no "
                    "way to reach either — and the calendar has no Close button")
                if m["bodyOverflows"]:
                    chk("  its body scrolls rather than overflowing", m["hasScrollingBody"])
                    chk("  and the title stays put while it does", m["titleVisible"] is not False,
                        "scrolling the whole panel loses sight of the title and the buttons")
                shut()

        _want = len(SIZES) * len(DIALOGS)
        chk(f"every dialog was measured at every size ({measured} of {_want})",
            measured == _want,
            "; ".join(missed) + " — a dialog that never opened was never measured, and this "
            "suite would otherwise have printed ALL PASS having checked nothing")
        if missed:
            # The marker tests/run_all.py looks for: green, because what ran did pass, but the
            # sweep must not record this code as covered on the strength of it.
            print(f"  (skipped one section: {len(missed)} of {_want} dialog measurements could "
                  f"not be taken)")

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
