"""Every module the app LAUNCHES must survive being launched. Importing it is a different thing.

WHY THIS EXISTS, and it is the sharpest lesson this project has had in a while.

On 13 August the edit-verification round was lifted out of the engine into its own file. All 70
suites passed. The app then sat on "Starting…" forever and no browser ever appeared, because the
child process died on its first line.

THE SPLIT CREATED A CIRCULAR IMPORT THAT ONLY FAILS ONE WAY ROUND. Every suite here does
`import otoy_automation`. The server does `python otoy_automation.py`. Those are not the same:
run as a program, the engine's module is named `__main__`, so `import otoy_automation` inside the
extracted file did not find the module already running — it started loading a SECOND copy of the
same file, which asked for the extracted module back while that module was still half-built.
ImportError, instantly, every time.

So the entire suite was green on code that could not start. Nothing here could see it, because
nothing here started anything: they all import.

WHAT THIS CHECKS. Each entry point is launched the way the app launches it — as a program, in a
fresh interpreter — with an argument that makes it print and exit rather than do any work. If it
cannot get that far it cannot get anywhere, and this is cheap: an import error, a syntax error, a
missing module, a bad `if __name__` block and a circular import all surface in under a second.

It is deliberately NOT a test of what they do. It is a test that they begin.
"""
import ast
import io
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# Every file the app runs as a program rather than importing. Each is paired with an argument that
# makes it exit immediately — --help is argparse's own, and it runs after the whole module has
# been executed, which is exactly the part being checked.
ENTRY_POINTS = [
    ("otoy_automation.py", "--help", "the run engine — launched by the server for every run"),
    ("discover_models.py", "--help", "the catalogue scan"),
    ("run_scheduled.py", "--help", "the scheduled runner, launched by Windows Task Scheduler"),
    # D9 (2026-09-10): the four the app's own .bat files and the server also launch. Two of them
    # had no --help at all - asked, they started a scan and a sync.
    ("auto_trainer.py", "--help", "the deep-scan trainer, run by the scan pipeline's .bat"),
    ("run_scan_pipeline.py", "--help", "the requirements pipeline, run by the scan pipeline's .bat"),
    ("sync_popular_favorites.py", "--help", "the Popular/Favourites sync, run by its own .bat"),
    ("open_generation.py", "--help", "the result viewer, launched by the server per card click"),
]

print("1) EVERY ENTRY POINT SURVIVES BEING LAUNCHED")
for name, arg, what in ENTRY_POINTS:
    path = os.path.join(BASE, name)
    if not os.path.exists(path):
        chk(f"{name} exists", False, what)
        continue
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", path, arg],
                           capture_output=True, text=True, timeout=90, cwd=BASE)
    except subprocess.TimeoutExpired:
        chk(f"{name} starts", False, f"{what} — did not exit within 90s on {arg}")
        continue
    blew_up = "Traceback" in (r.stderr or "")
    chk(f"{name} starts as a program — {what}", r.returncode == 0 and not blew_up,
        (r.stderr or "").strip().splitlines()[-1] if r.stderr else f"exit {r.returncode}")


print("\n2) THE EXTRACTED PHASE FINDS THE ENGINE, WHICHEVER NAME IT IS LOADED UNDER")
# The failure above had a quieter twin that would have been much worse. Had the second copy of the
# engine loaded successfully, the edit round would have been reading and writing a DIFFERENT run
# state from the run it belongs to — same code, two sets of globals, no error anywhere. An
# ImportError is the lucky version of that bug.
#
# So this asserts the property that actually matters: the object the extracted phase reaches is
# the SAME object the running engine is using, under both ways of loading it.
PROBE = r'''
import runpy, sys
mod = runpy.run_path(r"{path}", run_name="probe_engine")
sys.modules["otoy_automation"] = type(sys)("otoy_automation")
sys.modules["otoy_automation"].__dict__.update(mod)
import oa_edit_round
same = oa_edit_round._oa.RUN is sys.modules["otoy_automation"].RUN
print("SAME" if same else "DIFFERENT")
'''
edit_round = os.path.join(BASE, "oa_edit_round.py")
if not os.path.exists(edit_round):
    print("     (no extracted phase in this checkout — nothing to resolve)")
else:
    r = subprocess.run(
        [sys.executable, "-X", "utf8", "-c",
         PROBE.format(path=os.path.join(BASE, "otoy_automation.py"))],
        capture_output=True, text=True, timeout=120, cwd=BASE)
    chk("the phase reaches the engine's own state, not a copy of it",
        "SAME" in (r.stdout or ""),
        (r.stderr or r.stdout or "").strip().splitlines()[-1:] or "no output")

    # And it must not IMPORT the engine, which is what made a second copy possible.
    #
    # ASKED OF THE PARSER, NOT OF THE TEXT — and the first version of this check demonstrated
    # exactly why. It searched for the string "import otoy_automation" with comments stripped, and
    # found two hits inside the docstring EXPLAINING why that import must not exist. A check
    # matching its own explanation is this project's most repeated defect, and it managed to happen
    # inside a check written about that defect. Prose cannot be an import statement; the AST knows
    # the difference and a substring never will.
    import ast
    tree = ast.parse(open(edit_round, encoding="utf-8").read())
    imports_engine = any(
        (isinstance(n, ast.Import)
         and any(a.name.split(".")[0] == "otoy_automation" for a in n.names))
        or (isinstance(n, ast.ImportFrom)
            and (n.module or "").split(".")[0] == "otoy_automation")
        for n in ast.walk(tree))
    chk("  ...and does it without importing the engine", not imports_engine,
        "importing it back is the circular import that stopped the app starting; look it up in "
        "sys.modules instead, so there is no second copy to disagree with the first")

print("\n3) EVERY NAME THE EXTRACTED PHASE REACHES FOR ACTUALLY EXISTS")
# THE PROXY BUYS ITS WAY OUT OF THE CIRCULAR IMPORT BY GIVING UP EVERY COMPILE-TIME CHECK, and
# that trade was worth making — but only half of it was paid for. `_oa.thing` is resolved out of
# sys.modules at the moment it is called, so a name that is spelled wrong, or renamed in the
# engine, or deleted by a later cut, is not an error at import, not an error at startup, and not
# an error in any of the 70 suites. It is an AttributeError raised inside a browser, partway
# through a real run, on the one model that happened to take that branch.
#
# Ruff cannot see it either: to a static checker `_oa.anything` is an attribute on an object,
# which is always plausible. That is precisely the blind spot the proxy created, and it is a
# larger one than the ImportError it was written to avoid — that failed loudly and immediately.
#
# So: read every distinct `_oa.NAME` out of the extracted module, load the engine in a fresh
# interpreter, and ask whether each one is really there.
#
# Against the CODE. The module's own docstring explains the proxy using `_oa.thing` as an
# example, so a check that reads the file as text goes looking for a name nobody ever calls —
# the same trap that has produced a false failure in six other places in this project.
edit_tree = ast.parse(io.open(os.path.join(BASE, "oa_edit_round.py"), encoding="utf-8").read())
for _node in ast.walk(edit_tree):
    if (isinstance(_node, ast.Expr) and isinstance(_node.value, ast.Constant)
            and isinstance(_node.value.value, str)):
        _node.value.value = ""
REACHED = sorted({n.attr for n in ast.walk(edit_tree)
                  if isinstance(n, ast.Attribute)
                  and isinstance(n.value, ast.Name) and n.value.id == "_oa"})
print(f"    the edit round reaches the engine for {len(REACHED)} distinct names")
chk("it reaches for a plausible number of names", len(REACHED) > 20, str(len(REACHED)))

# A plain import, in a fresh interpreter. WHETHER a name exists does not depend on which name
# the engine's module is loaded under — that question belongs to section 2, and it is about
# identity. This one is about existence, and an import answers it without the launch side
# effects. (runpy.run_path with run_name='__main__' does NOT leave the module in sys.modules
# afterwards, which is how the first version of this check reported all 70 names missing.)
PROBE = (
    "import sys, json\n"
    "sys.argv.append('--no-browser')\n"
    "import otoy_automation as eng\n"
    "want = json.loads(sys.stdin.read())\n"
    "print('MISSING:' + json.dumps([n for n in want if not hasattr(eng, n)]))\n"
)
try:
    probe = subprocess.run([sys.executable, "-X", "utf8", "-c", PROBE],
                           input=json.dumps(REACHED), cwd=BASE,
                           capture_output=True, text=True, timeout=180)
    tail = [ln for ln in probe.stdout.splitlines() if ln.startswith("MISSING:")]
    missing = json.loads(tail[-1][len("MISSING:"):]) if tail else None
except Exception as e:                                    # noqa: BLE001 - reported, not raised
    missing, probe = None, e

if missing is None:
    chk("the engine could be loaded to check its names", False,
        (getattr(probe, "stderr", "") or str(probe))[-300:])
else:
    chk(f"every name resolves on the running engine ({len(REACHED) - len(missing)}"
        f"/{len(REACHED)})", not missing,
        f"{missing} — the proxy would raise AttributeError on these mid-run, in a browser")

# "Every root module imports in a fresh process" is NOT here on purpose (D18, 2026-09-10): a
# section that did exactly that was written and then removed the same hour, because
# tests/test_every_script_still_starts.py already loads every root module in its own interpreter
# (--no-browser, scheduler untouched, the torch/diffusers tools exempted by name with the reason).
# A rule with two homes is how this project loses rules. This suite answers the narrower
# question that one does not: does each program the app LAUNCHES survive being launched?

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
