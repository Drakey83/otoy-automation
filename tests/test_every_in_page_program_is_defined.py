"""Every name in every in-page program is defined — checked by the TypeScript parser.

WHAT IT COST. Two whole subsystems were silently doing nothing, and the same disguise hid both:

    oa_randomize.py     `_f(lab)` / `_flat(lab)` — a label-flattener nobody wrote. The sweep
                        that varies every secondary field threw a ReferenceError whenever the
                        model publishes any value set (most models with a schema), and the
                        `except Exception: pass` around it read as "nothing to randomise".
    discover_models.py  `page.evaluate(DEEP_SCAN_JS)` — a 25 KB program holding fourteen
                        `VISIBLE(` markers, evaluated WITHOUT with_slot_stop. auto_trainer wraps
                        the same constant correctly. Every model added through either discovery
                        button was recorded blank: no prompt, no image input, no required fields,
                        `auto_trained: True` so the trainer never repaired it. On 2026-09-09 that
                        was all 10 models the owner had just discovered, plus 60 from 27 August.

To the browser these are the same defect: an identifier with no definition, thrown on first use.
An unexpanded marker and a helper nobody wrote look identical from inside the page, and a
regex-and-AST check written for the first shape (test_no_marker_reaches_the_page) did not see
either the second shape or a constant imported from another module. So this asks a parser.

HOW. Every `page.evaluate(...)` call site in every root module is reconstructed exactly as the
Python builds it — names followed across `from X import`, `+` concatenation, `%`-formatting with
its shared fragments, f-strings (interpolations become `null`), `.replace()` chains, and
`with_slot_stop(...)` applied where the code applies it — then handed to tsc with the DOM library
loaded, and only TS2304 "Cannot find name" is kept. Browser globals (document, window) are known
to the DOM lib, so they never fire; a genuinely undefined name always does.

WHAT IT DOES NOT CLAIM. It is not a runtime test: it proves the program is WELL-FORMED, not that
it does the right thing. And a program built through a helper FUNCTION the resolver cannot
follow is reported as "unresolvable" and counted, never skipped silently — see the floor at the
end, which exists because a scan that examines nothing prints no failures.

MUTATION PROOF, both halves: run this against the tree as it stood on 2026-09-10 before the fix
and it is red on exactly those two programs; remove the `_flat` definition or the
`with_slot_stop(` at discover_models and it goes red again. Keep the fast regex suite too — it
costs 0.1 s in the commit tier; this one costs a tsc start and belongs to the full sweep.
"""

import ast
import io
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import defaultdict

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.basename(BASE) != "otoy_automation":          # running from the scratchpad draft
    BASE = r"C:\Users\reidc\Documents\otoy_automation"
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}" + ("" if cond else "   " + extra))
    ok = ok and bool(cond)
    return bool(cond)


import oa_slot_boundary as bnd                                           # noqa: E402

TSC = os.path.join(BASE, "frontend", "node_modules", ".bin", "tsc.cmd")
MARKERS = sorted({v for k, v in vars(bnd).items() if k.startswith("MARKER") and isinstance(v, str)},
                 key=len, reverse=True)


class Unresolvable(Exception):
    pass


def the_modules():
    """Every root module's assignments and imports, so a name resolves across files."""
    out = {}
    for f in sorted(os.listdir(BASE)):
        if not f.endswith(".py"):
            continue
        try:
            tree = ast.parse(io.open(os.path.join(BASE, f), encoding="utf-8").read())
        except SyntaxError:
            continue
        assigns, imports = {}, {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        assigns[t.id] = n.value
            elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
                for a in n.names:
                    imports[a.asname or a.name] = (n.module, a.name)
        out[f[:-3]] = {"assigns": assigns, "imports": imports, "tree": tree}
    return out


MODULES = the_modules()


def lookup(name, module, depth=0):
    if depth > 6 or module not in MODULES:
        raise Unresolvable(f"name {name}")
    m = MODULES[module]
    if name in m["assigns"]:
        return m["assigns"][name], module
    if name in m["imports"]:
        src, orig = m["imports"][name]
        return lookup(orig, src, depth + 1)
    raise Unresolvable(f"name {name} (not bound in {module})")


def resolve(expr, module, depth=0):
    """-> (text, wrapped). Mirrors what the Python builds; raises Unresolvable when it cannot."""
    if expr is None or depth > 14:
        raise Unresolvable("depth")
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value, False
    if isinstance(expr, ast.JoinedStr):
        parts, w = [], False
        for v in expr.values:
            if isinstance(v, ast.Constant):
                parts.append(str(v.value))
            elif isinstance(v, ast.FormattedValue):
                parts.append("null")
            else:
                t, ww = resolve(v, module, depth + 1); parts.append(t); w = w or ww
        return "".join(parts), w
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        a, wa = resolve(expr.left, module, depth + 1)
        b, wb = resolve(expr.right, module, depth + 1)
        return a + b, wa or wb
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mod):
        a, wa = resolve(expr.left, module, depth + 1)
        rights = list(expr.right.elts) if isinstance(expr.right, ast.Tuple) else [expr.right]
        subs = []
        for r in rights:
            try:
                t, ww = resolve(r, module, depth + 1); subs.append(t); wa = wa or ww
            except Unresolvable:
                subs.append("null")
        out, i = a.replace("%%", "\x00"), 0

        def _sub(m):
            nonlocal i
            s = subs[i] if i < len(subs) else "null"
            i += 1
            return s
        out = re.sub(r"%[rsd]", _sub, out)
        return out.replace("\x00", "%"), wa
    if isinstance(expr, ast.Name):
        node, where = lookup(expr.id, module)
        return resolve(node, where, depth + 1)
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        # `_auto._LOGIN_OVERLAY_JS` — a constant reached through an imported module alias.
        alias = expr.value.id
        m = MODULES.get(module, {})
        target = None
        for n in ast.walk(m.get("tree")) if m else []:
            if isinstance(n, ast.Import):
                for a in n.names:
                    if (a.asname or a.name) == alias:
                        target = a.name
        if target and target in MODULES:
            node, where = lookup(expr.attr, target)
            return resolve(node, where, depth + 1)
        raise Unresolvable(f"attribute {alias}.{expr.attr}")
    if isinstance(expr, ast.Call):
        f = expr.func
        if isinstance(f, ast.Name) and f.id == "with_slot_stop" and expr.args:
            t, _ = resolve(expr.args[0], module, depth + 1)
            return t, True
        if isinstance(f, ast.Attribute) and f.attr == "replace" and len(expr.args) == 2:
            t, w = resolve(f.value, module, depth + 1)
            try:
                a, _ = resolve(expr.args[0], module, depth + 1)
                b, _ = resolve(expr.args[1], module, depth + 1)
                return t.replace(a, b), w
            except Unresolvable:
                return t, w
        if isinstance(f, ast.Attribute) and f.attr in ("format", "strip", "lstrip", "rstrip"):
            return resolve(f.value, module, depth + 1)
        raise Unresolvable(f"call {getattr(f, 'id', getattr(f, 'attr', '?'))}()")
    raise Unresolvable(type(expr).__name__)


def main():
    global ok
    t0 = time.time()
    chk("the TypeScript compiler is where build.bat needs it anyway", os.path.exists(TSC),
        f"{TSC} is missing — run the frontend install; this check cannot run without a parser")
    if not os.path.exists(TSC):
        return

    out = tempfile.mkdtemp(prefix="otoy_inpage_")
    sites, unresolved, unexpanded = [], [], []
    for module, info in MODULES.items():
        for node in ast.walk(info["tree"]):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("evaluate", "evaluate_handle") and node.args):
                continue
            key = f"{module}__L{node.lineno}"
            try:
                text, wrapped = resolve(node.args[0], module)
            except Unresolvable as e:
                unresolved.append((key, str(e)))
                continue
            final = bnd.with_slot_stop(text) if wrapped else text
            left = [m for m in MARKERS if m in final]
            if left:
                unexpanded.append((key, left))
            io.open(os.path.join(out, key + ".js"), "w", encoding="utf-8", newline="\n").write(
                "void (\n" + final + "\n);\n")
            sites.append(key)

    io.open(os.path.join(out, "tsconfig.json"), "w", encoding="utf-8").write(
        '{"compilerOptions":{"allowJs":true,"checkJs":true,"noEmit":true,"target":"es2020",'
        '"lib":["es2020","dom","dom.iterable"],"skipLibCheck":true,"types":[]},'
        '"include":["*.js"]}')
    r = subprocess.run([TSC, "-p", out, "--pretty", "false"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", shell=True)
    undefined, syntax = defaultdict(set), {}
    for ln in (r.stdout + r.stderr).splitlines():
        m = re.match(r"(.+?)\((\d+),(\d+)\): error TS(\d+): (.*)", ln)
        if not m:
            continue
        key, code, msg = os.path.basename(m.group(1))[:-3], int(m.group(4)), m.group(5)
        # BY MESSAGE, NOT BY CODE. TypeScript reports an undefined name as TS2304 — unless a
        # similarly-spelt name IS defined, when it becomes TS2552 "Cannot find name 'x'. Did you
        # mean 'y'?" (and TS2662/TS2663 for members). The first version kept TS2304 only, and the
        # mutation proof caught it: renaming the fixed helper to `_flatX` left every `_flat(...)`
        # call undefined and the suite GREEN, because the diagnostic had changed its number.
        nm = re.search(r"Cannot find name '([^']+)'", msg)
        if nm:
            undefined[key].add(nm.group(1))
        elif 1000 <= code < 2000 and key not in syntax:
            syntax[key] = msg[:70]

    print(f"\n  {len(sites) + len(unresolved)} in-page programs, {len(sites)} reconstructed, "
          f"tsc took {time.time() - t0:.1f}s")

    print("\nevery name the browser will be asked for exists")
    chk(f"no program calls a name nobody defined ({len(undefined)} do)", not undefined,
        "\n" + "\n".join(f"           {k:40} {sorted(v)}" for k, v in sorted(undefined.items())))
    chk(f"no program reaches the browser with a marker unexpanded ({len(unexpanded)} do)",
        not unexpanded,
        "\n" + "\n".join(f"           {k:40} {v}" for k, v in unexpanded)
        + "\n           — a script wrapped at one call site and not another; wrap it where it is defined")
    chk(f"every reconstructed program parses ({len(syntax)} do not)", not syntax,
        "\n" + "\n".join(f"           {k:40} {v}" for k, v in sorted(syntax.items()))
        + "\n           — usually the resolver mis-built it; fix the resolver, do not waive the program")

    print("\nand the scan cannot go quiet")
    # 371 today. A floor well under that lets programs be deleted; it does not let the resolver
    # break and report a tree of zero programs as clean.
    chk(f"the resolver reached the programs ({len(sites)} rebuilt)", len(sites) >= 300,
        "a resolver that rebuilds nothing finds nothing wrong")
    # The resolver cannot follow a helper FUNCTION that returns JS, or a runtime expression (the
    # MCP server's evaluate tool). Four today, all checked by hand and marker-free. If this
    # grows, look at what it stopped following — those programs are not being checked.
    chk(f"few enough programs escape the resolver to be read by hand ({len(unresolved)})",
        len(unresolved) <= 8,
        "\n" + "\n".join(f"           {k:40} {v}" for k, v in unresolved))


main()
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
