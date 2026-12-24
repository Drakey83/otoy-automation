"""The viewer can find its own window even when it is the one that hid it.

TWO FIXES THAT TOOK EACH OTHER OUT, an hour apart on 20 August.

    "when my app is minimized to tray a secondary browser pop up non stop"
    → the tray watcher restored anything carrying the hidden style on every tick, which
      included the PRE-WARMED viewer — a window deliberately hidden and not meant to come
      back until a card is clicked. It was given its own marker so the tray leaves it alone.

    "clicking on the thumbnail does not open the generation in the secondary browser"
    → and that marker removed the only thing that was un-hiding it. The viewer's own raise
      looks the window up with a search that returns VISIBLE windows only, so it could never
      find the one it had hidden itself. Every click was received and acted on — the log shows
      "exact (id) via tile" for each — and then nothing came forward.

Neither fix is wrong. The pairing is: the tray must leave that window alone, AND the click must
still be able to reach it. Removing either half breaks the other, and the failure is silent both
ways — one shows a window nobody asked for, the other shows nothing at all.

WHAT IS CHECKED is that the raise path can reach a HIDDEN window, and that the visible-only
search really is visible-only — because if that ever changes, the fallback becomes dead code and
the next person to read it cannot tell whether it is still load-bearing.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True

NL = chr(10)


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


def body_of(src, decl):
    """One function's source, however the NEXT one is declared.

    Slicing to the next plain "def " missed the end of _raise_window, whose neighbour is an
    `async def` — so the slice ran to the end of the file and every check below was reading
    most of the module rather than one function. A check that reads the wrong span can pass on
    text that has nothing to do with what it claims to be about.
    """
    start = src.index(decl)
    rest = src[start + len(decl):]
    ends = [i for i in (rest.find(NL + "def "), rest.find(NL + "async def ")) if i != -1]
    return rest[:min(ends)] if ends else rest


viewer = io.open(os.path.join(BASE, "open_generation.py"), encoding="utf-8").read()
windows = io.open(os.path.join(BASE, "oa_windows.py"), encoding="utf-8").read()

raise_fn = body_of(viewer, "def _raise_window():")
hide_fn = body_of(viewer, "def _hide_window():")

print("1. THE TWO HALVES BOTH EXIST")
chk("the pre-warm marks its window as hidden-for-its-own-reasons",
    "_win_mark_prewarm_hidden(hwnd, True)" in hide_fn,
    "without the marker the tray restore hauls a pre-warmed window onto the screen every "
    "0.4 seconds, which is what 'pops up non stop' was")
chk("and the tray restore steps around that marker",
    "_win_is_prewarm_hidden(hwnd)" in windows,
    "the marker is set and nothing reads it, so the popping is back")

print()
print("2. AND THE CLICK CAN STILL REACH THAT WINDOW")
chk("the raise falls back to a search that includes hidden windows",
    "_win_our_chrome_windows(include_hidden=True)" in raise_fn,
    "the raise only looks for VISIBLE windows, so it can never find the one the pre-warm hid "
    "— every click is received, acted on, and nothing comes forward")
chk("  and it clears the marker before raising",
    "_win_mark_prewarm_hidden(hwnd, False)" in raise_fn
    and raise_fn.index("_win_mark_prewarm_hidden(hwnd, False)")
    < raise_fn.index("_win_raise_to_front(hwnd)"),
    "the window is raised while still marked pre-warm-hidden, so a later tray pass steps "
    "around a window that is now on screen and somebody's problem")
chk("  and un-hides before raising, not after",
    raise_fn.index("_win_set_tray_hidden(hwnd, False)")
    < raise_fn.index("_win_raise_to_front(hwnd)"),
    "a window still styled as a tool window is raised with no taskbar button — one the user "
    "cannot get back to once anything else is clicked")

print()
print("3. AND THE VISIBLE-ONLY SEARCH REALLY IS VISIBLE-ONLY")
# If this stops being true the fallback above is dead code, and the next person cannot tell
# whether it still matters. The two functions' docstrings state the difference; this checks the
# difference is still REAL rather than still described.
find_code = body_of(windows, "def _win_find_automation_hwnd(")
find_code = re.sub(r'""".*?"""', "", find_code, flags=re.S)
find_code = re.sub(r"^\s*#.*$", "", find_code, flags=re.M)
chk("the plain search filters on visibility", "IsWindowVisible" in find_code,
    "it no longer filters by visibility, which makes the hidden-window fallback in the raise "
    "dead code — remove one or the other, but do not leave both with only one working")
chk("  and the fallback search deliberately does not",
    "include_hidden=True" in windows.split("def _win_our_chrome_windows(")[1].split(NL)[0],
    "the fallback search started filtering by visibility too, so there is now no way at all "
    "to reach a hidden window")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
