"""The shared sign-in hands back the same shape from every exit, and both callers take it.

THE CRASH THAT READ AS THE BROWSER FORCE-CLOSING (2026-09-28). _ensure_signed_in grew a second
return value — the page, because the sign-in wait may rebuild the browser — and its final
exit was updated to `return already_logged_in, page`. Its EARLY exit, the "session already
active" path, kept the old single value:

    already_logged_in, page = await _ensure_signed_in(...)
    TypeError: cannot unpack non-iterable bool object

Every run whose session was already active — which is every run after the first — took that
path, crashed five seconds in, and the browser closed with the crashed process. Two runs in a
row, 0 of 6 and 0 of 75 models tried. The edit round's caller had the mirror-image fault: it
bound a single name, so with the shape made consistent it would have carried the whole tuple
where it expected a flag, and nothing would have raised.

This suite reads the code, not the comments: every `return` that belongs to the function
itself (not to a helper nested inside it) must be a two-tuple, and every call site must unpack
two names. A function's contract is the one thing a caller cannot see at the call, so it is
held here.
"""
import ast
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


def own_returns(fn):
    """The returns that belong to fn itself — never those of a def nested inside it."""
    found = []

    def walk(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Return):
                found.append(child)
            walk(child)
    walk(fn)
    return found


def shape_of(ret):
    if ret.value is None:
        return "bare return"
    if isinstance(ret.value, ast.Tuple):
        return f"tuple of {len(ret.value.elts)}"
    return "single value"


def calls_of(tree, name):
    """(lineno, number of names the result is unpacked into, or None) for each call."""
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        v = node.value
        v = v.value if isinstance(v, ast.Await) else v
        if not isinstance(v, ast.Call):
            continue
        f = v.func
        fname = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        if fname != name:
            continue
        t = node.targets[0]
        out.append((node.lineno, len(t.elts) if isinstance(t, ast.Tuple) else 1))
    return out


print("1) the function: one shape from every exit of its own")
src = open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(src)
fn = next((n for n in ast.walk(tree)
           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
           and n.name == "_ensure_signed_in"), None)
chk("_ensure_signed_in is defined in the engine", fn is not None)
if fn is not None:
    rets = own_returns(fn)
    shapes = {shape_of(r) for r in rets}
    chk("it has more than one exit (the early one is the point)", len(rets) >= 2, len(rets))
    chk("every exit of its own returns a two-tuple", shapes == {"tuple of 2"},
        "; ".join(f"line {r.lineno}: {shape_of(r)}" for r in rets))
    nested = [n for n in ast.walk(fn)
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not fn]
    chk("  the walk skipped the nested helper's own return (it reports a page, not a pair)",
        any(own_returns(n) for n in nested),
        "the nested reopen helper has no return now — this check may be reading the wrong thing")

print("\n2) the callers: both unpack exactly two names")
seen = calls_of(tree, "_ensure_signed_in")
chk("the main run calls it", len(seen) >= 1)
chk("  and unpacks two names", all(n == 2 for _, n in seen),
    "; ".join(f"line {ln}: {n} name(s)" for ln, n in seen))

src2 = open(os.path.join(BASE, "oa_edit_round.py"), encoding="utf-8").read()
seen2 = calls_of(ast.parse(src2), "_ensure_signed_in")
chk("the edit round calls it", len(seen2) >= 1)
chk("  and unpacks two names — a single name would silently bind the whole tuple",
    all(n == 2 for _, n in seen2),
    "; ".join(f"line {ln}: {n} name(s)" for ln, n in seen2))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
