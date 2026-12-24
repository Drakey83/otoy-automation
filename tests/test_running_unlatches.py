""""Running" must stop being true once the run is gone — including when the run was killed.

REPORTED BY THE AUDIT, confirmed in the code: after a run was killed, the dashboard showed no
Start Run button and a Cancel that cancelled nothing, for the rest of the session. Restarting
the app was the only way out.

The cause is a shape that looks completely reasonable:

    const logIsFresh = Number.isFinite(endedAt) && (Date.now() - endedAt) < 120_000
    const running = automationRunning || (activePhase && logIsFresh)

inside a useMemo whose dependencies are the models, the results, the log and the flag.

While a run is alive the log changes every few seconds, so the memo recomputes and the
comparison against Date.now() is re-made. The moment the run is KILLED the log stops changing
— and so nothing in that dependency list ever changes again. The memo never re-runs, and
`running` stays frozen at whatever it was the last time it did: true.

Time was being read, but nothing was watching the clock. The fix is a slow tick in the
dependency list so the question gets asked again.

This is asserted at source level, because the failure is a React scheduling property rather
than a value a pure function returns — a test that called the arithmetic directly would pass
on the broken version too, which is exactly how it survived.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


def code_only(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("//"))


raw = read("frontend/src/hooks/useRunProgress.ts")
src = code_only(raw)

print("1) the freshness test still exists and still bounds staleness")
chk("it compares the log's end time against now", "Date.now() - endedAt" in src)
chk("with a real staleness window", "120_000" in src,
    "without a bound, a killed run claims to be running forever by design")

print("\n2) something makes that comparison get RE-ASKED")
# The LAST dependency list in the file is the progress memo's. Anchoring on end-of-string
# found nothing, because the closing brace of the hook follows it.
_deps = re.findall(r"\}, \[([^\]]*)\]\)", src)
deps = _deps[-1] if _deps else ""
chk("the progress memo's dependency list was found", bool(deps), src.strip()[-160:])
chk("it depends on more than the log and the flag", "tick" in deps,
    f"deps are [{deps.strip()}] — every one of these stops changing when a run is killed, "
    f"so the memo never runs again and `running` freezes at true")

print("\n3) the tick is real, and it stops when the component goes")
# THE TIMER GOES THROUGH visibleInterval NOW, which is both the driving interval and the
# teardown in one — it owns the setInterval and returns the stop. The two checks below used to
# name the raw calls, which is the right question asked of the wrong layer once the timer moved:
# a hook that spells them out itself would now be the anomaly, since this interface's rule is
# that nothing repaints a window nobody is looking at.
chk("there is an interval driving it", "visibleInterval(" in src,
    "without a tick, `running` freezes at whatever it was when the run was killed")
chk("it is torn down on unmount", "useEffect(() => visibleInterval(" in src,
    "visibleInterval returns its own stop; returning it straight from the effect is what "
    "registers that as the cleanup — a leaked interval per mount is its own bug")
# THE CLAIM AND THE CONDITION HAD NOTHING TO DO WITH EACH OTHER. This asserted
# `"useEffect(() => {" in src`, which is true of every React hook ever written and says nothing
# whatever about whether the tick is gated. The evidence for "unconditionally" is two specific
# things, and both are now asked for: the effect's dependency array is EMPTY, so it is never
# torn down and rebuilt on a state change, and there is no early return inside it.
#
# It matters because the sibling effect in RunControls.tsx does exactly the opposite —
# `if (!running) return` with `[running]` deps — which is right there and wrong here: this tick
# is the thing that unlatches `running`, so gating it on `running` freezes it at true forever.
# That was the bug, and restarting the app was the only way out of it.
# The whole effect is one line now — `useEffect(() => visibleInterval(...), [])` — so the two
# facts that matter are read off that line rather than from a block: no dependencies, and no
# early return before the timer is started.
_eff = src[src.index("useEffect(() => visibleInterval("):]
_eff = _eff[:_eff.index("\n")]
chk("the tick's own effect takes no dependencies", _eff.rstrip().endswith(", [])"),
    f"{_eff.strip()!r} — a non-empty list rebuilds the timer on every change of it, and one "
    f"containing `running` stops the timer when a run ends")
chk("  and nothing returns early out of it", " return " not in _eff,
    f"{_eff.strip()!r} — an `if (!running) return` here is the original bug: this tick is what "
    f"unlatches `running`, so gating it on `running` freezes it at true")
# The PERIOD is what this section is really about, and it is now an argument to visibleInterval
# rather than to setInterval. Same number, same question: a tick slower than the staleness window
# cannot unlatch anything, so the run would stay stuck on "running" exactly as it did before.
_iv = re.search(r"visibleInterval\(.*?,\s*([0-9_]+)\)", src, re.S)
chk("the interval was found", _iv is not None,
    "the period could not be read out of the effect, so the check below is not looking at it")
if _iv:
    ms = int(_iv.group(1).replace("_", ""))
    chk("and it is well inside the staleness window", 0 < ms < 120_000,
        f"{ms}ms vs a 120000ms window — a tick slower than the window cannot unlatch anything")

print("\n3b) every input the memo reads is in its dependency list (the brief's C1, 2026-09-10)")
# `running = automationRunning || automationDraining || ...` read automationDraining and the list
# did not name it, so the figure went stale exactly when that input changed - the header could
# offer Start Run while a generation was still in flight. The dependency list is found by its
# closing shape rather than by line number.
_deps = re.search(r"\},\s*\[([^\]]*)\]\s*\)\s*\n\}\s*$", raw)
chk("the progress memo's dependency list was found", _deps is not None,
    "the closing `}, [...])` of the useMemo is not where it was")
_names = {n.strip() for n in (_deps.group(1).split(",") if _deps else [])}
chk("  and it names automationDraining", "automationDraining" in _names, sorted(_names))
chk("  and results, the log and the tick", {"results", "log", "tick"} <= _names, sorted(_names))

print("\n3c) a result that did not change keeps its identity (B38, 2026-09-10)")
# The log arrives as freshly parsed JSON, so every model's result was a new object on every changed
# poll and every memoised card re-rendered - against QueueCard's own promise that only the card
# whose result changed re-renders. The previous object is reused when every field is equal.
chk("the empty case is a shared constant", "?? NO_RESULTS" in raw and "const NO_RESULTS" in raw,
    "`?? {}` hands the memo a fresh object on every render with no log")
chk("the results are stabilised against the previous poll's",
    bool(re.search(r"const\s+results\s*=\s*useMemo\(\(\)\s*=>\s*stabilise\(rawResults,\s*priorResults\.current\)", raw)),
    "the memo must be handed the stabilised map, not the raw one")
chk("  reusing the prior object when every field is equal",
    bool(re.search(r"p\s*&&\s*sameResult\(p,\s*next\[name\]\)\s*\?\s*p\s*:\s*next\[name\]", raw)),
    "without the reuse the map is new AND every entry is new - nothing is stabilised")
chk("  and the prior map is remembered after render",
    "priorResults.current = results" in raw, "a ref that is never written compares against nothing")

print("\n4) the reason is recorded where the next person will find it")
chk("the trap is explained in the hook itself",
    "never runs again" in raw or "frozen at whatever" in raw,
    "this looks like a redundant dependency and will be 'cleaned up' otherwise")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
