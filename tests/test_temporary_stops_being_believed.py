"""A "temporary" error that never lifts is not temporary, and was hiding fifteen models.

MEASURED ACROSS THE THREE RUNS OF 2026-08-30. Fifteen models answered

    "We're experiencing a temporary technical issue. Please try again in a few moments."

on every attempt of every run — the whole LTX v2 family, the whole Pika family, Omni Zero,
OmniPart, Minimax Voice Design, two Bria Fibo variants, Meshy v6. Of the thirty-two failures
filed as site-side, THIRTY had never once succeeded in any run.

record_failure's TRANSIENT branch returns before every learner below it, on reasoning that is
right about a genuine hiccup: a site outage must not count against a healthy model or push it
past MAX_CONSECUTIVE_FAILURES. What it had no way to notice is how OFTEN the hiccup struck.
LTX v2's hint sat at consecutive_failures: 0 for three runs and eighteen-odd attempts, learning
nothing, because nothing ever looked at it twice.

WHAT THIS DOES NOT DECIDE. It does not conclude the fault is ours — it concludes only that "try
again in a few moments" has stopped describing this model, so the failure should be diagnosed
and reported like any other. If the cause really is theirs, the write-up says so with evidence
instead of filing it under weather for a fourth run.

AND A MODEL THAT HAS EVER SUCCEEDED IS NEVER SUBJECT TO IT. That success is proof the model can
work, so a genuine outage during a long run cannot start blaming it. That guard is the half
that keeps this from becoming the auto-skip bug the original comment was written to prevent.
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_learning as L                                                  # noqa: E402

MSG = ("We're experiencing a temporary technical issue. Please try again in a few moments. "
       "We apologize for the inconvenience.")

print("THE MESSAGE IS STILL READ AS TRANSIENT")
chk("classified TRANSIENT", L.classify_error(MSG) == "TRANSIENT",
    "the reading was never wrong; only the assumption that it stays true")

print("\nA MODEL THAT HAS NEVER SUCCEEDED IS BELIEVED, THEN DIAGNOSED")
hints = {}
for _i in range(1, L._TRANSIENT_PATIENCE):
    hints = L.record_failure(hints, "Probe Never", MSG, False) or hints
_e = hints.get("Probe Never", {})
chk(f"believed for the first {L._TRANSIENT_PATIENCE - 1} hits",
    _e.get("consecutive_failures", 0) == 0,
    f"counted {_e.get('consecutive_failures')} — a real outage would blame a healthy model")
chk("  and the hits are counted while it is believed",
    _e.get("transient_hits") == L._TRANSIENT_PATIENCE - 1, f"{_e.get('transient_hits')}")

hints = L.record_failure(hints, "Probe Never", MSG, False) or hints
_e = hints.get("Probe Never", {})
chk("once patience runs out the failure is counted like any other",
    _e.get("consecutive_failures", 0) >= 1,
    "still 0 — the model stays invisible to every learner below the branch")

print("\n...but proof it can work buys unlimited patience")
# The guard that keeps this from becoming the auto-skip bug the original comment prevented.
good = {"Probe Good": {"ever_succeeded": True}}
for _ in range(L._TRANSIENT_PATIENCE + 4):
    good = L.record_failure(good, "Probe Good", MSG, False) or good
_g = good.get("Probe Good", {})
chk("a model that has succeeded is never blamed for the weather",
    _g.get("consecutive_failures", 0) == 0,
    f"counted {_g.get('consecutive_failures')} against a model known to work")
chk("  even though its hits are still counted",
    _g.get("transient_hits", 0) >= L._TRANSIENT_PATIENCE)

print("\n...and a success clears the tally")
# Otherwise a model that recovers carries its old hits forever and trips on the next outage.
cleared = L.record_success(dict(good), "Probe Good")
_c = (cleared or {}).get("Probe Good", {})
chk("recording a success forgets the transient hits", not _c.get("transient_hits"),
    f"left {_c.get('transient_hits')}")
chk("  and marks the model as proven", _c.get("ever_succeeded") is True)

print("\nAND THE PATIENCE IS WORTH MORE THAN ONE RUN")
# Fewer than a run's worth would blame a model for a single bad night; the fifteen models this
# was written for racked up eighteen-plus across three runs while nothing looked at them.
chk("patience covers more than a single run of attempts",
    L._TRANSIENT_PATIENCE >= L.MAX_MODEL_ATTEMPTS * 2,
    f"{L._TRANSIENT_PATIENCE} vs {L.MAX_MODEL_ATTEMPTS} attempts per run")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
