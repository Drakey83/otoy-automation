"""The stopwatch must actually be running, and it must name the lines where time is spent.

THIS ALREADY FAILED SILENTLY ONCE, which is why it is a suite rather than a comment.

The stage timers were added to run_model, the call that STARTS the stopwatch was lost in a
later edit, and the result looked completely wired: the `with _timing.stage(...)` blocks were
all still there, the code ran, nothing raised. But the timer returns early when no model has
begun, so every stage recorded nothing and the feature was dead. Exactly the failure it was
built to expose, in the thing built to expose it.

WHY THE FEATURE EXISTS AT ALL. Asked for directly, after I got the same question wrong three
times by reading logs:

    "you need to have better tools to be able to see what the automation is doing during the
     form filling periods and 'see' for yourself how long and how many times it sits there
     doing absolutely nothing"

The console log cannot answer that. It prints when something HAPPENS, so the gaps between
prints are precisely the thing in question — and from outside, a 200ms settle and a
twelve-second poll that found nothing are both just a gap. So the automation records its own
pauses: every wait, with the file and line that asked for it, and how many times.

RUN AGAINST A REAL BROWSER on purpose. The tracer works by wrapping a real Playwright page's
wait_for_timeout, and whether that wrapper survives, whether the awaits still work, and
whether the caller's line number is recoverable are all facts about the real object. A stub
page would answer however the stub was written.
"""
import ast
import asyncio
import io
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import oa_timing as T  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) THE ENGINE STARTS THE STOPWATCH — the thing that went missing")
src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(src)
lines = src.split("\n")
run_model = next((n for n in ast.walk(tree)
                  if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "run_model"),
                 None)
chk("run_model was found", run_model is not None)
body = "\n".join(lines[run_model.lineno - 1:run_model.end_lineno]) if run_model else ""

chk("run_model STARTS the stopwatch", "_timing.begin(" in body,
    "without this every stage below records nothing, silently — it has happened once already")
chk("it installs the wait tracer", "_timing.install_wait_tracer(" in body)
chk("and it reads the stopwatch out at the end", "_timing.finish()" in body)

# Ordering is the whole point: a begin() after the stages would be just as dead.
if body:
    i_begin = body.index("_timing.begin(")
    # `j == -1 or ...` USED TO BE THE CONDITION, and it is an escape hatch, not a guard: a stage
    # that has been renamed or deleted is not found, so the check passes without comparing
    # anything. Every one of these four stages is a real one that the timing report has a column
    # for, so a missing one is the more serious finding of the two and must not be the quiet way
    # to a green tick.
    for stage in ("'login'", "'select'", "'fill'", "'create'"):
        j = body.find(f"_timing.stage({stage})")
        chk(f"the {stage} stage is still timed at all", j != -1,
            "the timing report has a column for it, and nothing fills it")
        if j != -1:
            chk("  and begin() comes BEFORE it", i_begin < j,
                "a stopwatch started after the stage it is timing measures nothing")
    chk("and finish() comes after them all",
        body.index("_timing.finish()") > body.rindex("_timing.stage("))

print("\n2) THE STAGES REALLY RECORD — driven, not read")
T.begin("Probe")
import time as _t
with T.stage("select"):
    _t.sleep(0.20)
with T.stage("fill"):
    _t.sleep(0.30)
d = T.current().as_dict()
chk("a stage that ran has a duration", d.get("select", 0) >= 0.15, d)
chk("two stages are kept apart", d.get("fill", 0) >= 0.25 and d["fill"] > d["select"], d)
chk("the total covers both", d.get("total", 0) >= 0.45, d)

print("\n3) NESTED SUB-STAGES ARE NOT DOUBLE-COUNTED")
# upload happens INSIDE fill. Counting it in the sum would make 'unaccounted' negative and
# clamp silently to zero — a measurement that reads zero when it is wrong.
T.begin("Nested")
with T.stage("fill"):
    _t.sleep(0.10)
    with T.stage("upload"):
        _t.sleep(0.30)
_t.sleep(0.10)
d = T.current().as_dict()
chk("the sub-stage is reported", d.get("upload", 0) >= 0.25, d)
chk("it is NOT added to the top-level sum",
    T.current().unaccounted() >= 0.05,
    f"unaccounted={T.current().unaccounted():.2f} — if upload were summed with fill this "
    f"would clamp to 0 and hide the very gap it exists to show")

print("\n4) THE WAIT TRACER — against a real page")


async def drive():
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_wt_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            T.begin("Traced")
            T.install_wait_tracer(page)
            T.install_wait_tracer(page)          # idempotent — must not double-wrap
            with T.stage("fill"):
                # BOTH FROM ONE LINE, deliberately. Two waits on two different lines are two
                # different call sites and would each report x1 — correct, but it would not
                # prove the counter counts. A loop makes them the same site, so the count is
                # the thing under test.
                for _ in range(2):
                    await page.wait_for_timeout(700)
            return T.waits_summary()
    finally:
        shutil.rmtree(prof, ignore_errors=True)


try:
    total, rows = asyncio.run(drive())
    chk("waits are recorded at all", total >= 1.2, f"{total:.2f}s — the tracer captured nothing")
    chk("and not double-counted by installing twice", total < 2.4,
        f"{total:.2f}s — two wrappers would report roughly double the real wait")
    chk("the call SITE is named, with file and line", bool(rows) and ":" in rows[0][0], rows)
    chk("and how many times that site fired", bool(rows) and rows[0][2] == 2,
        f"{rows} — the same line waiting twice must report x2, or 'how many times it sits "
        f"there doing nothing' cannot be answered")
except Exception as e:
    chk("the tracer ran against a real page", False, repr(e))

print("\n4b) A BROKEN IN-PAGE PROGRAM IS LOUD, WHOEVER CATCHES IT")
# The tracer also wraps page.evaluate. 147 of the 242 try-blocks around a page.evaluate in this
# repo have a handler that says nothing (measured 2026-09-10), and two whole passes were dead
# behind them: a helper nobody wrote, and a program sent with its markers unexpanded. Neither
# could be seen from the log. The wrapper prints ONE line naming the program and the missing
# name, and re-raises exactly what it caught — so every caller behaves precisely as before.
import contextlib                                                          # noqa: E402
import io as _io                                                           # noqa: E402


async def drive_evaluate():
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_et_")
    out = {}
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            T.install_wait_tracer(page)
            T.install_wait_tracer(page)                    # idempotent — one wrapper, one line
            # A program calling a name nobody defined — the real shape, verbatim.
            buf = _io.StringIO()
            with contextlib.redirect_stdout(buf):
                try:
                    await page.evaluate("() => { const x = _flat('Style ID'); return x; }")
                    out["raised"] = False
                except Exception as e:
                    out["raised"] = True
                    out["err"] = str(e)
            out["said"] = buf.getvalue()
            # A program the SITE breaks — a TypeError from the DOM — is the caller's business
            # and must not be shouted about as though our program were malformed.
            buf2 = _io.StringIO()
            with contextlib.redirect_stdout(buf2):
                try:
                    await page.evaluate("() => { return null.foo; }")
                except Exception:
                    pass
            out["said_type"] = buf2.getvalue()
            # And a healthy program is untouched.
            out["ok"] = await page.evaluate("() => 1 + 1")
    finally:
        shutil.rmtree(prof, ignore_errors=True)
    return out


try:
    got = asyncio.run(drive_evaluate())
    chk("the exception still reaches the caller unchanged", got.get("raised") is True,
        "a wrapper that swallows would turn every caller's except into dead code")
    chk("  and it is the browser's own ReferenceError",
        "_flat" in got.get("err", "") and "not defined" in got.get("err", ""), got.get("err"))
    chk("the run log names the broken program", "A PROGRAM THE APP SENT IS BROKEN" in got.get("said", ""),
        repr(got.get("said"))[:200])
    chk("  with the missing name and where it was sent from",
        "_flat" in got.get("said", "") and "test_timing_actually_records.py:" in got.get("said", ""),
        repr(got.get("said"))[:200])
    chk("  exactly once, though the tracer was installed twice",
        got.get("said", "").count("A PROGRAM THE APP SENT IS BROKEN") == 1, repr(got.get("said"))[:200])
    chk("a TypeError from the page is left to the caller, not shouted",
        "A PROGRAM THE APP SENT IS BROKEN" not in got.get("said_type", ""), repr(got.get("said_type")))
    chk("a healthy program returns its value untouched", got.get("ok") == 2, got.get("ok"))
except Exception as e:
    chk("the evaluate tracer ran against a real page", False, repr(e))

print("\n5) IT CAN NEVER BREAK A RUN")
# A diagnostic that can fail the thing it measures is worse than no diagnostic.
class Hostile:
    """A page that refuses to be wrapped."""
    @property
    def wait_for_timeout(self):
        raise RuntimeError("nope")

try:
    T.install_wait_tracer(Hostile())
    chk("wrapping a page that refuses is survivable", True)
except Exception as e:
    chk("wrapping a page that refuses is survivable", False, repr(e))

T.begin("x")
chk("finish() with no waits recorded still returns the stages", T.finish() is not None)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
