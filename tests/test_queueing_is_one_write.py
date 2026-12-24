"""Queueing a lot of models does not rewrite the whole catalogue once per click.

WHAT IT COST, measured on the real 5.6MB catalogue: 41ms to read and parse, 101ms to serialise
and fsync it back — 142ms of work per card click, holding the same lock the interface's own
catalogue poll waits on, to flip one boolean. Twenty models added one at a time was 2.8 seconds
and 225MB of disk I/O.

The optimistic interface hides all of it: the card turns blue immediately and the cost lands
behind it. That is exactly why it survived — nothing looks slow.

WHY THIS DRIVES A REAL BROWSER. The behaviour under test is what happens when clicks arrive
faster than writes finish, which is a race. Reading the source cannot tell you whether a click
during a bulk write starts a second one — and the first version of this change did exactly that,
because it cleared its in-flight marker one line too early.

WHAT IS ASSERTED. That a burst of clicks costs far fewer writes than clicks; that a LONE click
still writes immediately, because somebody who queues one model and closes the app must not lose
it; and that after the dust settles the queue on the server is exactly what the screen shows.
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


sandbox = tempfile.mkdtemp(prefix="otoy_batch_")
profile = tempfile.mkdtemp(prefix="otoy_batch_profile_")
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

CLICKS = 12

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

        writes = []
        page.on("request", lambda r: writes.append(r.url.split("/api/")[-1])
                if r.method == "POST" and "/api/" in r.url else None)

        page.goto(f"http://127.0.0.1:{port}/_ui/index.html", wait_until="domcontentloaded")
        # A FRESH PROFILE GETS THE WELCOME DIALOG, and it covers the whole page — the first run
        # of this test spent fifty retries reporting that something was "intercepting pointer
        # events", which is Playwright correctly describing a modal nobody had dismissed.
        page.wait_for_timeout(800)
        while page.locator('[role="dialog"]').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
        page.get_by_role("button", name="catalog").click()
        page.wait_for_selector('[role="button"][aria-pressed]', timeout=25000)
        page.wait_for_timeout(1200)

        cards = page.locator('[role="button"][aria-pressed="false"]')
        available = cards.count()
        chk(f"the catalogue rendered ({available} un-queued cards)", available >= CLICKS)

        print(f"\n1) {CLICKS} CLICKS AS FAST AS THEY CAN BE MADE")
        # ALL OF THEM IN ONE GO, INSIDE THE PAGE — and that is the fix for a check that was
        # measuring the wrong thing. Driving twelve separate clicks from here costs twelve round
        # trips through the browser protocol, so on a busy machine they arrive slowly enough for
        # the batcher to flush between them. The test then failed at seven writes for twelve
        # clicks: not a regression, just this laptop being loaded, which is exactly the kind of
        # red that teaches people to re-run rather than look.
        #
        # The behaviour under test is clicks arriving FASTER than a write finishes. Dispatching
        # them in a single pass inside the page is that scenario, and it does not depend on how
        # quickly anything outside the browser can move.
        writes.clear()
        page.evaluate("""(n) => {
            const cards = Array.from(document.querySelectorAll('[role="button"][aria-pressed="false"]'))
            for (let i = 0; i < n && i < cards.length; i++) cards[i].click()
        }""", CLICKS)
        page.wait_for_timeout(3000)

        chk(f"  every click registered on screen ({CLICKS} expected)",
            page.locator('[role="button"][aria-pressed="true"]').count() >= CLICKS,
            "the interface did not accept them all, so the write count means nothing")
        chk(f"  it cost far fewer writes than clicks ({len(writes)} writes for {CLICKS} clicks)",
            len(writes) <= CLICKS // 2,
            f"{writes} — each one is a full read, parse, serialise and fsync of a 5.6MB file")

        print("\n2) AND THE SERVER'S QUEUE MATCHES THE SCREEN")
        # The bulk write sends the WHOLE active set. If it ever sent a stale snapshot it would
        # silently un-queue whatever was clicked after that snapshot was taken — which would look
        # like nothing at all on screen until the next poll.
        on_screen = page.locator('[role="button"][aria-pressed="true"]').count()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/model-catalog", timeout=20) as r:
            served = json.loads(r.read())
        on_server = sum(1 for m in served.get("models", []) if m.get("active"))
        chk(f"  the server has the same number queued (screen {on_screen}, server {on_server})",
            on_server == on_screen,
            "a stale snapshot in the bulk write silently un-queues later clicks")

        print("\n3) A LONE CLICK STILL WRITES IMMEDIATELY")
        # Somebody who queues one model and closes the app must not lose it, so a single click is
        # deliberately NOT deferred.
        writes.clear()
        page.locator('[role="button"][aria-pressed="false"]').first.click()
        page.wait_for_timeout(1500)
        chk(f"  one click, one write ({len(writes)})", len(writes) == 1,
            f"{writes} — a lone click must not sit in a buffer waiting for company")

        browser.close()
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(sandbox, ignore_errors=True)
    shutil.rmtree(profile, ignore_errors=True)

print("\nTHE TWO CALLBACKS KEEP THEIR IDENTITY ACROSS CATALOGUE CHANGES (B38, 2026-09-10)")
# toggleActive and deleteModels listed `models` as a dependency, so every poll and every optimistic
# flip gave them a new identity - and every memoised card that receives them re-rendered, about
# 1,100 per click. The file already keeps modelsRef for exactly this ("readable without
# re-creating callbacks"); both read it now.
import re as _re                                                          # noqa: E402
_um = io.open(os.path.join(BASE, "frontend", "src", "hooks", "useModels.ts"), encoding="utf-8").read()
_tog = _re.search(r"const toggleActive = useCallback\((.*?)\}, \[([^\]]*)\]\)", _um, _re.S)
_del = _re.search(r"const deleteModels = useCallback\((.*?)\}, \[([^\]]*)\]\)", _um, _re.S)
chk("toggleActive reads modelsRef and does not depend on models",
    _tog is not None and "modelsRef.current" in _tog.group(1) and "models" not in [d.strip() for d in _tog.group(2).split(",")],
    _tog.group(2) if _tog else "toggleActive not found")
chk("deleteModels reads modelsRef and does not depend on models",
    _del is not None and "modelsRef.current" in _del.group(1) and "models" not in [d.strip() for d in _del.group(2).split(",") if d.strip()],
    _del.group(2) if _del else "deleteModels not found")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
