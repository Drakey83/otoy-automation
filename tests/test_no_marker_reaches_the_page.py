"""No marker reaches the page unexpanded.

MARKERS ARE TEXT THIS PROJECT REPLACES, not JavaScript. VISIBLE(el), SLOT_STOP(el),
FIELD_NAME(el), HOLDS_WEIGHTS(el) and the rest are substituted by with_slot_stop before a
script is sent to the browser. Left unsubstituted they are undefined functions, and the script
throws on the first line that uses one.

THAT IS NOT A DEGRADED RESULT, IT IS A DEAD PASS - and it hides, because these sweeps sit
inside a try/except that returns zero. Writing a new marker into oa_randomize is what prompted
this check; what it actually found was older and worse:

    oa_text_fields._CLEAR_SECONDARY_TEXT_JS

evaluated raw, never spliced, throwing "ReferenceError: VISIBLE is not defined" on every call
and reporting "cleared 0 fields" each time. That is the pass which empties every secondary text
box before a final retry, and the one written for HeyGen's Style Id box. It had never once run,
and nothing could have noticed: a crash that returns 0 reads exactly like a form with nothing
to clear.

READ WITH PYTHON'S PARSER, because these scripts are assembled rather than written out. Some
are f-strings, some are concatenations of shared fragments spliced in by name, and some are
constants used a hundred lines from where they are defined. Two text-scanning versions of this
check reported a dozen healthy sweeps as broken before the parser went in.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(name, cond, extra=""):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}" + ("" if cond else "   " + extra))
    ok = ok and bool(cond)
    return bool(cond)


# A MARKER THAT IS NOT SPLICED IS A CRASH, not a missing guard. `HOLDS_WEIGHTS(el)` is
# ordinary JavaScript to the browser: an undefined function, thrown the moment the script
# runs, taking the whole sweep with it. Adding the rule to oa_randomize looked exactly like
# this until the splice was checked by hand — and there was no check that would have caught
# it, for any of the nine markers, in any module.
#
# So the question is asked of every marker at once: the literal a marker sits in must either
# be handed straight to with_slot_stop, or be assigned to a name that is.
import oa_slot_boundary as bnd                                           # noqa: E402

MARKERS = sorted({v for k, v in vars(bnd).items()
                  if k.startswith("MARKER") and isinstance(v, str)}, key=len, reverse=True)
chk(f"the marker list was actually found ({len(MARKERS)})", len(MARKERS) >= 8)

import ast                                                               # noqa: E402

# READ WITH PYTHON'S OWN PARSER, because text scanning cannot follow how these scripts are
# built. Two earlier versions of this check reported a dozen healthy sweeps as broken: the
# first looked backwards for the nearest triple quote and kept landing on the CLOSE of the
# previous literal; the second paired the quotes correctly and still failed, because a
# script like the picker's is ASSEMBLED — `""" + _FIND_THE_PANEL_JS + """` — so the literal
# holding the marker is a fragment and the splice happens around the whole expression, a
# hundred lines away. Following a name to its definition and a concatenation to its parts is
# what a parser does.


def spliced_strings(tree):
    """Every string literal that reaches a with_slot_stop(...) call, by source position."""
    assigns = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    assigns[t.id] = node.value

    found, seen = set(), set()

    def walk(expr, depth=0):
        if expr is None or depth > 12:
            return
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            found.add((expr.lineno, expr.col_offset))
        elif isinstance(expr, ast.BinOp):
            walk(expr.left, depth + 1)
            walk(expr.right, depth + 1)
        elif isinstance(expr, ast.Name):
            if expr.id not in seen:
                seen.add(expr.id)
                walk(assigns.get(expr.id), depth + 1)
        elif isinstance(expr, ast.JoinedStr):
            # An f-string. Several of these scripts interpolate a model name or a JSON blob,
            # and its literal halves are Constant nodes hanging off this one.
            for v in expr.values:
                walk(v, depth + 1)
        elif isinstance(expr, ast.Call):
            for a in expr.args:
                walk(a, depth + 1)
            # `_SCRIPT_JS.replace(...)` — the script is the thing the method is called ON.
            if isinstance(expr.func, ast.Attribute):
                walk(expr.func.value, depth + 1)

    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "with_slot_stop"):
            for a in node.args:
                walk(a)
    return found


# EVERY ROOT MODULE, NOT ONLY oa_*. The first version scanned the engine's own files and missed
# the biggest instance of exactly this defect: DEEP_SCAN_JS lives in auto_trainer.py and was
# evaluated bare from discover_models.py, blanking every model discovery recorded for weeks. A
# scope drawn around "the engine" is a scope drawn around where the bugs were LAST time.
# (tests/test_every_in_page_program_is_defined asks the TypeScript parser the same question of
# the fully assembled programs, across module imports; this remains the 0.1 s commit-tier check.)
examined = 0
for name in sorted(os.listdir(BASE)):
    if not name.endswith(".py") or name == "oa_slot_boundary.py":
        continue
    src = io.open(os.path.join(BASE, name), encoding="utf-8").read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        chk(f"{name} parses", False, "the marker check cannot read it")
        continue
    ok_positions = spliced_strings(tree)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        hit = next((mk for mk in MARKERS if mk in node.value), None)
        if not hit:
            continue
        examined += 1
        chk(f"{name}:{node.lineno} {hit.rstrip('(')} is spliced before it runs",
            (node.lineno, node.col_offset) in ok_positions,
            "nothing hands this script to with_slot_stop, so the marker reaches the "
            "browser as an undefined function and the whole sweep throws")



# AND THE SCAN CANNOT GO QUIET. Every filter above is a way for this to examine nothing and
# print no failures, which reads exactly like all-clear. There are over a hundred markers in
# use today; the floor sits well below that so removing scripts is fine and narrowing the
# search to nothing is not.
chk(f"the scan actually reached the scripts (found {examined})", examined >= 60,
    "no marker was examined at all — a scan that examines nothing reports no failures")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
