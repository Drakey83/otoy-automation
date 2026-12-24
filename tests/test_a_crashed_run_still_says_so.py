"""A run that dies still tells you it died.

THE FAILURE THIS IS ABOUT. The interface learns a run has ended from exactly one thing: the
phase in the run log reaching 'complete'. That was the last line of the happy path, so an
automation that threw anywhere before it left the phase on 'main' or 'draining' for good. The
completion popup waits on that phase, and so does the Slack report.

Which means the worst case and the silent case were the same case: a queue left running
overnight that died at 3am produced no popup and no message. You came back to a window that had
simply stopped, with nothing anywhere saying why or how far it got.

WHAT IS *NOT* BROKEN, checked here too, because a fix aimed at the wrong thing is worse than
none. The run flag holds the owning process id and the server clears a flag whose owner is gone
within one status poll. The browser sits inside a context manager, so it tears down on an
exception the same as on a return. Both were reported as stranded by a crash; neither is. The
phase was the only one of the three with no second path, and asserting the other two here stops
this file being "rewritten" later to guard something that already guards itself.

HOW IT IS PROVEN. By running the real `main()` with a browser that refuses to start, and asking
what state the interface would be left reading. Not by looking for the word `finally` in the
source — that is the check this project keeps catching itself writing, and it passes just as
happily when the finally is there and does the wrong thing.
"""
import ast
import asyncio
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import otoy_automation as A                                    # noqa: E402


class FakeDashboard:
    """Only the parts main touches on the way out."""

    def __init__(self):
        self.run_phase = 'main'
        self.phases_set = []
        self.summaries = 0
        self.results = {}

    def set_phase(self, phase):
        self.run_phase = phase
        self.phases_set.append(phase)

    def print_summary(self):
        self.summaries += 1


class Boom(Exception):
    pass


def run_main_with(failure):
    """Run the real main() with the browser replaced by `failure`, and hand back the dashboard
    it was left holding."""
    dash = FakeDashboard()
    saved = {n: getattr(A, n) for n in
             ("async_playwright", "_announce_run", "_clear_last_runs_state",
              "_load_queue_and_history", "_post_slack_report_for_manual_run")}
    posted = []
    A._announce_run = lambda *_a, **_k: None
    A._clear_last_runs_state = lambda *_a, **_k: None
    A._load_queue_and_history = lambda: ([{"name": "Model A"}], {}, dash)
    A._post_slack_report_for_manual_run = lambda *_a, **_k: posted.append(1)
    A.async_playwright = failure
    try:
        raised = None
        try:
            asyncio.run(A.main())
        except BaseException as e:                 # noqa: BLE001 — the point is to catch anything
            raised = e
        return dash, raised, posted
    finally:
        for n, v in saved.items():
            setattr(A, n, v)


print("1) A CRASH REACHES THE INTERFACE")


def explodes():
    raise Boom("the browser would not start")


dash, raised, posted = run_main_with(explodes)

chk("the run is marked over", dash.run_phase == 'complete',
    f"phase is {dash.run_phase!r} — the popup waits on 'complete' and would never fire, so a "
    f"run that died overnight says nothing at all")
chk("and the failure is still raised, not swallowed", isinstance(raised, Boom),
    f"got {raised!r} — a crash the automation hides is a crash nobody fixes")
chk("the report goes out", posted == [1],
    "no Slack message either, which is the whole point when nobody is watching")
chk("the summary is printed once, not twice", dash.summaries == 1,
    f"printed {dash.summaries} times")


print("\n2) A NORMAL RUN IS NOT REPORTED TWICE")
# The guarantee must be invisible when nothing goes wrong. If it re-announces a run that already
# finished properly, every run gets two popups and the team channel gets two messages.
finished = FakeDashboard()
finished.run_phase = 'complete'
before = (finished.summaries, list(finished.phases_set))
A._end_the_run_even_if_it_crashed(finished, already_reported=True)
chk("a completed run is left alone",
    (finished.summaries, finished.phases_set) == before,
    "the cleanup re-ran on a run that had already finished")

# ...and the same when the report went out but the phase somehow did not.
half = FakeDashboard()
A._end_the_run_even_if_it_crashed(half, already_reported=True)
chk("a run that already reported is completed but not re-reported",
    half.run_phase == 'complete' and half.summaries == 0,
    f"phase {half.run_phase!r}, {half.summaries} summaries")


print("\n3) THE CLEANUP CANNOT ITSELF BECOME THE ERROR")
# It runs from a finally. Anything it throws REPLACES the real exception, so the log would show
# a confusing fault from the tidy-up and lose the actual cause.


class Hostile:
    run_phase = 'main'

    def set_phase(self, _p):
        raise RuntimeError("the log file is locked")

    def print_summary(self):
        raise RuntimeError("and so is this")


try:
    A._end_the_run_even_if_it_crashed(Hostile(), already_reported=False)
    survived = True
except BaseException as e:                          # noqa: BLE001
    survived = False
    detail = repr(e)
chk("a cleanup that fails does not replace the real error", survived,
    detail if not survived else "")


print("\n4) THE CLEANUP DOES NOT HOLD THE REPORT BEHIND A NICETY")
# This suite took 195 seconds and kept overrunning the gate's 180s budget, and the cause was not
# the suite. main()'s finally calls refresh_prompt_pool, which asks Claude for prompts the NEXT
# run will use — with claude_help's 180-second default. On a machine where that command does not
# answer, a finished run's own report waited three minutes behind it.
#
# TWO THINGS WERE WRONG AND ONLY FIXING BOTH HELPED. The refresh asks for 40 seconds now; that
# alone changed nothing, because the asker handed to it was a lambda taking only the prompt, so
# the timeout raised TypeError and the fallback asked with the default anyway. A wrapper that
# silently drops an argument is worse than no wrapper — the caller's intent looks honoured.
import oa_widgets as _W                                                  # noqa: E402

chk("the prompt refresh has its own short timeout", _W._PROMPT_POOL_TIMEOUT_S <= 60,
    f"{_W._PROMPT_POOL_TIMEOUT_S}s — this runs behind every finished run")
_seen = {}
_W.refresh_prompt_pool(lambda q, timeout=None, **_k: _seen.setdefault("t", timeout))
chk("  and it really reaches the asker", _seen.get("t") == _W._PROMPT_POOL_TIMEOUT_S,
    f"asked with timeout={_seen.get('t')}")
chk("  and the wrapper the engine hands over forwards keywords",
    "lambda p, _pu=purpose, **kw:" in io.open(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "otoy_automation.py"), encoding="utf-8").read(),
    "a wrapper taking only the prompt makes every caller's timeout unreachable")

print("\n5) WHAT A CRASH WAS *NOT* LEAVING BEHIND")
# Asserted so this file cannot later be widened to 'fix' things that are already safe.
src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(src)
main_fn = next(n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "main")

# The browser: still inside a context manager, which unwinds on an exception by construction.
withs = [n for n in ast.walk(main_fn) if isinstance(n, (ast.AsyncWith, ast.With))
         and any("async_playwright" in ast.unparse(i.context_expr) for i in n.items)]
chk("the browser is opened by a context manager, so an exception closes it", len(withs) == 1,
    f"{len(withs)} found — if this stops being a `with`, the browser really can be stranded")

# The run flag: cleared by the server when its owning process is gone.
state = io.open(os.path.join(BASE, "server_state.py"), encoding="utf-8").read()
live = state[state.index("def _flag_is_live"):]
live = live[:live.index("\ndef ", 1)] if "\ndef " in live[1:] else live
chk("a run flag whose process is gone is cleared by the server",
    "_pid_is_alive" in live and "os.remove(flag_path)" in live,
    "without this the interface would show 'running' forever after a crash")

# And the guarantee is wired into main rather than merely defined.
tries = [n for n in main_fn.body if isinstance(n, ast.Try)]
wired = any("_end_the_run_even_if_it_crashed" in ast.unparse(s)
            for t in tries for s in t.finalbody)
chk("the guarantee runs from main's finally", wired,
    "defined but not reached is how the last seven safeguards got here")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
