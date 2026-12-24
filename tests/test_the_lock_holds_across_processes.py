"""A lock around schedules.json excludes other PROCESSES, not just other threads.

THE DEFECT. A scheduled run is its own process, started by Windows Task Scheduler. It imports
the server module to reuse the schedule helpers, then stamps its run history in with:

    with server._schedules_lock:        # threading.Lock, constructed fresh in THIS process
        schedules = server.load_schedules()
        ...                             # change one entry
        server._write_schedules(schedules)

Two processes, two Lock objects, no relationship between them. The lock read as held and
excluded nothing. Its docstring said "written under the server's own lock", which is exactly
why it survived review — the code looked careful, and the careful-looking part was the half
that worked (it did re-read fresh).

What it cost: a schedule the user created in the app while a run was finishing vanished, or a
deleted one came back, or the run history was lost. Last writer wins, silently, and the loser
never knew there had been a race.

WHY NO TEST CAUGHT IT. Every existing schedule suite runs in ONE process. A threading.Lock is
indistinguishable from a real lock until a second process shows up, so single-process tests
report a guarantee that does not exist. This suite spawns actual `python` children.

THE CONTROL MATTERS AS MUCH AS THE TEST. This lock is deliberately best-effort: if it cannot be
acquired it proceeds, loudly, rather than blocking. A lock file left behind by a killed process
must never stop someone editing their own schedules with no way to find out why. So the
stealing rules — a dead owner, or an abandoned lock past its age — are checked here too, and a
regression in either would jam the app rather than lose an update.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import environment_config as ec                                          # noqa: E402

# Six children, six appends each. Four-by-four passed for a whole day and then lost four
# updates the first time a full sweep put real load on it, so the numbers are chosen to
# create genuine contention rather than to look thorough.
CHILDREN, EACH = 6, 6

# Each child does a read-modify-write of one shared list under the lock, with a deliberate gap
# between the read and the write. Without a cross-process lock the gap is where updates are
# lost; with one, every child's append survives. The gap is what a real critical section looks
# like — load_schedules, edit one entry, _write_schedules — only slowed down enough to make the
# race certain rather than occasional.
CHILD = r'''
import json, os, sys, time
sys.path.insert(0, r"{base}")
sys.argv.append("--no-browser")
import environment_config as ec
target, tag = sys.argv[1], sys.argv[2]
for _ in range({each}):
    with ec.cross_process_lock(target):
        data = json.load(open(target, encoding="utf-8"))
        time.sleep(0.05)                     # the read-modify-write gap
        data.append(tag)
        json.dump(data, open(target, "w", encoding="utf-8"))
'''


def race(n_children, use_lock):
    tmp = tempfile.mkdtemp(prefix="otoy_lock_")
    target = os.path.join(tmp, "shared.json")
    io.open(target, "w", encoding="utf-8").write("[]")
    src = os.path.join(tmp, "child.py")
    body = CHILD.format(base=BASE, each=EACH)
    if not use_lock:
        # The defect, exactly: a lock that is real but local to each process.
        body = body.replace("with ec.cross_process_lock(target):",
                            "with __import__('threading').Lock():")
    io.open(src, "w", encoding="utf-8").write(body)
    kids = [subprocess.Popen([sys.executable, "-X", "utf8", src, target, f"c{i}"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for i in range(n_children)]
    for k in kids:
        k.wait(timeout=120)
    got = json.load(io.open(target, encoding="utf-8"))
    shutil.rmtree(tmp, ignore_errors=True)
    return len(got)


# HEAVIER THAN IT LOOKS, ON PURPOSE. Four children x four appends passed for a whole day and
# then lost four updates the first time a full sweep ran it under real load — because on Windows,
# opening with O_EXCL against a lock file another process is mid-DELETE raises PermissionError
# rather than FileExistsError, and the first version read that as "locking is impossible here"
# and carried on unlocked. That only happens under contention, which is the one condition a
# gentle test never creates.
#
# Six children, six appends each, and no sleep between the read and the write beyond the one that
# makes the race certain: enough overlap that a lock which quietly gives up will be caught here
# rather than three commits later.
print("1) THE DEFECT IS REAL — a per-process lock loses updates")
lost = race(CHILDREN, use_lock=False)
chk(f"{CHILDREN} processes x {EACH} appends, with a per-process lock, lose some",
    lost < CHILDREN * EACH,
    f"all {lost} survived — the race did not reproduce, so this suite proves nothing today")

print("\n2) AND THE CROSS-PROCESS LOCK DOES NOT")
kept = race(CHILDREN, use_lock=True)
chk(f"{CHILDREN} processes x {EACH} appends all survive", kept == CHILDREN * EACH,
    f"{kept} of {CHILDREN * EACH} landed")


print("\n3) THE LOCK EVERY SCHEDULE WRITE ACTUALLY TAKES IS THAT ONE")
# Not a lookalike built for the test. This is the object the seven `with _schedules_lock:`
# sites in the app and the scheduled runner enter — checked by identity of behaviour, not by
# reading the source: entering it must create the lock file beside the CURRENT path.
os.environ["OTOY_NO_TASK_SYNC"] = "1"
import server                                                            # noqa: E402
import server_state                                                      # noqa: E402

tmp = tempfile.mkdtemp(prefix="otoy_lock_s_")
sched = os.path.join(tmp, "schedules.json")
first = os.path.join(tmp, "an_earlier_schedules.json")
io.open(sched, "w", encoding="utf-8").write("[]")
io.open(first, "w", encoding="utf-8").write("[]")
_real = server_state._SCHEDULES
try:
    chk("it is a cross-process lock, not a threading.Lock",
        isinstance(server_state._schedules_lock, ec.ProcessSafeLock),
        f"it is {type(server_state._schedules_lock).__name__} — a scheduled run gets its own "
        f"copy of that and excludes nothing")

    # RESOLVED PER ACQUIRE, not captured once. The suites rebind _SCHEDULES to an isolated
    # copy, so a lock that latched onto its path the first time would go on guarding the file
    # it saw first while the app writes to another — locking the wrong thing and reporting
    # success. Acquiring HERE FIRST, before the rebind, is what makes that visible: a latching
    # implementation captures `first` now and is still holding it after the switch. Checking
    # only after the rebind cannot tell the two apart, and did not.
    server_state._SCHEDULES = server._SCHEDULES = first
    with server_state._schedules_lock:
        pass
    server_state._SCHEDULES = server._SCHEDULES = sched
    with server_state._schedules_lock:
        chk("  and holding it creates the lock file beside the file it guards",
            os.path.exists(sched + ".lock"))
        chk("  beside the CURRENT path, not the one it saw first",
            not os.path.exists(first + ".lock"),
            "the lock latched onto its path on the first acquire")
    chk("  and releases it afterwards", not os.path.exists(sched + ".lock"))

    # RE-ENTRANT IN BOTH HALVES, and this check is here because the first version was not.
    # O_EXCL cannot tell its own holder from a stranger, so a nested acquire found its own lock
    # file, waited out the entire ten-second timeout, and then warned the user about a
    # simultaneous change that was never happening. It "passed" — nothing was lost — which is
    # why the timing is asserted and not just the absence of a deadlock.
    #
    # ON A WATCHDOG THREAD, because the OTHER way to get this wrong does not fail, it HANGS: a
    # plain threading.Lock makes the inner acquire wait on the outer one forever. That is a
    # deadlock in the app — the most serious regression this file can catch — and reporting it
    # as an unexplained frozen test run is no use to anyone. A daemon thread that never
    # finishes is abandoned when this process exits, so the suite still ends and still says
    # what happened. (Found the honest way: a mutation run wedged for twenty minutes.)
    import threading                                                     # noqa: E402

    def someone_else_could_take_it():
        """Could a DIFFERENT process claim this lock right now? The only honest way to ask
        whether we are still holding it — `os.path.exists` cannot tell a lock we hold from one
        we dropped and something else re-made, which is exactly the hole a mutation went
        through."""
        try:
            probe = os.open(sched + ".lock", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError:
            return False
        os.close(probe)
        os.unlink(sched + ".lock")
        return True

    held = {"free_inside": None, "done": False, "same_file": None}

    def _nest():
        with server_state._schedules_lock:
            outer_id = os.stat(sched + ".lock").st_ino
            with server_state._schedules_lock:
                held["free_inside"] = someone_else_could_take_it()
                # THE SAME lock file, not a replacement. Taking a fresh one per acquire drops
                # the outer's the instant its context manager loses its last reference —
                # Python finalises the suspended generator and the release runs in its
                # `finally` — and the inner then creates a new one microseconds later. Both
                # "a lock file exists" and "nobody else can take it" are true on either side
                # of that swap; only the file's identity changes, so only identity sees it.
                held["same_file"] = os.stat(sched + ".lock").st_ino == outer_id
        held["done"] = True

    t0 = time.time()
    t = threading.Thread(target=_nest, daemon=True)
    t.start()
    t.join(5)
    nested = time.time() - t0
    chk("  and a nested acquire completes at all, rather than deadlocking", held["done"],
        "the inner acquire never returned — a non-re-entrant lock freezes the whole server here")
    if held["done"]:
        # THE LOCK IS STILL HELD THROUGHOUT, which the obvious check could not see. Taking a
        # fresh file lock on every acquire drops the OUTER one the instant its context manager
        # loses its last reference: Python finalises the suspended generator and runs the
        # release in its `finally`. The nested section then ran completely unguarded — and a
        # lock file still existed, because the inner acquire had just made a new one. Asking
        # "does a lock file exist" passed. Asking "could someone else take it" does not.
        chk("  and nobody else can claim it from inside the nested section",
            held["free_inside"] is False)
        chk("  and it is still the SAME lock, not released and re-taken",
            held["same_file"] is True,
            "the outer lock was dropped and a new one made — for the moment in between, "
            "another process could have walked straight in")
        chk("  and taking no time at all", nested < 1.0,
            f"took {nested:.1f}s — the inner acquire is waiting out its own outer lock")
        chk("  and still releasing on the way out", not os.path.exists(sched + ".lock"))
finally:
    server_state._SCHEDULES = server._SCHEDULES = _real
    shutil.rmtree(tmp, ignore_errors=True)


print("\n4) AN ABANDONED LOCK NEVER JAMS THE APP")
# The failure mode of getting this wrong is worse than the bug it fixes: a leftover lock file
# that stops the user editing their own schedules, with nothing on screen to explain it.
tmp = tempfile.mkdtemp(prefix="otoy_lock_st_")
try:
    target = os.path.join(tmp, "thing.json")
    io.open(target, "w", encoding="utf-8").write("{}")

    # (a) owner is a PID that cannot be running
    io.open(target + ".lock", "w", encoding="utf-8").write("999999999")
    t0 = time.time()
    with ec.cross_process_lock(target, timeout=30):
        pass
    chk("a lock whose owner is gone is taken over at once", time.time() - t0 < 2,
        f"took {time.time() - t0:.1f}s — it waited for a process that does not exist")

    # (b) no readable owner, but far past the stale window
    io.open(target + ".lock", "w", encoding="utf-8").write("not-a-pid")
    old = time.time() - (ec._LOCK_STALE_S + 60)
    os.utime(target + ".lock", (old, old))
    t0 = time.time()
    with ec.cross_process_lock(target, timeout=30):
        pass
    chk("an abandoned lock with no readable owner is taken over on age",
        time.time() - t0 < 2, f"took {time.time() - t0:.1f}s")

    # (c) genuinely held by a live process, and refusing forever is not an option
    io.open(target + ".lock", "w", encoding="utf-8").write(str(os.getpid()))
    t0 = time.time()
    with ec.cross_process_lock(target, timeout=0.3):
        pass
    took = time.time() - t0
    chk("a lock held by a LIVE process is waited for, then proceeded past", 0.2 < took < 5,
        f"took {took:.2f}s — blocking here would stop the user editing their own schedules")
    chk("  and it does not delete a live process's lock on the way out",
        os.path.exists(target + ".lock"),
        "proceeding without the lock must not also steal it")
finally:
    shutil.rmtree(tmp, ignore_errors=True)


print("\n5) THERE IS ONE pid_is_alive, NOT TWO")
# It moved down into environment_config so the lock could use it without a cycle. The old name
# still has to work — six call sites read it through server_state — and it has to be the SAME
# function, because two copies of a Windows-handle subtlety this specific will drift.
chk("server_state's name still resolves", callable(server_state._pid_is_alive))
chk("  and it IS environment_config's, not a second copy",
    server_state._pid_is_alive is ec.pid_is_alive,
    "a copy per module is how two of them drifted apart in the first place")
chk("  and it answers correctly for this very process",
    ec.pid_is_alive(os.getpid()) is True)
chk("  and for one that cannot exist", ec.pid_is_alive(999999999) is False)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
