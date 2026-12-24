"""A scan does not rewrite the whole catalogue after every model — and loses none of them.

THE COST. The per-model scan loop saved the entire multi-megabyte catalogue after each model.
On a full 1,147-model refresh that is 1,147 whole-file writes, and the catalogue is the biggest
file this project has. Measured at indent=2 it was 88.5ms per write — roughly 100 seconds of a
scan spent re-serialising a file that had gained one entry.

WHY 10 AND NOT 200, which is what the copy loop seventy lines above uses. That loop copies a
model's profile from the master catalogue: a dict copy, instant to redo, so losing 200 to a crash
costs nothing. A SCANNED model is a page load, a model selection and a deep scan — seconds each —
so the identical-looking number would throw away half an hour of work. The same question with a
different answer, which is exactly the kind of thing that gets copied across without noticing.

AND THE FLUSH IS THE WHOLE RISK. Batching without one silently drops the final one to nine
models of every scan, and they are the most expensive ones to redo. It is also the path a Stop
takes — the loop breaks and comes straight to it — so a cancelled scan keeps the work it did.
"""
import ast
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


src = io.open(os.path.join(BASE, "discover_models.py"), encoding="utf-8").read()
tree = ast.parse(src)

owner = {}
for f in ast.walk(tree):
    if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for k in ast.walk(f):
            owner[k] = f

# The scan loop is the one that calls select_model_and_scan — found that way rather than by
# line number or function name, so it keeps pointing at the right code when either changes.
scan_loop = None
for n in ast.walk(tree):
    if not isinstance(n, ast.For):
        continue
    seg = ast.get_source_segment(src, n) or ""
    if "select_model_and_scan(" in seg and "save_discovered(" in seg:
        scan_loop = n
        break

print("1) THE PER-MODEL SAVE IS BATCHED")
chk("the scan loop was found", scan_loop is not None,
    "nothing here is checking anything if the loop moved and this did not")

if scan_loop:
    seg = ast.get_source_segment(src, scan_loop) or ""
    saves = [n for n in ast.walk(scan_loop)
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "save_discovered"]
    chk(f"it still saves as it goes ({len(saves)} call)", len(saves) == 1,
        "batching by removing the save entirely would lose a whole scan to one crash")
    guarded = [n for n in ast.walk(scan_loop)
               if isinstance(n, ast.If)
               and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "save_discovered"
                       for c in ast.walk(n))]
    chk("  and the save sits behind a batch condition", bool(guarded),
        "an unguarded save here is one whole-file write per scanned model")
    if guarded:
        test = ast.unparse(guarded[0].test)
        chk(f"  which counts models ({test})", "%" in test,
            "a condition that is not a modulus is not a batch")
        # SMALL, and the number is the point. Reuse the copy loop's 200 and a crash throws
        # away half an hour of page loads.
        mod = [int(x.value) for x in ast.walk(guarded[0].test)
               if isinstance(x, ast.Constant) and isinstance(x.value, int)]
        chk(f"  and the batch is small enough to lose safely ({mod})",
            mod and max(mod) <= 25,
            "a scanned model costs seconds to redo, unlike a copied one — see the copy loop")

print("\n2) AND NOTHING SCANNED IS LOST AT THE END")
# The risk batching introduces, and the only one: without a flush the last few models of every
# scan are dropped, and they are the most expensive ones to redo.
fn = owner.get(scan_loop) if scan_loop else None
chk("the enclosing function was found", fn is not None)
if fn:
    body = src.splitlines()[fn.lineno - 1:fn.end_lineno]
    tail = "\n".join(body[-14:])
    chk("it flushes after the loop", "save_discovered(discovered)" in tail,
        "without this the final one to nine models of every scan are silently discarded")
    # After the loop, not inside it — a flush that is still indented into the loop is just
    # the unbatched save again.
    flush = [n for n in ast.walk(fn)
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "save_discovered"
             and n.lineno > scan_loop.end_lineno]
    chk("  and the flush is outside the loop, not another save inside it", bool(flush),
        "a save after the loop is what makes the batch safe; one inside it is the cost again")

print("\n3) THE COPY LOOP IS UNTOUCHED")
# It is right as it is, and it is the thing most likely to be "made consistent" by someone
# reading only one of the two.
copy_loop = None
for n in ast.walk(tree):
    if isinstance(n, ast.For):
        seg = ast.get_source_segment(src, n) or ""
        if "master_entry" in seg and "save_discovered(" in seg:
            copy_loop = n
            break
chk("the copy loop still batches at its own, larger number", copy_loop is not None
    and "i % 200" in (ast.get_source_segment(src, copy_loop) or ""),
    "a copied model is a dict copy; it can afford a much bigger batch than a scanned one")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
