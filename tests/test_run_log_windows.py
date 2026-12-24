"""The run log builds the rows you can see, not the seven thousand a full run writes.

WHY IT MATTERS. A run writes about six log entries per model — the last real run logged 54 for
nine models — so a full catalogue run is roughly seven thousand rows in this panel, each a flex
row with two or three children. Twenty thousand elements, of which about thirty are ever on
screen. Both card grids have been windowed for a while; this was the list that never was.

Memoising is not the same fix and the panel already had it: memoising stops rows being REBUILT
when something else changes, which fixed a real bug where dragging the panel's height re-rendered
every line. It does nothing about the rows continuing to exist.

WHY THIS ONE DRIVES A REAL BROWSER when it could have been a source assertion. Windowing is
arithmetic about heights and scroll positions, and the last time it was written here the first
version measured the block's top from a row that moves as the window moves — the measurement
contained its own output, and the list blinked out mid-scroll. Nothing you can read in the source
would have caught that. So this loads the real interface, fills it with a run log the size of a
real run, and looks at how many rows are actually in the document.

AND IT CANNOT TOUCH THE RUNNING APP. The suites that are unsafe to run while the app is open are
unsafe because they drive the app's own signed-in browser profile. This one starts its own server
on a port the OS just handed it, against a sandbox directory of its own, and drives a headless
browser with a throwaway profile. It shares nothing.
"""
import io
import json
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
    print("SUITE SKIPPED — playwright is not installed — cannot drive a browser")
    sys.exit(0)

if not os.path.exists(os.path.join(BASE, "_ui", "index.html")):
    print("SUITE SKIPPED — _ui/ is not built — run build.bat")
    sys.exit(0)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ── A run log the size of a real full-catalogue run. ────────────────────────────────────────
ROWS = 6000
sandbox = tempfile.mkdtemp(prefix="otoy_runlog_")
profile = tempfile.mkdtemp(prefix="otoy_runlog_profile_")
for name in ("environments.json", "models_discovered.json", "models_discovered_dev.json",
             "ui_prefs.json"):
    src = os.path.join(BASE, name)
    if os.path.exists(src):
        shutil.copy2(src, os.path.join(sandbox, name))
# The built interface too: the server serves static files from its BASE_DIR, so a sandbox without
# _ui/ answers 404 for the page itself. Found the honest way — the first run of this test loaded
# an error page and reported "no rows", which is true and useless.
shutil.copytree(os.path.join(BASE, "_ui"), os.path.join(sandbox, "_ui"))

log = {
    "phase": "complete",
    "results": {},
    "edit_results": {},
    "model_list": [],
    "model_types": {},
    "log": [{"time": f"{9 + i // 3600:02}:{(i // 60) % 60:02}:{i % 60:02}",
             "model": f"Some Model Number {i}",
             "status": "failed" if i % 9 == 0 else "success",
             "duration": 4.25,
             "error": "the site said no" if i % 9 == 0 else "",
             "phase": "main"}
            for i in range(ROWS)],
}
io.open(os.path.join(sandbox, "run_log.json"), "w", encoding="utf-8").write(json.dumps(log))

port = free_port()
env = dict(os.environ, OTOY_PORT=str(port), OTOY_BASE_DIR=sandbox,
           OTOY_NO_TASK_SYNC="1", PYTHONUTF8="1")
proc = subprocess.Popen([sys.executable, "-X", "utf8", os.path.join(BASE, "server.py"),
                         "--no-browser"],
                        cwd=BASE, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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

    print(f"1) A RUN LOG OF {ROWS} ROWS, IN A REAL BROWSER")
    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            profile, headless=True, viewport={"width": 1400, "height": 900})
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto(f"http://127.0.0.1:{port}/_ui/index.html", wait_until="domcontentloaded")

        # The panel lives on the Dashboard, which is the default view. Wait for the log to arrive
        # rather than for a fixed time — the poll decides when, not us.
        rows_sel = ".font-mono .flex.items-center.gap-2"
        try:
            page.wait_for_selector(rows_sel, timeout=25000)
        except Exception:
            chk("the run log rendered at all", False,
                "no rows appeared — the panel may not be on screen by default")
            raise SystemExit(1) from None
        page.wait_for_timeout(900)          # let the windower take its first measurement

        built = page.locator(rows_sel).count()
        chk("the log rendered", built > 0, "no rows at all")
        # THE ASSERTION IS A RATIO, NOT A NUMBER. How many rows fit depends on the viewport, so a
        # fixed expectation would be wrong on a different screen. What must be true is that it is
        # a small fraction of the whole, and enough to fill the panel.
        chk(f"  it builds a fraction of {ROWS} rows, not all of them ({built} built)",
            built < ROWS // 10,
            f"{built} of {ROWS} rows are in the document — the panel is not windowing")
        chk("  and builds enough to fill what you can see",
            built >= 5, f"only {built} rows built, which would leave visible gaps")

        # THE SCROLLBAR IS FULL LENGTH FROM THE FIRST FRAME. This is the objection that sank
        # windowing here before — "the list stops being all there". The hook reserves the total
        # height up front, so the scroll range is what it would be with every row built.
        scroller = page.locator(".font-mono.overflow-y-auto").first
        height = scroller.evaluate("el => el.scrollHeight")
        chk("  the scroll range covers the whole log, not just what is built",
            height > ROWS * 5,
            f"scrollHeight is {height}px for {ROWS} rows — the scrollbar would be wrong")

        # AND SCROLLING SHOWS DIFFERENT ROWS, which is the part that broke last time: the first
        # windower measured from something that moved, and the list blinked out mid-scroll.
        first_before = page.locator(rows_sel).first.inner_text()
        scroller.evaluate("el => { el.scrollTop = el.scrollHeight / 2 }")
        page.wait_for_timeout(700)
        after = page.locator(rows_sel).count()
        first_after = page.locator(rows_sel).first.inner_text()
        chk("scrolling into the middle still builds rows", after > 0,
            "the window went blank mid-scroll — the measurement is feeding back into itself")
        chk("  and they are different rows", first_after != first_before,
            "the same rows are built after scrolling, so the window is not moving")

        # AND THEY ARE THE RIGHT ROWS. "Different" was too weak a question and a mutation proved
        # it: zeroing the top spacer still moved the window, so different rows appeared — they
        # were simply drawn at the wrong place, which is the bug rather than the fix. Each entry
        # is numbered, so the row at the top of a half-scrolled panel can be asked which one it
        # is, and it should be about halfway down the log.
        import re as _re
        m = _re.search(r"Some Model Number (\d+)", first_after)
        chk("  and the row you land on is the one you scrolled to",
            m is not None and 0.35 < int(m.group(1)) / ROWS < 0.65,
            f"scrolled to the middle of {ROWS} rows and the top row is "
            f"{m.group(1) if m else first_after[:40]!r}")

        # AND THE ROWS ARE WHERE YOU CAN SEE THEM. Both checks above were still too weak, and a
        # mutation showed why: zeroing the TOP spacer leaves the right rows chosen — the window
        # is computed from the scroll position either way — but draws them at the top of the
        # block instead of at their real offset, so a half-scrolled panel shows blank space.
        # Content being correct and content being visible are different claims, and only the
        # second one is what a windower promises.
        overlap = scroller.evaluate("""el => {
            const box = el.getBoundingClientRect()
            const rows = [...el.querySelectorAll('.flex.items-center.gap-2')]
            return rows.filter(r => {
                const b = r.getBoundingClientRect()
                return b.bottom > box.top && b.top < box.bottom
            }).length
        }""")
        # AT LEAST ONE, not a comfortable number: the panel's height comes from a saved slider
        # position, and in a fresh profile it is short enough to show only a row or two. Zero is
        # the failure that matters — it means you are looking at blank space.
        chk("  and the built rows are actually on screen after scrolling", overlap >= 1,
            f"only {overlap} of the {after} built rows fall inside the panel — the spacers are "
            f"not holding the window at its real offset, so you would be looking at blank space")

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
