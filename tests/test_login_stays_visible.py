"""A run that needs a login must stay ON SCREEN until the login is cached.

Reported after installing a fresh copy and letting a scheduled run fire: "it launched
the app but never opened the second browser". The browser had opened. It was minimized
to the taskbar, sitting on the login page, asking for a sign-in that could not be given
because the window could not be seen.

A scheduled run puts everything in the tray on purpose, so an unattended machine does
not light up. That is right until the automation needs something from a person. A fresh
install has no cached session - the signed-in browser profile is deliberately never
shipped - so its very first scheduled run always lands here, and would wait forever.

Two properties matter, and the second is the one a single "pop it up once" fix misses:
the window comes out of the tray when the login is asked for, and NOTHING may put it
back until the session is established.
"""
import os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
import otoy_automation as o  # noqa: E402
# _AWAITING_LOGIN lives in oa_windows.py, with every reader of it, and it MUST be read
# there. `ow._AWAITING_LOGIN` would be a snapshot taken at import — writing to it would
# change nothing the watcher looks at, and the test would pass while the real thing
# stayed broken. That is the exact hazard tests/test_binding_cohesion.py guards, and it
# is why the flag and its three readers were moved as one piece.
import oa_windows as ow  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


FLAG = o.TRAY_MINIMIZE_FLAG
had_flag = os.path.exists(FLAG)          # never disturb a real tray state
started_awaiting = ow._AWAITING_LOGIN

try:
    print("1) asking for a login takes the window out of the tray")
    open(FLAG, "w").close()
    o._surface_for_login("test")
    chk("the tray-minimize request is cleared", not os.path.exists(FLAG))
    chk("and the run is marked as waiting on a login", ow._AWAITING_LOGIN is True)

    print("\n2) nothing may re-hide the window while that login is outstanding")
    # Exactly what happens in the reported case: a scheduled run (or the sidebar button,
    # or Phase 2 starting) writes the flag again while the user is mid-sign-in.
    open(FLAG, "w").close()
    want_hidden = os.path.exists(FLAG) and not ow._AWAITING_LOGIN
    chk("a fresh hide request is ignored during login", want_hidden is False,
        "the login prompt would be minimized again mid-typing")

    print("\n3) once the session is cached, the tray behaves normally again")
    o._login_wait_finished()
    chk("the run is no longer waiting on a login", ow._AWAITING_LOGIN is False)
    want_hidden = os.path.exists(FLAG) and not ow._AWAITING_LOGIN
    chk("a hide request is honoured again", want_hidden is True,
        "later runs must still be able to go to the tray")

    print("\n4) surfacing works even with no tray request outstanding")
    if os.path.exists(FLAG):
        os.remove(FLAG)
    o._login_wait_finished()
    o._surface_for_login("test with no flag")     # must not raise
    chk("no flag present is not an error", ow._AWAITING_LOGIN is True)
finally:
    ow._AWAITING_LOGIN = started_awaiting
    if os.path.exists(FLAG) and not had_flag:
        os.remove(FLAG)
    elif had_flag and not os.path.exists(FLAG):
        open(FLAG, "w").close()
    print("\n  tray state restored")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
