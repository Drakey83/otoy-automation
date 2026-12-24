"""How much of this project the suite actually executes, measured rather than assumed.

WHY THERE WAS NO NUMBER. There is no coverage tool in the repo, so "is that tested?" has only
ever been answerable by reading. That is how thousands of lines of the engine came to have no
behavioural coverage while the suite count kept rising — a suite count says how much has been
written, not how much is reached.

STDLIB ONLY, DELIBERATELY. `trace` ships with Python: no dependency, no config file, no packaging
change. It is slow and blunt, which is why this is a MEASUREMENT you run when you want the number
rather than part of the commit gate. A slow gate gets skipped, and a skipped gate is worse than
an honest report.

EACH SUITE IS TRACED IN ITS OWN PROCESS, and the first version of this got that wrong in a way
worth recording: it traced the RUNNER. The runner launches every suite as a subprocess, so the
tracer watched a parent that executes almost nothing and reported 0% for all 57 files — a number
so obviously broken it could not be believed, which is the only reason it was caught rather than
quoted. A tool that measures nothing and says so loudly is lucky; one that measures nothing and
returns a plausible number is a liability.

    python -X utf8 tests/measure_coverage.py            everything (slow — tens of minutes)
    python -X utf8 tests/measure_coverage.py oa_upload  only what that module reaches

WHAT THE NUMBER MEANS, AND WHAT IT DOES NOT. It counts executable lines reached while the
non-browser suites run. A line that runs is not a line that is CHECKED — a module imported for
one constant looks partly covered — so this is a floor on what is untested, not a claim about
what is tested. Read the never-executed list first: that part is unambiguous.
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ONLY = sys.argv[1] if len(sys.argv) > 1 else ""

BROWSER_MARKERS = ("async_playwright", "sync_playwright", "chromium.launch",
                   "launch_persistent_context", "_editround_harness")
SOURCES = sorted(f for f in os.listdir(BASE) if f.endswith(".py") and not f.startswith("test_"))


def executable_lines(path):
    """Lines that could run: not blank, not a comment, not inside a docstring.

    Deliberately crude — an exact count needs the compiler's line table, and the difference does
    not change WHICH files are at zero, which is the part worth acting on.
    """
    src = io.open(path, encoding="utf-8", errors="replace").read()
    src = re.sub(r'"""[\s\S]*?"""', '""', src)
    src = re.sub(r"'''[\s\S]*?'''", "''", src)
    return sum(1 for ln in src.splitlines()
               if ln.strip() and not ln.strip().startswith("#"))


suites = []
for fn in sorted(os.listdir(os.path.join(BASE, "tests"))):
    if not fn.startswith("test_") or not fn.endswith(".py"):
        continue
    body = io.open(os.path.join(BASE, "tests", fn), encoding="utf-8", errors="replace").read()
    if any(m in body for m in BROWSER_MARKERS):
        continue          # tracing a suite that drives a real browser costs minutes and adds little
    suites.append(fn)

print(f"Tracing {len(suites)} non-browser suites, one process each. This takes a while.\n")

coverdir = tempfile.mkdtemp(prefix="otoy_cov_")
reached = {}
for i, fn in enumerate(suites, 1):
    out = os.path.join(coverdir, fn[:-3])
    os.makedirs(out, exist_ok=True)
    subprocess.run([sys.executable, "-X", "utf8", "-m", "trace", "--count",
                    "--coverdir", out, os.path.join(BASE, "tests", fn)],
                   cwd=BASE, capture_output=True, text=True, timeout=900)
    for cover in os.listdir(out):
        if not cover.endswith(".cover"):
            continue
        # trace names a file after its module path; the last component is the module.
        mod = cover[:-len(".cover")].split(".")[-1] + ".py"
        if mod not in SOURCES:
            continue
        hit = set()
        for n, line in enumerate(io.open(os.path.join(out, cover), encoding="utf-8",
                                         errors="replace"), 1):
            if re.match(r"\s*\d+:", line):
                hit.add(n)
        reached.setdefault(mod, set()).update(hit)
    print(f"  [{i}/{len(suites)}] {fn}")

shutil.rmtree(coverdir, ignore_errors=True)

rows, total_exec, total_hit = [], 0, 0
for f in SOURCES:
    if ONLY and ONLY not in f:
        continue
    n = executable_lines(os.path.join(BASE, f))
    hit = min(len(reached.get(f, ())), n)
    total_exec += n
    total_hit += hit
    rows.append((hit / n if n else 1.0, hit, n, f))

rows.sort()
print(f"\n{'covered':>8}  {'lines':>10}  file")
for pct, hit, n, f in rows:
    print(f"{pct * 100:7.0f}%  {hit:5d}/{n:<5d} {f}")

zero = [f for pct, _h, _n, f in rows if pct == 0]
print(f"\n  {total_hit}/{total_exec} executable lines reached "
      f"({100 * total_hit / max(total_exec, 1):.0f}%) by the non-browser suites")
print(f"  {len(zero)} file(s) never executed at all:")
for f in zero:
    print(f"      {f}")
print("\n  A line that RAN is not a line that was CHECKED. The zero list is the honest part.")
