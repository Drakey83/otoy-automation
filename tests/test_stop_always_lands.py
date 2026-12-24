"""Stop ends the run, even when the run is not listening.

REPORTED IN CAPITALS, which is the measure of it:

    "I tried to cancel and its not working"
    "i want to be able to cancel a run and it not be unresponsive, STOP BREAKING THIS!!!!"

The engine had been sitting on Recraft v4 (Style) for over three minutes with the stop flag on
disk the whole time, and had to be killed by hand.

WHY EVERY EXISTING CHECK FAILED TO HELP. Cancel works by a file appearing, and dozens of places
poll for it — _sleep_unless_stopped slices its waits twenty times a second, _raise_if_cancelled
sits between every step, the Claude transport kills its own child mid-answer. All of them are
CO-OPERATIVE: they end the run promptly, but only if the engine reaches one of them. Anything
that blocks without looking — a site call that never answers, a wait nobody thought about, a
step added later — holds the whole run past a Stop the owner has already pressed. From outside,
that is a button that does nothing, and no amount of adding a twenty-first polite check can
prove the twenty-second place will look.

So this one is not polite. It watches the flag on its own thread, gives the clean path a real
chance to unwind, and then ends the process. A run that stops properly never meets it.

DRIVEN, NOT READ. The whole point is a step that does NOT check the flag, so the only honest
test is to write one and see the process die anyway.
"""
import io
import os
import subprocess
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_cancel as C                                                    # noqa: E402

print("THE ENFORCER EXISTS AND IS ARMED BY THE RUN ITSELF")
chk("there is an enforcer", hasattr(C, "make_sure_the_stop_lands"))
_src = io.open(os.path.join(BASE, "oa_cancel.py"), encoding="utf-8").read()
_clear = _src[_src.index("def _clear_stop_flag"):][:600]
chk("  armed where a run begins", "make_sure_the_stop_lands()" in _clear,
    "three entry points start a run and all three clear the flag; none should have to "
    "remember a second call")
chk("  and it is a daemon, so it can never hold the process open",
    "daemon=True" in _src)
chk("  and the grace is seconds, not minutes",
    0 < C._STOP_GRACE_S <= 60, str(C._STOP_GRACE_S))

print("\nA STEP THAT NEVER CHECKS THE FLAG IS ENDED ANYWAY")
_tmp = tempfile.mkdtemp()
_prog = os.path.join(_tmp, "blocked_run.py")
io.open(_prog, "w", encoding="utf-8").write(
    "import os, sys, time\n"
    "sys.path.insert(0, r%r)\n" % BASE +
    "sys.argv.append('--no-browser')\n"
    "import oa_cancel as c\n"
    "c._STOP_FLAG = os.path.join(r%r, 'stop_automation.flag')\n" % _tmp +
    "c._RUNNING_FLAG = os.path.join(r%r, 'automation_running.flag')\n" % _tmp +
    "open(c._RUNNING_FLAG, 'w').write('x')\n"
    "c.make_sure_the_stop_lands(grace_s=2)\n"
    "open(c._STOP_FLAG, 'w').write('')\n"
    "t = time.time()\n"
    "while time.time() - t < 30:\n"       # a step with no stop check in it at all
    "    time.sleep(0.2)\n"
    "print('THE BLOCKED STEP FINISHED')\n")
_t0 = time.time()
_r = subprocess.run([sys.executable, "-X", "utf8", _prog],
                    capture_output=True, text=True, timeout=60)
_took = time.time() - _t0
chk("the process ended well before the blocked step could finish (%.1fs)" % _took, _took < 15,
    "it ran for %.1fs — the enforcer did not fire" % _took)
chk("  and the blocked step never got to continue",
    "THE BLOCKED STEP FINISHED" not in (_r.stdout or ""), _r.stdout[-120:])
chk("  and it said why", "did not end within" in (_r.stdout or ""), _r.stdout[-160:])
chk("  and cleared the running flag, so no run is shown that no longer exists",
    not os.path.exists(os.path.join(_tmp, "automation_running.flag")))

print("\nAND A RUN THAT IS NOT STOPPING IS LEFT ALONE")
# The hazard of a killer thread is killing something healthy. With no flag on disk there is
# nothing for it to act on, however long the work takes.
_prog2 = os.path.join(_tmp, "healthy_run.py")
io.open(_prog2, "w", encoding="utf-8").write(
    "import os, sys, time\n"
    "sys.path.insert(0, r%r)\n" % BASE +
    "sys.argv.append('--no-browser')\n"
    "import oa_cancel as c\n"
    "c._STOP_FLAG = os.path.join(r%r, 'never_written.flag')\n" % _tmp +
    "c.make_sure_the_stop_lands(grace_s=1)\n"
    "time.sleep(5)\n"
    "print('FINISHED NORMALLY')\n")
_r2 = subprocess.run([sys.executable, "-X", "utf8", _prog2],
                     capture_output=True, text=True, timeout=40)
chk("a run with no Stop pressed finishes on its own",
    "FINISHED NORMALLY" in (_r2.stdout or ""), (_r2.stdout or _r2.stderr)[-140:])
chk("  and exits cleanly", _r2.returncode == 0, str(_r2.returncode))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
