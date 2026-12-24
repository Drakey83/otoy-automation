"""The wait for a browser profile gives up on a leftover and is patient with a real run.

WHY THIS EXISTS. The suite that already covers this logic checks the TEXT of the function — that
`_HANDOVER_GRACE_S` appears, that `== me` appears. That cannot tell whether the rule works, and
reading the explanation beside the code is one of the documented ways a green suite here has
hidden a real bug. This one hands the real function a fabricated process table and looks at what
it actually does.

IT ALSO RECORDS A WRONG DIAGNOSIS, because the wrong turning is worth more than the answer. The
full sweep on 19 August came back 195/196, red on test_edit_round_behaviour, which passes when
run on its own. The first theory was that a SIBLING SUITE was being counted as the process that
owns the browser, so the wait never gave up. A fix was written for that — and then mutation-proved
against this suite, which stayed green with the fix removed. The theory was wrong: a test only
counts as an owner if it has an engine program name on its command line, and a suite does not.
The fix was reverted rather than shipped.

The real cause was that the round's profile path was spelled out inline where nothing could
override it, so the suite waited on the LIVE browser profile and collided with whatever else the
sweep was doing. It is a named constant now and the harness points it at a throwaway directory.
Measured with a real headless browser holding the live profile: 20.7s before, 1.9s after — and
before the fix the suite would RECLAIM that browser, which on a real machine means killing one
the user had open.

WHAT IS CHECKED HERE is the behaviour that survived all of that, and it matters on its own: a
browser nobody owns is closed at once, a live run's browser is never taken away from it, and a
process list that cannot be read is treated as "somebody is there" rather than as an empty
machine.
"""

import io
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import subprocess                                                       # noqa: E402
import oa_windows                                                       # noqa: E402

# PATCHED ON THE MODULE ITSELF, because the function imports subprocess when it
# runs rather than at the top of the file — so there is no oa_windows._sp to
# reach for, and patching one would silently do nothing.

PROFILE = os.path.normcase(os.path.join(BASE, "browser_profile"))


class FakeCompleted:
    def __init__(self, stdout):
        self.stdout = stdout
        self.returncode = 0
        self.stderr = ""


def run_with(table, kill_log):
    """Drive the real wait against a fabricated process table.

    Two commands reach the shell: the enumeration, which gets our table, and the kill, which is
    recorded rather than performed — this must never actually stop a process on this machine.
    """
    def fake_run(args, **kw):
        joined = " ".join(args) if isinstance(args, (list, tuple)) else str(args)
        if "Stop-Process" in joined:
            kill_log.append(joined)
            return FakeCompleted("")
        return FakeCompleted("\n".join(table))
    real_run, real_sleep = subprocess.run, time.sleep
    subprocess.run = fake_run
    time.sleep = lambda *_a, **_k: None          # the grace is real seconds; do not spend them
    # WHAT IT PRINTED IS THE EVIDENCE. Both paths end in the browser being freed, so counting
    # kills cannot tell "gave up early because nobody was coming" from "waited the full three
    # minutes and then did it anyway" — and the difference between those two IS the bug.
    buf = io.StringIO()
    real_stdout = sys.stdout
    sys.stdout = buf
    try:
        oa_windows._wait_for_profile_free(PROFILE, timeout=180)
    finally:
        sys.stdout = real_stdout
        subprocess.run = real_run
        time.sleep = real_sleep
    said = buf.getvalue()
    print("     " + (said.strip().splitlines() or ["(said nothing)"])[-1][:96])
    return said


HOLDER = "4242|chrome.exe|chrome.exe --user-data-dir=%s" % PROFILE
SIBLING_TEST = ("5150|python.exe|python -X utf8 %s"
                % os.path.join(BASE, "tests", "test_edit_round_behaviour.py"))
REAL_RUN = "6060|python.exe|python -X utf8 %s --edit-test" % os.path.join(BASE,
                                                                          "otoy_automation.py")

print("1. A BROWSER WITH NOBODY BEHIND IT IS RECLAIMED AT ONCE")
kills = []
out1 = run_with([HOLDER, SIBLING_TEST], kills)   # a test is not an engine program
chk("the leftover browser is reclaimed", bool(kills),
    "it waited out a hand-over that was never coming")
chk("  and it reclaimed exactly once", len(kills) == 1,
    "either nothing was reclaimed, or it was reclaimed more than once")
chk("  and it said it was a leftover rather than timing out", "leftover, not a hand-over" in out1,
    "it sat through the whole 180 seconds and reclaimed at the end — the browser is freed "
    "either way, which is why this went unnoticed, but the sweep loses three minutes and the "
    "suite reports a failure")

print("2. BUT A REAL RUN IS STILL WAITED FOR")
# THE ONE THIS MUST NOT BREAK. Reclaiming the profile out from under a live run means killing
# the browser of a run in progress — the single most damaging thing this code can do.
kills = []
run_with([HOLDER, REAL_RUN], kills)
chk("a live run's browser is left alone until the timeout is up",
    len(kills) == 1,
    "with a real run holding the profile it must wait, and only reclaim at the very end")

print("3. AND A BROWSER NOBODY OWNS IS STILL RECLAIMED")
kills = []
run_with([HOLDER], kills)
chk("a leftover with nothing running is reclaimed", bool(kills),
    "the original case this early exit was written for stopped working")

print("4. AND AN UNREADABLE PROCESS LIST IS STILL TREATED AS 'SOMEBODY IS THERE'")
# Failing to enumerate must not read as an empty machine — on a locked-down box that would
# reclaim the profile out from under a run every single time.
kills = []


def _blow_up(*_a, **_k):
    raise OSError("cannot enumerate")


_real = subprocess.run
_real_sleep = time.sleep
subprocess.run = _blow_up
time.sleep = lambda *_a, **_k: None
try:
    oa_windows._wait_for_profile_free(PROFILE, timeout=6)
except Exception:
    pass
finally:
    subprocess.run = _real
    time.sleep = _real_sleep
chk("nothing is reclaimed when the list cannot be read", not kills,
    "a failed enumeration read as an empty machine and the browser was killed — on a machine "
    "where that query is blocked, that is a live run losing its browser every single time")

print("4. THE PROCESS TABLE IS LISTED ONCE, THEN THE HOLDERS ARE POLLED (B40, 2026-09-10)")
# The scan spawns PowerShell and lists every process (~1 s) and it ran every two seconds for up to
# three minutes. Between scans the only question is whether the holders are still alive, and
# pid_is_alive answers that without a spawn; a full re-scan runs when they are all gone or every
# twenty seconds. Here the holder stays alive and an owner of ours stays running, so the wait runs
# its full three minutes - the case that used to cost ninety spawns.
_enumerations = []
_real_alive = oa_windows._env_cfg.pid_is_alive
oa_windows._env_cfg.pid_is_alive = lambda pid: True
try:
    def _counting_run(args, **kw):
        joined = " ".join(args) if isinstance(args, (list, tuple)) else str(args)
        if "Stop-Process" in joined:
            return FakeCompleted("")
        _enumerations.append(1)
        return FakeCompleted("\n".join([HOLDER, REAL_RUN]))
    _rr, _rs = subprocess.run, time.sleep
    subprocess.run, time.sleep = _counting_run, (lambda *_a, **_k: None)
    _buf, _out = io.StringIO(), sys.stdout
    sys.stdout = _buf
    try:
        oa_windows._wait_for_profile_free(PROFILE, timeout=180)
    finally:
        sys.stdout = _out
        subprocess.run, time.sleep = _rr, _rs
    # 180 s of waiting: one scan at the start, one every 20 s, one after the kill = at most 11
    chk(f"three minutes of waiting cost {len(_enumerations)} process listings, not ninety",
        1 <= len(_enumerations) <= 11, str(len(_enumerations)))     # the detail must be a str (chk concatenates)
finally:
    oa_windows._env_cfg.pid_is_alive = _real_alive

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
