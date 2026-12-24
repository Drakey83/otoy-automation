"""A schedule must never run at a moment nobody asked for. Two separate ways it did.

Both come from the same Windows setting: StartWhenAvailable, "run as soon as possible
after a missed start".

1. A ONE-OFF WHOSE DATE HAD PASSED fired the instant it was registered - as far as
   Windows was concerned, that run was missed. Registration happens on every app start,
   so a completed one-off still sitting in the schedules file re-fired days later out of
   nowhere: it took over the visible queue, switched environment, ran nine models and
   spent credits while the user was working at the machine. They asked what had started
   it, and nothing on screen could have told them.

2. CATCH-UP ITSELF is now off, which is the second half of the same problem. It was on
   so a nightly run would not be lost when the machine was off at the appointed time.
   But a caught-up run starts at the moment the machine is next switched on - which is
   the moment somebody sits down to use it. Same ambush, on a schedule that was working
   exactly as configured. The app being closed is not a miss (Windows runs the task
   either way) and sleep is covered by WakeToRun, so the only thing catch-up rescued was
   a machine that had been switched off, and the user chose to skip those.

Uses a throwaway task id and removes it, whatever the outcome.
"""
import datetime as dt
import os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
import schedule_tasks as st  # noqa: E402
# THIS SUITE EXISTS TO TEST register() ITSELF, so it opts out of the sweep-wide block.
# `run_all.py` sets OTOY_NO_TASK_SYNC for every child because /api/save-schedule registers a real
# Windows task and does not clean up — sixty-nine of them once accumulated on the owner's machine.
# That block is checked inside register(), which is the right place, and it would make this suite
# assert nothing. The opt-in is explicit and narrower than the block, and everything created below
# uses a throwaway zz_test_* id removed in the finally at the end of this file.
os.environ["OTOY_ALLOW_TASK_REGISTER"] = "1"


ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


PAST_ID = "zz_test_past_oneoff"
FUTURE_ID = "zz_test_future_oneoff"
DAILY_ID = "zz_test_past_daily"

yesterday = (dt.datetime.now() - dt.timedelta(days=1))
tomorrow = (dt.datetime.now() + dt.timedelta(days=1))


def sched(sid, when, repeat):
    return {"id": sid, "label": "packaging probe", "env": "dev",
            "date": when.strftime("%Y-%m-%d"), "time": when.strftime("%H:%M"),
            "repeat": repeat, "source": "favorited", "enabled": True}


try:
    print("1) a one-off in the past is refused")
    ok_reg, msg = st.register(sched(PAST_ID, yesterday, "once"))
    print(f"     register said: {msg}")
    chk("registration reports success without creating a task", ok_reg)
    chk("and it says why", "past" in msg.lower(), msg)
    chk("no task was actually created",
        PAST_ID not in st.list_registered(),
        "a dead task in the list is a task that can be re-armed by a later edit")

    print("\n1b) and catch-up is off, so a missed run is skipped rather than ambushing")
    xml = st._task_xml(sched(FUTURE_ID, tomorrow, "daily"))
    chk("StartWhenAvailable is false",
        "<StartWhenAvailable>false</StartWhenAvailable>" in xml,
        "true means a run missed while the machine was OFF starts the moment it is next "
        "switched on - in front of whoever just sat down, spending credits")
    chk("but a sleeping machine is still woken",
        "<WakeToRun>true</WakeToRun>" in xml,
        "sleep is not the same as off; without this the nightly run never happens at all")
    chk("and battery does not block it",
        "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>" in xml
        and "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>" in xml,
        "Windows defaults both to true, which silently kills an unplugged laptop's run")

    print("\n2) a one-off in the future is still registered normally")
    ok_reg, msg = st.register(sched(FUTURE_ID, tomorrow, "once"))
    chk("a future one-off registers", ok_reg, msg)
    chk("and the task exists", FUTURE_ID in st.list_registered(), msg)

    print("\n3) a REPEATING schedule starting in the past is untouched")
    # Catch-up is exactly right here: a daily run whose start date has passed should
    # still fire tonight, and every night after.
    ok_reg, msg = st.register(sched(DAILY_ID, yesterday, "daily"))
    chk("a daily schedule still registers from a past start", ok_reg, msg)
    chk("and its task exists", DAILY_ID in st.list_registered(), msg)
finally:
    for sid in (PAST_ID, FUTURE_ID, DAILY_ID):
        try:
            st.remove(sid)
        except Exception:
            pass
    left = [s for s in st.list_registered() if s.startswith("zz_test_")]
    chk("every probe task was cleaned up", not left, left)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
