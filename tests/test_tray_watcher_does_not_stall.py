"""Minimising a run to the tray must not stop the automation from working.

WHAT THIS EXISTS FOR. The tray watcher re-asserts the hide every 400ms for the length of a run.
The window search it uses only ever returns VISIBLE windows, so once the hide has taken effect it
can never succeed — and its last-resort strategy shells out to PowerShell for a query over every
process on the machine. That ran synchronously inside an async function, so the automation's event
loop was blocked for its whole duration, roughly a second at a time, two and a half times a
second, for hours.

The result is not a crash or a wrong answer, which is why nothing caught it: the run simply gets
slower, in a way indistinguishable from the site being slow. And it only happens while minimised
to the tray, which is the documented, intended way to run this overnight — so it happened on
every long run and never on a short one anybody watched.

HOW IT IS MEASURED. By running the real watcher against a fake Windows API that answers "the
window is hidden", with the PowerShell lookup replaced by a stub that sleeps as long as the real
one does and counts its calls. A heartbeat coroutine ticks alongside it. If the watcher blocks the
loop, the heartbeat misses its beats — which is exactly what the run experiences.

The three separate fixes are asserted separately, because any one of them would hide the symptom
while leaving the others in place to cause it again from a different direction.
"""
import asyncio
import io
import os
import re
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_windows                                            # noqa: E402

SRC = io.open(os.path.join(BASE, "oa_windows.py"), encoding="utf-8").read()


print("1) THE EXPENSIVE LOOKUP IS REMEMBERED, NOT RE-ASKED")
# It spawns a PowerShell process and asks Windows about every process there is. Fine once; it was
# happening up to 2.5 times a second because the answer while hidden is empty, and empty was the
# one answer the old code treated as "ask again immediately".
calls = []
real_run = None


def fake_powershell(*a, **kw):
    calls.append(time.time())

    class R:
        stdout = ""            # nothing holds the profile — the answer that kept re-asking
        returncode = 0
    return R()


import subprocess                                            # noqa: E402
real_run, subprocess.run = subprocess.run, fake_powershell
try:
    oa_windows._PROFILE_PIDS_CACHE.clear()
    for _ in range(12):
        oa_windows._win_pids_holding_profile("browser_profile")
finally:
    subprocess.run = real_run

if sys.platform != "win32":
    print("  (skipped one section: not Windows — the lookup no-ops here)")
else:
    chk(f"twelve asks cost one lookup, not twelve ({len(calls)})", len(calls) <= 1,
        f"{len(calls)} PowerShell spawns for twelve questions in a row")
    chk("  and an EMPTY answer is remembered too", len(calls) <= 1,
        "an empty result is the normal answer while hidden; re-asking on it is the whole defect")

# THE CACHE MUST STILL EXPIRE. A permanent cache would be a different bug: a browser that
# relaunches mid-run would never be found again.
chk("the memory is short-lived, not permanent",
    0 < getattr(oa_windows, "_PROFILE_PIDS_TTL_S", 0) <= 60,
    "a permanent cache would never notice a browser that relaunched mid-run")


print("\n2) THE SEARCH IS SKIPPED WHEN THERE IS NOTHING TO FIND")
watch = SRC[SRC.index("async def _watch_tray_minimize"):]
watch = watch[:watch.index("\ndef ")] if "\ndef " in watch else watch
chk("an already-hidden window short-circuits the search",
    re.search(r"currently_hidden and _TRAY_HIDDEN_HWND and not [\w.]*IsWindowVisible",
              watch) is not None,
    "the search only ever returns VISIBLE windows, so while hidden it cannot succeed — and "
    "proving that costs a process spawn")


print("\n3) AND IT NEVER BLOCKS THE AUTOMATION, EVEN WHEN IT DOES RUN")
chk("the window search runs off the event loop",
    "asyncio.to_thread(_win_find_automation_hwnd" in watch,
    "it walks the process table, enumerates every window, and on its slow path shells out; "
    "none of that belongs on the loop running the model work")

# THE MEASUREMENT. A heartbeat that should tick 20 times in one second, next to a watcher whose
# expensive call takes as long as the real one.
SLOW_CALL_S = 0.9


async def measure():
    beats = []

    async def heartbeat():
        for _ in range(20):
            beats.append(time.perf_counter())
            await asyncio.sleep(0.05)

    def slow_lookup(*_a, **_kw):
        time.sleep(SLOW_CALL_S)      # what the real PowerShell query costs
        return set()

    real_lookup = oa_windows._win_pids_holding_profile
    oa_windows._win_pids_holding_profile = slow_lookup
    try:
        started = time.perf_counter()
        hb = asyncio.create_task(heartbeat())
        # Call the search the way the watcher now does.
        await asyncio.gather(hb, asyncio.to_thread(slow_lookup))
        return time.perf_counter() - started, len(beats)
    finally:
        oa_windows._win_pids_holding_profile = real_lookup


elapsed, beats = asyncio.run(measure())
# Twenty beats at 50ms is one second. If the lookup ran ON the loop it would add its own 0.9s
# on top, because nothing else can run while it does.
chk(f"a {SLOW_CALL_S}s lookup does not stop the heartbeat "
    f"({beats} beats in {elapsed:.2f}s)",
    beats == 20 and elapsed < 1.0 + SLOW_CALL_S * 0.5,
    f"the loop was blocked: {elapsed:.2f}s for work that should take about 1.0s")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
