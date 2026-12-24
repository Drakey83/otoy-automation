"""Every module and script in this project can still be loaded.

THE BUG CLASS THIS IS FOR, which this project's own notes call the one that keeps shipping: a
function moves, the import of it stays behind, and nothing notices until somebody runs the thing.
It happened twice while writing the changes this file ships alongside — `ImportError: cannot
import name '_fill_visible_urlmode_image_fields'` — and both times the error came from running
the code by hand, not from any check.

THE ERROR CHECKER CANNOT SEE IT. Ruff finds names that are undefined WITHIN a file; it does not
resolve an import across module boundaries, so `from oa_form_prefill import a_name_that_is_gone`
is invisible to it. Only actually loading the module finds that, and a coverage measurement of
the suites showed seventeen files that no test had ever executed even once. The deploy gate was
among them.

WHY A SUBPROCESS EACH. Loading a broken module inside this process can leave a half-initialised
entry in the module table that makes the NEXT import fail for the wrong reason, and one script
that calls sys.exit on import would end the whole suite. A subprocess per file costs a second and
buys an honest, independent answer for each.

WHAT IT DOES NOT DO. It loads; it does not run. A script whose `main()` is broken passes here,
and should — that is what the rest of the suites are for. This answers the narrower question that
nothing else answers at all: would this file even start?
"""
import io
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


# Needs packages requirements.txt deliberately does not install — several gigabytes of machine
# learning libraries that exist only to BUILD the reference media, which is already built. See
# requirements.txt and tests/test_docs_are_honest.py, which keeps that decision honest.
NEEDS_OPTIONAL = {
    "generate_image.py": "torch + diffusers",
    "pipeline_zero123plus.py": "torch + diffusers + transformers",
    "playwright_mcp_server.py": "mcp",
}

files = sorted(f for f in os.listdir(BASE) if f.endswith(".py"))
print(f"1) ALL {len(files)} MODULES AND SCRIPTS IN THE PROJECT ROOT")

broken, skipped = [], []
for f in files:
    if f in NEEDS_OPTIONAL:
        skipped.append(f"{f} (needs {NEEDS_OPTIONAL[f]})")
        continue
    # `-c "import x"` and not `-m x`: -m RUNS the module, and several of these are scripts whose
    # whole job is to drive a browser or rewrite the catalogue.
    r = subprocess.run(
        [sys.executable, "-X", "utf8", "-c",
         f"import importlib, sys; sys.argv = ['{f}', '--no-browser']; "
         f"importlib.import_module('{f[:-3]}')"],
        cwd=BASE, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180,
        env=dict(os.environ, PYTHONUTF8="1", OTOY_NO_TASK_SYNC="1"))
    if r.returncode != 0:
        last = [ln for ln in (r.stderr or "").strip().splitlines() if ln.strip()]
        broken.append(f"{f}: {last[-1] if last else 'exit ' + str(r.returncode)}")

chk(f"every module loads ({len(files) - len(skipped) - len(broken)} of "
    f"{len(files) - len(skipped)})", not broken,
    " | ".join(broken[:4]) + (" …" if len(broken) > 4 else ""))
for s in skipped:
    print(f"          not loaded: {s}")

print("\n2) AND THE TOOLS FOLDER")
# ONLY THE ONES IT IS SAFE TO LOAD. A file with no `if __name__ == "__main__":` guard does its
# work the moment it is imported — window_sampler.py opens a window and watches it, and loading
# it here simply hung until the timeout. That guard is the file's own statement that importing it
# is harmless, so it is the right thing to key on rather than a hand-kept list of exceptions.
tools = os.path.join(BASE, "tools")
tool_files = sorted(f for f in os.listdir(tools) if f.endswith(".py")) \
    if os.path.isdir(tools) else []
tool_broken, tool_skipped = [], []
for f in tool_files:
    body = io.open(os.path.join(tools, f), encoding="utf-8", errors="replace").read()
    if "__main__" not in body:
        tool_skipped.append(f"{f} (runs on import — no __main__ guard)")
        continue
    heavy = next((h for h in ("torch", "diffusers", "imageio") if h in body), None)
    if heavy:
        tool_skipped.append(f"{f} (needs {heavy}, which requirements.txt leaves out)")
        continue
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", "-c",
                            f"import importlib.util as u, sys; "
                            f"s = u.spec_from_file_location('t', r'{os.path.join(tools, f)}'); "
                            f"m = u.module_from_spec(s); s.loader.exec_module(m)"],
                           cwd=BASE, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60,
                           env=dict(os.environ, PYTHONUTF8="1"))
    except subprocess.TimeoutExpired:
        # A hang is a finding to report, not a reason for this suite to die.
        tool_broken.append(f"{f}: did not finish loading within 60s")
        continue
    if r.returncode != 0:
        last = [ln for ln in (r.stderr or "").strip().splitlines() if ln.strip()]
        tool_broken.append(f"{f}: {last[-1] if last else 'exit ' + str(r.returncode)}")
checked = len(tool_files) - len(tool_skipped)
chk(f"every tool that is safe to load, loads ({checked - len(tool_broken)} of {checked})",
    not tool_broken, " | ".join(tool_broken[:3]))
for _s in tool_skipped:
    print(f"          not loaded: {_s}")


print("\n3) PROVE IT IS ARMED — plant the exact bug and check it is caught")
# The gap this fills is precisely the one ruff cannot see, so it is worth demonstrating rather
# than asserting: an import of a name that does not exist in the other module.
import tempfile                                                       # noqa: E402

tmp = tempfile.mkdtemp(prefix="otoy_imp_")
io.open(os.path.join(tmp, "other_module.py"), "w", encoding="utf-8").write("def kept(): pass\n")
io.open(os.path.join(tmp, "broken_module.py"), "w", encoding="utf-8").write(
    "from other_module import kept, moved_away\n")
r = subprocess.run([sys.executable, "-X", "utf8", "-c", "import broken_module"],
                   cwd=tmp, capture_output=True, text=True, encoding="utf-8", timeout=60)
chk("a name that moved out from under an import is caught",
    r.returncode != 0 and "moved_away" in (r.stderr or ""),
    "if this passes, the check above proves nothing")

# WHY THIS IS NOT ALREADY COVERED, measured rather than assumed. A bogus name was added to a real
# `from oa_upload import (…)` in otoy_automation.py: ruff printed "All checks passed!", and
# importing the module raised ImportError on the very same line. Ruff resolves names within a
# file; it does not follow one across module boundaries in this project's configuration.
#
# An earlier draft asserted that here, using this two-file canary — and the canary said the
# opposite, because ruff behaves differently on a tiny directory than on this project. So the
# claim is recorded as the measurement it is, in the place it was measured, rather than as a
# check that would have been confidently wrong.
import shutil                                                         # noqa: E402
shutil.rmtree(tmp, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
