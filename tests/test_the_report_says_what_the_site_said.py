"""The run report includes what the SITE said, including on the models the app recovered.

WHY THIS EXISTS, from a real 157-model run. The report said:

    ❌ 1 failed · ✅ 156 succeeded (157 total)

and the run's own event log held TEN failures. Nine had been retried or healed into successes
and vanished, and five of those nine were the site's own words — three models hitting "something
went wrong on our end", two transient overload messages, two content-policy refusals, and one job
the site called a SUCCESS while serving a preview URL that 404s.

The whole purpose of this app is to tell OTOY's web team which models are broken. A summary that
averages five site errors down to a clean number is the opposite of that, and it is the number
the team actually reads.

WHAT THIS CHECKS is mostly restraint, because the section is only worth having if it is honest:

  * a recovered failure is still listed — that is the entire point, and the easiest thing to
    quietly drop as "not a failure";
  * a job the site called a success while producing nothing outranks eight ordinary retries,
    because it is the clearest site bug there is and it sorted LAST in the first version;
  * the app's own appended notes are stripped before grouping, so one site message does not
    become four groups;
  * a clean run says nothing at all, so the section can never become noise people learn to
    skip past;
  * and a broken history can never take the report down with it — the report is the thing that
    matters, and a diagnostic is not allowed to cost it.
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

# THE REAL RUN, reduced. Every shape that mattered is here: a site error nobody recovered from,
# the same message on three models, a repair that worked, our own appended note, and a job the
# site called a success while producing nothing.
SITE_ERR = ("We're sorry, something went wrong on our end. Please try again in a moment. "
            "If the issue continues, please contact our support team for assistance.")
HISTORY = [
    {"time": "18:21:00", "model": "Bria - Fibo BBQ (Preview)", "status": "failed",
     "error": SITE_ERR + " · we could not work out which control the site wanted on"},
    {"time": "18:22:00", "model": "Bria - Fibo BBQ (Preview)", "status": "failed",
     "error": SITE_ERR},
    {"time": "18:23:00", "model": "Sibling Model", "status": "failed", "error": SITE_ERR},
    {"time": "18:24:00", "model": "CogView 4", "status": "failed",
     "error": "Your image is too large. Please use one with a maximum resolution of "
              "1920x1080 pixels to proceed."},
    {"time": "18:25:00", "model": "Qwen Image v3", "status": "no_output",
     "error": "Succeeded, but no thumbnail was produced (the site's preview link returns 404)"},
    {"time": "18:26:00", "model": "Happy Model", "status": "success", "duration": 12.0},
]
RESULTS = {
    "Bria - Fibo BBQ (Preview)": {"status": "failed", "error": SITE_ERR},
    "Sibling Model": {"status": "success", "duration": 20.0},
    "CogView 4": {"status": "success", "duration": 30.0},
    "Qwen Image v3": {"status": "success", "duration": 984.0},
    "Happy Model": {"status": "success", "duration": 12.0},
}

print("1. IT GROUPS THE SITE'S MESSAGES, AND OUR OWN NOTES DO NOT SPLIT THEM")
said = sn.what_the_site_said(HISTORY, RESULTS)
chk("the three distinct messages are three groups (%d)" % len(said), len(said) == 3,
    "our appended '· we …' note made one site message into several groups, so a message hitting "
    "three models reads as three unrelated one-offs")
bria = [g for g in said if "went wrong on our end" in g["message"]]
chk("  the shared message is one group covering two models",
    len(bria) == 1 and len(bria[0]["models"]) == 2,
    "the same site error on two models did not group, which is exactly the signal worth seeing")
chk("  and the note is stripped from what gets shown",
    bool(bria) and "we could not work out" not in bria[0]["message"],
    "the report quotes our own commentary back as though the site had said it")

print()
print("2. AND A RECOVERED FAILURE IS STILL REPORTED")
cog = [g for g in said if "too large" in g["message"]]
chk("a model that recovered on retry is still listed", len(cog) == 1,
    "recovered failures are dropped — which is the bug this whole section exists to fix, since "
    "nine of ten failures in the real run were recovered")
chk("  and it is marked as recovered rather than as failing",
    bool(cog) and cog[0]["recovered"] == 1 and cog[0]["still_failing"] == 0,
    "a recovered model is reported as still failing, which sends the team after a fixed problem")
chk("  while one nobody recovered from is marked still failing",
    bool(bria) and bria[0]["still_failing"] == 1 and bria[0]["recovered"] == 1,
    "the two outcomes of one message are not distinguished, so 'three models hit this and one "
    "is still broken' cannot be read off the report")

print()
print("3. AND A SUCCESS THAT PRODUCED NOTHING OUTRANKS ORDINARY RETRIES")
# It sorted LAST in the first version, behind eight recovered retries, and was cut off by the
# list cap — the clearest site bug in the run, hidden.
order = [g["message"][:30] for g in said]
qwen_at = next(i for i, g in enumerate(said) if g.get("no_output"))
cog_at = next(i for i, g in enumerate(said) if "too large" in g["message"])
chk("the no-output job is listed above the ordinary retry (%d before %d)" % (qwen_at, cog_at),
    qwen_at < cog_at,
    "a job the site called a success while serving nothing ranks below a retry that worked, and "
    "gets cut off by the list cap — order: %s" % order)

print()
print("4. AND THE SECTION APPEARS IN THE REPORT, WORDED FOR A PERSON")
# IT MOVED OUT OF THE CHANNEL AND INTO THE RUN LOG, by request — "dont add all of this to
# slack" — and the Slack message now carries a pointer to that file instead. The section itself
# is unchanged and is still the only place a recovered failure is recorded at all, so the check
# followed it rather than being dropped: same four states, same quoted wording, read out of the
# file the pointer leads to.
import os as _os                                                         # noqa: E402
import tempfile as _tf                                                   # noqa: E402
import qa_report as _qa                                                  # noqa: E402
_box = _tf.mkdtemp(prefix="otoy_saidwhat_")
_path = _qa.write_run_log_text(RESULTS, _os.path.join(_box, "run_log.txt"),
                               env_label="dev", history=HISTORY)
text = io.open(_path, encoding="utf-8").read()
chk("the run log carries the section", "WHAT THE SITE SAID" in text,
    "the function exists and nothing calls it — and this is the only record that a failure the "
    "app retried away ever happened")
chk("  and quotes the site", "went wrong on our end" in " ".join(text.split()),
    "the section is there and says nothing quotable, so the team still has to ask us")
chk("  and says a recovered one recovered", "recovered on retry" in text,
    "no indication which of these the app got past, so every line reads as an outage")
chk("  and names the no-output case in plain words",
    "produced nothing" in text,
    "the most damning line in the report is phrased as jargon")
# AND DELIBERATELY NOT IN THE CHANNEL. Asserted, because putting it back would silently reverse
# something that was asked for directly.
_slack_text, _ = sn.build_run_report(RESULTS, env_label="dev", history=HISTORY)
chk("  and the Slack message leaves it out", "What the site said" not in _slack_text,
    "back in the channel, which is what was asked against")
chk("  while still pointing at the file that has it",
    "run log" in _slack_text.lower() or "attached" in _slack_text.lower(),
    "the detail was removed from the channel and nothing says where it went")

print()
print("5. AND A CLEAN RUN SAYS NOTHING AT ALL")
# A section that appears on every run is a section people stop reading.
_clean_path = _qa.write_run_log_text({"A": {"status": "success", "thumbnail_ok": True}},
                                     _os.path.join(_box, "clean.txt"), env_label="dev",
                                     history=[{"model": "A", "status": "success"}])
clean = io.open(_clean_path, encoding="utf-8").read()
chk("a run with no rejections has no such section", "WHAT THE SITE SAID" not in clean,
    "it prints an empty heading on every clean run, and a heading that is always there is one "
    "nobody reads when it finally matters")
import shutil as _sh                                                     # noqa: E402
_sh.rmtree(_box, ignore_errors=True)

print()
print("6. AND A BROKEN HISTORY CANNOT TAKE THE REPORT DOWN")
for bad in (None, "not a list", [None, 42, {"no": "status"}], [{"status": "failed"}]):
    try:
        t, _ = sn.build_run_report(RESULTS, env_label="dev", history=bad)
        good = "Automation Run" in t
    except Exception as e:
        good = False
        print("      raised on %r: %s" % (bad, e))
    chk("  the report survives history=%.24r" % (bad,), good,
        "a diagnostic section took the whole report with it — the report is the thing that "
        "matters and this is only commentary on it")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
