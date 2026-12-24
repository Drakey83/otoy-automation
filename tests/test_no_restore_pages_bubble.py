"""No browser this app opens asks "Restore pages? Chromium didn't shut down correctly."

THE REPORT: a screenshot of that bubble sitting over the result window.

WHY IT APPEARS, and why it will keep appearing forever unless it is suppressed: every browser
this app opens is KILLED rather than closed — the app is quit, a run is cancelled, the machine
sleeps mid-generation. Chromium finds the "did not exit cleanly" marker next time and offers to
restore. It is right about the facts and useless to us: there is nothing worth restoring, and
the bubble covers exactly the page the window was opened to show.

WHAT MAKES THIS A TEST RATHER THAN A ONE-LINE FIX. It had ALREADY been fixed — for the run's
browser, in 2026-07, with a comment explaining it. Eleven other launch sites each wrote their
own argument list and none of them got it, so the bubble kept appearing on every window except
the one that had been debugged. That is the shape of the bug: not a missing flag, a missing
shared list. This file asserts the shared list exists AND that nothing bypasses it.

TWO MEASURES, ON PURPOSE:
  * the FLAGS hide the bubble (two spellings — Chromium has renamed this before, and an
    unrecognised flag is ignored, so carrying both survives the next rename);
  * marking the profile clean removes the REASON for it, which also stops the browser
    reopening whatever was on screen when it was last killed.
"""
import io
import json
import os
import re
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import browser_session as bsess  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) THE SHARED LIST CARRIES THE SUPPRESSION")
args = bsess.launch_args()
chk("the current flag name is there", "--hide-crash-restore-bubble" in args)
chk("and the older spelling too", "--disable-session-crashed-bubble" in args,
    "Chromium has renamed this before; an unrecognised flag is ignored, so both is free")
chk("the automation marker is still hidden", "--disable-blink-features=AutomationControlled" in args)
chk("no first-run walkthrough", "--no-first-run" in args)
chk("no default-browser prompt", "--no-default-browser-check" in args)

print()
print("2) IT STILL TAKES WHAT EACH CALLER NEEDS")
chk("a list of extras is appended",
    "--window-size=1500,1000" in bsess.launch_args(["--window-size=1500,1000"]))
chk("several groups at once",
    bsess.launch_args(["--a"], ["--b"])[-2:] == ["--a", "--b"])
chk("a bare string works too", "--solo" in bsess.launch_args("--solo"))
chk("empty and None are ignored", bsess.launch_args(None, [], "") == bsess.launch_args())
chk("the shared list is not mutated by a caller",
    bsess.launch_args(["--x"]) != bsess.launch_args() and "--x" not in bsess.launch_args(),
    "returning the module's own list would let one caller's extras leak into every later "
    "browser")

print()
print("3) NOTHING BYPASSES IT — the actual bug was eleven private copies")
skip = {"browser_session.py"}
offenders, launches = [], []
for f in sorted(os.listdir(BASE)):
    if not f.endswith(".py") or f in skip:
        continue
    src = io.open(os.path.join(BASE, f), encoding="utf-8").read()
    # An actual CALL, not a mention. oa_watcher.py discusses launch_persistent_context in a
    # comment about first-launch timing and never opens a browser of its own; counting it made
    # this test demand a shared list from a file with nothing to share.
    if not re.search(r"chromium\.launch\w*\(", src):
        continue
    launches.append(f)
    if "AutomationControlled" in src:
        offenders.append(f)
chk(f"every launching module found ({len(launches)})", len(launches) >= 10, launches)
chk("none writes its own argument list", not offenders,
    f"{offenders} still hand-roll args — that is how the run's browser got this fix in "
    f"2026-07 and the other eleven windows did not")
chk("and they all call the shared one",
    all("launch_args(" in io.open(os.path.join(BASE, f), encoding="utf-8").read()
        for f in launches),
    [f for f in launches
     if "launch_args(" not in io.open(os.path.join(BASE, f), encoding="utf-8").read()])

print()
print("4) THE CRASH MARKER IS CLEARED, which is the reason rather than the symptom")
sandbox = tempfile.mkdtemp(prefix="otoy_prefs_")
try:
    prof = os.path.join(sandbox, "profile")
    os.makedirs(os.path.join(prof, "Default"))
    prefs = os.path.join(prof, "Default", "Preferences")

    chk("a profile that does not exist yet is survived",
        bsess.mark_profile_clean(os.path.join(sandbox, "nope")) is False,
        "first launch has no profile — that must not stop the browser opening")

    with io.open(prefs, "w", encoding="utf-8") as f:
        json.dump({"profile": {"exit_type": "Crashed", "exited_cleanly": False},
                   "something_else": {"keep": "me"}}, f)
    chk("a crashed profile is repaired", bsess.mark_profile_clean(prof) is True)
    after = json.load(io.open(prefs, encoding="utf-8"))
    chk("it now reports a normal exit", after["profile"]["exit_type"] == "Normal")
    chk("and a clean one", after["profile"]["exited_cleanly"] is True)
    chk("the rest of the profile is untouched",
        after.get("something_else") == {"keep": "me"},
        "rewriting Preferences carelessly is how a profile — and its login — is destroyed")

    chk("an already-clean profile is left alone", bsess.mark_profile_clean(prof) is False,
        "no reason to rewrite the file on every single launch")

    with io.open(prefs, "w", encoding="utf-8") as f:
        f.write("{ this is not json")
    chk("an unreadable Preferences is survived", bsess.mark_profile_clean(prof) is False)
    chk("and it is not left half-written",
        io.open(prefs, encoding="utf-8").read() == "{ this is not json",
        "a half-written Preferences is a dead profile — the write must be atomic")
    chk("no temp file is left behind", not os.path.exists(prefs + ".tmp"))
finally:
    shutil.rmtree(sandbox, ignore_errors=True)

print()
print("5) THE WINDOW THE USER SEES CLEARS ITS OWN MARKER BEFORE OPENING")
viewer = io.open(os.path.join(BASE, "open_generation.py"), encoding="utf-8").read()
chk("the result viewer clears it", "_bsess.mark_profile_clean(VIEWER_PROFILE)" in viewer)
chk("before the browser launches",
    viewer.index("mark_profile_clean") < viewer.index("launch_persistent_context"),
    "clearing it afterwards fixes the NEXT launch and not the one in front of the user")
run = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the run's browser still has its own, older cleaner",
    "_mark_browser_profile_clean" in run,
    "left alone deliberately — it is proven, and replacing working run-path code to save a "
    "few lines is not worth the risk")

print()
print("6) THE FLAG NAME LIVES IN EXACTLY ONE PLACE")
everywhere = []
for f in sorted(os.listdir(BASE)):
    if f.endswith(".py"):
        src = io.open(os.path.join(BASE, f), encoding="utf-8").read()
        if re.search(r'"--hide-crash-restore-bubble"', src):
            everywhere.append(f)
chk("one definition, not twelve", everywhere == ["browser_session.py"], everywhere)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
