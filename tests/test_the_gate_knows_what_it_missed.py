"""The sweep never claims to have covered code it did not look at.

Three ways it was claiming more than it had checked, all in the one mechanism whose entire job
is managing that blind spot:

  1. A SECTION skipped inside a passing suite still earned the full coverage stamp. Only a
     whole-suite `SUITE SKIPPED` withheld it. Four suites leave a section out on a machine that
     lacks something — no built stylesheet, no catalogue on disk, not Windows — and each hole is
     real: the badge suite's skipped section is the one that reads the BUILT stylesheet, so on a
     machine that has not run build.bat the interface rules go unchecked and the stamp says
     otherwise.

  2. THE FLOOR was 30 suites in fast mode and 50 in a full sweep, against 122 and 146 actually
     running. Ninety could have stopped being discovered — a mistyped path, a widened
     SKIP_PREFIX, the wrong working directory — and the sweep would have reported success. The
     comment above that number describes this exact failure as the reason the floor exists.

  3. THE WATCH-SET that decides whether the browser suites are stale knew about Python and the
     interface source and nothing else. Editing the Rust shell, installer.nsi, a .bat entry
     point or package.json created NO coverage debt, while every one of them decides what the
     window is. This project has been bitten there specifically — installer.nsi is what ships
     rather than Tauri's own hooks, a NSIS-to-PowerShell string can fail silently, and Windows
     11 hides a new tray icon by default. Three shell-and-packaging defects that no Python file
     could have warned about.

AND THE TWO COPIES MUST AGREE. run_all decides what creates debt; verify_deploy decides whether
a deploy is covered. They are separate files with the same job, and a list that lives twice
drifts — so the last section compares them rather than trusting them.
"""
import io
import os
import sys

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


print("1) A SECTION LEFT OUT OF A PASSING SUITE WITHHOLDS THE COVERAGE STAMP")
# DRIVEN, NOT READ. run_all's own rule is imported and applied to results rows built here — one
# clean pass, one pass that left a section out — so this exercises the real expression rather
# than searching the file for a word. Reading the source would pass just as happily against code
# that computed `partial` and then ignored it, which is the shape of the bug being fixed.
#
# The results row is (name, passed, seconds, detail, skipped); `detail` is where a passing
# suite's "(skipped one section: ...)" line now lands, and that plumbing is half the fix — for a
# green suite `detail` used to hold only FAIL lines, so the marker never arrived anywhere.
import importlib.util                                                    # noqa: E402
_spec = importlib.util.spec_from_file_location("_ra", os.path.join(BASE, "tests", "run_all.py"))
_ra = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ra)
run_src = io.open(os.path.join(BASE, "tests", "run_all.py"), encoding="utf-8").read()

partial_from = _ra._left_a_section_out

CLEAN = [("test_a", True, 1.0, [], False)]
LEFT_OUT = [("test_a", True, 1.0, [], False),
            ("test_b", True, 1.0,
             ["(skipped one section: no built stylesheet found (run build.bat))"], False)]
chk("a clean sweep reports nothing partial", partial_from(CLEAN) == [], partial_from(CLEAN))
chk("a suite that left a section out is noticed", partial_from(LEFT_OUT) == ["test_b"],
    partial_from(LEFT_OUT))
# NEITHER OF THE OTHER TWO CATEGORIES IS COUNTED TWICE. `skips` and `bad` already withhold the
# stamp on their own, and a suite listed under two headings reads as two separate problems to
# whoever is trying to work out what went wrong.
chk("  and a whole-suite skip is not counted twice",
    partial_from([("test_c", False, 1.0, ["no playwright"], True)]) == [])
chk("  nor is a suite that FAILED and also left a section out",
    partial_from([("test_d", False, 1.0,
                   ["FAIL something", "(skipped one section: no catalogue)"], False)]) == [],
    "a red suite is already the reason the stamp is withheld; naming it again here says "
    "there were two problems when there was one")

chk("  and the stamp is gated on it alongside the other two",
    "not bad and not skips and not partial" in run_src,
    "computed and then ignored, which is the same as not computing it")
chk("  and a passing suite's section skips reach `detail` at all",
    "elif passed:" in run_src
    and "skipped one section" in run_src.split("elif passed:")[1][:300],
    "detail keeps only FAIL lines for a green suite, so the marker never arrives")


print("\n2) THE FLOOR IS A REAL COUNT, NOT A FORMALITY")
import importlib.util                                                    # noqa: E402
import re                                                                # noqa: E402
import subprocess                                                        # noqa: E402
run_src = io.open(os.path.join(BASE, "tests", "run_all.py"), encoding="utf-8").read()
m = re.search(r"MIN_SUITES = (\d+) if fast else (\d+)", run_src)
chk("the floor is stated in one place", bool(m))

spec = importlib.util.spec_from_file_location("_ra", os.path.join(BASE, "tests", "run_all.py"))
_ra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(_ra)

if m:
    fast_floor, full_floor = int(m.group(1)), int(m.group(2))
    suites = sorted(f for f in _ra.HERE.glob("*.py") if not f.name.startswith(_ra.SKIP_PREFIX))
    real = len(suites)
    chk(f"the full-sweep floor is close to what actually runs ({full_floor} vs {real})",
        real - 12 <= full_floor <= real,
        f"{real} suites exist and the floor is {full_floor} — "
        f"{max(0, real - full_floor)} could vanish unnoticed")

    # THE FAST FLOOR IS MEASURED NOW, NOT GUESSED, and the guess had already gone wrong. It used
    # to be "within thirty of the full floor", which is a guess about how many suites drive a
    # browser; forty are deferred today, so the floor was raised to 191 by counting new suites
    # while only 190 run in fast mode — a floor ABOVE what runs, which makes --fast refuse to
    # report success on a sweep where nothing is wrong. So this asks run_all itself which suites
    # it would keep, by its own two rules, and holds the floor against that count.
    timed = _ra._known_durations()

    def in_the_fast_set(f):
        if not _ra.starts_a_browser(f):
            return True
        if _ra.shares_the_app_profile(f):
            return False
        took = timed.get(f.stem)
        return took is None or took <= _ra.COMMIT_BUDGET_S

    fast_real = sum(1 for f in suites if in_the_fast_set(f))
    chk(f"and the fast floor is close to the fast set ({fast_floor} vs {fast_real})",
        fast_real - 12 <= fast_floor <= fast_real,
        f"{fast_real} suites run in fast mode and the floor is {fast_floor} — "
        + ("above what runs, so every fast sweep refuses" if fast_floor > fast_real
           else f"{fast_real - fast_floor} could vanish unnoticed"))
    # AND THE FAST SET IS STILL MOST OF THE SUITES, which is what the old constant was really
    # asserting. Deriving the floor from run_all's own choice would otherwise let a bug that
    # deferred nearly everything pull the floor down with it and stay green — the floor would
    # keep matching a fast set that had quietly become a handful.
    chk(f"  and fast mode still covers most of them ({fast_real} of {real})",
        fast_real >= real * 0.7,
        "fast defers the browser suites, but not most of the sweep — a commit is being blessed "
        "by a fraction of it")
    # A LITTLE SLACK, ON PURPOSE, and this is the one number here that is not an exact ratchet:
    # it moves whenever anybody adds a suite, and a floor that goes red on a good change gets
    # raised without being read. What it must never do is leave room for ninety.
    chk("  and the slack is small enough to be a floor", real - full_floor <= 12,
        f"{real - full_floor} suites of slack is not a floor, it is a formality")

# SINGLE-SUITE MODE IS EXEMPT (D13, 2026-09-10). `run_all.py <name>` runs one suite on purpose; the
# floor of hundreds made that documented mode exit 1 every time, so nobody could use it to report
# one suite green.
chk("the floor does not apply when suites were named on the command line",
    re.search(r"if len\(results\) < MIN_SUITES and not only:", run_src) is not None,
    "a floor applied in single-suite mode makes `run_all.py <name>` always fail")
# AND IT MUST NOT STAMP THE SWEEP (D21, 2026-09-11). A named-suite run has fast=False, so it
# reached the full-sweep branch of _record_coverage and wrote `when` and `source_mtime` after ONE
# suite. The live run just below is itself in the fast set, so every commit refreshed the stamp:
# the deferred browser suites could never be reported stale and verify_deploy said "every suite,
# browser ones included, has passed against exactly this code" on the strength of one. Read the
# real stamp either side of the real run — the claim is behavioural, so the check is too.
import json                                                              # noqa: E402

_stamp_path = os.path.join(BASE, "tests", ".last_full_sweep.json")


def _stamp_now():
    try:
        return json.loads(io.open(_stamp_path, encoding="utf-8").read())
    except (OSError, ValueError):
        return {}


_before = _stamp_now()
_one = subprocess.run([sys.executable, "-X", "utf8", os.path.join(BASE, "tests", "run_all.py"),
                       "test_a_slack_report_that_fails_says_so"],
                      capture_output=True, text=True, encoding="utf-8", errors="replace",
                      cwd=BASE, timeout=180)
_after = _stamp_now()
chk("  live: naming one fast suite exits 0 when it passes",
    _one.returncode == 0 and "1/1 suites passed" in (_one.stdout or ""),
    (_one.returncode, (_one.stdout or "")[-200:]))
chk("  and that run does NOT move the full-sweep stamp",
    _before.get("when") == _after.get("when")
    and _before.get("source_mtime") == _after.get("source_mtime"),
    f"when {_before.get('when')} -> {_after.get('when')}, "
    f"source_mtime {_before.get('source_mtime')} -> {_after.get('source_mtime')}")
# Deliberately not asserted here: that the named run still recorded its own duration. It does —
# _record_coverage always merges timings — but _known_durations() carries the previous value
# forward, so the assertion passes even when the run contributes nothing. A check whose mutation
# cannot be made to go red is a check that is not being made.


print("\n3) THE WATCH-SET COVERS WHAT DECIDES WHAT THE WINDOW IS")
# _ra is the run_all module loaded in section 2 — loading it twice would just be two copies of
# the same file disagreeing about nothing.
watched = {os.path.relpath(str(p), BASE).replace("\\", "/") for p in _ra._source_files()}

MUST = {
    "build.bat": "the script the shortcut runs",
    "installer.nsi": "what actually ships — not Tauri's own hooks",
    "frontend/src-tauri/src/main.rs": "the window, the tray icon, the chrome",
    "frontend/package.json": "what the interface is built from",
}
for path, why in sorted(MUST.items()):
    if not os.path.exists(os.path.join(BASE, path)):
        continue
    chk(f"{path} creates coverage debt — {why}", path in watched,
        "editing it leaves the sweep still claiming the browser suites covered this code")

chk("build output is not watched", not any("/target/" in w for w in watched),
    "src-tauri/target is thousands of compiled files and none of them are source")


print("\n4) AND THE DEPLOY GATE WATCHES THE SAME THINGS")
# Two files, one job, and a list that lives twice drifts. verify_deploy decides whether a
# deploy is covered; run_all decides whether a change creates debt. A file watched by one and
# not the other means a deploy can be blessed on evidence the sweep never gathered.
spec2 = importlib.util.spec_from_file_location("_vd", os.path.join(BASE, "verify_deploy.py"))
_vd = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(_vd)
deploy_watched = {os.path.relpath(p, BASE).replace("\\", "/") for p in _vd._source_paths()}

only_sweep = sorted(watched - deploy_watched)
only_deploy = sorted(deploy_watched - watched)
chk(f"neither gate watches something the other ignores "
    f"({len(only_sweep)} / {len(only_deploy)})",
    not only_sweep and not only_deploy,
    f"only the sweep: {only_sweep[:6]}; only the deploy gate: {only_deploy[:6]}")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
