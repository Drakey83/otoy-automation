"""Clicking a result outranks Minimize to Tray, and a fresh press puts the window away again.

REPORTED LIVE, mid-run: "when i click on these cards they do not bring up a secondary browser
window with the generations that they represent" — and then, decisively, "i am hearing audio
though". The generation was playing. The window was not there to see.

WHAT WAS HAPPENING. The result viewer goes to the tray with the app, which is right: sending the
app away must not leave a stray browser on the desktop. But that watcher re-asserts hidden EVERY
TICK — every 0.4s — for as long as the flag file is there, because during a run several things
pop the window back onto the screen and it has to keep putting it away. A click raised the
viewer, played the generation, and lost the window again half a second later.

AND OPENING A FRESH WINDOW OR TAB WOULD NOT HAVE HELPED, which is worth writing down because it
was the natural suggestion: every browser the app opens is a child of the process running this
watcher, so a new one is caught by exactly the same loop.

THE RULE. A click is somebody asking to see something, and that outranks a standing request to
keep out of the way — until they press the button again, which is what `on_new_tray_request` is
for. Without that half, one click would exempt the viewer for the rest of the session.

WHAT THIS SUITE CHECKS IS THE DECISION, NOT THE WINDOW. Driving the real hide would minimise
whatever browser happened to be open on this machine, and a suite that asserts on the outcome
would pass just as happily if a lower layer put the window back for reasons of its own. So the
watcher is run against a fake window search, and the question asked is whether it went looking
at all — because looking is what precedes hiding.
"""

import asyncio
import io
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_windows as W                                                   # noqa: E402

# ITS OWN FLAG FILE. The real one is how the desktop shell tells a live run to get out of the
# way; writing it here would send somebody's run to the tray out of a test.
BOX = tempfile.mkdtemp(prefix="otoy_tray_click_")
FLAG = os.path.join(BOX, "tray_minimize.flag")
_real_flag = W.TRAY_MINIMIZE_FLAG
_real_find = W._win_find_automation_hwnd
W.TRAY_MINIMIZE_FLAG = FLAG

looked = []
W._win_find_automation_hwnd = lambda *a, **k: looked.append(a) or None


class StillOpen:
    """A browser context that is still there.

    THE WATCHER ENDS ITSELF when its context has no pages — that is how it stops when a run is
    over. Passing None for it means the loop runs exactly one tick and then returns, which is
    enough for a check that only reads the first tick and silently useless for one that watches
    the flag CHANGE. Two of the sections below were passing on a single tick.
    """
    pages = [object()]


async def run_the_watcher(seconds, leave_alone=None, on_new_tray_request=None, press_at=None):
    """Run the real watcher for a moment and report what it did.

    press_at, in seconds, writes the flag partway through — which is how a FRESH press is told
    apart from the flag merely still being there.
    """
    task = asyncio.ensure_future(W._watch_tray_minimize(
        None, StillOpen(), profile_name="browser_profile_viewer",
        leave_alone=leave_alone, on_new_tray_request=on_new_tray_request))
    if press_at is not None:
        await asyncio.sleep(press_at)
        io.open(FLAG, "w", encoding="utf-8").write("x")
    await asyncio.sleep(seconds)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


try:
    if sys.platform != "win32":
        print("SUITE SKIPPED — the tray watcher only acts on Windows")
        sys.exit(0)

    print("1) WITH THE APP IN THE TRAY AND NOBODY ASKING, IT PUTS THE WINDOW AWAY")
    io.open(FLAG, "w", encoding="utf-8").write("x")
    looked.clear()
    asyncio.run(run_the_watcher(1.2, leave_alone=lambda: False))
    chk("it goes looking for the window to hide (%d time(s))" % len(looked), bool(looked),
        "the watcher never even searched, so this suite cannot tell hiding from not hiding — "
        "every check below would pass for the wrong reason")

    print()
    print("2) BUT A CLICKED RESULT IS LEFT ON SCREEN")
    looked.clear()
    asyncio.run(run_the_watcher(1.2, leave_alone=lambda: True))
    chk("it does not go looking for a window to hide", not looked,
        "the window was asked for by hand and the watcher went to hide it anyway — which is the "
        "generation playing with nothing to look at")

    print()
    print("3) AND A FRESH PRESS OF THE BUTTON TAKES IT BACK")
    # THE OTHER HALF. Exempting the window on a click is only safe if pressing the button again
    # cancels the exemption; otherwise one click keeps the viewer on screen for the whole run.
    os.remove(FLAG)
    resets = []
    looked.clear()
    asyncio.run(run_the_watcher(1.2, leave_alone=lambda: True,
                                on_new_tray_request=lambda: resets.append(1),
                                press_at=0.5))
    chk("pressing it while exempt is noticed (%d)" % len(resets), len(resets) == 1,
        "the viewer would stay on screen for the rest of the session")
    chk("  and only once, not on every tick while the flag sits there", len(resets) <= 1,
        "%d resets in a second — this fires on the flag EXISTING rather than APPEARING, so a "
        "click could be cancelled 0.4s after it was made" % len(resets))

    print()
    print("4) THE VIEWER IS WIRED TO BOTH HALVES")
    src = io.open(os.path.join(BASE, "open_generation.py"), encoding="utf-8").read()
    chk("the click records that the window is wanted",
        "_ASKED_FOR_BY_HAND.set()" in src)
    chk("  the watcher is told to read it",
        "leave_alone=_ASKED_FOR_BY_HAND.is_set" in src,
        "the flag is set and nothing consults it")
    chk("  a fresh press clears it",
        "on_new_tray_request=_ASKED_FOR_BY_HAND.clear" in src)
    chk("  and going back to pre-warmed clears it too",
        "_ASKED_FOR_BY_HAND.clear()\n            _hide_window()" in src,
        "a window that hides itself again is still marked as wanted, so the next tray press is "
        "the only thing that can undo it")
    # AND IT IS SET WHERE THE RAISE IS, not somewhere a later edit can drift away from. The
    # raise is the one thing every path to showing a result goes through.
    raise_at = src.index("def _raise_window(")
    chk("  set inside the raise itself",
        0 < src.index("_ASKED_FOR_BY_HAND.set()") - raise_at < 1200,
        "recorded somewhere other than the raise, so a path that shows a result without going "
        "through it would be hidden again")
finally:
    W.TRAY_MINIMIZE_FLAG = _real_flag
    W._win_find_automation_hwnd = _real_find
    import shutil
    shutil.rmtree(BOX, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
