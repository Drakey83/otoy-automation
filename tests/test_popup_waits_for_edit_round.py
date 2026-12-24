"""With Edit Verification on, the completion popup must wait for BOTH halves — always.

THE FAILURE: a scheduled run with Edit Verification, started while the app was already open,
popped "all succeeded" the moment the FIRST half finished.

CAUSE: the dashboard decided whether a second half was coming from the app's own Edit
Verification toggle. A scheduled run carries that setting on the SCHEDULE and never touches
the toggle, so with the toggle off the dashboard believed the run had ended. Worse, the FINAL
announcement was gated the same way — so such a run got the early popup and then no proper
one at all.

The run itself is the only thing that knows, so it now says so: the runner sets
OTOY_EDIT_ROUND_FOLLOWS for a schedule that asked for it, the run persists
edit_round_follows into run_log.json, and the dashboard reads that alongside the toggle.

The user's rule, verbatim: "whenever there is a edit verification no success pop up should pop
up until after both runs have completed no matter what the app was doing before it started or
if it is a scheduled run or not".
"""
import os, re, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return open(os.path.join(BASE, p), encoding="utf-8").read()


print("1) a scheduled run tells the main half that an edit round follows")
rs = read("run_scheduled.py")
chk("the runner sets the marker", 'env["OTOY_EDIT_ROUND_FOLLOWS"] = "1"' in rs)
chk("only when the schedule asked for it",
    'sched.get("editVerification") is True' in rs.split('OTOY_EDIT_ROUND_FOLLOWS')[0][-400:])
# It must be set before the main child is launched, or the child never sees it.
i = rs.index('env["OTOY_EDIT_ROUND_FOLLOWS"]')
chk("set before the main run is launched",
    i < rs.index("proc = subprocess.Popen(cmd"))

print("\n2) the run records it where the dashboard can see it")
# The Dashboard and the run log moved to oa_dashboard.py — the marker this checks is
# written there now.
oa = read("oa_dashboard.py")
chk("the Dashboard reads the marker",
    'self.edit_round_follows = _os.environ.get("OTOY_EDIT_ROUND_FOLLOWS") == "1"' in oa)
chk("and writes it into the run log", "'edit_round_follows': self.edit_round_follows," in oa)

print("\n3) the dashboard exposes it")
chk("run-log field is typed", "edit_round_follows?: boolean" in read("frontend/src/types.ts"))
chk("progress field is typed", "editRoundFollows: boolean" in read("frontend/src/types.ts"))
chk("and is read from the log",
    "editRoundFollows: log?.edit_round_follows === true," in read("frontend/src/hooks/useRunProgress.ts"))

print("\n4) BOTH popup gates respect it, not just the toggle")
app = read("frontend/src/App.tsx")
# The plain-run branch runs only when no round is coming - one effect since C28, so the
# early return became the branch condition; the announce it guards sits inside that branch.
# Sliced between two CODE lines (the branch's opening and the edit branch's first statement),
# never a comment - the hollow-assertion suite is right that a comment can be reworded.
_plain = app[app.index("if (!editMode) {"):app.index("if (hasSeenRunningRef.current &&")]
# Comment lines dropped before looking at the tail: a twelve-line note sits between the branch's
# closing brace and the edit branch's first statement, and a note is not what ends the branch.
_plain_code = re.sub(r"^\s*//.*\n?", "", _plain, flags=re.M).rstrip()
chk("the non-edit popup defers when a round follows",
    "announceRun(progress.startTime ?? ''" in _plain_code and _plain_code.endswith("return\n    }"),
    "gating on the toggle alone is what popped at half time")
# The "is a round coming" test used by the completion branch.
chk("the completion check considers the run's own flag",
    "(editVerificationEnabled || progress.editRoundFollows)" in app)
# The FINAL announcement, after the edit round — must not be skipped for a scheduled run.
chk("the final both-rounds popup still fires for a scheduled run",
    "const editMode = editVerificationEnabled || progress.editRoundFollows" in app
    and "if (!editMode) {" in app,
    "otherwise a scheduled edit run gets no completion popup at all")

print("\n5) the flag is part of the completion effect's dependencies (one effect since C28)")
chk("it is listed as a dependency", app.count("progress.editRoundFollows, announceRun") >= 1,
    "a missed dependency means the gate reads a stale value")

print("\n6) nothing announces at half time when a round is coming")
# The condition is: phase complete AND not editRoundComing. Confirm the ordering holds.
seg = app[app.index("const editRoundComing"):]
seg = seg[:seg.index("}, [progress.phase")]
chk("the popup requires no round to be coming", "&& !editRoundComing" in seg)
chk("it only counts CONFIRMED successes as work to re-run",
    "progress.confirmedSucceeded > 0" in seg,
    "an edit round only re-runs confirmed successes, so zero means nothing follows")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
