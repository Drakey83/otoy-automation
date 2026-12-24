"""A model that got markedly slower than its own history is named in the report.

THE ONE KIND OF SITE REGRESSION NOTHING ELSE IN THIS APP CAN SEE. Every other check asks "did
this run work". A model that used to take thirty seconds and now takes nine hundred works
perfectly — it succeeds, its card goes green, and the report counts it among the successes. The
run has no memory, so there is nothing to compare against and nothing to notice.

Found by reading a 157-model run and asking what it could NOT have told anybody: Qwen Image v3
took 984 seconds and Emu v3.5 Image 624, both reported as clean successes with no indication that
either is unusual for that model. Whether those are normal for them was unanswerable, because
model_costs.json kept one snapshot per model and the next run overwrote it.

WHAT THIS SUITE IS MOSTLY ABOUT IS RESTRAINT, because a noisy signal is worse than none — a
section that cries wolf is one people learn to skip, and then it is not there when it matters.
Two conditions are required together:

    a large MULTIPLE     — three times its usual, so ordinary drift is ignored
    and a large ABSOLUTE — forty-five seconds more, so a 3x jump on a two-second
                           model (one and a half seconds) says nothing

And the baseline is the MEDIAN of past runs, not the mean and not the last one: a single slow run
is the site having a bad minute, and it would be the whole of a "versus last time" comparison.
"""

import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import slack_notify as sn                                              # noqa: E402


def hist(*durations, credits=None):
    return {"estimated": credits,
            "history": [{"duration": d, "estimated": credits} for d in durations]}


# Every shape that matters, in one run.
COSTS = {
    # 30s becomes 900s. The case this exists for.
    "Genuinely Slower": hist(30, 28, 33, 31, 900, credits=6),
    # A ten-minute model wandering by forty seconds. Ordinary.
    "Normal Variation": hist(600, 620, 590, 640),
    # Two seconds becomes nine: four and a half times, and utterly meaningless.
    "Fast And Jumpy": hist(2, 2, 2, 9),
    # One measurement is not a baseline.
    "Brand New": hist(12),
    # Slower AND dearer, which is worth saying in one line.
    "Slower And Dearer": {"estimated": 40,
                          "history": [{"duration": 20, "estimated": 5},
                                      {"duration": 22, "estimated": 5},
                                      {"duration": 21, "estimated": 5},
                                      {"duration": 300, "estimated": 40}]},
    # A single slow run in the past must not become the baseline and hide a real change.
    "One Bad Minute Before": hist(20, 21, 900, 19, 400),
}
RESULTS = {
    "Genuinely Slower": {"status": "success", "duration": 900},
    "Normal Variation": {"status": "success", "duration": 640},
    "Fast And Jumpy": {"status": "success", "duration": 9},
    "Brand New": {"status": "success", "duration": 12},
    "Slower And Dearer": {"status": "success", "duration": 300},
    "One Bad Minute Before": {"status": "success", "duration": 400},
    # A FAILURE IS NOT A SLOWDOWN. It is already reported as a failure, and counting it here
    # would put the same model in two sections saying different things about it.
    "A Failure": {"status": "failed", "error": "the site said no", "duration": 900},
    # Nor is a model still waiting on a verdict.
    "Unconfirmed": {"status": "success_pending", "duration": 900},
}

print("1. IT NAMES THE REAL CHANGES AND NOTHING ELSE")
flagged = {g["name"]: g for g in sn.models_that_changed(COSTS, RESULTS)}
for name in ("Genuinely Slower", "Slower And Dearer", "One Bad Minute Before"):
    chk("%s is flagged" % name, name in flagged,
        "a real slowdown went unreported, which is the whole point of this")
for name, why in (
        ("Normal Variation", "a ten-minute model drifting by forty seconds is not news, and a "
                             "section full of non-news is one nobody reads"),
        ("Fast And Jumpy", "two seconds becoming nine is 4.5x and completely meaningless — the "
                           "absolute condition exists for exactly this"),
        ("Brand New", "a single past measurement is not a baseline; calling the first comparison "
                      "a change flags every new model in the catalogue"),
        ("A Failure", "it is already in the failures section — the same model in two sections "
                      "saying different things"),
        ("Unconfirmed", "a model with no verdict yet is not a slow success")):
    chk("  %s is NOT flagged" % name, name not in flagged, why)

print()
print("2. AND THE BASELINE IS THE MEDIAN, NOT THE MEAN OR THE LAST ONE")
g = flagged.get("One Bad Minute Before")
chk("one slow run in the past does not become the baseline",
    bool(g) and 19 <= g["before"] <= 21,
    "baseline came out as %s — with 20, 21, 900, 19 in its history the median is 20; a mean "
    "would be 240 and would hide this model's real change completely"
    % (g and round(g["before"])))

print()
print("3. AND IT READS AS A SENTENCE, WITH THE COST WHEN THAT MOVED TOO")
# IT MOVED OUT OF SLACK AND INTO THE FILE, by request: "dont add all of this to slack", and a
# slowdown is a question about the app rather than something the web team acts on. It was NOT
# thrown away — the channel's report now carries a pointer to the run log, and this is one of
# the two things that pointer leads to. So the check followed it: same section, same numbers,
# read out of the file a person actually opens.
import os as _os                                                         # noqa: E402
import tempfile as _tf                                                   # noqa: E402
import qa_report as _qa                                                  # noqa: E402
_box = _tf.mkdtemp(prefix="otoy_slower_")
_path = _qa.write_run_log_text(RESULTS, _os.path.join(_box, "run_log.txt"),
                               env_label="dev", costs=COSTS)
text = io.open(_path, encoding="utf-8").read()
chk("the run log carries the section", "SLOWER THAN IT USED TO BE" in text,
    "the function exists and nothing calls it — which makes it dead code rather than a "
    "diagnostic, and loses the one regression a run cannot see in itself")
chk("  and gives both numbers", "->" in text and "x its usual" in text,
    "it names a model and not what changed about it, so somebody has to come and ask")
chk("  and mentions credits when those changed too", "credits" in text,
    "a model that got fifteen times dearer as well as slower says so in one line, or the cost "
    "change is invisible")
chk("  and does not mention credits when they did not change",
    text.count("credits") == 1,
    "every line carries a credits clause, including the ones where nothing moved")
# AND IT IS DELIBERATELY NOT IN THE CHANNEL ANY MORE. Asserted rather than assumed, because
# putting it back would be a silent reversal of something that was asked for directly.
_slack_text, _ = sn.build_run_report(RESULTS, env_label="dev", costs=COSTS)
chk("  and the Slack message leaves it out", "Slower than it used to be" not in _slack_text,
    "back in the channel, which is what was asked against")

print()
print("4. AND A RUN WITH NOTHING TO SAY SAYS NOTHING")
_clean_path = _qa.write_run_log_text({"A": {"status": "success", "duration": 10}},
                                     _os.path.join(_box, "clean.txt"),
                                     env_label="dev", costs={"A": hist(9, 10, 11)})
clean = io.open(_clean_path, encoding="utf-8").read()
chk("no section when nothing changed", "SLOWER THAN IT USED TO BE" not in clean,
    "an empty heading on every clean run is a heading nobody reads when it matters")
import shutil as _sh                                                     # noqa: E402
_sh.rmtree(_box, ignore_errors=True)

print()
print("5. AND BAD DATA CANNOT TAKE THE REPORT DOWN")
for bad in (None, "nonsense", {"A": None}, {"A": {"history": "not a list"}},
            {"A": {"history": [None, {"duration": None}]}}):
    try:
        t, _ = sn.build_run_report({"A": {"status": "success", "duration": 10}},
                                   env_label="dev", costs=bad)
        good = "Automation Run" in t
    except Exception as e:
        good, _ = False, print("      raised on %r: %s" % (bad, e))
    chk("  the report survives costs=%.30r" % (bad,), good,
        "a diagnostic section took the whole report with it")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
