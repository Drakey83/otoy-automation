"""The date and time pickers can be reached, used and left without a mouse.

WHAT WAS WRONG, measured before it was fixed. Open a schedule, open its date picker, press Tab
three times: focus went to the time field, then the repeat buttons, then onward — never once into
the calendar sitting open on the screen. Both pickers contain careful arrow-key handling, and no
keyboard had ever been able to reach a single line of it.

WHY IT WAS INVISIBLE. Neither component is wrong. The pickers render through a portal, attached
to the document rather than inside the dialog that opened them, and the dialog's focus trap — a
correct, deliberate thing that stops Tab wandering onto the page underneath — saw an element
outside its own panel and hauled focus back. Two right answers making a wrong one, which is why
reading either file in isolation shows nothing.

WHY THIS DRIVES A REAL BROWSER. Every part of this is emergent: which element the browser gives
focus to, whether a portal counts as "inside", which of two capture-phase listeners runs first.
None of it can be read off the source, and a unit test would have to fake exactly the thing in
question.

THE REGRESSION MATTERS AS MUCH AS THE FIX. The dialog's trap must keep working when no picker is
open — that trap is why Tab does not deposit the keyboard under an overlay — so it is checked
here too. A fix that traded one for the other would look like a pass everywhere else.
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


sandbox = tempfile.mkdtemp(prefix="otoy_kbdpick_")
profile = tempfile.mkdtemp(prefix="otoy_kbdpick_p_")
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

WHERE = """() => {
    const a = document.activeElement
    if (!a) return 'nothing has focus'
    const panel = a.closest('[role="dialog"]')
    const label = a.getAttribute('aria-label') || a.id
        || (a.textContent || '').trim().slice(0, 24) || a.tagName
    return (panel?.getAttribute('aria-label') || 'the form') + ' :: ' + label
}"""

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
        page.wait_for_timeout(1000)
        while page.locator('[role="dialog"]').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)

        page.get_by_role("button", name="Schedule").first.click()
        page.wait_for_timeout(900)
        chk("the schedule form is open", page.locator("#sch-date").count() == 1)

        for field, panel_name, thing in (("#sch-date", "Choose a date", "calendar"),
                                         ("#sch-time", "Choose a time", "wheels")):
            print(f"\n{'1' if field == '#sch-date' else '2'}) THE {thing.upper()}")
            page.locator(field).click()
            page.wait_for_timeout(500)
            opened = page.get_by_role("dialog", name=panel_name).count()
            chk(f"the {thing} opened", opened == 1)
            if not opened:
                continue

            landed = page.evaluate(WHERE)
            chk(f"opening it puts the keyboard inside it ({landed})",
                landed.startswith(panel_name),
                f"focus is on {landed} — the arrow-key handling in this component cannot be "
                f"reached from a keyboard at all")

            # Tab must stay inside. Enough presses to go round the end of a small panel.
            escaped = None
            for i in range(14):
                page.keyboard.press("Tab")
                page.wait_for_timeout(60)
                at = page.evaluate(WHERE)
                if not at.startswith(panel_name):
                    escaped = (i + 1, at)
                    break
            chk("Tab stays inside it and wraps at the end", escaped is None,
                f"Tab {escaped[0]} left it and landed on {escaped[1]} — which leaves the panel "
                f"open with the keyboard somewhere underneath" if escaped else "")

            # Shift+Tab, the same in reverse.
            back_escaped = None
            for i in range(6):
                page.keyboard.press("Shift+Tab")
                page.wait_for_timeout(60)
                at = page.evaluate(WHERE)
                if not at.startswith(panel_name):
                    back_escaped = (i + 1, at)
                    break
            chk("and so does Shift+Tab", back_escaped is None,
                f"left it on press {back_escaped[0]} to {back_escaped[1]}" if back_escaped else "")

            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
            chk("Escape closes it", page.get_by_role("dialog", name=panel_name).count() == 0)
            returned = page.evaluate("() => document.activeElement?.id ?? ''")
            chk(f"and hands the keyboard back to the field ({returned or 'nothing'})",
                returned == field.lstrip("#"),
                "otherwise the next Tab restarts from the top of the page instead of from the "
                "field you were just editing")

            still_open = page.locator('[role="dialog"]').count()
            chk("the schedule form is still open behind it", still_open >= 1,
                "Escape closed the whole form, not just the picker")

        print("\n3) AND THE DIALOG STILL TRAPS TAB WHEN NOTHING IS OPEN OVER IT")
        # The trap is why Tab cannot deposit the keyboard on the page under the overlay. A fix
        # that let a picker in by switching the trap off would pass everything above.
        page.locator("#sch-date").focus()
        left_the_form = None
        for i in range(40):
            page.keyboard.press("Tab")
            page.wait_for_timeout(25)
            inside = page.evaluate("""() => {
                const a = document.activeElement
                if (!a || a === document.body) return false
                return !!a.closest('[role="dialog"]')
            }""")
            if not inside:
                left_the_form = (i + 1, page.evaluate(WHERE))
                break
        chk("forty Tabs never leave the dialog", left_the_form is None,
            f"press {left_the_form[0]} landed on {left_the_form[1]}, under the overlay"
            if left_the_form else "")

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
