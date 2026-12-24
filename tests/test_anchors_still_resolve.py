"""Every suite that finds code by a text anchor must still be able to find it.

WHY THIS EXISTS. On 13 August the edit-verification round moved into its own file.
`test_edit_round_gets_browser.py` looked for `"async def main_edit_test"` in the file it used to be
in, `str.index` raised, and the suite exited non-zero. It stayed red for three days and nobody
noticed — because it starts a browser, and the commit gate runs `--fast`, which skips all 34
browser suites. Two commits in a row reported "71/71".

THE GAP IS NOT THAT ONE SUITE. It is that a third of the suite is invisible to the gate, and the
single most common way a suite breaks is an anchor pointing at code that moved. This project has
now hit that exact failure five times: three during the split, one in a slice anchored to
`if __name__`, and this one.

SO THE ANCHORS ARE CHECKED WITHOUT RUNNING THE SUITES. Every `.index("…")` and `.find("…")` in
`tests/` is read out of the source, paired with the files that suite loads, and required to appear
in at least one of them. It costs a fraction of a second and it covers the browser suites the gate
cannot otherwise see at all — a slow suite's anchor rotting is a fast thing to detect even though
the suite itself is not.

WHAT IT DELIBERATELY DOES NOT DO. It does not prove a suite passes; only that it can still find
what it is looking for. An anchor that resolves can still be asserting the wrong thing. This
catches the specific, repeated, mechanical failure — the one that turns a green board into a lie.
"""
import ast
import importlib
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from _server_source import server_source

TESTS = os.path.join(BASE, "tests")
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# What a suite reads: any repo file it names as a string literal. Crude on purpose — a suite that
# names three files gets all three searched, and an anchor only has to appear in one of them.
FILE_RE = re.compile(r'["\']([A-Za-z0-9_./\\-]+\.(?:py|tsx|ts|css|json|bat|md|nsi))["\']')

# The anchors themselves. Only literal single-line strings: an f-string or a variable is computed
# at run time and cannot be resolved from here without guessing, and a check that guesses is worse
# than one with a stated limit.
ANCHOR_RE = re.compile(r'\.(?:index|find)\(\s*(["\'])((?:(?!\1)[^\\\n]|\\.)+)\1\s*\)')

skipped_dynamic = []
cache = {}
# WHERE THE REPO KEEPS EACH FILE, BY BASENAME. Suites assemble paths from parts —
# os.path.join(BASE, "frontend", "src", "components", "RunLogPanel.tsx") — so the literal in the
# source is a bare filename that does not exist at the repo root. Looking only there reported that
# suite's anchor as broken when the file and the anchor were both perfectly fine.
_WHERE = {}
for _root, _dirs, _files in os.walk(BASE):
    _dirs[:] = [d for d in _dirs
                if d not in {"node_modules", ".git", "dist", "_ui", "target", "browser_profile",
                             "test-results", "_thumb_cache", "__pycache__"}]
    for _f in _files:
        _WHERE.setdefault(_f, os.path.join(_root, _f))


def contents(name):
    if name not in cache:
        rel = name.replace("/", os.sep).replace("\\", os.sep)
        p = os.path.join(BASE, rel)
        if not os.path.exists(p):
            p = _WHERE.get(os.path.basename(rel), p)
        try:
            cache[name] = io.open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            cache[name] = None
    return cache[name]


print("1) NO SUITE IS LOOKING FOR CODE THAT HAS MOVED")
broken, checked, suites_with_anchors = [], 0, 0
# Which suites actually had an anchor checked — needed further down to prove this
# file covers ground the commit gate does not.
checked_files = []
for fn in sorted(os.listdir(TESTS)):
    if not fn.endswith(".py") or fn.startswith("_"):
        continue
    src = io.open(os.path.join(TESTS, fn), encoding="utf-8").read()
    code = re.sub(r"^\s*#.*$", "", src, flags=re.M)

    # ONLY SUITES WHOSE READ-SET IS KNOWABLE FROM HERE. A suite that globs builds its file list at
    # run time, so the set of files this can search is incomplete and every anchor into the missing
    # ones reads as broken. The first version of this check did exactly that and reported nine
    # failures, all of them real code in files it simply had not collected — a check that cries
    # wolf gets switched off, and would have taken the one true finding down with it.
    # `glob` was only one of the ways. os.listdir and os.walk build the same incomplete
    # picture, and a path held in a variable is invisible to the literal-filename scan
    # below — three roads to the same false alarm, and the first two versions of this check
    # found the first one only.
    if re.search(r"\bglob\b|os\.listdir|os\.walk", code):
        skipped_dynamic.append(fn)
        continue

    named = [m.group(1) for m in FILE_RE.finditer(code)]
    haystack = "".join(c for c in (contents(n) for n in dict.fromkeys(named)) if c)
    # A SUITE THAT ASKS FOR "THE SERVER" NAMES NO FILE. server.py became six modules, so the
    # suites asking about its behaviour call server_source() instead of opening one of them —
    # which left this scanning an empty haystack and reporting every one of their anchors as
    # broken. Same normalisation as the helper, or an anchor written against the plain name of a
    # shared value would not resolve either.
    if "server_source()" in code:
        haystack += server_source()
    if not haystack:
        continue

    anchors = [m.group(2) for m in ANCHOR_RE.finditer(code)]
    if anchors:
        suites_with_anchors += 1
        checked_files.append(fn)
    for a in anchors:
        # Unescape what Python would have: the suite searches for the real characters.
        needle = a.encode().decode("unicode_escape")
        if len(needle) < 4:
            continue                      # a bracket or a quote — not an anchor into code
        checked += 1
        if needle not in haystack:
            broken.append(f"{fn}: {needle[:60]!r}")

print(f"   {checked} anchor(s) across {suites_with_anchors} suite(s), against the files they read")
chk("every anchor still resolves", not broken,
    f"{broken} — str.index raises, so the suite exits non-zero; if it is one of the 34 that start "
    f"a browser, the commit gate never runs it and the board stays green")


print(f"\n   {len(skipped_dynamic)} suite(s) build their file list at run time and are not judged "
      f"here — an incomplete haystack cannot tell a moved anchor from an unread file")

print("\n2) THE SLOW SUITES ARE COVERED, WHICH IS THE ENTIRE POINT")
# The suites the gate cannot afford to run are exactly the ones whose rot goes unnoticed. If this
# ever stopped covering them it would have lost its reason to exist.
#
# It is NOT asserted that this file avoids starting a browser: the runner classifies suites by
# reading them, so a version of this that started one would move itself into the slow set
# automatically — and the assertion would have to search this file for the very string that
# decides it, which is how a check comes to match its own explanation. The first version of this
# section did precisely that and failed on its own comment.
runner = io.open(os.path.join(TESTS, "run_all.py"), encoding="utf-8").read()
slow = [fn for fn in os.listdir(TESTS)
        if fn.endswith(".py") and not fn.startswith("_")
        and "launch_persistent" + "_context" in
        io.open(os.path.join(TESTS, fn), encoding="utf-8", errors="replace").read()]
print(f"   {len(slow)} suite(s) start a browser and are skipped by --fast")
# THIS USED TO READ `any(fn in slow for fn in <every suite in the directory>)`, which reduces
# to `len(slow) > 0` — it never referenced the anchors at all, and could only fail if no file in
# tests/ mentioned a browser. The point it was reaching for is that the anchors THIS FILE
# CHECKED include some belonging to suites the commit gate never runs; otherwise everything here
# is already covered by the gate and this suite is redundant.
_checked_slow = sorted(set(checked_files) & set(slow))
chk(f"anchors were checked in {len(_checked_slow)} suite(s) the gate never runs",
    bool(_checked_slow),
    "every suite whose anchors were checked already runs on every commit, so nothing here adds "
    "cover — either the anchor scan or the browser-suite detection has stopped working")
chk("the runner still classifies suites by reading them",
    "launch_persistent" + "_context" in runner)

print("\nAND EVERY FUNCTION A SUITE REACHES FOR IS STILL WHERE IT REACHES")
# THE SAME ROT, IN THE OTHER SPELLING. The section above catches a suite that indexes a source
# file for text that has moved. This catches a suite that CALLS something that has moved — and
# that is the commoner half, because it is how every one of these suites actually works: import
# the module, call the function, check the answer.
#
# It is invisible for exactly the same reason. Thirty-four of these suites drive a real browser
# and cannot run while the app is open, so the commit gate runs `--fast` and never touches them.
# A rename made in one of the other seventy leaves an AttributeError sitting in a file nobody
# executes, and the board stays green for as long as the app stays open — which, for an app whose
# whole job is to run for hours, is most of the time.
#
# Found one on its first run: the prerequisite helpers moved from oa_form_prefill down to
# oa_model_knowledge to break an import cycle, four of the five call sites were updated with
# them, and the fifth sat broken in a browser suite. Ruff cannot see it — the attribute exists
# on SOME module — and neither could seventy-two green suites.
#
# READS ONLY. These suites monkeypatch constantly, redirecting a module's file paths into a
# sandbox, and `mod.THING = x` on a name that does not exist yet is the normal way to do that. A
# write creates the attribute; only a read can fail, so only reads are checked.
print("   importing every module the suites reach into...")
attr_bad, attr_checked, attr_files = [], 0, 0
for fn in sorted(f for f in os.listdir(TESTS) if f.endswith(".py")):
    try:
        tree = ast.parse(io.open(os.path.join(TESTS, fn), encoding="utf-8").read())
    except SyntaxError:
        continue
    aliases = {a.asname or a.name: a.name
               for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
               if a.name.startswith("oa_") or a.name in ("otoy_automation", "server",
                                                         "discover_models", "run_scheduled")}
    if not aliases:
        continue
    attr_files += 1
    written = {(aliases[n.value.id], n.attr) for n in ast.walk(tree)
               if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
               and n.value.id in aliases and isinstance(n.ctx, (ast.Store, ast.Del))}
    # A guarded read cannot fail either: `x.y if hasattr(x, "y") else None` is asking the
    # question this check asks, and answering it at runtime.
    guarded = {c.args[1].value for n in ast.walk(tree) if isinstance(n, ast.IfExp)
               for c in ast.walk(n.test)
               if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
               and c.func.id == "hasattr" and len(c.args) == 2
               and isinstance(c.args[1], ast.Constant) and isinstance(c.args[1].value, str)}
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                and n.value.id in aliases and isinstance(n.ctx, ast.Load)):
            continue
        mod_name = aliases[n.value.id]
        if (mod_name, n.attr) in written or n.attr in guarded:
            continue
        try:
            module = importlib.import_module(mod_name)
        except Exception as e:                            # noqa: BLE001 - reported, not raised
            attr_bad.append(f"{fn}: {mod_name} will not import ({str(e)[:60]})")
            continue
        attr_checked += 1
        if not hasattr(module, n.attr):
            attr_bad.append(f"{fn}:{n.lineno} calls {mod_name}.{n.attr}, which is not there")

print(f"   {attr_checked} references across {attr_files} suite(s)")
chk("every function a suite reaches for still exists", not attr_bad,
    "; ".join(sorted(set(attr_bad))[:4]) + (" ..." if len(set(attr_bad)) > 4 else ""))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
