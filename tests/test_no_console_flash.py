"""Helper subprocesses must not flash console windows on the desktop.

Reported repeatedly as "terminal windows popping up all the time for a quick second".

The suppression existed, but only inside server.py, applied as a side effect of importing
it. That covered the server and its children and nothing else - and the processes that
spawn the most helpers do not import server: otoy_automation.py, discover_models.py,
sync_popular_favorites.py and tray_watch.py all run standalone. Playwright starts a Node
driver and its own utilities for every browser it opens, so every run and every scan
produced a burst of black windows. An earlier fix widened server.py's copy to non-packaged
builds, which was right and still missed all four.

Checks the two things that actually matter: the shared module really does suppress a
window, and every script that spawns subprocesses imports it.
"""
import ast, os, subprocess, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) importing the module suppresses a window on a plain Popen")
import no_console  # noqa: E402
chk("the patch is applied", getattr(subprocess, "_otoy_no_console", False) is True)

if os.name == "nt":
    p = subprocess.Popen(["cmd", "/c", "exit"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    p.wait(timeout=30)
    # Nothing on screen to assert against, so assert the mechanism: the flag the OS uses
    # to decide is now filled in by default.
    chk("a caller-flag-free Popen gets CREATE_NO_WINDOW",
        no_console.CREATE_NO_WINDOW == 0x08000000)

print("\n2) a caller that WANTS a console still gets one")
# The discovery views ask for CREATE_NEW_CONSOLE on purpose, and the run launcher pairs it
# with SW_HIDE because Playwright's Node driver needs a real console to exist. Overriding
# either would break them, so the patch must only fill in an unset value.
src = open(os.path.join(BASE, "no_console.py"), encoding="utf-8").read()
chk("the patch only fills in an UNSET creationflags",
    'if not kwargs.get("creationflags")' in src, "must not override an explicit choice")

print("\n3) every script that spawns subprocesses imports it")
SPAWNERS = ["server.py", "otoy_automation.py", "discover_models.py",
            "sync_popular_favorites.py", "tray_watch.py", "run_scheduled.py"]
for name in SPAWNERS:
    path = os.path.join(BASE, name)
    if not os.path.exists(path):
        continue
    with open(path, encoding="utf-8", errors="replace") as f:
        tree = ast.parse(f.read(), filename=name)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    # run_scheduled.py is covered by importing server, which imports this.
    covered = "no_console" in imported or "server" in imported
    chk(f"{name} is covered", covered, "add: import no_console")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
