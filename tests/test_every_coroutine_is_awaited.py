"""Nothing calls an async function and throws the result away.

THE HAZARD, named by an adversarial review of the pre-Create cut and worth a suite of its own:

    await _finalize_form_before_create(page)

That helper is seven awaits in a row — fill required fields, set the secondary text, guarantee
the prompt is not blank, clamp learned constraints, apply text limits, verify spoken text,
pre-emptively self-heal. Drop the `await` and Python builds the coroutine, discards it, and
RAISES NOTHING. Create is then pressed on a half-filled form, and the failure surfaces hundreds
of lines later as a site rejection with no connection to its cause — one wasted generation per
model, on every model, until someone notices.

Python does emit a "coroutine was never awaited" RuntimeWarning, which is invisible in a
console that is already printing a hundred lines a model, and completely invisible in a
scheduled run nobody is watching.

This reads every call in every module and checks it against the async functions those modules
define. It is cheap and it is exhaustive, which is the right shape for a mistake that is
trivial to make, silent when made, and expensive when it lands in the run path.

DELIBERATE EXCEPTIONS. A coroutine handed to asyncio.create_task / ensure_future / gather /
wait_for is not being thrown away — that is how a background task is started, and the watcher
and the tray minimiser both do it on purpose.
"""
import ast
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# Handing a coroutine to one of these is what STARTS it — not what loses it.
SCHEDULERS = {"create_task", "ensure_future", "gather", "wait_for", "shield", "run",
              "run_until_complete", "wait", "as_completed", "to_thread",
              # This project's own: it takes a coroutine and runs it under a deadline so a
              # hung finishing step cannot hold a completed run open forever.
              "_finishing_step",
              # threading.Thread(target=asyncio.run, args=(_run(),)) — the coroutine is built
              # here and run by the thread. The dashboard browser is started exactly this way.
              "Thread"}

# PER FILE, NOT GLOBALLY. Matching names across the whole project reports a plain function
# as a dropped coroutine whenever some OTHER module happens to define an async function of the
# same name — schedule_tasks has a synchronous `_run`, and that is exactly what happened.
# A call is only judged against the async functions its own module defines, plus the ones it
# imports by name from a sibling module.
async_names, files = {}, []
for f in sorted(os.listdir(BASE)):
    if not f.endswith(".py"):
        continue
    try:
        tree = ast.parse(io.open(os.path.join(BASE, f), encoding="utf-8").read())
    except Exception:
        continue
    files.append((f, tree))
    async_names[f] = {n.name for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)}

# `from oa_upload import select_video_from_platform` makes that name async HERE too.
for f, tree in files:
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            src_file = n.module.split(".")[-1] + ".py"
            for al in n.names:
                if al.name in async_names.get(src_file, ()):
                    async_names[f].add(al.asname or al.name)

# AND THE MODULE-QUALIFIED FORM, which this sweep never looked at.
#
# `import discover_models as _disc` then `_disc._wait_for_site_recovery(...)` is a call to an
# async function, and dropping its await raises nothing at all — the same silent failure the
# whole suite exists for. The scan only inspected bare `foo()` names, so every cross-file call
# written this way was invisible to it, and the scripts use that form constantly
# (`_auto.refresh_balance_only`, `_bsess.restore_async`, `_disc._wait_for_site_recovery`).
#
# alias -> which file it points at, from `import X as Y` and plain `import X`.
alias_module = {}
for f, tree in files:
    m = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for al in n.names:
                m[al.asname or al.name.split(".")[0]] = al.name.split(".")[-1] + ".py"
    alias_module[f] = m

_total = sum(len(v) for v in async_names.values())
print(f"1) THE ASYNC SURFACE ({_total} async names across {len(files)} files)")
chk("there is a real async surface to check", _total > 40, _total)


def scheduled_calls(tree):
    """Calls whose arguments are coroutines by design — starting one, not losing it."""
    out = set()
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fname = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
        if fname in SCHEDULERS:
            for a in list(n.args) + [k.value for k in n.keywords]:
                for sub in ast.walk(a):
                    if isinstance(sub, ast.Call):
                        out.add((sub.lineno, sub.col_offset))
    return out


print()
print("2) EVERY CALL TO AN ASYNC FUNCTION IS AWAITED")
dropped = []
for f, tree in files:
    exempt = scheduled_calls(tree)
    awaited = {(n.value.lineno, n.value.col_offset) for n in ast.walk(tree)
               if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)}
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        # BOTH SHAPES: a bare `foo()`, and a module-qualified `_mod.foo()`.
        shown = None
        if isinstance(n.func, ast.Name):
            if n.func.id in async_names.get(f, ()):
                shown = f"{n.func.id}()"
        elif isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name):
            mod = alias_module.get(f, {}).get(n.func.value.id)
            if mod and n.func.attr in async_names.get(mod, ()):
                shown = f"{n.func.value.id}.{n.func.attr}()"
        if shown is None:
            continue
        where = (n.lineno, n.col_offset)
        if where in awaited or where in exempt:
            continue
        dropped.append(f"{f}:{n.lineno} {shown}")

for d in dropped[:12]:
    print(f"    {d}")
chk("no coroutine is created and discarded", not dropped,
    f"{len(dropped)} call(s) build a coroutine nothing ever runs — Python raises nothing")

print()
print("3) THE ONE THIS CAME FROM, specifically")
# Named rather than left to the sweep: it is the highest-cost instance, it sits directly before
# the Create click, and its whole failure mode is being invisible.
auto = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(auto)
helper = [n for n in ast.walk(tree)
          if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
          and n.name == "_finalize_form_before_create"]
chk("the pre-Create failsafe helper exists", len(helper) == 1)
if helper:
    chk("and it is async", isinstance(helper[0], ast.AsyncFunctionDef))
calls = [n for n in ast.walk(tree)
         if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_finalize_form_before_create"]
awaited_here = [n.lineno for n in ast.walk(tree)
                if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)
                and getattr(n.value.func, "id", "") == "_finalize_form_before_create"]
chk("it is called exactly once", len(calls) == 1, len(calls))
chk("and that call is awaited", len(awaited_here) == len(calls), f"{awaited_here} vs {len(calls)}")

print()
print("4) IT RUNS BEFORE CREATE IS PRESSED, not after")
# Ordering is the other half. The failsafes are worth nothing if they land after the click.
# INSIDE THE ONE FUNCTION THAT DOES BOTH — two wrong versions preceded this, and the way each
# was wrong is worth keeping.
#
#   1. `i_fill < auto.index("created = await click_create(", i_fill)` is arithmetically ALWAYS
#      TRUE: a search STARTING at i_fill can only return a larger offset. It passed no matter
#      where the click was, including if the failsafes ran after it.
#   2. Comparing the first occurrence of each across the WHOLE FILE then reported a failure
#      that was not real: the first `click_create(` sits in a different function
#      (_explain_why_create_would_not_press) hundreds of lines earlier, so the two offsets
#      were never comparable in the first place.
#
# The claim is about ORDER WITHIN ONE FUNCTION, so the comparison has to happen there.
import ast as _ast2  # noqa: E402

_owner = next(n for n in _ast2.walk(_ast2.parse(auto))
              if isinstance(n, (_ast2.FunctionDef, _ast2.AsyncFunctionDef))
              and "_finalize_form_before_create(page)" in
                  "\n".join(auto.splitlines()[n.lineno - 1:n.end_lineno])
              and "created = await click_create(" in
                  "\n".join(auto.splitlines()[n.lineno - 1:n.end_lineno]))
_seg = "\n".join(auto.splitlines()[_owner.lineno - 1:_owner.end_lineno])
_fin = _seg.index("await _finalize_form_before_create(page)")
_clk = _seg.index("created = await click_create(")
chk(f"the form is finalised before the Create click (in {_owner.name})", _fin < _clk,
    f"finalise at +{_fin}, click at +{_clk} within that function — the failsafes must "
    f"precede the click or they are decoration")
# THIS USED TO ASSERT `_fin >= 0 and _clk >= 0`, which cannot be false: str.index() RAISES
# when the substring is absent, so reaching this line already proves both were found. It was
# written to guard against comparing offsets from two different functions — a real concern, and
# one the assertion did not express. The thing to check is that the segment is ONE function's
# body, which is what makes the comparison above mean anything.
chk("...and both offsets come from the same function body",
    _seg.count("\nasync def ") + _seg.count("\ndef ") == 0,
    f"the slice taken for {_owner.name} contains another def, so the two offsets may be "
    f"measured in different functions and comparing them says nothing")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
