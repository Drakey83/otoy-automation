"""The edit round must not lose a verification pass to a profile the main run still holds.

The failure, from a closed-app scheduled run that reported 5 successes and verified none:

    edit-test browser launch attempt 1/6 failed (… "Opening in existing browser session")
    … 6/6 failed
    edit-test couldn't get a stable browser after 6 tries — ending edit verification cleanly

The main run's Chrome was still holding the profile. The wait before it keyed off the main
run's browser MARKER, which is cleared before Chrome actually exits, so the wait returned
while the lock was still held and six five-second retries then ran out against it.

This test uses a REAL browser holding a REAL profile — not a mock — because the thing that
broke was a genuine OS-level lock, and a mocked version of it would have passed while the
bug shipped.
"""
import os, shutil, sys, tempfile, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import otoy_automation as oa
from playwright.sync_api import sync_playwright

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# A throwaway profile — never the real browser_profile, which holds a live signed-in
# session and is not ours to disturb.
PROFILE = tempfile.mkdtemp(prefix="otoy_lock_probe_")

print("1) a profile nothing holds is free immediately (no cost to the normal case)")
t0 = time.time()
free = oa._wait_for_profile_free(PROFILE, timeout=10)
dt = time.time() - t0
chk("reports free", free is True)
chk(f"and returns fast ({dt:.1f}s)", dt < 5, f"{dt:.1f}s — this runs on every edit round")

print("\n2) a profile a real browser IS holding is detected, and waited out")
with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(PROFILE, headless=True)
    ctx.new_page()

    # A nested sync_playwright() here raised a Playwright API-misuse error rather than the
    # profile lock, so it "passed" for entirely the wrong reason and proved nothing. Dropped
    # rather than left in looking like evidence. What matters is below and is real: a live
    # browser is holding this profile, and the wait must see it.

    # The holder is alive, so the wait must NOT report free.
    t0 = time.time()
    free_while_held = oa._wait_for_profile_free(PROFILE, timeout=6)
    held_wait = time.time() - t0
    chk("does not report free while a browser holds it",
        free_while_held is False or held_wait >= 6,
        f"free={free_while_held} after {held_wait:.1f}s")
    chk("it actually waited rather than returning instantly", held_wait >= 6, f"{held_wait:.1f}s")

    # Now release it the way a finished main run does, mid-wait, and confirm the wait
    # returns as soon as the lock clears instead of running out of attempts.
    def _release_soon():
        time.sleep(4)
        try: ctx.close()
        except Exception: pass

    threading.Thread(target=_release_soon, daemon=True).start()
    t0 = time.time()
    freed = oa._wait_for_profile_free(PROFILE, timeout=120)
    took = time.time() - t0
    chk("returns free once the holder exits", freed is True, f"freed={freed}")
    chk(f"and does so promptly after release ({took:.0f}s)", took < 40, f"{took:.0f}s")
    # The old code gave up at 30s. A release that takes longer than that must now survive.
    print("     (the old loop gave up at 30s; this waits up to 180s)")

print("\n3) the edit round waits for the profile, not just the marker file")
# THE ENGINE IS TWO FILES. main_edit_test moved into oa_edit_round.py on 13 August and this line
# went on reading only the file it used to be in — so `.index()` raised and this suite has been
# RED ever since, unnoticed, because it starts a browser and the commit gate runs --fast.
#
# The qualifier comes off because the moved code reaches the engine as `_oa.thing`: the same call
# to the same function should not read as a change.
src = (open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
       + open(os.path.join(BASE, "oa_edit_round.py"), encoding="utf-8").read()).replace("_oa.", "")
i = src.index("async def main_edit_test")
body = src[i:i + 30000]
chk("main_edit_test calls the profile-free wait", "_wait_for_profile_free" in body)
chk("it waits BEFORE the launch retry loop",
    body.index("_wait_for_profile_free") < body.index("open_a_browser_for("))   # the shared bring-up since E17
chk("the marker wait is still there too (belt and braces)", "MAIN_BROWSER_FLAG" in body)

try:
    shutil.rmtree(PROFILE, ignore_errors=True)
except Exception:
    pass

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
