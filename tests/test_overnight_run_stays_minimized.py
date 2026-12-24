"""A scheduled run that actually ran must leave the app where it found it — in the tray.

WHAT WENT WRONG, and it was introduced by a refactor, not by a feature.

A scheduled run can start the app itself and minimise it to the tray, because nobody is
watching at 4am. At the end it asks one question: "did I minimise it AND never actually launch
anything?" — if so, un-minimise, because leaving everything hidden for a run that never
happened looks like the app simply vanished. A run that DID start deliberately stays minimised.

That test was `if tray_created and proc is None:`, where `proc` was the launched process. When
the launch was lifted into its own function, the process object went with it and main kept a
`proc = None` that nothing ever set again. So the answer became NO RUN WAS EVER LAUNCHED, on
every run, including ones that had just finished successfully.

Two consequences, and the second is the one that reaches the user:

  * the log printed "no run was launched — cleared the tray minimize" on runs that had just
    launched and completed, in the only record anybody has of an unattended overnight run;
  * the tray flag was deleted while the app THIS run started was still open. The desktop shell
    watches that file every 0.4 seconds and restores its window, focused, the moment it
    disappears — so an overnight run popped the app onto the screen when it finished.

Nothing raised. Every suite stayed green. The value was simply stranded, which is this
project's most repeated refactoring failure and the reason its extraction checker exists.

This drives the real decision rather than reading the source, so it fails if the logic is
right but wired to something that cannot change.
"""
import ast
import io
import os
import shutil
import tempfile
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


src = io.open(os.path.join(BASE, "run_scheduled.py"), encoding="utf-8").read()
tree = ast.parse(src)


def fn(name):
    return next(n for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)


def body_of(name):
    f = fn(name)
    return "\n".join(src.splitlines()[f.lineno - 1:f.end_lineno])


print("1) THE DECISION ITSELF — driven, not read")
# IT SAID "DRIVEN" AND IT WAS NOT. This section used to define its own two-line
# `should_unminimize(tray_created, launched)` and assert against that copy. run_scheduled was
# never imported. Invert the real condition and every case below stayed green — the only code
# under test was written twelve lines above the assertion.
#
# The real function takes both facts as arguments and its whole observable effect is whether it
# removes the tray flag, so it can be driven directly: give it a flag file and see whether the
# file is still there afterwards.
import run_scheduled  # noqa: E402


def unminimized(tray_created, launched):
    """Run the REAL decision. → did it take the tray request back?"""
    tmp = tempfile.mkdtemp(prefix="otoy_tray_")
    flag = os.path.join(tmp, "tray.flag")
    io.open(flag, "w", encoding="utf-8").write("x")
    real = run_scheduled.TRAY_FLAG
    run_scheduled.TRAY_FLAG = flag
    try:
        run_scheduled._take_back_the_tray_request_if_nothing_ran(
            tray_created, launched, lambda *a, **k: None)
        return not os.path.exists(flag)
    finally:
        run_scheduled.TRAY_FLAG = real
        shutil.rmtree(tmp, ignore_errors=True)


CASES = [
    # tray, launched, expected, why
    (True,  True,  False, "THE BUG: a real overnight run must STAY minimised"),
    (True,  False, True,  "minimised then nothing ran — un-minimise, or the app looks gone"),
    (False, True,  False, "we never minimised it; leave the user's window alone"),
    (False, False, False, "nothing to undo"),
]
for tray, launched, expected, why in CASES:
    chk(f"tray={str(tray):<5} launched={str(launched):<5} -> un-minimise {expected}   ({why})",
        unminimized(tray, launched) is expected)

print("\n2) AND THE VALUE IT DEPENDS ON CAN ACTUALLY CHANGE")
# This is the half that was broken. The logic above was always correct; what failed was that
# the thing it tested could never become True, because it lived in another function.
launch = fn("_run_the_automation_and_wait")
returns = [ast.unparse(r.value) for r in ast.walk(launch) if isinstance(r, ast.Return)]
chk("the launcher reports THAT it launched, not just the exit code",
    all("True" in r for r in returns) and returns,
    f"{returns} — returning only the exit code is what stranded the fact in the first place")

main_body = body_of("main")
chk("main takes that fact from the call",
    "launched, rc = _run_the_automation_and_wait" in main_body,
    "if main binds it anywhere else, it is not coming from the launch")
# The DECISION moved into its own function when its explanation was corrected; the fact it
# depends on still has to reach it. Look where the code is, not where it used to be.
tray_body = body_of("_take_back_the_tray_request_if_nothing_ran")
chk("the tray decision reads THAT fact",
    "tray_created and not launched" in tray_body)
chk("and main hands it both",
    "_take_back_the_tray_request_if_nothing_ran(tray_created, launched, log)" in main_body)

# The specific shape of the original bug: a name initialised in main, never reassigned there,
# and used in a decision. That is a stranded value whatever it is called.
main_fn = fn("main")
assigned, read = {}, set()
for node in ast.walk(main_fn):
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
        assigned.setdefault(node.id, []).append(node.lineno)
    elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        read.add(node.id)
# names assigned EXACTLY once in main, to a literal None, and then read
stranded = []
for node in ast.walk(main_fn):
    if (isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant) and node.value.value is None):
        name = node.targets[0].id
        if len(assigned.get(name, [])) == 1 and name in read:
            stranded.append(f"{name} (set to None at line {node.lineno}, never set again)")
chk("no value in main is set to None once and then never changed", not stranded,
    f"{stranded} — that is the exact shape of this bug: a decision reading a name whose "
    f"real value now lives in another function")

print("\n3) the reason is written where the next person will look")
chk("the launcher explains why it reports the launch",
    "stranded" in body_of("_run_the_automation_and_wait").lower())
chk("and the reason it is not just always cleared is written down",
    "swallows the USER'S next launch" in tray_body,
    "the comment that used to be here named two causes that cannot happen")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
