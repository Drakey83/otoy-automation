"""The run's failures, sorted by whose problem they are, as a file you can read.

WHAT THIS IS FOR, in the owner's own words: "automatically write up QA bugs for me for issues
that are actually website based", delivered as "a pre written TXT file to review that I could
download, review, and then copy and paste if i agree that they are a bug."

THE BOTTLENECK WAS NEVER THE RUNNING. On 20 August a run stopped at 57 passed / 11 failed with
"I am getting WAY too many errors" — and the eleven were unreadable without sitting down with
somebody for an afternoon. Nine were ours and two were the site's, four different messages
turned out to be one bug, and none of that is visible from eleven cards each showing one line.
A run over the full catalogue produces hundreds of results; the reading, not the running, is
what has never scaled.

DETERMINISTIC FIRST, AND ON PURPOSE. Most of this needs no judgement at all: "Access denied"
twelve times in a row, each under six seconds, is the site's, mechanically. A message our own
repair system recognises is ours, mechanically. So this half is plain rules — free, instant, and
identical every time — and it writes the file whether or not anyone has connected Claude. What
is genuinely a judgement call lands in its own section, marked as needing a human (or Claude)
rather than being guessed at.

ONE RULEBOOK, NOT TWO. Whose problem a message is comes from classify_error, which already
decides what every message MEANS and is the thing the run itself acts on. This maps meaning to
owner and adds the evidence a single message cannot carry — how many attempts, how fast it
failed, whether the site crashed during it, whether the model has ever worked. Writing a second
rulebook here would drift from the first within a week, and the run would act on one while the
report claimed the other.

NOTHING IS EVER DROPPED. A tidy summary that quietly loses a third of the failures is worse
than no file, because it reads as complete. Every failure appears in exactly one section, the
counts are stated at the top, and a suite asserts the arithmetic.
"""

import io
import json
import os
import re
from collections import OrderedDict

from oa_learning import classify_error

# THE SITE'S OWN SECTIONS. environment_config is the module whose job "which catalogue file
# belongs to which environment" is, it imports nothing heavier than the standard library, and
# it does not import this file — so this costs a dictionary read and cannot make a cycle.
import environment_config as _env_cfg                                    # noqa: E402
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
from oa_ledger import _ledger_path
import oa_bug_clip as clips
import slack_notify as _slack

# A model's category is the nav page it lives on — the site's own division of its catalogue,
# and the first thing anyone triaging a bug wants to know. Requested by the owner on
# 2026-09-04: a report that lists forty failures without saying WHERE they are makes the reader
# look up each one.
_CATEGORY_NAMES = {
    "/text-to-image": "Text to Image",
    "/text-to-video": "Text to Video",
    "/text-to-audio": "Text to Audio",
    "/image-to-image": "Image to Image",
    "/image-to-video": "Image to Video",
    "/image-to-3d": "Image to 3D",
    "/video-to-video": "Video to Video",
    "/audio-to-audio": "Audio to Audio",
}
_CATEGORY_BY_MODEL = None


def category_of(model_name):
    """The site section this model lives on ("Image to 3D"), or "" when nothing says.

    Read from the active environment's own catalogue, once, and cached for the life of the
    process — a report is built at the end of a run and the catalogue cannot change under it.
    Silent on any problem: a missing category must never cost the report a failure entry, which
    is the one thing this file exists not to do.
    """
    global _CATEGORY_BY_MODEL
    if _CATEGORY_BY_MODEL is None:
        _CATEGORY_BY_MODEL = {}
        try:
            data, _ = _env_cfg.read_json(_env_cfg.models_file_path(), {"models": []})
            for row in (data or {}).get("models") or []:
                if not isinstance(row, dict):
                    continue
                path = row.get("url_path") or ""
                pretty = _CATEGORY_NAMES.get(path) or path.strip("/").replace("-", " ").title()
                # BOTH NAMES, because the two disagree on 600 fields and a report keyed by only
                # one of them loses whichever the run happened to record.
                for key in (row.get("platform_name"), row.get("name")):
                    if key and pretty:
                        _CATEGORY_BY_MODEL[key] = pretty
        except Exception:
            pass
    return _CATEGORY_BY_MODEL.get(model_name, "")

# ── WHOSE PROBLEM IS THIS KIND OF MESSAGE ────────────────────────────────────────────────────
#
# Read off classify_error's own categories rather than the message text, so the two can never
# disagree. The mapping is the only new judgement here, and it is a small one:
#
#   TRANSIENT          the site said it was struggling. Its words, its problem.
#   CONCURRENCY_CAP    the account was at its limit. Not a fault at all, and worth saying so.
#   INSUFFICIENT_CREDITS  the account ran dry. Nothing to do with the model.
#   FILE_FORMAT        \
#   UPLOAD_FAILED       |  the site rejected what WE supplied. Ours, and mostly learnable.
#   BODY_IMAGE          |
#   NO_SPEECH          /
#   MODEL_NOT_FOUND    we could not get the model selected. Ours.
#   NO_GENERATING      we pressed Create and nothing started. Ours.
#   AUTOMATION_TIMEOUT our own clock ran out. Ours.
#   TIMEOUT            the site took longer than we allow. Genuinely unclear on its own.
#   UNKNOWN            the site said something nothing recognises. The interesting pile.
_OWNER_BY_CATEGORY = {
    "TRANSIENT": "site",
    "CONCURRENCY_CAP": "account",
    "INSUFFICIENT_CREDITS": "account",
    # A saved style, a hosted .safetensors, a checkpoint URL: things only the account holder
    # can put in place, so they belong beside the account's other limits (2026-10-02).
    "NEEDS_A_SAVED_ASSET": "account",
    "FILE_FORMAT": "ours",
    "UPLOAD_FAILED": "ours",
    "BODY_IMAGE": "ours",
    "NO_SPEECH": "ours",
    "MODEL_NOT_FOUND": "ours",
    # NO_GENERATING IS NOT AN OWNER, and mapping it to one was wrong. The category is a bare
    # substring test for the word "generating", which catches our own "nothing was generating
    # after we pressed Create" AND the site's own "We're having trouble generating a response
    # right now" — opposite owners, one category. So it decides nothing here and the two lists
    # below settle it: the site's phrasing is in _THE_SITE_REFUSING, ours names what we
    # supplied or is our own wording. Filing a site outage as the app's fault means the web
    # team never hears about it.
    "NO_GENERATING": "unclear",
    "AUTOMATION_TIMEOUT": "ours",
    "TIMEOUT": "unclear",
    "UNKNOWN": "unclear",
}

# THE SITE'S OWN REFUSALS THAT classify_error DELIBERATELY DOES NOT CALL TRANSIENT.
#
# "something went wrong" was removed from the transient list on purpose, and the reasoning is
# written where that happened: a message that names no condition comes back for deterministically
# broken models as readily as for a blip, and treating it as transient meant it never consumed an
# attempt. That reasoning is about RETRYING. It says nothing about whose problem it is — and for
# a report, "the site declined to say" is still the site declining.
#
# Each of these is the site refusing in its own words about its own service, with nothing about
# our request in it. Deliberately narrow: a message that names anything we supplied belongs in
# the 'ours' pile, whatever else it says.
_THE_SITE_REFUSING = (
    "access denied",
    "something went wrong on our end",
    "technical hiccup",
    "temporary technical issue",
    "experiencing technical difficulties",
    "trouble generating a response",
    "trouble processing your request",
    "isn't supported yet",
    "not supported yet",
    "isn't available right now",
    "internal server error",
)

# OUR OWN NOTES, appended to a site message by the repair system — "· we could not work out
# which control the site wanted turned on". Their presence means the failure has an our-side
# component whatever the site said, so the write-up should say so rather than sending the web
# team a bug we already know we mishandled.
_OUR_NOTE = " · we "

# PHRASES THE APP ITSELF WROTE. These are not the site's words at all — they are our own
# description of our own failure to get something done, so they are ours by construction and
# there is nothing to decide.
#
# All four of these landed in the "needs a look" pile on the first real run of this file, which
# is exactly the wrong place for them: that pile is meant to hold messages nothing recognises,
# and a pile with known things in it stops being read.
# EXCEPT WHEN OUR OWN SENTENCE SAYS THE REQUEST GOT THERE.
#
# "No matching job ever appeared" was ours by construction, and that was right while it was a
# guess. It is not a guess any more: the watcher now says whether a generation request was seen
# LEAVING the browser, which the network recorder observes directly and cannot infer wrongly.
#
#   no request left    the Create press did not register — OURS, and the click is the bug
#   a request left     the site received it and queued nothing — THEIRS, and the report should
#                      say so, because it is the only evidence the team would ever get
#
# Checked before the our-own-words list below, since the sentence contains both.
_WE_SENT_IT_AND_NOTHING_HAPPENED = "seen leaving the browser"

_OUR_OWN_WORDS = (
    "no matching job ever appeared",
    "could not click create",
    "create stayed disabled",
    "model selection never switched",
    "timed out after",
    "the job likely never actually started",
    "never reached the site's queue",
    "could not be supplied",
)

# A MESSAGE THAT NAMES SOMETHING WE SUPPLIED IS OURS, whatever else it says.
#
# This is the single distinguishing property between the two piles, and it is worth stating as
# one rule rather than as a list of models. The site saying "our service is having trouble" is
# its problem; the site saying "the audio you provided is too short" is a fact about what the
# app handed it. Both are refusals; only one is a bug for the web team.
#
# Every entry names the INPUT rather than the outcome, deliberately. "Please try again" appears
# in both kinds of message and settles nothing.
_NAMES_WHAT_WE_SUPPLIED = (
    "you uploaded",
    "you provided",
    "your input",
    "your entry",
    "your image",
    "your audio",
    "your video",
    "your file",
    "your link",
    "the provided link",
    "from that link",
    "please provide",
    "please upload",
    "please use a",
    # THE SITE TELLING US TO TURN A CONTROL ON is the site telling us our form configuration
    # was wrong — Hunyuan3d v2 (Multi-view): "To use Physically Based Rendering (PBR), please
    # also enable texturing. Ensure 'should_texture' is set to…" sat in the needs-a-look pile,
    # and was called out for it: "this is bullshit … it was the automations fault".
    "please enable",
    "please also enable",
    "supported formats",
    "too short",
    "too long",
    "right size",
    "at least",
    "clear subject",
    "main image first",
)

# AND A VALUE WE TYPED INTO A FIELD IS SOMETHING WE SUPPLIED TOO.
#
# The list above names FILES almost entirely — uploaded, provided, your image, your audio — so a
# site message about the NUMBERS we put in the form matched none of it and landed in "nothing
# decided these". Reported bluntly, and correctly: "this is bullshit, the actual error tells what
# happened and it was the automation's fault".
#
# All four of these are the app's own doing, and each names the field it broke:
#
#   "The start time must be earlier than the end time…"
#   "It looks like your start time is after your end time…"
#   "Your audio segment is too short. Please provide a segment that is at least 1 second long."
#   "There's a problem with the structure of your content. Please make sure that the 'start'
#    value of each section is always before its 'end' value."
#
# Kept as its own list rather than folded into the one above, because the two are different
# evidence: that one is about a file we attached, this one is about a number we chose. When this
# list grows it should grow with messages about FIELD VALUES, and nothing else.
_NAMES_A_VALUE_WE_TYPED = (
    "start time",
    "end time",
    "you entered",
    "start is before",
    "before its",
    "your content",
    "start' value",
    "audio segment",
)


def _norm(msg):
    return " ".join(str(msg or "").split())


def whose_problem(error_msg, *, attempts=None, seconds=None, crashed_during=False):
    """('site' | 'ours' | 'account' | 'unclear', a one-line reason).

    The reason is returned rather than logged because it goes in the file: a verdict with no
    stated basis is the thing a reader cannot check, and this file exists to be checked.
    """
    e = _norm(error_msg)
    low = e.lower()
    if not e:
        return "unclear", "no message was recorded"

    # THE SITE CRASHED WHILE THIS MODEL WAS BEING WORKED ON. Whatever the message says, the
    # model was not fairly tried — this outranks everything below it, including our own notes,
    # because a dead page produces our-side-looking symptoms by itself.
    if crashed_during:
        return "site", ("the site served its own error page while this model was being "
                        "submitted, so the model was never fairly tried")

    # UNLESS OUR OWN SENTENCE SAYS THE REQUEST GOT THERE. See the constant: the watcher now
    # reports whether a generation request was observed leaving the browser, so "no job ever
    # appeared" has stopped being one message with one meaning. A request that left and
    # produced no job is the site dropping it, and filing that as ours buries the only
    # evidence the team would ever get.
    if _WE_SENT_IT_AND_NOTHING_HAPPENED in low and "did not register" not in low:
        return "site", ("the app watched the generation request leave the browser and the site "
                        "queued nothing — that is not something this end can fix")

    # OUR OWN WORDS ARE OURS. Checked before the classifier, because these never were the
    # site's sentences — they are the app describing its own failure to get something done.
    if any(w in low for w in _OUR_OWN_WORDS):
        return "ours", "this is the app's own wording, not the site's — we never got it submitted"

    cat = classify_error(e)
    owner = _OWNER_BY_CATEGORY.get(cat, "unclear")

    # AND A MESSAGE THAT NAMES WHAT WE SUPPLIED IS OURS. The one property that separates the
    # two piles: "our service is having trouble" is the site's problem, "the audio you provided
    # is too short" is a fact about what the app handed it. Both are refusals; only one is a bug
    # for the web team. Only consulted when the category did not already decide, so a genuine
    # TRANSIENT that happens to mention an input is still the site's.
    if owner == "unclear" and any(p in low for p in _NAMES_WHAT_WE_SUPPLIED):
        return "ours", "the site named something the app supplied, so the input is ours to fix"

    # A VALUE WE TYPED IS ALSO SOMETHING WE SUPPLIED. Same rule, different evidence — the list
    # above is about files, this one is about the numbers the app chose for a field. Without it,
    # "the start time must be earlier than the end time" read as a message nothing recognised.
    if owner == "unclear" and any(p in low for p in _NAMES_A_VALUE_WE_TYPED):
        return "ours", ("the site named a value the app typed into a field, so it is ours to "
                        "fix rather than a bug to send")

    # THE SITE REFUSING IN ITS OWN WORDS, for the messages classify_error keeps out of
    # TRANSIENT on purpose (see the note on _THE_SITE_REFUSING). Only when nothing about our
    # own inputs is named, which the category check above has already established.
    if owner in ("unclear", "site") and any(p in low for p in _THE_SITE_REFUSING):
        return "site", "the site refused in its own words, naming nothing about our request"

    # OUR OWN NOTE MAKES IT PARTLY OURS whatever the site said. Sending the web team a failure
    # we already know we mishandled costs the app's credibility with them.
    if _OUR_NOTE in e and owner == "site":
        return "unclear", ("the site refused AND our own repair could not be applied — worth "
                           "settling on our side before reporting it")
    # AND AN UNDECIDED MESSAGE CARRYING OUR NOTE IS OURS OUTRIGHT. The note is only ever
    # appended by our own repair system, so its presence means the failure has a known our-side
    # component — and "needs a look" is for messages nothing recognises, not for ones we have
    # already annotated. Trellis v2 (LoRA Trainer) sat there with our own sentence inside it.
    if _OUR_NOTE in e and owner == "unclear":
        return "ours", ("our own repair system was already involved and could not fix it — "
                        "ours to settle, not a bug to send")

    # FAILED WITHOUT BEING TRIED. Instant failures, repeatedly, mean nothing was attempted and
    # refused — it was refused before it started. Evidence a single message cannot carry.
    if owner == "unclear" and isinstance(seconds, (int, float)) and seconds < 6 \
            and (attempts or 0) >= 2:
        return "site", ("failed in under six seconds on every attempt — nothing was attempted "
                        "and refused, it was refused before it started")

    # THE LAST STEP, ONLY WHERE EVERY RULE ABOVE ENDED IN 'UNCLEAR': a verdict Claude gave on
    # this same error shape in a previous run's PART 1. Never over a rule — a message any rule
    # recognises never reaches this line. APP → the learner may act on it next run; SITE → it
    # is written up for the team instead of lingering unsettled. Both directions make the
    # failure MORE visible, never less (the owner's boundary: the app exists to catch the
    # site's errors, not to hide them).
    if owner == "unclear":
        _cv = claude_verdict_for(error_msg)
        if _cv == "ours":
            return "ours", ("nothing in the message settles it, but Claude judged this same "
                            "error the app's own on a previous run — being handled as ours")
        if _cv == "site":
            return "site", ("nothing in the message settles it, but Claude judged this same "
                            "error the site's own on a previous run")

    reasons = {
        "site": "the site reported a problem with its own service",
        "ours": "the site rejected something the app supplied or did",
        "account": "an account limit, not a fault in the model",
        "unclear": "nothing in the message settles whose problem this is",
    }
    return owner, reasons[owner] + (" (%s)" % cat if cat != "UNKNOWN" else "")


def _crashed_models(ledger_rows):
    """Models the site was serving its own error page for, from the forensic ledger."""
    out = {}
    for r in ledger_rows or []:
        if r.get("event") != "SITE_CRASHED":
            continue
        name = r.get("model")
        if not name:
            continue
        out.setdefault(name, []).append(r)
    return out


def read_ledger_since(started_iso, path=None):
    """Ledger rows from this run only. Returns [] rather than raising."""
    try:
        if path is None:
            path = _ledger_path()
        if not path or not os.path.exists(path):
            return []
        rows = []
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                # THE ROW SAYS WHEN IT HAPPENED IN ITS FIRST CHARACTERS (B27, 2026-09-10). The
                # ledger is append-only and never rotated, and oa_ledger writes `t` first, so an
                # older row can be skipped on the raw text - the same compare as below, before the
                # parse. 9,466 rows were being parsed to keep one run's.
                if started_iso and line.startswith('{"t": "'):
                    _end = line.find('"', 7)
                    if _end > 7 and line[7:_end] < str(started_iso):
                        continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if started_iso and str(r.get("t") or "") < str(started_iso):
                    continue
                rows.append(r)
        return rows
    except Exception:
        return []


def _group_key(msg):
    """A message with its numbers and names blurred, so two failures of one cause group.

    Kept crude on purpose. Its whole job is to put "Your audio file is too short, at least 5
    seconds" next to the same sentence with a different number — not to be clever about
    meaning, which is the part a rule should not attempt.
    """
    k = _norm(msg).lower()
    k = k.split(" · we ")[0]
    k = re.sub(r"\d+(?:\.\d+)?", "#", k)
    k = re.sub(r"['\"‘“][^'\"’”]{1,40}['\"’”]", "'X'", k)
    return k[:160]


def failures_by_owner(results, ledger_rows=None):
    """{'site': [...], 'ours': [...], 'account': [...], 'unclear': [...]} — every failure, once.

    Each entry is {name, error, attempts, seconds, owner, reason, crashed}. A model appears in
    exactly one bucket; the totals are asserted by the suite that guards this file.
    """
    crashed = _crashed_models(ledger_rows)
    buckets = OrderedDict((k, []) for k in ("site", "ours", "account", "unclear"))
    for name, r in (results or {}).items():
        if (r or {}).get("status") != "failed":
            continue
        err = (r or {}).get("error") or ""
        secs = (r or {}).get("duration")
        att = (r or {}).get("attempts")
        owner, reason = whose_problem(err, attempts=att, seconds=secs,
                                      crashed_during=name in crashed)
        buckets[owner].append({"name": name, "error": _norm(err), "attempts": att,
                               "seconds": secs, "owner": owner, "reason": reason,
                               "crashed": name in crashed,
                               "category": category_of(name)})
    return buckets


def _first_sentence(msg, limit=64):
    """The site's message down to something a title can carry, cut on a word."""
    m = _norm(msg)
    for stop in (". ", "! ", "? "):
        if stop in m:
            m = m.split(stop)[0]
            break
    m = m.rstrip(".!? ")
    if len(m) <= limit:
        return m
    return m[:limit].rsplit(" ", 1)[0] + "…"


def _write_up(group, entries, env_label=None, site_build=None):
    """One bug as a QA ticket: Title, Summary, Expected, Actual, Dev build number.

    THE SHAPE WAS SPECIFIED, and the previous one was rejected for good reasons: "the way I want
    those written up is once you see what is happening on bugs determined to be website side
    bugs, and then I want you to turn it into a short truncated QA engineer bug with a Title,
    short summary (2 or 3 sentences), and expected and actual behavior. Do not make any
    assumptions other then what I tell you. Make 'Dev build number' its own separate entry in
    the ticket. Remind me to mention the Dev build number. Put the Dev build at the bottom."

    WHAT WAS WRONG BEFORE, because it is worth not doing again:

      * the TITLE was the site's error message truncated at ninety characters, which is not a
        title — it is the Actual field wearing one;
      * there was a STEPS line reading "open the model, submit it with the app's own settings,
        and it fails as shown", which nobody established. That is an assumption, and the
        instruction says not to make any;
      * it carried "WHY THIS READS AS THE SITE'S", which is the app's own reasoning about its
        own classification. True, but it is not part of a bug report and it invites an argument
        instead of a fix;
      * and there was no build number anywhere, which is the first thing a web team asks.

    EVERY FIELD BELOW COMES FROM THE RUN'S OWN RECORD. The model names, the site's exact words,
    how long each took, how many attempts. EXPECTED is the one sentence that is not read off the
    record — "the model produces a generation" — and it is the definition of the model working
    rather than a guess about it.
    """
    names = sorted({e["name"] for e in entries})
    msgs = sorted({e["error"] for e in entries})
    # DID THE SITE SAY THIS, OR DID WE? The distinction has to survive into the ticket.
    #
    # A failure lands in this section either because the site refused in its own words OR
    # because the site was serving its own crash page while the model was submitted — and in
    # that second case our message is OUR sentence ("Model selection never switched to
    # 'Framepack FLF2v' — page still shows 'unknown'"). The first version of this quoted it as
    # `site returns "…"`, which is a false quote in a bug report going to the web team: the site
    # never said that, we did. It is a symptom of a dead page, not the page's own words.
    #
    # So a ticket built on a crash says what the SITE did, and attributes our own sentence to
    # the app where it is mentioned at all.
    ours_own = [m for m in msgs if any(w in m.lower() for w in _OUR_OWN_WORDS)]
    site_said = [m for m in msgs if m not in ours_own]
    crash_only = bool(entries[0]["crashed"]) and not site_said
    # NEITHER LIST IS GUARANTEED TO HOLD ANYTHING, and both were indexed as though they were.
    #
    # A failure bucketed as the site's whose only recorded wording happens to match the app's
    # own vocabulary leaves site_said EMPTY while `crashed` is False — so crash_only is False,
    # the else-branches run, and `site_said[0]` raises. The whole write-up is wrapped in a
    # try/except that turns any exception into one line, so the owner's report read
    #
    #     the failure write-up could not be built (list index out of range)
    #
    # and the run's actual findings were lost. The crash branch had the same hole in
    # `ours_own[0]`, reachable when a model crashed with no message recorded at all.
    site_first = site_said[0] if site_said else ""
    own_first = ours_own[0] if ours_own else ""
    secs = [e["seconds"] for e in entries if isinstance(e["seconds"], (int, float))]
    tries = [e["attempts"] for e in entries if e["attempts"]]
    crashed = [e["name"] for e in entries if e["crashed"]]

    # TITLE: what failed, and the site's own words for why. Not the whole message.
    subject = (names[0] if len(names) == 1
               else "%d models" % len(names))
    verb = "fails" if len(names) == 1 else "fail"
    if crash_only:
        title = "%s %s to generate — the site serves its own error page during submission" % (
            subject, verb)
    elif site_first:
        title = "%s %s to generate — site returns \"%s\"" % (
            subject, verb, _first_sentence(site_first))
    else:
        # Nothing quotable from either side. Said plainly rather than left blank, because a
        # ticket with an empty quote reads as a reporting bug rather than as a real finding.
        title = "%s %s to generate — no message was recorded from either side" % (subject, verb)

    # SUMMARY: two or three sentences, every clause a recorded fact.
    s1 = ("%s %s to generate on %s." %
          (", ".join(names[:6]) + (" and %d more" % (len(names) - 6) if len(names) > 6 else ""),
           "failed" if len(names) == 1 else "failed", env_label or "the environment under test"))
    # WHICH SECTIONS OF THE SITE, named in the ticket itself. One bug confined to Image to 3D
    # and the same wording spread across four sections are different bugs to whoever picks this
    # up, and the difference is invisible from a list of model names.
    _cats = sorted({e.get("category") for e in entries if e.get("category")})
    if _cats:
        s1 += "  Affected section%s: %s." % ("" if len(_cats) == 1 else "s", ", ".join(_cats))
    if crash_only:
        s2 = ("The site was serving its own error page (a client-side exception) at the time "
              "the model was submitted.")
    elif not site_first:
        s2 = ("No message was recorded from the site or from the app for this failure — only "
              "that it did not produce a generation.")
    else:
        s2 = "The site returned: \"%s\"" % site_first
        if len(site_said) > 1:
            s2 += " (and %d other wording%s of the same refusal)" % (
                len(site_said) - 1, "" if len(site_said) == 2 else "s")
        s2 += "."
    bits = []
    if secs:
        bits.append("each failed after %d–%ds" % (min(secs), max(secs))
                    if min(secs) != max(secs) else "failed after %ds" % secs[0])
    if tries:
        bits.append("%d attempt(s) were made" % max(tries))
    # Not repeated when sentence two has already said it — the same fact twice in a
    # three-sentence summary reads as padding.
    if crashed and not crash_only:
        bits.append("the site was serving its own error page at the time")
    s3 = ("Recorded in this run: " + ", ".join(bits) + ".") if bits else ""

    lines = ["-" * 78,
             "TITLE: " + title,
             "",
             "SUMMARY:",
             "  " + s1,
             "  " + s2]
    if s3:
        lines.append("  " + s3)
    lines += ["",
              "EXPECTED:",
              "  The model produces a generation.",
              "",
              "ACTUAL:"]
    if crash_only:
        lines.append("  The generation fails. The site is serving its own error page — a "
                     "client-side exception — while the model is being submitted.")
        # OUR OWN SENTENCE, ATTRIBUTED TO US. Worth including because it is what the failure
        # looks like from outside, and worth labelling because it is not the site's wording.
        if own_first:
            lines.append("  What the app recorded: \"%s\"" % own_first)
    elif not site_first:
        lines.append("  The generation fails. Nothing was recorded about why — neither the "
                     "site nor the app left a message on this one.")
    else:
        lines.append("  The generation fails and the site returns \"%s\"" % site_first)
        for extra in site_said[1:3]:
            lines.append("  Also seen: \"%s\"" % extra)
        for own in ours_own[:1]:
            lines.append("  What the app recorded: \"%s\"" % own)
    # ITS OWN ENTRY, AT THE BOTTOM, as specified — and now usually filled in. It used to read
    # ">>> ADD THIS BEFORE SENDING — the app does not know it <<<" on every ticket, and the app
    # did not know it, because nothing had looked: the site prints its build in its own footer on
    # every page ("Dev build {dev-ssm_v3.15.7} Aug 21, 2026"). It is read once per run and comes
    # through here. Still never guessed at — no reading means the reminder, exactly as before,
    # because a wrong build number in a ticket is worse than a blank one.
    lines += ["", "DEV BUILD NUMBER:"]
    lines.append("  %s" % site_build if site_build
                 else "  >>> ADD THIS BEFORE SENDING — the app could not read it <<<")
    lines.append("")
    return lines


def _the_question_for_claude(buckets, env_label=None):
    """The prompt, built only from what the run itself recorded.

    WHAT LEAVES THE MACHINE, exactly: model names, the error text the SITE produced, how long
    each took, and how many attempts. No credentials, no file contents, no account details, no
    email address. Worth being precise about, because this is the one part of the app that sends
    anything anywhere other than Slack.

    TWO QUESTIONS, being the two a rule cannot answer: what to make of a message nothing
    recognises, and how to write the site's failures up as prose somebody can hand to a web
    team. Everything else in this file is decided by rules and is not asked about.
    """
    lines = ["You are helping a QA engineer read the results of an automated test run against",
             "an internal AI-model website (environment: %s)." % (env_label or "unknown"),
             "",
             "The app drives the site the way a person would. So a failure is either the",
             "WEBSITE's bug (worth reporting to the web team) or the APP's own mistake in what",
             "it supplied. Below are the failures whose owner the app's own rules could not",
             "settle, and the ones it judged to be the site's.",
             "",
             "FAILURES THE RULES COULD NOT SETTLE:"]
    if not buckets.get("unclear"):
        lines.append("  (none)")
    for e in buckets.get("unclear") or []:
        lines.append("  - %s%s | %s | took %ss | %s attempt(s)"
                     % (e["name"], " [%s]" % e["category"] if e.get("category") else "",
                        e["error"],
                        round(e["seconds"]) if isinstance(e["seconds"], (int, float)) else "?",
                        e["attempts"] or "?"))
    lines += ["", "FAILURES THE RULES JUDGED TO BE THE SITE'S:"]
    if not buckets.get("site"):
        lines.append("  (none)")
    for e in buckets.get("site") or []:
        lines.append("  - %s%s | %s" % (
            e["name"], " [%s]" % e["category"] if e.get("category") else "", e["error"]))
    lines += [
        "",
        "Reply in plain text, no markdown, in exactly these two parts:",
        "",
        "PART 1 — VERDICTS",
        "One line per unsettled failure, in the form:",
        "  <model name> :: SITE or APP or STILL UNCLEAR :: one sentence saying why",
        "Say STILL UNCLEAR when the message genuinely does not say. Guessing is worse than",
        "admitting it, because a wrong bug filed against the web team costs their trust.",
        "",
        "PART 2 — GROUPED WRITE-UP",
        "For the site's failures, group any that share one underlying cause, and write each",
        "group as a short QA bug ticket in exactly these five entries, in this order:",
        "",
        "  TITLE:  one line",
        "  SUMMARY:  two or three sentences",
        "  EXPECTED:  what should happen",
        "  ACTUAL:  what happened",
        "  DEV BUILD NUMBER:  leave this blank",
        "",
        "If two failures with different wording are one bug, say so and write them as one",
        "ticket — that is the most useful thing you can tell them.",
        "",
        "MAKE NO ASSUMPTIONS BEYOND WHAT IS ABOVE. No reproduction steps, no guesses about",
        "the cause, no advice about what to check — none of that is established by the list",
        "above, and a bug report carrying invented detail is worse than a short one. If",
        "something is not in the list, leave it out. Leave DEV BUILD NUMBER empty: you do not",
        "know which build of the site was under test, and inventing one would be the worst",
        "thing in the ticket.",
        "",
        "Be brief.",
    ]
    return "\n".join(lines)


def what_claude_made_of_it(buckets, ask, env_label=None, claude_note=None):
    """(Claude's own reading, why there is none) — exactly one of the two is ever set.

    WHY IT RETURNS THE REASON. This returned a bare None for four different situations and the
    write-up printed one sentence for all four: "Claude is not connected on this machine". On the
    run that was reported — "this is not true, claude was connected" — Claude WAS connected and
    enabled; the ask-on-runs switch was off. So the file named the wrong cause and hid the
    remedy. `claude_note` carries the caller's reason for having no asker, because only the
    caller can tell those apart; the other three are decided here.

    APPENDED, NEVER SUBSTITUTED, and that is the whole safety argument. The sections above are
    produced by rules and account for every failure; if Claude's answer were used to REPLACE
    them, a tidy summary that quietly dropped a third of the failures would read as complete —
    which is the exact failure this file exists to prevent. Additive means no answer, however
    wrong or however short, can lose anything.

    So Claude's contribution is clearly labelled as a suggestion sitting next to the rules'
    verdict, not over it. Where the two disagree, the reader sees both.
    """
    if not ask:
        return None, (claude_note or "Claude is not connected on this machine.")
    if not (buckets.get("unclear") or buckets.get("site")):
        # Nothing a judgement would add — every failure above was already accounted for by the
        # app's own rules, so there was no question worth spending an ask on.
        return None, ("Claude was not asked: every failure above is already accounted for by "
                      "the app's own rules, so there was nothing left to weigh up.")
    try:
        answer = ask(_the_question_for_claude(buckets, env_label))
    except Exception as exc:
        return None, ("Claude was asked but the request did not come back (%s)."
                      % type(exc).__name__)
    if not answer or not str(answer).strip():
        return None, "Claude was asked and returned nothing."
    # THE VERDICTS STOP BEING WRITE-ONLY HERE (2026-08-23). PART 1's structured lines used to
    # go into the .txt and nowhere else — an unsettled failure could never become a lesson no
    # matter what Claude said about it. Remembered now, so next run's ownership question can
    # settle the same message: APP → the levers may act on it; SITE → it is ticketed instead
    # of lingering unclear. Never overrides a rule — read only where the rules end in
    # 'unclear' (see whose_problem's last step).
    _remember_claude_verdicts(buckets, str(answer))
    return str(answer).strip(), None


# ─────────────────────────────────────────────────────────────────────────────────────────────
# CLAUDE'S REMEMBERED VERDICTS — the feedback half of the report's PART 1.
_VERDICTS_FILE = os.path.join(
    os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__)),
    "claude_verdicts.json")
_VERDICT_MAX_AGE_S = 30 * 24 * 3600
_VERDICT_CAP = 200


def _load_verdicts():
    try:
        with open(_VERDICTS_FILE, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _remember_claude_verdicts(buckets, answer_text):
    """Parse PART 1's '<model> :: SITE|APP :: why' lines and store them by error shape."""
    try:
        import time as _t
        verdicts = _load_verdicts()
        now = _t.time()
        verdicts = {k: v for k, v in verdicts.items()
                    if now - (v.get("at") or 0) < _VERDICT_MAX_AGE_S}
        unclear = {e["name"]: e for e in (buckets.get("unclear") or [])}
        for line in str(answer_text).splitlines():
            parts = [p.strip() for p in line.split("::")]
            if len(parts) < 2:
                continue
            model, word = parts[0].strip("-• "), parts[1].upper()
            said = "site" if "SITE" in word else ("ours" if "APP" in word else None)
            e = unclear.get(model)
            if not (said and e):
                continue                      # STILL UNCLEAR, or a model not in the pile
            key = _group_key(str(e.get("error") or ""))[:120]
            if not key:
                continue
            verdicts[key] = {"verdict": said, "model": model,
                             "why": (parts[2][:160] if len(parts) > 2 else ""), "at": now}
        items = sorted(verdicts.items(), key=lambda kv: kv[1].get("at") or 0)[-_VERDICT_CAP:]
        _env_cfg.atomic_write_json(_VERDICTS_FILE, dict(items), indent=1)
    except Exception:
        pass


def claude_verdict_for(error_msg):
    """A stored, still-fresh Claude verdict for this error's shape: 'ours', 'site', or None."""
    try:
        import time as _t
        key = _group_key(str(error_msg or ""))[:120]
        v = _load_verdicts().get(key)
        if v and _t.time() - (v.get("at") or 0) < _VERDICT_MAX_AGE_S:
            return v.get("verdict")
    except Exception:
        pass
    return None


def plain_english_digest(results, *, ask=None, env_label=None, census_line=None,
                         duration_s=None, credits=None):
    """One short paragraph a teammate reads instead of the tables. Never raises, never None.

    THE TEMPLATE IS THE FLOOR, NOT THE FALLBACK EXCUSE: it is built from the same numbers
    every time, so a machine with no Claude still gets a true, useful paragraph — Claude only
    makes it read better ("I want this app to work as great as possible without Claude being
    connected", 2026-08-23). Returns (text, 'claude'|'rules')."""
    try:
        done = [(n, r or {}) for n, r in (results or {}).items()]
        okc = sum(1 for _n, r in done if r.get("status") == "success")
        bad = [(n, r) for n, r in done if r.get("status") == "failed"]
        owners = {"site": [], "ours": [], "account": [], "unclear": []}
        for n, r in bad:
            who, _why = whose_problem(str(r.get("error") or ""),
                                      attempts=r.get("attempts"),
                                      seconds=r.get("duration"),
                                      crashed_during=None)
            owners.setdefault(who, []).append(n)
        bits = ["%d of %d models passed" % (okc, len(done))]
        if owners["site"]:
            bits.append("%d failure(s) look like the website's own (%s)"
                        % (len(owners["site"]), ", ".join(owners["site"][:3])))
        if owners["ours"]:
            bits.append("%d were the app's own doing (%s)"
                        % (len(owners["ours"]), ", ".join(owners["ours"][:3])))
        if owners["account"]:
            bits.append("%d hit an account limit" % len(owners["account"]))
        if owners["unclear"]:
            bits.append("%d still need a look" % len(owners["unclear"]))
        if credits:
            bits.append("%s credits spent" % format(int(credits), ","))
        if duration_s:
            bits.append("%d minutes end to end" % max(1, round(duration_s / 60)))
        template = ("On %s: " % (env_label or "the site")) + "; ".join(bits) + "."
        if census_line:
            template += " " + str(census_line).strip()
        if not ask:
            return template, "rules"
        try:
            answer = ask(
                "Rewrite the following QA run summary as ONE friendly plain-English paragraph "
                "(under 110 words) for a team channel. Keep every number and model name "
                "exactly; add nothing that is not in it; no markdown, no preamble:\n\n"
                + template)
            answer = str(answer or "").strip()
            if 30 <= len(answer) <= 1200 and "\n\n" not in answer:
                return answer, "claude"
        except Exception:
            pass
        return template, "rules"
    except Exception:
        return "The run finished; the tables below carry the detail.", "rules"


def _bug_clip(entry, history, started_iso, video_dir, clip_dir):
    """A short clip of this bug failing, or None. Never raises.

    ASKED FOR: "if you could leave a link to a short video of the screen cap of the bug failing,
    I dont want the video to be more then 1 min long and it needs to be under 10 megabytes." And
    then refined: "the eddited version should include the selection part of the automation where
    all of the setting are selected and then can cutout all of the generating/waiting part and
    just skipp straight to the error code popping up saying that it failed."

    The run already records video, but as one continuous file — 875MB and three hours for the
    overnight run. The times come from the run's own log: the model going RUNNING, and the model
    going FAILED. oa_bug_clip does the cutting.
    """
    if not (video_dir and clip_dir and started_iso):
        return None
    try:
        src = clips.newest_recording(video_dir)
        if not src:
            return None
        # WHICH ATTEMPT TO FILM, and this is what was wrong with it. A model that fails is
        # RETRIED — OmniPart went round seven times in one run — and this took the FIRST
        # running/failed pair it saw. For OmniPart that pair was 17:52:11 to 18:02:53: the site
        # accepted the job, the app moved on to other models, and ten minutes later the queue
        # reported it failed. Nothing about that moment is on screen. The clip was cut around it
        # correctly and showed a completely different model loading, which is exactly what was
        # reported: "This video did not show the model failing at the end, it wouldnt of been
        # useful had i needed it to write up that bug."
        #
        # So the attempt is CHOSEN rather than taken. Every start/failure pair for the model is
        # collected, and the best one is the last that fits inside a single continuous clip —
        # because "fits in one clip" is the same thing as "the settings and the refusal are
        # close enough together to both be on screen". OmniPart has five of those. Falling back
        # to the last pair of any length keeps a clip for the models that only fail slowly.
        attempts, ran = [], None
        for e in history or []:
            if (e or {}).get("model") != entry["name"]:
                continue
            if e.get("status") == "running":
                ran = e.get("time")
            elif e.get("status") == "failed":
                attempts.append((ran, e.get("time")))
                ran = None
        if not attempts:
            return None
        close = [(a, b) for a, b in attempts
                 if a and b and 0 <= clips.gap_seconds(a, b) <= clips.MAX_SECONDS]
        ran, failed = (close or attempts)[-1]
        return clips.clip_for(src, started_iso, ran, failed, clip_dir, entry["name"])
    except Exception:
        return None



def _wrapped(text, width=88, indent="      "):
    """The whole of `text`, broken onto lines that fit — never cut short.

    A message from the site is evidence. It goes into a ticket, it is what the app's own rules
    are written against, and the interesting ones are the long ones — so a fixed-width slice
    was throwing away the end of exactly the messages worth reading. Wrapping keeps every word
    and costs a line.

    Long unbroken runs (a url, a base64 blob) are hard-split rather than allowed to run off the
    edge, and an empty message still produces one line so the model never appears with nothing
    under it.
    """
    words, lines, cur = str(text or "(no message)").split(), [], indent
    room = max(20, width - len(indent))
    for w in words:
        while len(w) > room:                     # a single token longer than the line
            if cur.strip():
                lines.append(cur.rstrip())
                cur = indent
            lines.append(indent + w[:room])
            w = w[room:]
        if len(cur) - len(indent) + len(w) + (1 if cur.strip() else 0) > room:
            lines.append(cur.rstrip())
            cur = indent
        cur += (" " if cur.strip() else "") + w
    if cur.strip() or not lines:
        lines.append(cur.rstrip())
    return lines


def build_qa_report(results, *, env_label=None, started_iso=None, ledger_rows=None,
                    duration=None, ask=None, history=None, video_dir=None, clip_dir=None,
                    claude_note=None, site_build=None):
    """The whole file, as text. Never raises — a reporting problem is not a run problem.

    THE SHAPE WAS SPECIFIED, after the previous one was called too complicated: "I want you to
    make a couple list, apps fault, websites fault, both list should say the errors that are
    associated with them. On the websites bugs give a little summary of the resoning about why
    you think its a website but, per bug, and then write up a QA style bug about it in the mannor
    that I discribed to you above, and then go onto the next website bug and do the same."

    So: two lists, then the website's bugs one at a time — reasoning first, then the ticket.

    THE THIRD LIST IS SMALL AND STAYS. Anything the rules could not place has to appear
    somewhere, or the file quietly loses failures and reads as complete — which is the one thing
    it must never do. It is last, it is short, and it says plainly that nothing decided it.
    """
    try:
        buckets = failures_by_owner(results, ledger_rows)
        total_failed = sum(len(v) for v in buckets.values())
        ran_count = sum(1 for r in (results or {}).values()
                        if (r or {}).get("status") in ("success", "success_pending", "failed"))
        out = ["=" * 78,
               "OTOY AUTOMATION — WHAT FAILED",
               "=" * 78,
               "Environment:  %s" % (env_label or "unknown")]
        if started_iso:
            out.append("Run started:  %s" % started_iso)
        if duration:
            # AS TIME, NOT AS A FLOAT. This printed "7034.604479", which is a number of
            # seconds to six decimal places in a file people read — the caller hands it raw
            # and nothing turned it into anything.
            _d = duration
            if isinstance(_d, (int, float)):
                _h, _rem = divmod(int(_d), 3600)
                _m, _s = divmod(_rem, 60)
                _d = ("%dh %dm" % (_h, _m)) if _h else (
                    ("%dm %ds" % (_m, _s)) if _m else "%ds" % _s)
            out.append("Duration:     %s" % _d)
        out.append("Models tried: %d      Failed: %d" % (ran_count, total_failed))
        # THE SPLIT, ON ONE LINE, so the arithmetic is visible without four section headers.
        #
        # Two of the lists below only appear when they have something in them, which keeps the
        # file short — but it also means a reader cannot tell an empty section from one that was
        # dropped, and a write-up that quietly loses failures while reading as complete is the
        # single thing this file must never do. Stating the counts here settles it: they have to
        # add up to Failed, and a suite checks that they do.
        out.append("  the app's: %d      the website's: %d      an account limit: %d"
                   "      nothing decided: %d"
                   % (len(buckets["ours"]), len(buckets["site"]),
                      len(buckets["account"]), len(buckets["unclear"])))
        # AND WHERE THEY ARE. Forty failures across a 176-model run is a different picture
        # depending on whether they are spread evenly or concentrated in one section, and that
        # is not visible from any of the lists below — each is sorted by owner, not by place.
        _by_cat = OrderedDict()
        for _b in buckets.values():
            for _e in _b:
                _by_cat[_e.get("category") or "(section unknown)"] =                     _by_cat.get(_e.get("category") or "(section unknown)", 0) + 1
        if len(_by_cat) > 1:
            out.append("")
            out.append("Where they are:")
            for _c, _n in sorted(_by_cat.items(), key=lambda kv: (-kv[1], kv[0])):
                out.append("  %-22s %d" % (_c, _n))
        out.append("")

        def listing(title, entries, note=None):
            out.append("=" * 78)
            out.append("%s — %d" % (title, len(entries)))
            out.append("=" * 78)
            if note:
                out.append(note)
                out.append("")
            if not entries:
                out.append("  (none)")
            # SORTED BY CATEGORY FIRST, so a reader triaging one section of the site reads
            # its failures together instead of hunting them out of an alphabetical list.
            for e in sorted(entries, key=lambda x: (x.get("category") or "~", x["name"])):
                out.append("  %s%s" % (e["name"],
                                       "   [%s]" % e["category"] if e.get("category") else ""))
                # THE WHOLE MESSAGE, WRAPPED — not the first 150 characters of it.
                #
                # Reported reading the report: "Why does this message just suddenly end? the
                # entire message is not included." It ended mid-word, at "we could not wo",
                # because the line was cut to a fixed width with nothing to say it had been.
                # The site's exact wording is the most valuable thing in this file — it is what
                # gets pasted into a ticket and what the app's own rules are written against —
                # so cutting it to fit a line was the wrong trade in every case.
                for line in _wrapped(e["error"], width=88, indent="      "):
                    out.append(line)
            out.append("")

        listing("THE APP'S FAULT", buckets["ours"],
                "Nothing to send. This is the list to hand back to whoever maintains the app.")
        listing("THE WEBSITE'S FAULT", buckets["site"],
                "Written up one at a time below, with the reasoning for each.")
        if buckets["account"]:
            listing("AN ACCOUNT LIMIT", buckets["account"],
                    "Neither a bug nor the app's fault — a cap or a balance.")
        if buckets["unclear"]:
            listing("NOTHING DECIDED THESE", buckets["unclear"],
                    "Here because no rule settled them, not as a guess. A message nothing "
                    "recognises is the interesting kind.")

        # ── THE WEBSITE'S BUGS, ONE AT A TIME ──────────────────────────────────────────────
        out.append("=" * 78)
        out.append("THE WEBSITE'S BUGS, WRITTEN UP")
        out.append("=" * 78)
        if not buckets["site"]:
            out.append("Nothing in this run read as the website's problem.")
            out.append("")
        else:
            if site_build:
                out.append(">>> THE SITE SAYS IT IS: %s" % site_build)
                out.append(">>> Read from the site's own footer during the run, and repeated"
                           " at the bottom of")
                out.append(">>> every ticket below. It is the first thing the web team asks"
                           " for.")
            else:
                out.append(">>> REMEMBER THE DEV BUILD NUMBER. Every ticket has an empty entry"
                           " for it at the")
                out.append(">>> bottom. The site prints its build in its own footer and the"
                           " app reads it, but")
                out.append(">>> nothing was read on this run — so it is left blank rather than"
                           " guessed at,")
                out.append(">>> and it is the first thing the web team will ask for.")
            out.append("")
            groups = OrderedDict()
            for e in buckets["site"]:
                groups.setdefault(_group_key(e["error"]), []).append(e)
            out.append("%d distinct problem(s) across %d model(s)."
                       % (len(groups), len(buckets["site"])))
            out.append("")
            for n, (_key, entries) in enumerate(groups.items(), 1):
                out.append("#" * 78)
                out.append("WEBSITE BUG %d of %d" % (n, len(groups)))
                out.append("#" * 78)
                # THE REASONING FIRST, AND OUTSIDE THE TICKET. Asked for as "a little summary of
                # the resoning about why you think its a website bug, per bug" — and kept out of
                # the ticket itself on the earlier instruction not to put the app's own
                # reasoning in a bug report, where it invites an argument instead of a fix.
                out.append("WHY THIS LOOKS LIKE THE WEBSITE'S:")
                out.append("  %s." % entries[0]["reason"].rstrip("."))
                secs = [e["seconds"] for e in entries
                        if isinstance(e["seconds"], (int, float))]
                if len(entries) > 1:
                    out.append("  The same refusal on %d models, which points at something they "
                               "share rather than" % len(entries))
                    out.append("  at any one model's own configuration.")
                if secs and max(secs) < 10:
                    out.append("  Every one failed in under ten seconds, so nothing was "
                               "attempted and then refused —")
                    out.append("  it was refused before it started.")
                out.append("")
                out.extend(_write_up(_key, entries, env_label, site_build=site_build))
                clip = _bug_clip(entries[0], history, started_iso, video_dir, clip_dir)
                if clip:
                    out.append("SCREEN RECORDING:")
                    out.append("  %s" % clip)
                    out.append("  (the settings being filled in, then straight to the failure — "
                               "the waiting is cut out)")
                    out.append("")

        # ── AND CLAUDE'S OWN READING, LAST AND CLEARLY SEPARATE ───────────────────────────
        said, why_not = what_claude_made_of_it(buckets, ask, env_label,
                                               claude_note=claude_note)
        out.append("=" * 78)
        out.append("WHAT CLAUDE MADE OF IT — a suggestion, not a verdict")
        out.append("=" * 78)
        if not said:
            out.extend(_wrapped(why_not or "Claude did not weigh in on this run.",
                                width=74, indent=""))
            out.append("Everything above still stands — it is all produced by the app's own "
                       "rules.")
        else:
            out.append("Read this next to the lists above, not instead of them. Where the two")
            out.append("disagree, the rules are the ones that were checked.")
            out.append("")
            out.append(said)
        out.append("")
        out.append("=" * 78)
        out.append("Everything above the Claude section is written by the app from this run's")
        out.append("own records — every line traces to something the run or the site reported.")
        return "\n".join(out)
    except Exception as exc:                      # a reporting problem must never break a run
        # AND IT MUST SAY WHERE IT BROKE. This caught everything and reported six words —
        # "the failure write-up could not be built (list index out of range)" — which is true,
        # useless, and cost an afternoon: the message named no file, no line and no function,
        # so the only way to find it was to read the whole builder looking for an index.
        #
        # Swallowing stays (a reporting fault must never fail a run); throwing the location
        # away does not.
        import traceback as _tb
        _where = ""
        try:
            _frames = _tb.extract_tb(exc.__traceback__)
            if _frames:
                _f = _frames[-1]
                _where = "\n  It broke at %s line %d, in %s():\n    %s" % (
                    os.path.basename(_f.filename), _f.lineno, _f.name, (_f.line or "").strip())
        except Exception:
            pass
        return ("OTOY AUTOMATION — the failure write-up could not be built (%s: %s).%s\n"
                "The run itself is unaffected; the run log holds everything this would have "
                "read." % (type(exc).__name__, exc, _where))


def write_qa_report(results, *, out_dir=None, env_label=None, started_iso=None,
                    ledger_rows=None, duration=None, filename=None, ask=None,
                    history=None, video_dir=None, clip_dir=None, claude_note=None,
                    site_build=None):
    """Write the report beside the run log. Returns the path, or None. Never raises.

    `ask` is how it reaches Claude, passed IN rather than imported, for two reasons that both
    matter. A suite can hand it a fake and check what is sent and what is done with the answer,
    which is the only way to test this without a real call; and this file stays a leaf, so the
    thing that writes the report never depends on the thing that connects to Claude.
    """
    try:
        text = build_qa_report(results, env_label=env_label, started_iso=started_iso,
                               ledger_rows=ledger_rows, duration=duration, ask=ask,
                               history=history, video_dir=video_dir, clip_dir=clip_dir,
                               claude_note=claude_note, site_build=site_build)
        d = out_dir or os.path.dirname(os.path.abspath(__file__))
        # Named from the run's OWN start time rather than the clock, so the file belongs to the
        # run it describes even if it is written much later.
        stamp = re.sub(r"[^0-9]", "-", str(started_iso or ""))[:19] or "latest"
        name = filename or ("qa_report_%s.txt" % stamp)
        path = os.path.join(d, name)
        tmp = path + ".tmp"
        # utf-8-sig, NOT utf-8: the byte-order mark is what tells Windows this is UTF-8.
        #
        # The file was already correct UTF-8 and still arrived looking broken, because Notepad
        # reads a BOM-less file as ANSI — so the em dash in the very first line came out as
        # "OTOY AUTOMATION â". That is the first thing the owner sees, in a file whose whole
        # job is to be read and pasted into a bug tracker.
        #
        # Costs three bytes, changes nothing for anything that reads it as UTF-8, and every
        # tool on this machine handles the mark.
        with io.open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
        return path
    except Exception:
        return None


def write_run_log_text(results, path, env_label=None, started_iso=None, ended_iso=None,
                       credits_spent=None, edit_results=None, history=None, costs=None,
                       census=None, digest=None):
    """Write the run log as plain text — every model, one line each — and return the path.

    THE SAME FILE THE APP'S OWN "LOG" BUTTON PRODUCES, built here so a run that nobody is
    watching can produce it too. Asked for as part of trimming the Slack report: "Summary and
    failures with a message to download the log failure files for more information, can we auto
    upload these somewhere and make them downloadable?" — the summary goes in the channel and
    this goes beside it as an attachment.

    EVERY MODEL, not only the failures. That is the difference between this and the report next
    to it: the report answers "what is broken and whose fault is it", and this one answers "what
    actually happened, in order" — including the successes, their timings and their costs, which
    is what makes a slow run or a missing model visible at all.

    Never raises: a file that could not be written must not take down the report it accompanies.
    """
    try:
        head = ["OTOY Automation — Run Log", "=" * 64]
        for label, value in (("Environment", env_label), ("Started", started_iso),
                             ("Ended", ended_iso)):
            if value:
                head.append("%-13s %s" % (label + ":", value))
        done = [(n, r) for n, r in (results or {}).items()]
        passed = sum(1 for _n, r in done if (r or {}).get("status") == "success")
        failed = sum(1 for _n, r in done if (r or {}).get("status") == "failed")
        if done:
            head.append("%-13s %d passed, %d failed of %d" % ("Result:", passed, failed,
                                                              len(done)))
        if credits_spent is not None:
            head.append("%-13s %s" % ("Credits used:", format(credits_spent, ",")))
        head.append("=" * 64)

        def block(title, rows):
            out = []
            if not rows:
                return out
            if title:
                out += ["", title, "-" * len(title)]
            # SORTED BY WHAT HAPPENED, then by name: the failures first, because that is what
            # anybody opening this file came for.
            order = {"failed": 0, "success_pending": 1, "success": 2}
            for name, r in sorted(rows, key=lambda kv: (order.get((kv[1] or {}).get("status"), 3),
                                                        kv[0].lower())):
                r = r or {}
                line = "%-16s %s" % (str(r.get("status") or "?").upper(), name)
                if r.get("duration") is not None:
                    try:
                        line += " · %.1fs" % float(r["duration"])
                    except (TypeError, ValueError):
                        pass
                out.append(line)
                if r.get("error"):
                    out += _wrapped(r["error"], width=88, indent="                 ")
            return out

        body = block("", done) + block("EDIT VERIFICATION", list((edit_results or {}).items()))

        # THE TWO SECTIONS THAT USED TO GO TO SLACK. They came out of the channel by request —
        # both are questions about the APP rather than the site — and they land here instead,
        # because taking them out of Slack was never meant to throw them away. This is the file
        # the report's own pointer line sends people to.
        #
        # WHAT THE SITE SAID, including on the models the app recovered from. That is the part
        # nothing else records: a model that failed once and passed on the retry ends the run as
        # a plain success, so its refusal exists only in the run's event history. Nine of one
        # run's ten failures were retried away and reached nobody.
        try:
            said = _slack.what_the_site_said(history, results) if history else []
            if said:
                body += ["", "WHAT THE SITE SAID", "-" * 18,
                         "Every distinct message from the site this run, including on models "
                         "the app got past.", ""]
                for g in said:
                    who = ", ".join(sorted(n for n in g["models"] if n))
                    # THE SAME FOUR STATES SLACK USED TO SHOW, kept word for word. A message
                    # the site produced and then served nothing for is the most damning of the
                    # four and the easiest to lose in a summary, so it keeps its own wording.
                    if g.get("no_output"):
                        state = "the site called it a success and produced nothing"
                    elif g.get("still_failing") and g.get("recovered"):
                        state = "%d still failing, %d recovered" % (g["still_failing"],
                                                                    g["recovered"])
                    elif g.get("still_failing"):
                        state = "still failing"
                    else:
                        state = "recovered on retry"
                    body.append("%s — %s" % (who, state))
                    body += _wrapped(g["message"], width=88, indent="      ")
        except Exception:
            pass
        # AND ANYTHING MARKEDLY SLOWER THAN ITS OWN HISTORY — the one regression a run cannot
        # see by looking at itself, since every number in it looks reasonable in isolation.
        try:
            changed = _slack.models_that_changed(costs, results) if costs else []
            if changed:
                body += ["", "SLOWER THAN IT USED TO BE", "-" * 25]
                for g in changed:
                    extra = ""
                    if (g.get("credits_now") and g.get("credits_before")
                            and g["credits_now"] != g["credits_before"]):
                        extra = ", credits %s to %s" % (format(g["credits_before"], ","),
                                                        format(g["credits_now"], ","))
                    body.append("%-42s %.0fs -> %.0fs (%.1f x its usual%s)"
                                % (g["name"][:42], g["before"], g["now"], g["ratio"], extra))
        except Exception:
            pass
        # THE RUN IN PLAIN ENGLISH, first thing after the header — the paragraph a teammate
        # reads instead of the tables. Always present when the caller computed one (the
        # template needs no Claude); placed at the top because it is the summary of
        # everything below it.
        if digest:
            head += ["", "THE RUN, IN PLAIN ENGLISH", "-" * 25]
            head += _wrapped(str(digest).strip(), width=88, indent="")
        # AND WHERE EVERY MEDIA FILE CAME FROM. The census used to exist only on the console
        # and died with the process — the standing ask is to check the 25/75 split "after all
        # of the passes are done, when the run is finally over", which needs it in the file.
        if census:
            body += ["", str(census)]
        io.open(path, "w", encoding="utf-8", newline="\n").write("\n".join(head + body) + "\n")
        return path
    except Exception:
        return None
