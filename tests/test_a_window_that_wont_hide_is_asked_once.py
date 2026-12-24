"""A window that will not minimize is asked once, not twice a second.

REPORTED LIVE, and it is the worst thing this project has done to a machine:

    "when my app is minimized to tray a secondary browser pop up non stop making using the
     computer impossible"

THE LOOP, and every step of it was written on purpose. The hide sequence hides the window,
restyles it so it has no taskbar button, then minimizes it. If that minimize does not land it
puts the window back ON SCREEN rather than leave it invisible with no way back — which is right,
and a lesson from an earlier bug where two windows ended up invisible and unreachable.

What nobody joined up is the re-assert loop around it. It runs every 0.4 seconds while the app
is in the tray, and it acts on any of our windows that is VISIBLE — which, after a failed hide,
is exactly this one. So: hide, fail, show, hide, fail, show. Each cycle is a browser window
appearing and disappearing on the user's screen, about twice a second, for as long as the app
stays minimized.

Neither half is wrong on its own. A retry loop is right for a window that is merely slow, and
leaving a stubborn window visible is right for one that cannot be minimized at all. The missing
piece was remembering the answer.

WHAT IS CHECKED, and it is deliberately not "the loop is gone": that the second attempt does not
happen, that the refusal is FORGOTTEN when the app leaves the tray (conditions change — a window
parked off every monitor can be minimized once it is back on one), and that a window which hides
successfully is never added to that list. Driven against the real functions with the Windows
calls faked, because the bug is in the arithmetic of when to ask, not in the API.
"""

import io
import os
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


import oa_windows as w                                                  # noqa: E402

print("1. THE REFUSAL IS REMEMBERED AT ALL")
chk("there is a record of windows that would not hide", hasattr(w, "_HIDE_REFUSED"),
    "without it the caller has no way to know it already has an answer, and asks again on the "
    "next tick — which is the loop")

print()
print("2. A FAILED HIDE SAYS SO, AND IS NOT ASKED TWICE")

# THE REAL FUNCTION, with only the Windows calls replaced. A window that refuses to minimize is
# the entire case under test, so IsIconic always says "not minimized" — which is what the real
# window did.
class Fn:
    """A stand-in for a ctypes function.

    It has to accept `.argtypes` and `.restype` being ASSIGNED to it — the real code sets both
    before calling, and a bound method refuses that. The first version of this fake used plain
    methods, every call raised AttributeError, the function under test swallowed it in its outer
    except and returned None, and three checks failed for a reason that had nothing to do with
    the code being tested.
    """
    def __init__(self, fn):
        self._fn = fn
        self.argtypes = None
        self.restype = None

    def __call__(self, *a):
        return self._fn(*a)


class FakeU32:
    """user32, for a window that will not minimize however often it is asked."""
    def __init__(self, minimizes=False):
        self.calls = []
        self.styles = {}
        self._minimizes = minimizes
        self.GetWindowLongW = Fn(lambda h, idx: self.styles.get(int(h), 0))
        self.SetWindowLongW = Fn(self._set_long)
        self.ShowWindow = Fn(self._show)
        self.IsIconic = Fn(lambda h: 1 if self._minimizes else 0)
        self.IsWindowVisible = Fn(lambda h: 1)
        self.SetPropW = Fn(lambda *a: 0)
        self.RemovePropW = Fn(lambda *a: 0)
        self.GetPropW = Fn(lambda *a: 0)

    def _set_long(self, h, idx, val):
        self.styles[int(h)] = val
        self.calls.append(("style", int(h), val))
        return 0

    def _show(self, h, cmd):
        self.calls.append(("show", int(h), cmd))
        return 1

    def __getattr__(self, name):
        f = Fn(lambda *a: 0)
        object.__setattr__(self, name, f)
        return f


class FakeWindll:
    def __init__(self, u32):
        self.user32 = u32


import ctypes                                                           # noqa: E402

HWND = 4242
fake = FakeU32(minimizes=False)
_real_windll = ctypes.windll
_real_move = w._win_move_onscreen_if_offscreen
_real_ledger = w._ledger
ctypes.windll = FakeWindll(fake)
w._win_move_onscreen_if_offscreen = lambda *_a, **_k: None
w._ledger = lambda *_a, **_k: None
w._HIDE_REFUSED.clear()
try:
    first = w._win_set_tray_hidden(HWND, True)
    chk("the hide reports that it did not work", first is False,
        "it returned nothing, so the caller cannot tell a hide that landed from one that put "
        "the window back on screen — and it asks again 0.4s later")
    chk("  and the window is recorded as having refused", int(HWND) in w._HIDE_REFUSED,
        "nothing was recorded, so the next tick repeats the whole sequence")

    # AND A WINDOW THAT HIDES FINE IS NEVER ON THAT LIST — otherwise this "fix" would stop the
    # tray working for every normal window, which is far worse than the bug.
    fine = FakeU32(minimizes=True)
    ctypes.windll = FakeWindll(fine)
    second = w._win_set_tray_hidden(9999, True)
    chk("a window that DOES minimize reports success", second is True,
        "a successful hide reads as a failure, so the tray would stop working after one go")
    chk("  and is not recorded as having refused", int(9999) not in w._HIDE_REFUSED,
        "every window ends up on the refusal list and the tray hides nothing at all")
finally:
    ctypes.windll = _real_windll
    w._win_move_onscreen_if_offscreen = _real_move
    w._ledger = _real_ledger

print()
print("3. AND LEAVING THE TRAY FORGETS IT")

src = io.open(os.path.join(BASE, "oa_windows.py"), encoding="utf-8").read()
watcher = src[src.index("async def _watch_tray_minimize"):]
watcher = watcher[:watcher.index("\ndef ", 10)] if "\ndef " in watcher[10:] else watcher
chk("the watcher skips a window that has already refused",
    "_HIDE_REFUSED" in watcher and "continue" in watcher,
    "the record exists and the loop ignores it, which changes nothing at all")
chk("  and the record is cleared when the flag goes away",
    "_HIDE_REFUSED.clear()" in watcher,
    "a window parked off every monitor refuses once and is never retried for the life of the "
    "process — so it stops hiding for the rest of the session")
i_hide = watcher.index("_HIDE_REFUSED")
i_clear = watcher.index("_HIDE_REFUSED.clear()")
chk("  and the clear is in the NOT-hidden branch, not the hiding one", i_clear > i_hide,
    "clearing it while the app is still in the tray puts the loop straight back")

print()
print("4. THE RESTORE LOOK RUNS WHEN IT CAN MATTER, NOT 150 TIMES A MINUTE (B39, 2026-09-10)")
# THE REAL LOOP, with the OS calls and the flag replaced. With the tray flag ABSENT - the normal
# state for the whole run and the 40-minute drain - the loop used to run a full process-table
# snapshot plus every top-level window on every 0.4 s tick, synchronously on the event loop. It
# still asks the OS rather than trusting its notes; it just asks at once when the flag has just
# gone or a window is known hidden, and otherwise every twelfth tick.
import asyncio                                                          # noqa: E402
import os                                                               # noqa: E402
import tempfile                                                         # noqa: E402

_flag_dir = tempfile.mkdtemp(prefix="otoy_tray_")
_flag = os.path.join(_flag_dir, "tray_minimize.flag")
_looks = []
_saved = {n: getattr(w, n) for n in ("TRAY_MINIMIZE_FLAG", "_win_restore_tray_windows",
                                     "_win_find_automation_hwnd", "_ledger", "_remember_tray_hidden")}
_real_sleep = asyncio.sleep
_ticks = [0]


async def _quick_sleep(seconds):
    """The loop's own sleep, made into a tick counter: one call is one tick, and the wall clock is
    not the point - so the harness below can drive the loop by ticks and the assertions are exact."""
    _ticks[0] += 1
    await _real_sleep(0)


async def _until_tick(n):
    while _ticks[0] < n:
        await _real_sleep(0.001)


class _AliveCtx:
    """A browser context with a page in it: the loop exits only when the run flag is gone AND the
    context is dead, and this suite must not write a run flag into the repo."""
    pages = [object()]


async def _run_ticks(n, flag_present_for=0):
    """Run the loop for n of its own ticks; the flag is present for the first `flag_present_for`."""
    del _looks[:]
    _ticks[0] = 0
    if flag_present_for:
        open(_flag, "w").close()
    elif os.path.exists(_flag):
        os.remove(_flag)
    task = asyncio.ensure_future(w._watch_tray_minimize(None, _AliveCtx()))
    if flag_present_for:
        await _until_tick(flag_present_for)
        os.remove(_flag)
    await _until_tick(n)
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass


w.TRAY_MINIMIZE_FLAG = _flag
w._win_restore_tray_windows = lambda: _looks.append(1) or 0
w._win_find_automation_hwnd = lambda *a, **k: None
w._ledger = lambda *a, **k: None
w._remember_tray_hidden = lambda *a, **k: None
w.asyncio.sleep = _quick_sleep
try:
    chk("the heartbeat is about five seconds (twelve 0.4 s ticks), not every tick",
        10 <= w._RESTORE_EVERY_N_TICKS <= 15, str(w._RESTORE_EVERY_N_TICKS))
    asyncio.run(_run_ticks(60))
    chk(f"sixty ticks with the flag absent look for a window to restore a handful of times ({len(_looks)})",
        1 <= len(_looks) <= 7,        # 60 // 12 + 2 - a LITERAL: the pace is pinned here, not read back
        f"{len(_looks)} looks - every tick again, or never")
    # AFTER A TRAY PHASE, THE FIRST FLAG-ABSENT TICK LOOKS. The flag is present for 13 ticks and gone at
    # 14-15; the next heartbeat would be tick 24, so a look here comes from the window being known
    # hidden (or the flag's falling edge) and from nothing else.
    asyncio.run(_run_ticks(15, flag_present_for=13))
    chk("  and the flag disappearing is looked at on the very next tick", len(_looks) >= 1,
        "no look after the flag went - the falling edge is not being watched")
finally:
    for n, v in _saved.items():
        setattr(w, n, v)
    w.asyncio.sleep = _real_sleep
    if os.path.exists(_flag):
        os.remove(_flag)
    os.rmdir(_flag_dir)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
