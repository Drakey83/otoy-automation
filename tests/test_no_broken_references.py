"""The error checker must be clean. This is the cheapest suite here and the one with the
best record per second spent.

WHAT IT IS. `ruff` reads every Python file and reports defects that are certain from the code
alone — a name that does not exist, a name defined twice, an f-string that forgot its
placeholder, a mutable default argument, a loop variable captured by a closure. It does not
run anything and it has no opinion about style. Configuration and reasoning are in ruff.toml.

WHY IT IS A SUITE AND NOT JUST A TOOL SOMEONE MIGHT REMEMBER TO RUN. On 2026-08-07 the engine
was split into 19 modules and fourteen references to helpers left behind in the old file
shipped to the installed app. Two of them were in the code that matches a model's name against
the site, so a 123-model run failed on every single model and the app could not find anything
on the website. Every one of the other 62 suites was green, because they ask about state,
imports, packaging and behaviour — and not one asked whether the names the code uses exist.

The checker finds all fourteen in about half a second. A tool that catches an outage that
cheaply should not depend on anyone's memory, so it runs here, and it runs in the pre-commit
hook, and both fail loudly.

THE BASELINE IS ZERO, DELIBERATELY. A checker carrying a permanent list of known warnings is a
checker people learn to scroll past, and the fifteenth warning — the real one — arrives
invisible. Everything it found was either fixed or given a written reason in ruff.toml. If
something here is genuinely acceptable, put the reason in that file rather than living with a
red line.
"""
import glob as _glob
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def run_ruff(*args):
    """Invoke ruff through THIS interpreter, so it cannot silently be a different install."""
    return subprocess.run([sys.executable, "-m", "ruff", *args],
                          capture_output=True, text=True, cwd=BASE, timeout=180)


print("1) the checker is actually installed")
probe = run_ruff("--version")
if probe.returncode != 0:
    chk("ruff is available", False,
        "install it with:  python -m pip install ruff        "
        "(it is in requirements.txt; this suite is the reason)")
    print()
    print("FAILURES ABOVE")
    sys.exit(1)
# The literal `True` here was reachable only after the early exit above, so it could not fail —
# which reads as an assertion and is a status line. It asserts the actual condition now.
chk(f"ruff is available ({(probe.stdout or '').strip()})", probe.returncode == 0,
    "the version probe did not come back clean")

chk("its configuration is committed, so everyone checks the same things",
    os.path.exists(os.path.join(BASE, "ruff.toml")),
    "without ruff.toml the defaults differ from what this project decided")

print("\n2) THE RULE THAT MATTERS is switched on")
# F821 is undefined-name. It is the one that would have caught the outage, so it gets asserted
# by name rather than trusted to be inside the "F" family — narrowing `select` later without
# noticing would quietly retire the entire reason this file exists.
# PARSED, not grepped. The first version of this check searched the raw text for "F821" and
# went red on the COMMENT explaining that F821 stays on — a check that cannot tell a rule from
# a sentence about a rule is a check that will one day pass for the same reason.
import tomllib  # noqa: E402 - stdlib from 3.11; this file already requires 3.12

with open(os.path.join(BASE, "ruff.toml"), "rb") as _f:
    cfg = tomllib.load(_f)

_select = (cfg.get("lint") or {}).get("select") or []
chk("pyflakes (F) is selected — F821 undefined-name lives here",
    "F" in _select or "F821" in _select or "ALL" in _select,
    f"select is {_select}; F821 is the rule that catches a helper left behind by a refactor")

_global_ignore = (cfg.get("lint") or {}).get("ignore") or []
chk("F821 is not globally ignored", "F821" not in _global_ignore)

_exempt = [f for f, rules in ((cfg.get("lint") or {}).get("per-file-ignores") or {}).items()
           if "F821" in rules or "F" in rules]
chk("no per-file ignore switches F821 back off anywhere", not _exempt,
    f"{_exempt} — a file exempted from F821 is a file allowed to ship a crash. Note that "
    f"ignoring the whole \"F\" family for a file does this too, quietly.")

print("\n3) the project is clean")
res = run_ruff("check", ".")
clean = res.returncode == 0
chk("no defects reported", clean)
if not clean:
    out = (res.stdout or "") + (res.stderr or "")
    print()
    for line in out.splitlines()[:60]:
        print("      " + line)
    print()
    print("      Fix these, or — if one is genuinely correct as written — record WHY in")
    print("      ruff.toml's [lint.per-file-ignores]. Do not leave a standing red line.")

print("\n3a) NO INVISIBLE CONTROL CHARACTERS IN ANY SOURCE FILE")
# A regex written as r'\b(avoid|exclude)\b' is correct. The SAME LINE with a real backspace
# byte where each escape should be looks identical in every editor, in every terminal, and in
# a diff — and can never match anything, because the pattern now demands a literal control
# character in the input.
#
# Both halves of that happened on 2026-08-07. One line was written that way by a quoting
# mistake and caught within minutes, because a test drove the function instead of reading it.
# Sweeping for others then found a SECOND, older one: the rule that recognises a
# negative-prompt field from its description saying "things to avoid" had a backspace at each
# end, so it had never fired once. Every such field had been falling through to generic
# handling, silently, and nothing on screen could have shown it.
#
# Invisible, harmless-looking, and impossible to catch by reading. Exactly what a machine is
# for. Tab, newline and carriage return are the only control characters a source file has any
# business containing.
_ALLOWED_CTRL = {9, 10, 13}
_dirty = []
for _f in (sorted(_glob.glob(os.path.join(BASE, "*.py")))
           + sorted(_glob.glob(os.path.join(BASE, "tests", "*.py")))
           + sorted(_glob.glob(os.path.join(BASE, "tools", "*.py")))):
    try:
        _txt = open(_f, encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    for _n, _ln in enumerate(_txt.split("\n"), 1):
        if any(ord(_c) < 32 and ord(_c) not in _ALLOWED_CTRL for _c in _ln):
            _bad = sorted({hex(ord(_c)) for _c in _ln
                           if ord(_c) < 32 and ord(_c) not in _ALLOWED_CTRL})
            _dirty.append(f"{os.path.basename(_f)}:{_n} {_bad}")

chk("no source line holds an invisible control character", not _dirty,
    f"{_dirty} — almost certainly a two-character escape that became one real byte. "
    f"It compiles, it looks right, and it can never match.")

print("\n3b) PROVE IT IS ARMED — plant the real bug and check it is caught")
# "Configured correctly" and "actually catches it" are different claims, and this project has
# been burned by the gap before: a redirect that missed looked exactly like one that worked,
# and a whole section of the binding gate was vacuous for its entire life while passing. So
# rather than trust the settings above, reproduce the 2026-08-07 defect in a throwaway file
# and require the checker to find it.
import tempfile  # noqa: E402

_canary = os.path.join(tempfile.mkdtemp(prefix="otoy_canary_"), "left_behind.py")
with open(_canary, "w", encoding="utf-8") as _f:
    # Exactly the shape that shipped: a helper the file uses and nothing imports, because the
    # function moved here and the import stayed behind.
    _f.write("def _model_core(name):\n"
             "    return _re_btn.split(r'[\\[{]', name or '')[0].strip().lower()\n")
_res = run_ruff("check", "--select", "F821", "--output-format", "concise", _canary)
chk("a helper left behind by a refactor is reported",
    "F821" in ((_res.stdout or "") + (_res.stderr or "")),
    f"the checker did not flag an undefined name — it is not actually protecting anything. "
    f"output: {(_res.stdout or _res.stderr or '(nothing)').strip()[:200]}")
chk("and it names the missing helper", "_re_btn" in ((_res.stdout or "") + (_res.stderr or "")),
    "a report that does not name the symbol is not actionable")
shutil.rmtree(os.path.dirname(_canary), ignore_errors=True)

print("\n4) and the hook that runs it before a commit is installed")
# The suite catching this is only half the protection: something has to make the suite run.
hook = os.path.join(BASE, ".git", "hooks", "pre-commit")
if not os.path.isdir(os.path.join(BASE, ".git")):
    print("  note  not a git checkout — nothing to hook")
else:
    chk("a pre-commit hook exists", os.path.exists(hook),
        "run  python install_hooks.py  — without it, every gate here depends on memory")
    if os.path.exists(hook):
        body = open(hook, encoding="utf-8", errors="replace").read()
        chk("the hook runs the error checker", "ruff" in body)
        chk("the hook runs the test suite", "run_all" in body)

print("\n5) ffmpeg-style external tools are declared, not assumed")
# Unrelated to ruff, but it is the same shape of problem — a thing the app needs that nothing
# checks for until it is missing at the worst moment.
chk("ruff is listed in requirements.txt",
    "ruff" in open(os.path.join(BASE, "requirements.txt"), encoding="utf-8").read().lower()
    if os.path.exists(os.path.join(BASE, "requirements.txt")) else False,
    "otherwise a fresh checkout has no checker and this suite fails for the wrong reason")
chk("ffmpeg is on PATH (media trimming needs it)", shutil.which("ffmpeg") is not None,
    "trimming and format conversion silently fall back without it")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
