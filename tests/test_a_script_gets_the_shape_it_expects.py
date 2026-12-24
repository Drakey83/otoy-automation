"""A script is handed the shape its signature asks for.

TWO DEAD PASSES IN ONE AFTERNOON, both the same shape and both invisible for the same reason.

    oa_platform_picks._fill_any_media_url_field

sends `{"words": [...], "mediaType": "image"}` to a script written `(words) => {` — so inside
the page, `words` is the whole object and `words.some(...)` is not a function. Every call threw.
The `except Exception: return False` at the bottom turned that into "this form has no URL field
for that media type", which is exactly what a form with no URL field looks like. It is the
picker-will-not-open RESCUE, so it only runs when something has already gone wrong, and a
rescue that has never once worked leaves no trace of its own.

The other was oa_text_fields._CLEAR_SECONDARY_TEXT_JS, evaluated without its marker splice —
different mistake, identical disguise: a crash inside a try/except that returns a falsy
"nothing happened". That one has its own suite (test_no_marker_reaches_the_page). This one is
the argument half.

WHY A CHECK RATHER THAN TWO FIXES. Nothing in a run distinguishes "the script threw" from "the
script found nothing", and the engine is right to keep going either way — a healer that crashes
the run over a missing field would be worse. So the failure has to be caught before it ships,
by reading the call rather than watching it.

WHAT IT LOOKS FOR is narrow on purpose, because the ordinary spelling in this codebase is a
plain parameter destructured on the first line — `(args) => { const {words, url} = args;` —
and that is correct. The bug is a plain parameter handed a dict and then used as an ARRAY.
"""

import ast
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


# The first parameter of an arrow function, destructured or plain.
FIRST_PARAM = re.compile(r"^\s*(?:async\s+)?\(?\s*(\{[^}]*\}|[A-Za-z_$][\w$]*)\s*\)?\s*=>")
# Used as an array or a string, which an object is not.
ARRAY_USE = "some every map filter forEach reduce join includes indexOf slice length".split()


def script_text(expr, assigns, depth=0):
    """The JavaScript a call site actually sends, following names and concatenations."""
    if expr is None or depth > 10:
        return ""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.BinOp):
        return script_text(expr.left, assigns, depth + 1) + \
               script_text(expr.right, assigns, depth + 1)
    if isinstance(expr, ast.JoinedStr):
        return "".join(script_text(v, assigns, depth + 1) for v in expr.values)
    if isinstance(expr, ast.Name):
        return script_text(assigns.get(expr.id), assigns, depth + 1)
    if isinstance(expr, ast.Call):
        # with_slot_stop(<script>) and <script>.replace(...) both wrap the real thing.
        parts = "".join(script_text(a, assigns, depth + 1) for a in expr.args)
        if isinstance(expr.func, ast.Attribute):
            parts = script_text(expr.func.value, assigns, depth + 1) + parts
        return parts
    return ""


examined = 0
for name in sorted(os.listdir(BASE)):
    if not name.startswith("oa_") or not name.endswith(".py"):
        continue
    src = io.open(os.path.join(BASE, name), encoding="utf-8").read()
    tree = ast.parse(src)
    assigns = {t.id: n.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
               for t in n.targets if isinstance(t, ast.Name)}

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "evaluate" and len(node.args) == 2):
            continue
        js = script_text(node.args[0], assigns)
        m = FIRST_PARAM.match(js)
        if not m:
            continue
        param, arg = m.group(1), node.args[1]
        body = js[m.end():]

        if param.startswith("{"):
            # Destructured: a list or a bare string has no keys to take.
            if isinstance(arg, (ast.List, ast.Tuple)) or (
                    isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                examined += 1
                chk(f"{name}:{node.lineno} the script destructures, so its argument is an "
                    f"object", False,
                    "it is handed a list — every key inside the script reads as undefined")
            continue

        if not isinstance(arg, ast.Dict):
            continue                       # nothing to compare
        examined += 1
        # A plain parameter given a dict is the normal spelling IF the script unpacks it.
        unpacks = re.search(r"=\s*" + re.escape(param) + r"\s*[;,\n]", body) is not None
        used_as_array = any(re.search(re.escape(param) + r"\s*\.\s*" + u + r"\b", body)
                            for u in ARRAY_USE)
        chk(f"{name}:{node.lineno} '{param}' is given an object and treated as one",
            unpacks or not used_as_array,
            f"the call sends a dict, the script names one parameter '{param}' and then "
            f"calls an array method on it — every call throws, and the try/except around "
            f"it reports 'nothing found' instead")

# AND THE SCAN CANNOT GO QUIET, the way every scan in this project can. There are dozens of
# two-argument evaluate calls today (17); a floor under that lets them be deleted but does not
# lets the search narrow itself to nothing and report all-clear.
chk(f"the scan actually reached the call sites (found {examined})", examined >= 14,
    "no evaluate call was examined — a scan that examines nothing reports no failures")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
