"""The watcher must not abandon browsers, hang forever recovering, or claim it is fine when dead.

The watcher is the thing that decides whether a model's generation actually succeeded. It runs
a headless browser on a 12-second tick and rebuilds it when the page dies. Three defects sat on
that recovery path.

1. AN ABANDONED CHROMIUM. The launcher starts a browser and then builds a context and a page on
   it. If either of those raises, nothing holds a reference to the browser that was already
   launched — and Playwright's Browser has no finaliser, so that Chromium survives to the end of
   the run. The loop retries every 12 seconds, so failed attempts stack up on a machine that is
   by definition already struggling. Nothing sweeps them mid-run.

2. AN UNBOUNDED RECOVERY. The relaunch was the ONE await in that loop with no timeout, in a loop
   that bounds everything else. It begins by reading storage_state from the MAIN browser — and a
   wedged browser stack is precisely what makes us relaunch. So the recovery could hang forever,
   taking every remaining confirmation with it while the drain phase spent its full 40-minute
   deadline on a watcher that would never tick again.

   These two are ONE change. The timeout cancels the relaunch mid-launch, which is a brand-new
   way to abandon a browser — so bounding the wait WITHOUT fixing ownership makes the leak more
   frequent, not less. And the ownership handler must catch BaseException, because
   asyncio.CancelledError is not an Exception.

3. A HEARTBEAT THAT LIED. The failure-streak reset and the "heartbeat" record sat OUTSIDE the
   liveness check, so a permanently dead page wrote a healthy heartbeat every twelve seconds.
   The diagnostics said everything was fine while nothing was being confirmed — and the edit
   round's own docstring already blames that reading for a round that was lost.

WHAT A DEAD WATCHER ACTUALLY COSTS, which is the opposite of what one might guess: miss_streak
is only incremented inside the confirmation pass, which never runs on a dead page — so models
are NOT marked "never appeared". They stay pending and are reported as tentative SUCCESS. A
silent false pass.

TWO THINGS DELIBERATELY NOT CHANGED, both of which look like the obvious fix:
  * The close-then-launch ORDER is correct. The relaunch fires because the page is already
    closed, so there is nothing to preserve, and reordering would only guarantee two headless
    Chromiums coexist during the launch — on an 8GB laptop, at the exact moment memory pressure
    is the likeliest reason the first one died.
  * The stale _watcher_browser reference is left alone. Setting it to None would turn a harmless
    dangling reference into a lost run report: the shutdown evaluates `watcher_browser.close()`
    as an ARGUMENT, so None raises AttributeError before the guard that would have caught it,
    and the run's finished results are discarded.
"""
import ast
import asyncio
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


import oa_watcher as watcher  # noqa: E402

src = read("oa_watcher.py")
tree = ast.parse(src)


print("1) BEHAVIOUR — a launch that fails part-way closes the browser it started")
# THIS USED TO PROVE A COPY OF THE PATTERN RATHER THAN THE PATTERN. The suite defined its own
# launch-then-fail function with the same try/except/close shape and asserted that the copy
# closed its browser — which it always would, because the copy was four lines long and both it
# and its check lived in this file. Delete `await watcher_browser.close()` from the real
# launcher and this section stayed green. A test carrying its own implementation is a test that
# Python still works.
#
# So it calls the real one. _launch_hidden_history_watcher takes the playwright handle and the
# main browser context as arguments, which is the whole seam needed: hand it a chromium whose
# browser raises when the context is built, then ask that browser whether it was closed. The
# three module-level names it reaches for are stubbed for the duration and put back.
class _FakeBrowser:
    def __init__(self, fail_with):
        self.closed = False
        self._fail_with = fail_with

    async def new_context(self, **kw):
        raise self._fail_with

    async def close(self):
        self.closed = True


class _FakeContext:
    async def storage_state(self):
        return {"cookies": [], "origins": []}


async def _run_the_real_launcher(exc):
    """Drive the real launcher with the context build raising `exc`.

    → (the browser it started, whatever came back out of it). Both halves matter: closing the
    browser and then returning normally would hand the caller a half-built watcher that looks
    fine and confirms nothing, which is worse than the leak."""
    made = []

    class _Chromium:
        async def launch(self, **kw):
            made.append(_FakeBrowser(exc))
            return made[-1]

    class _Playwright:
        chromium = _Chromium()

    stubs = {"_ledger": lambda *a, **k: None,
             "_no_throttle_args": lambda *a, **k: [],
             "_bsess": type("S", (), {"launch_args": staticmethod(lambda a: a)})()}
    saved = {n: getattr(watcher, n) for n in stubs}
    for n, v in stubs.items():
        setattr(watcher, n, v)
    try:
        await watcher._launch_hidden_history_watcher(_Playwright(), _FakeContext(), None)
        return (made[0] if made else None), None
    except BaseException as raised:                       # noqa: BLE001 - the point of the test
        return (made[0] if made else None), raised
    finally:
        for n, v in saved.items():
            setattr(watcher, n, v)


for label, exc in (("an ordinary error", RuntimeError("boom")),
                   ("A CANCELLATION (what the relaunch timeout raises)",
                    asyncio.CancelledError())):
    browser, raised = asyncio.run(_run_the_real_launcher(exc))
    chk(f"{label} still closes the browser", browser is not None and browser.closed is True,
        "an unreachable Chromium survives to the end of the run — Playwright has no finaliser")
    chk("  ...and comes back out rather than returning a half-built watcher",
        type(raised) is type(exc),
        f"got {raised!r} — the caller would treat a dead watcher as a live one")


print("\n2) the launcher really uses that pattern, and catches the right exception type")
launcher = next(n for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == "_launch_hidden_history_watcher")
lsrc = "\n".join(src.splitlines()[launcher.lineno - 1:launcher.end_lineno])
chk("the context/page build is wrapped", "except BaseException:" in lsrc,
    "nothing else holds a reference to the browser at that point")
# TWO SEPARATE CLAIMS, checked separately. This was written as
#     (A and B) or A
# which collapses to just A, because `and` binds tighter than `or` — so the re-raise half was
# dead and the check was green on the fallback alone. Verified: A was true and B was false.
chk("the handler closes the browser", "await watcher_browser.close()" in lsrc)
# THE HANDLER ITSELF, taken from the syntax tree rather than by slicing text to the end of the
# function — the first attempt sliced from `except BaseException:` to the end of `lsrc`, which
# includes everything after the try, so it ended on the function's `return` and reported a
# missing re-raise that was there all along.
_try = next(t for t in ast.walk(launcher)
            if isinstance(t, ast.Try)
            and any(isinstance(h.type, ast.Name) and h.type.id == "BaseException"
                    for h in t.handlers))
_outer = next(h for h in _try.handlers
              if isinstance(h.type, ast.Name) and h.type.id == "BaseException")
chk("and RE-RAISES rather than swallowing the failure",
    isinstance(_outer.body[-1], ast.Raise),
    "swallowing it would hand the caller a half-built watcher that looks fine")
chk("BaseException, not Exception — CancelledError is not an Exception",
    "except Exception:\n        try:\n            await watcher_browser.close()" not in lsrc,
    "the relaunch timeout cancels this coroutine mid-launch; catching Exception leaks there")

print("\n3) the recovery is bounded")
chk("a relaunch timeout exists", "RELAUNCH_TIMEOUT_S" in src)
# COUNTED, NOT NUMBERED. This asked for exactly two bounded call sites, which was true when
# there were two copies of the same three lines. Both now go through one helper that bounds the
# wait and names what went wrong — so the number went DOWN while the property got stronger, and
# a check that insists on two would have argued for keeping the duplication. The property is
# what it always was: nothing calls relaunch() without a deadline.
_n_bounded = src.count("asyncio.wait_for(relaunch(), timeout=RELAUNCH_TIMEOUT_S)")
chk("EVERY relaunch call site is bounded", _n_bounded >= 1 and "await relaunch()" not in src,
    f"{_n_bounded} bounded; a bare `await relaunch()` remaining: "
    f"{'yes' if 'await relaunch()' in src else 'no'}")
chk("the existing handlers still catch it (TimeoutError is an Exception)",
    "except Exception as e:" in src)

print("\n4) the heartbeat only fires when the page is actually alive")
loop_fn = next(n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and "heartbeat" in "\n".join(src.splitlines()[n.lineno - 1:n.end_lineno])
               and n.name != "_launch_hidden_history_watcher")
body = "\n".join(src.splitlines()[loop_fn.lineno - 1:loop_fn.end_lineno])
hb = body.index('_write_watcher_debug("heartbeat"')
guard = body.index("if page_alive:")
chk("liveness is decided before the heartbeat is written", guard < hb)
chk("and the heartbeat is INSIDE that branch",
    body[guard:hb].count("else:") == 0,
    "outside it, a permanently dead page logged a healthy heartbeat every 12 seconds")
chk("a dead page records no_page instead", '_write_watcher_debug("no_page"' in body)
chk("liveness and 'is there work' are separate questions",
    "if load_pending_confirmations():" in body
    and "not watcher_page.is_closed() and load_pending_confirmations()" not in body,
    "folded together, a healthy watcher with nothing to confirm reads as a dead page")
# Only the else branch itself, up to the first `except` — a fixed-size window ran straight
# past it into the exception handler, which legitimately DOES increment, and reported correct
# code as broken.
_else_body = body[body.index('_write_watcher_debug("no_page"'):]
_else_body = _else_body[:_else_body.index("except")]
chk("a dead page does NOT increment the failure streak",
    "consecutive_failures +=" not in _else_body,
    "the page_dead branch already retries every tick; incrementing here fires a second "
    "relaunch and doubles browser churn at the worst moment")
chk("...while a genuine check failure still does",
    "consecutive_failures += 1" in body,
    "the streak is what triggers the forced rebuild for a wedged-but-open page")

print("\n5) the two things that must NOT be 'fixed'")
eng = read("otoy_automation.py")
rl = eng[eng.index("async def _relaunch_watcher"):]
rl = rl[:rl.index("\n    async def ", 10)] if "\n    async def " in rl[10:] else rl[:1200]
chk("the old browser is still closed BEFORE the new one is launched",
    rl.index("close()") < rl.index("_launch_hidden_history_watcher"),
    "reordering guarantees two headless Chromiums coexist on an 8GB laptop at the exact "
    "moment memory pressure is the likeliest reason the first one died")
chk("_watcher_browser is not blanked before the relaunch",
    "watcher_browser = None" not in rl,
    "the shutdown evaluates watcher_browser.close() as an ARGUMENT, so None raises "
    "AttributeError before the guard that would have caught it — and the run's finished "
    "results are thrown away")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
