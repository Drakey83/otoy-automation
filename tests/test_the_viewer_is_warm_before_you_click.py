"""The result viewer is already running before the first card is clicked.

ASKED FOR after the numbers were measured against dev:

    opening a result in a window that is already up      2.5s
    the first one, which has to start a browser          6.8s
      of which the site booting its own history page     5.8s

Our share is about a second either way and there is nothing further to trim from it. The only
saving left was to have that boot already done when the click arrives — so the viewer starts
early, hidden, with the site loaded, and the first click takes the same in-place path every
later click takes. Measured after the change: the first click is 2.4s.

THE WARM-UP ITSELF STILL TAKES 7.6s. That is the same work as before; what changed is that
nobody is waiting on it.

WHAT THIS GUARDS, in order of how badly it would go wrong:

  A hidden window that is raised WITHOUT being un-hidden first comes to the front carrying the
  no-taskbar-button style, so the moment anything else is clicked the user cannot get back to it.
  That is a window they would have to kill from Task Manager.

  A pre-warm that fires more than once starts a second browser — the port guard makes the second
  one hand over and exit, but a dashboard that asks on every poll would do that every second.

  And a pre-warm that fires when there is nothing to click is a browser started for no reason.
"""

import ast
import io
import os
import socket
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


print("1. THE VIEWER CAN BE ASKED TO START WITHOUT ANYTHING TO OPEN")

# Driven through the real command line: --url used to be required, so asking for a warm start
# with nothing to show would have been rejected before a browser was ever launched.
r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(BASE, "open_generation.py"),
                    "--prewarm", "--help"], capture_output=True, text=True, timeout=60)
chk("--prewarm is a real option", "--prewarm" in (r.stdout + r.stderr),
    "the switch is gone, so the app can only ever start the viewer by opening something")

src = io.open(os.path.join(BASE, "open_generation.py"), encoding="utf-8").read()
tree = ast.parse(src)
main_fn = next(n for n in ast.walk(tree)
               if isinstance(n, ast.AsyncFunctionDef) and n.name == "main")
chk("  and 'nothing to open' is what starts a warm one",
    any(isinstance(n, ast.Compare) and isinstance(n.left, ast.Name)
        and n.left.id == "first_target" for n in ast.walk(main_fn)),
    "the warm path is not keyed on there being no target, so it either never runs or always does")

chk("  and a warm start does not open a result", "await _show(page, first_target)" in src
    and src.index("if first_target is None:") < src.index("await _show(page, first_target)"),
    "the warm path still opens something, which is the opposite of warming quietly")

print("2. A HIDDEN WINDOW IS UN-HIDDEN BEFORE IT IS RAISED")

# THE ONE THAT WOULD BE UNRECOVERABLE. A pre-warmed window is minimized AND stripped of its
# taskbar button. Raising it without undoing that gives the user a window they cannot return to
# once they click anything else — no button, not in Alt-Tab, still running.
# ONE FUNCTION'S SOURCE, BOUNDED BY THE NEXT DECLARATION rather than by a character count.
#
# These slices used to be `src.index(name) + 1400` and `+ 900`. That is a guess about how long a
# function is allowed to get, and _raise_window outgrew it the moment it gained a fallback for
# finding a hidden window — so a check that had been green for weeks reported that the raise no
# longer clears the hidden style, when the call was simply past character 1400. A fixed-length
# window is a check that quietly stops covering what it names.
_NL = chr(10)


def _body_of(source, decl):
    start = source.index(decl)
    rest = source[start + len(decl):]
    ends = [i for i in (rest.find(_NL + "def "), rest.find(_NL + "async def ")) if i != -1]
    return rest[:min(ends)] if ends else rest


raise_fn = _body_of(src, "def _raise_window")
chk("the raise clears the hidden style first",
    "_win_set_tray_hidden(hwnd, False)" in raise_fn,
    "a warmed window comes to the front with no taskbar button and no way back to it")
chk("  and it does so BEFORE bringing the window forward",
    raise_fn.index("_win_set_tray_hidden") < raise_fn.index("_win_raise_to_front"),
    "the order is wrong: it is raised while still styled hidden")

hide_fn = _body_of(src, "def _hide_window")
chk("  and the warm start uses the same mechanism the tray does",
    "_win_set_tray_hidden(hwnd, True)" in hide_fn,
    "a second way of hiding a window is a second way for it to get stuck")

print("3. THE APP ASKS ONCE, AND ONLY WHEN THERE IS SOMETHING TO CLICK")
# The asking lives in its own hook: Dashboard sits on both its size and its state-count ratchets,
# and "the biggest file grows a little more" is how it got there. Both halves are checked — the
# hook does the work, and the dashboard actually calls it.
hook = io.open(os.path.join(BASE, "frontend", "src", "hooks", "useWarmViewer.ts"),
               encoding="utf-8").read()
dash = io.open(os.path.join(BASE, "frontend", "src", "pages", "Dashboard.tsx"),
               encoding="utf-8").read()
chk("something asks for a warm viewer", "/api/prewarm-viewer" in hook,
    "nothing ever starts it, so every first click is cold again")
chk("  and the dashboard actually calls it", "useWarmViewer(results)" in dash,
    "the hook exists and nobody uses it, which looks exactly like a working feature")
chk("  once per session", "asked.current = true" in hook,
    "a poll runs every second or two; without a latch this asks every time")
chk("  and only when a result can actually be opened", "r?.result_url" in hook,
    "a browser is started before there is anything to look at")

print("4. AND THE SERVER REFUSES TO START A SECOND ONE")
srv = io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read()
chk("the endpoint exists", '"/api/prewarm-viewer"' in srv,
    "the app asks and nothing answers")
chk("  and it checks for a viewer already listening", "viewer_is_running()" in srv,
    "two browsers get started; the port guard makes the loser hand over and exit, but starting "
    "it at all is work nobody asked for")

# AND THAT CHECK IS REAL, not a name — BOTH ways round, because each failure is a different bug:
# blind to a running viewer and it starts a second one on every poll; blind to a free port and it
# never warms up at all.
#
# BOTH HALVES NEED THE PORT TO ITSELF. A viewer legitimately running on this machine — the app
# warms one as soon as a result appears — makes "an empty port" untestable, and asserting it
# anyway reports a defect that is really somebody using the app. Checked once, skipped together.
import open_generation as og                                             # noqa: E402
_probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    _probe.bind(("127.0.0.1", og.VIEWER_PORT))
    _probe.listen(1)
    _free = True
except OSError:
    _free = False
if not _free:
    print("  SKIP  a viewer is already listening on this machine — the detection needs the "
          "port to itself, and being wrong about that is not a defect in the app")
else:
    chk("  a listening viewer is genuinely detected", og.viewer_is_running() is True,
        "the guard cannot see a running viewer, so it will start another one every time")
    _probe.close()
    chk("  and an empty port is not mistaken for one", og.viewer_is_running() is False,
        "the guard always says a viewer is running, so it never starts one")
try:
    _probe.close()
except OSError:
    pass

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
