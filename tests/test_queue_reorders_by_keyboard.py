"""A queue card can be moved without a mouse.

WHAT WAS MISSING. Reordering the queue was a native drag and nothing else — no way to move a card
without a pointer, on cards this codebase deliberately made focusable and operable everywhere
else. The only affordance was a sentence telling you to drag.

WHY THIS DRIVES A REAL BROWSER. A keyboard path is exactly the kind of thing that can be present
in the source and do nothing: a handler on an element that never receives focus, a key the page
swallows first, a preventDefault missing so the page scrolls instead. None of that is visible in
the code, and all of it makes the feature useless while looking implemented.

ALT AND NOT A BARE ARROW, asserted here because it is a decision rather than an accident: an
unmodified arrow on a focused card is how somebody expects to move BETWEEN cards, and taking it
for "move the card itself" would break navigation to fix ordering.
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
    print("SUITE SKIPPED — playwright is not installed")
    sys.exit(0)
if not os.path.exists(os.path.join(BASE, "_ui", "index.html")):
    print("SUITE SKIPPED — _ui/ is not built — run build.bat")
    sys.exit(0)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


sandbox = tempfile.mkdtemp(prefix="otoy_kbd_")
profile = tempfile.mkdtemp(prefix="otoy_kbd_profile_")
for name in ("environments.json", "models_discovered.json", "models_discovered_dev.json",
             "ui_prefs.json"):
    src = os.path.join(BASE, name)
    if os.path.exists(src):
        shutil.copy2(src, os.path.join(sandbox, name))
shutil.copytree(os.path.join(BASE, "_ui"), os.path.join(sandbox, "_ui"))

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

    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            profile, headless=True, viewport={"width": 1500, "height": 950})
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto(f"http://127.0.0.1:{port}/_ui/index.html", wait_until="domcontentloaded")
        page.wait_for_timeout(900)
        while page.locator('[role="dialog"]').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(350)

        # Queue three models from the catalog, so there is an order to change.
        page.get_by_role("button", name="catalog").click()
        page.wait_for_selector('[role="button"][aria-pressed="false"]', timeout=25000)
        page.wait_for_timeout(900)
        for _i in range(3):
            page.locator('[role="button"][aria-pressed="false"]').first.click()
        page.wait_for_timeout(2500)
        page.get_by_role("button", name="dashboard").click()
        page.wait_for_timeout(1500)

        cards = page.locator("[data-name][draggable='true']")
        chk(f"there are queue cards to move ({cards.count()})", cards.count() >= 3)
        before = cards.evaluate_all("els => els.map(e => e.dataset.name)")

        print("\n1) A CARD CAN BE FOCUSED AT ALL")
        first = page.locator("[data-name][draggable='true']").first
        first.focus()
        focused = page.evaluate("document.activeElement?.dataset?.name ?? ''")
        chk("the keyboard can land on a queue card", focused == before[0],
            f"focus went to {focused!r} — a handler on an element nobody can focus does nothing")

        print("\n2) ALT+ARROW MOVES IT, A BARE ARROW DOES NOT")
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(500)
        after_plain = cards.evaluate_all("els => els.map(e => e.dataset.name)")
        chk("a bare arrow leaves the order alone", after_plain == before,
            "an unmodified arrow is how you move BETWEEN cards; taking it would break navigation")

        page.keyboard.press("Alt+ArrowRight")
        page.wait_for_timeout(700)
        after = cards.evaluate_all("els => els.map(e => e.dataset.name)")
        chk(f"Alt+Right moves the card one place ({before[0]} -> position 2)",
            after[:2] == [before[1], before[0]],
            f"before {before[:3]}, after {after[:3]}")

        print("\n3) FOCUS FOLLOWS THE CARD, NOT THE POSITION")
        # Otherwise a second press acts on whatever slid into the old slot, which reads as the
        # card jumping about on its own.
        still = page.evaluate("document.activeElement?.dataset?.name ?? ''")
        chk("the moved card still has the keyboard", still == before[0],
            f"focus is on {still!r}, so a second press would move a different card")

        page.keyboard.press("Alt+ArrowLeft")
        page.wait_for_timeout(700)
        back = cards.evaluate_all("els => els.map(e => e.dataset.name)")
        chk("and Alt+Left puts it back", back[:3] == before[:3],
            f"expected {before[:3]}, got {back[:3]}")

        print("\n3b) HOLDING THE KEY DOES NOT REWRITE THE CATALOGUE ONCE PER PRESS")
        # THE DIFFERENCE BETWEEN A DRAG AND A KEY. A drag fires once, on drop. A held arrow
        # repeats at whatever rate Windows is set to — roughly thirty presses a second — and this
        # was the one write path that escaped the coalescer every other mutation goes through.
        # Each press was a full read-modify-write of the 5.9 MB catalogue under the server's
        # lock, about 140 ms apiece: seconds of serialised writes and hundreds of megabytes of
        # disk for one nudge, still draining after the key was released.
        #
        # Dispatched INSIDE THE PAGE, thirty in one pass, because driving thirty presses from
        # here would space them out by the round-trip time and never reproduce a key repeat.
        writes = []
        page.on("request", lambda r: writes.append(r.url.split("/api/")[-1])
                if r.method == "POST" and "/api/" in r.url else None)
        page.wait_for_timeout(1500)          # let anything already in flight settle
        writes.clear()
        page.locator("[data-name][draggable='true']").first.focus()
        # A FRAME BETWEEN PRESSES, and re-read who has focus each time. Firing thirty events
        # synchronously at one captured element reproduces nothing: React re-renders after the
        # first move, the captured node is detached, and the remaining twenty-nine land on
        # something no longer in the document — one move, and a burst that never happened. A real
        # key repeat is about thirty a second, which is roughly every other frame, with a render
        # in between; focus follows the card, so the target has to be looked up each time.
        moved_to = page.evaluate("""() => new Promise(resolve => {
            const name = document.activeElement && document.activeElement.dataset.name
            if (!name) return resolve(null)
            let n = 0
            const press = () => {
                const el = document.activeElement
                if (el && el.dataset && el.dataset.name) {
                    el.dispatchEvent(new KeyboardEvent('keydown', {
                        key: 'ArrowRight', altKey: true, bubbles: true, cancelable: true}))
                }
                if (++n < 30) requestAnimationFrame(press)
                else resolve(name)
            }
            requestAnimationFrame(press)
        })""")
        page.wait_for_timeout(2500)
        # SIX IS THE MEASURED VALUE, and the ceiling is a third of the presses rather than a
        # number tuned to it.
        #
        # IT NO LONGER DEPENDS ON THE MACHINE, which is the point of the ceiling holding at all.
        # The coalescer used to chain straight into the next write the moment one landed, so the
        # count was set by how fast the disk is — six on the machine this was written on and
        # SEVENTEEN on an idle one, because the quicker each write finishes the more of them fit
        # inside the same burst. A faster machine doing more work is backwards, and it made this
        # check a measurement of the hardware rather than of the app. It waits for the presses to
        # stop now, so the count follows the length of the burst instead. Ten still leaves room
        # and still fails loudly at thirty.
        chk(f"thirty presses cost a handful of writes, not thirty ({len(writes)})",
            len(writes) <= 10,
            f"{writes[:8]}… — each one is a full 5.9 MB read, parse, serialise and fsync while "
            f"everything else that needs the catalogue waits behind it")
        # AND THE MOVES STILL HAPPENED. A coalescer that dropped presses would pass the check
        # above and break the feature — the card has to end up where the user drove it.
        now = page.locator("[data-name][draggable='true']").evaluate_all(
            "els => els.map(e => e.dataset.name)")
        chk(f"and the card really moved down the queue ({moved_to} is at {now.index(moved_to)})",
            moved_to in now and now.index(moved_to) >= 3,
            f"{now[:6]} — the writes were collapsed but the presses must not be")

        print("\n4) THE SERVER AGREES WITH THE SCREEN")
        # READ THE SCREEN AGAIN rather than comparing against the snapshot taken in section 3.
        # The burst above deliberately changed the order, so the older snapshot is stale — and
        # the interesting question after a COALESCED burst is precisely whether the order that
        # finally landed on the server is the one left on screen. Comparing to a stale snapshot
        # would have failed here for a reason that has nothing to do with the app.
        page.wait_for_timeout(1500)
        on_screen = page.locator("[data-name][draggable='true']").evaluate_all(
            "els => els.map(e => e.dataset.name)")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/model-catalog", timeout=20) as r:
            served = [m["name"] for m in json.loads(r.read()).get("models", []) if m.get("active")]
        chk("the order that survived the burst is the order the server has",
            served[:6] == on_screen[:6],
            f"screen {on_screen[:6]}, server {served[:6]} — collapsing the writes must not lose "
            f"the LAST one, which is the only one carrying the final order")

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
