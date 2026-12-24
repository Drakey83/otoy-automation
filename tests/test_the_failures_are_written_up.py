"""The run's failures are written up, sorted by whose problem they are, losing none of them.

ASKED FOR: "automatically write up QA bugs for me for issues that are actually website based",
delivered as "a pre written TXT file to review that I could download, review, and then copy and
paste if i agree that they are a bug."

WHY IT EXISTS. A run stopped at 57 passed / 11 failed with "I am getting WAY too many errors",
and the eleven were unreadable without sitting down with somebody for an afternoon: nine were
ours, two were the site's, and four different messages turned out to be one bug. None of that
is visible from eleven cards each showing one line. The running was never the bottleneck.

THE PROPERTY THIS SUITE EXISTS FOR IS THE ARITHMETIC. A tidy summary that quietly loses a third
of the failures is worse than no file at all, because it reads as complete. So every failure
appears in exactly one section and the totals are asserted — not the wording, not the layout,
the count.

AND THE SECOND PROPERTY IS THAT IT DOES NOT INVENT. Every model named in the file must be a
model that actually failed in the run. A write-up that mentions a model nobody ran sends
somebody hunting a phantom, and it is the failure mode that would destroy the file's usefulness
fastest.

ONE RULEBOOK. Whose problem a message is comes from classify_error, which already decides what
every message MEANS and is what the run itself acts on. Two rulebooks would drift within a week
and the run would act on one while the report claimed the other, so this checks that the report
still routes through it.

THE 'NEEDS A LOOK' PILE MUST STAY EMPTY OF KNOWN THINGS. On the first real run of this file it
held four failures that were plainly the app's — an audio file we supplied being too short, a
link we supplied not being reachable, a value we typed being wrong, and one of our OWN sentences
about never having submitted at all. A pile meant for messages nothing recognises stops being
read the moment it fills with things that were recognisable.
"""

import io
import os
import re
import shutil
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


import qa_report as QA                                                 # noqa: E402

# ISOLATED VERDICT STORE: this suite feeds fabricated failures through the full report flow,
# and the report now REMEMBERS Claude's PART 1 verdicts — without this, the suite's own fake
# verdicts landed in the repo's real claude_verdicts.json and then answered the suite's later
# "nothing in the rules knows this sentence" checks (caught live, 2026-08-23).
import tempfile as _tmpmod                                              # noqa: E402
QA._VERDICTS_FILE = os.path.join(_tmpmod.mkdtemp(), "claude_verdicts.json") \
    if hasattr(QA, "_VERDICTS_FILE") else None

# Real messages, every one of them taken from a real run rather than invented.
THE_SITES = [
    "We're sorry, something went wrong on our end. Please try again in a moment.",
    "Access denied. Please check your account details and try again.",
    "We're encountering a technical hiccup. Please try again shortly.",
    "We're having trouble generating a response right now. Please try again in a moment.",
    "The feature you're trying to use isn't supported yet. Please refer to our help "
    "documentation for a list of supported features and how to use them.",
]
OURS = [
    "The audio you provided is too short. Please submit an audio file that is at least 5 "
    "seconds long, or reduce the requested frames.",
    "We couldn't access the file from the provided link. Please ensure the link is correct "
    "and the file is publicly accessible, then try again.",
    'Your input must be "happy." Please ensure your entry matches exactly.',
    "The audio file you uploaded isn't supported. Please use a .wav or .mp3 file.",
    "We couldn't find a clear subject in your image. Please try another image with a more "
    "visible main object or person.",
    "Server rejected generation: Invalid form configurationMissing value for field \"Image Url\"",
]
OUR_OWN_WORDS = [
    "No matching job ever appeared in the account queue — the job likely never actually started",
    "Could not click Create button — every required field is filled and the site gave no "
    "reason on the page",
    "Model selection never switched to 'FLUX 3 (First Last Frame) [Draft]' — page still shows "
    "'unknown' after 3 attempt(s)",
    "Timed out after 180s",
]

print("1. THE SITE'S OWN REFUSALS READ AS THE SITE'S")
for m in THE_SITES:
    owner, why = QA.whose_problem(m)
    chk("%-58s -> %s" % (m[:58], owner), owner == "site",
        "it went to %r (%s). The web team never hears about a site failure filed as ours"
        % (owner, why))

print()
print("2. AND A MESSAGE NAMING WHAT WE SUPPLIED READS AS OURS")
# The one property that separates the two piles. Getting this wrong in this direction sends
# the web team a bug about our own input, which costs the app its credibility with them.
for m in OURS:
    owner, why = QA.whose_problem(m)
    chk("%-58s -> %s" % (m[:58], owner), owner == "ours",
        "it went to %r (%s) — that would be filed against the site" % (owner, why))

print()
print("3. AND OUR OWN SENTENCES ARE OURS BY CONSTRUCTION")
# These were never the site's words at all; they are the app describing its own failure.
for m in OUR_OWN_WORDS:
    owner, why = QA.whose_problem(m)
    chk("%-58s -> %s" % (m[:58], owner), owner == "ours",
        "it went to %r (%s). This is a sentence the app wrote about itself" % (owner, why))

print()
print("4. AND A MESSAGE NOTHING RECOGNISES STAYS IN 'NEEDS A LOOK'")
# THE PILE HAS TO KEEP WORKING. If everything gets a confident verdict, the confident
# verdicts stop meaning anything — and a novel message is the interesting kind.
for m in ("Zylophonic decoupling exceeded the flange tolerance.",
          "Rendering aborted: reason 0x8007."):
    owner, why = QA.whose_problem(m)
    chk("%-58s -> %s" % (m[:58], owner), owner == "unclear",
        "it was confidently sorted (%s) on a sentence nothing in the rules knows" % why)

print()
print("5. A SITE CRASH DURING A MODEL OUTRANKS WHAT THE MESSAGE SAYS")
# A dead page produces our-side-looking symptoms by itself, so this has to win — otherwise
# a crashed run fills the app's own to-do list with models that were never fairly tried.
owner, why = QA.whose_problem("Could not click Create button — every required field is filled",
                              crashed_during=True)
chk("a crashed page makes it the site's", owner == "site",
    "the model is blamed for a page that had died under it (%s)" % why)

print()
print("6. NOTHING IS EVER DROPPED — THE ARITHMETIC")
# THE PROPERTY THIS FILE EXISTS FOR. A summary that loses failures reads as complete.
RESULTS = {}
for i, m in enumerate(THE_SITES + OURS + OUR_OWN_WORDS):
    RESULTS["Model %02d" % i] = {"status": "failed", "error": m, "duration": 30 + i}
RESULTS["A Success"] = {"status": "success", "duration": 12}
RESULTS["Still Waiting"] = {"status": "waiting"}
RESULTS["An Odd One"] = {"status": "failed", "error": "Klaatu barada nikto.", "duration": 4}

buckets = QA.failures_by_owner(RESULTS)
n_failed = sum(1 for r in RESULTS.values() if r.get("status") == "failed")
placed = sum(len(v) for v in buckets.values())
chk("every failure is placed (%d of %d)" % (placed, n_failed), placed == n_failed,
    "%d failure(s) vanished between the run log and the report" % (n_failed - placed))
seen = [e["name"] for v in buckets.values() for e in v]
chk("  and none is placed twice", len(seen) == len(set(seen)),
    "a model appears in two sections, so the counts at the top of the file cannot be trusted")
chk("  and nothing that did not fail is placed",
    "A Success" not in seen and "Still Waiting" not in seen,
    "a model that succeeded or never ran is being written up as a failure")

print()
print("7. AND THE FILE ITSELF NAMES ONLY MODELS THAT FAILED")
text = QA.build_qa_report(RESULTS, env_label="dev", started_iso="2026-08-20T17:59:23")
chk("the report was built", "OTOY AUTOMATION — WHAT FAILED" in text,
    "it fell back to its error text")
chk("  it states the failure count (%d)" % n_failed, "Failed: %d" % n_failed in text,
    "the header does not state the total, so a reader cannot check the sections against it")
# THE ARITHMETIC, ON ONE LINE. Two of the four lists only appear when they have something in
# them — which keeps the file short, and would otherwise make an empty section indistinguishable
# from a dropped one. The header states all four counts, so they can be added up.
_split = [ln for ln in text.splitlines() if "the app's:" in ln and "the website's:" in ln]
chk("  the split is stated in the header", bool(_split),
    "the counts per list are not stated anywhere, so a failure going missing between the run "
    "log and the file cannot be noticed")
if _split:
    _nums = [int(n) for n in re.findall(r":\s*(\d+)", _split[0])]
    chk("    and it adds up to the failure count (%s = %d)"
        % (" + ".join(str(n) for n in _nums), n_failed),
        sum(_nums) == n_failed,
        "the lists hold %d failures and the run had %d — that difference is a failure nobody "
        "will ever see" % (sum(_nums), n_failed))
chk("  a model that did not fail is never named",
    "A Success" not in text and "Still Waiting" not in text,
    "the write-up invented work — that is what sends somebody hunting a phantom")
# ASKED AS "ARE ALL FOUR SECTIONS THERE", which is the actual property. The first version
# looked for one of two "nothing here" sentences and went red on a file where every section
# happened to have content — measuring the wrong thing, then enforcing it.
# THE TWO LISTS ARE ALWAYS THERE — that shape was specified: "make a couple list, apps fault,
# websites fault". The other two appear only when they hold something, and the header line above
# is what makes that safe.
for h in ("THE APP'S FAULT", "THE WEBSITE'S FAULT"):
    chk("  %s is always present" % h, h in text,
        "one of the two lists that were asked for is missing")
empty = QA.build_qa_report({"A": {"status": "success"}}, env_label="dev")
chk("  and a run with no failures still shows both, saying none",
    "THE APP'S FAULT" in empty and "THE WEBSITE'S FAULT" in empty
    and empty.count("(none)") >= 2,
    "a clean run produces a file whose lists have quietly vanished, which reads as a report "
    "that failed to cover them rather than a run with nothing to report")

print()
print("8. ONE RULEBOOK, NOT TWO")
SRC = io.open(os.path.join(BASE, "qa_report.py"), encoding="utf-8").read()
chk("whose-problem routes through the run's own classifier", "classify_error" in SRC,
    "the report has its own second rulebook, which will drift from the one the RUN acts on — "
    "and then the run treats a message one way while the report claims another")

print()
print("9. AND A REPORTING PROBLEM NEVER BREAKS A RUN")
# Same standing as the Slack report: this is a diagnostic, and a diagnostic that can take down
# the thing it describes is worse than none.
for junk in (None, {"X": None}, {"X": {"status": "failed", "error": None}},
             {"X": {"status": "failed", "error": 12345, "duration": "nonsense"}}):
    try:
        out = QA.build_qa_report(junk)
        good = isinstance(out, str) and len(out) > 0
    except Exception as exc:
        good = False
        out = "raised %s" % exc
    chk("survives %r" % (junk,), good, "it raised instead of degrading: %s" % out)

print()
print("10. AND IT WRITES A FILE SOMEBODY CAN OPEN")
import tempfile                                                        # noqa: E402
d = tempfile.mkdtemp(prefix="otoy_qa_suite_")
path = QA.write_qa_report(RESULTS, out_dir=d, env_label="dev",
                          started_iso="2026-08-20T17:59:23")
chk("a file is written (%s)" % (os.path.basename(path or "")), bool(path)
    and os.path.exists(path), "nothing was written, so there is nothing to review")
if path:
    body = io.open(path, encoding="utf-8").read()
    chk("  and it holds the whole report", "OTOY AUTOMATION — WHAT FAILED" in body and len(body) > 500,
        "the file exists and is empty or truncated")
    chk("  named after the RUN, not the clock", "2026-08-20" in os.path.basename(path),
        "the file is named from when it happened to be written, so it does not obviously "
        "belong to the run it describes")

print()
print("11. AND THE RUN ACTUALLY WRITES IT — FROM EVERY WAY A RUN CAN END")
# THE PART THAT WOULD OTHERWISE BE A MODULE NOBODY CALLS. This project has found more than one
# safeguard that was fully written, fully correct, and wired to nothing — the URL-box guard sat
# dead for four days that way. A write-up nobody triggers is the same defect.
import ast                                                             # noqa: E402
MAIN = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the engine has a writer", "_write_the_failure_writeup" in MAIN,
    "qa_report is a module nothing calls, so no run ever produces a file")
n_called = MAIN.count("_write_the_failure_writeup(dashboard)")
n_slack = MAIN.count("_post_slack_report_for_manual_run(dashboard)")
chk("  called from every place a run finishes (%d of %d)" % (n_called, n_slack),
    n_called == n_slack and n_called >= 2,
    "the Slack report is triggered from %d places and this from %d — the gap is the ways a run "
    "can end that produce no write-up, and a run stopped by hand is exactly when it is wanted"
    % (n_slack, n_called))
# AND THEY CANNOT DRIFT APART, which is better than counting matching call sites. The five
# end-of-run calls were written out twice, in an order subtle enough to need its own comment
# (settle before summary, or a parked model is reported as never tried). They are one helper
# now, so the write-up and the Slack post are the same two lines of the same function and no
# future call site can take one without the other.
chk("  and the end-of-run sequence is one helper, not a pattern to copy",
    "async def _report_this_run(dashboard, hints=None):" in MAIN
    and MAIN.count("_report_this_run(dashboard, hints)") >= 2,
    "two copies of an ordering this subtle is one edit from disagreeing")
_seq = MAIN[MAIN.index("async def _report_this_run(dashboard, hints=None):"):]
_seq = _seq[:_seq.index("\ndef ", 5)]
chk("    and it settles the books BEFORE it prints the summary",
    _seq.index("_settle_the_books_on_unfinished") < _seq.index("print_summary"),
    "the other order announces a tried-and-parked model as never tried — twice, historically")
chk("    and writes the file before posting to Slack",
    _seq.index("_write_the_failure_writeup") < _seq.index("_post_slack_report_for_manual_run"),
    "the post points at the file, so the file has to exist first")

_fn = ""
for node in ast.walk(ast.parse(MAIN)):
    if getattr(node, "name", None) == "_write_the_failure_writeup":
        _fn = "\n".join(MAIN.splitlines()[node.lineno - 1:node.end_lineno])
chk("  and it is not gated on the Slack switch", "is_configured" not in _fn
    and "send_to_slack" not in _fn.lower(),
    "the local file is armed by the switch that exists to stop things reaching a shared "
    "channel, so the run you most wanted it for is the one that did not write it")
chk("  and it cannot break a run", "except Exception" in _fn and "return None" in _fn,
    "a run that finished would be turned into a failure by the thing describing it")

print()
print("12. AND A PROCESS THAT RAN NOTHING WRITES NOTHING")
# CAUGHT BY THE REPO RATHER THAN BY REASONING. A suite that merely STARTS the engine reached a
# cleanup path, the writer read a run log left over from a previous day, and a write-up for
# that old run was written into the source tree — and committed. Same class as the forensic
# ledger being polluted by the suite that tested it.
_w = ""
for node in ast.walk(ast.parse(MAIN)):
    if getattr(node, "name", None) == "_write_the_failure_writeup":
        _w = "\n".join(MAIN.splitlines()[node.lineno - 1:node.end_lineno])
# ASKED BY RUNNING IT, not by looking for the words. The first version of this check searched
# the function for "start_time" and passed a version whose guard had been reduced to
# `if False:` — the words were still there, as dead code. Presence is not dependence, and this
# is the second time today that exact mistake was made; the fix both times is to drive the code.
import datetime                                                        # noqa: E402
import json                                                            # noqa: E402
import tempfile                                                        # noqa: E402
import otoy_automation as ENGINE                                       # noqa: E402


class _FakeDashboard:
    def __init__(self, when):
        self.start_time = when


_sandbox = tempfile.mkdtemp(prefix="otoy_qa_owner_")
_log = os.path.join(_sandbox, "run_log.json")
_mine = datetime.datetime(2026, 8, 20, 12, 0, 0)
_theirs = datetime.datetime(2026, 8, 19, 18, 22, 39)
io.open(_log, "w", encoding="utf-8").write(json.dumps({
    "start_time": _theirs.isoformat(),
    "results": {"Some Model": {"status": "failed", "error": "Access denied.", "duration": 3}},
}))
_real_log = ENGINE.DASHBOARD_LOG_FILE
ENGINE.DASHBOARD_LOG_FILE = _log
# AND NO REAL CALL TO CLAUDE FROM A TEST. Caught by the clock: this section went from under a
# second to twenty-five, because the writer found the `claude` command line on this machine and
# asked it for real. A suite that spends tokens and needs the network is one that gets skipped
# or resented, and it checks nothing here either — what this section is about is whose run log
# gets written up. Claude's own behaviour is covered separately, with a fake.
_real_asker = ENGINE._claude_asker
ENGINE._claude_asker = lambda purpose="": (None, "stubbed out for this suite")   # (ask, why-not) —
# the reason travels with the answer since the report printed "not connected" at a
# machine where Claude was connected and on
try:
    # SOMEBODY ELSE'S RUN: the log says yesterday, this process started today.
    before = set(os.listdir(_sandbox))
    got = ENGINE._write_the_failure_writeup(_FakeDashboard(_mine))
    after = set(os.listdir(_sandbox))
    chk("a log from another run is not written up", got is None and before == after,
        "it wrote %r. Any process reaching a finish path would write up whatever run log "
        "happens to be lying there — which is how a write-up for a previous day's run ended "
        "up committed into the source tree" % (got,))

    # AND THIS PROCESS'S OWN RUN IS WRITTEN. The guard must not be a blanket refusal — that
    # would pass the check above while quietly disabling the whole feature.
    io.open(_log, "w", encoding="utf-8").write(json.dumps({
        "start_time": _mine.isoformat(),
        "results": {"Some Model": {"status": "failed", "error": "Access denied.", "duration": 3}},
    }))
    got2 = ENGINE._write_the_failure_writeup(_FakeDashboard(_mine))
    chk("  but its own run still is", bool(got2) and os.path.exists(got2 or ""),
        "the guard refuses everything, so the feature is off and the check above passes anyway")
finally:
    ENGINE.DASHBOARD_LOG_FILE = _real_log
    ENGINE._claude_asker = _real_asker
    shutil.rmtree(_sandbox, ignore_errors=True)
IGN = io.open(os.path.join(BASE, ".gitignore"), encoding="utf-8").read()
chk("  and the artefact is not source", "qa_report_" in IGN,
    "a generated write-up can be committed into the repo, which is how the first one got there")

print()
print("13. AND A SITE-SIDE BUG IS A QA TICKET, IN THE SHAPE THAT WAS ASKED FOR")
# SPECIFIED, after the first version was rejected: "a short truncated QA engineer bug with a
# Title, short summary (2 or 3 sentences), and expected and actual behavior. Do not make any
# assumptions other then what I tell you. Make 'Dev build number' its own separate entry in the
# ticket. Remind me to mention the Dev build number. Put the Dev build at the bottom."
TICKETS = QA.build_qa_report(
    {"Site A": {"status": "failed", "duration": 6,
                "error": "We're experiencing a temporary technical hiccup. Please try again."},
     "Site B": {"status": "failed", "duration": 7,
                "error": "We're experiencing a temporary technical hiccup. Please try again."}},
    env_label="dev")
site = TICKETS[TICKETS.index("THE WEBSITE'S BUGS, WRITTEN UP"):]
for field in ("TITLE:", "SUMMARY:", "EXPECTED:", "ACTUAL:", "DEV BUILD NUMBER:"):
    chk("the ticket has %s" % field, field in site,
        "the specified shape is five entries and this one is missing")
# ORDER MATTERS: the build number was asked for at the BOTTOM.
_pos = [site.index(f) for f in ("TITLE:", "SUMMARY:", "EXPECTED:", "ACTUAL:",
                                "DEV BUILD NUMBER:")]
chk("  in that order, with the build number last", _pos == sorted(_pos),
    "the entries are out of the order that was specified — the build number in particular was "
    "asked for at the bottom")
chk("  and the build number is left blank rather than invented",
    "ADD THIS BEFORE SENDING" in site,
    "the app has filled in a build number it cannot know, which is the worst possible thing to "
    "put in a bug report")
chk("  and the section reminds you to add it", "REMEMBER THE DEV BUILD NUMBER" in site,
    "asked for directly: \"Remind me to mention the Dev build number\"")

print()
print("14. AND IT ASSUMES NOTHING")
# The rejected version invented a reproduction step — "open the model, submit it with the app's
# own settings, and it fails as shown" — which nobody had established.
for banned, why in (
        ("STEPS:", "a reproduction step nobody established"),
        ("what you would check", "advice about the cause"),
        ("WHY THIS READS AS THE SITE'S", "the app's own reasoning about its own classification, "
                                         "which invites an argument instead of a fix")):
    chk("no %s" % why, banned not in site,
        "%r is back in the ticket, and it is an assumption" % banned)

print()
print("15. AND IT NEVER QUOTES OUR OWN WORDS AS THE SITE'S")
# The first attempt at this shape produced `site returns "Model selection never switched to
# 'Framepack FLF2v'"` — a sentence the APP wrote, quoted as though the site had said it. In a
# report going to a web team that is a false quote, and it came from a failure that is in this
# section because the site CRASHED, not because it said anything.
CRASHED = QA.build_qa_report(
    {"Crashy": {"status": "failed", "duration": 144,
                "error": "Model selection never switched to 'Crashy' — page still shows "
                         "'unknown' after 3 attempt(s)"}},
    env_label="dev",
    ledger_rows=[{"event": "SITE_CRASHED", "model": "Crashy", "our_step": "select"}])
crash_site = CRASHED[CRASHED.index("THE WEBSITE'S BUGS, WRITTEN UP"):]
chk("the ticket does not claim the site said our sentence",
    'site returns "Model selection never switched' not in crash_site,
    "the app's own wording is quoted as the site's — the site never said it, and a web team "
    "reading that would go looking for a string that does not exist in their code")
chk("  it says what the SITE actually did", "error page" in crash_site,
    "the site-side fact — that it served its own error page — is missing, so the ticket has no "
    "subject at all")
chk("  and attributes our sentence to us", "What the app recorded" in crash_site,
    "our own observation is either dropped (losing the symptom) or presented unlabelled")

print()
print("8. AND \"NO JOB EVER APPEARED\" SAYS WHICH SIDE OF THE WIRE IT DIED ON")
# It used to be one sentence with one meaning — "the job likely never actually started" — which
# covered a Create press that never registered, a request the site dropped, and a page that had
# died under us. Every one read the same, so nobody could act on any of them. 37 occurrences
# across the logs.
#
# Two facts settle it and both were already recorded: the submissions ledger says whether Create
# was PRESSED, and the network recorder says whether a generation request was seen LEAVING the
# browser. Measured on the run that prompted this — LTX 2.5 [Fast] [I2V] had presses 1, 2 and 3
# in the ledger, so the button was found and clicked, and only the second fact was missing.
NOTHING_LEFT = ("No matching job ever appeared in the account queue — and no generation request "
                "was seen leaving the browser either, so the Create press did not register")
IT_LEFT = ("No matching job ever appeared in the account queue — but a generation request WAS "
           "seen leaving the browser 12s in, so the site received it and queued nothing")
chk("a press that sent nothing is ours", QA.whose_problem(NOTHING_LEFT)[0] == "ours",
    "the click landed on nothing — that is this end's bug")
chk("  and a request the site swallowed is the site's", QA.whose_problem(IT_LEFT)[0] == "site",
    "filing it as ours buries the only evidence the team would ever get")
chk("  while the old wording stays ours",
    QA.whose_problem("No matching job ever appeared in the account queue — the job likely never "
                     "actually started")[0] == "ours",
    "old run logs must keep classifying the way they always did")
_watch = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
chk("the watcher decides it from what it OBSERVED, not from a guess",
    "last_observed_submit_at" in _watch and "seen leaving the browser" in _watch,
    "the network recorder is the one signal that cannot be inferred wrongly")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
