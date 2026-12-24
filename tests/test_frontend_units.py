"""The interface's pure logic, run through Node and reported here.

WHY THERE WERE NO FRONTEND TESTS. There was no runner, and adding one meant a framework, a config
file and a second way to run tests in a project that already has one. Node runs TypeScript
directly now, so the actual checks live in `frontend_units.ts` and this hands them to Node and
relays the result.

WHAT THEY COVER. Seven small modules decide things the operator reads and acts on: when a
schedule next fires, whether it fires on a given day, how a countdown reads, the shape of the
month grid, which models a search matches and how it ranks them, and what a queue is going to
cost. Every one is pure — no browser, no server, no state — and none had ever been tested. They
were all exported anyway, which is usually the sign somebody meant to.

These are where a quiet mistake is invisible: an off-by-one in a weekday, a countdown that rounds
the wrong way, a cost estimate that counts a model twice. Nothing crashes; the number on a screen
somebody trusts is just wrong.

AND THE FIRST DRAFT OF THEM WAS PARTLY HOLLOW, which is worth recording. The fixture was missing a
field the code checks first, so every "this does NOT happen" assertion passed because nothing
happened at all. There is a positive control in that file now for exactly that reason.
"""
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

NODE = shutil.which("node")
if not NODE:
    print("SUITE SKIPPED — node is not on PATH — the interface's unit tests need it")
    sys.exit(0)

script = os.path.join(BASE, "tests", "frontend_units.ts")
proc = subprocess.run([NODE, script], cwd=BASE, capture_output=True, text=True,
                      encoding="utf-8", errors="replace", timeout=180)

# Node's type-stripping notice is not a failure and would otherwise be the only thing on stderr.
noise = ("MODULE_TYPELESS_PACKAGE_JSON", "Reparsing as ES module", "To eliminate this warning",
         "trace-warnings", "performance overhead")
for line in (proc.stdout or "").splitlines():
    print(line)
errs = [ln for ln in (proc.stderr or "").splitlines()
        if ln.strip() and not any(n in ln for n in noise)]
if errs:
    print("  stderr:")
    for ln in errs[:20]:
        print("    " + ln)

if proc.returncode != 0 and "FAILURES ABOVE" not in (proc.stdout or ""):
    # A crash rather than a failed check — say which, because they need different fixes.
    print(f"\n  the unit tests did not run (exit {proc.returncode})")
    print("FAILURES ABOVE")
sys.exit(proc.returncode)
