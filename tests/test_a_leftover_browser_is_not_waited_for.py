"""A browser nobody owns is closed at once, not waited out for three minutes.

WHAT HAPPENED, three times in one night. Test runs of the engine were killed from the outside;
killing the python parent does not close the Chromium it launched, so a browser was left holding
`browser_profile` with nothing running behind it. The edit round then waited its full 180-second
timeout for "the main run's browser to release the profile" — there was no main run — and reported
a failure that looked like a defect in the app.

THE WAIT IS FOR A HAND-OVER, AND A HAND-OVER TAKES SECONDS. The main run's process exits and its
browser takes a moment to let go; that is the whole reason to be patient, and it is over quickly.

NOBODY THERE MEANS NOBODY IS COMING. A browser on one of our profiles is only ever launched by one
of our own programs. If none of them is running, that browser is a leftover from one that died
without closing it — a killed run, a crash, a machine that restarted — and it will hold the
profile forever. Three minutes of waiting followed by killing it anyway spends three minutes
proving something that was already true.

EXCLUDING OUR OWN PROCESS IS THE WHOLE TRICK, and the easiest thing to get wrong: the code asking
the question IS one of those programs, since the edit round runs as `otoy_automation.py
--edit-test`. Count every match and an owner is always found, so this never fires and nothing
changes.

WHY THIS IS NOT A TEST-ONLY CONVENIENCE. The same thing happens to a real user: a run that crashes
or is killed leaves a browser behind, and the next edit round then loses three minutes to it
before doing the same thing this does immediately.
"""

import io
import os
import re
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


src = io.open(os.path.join(BASE, "oa_windows.py"), encoding="utf-8").read()
fn = src[src.index("def _wait_for_profile_free"):]
fn = fn[:fn.index("\n_HIDDEN_WINDOW_X")]
code = re.sub(r"^\s*#.*$", "", fn, flags=re.M)

print("1. IT ASKS WHETHER ANYBODY IS LEFT TO LET GO")
chk("the scan reports owners as well as holders", "def _scan()" in code
    and "return held, owners" in code,
    "it only counts what holds the profile, so it cannot tell a hand-over from a leftover")
chk("  and our own programs are what counts as an owner", "_OUR_PROGRAMS" in code
    and "otoy_automation.py" in code and "open_generation.py" in code,
    "nothing identifies an owner, so every wait is either always or never shortened")

# THE ONE THAT MATTERS MOST. The caller is itself one of those programs, so counting every match
# finds an owner every time and this whole change does nothing at all.
chk("  and the asking process does not count as its own owner",
    "_os.getpid()" in code and "== me" in code,
    "the edit round runs as otoy_automation.py, so it would always find itself and always wait "
    "the full timeout — the change would be invisible rather than wrong, which is worse")

print("2. AND THE PATIENCE IS KEPT WHERE IT IS EARNED")
chk("a hand-over still gets its grace", "_HANDOVER_GRACE_S" in code,
    "it reclaims the instant it looks, so a browser that was two seconds from closing itself is "
    "killed instead — that is the race this wait exists to survive")
m = re.search(r"_HANDOVER_GRACE_S = ([0-9.]+)", code)
if m:
    chk("  and that grace is seconds, not minutes (%ss)" % m.group(1),
        4 <= float(m.group(1)) <= 30,
        "a grace this long is the original three-minute wait wearing a different name")
chk("  and an owner that IS running is still waited for",
    "and not owners" in code,
    "it reclaims whether or not a run owns the browser, which means killing a live run's browser "
    "— the one thing this must never do")
chk("  and the full timeout still ends in a reclaim",
    "closing our own leftover" in code,
    "the slow path lost its ending, so a browser held by something unidentifiable is now waited "
    "for and then simply given up on")

print("3. AND IF THE PROCESS LIST CANNOT BE READ, IT BEHAVES AS BEFORE")
# Failing to enumerate must not look like "nobody is running" — that would reclaim the profile
# out from under a live run on any machine where the query is blocked.
chk("an unreadable process list counts as an owner",
    'return [], ["cannot tell"]' in code,
    "a failed enumeration reads as an empty machine, and the next thing it does is kill the "
    "browser of a run that is very much alive")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
