"""What Claude is told about this app before it answers a question about it.

ASKED FOR: "can we intergrade claude into the app more? like a chat bar that shows up that you
can have claude directly interact with the app, maybe use as a full llm and also use this to do
what you are doing right now to learn from and fix app side errors".

THE PART THAT MAKES IT USEFUL IS THE CONTEXT, not the chat box. A chat with no idea what this app
is looking at can only answer general questions, and there is already a place to do that. So
every question is sent with a short, factual account of what the app knows right now: which site
is selected, whether a run is going, how the last run went, what failed and in the site's own
words, and what the app has learned from those failures.

KEPT SMALL ON PURPOSE. A run of 1,147 models produces far more than anyone would want to pay to
send, so this summarises: the failures grouped by their message, not one line per model, and
counts rather than lists wherever a count answers the question. A teammate can always ask for
more detail and the next question carries it.

NOTHING SECRET GOES IN IT. No API key, no Slack token, no password. The account email is already
on screen in the app, so it is not withheld, but nothing is added that a person looking at the
window could not read.

IT DOES NOT ACT. This module builds a prompt and returns an answer; it cannot press Create, queue
a model or change a setting. That line is deliberate — actions need their own confirmation and
their own record, and a chat that can quietly change what a run does is a chat nobody can audit.
"""

import io
import json
import os
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
import environment_config as _ec

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# How much of the conversation goes back with each question. Long enough to follow up ("and the
# other one?"), short enough that a long session does not quietly get expensive.
KEEP_TURNS = 8

# The ceiling on the app's own summary, in characters. A whole run log is megabytes; this is
# about the size of a page.
# THE WHOLE APP, NOT A SUMMARY OF THE LAST RUN.
#
# ASKED FOR AFTER AN ANSWER THAT COULD NOT ANSWER: "Short answer: I can't tell you from what's in
# front of me — the run summary doesn't list your categories or which ones you've already
# covered." The reply was honest and useless, and the facts it wanted were all sitting in files
# the app had already written. "I want it to have full access to my entire app so that it knows
# everything about it."
#
# So the ceiling went up with the amount worth sending. Every section below is read from the
# app's own files, and the order is deliberate: what is happening now, then the catalogue it is
# working through, then what it has learned, then the failures. A budget that truncates takes
# the last of those first.
MAX_CONTEXT = 24000


def _read_json(path, default=None):
    try:
        with io.open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default if default is not None else {}


def _failures_by_message(results):
    """Failures grouped by what the site said, commonest first.

    Grouped rather than listed because that is how the answer is useful: "four models, all told
    the same thing" is a shape a person can act on, and forty separate lines is not.
    """
    groups = {}
    for name, r in (results or {}).items():
        if not isinstance(r, dict) or r.get("status") != "failed":
            continue
        msg = (r.get("error") or "").strip() or "no message recorded"
        groups.setdefault(msg, []).append(name)
    return sorted(groups.items(), key=lambda kv: -len(kv[1]))


def _catalogue_file(env_key):
    """The discovered-model file for this environment, by the app's own naming.

    THE ENVIRONMENT'S OWN FILE FIRST. This used to hand dev the MASTER (models_discovered.json,
    a legacy name), which on 2026-09-10 held 115 models against dev's 1,217 - so the chat
    reasoned about a tenth of the catalogue. environment_config owns the naming."""
    try:
        own = os.path.basename(_ec.models_file_path(env_key or "dev"))
    except Exception:
        own = "models_discovered_%s.json" % (env_key or "dev")
    for candidate in (own, "models_discovered_%s.json" % (env_key or "dev"),
                      "models_discovered.json"):
        path = os.path.join(BASE_DIR, candidate)
        if os.path.exists(path):
            return path
    return None


def _the_catalogue(env_key, results):
    """What this environment holds, by category, and how much of it this run has covered.

    THE FACTS AN ANSWER KEPT ASKING FOR. "which category should I run next" needs the list of
    categories, their sizes, and which models have already been tried — all three of which the
    app writes down and none of which used to be sent. A model's category is the site page it
    lives on, which is why the paths read the way they do.
    """
    path = _catalogue_file(env_key)
    raw = _read_json(path) if path else None
    models = raw if isinstance(raw, list) else ((raw or {}).get("models") or [])
    if not models:
        return []
    tried = {str(n).strip().lower() for n in (results or {})}
    groups = {}
    for m in models:
        if not isinstance(m, dict):
            continue
        cat = (m.get("url_path") or "?").strip("/") or "?"
        g = groups.setdefault(cat, {"total": 0, "tried": 0, "hidden": 0, "popular": 0,
                                    "favorited": 0})
        g["total"] += 1
        if (m.get("name") or "").strip().lower() in tried:
            g["tried"] += 1
        for flag in ("hidden", "popular", "favorited"):
            if m.get(flag):
                g[flag] += 1
    out = ["", "THE CATALOGUE ON THIS ENVIRONMENT (%d model(s), %d categor%s)"
           % (len(models), len(groups), "y" if len(groups) == 1 else "ies"),
           "  A model's category is the page of the site it lives on. 'tried' counts how many "
           "of them", "  appear in the run above, so it is coverage for THIS run rather than "
           "all time."]
    for cat, g in sorted(groups.items(), key=lambda kv: -kv[1]["total"]):
        extra = []
        if g["hidden"]:
            extra.append("%d hidden" % g["hidden"])
        if g["popular"]:
            extra.append("%d popular" % g["popular"])
        if g["favorited"]:
            extra.append("%d starred" % g["favorited"])
        out.append("  %-22s %4d model(s), %d tried in this run%s"
                   % (cat, g["total"], g["tried"],
                      ("  (%s)" % ", ".join(extra)) if extra else ""))
    untouched = [c for c, g in groups.items() if not g["tried"]]
    if untouched:
        out.append("  not touched at all by this run: %s" % ", ".join(sorted(untouched)))
    return out


def app_context(env_key=None, run_log=None, learned=None):
    """A short factual account of what the app is looking at right now.

    Every part is read from a file the app itself wrote, so nothing here is a guess about the
    site or the run — and when a file is missing the section simply says so rather than being
    filled in with something plausible.
    """
    run_log = run_log if run_log is not None else _read_json(
        os.path.join(BASE_DIR, "run_log.json"))
    learned = learned if learned is not None else _read_json(
        os.path.join(BASE_DIR, "learned_constraints.json"))
    lines = []
    lines.append("WHAT THE APP IS DOING")
    lines.append("  environment selected: %s" % (env_key or "unknown"))
    phase = (run_log or {}).get("phase") or "idle"
    lines.append("  run phase: %s" % phase)
    if (run_log or {}).get("start_time"):
        lines.append("  this run started: %s" % run_log["start_time"])

    results = (run_log or {}).get("results") or {}
    if results:
        done = sum(1 for r in results.values()
                   if isinstance(r, dict) and r.get("status") == "success")
        failed = sum(1 for r in results.values()
                     if isinstance(r, dict) and r.get("status") == "failed")
        lines.append("  models tried: %d      succeeded: %d      failed: %d"
                     % (len(results), done, failed))
        groups = _failures_by_message(results)
        if groups:
            lines.append("")
            lines.append("WHAT FAILED, GROUPED BY WHAT THE SITE SAID")
            for msg, names in groups[:14]:
                lines.append("  %d model(s): %s" % (len(names), msg[:200]))
                lines.append("      %s" % ", ".join(sorted(names)[:6])
                             + (" …" if len(names) > 6 else ""))
            if len(groups) > 14:
                lines.append("  …and %d more distinct messages" % (len(groups) - 14))
    else:
        lines.append("  no run results on record yet")

    # THE CATALOGUE, which is what "which category should I run next" is a question about. The
    # run summary above knows how many models were tried and nothing whatever about the 1,150
    # they were drawn from — so an answer could only ever be "I cannot tell from this".
    lines += _the_catalogue(env_key, results)

    if learned:
        lines.append("")
        lines.append("WHAT THE APP HAS LEARNED FROM PAST FAILURES (%d model(s))" % len(learned))
        # The learned file is the thing a data-shaped fix writes into, so what it already holds
        # is the most useful single hint about what kind of fix is possible.
        for name, rec in list(learned.items())[:10]:
            if isinstance(rec, dict):
                lines.append("  %s: %s" % (name, ", ".join(sorted(rec.keys()))[:120]))
    text = "\n".join(lines)
    return text[:MAX_CONTEXT]


# WHAT CLAUDE IS ASKED TO BE. Written out rather than left implied, because the useful answer
# here is a specific kind: this app drives a real website like a person would, and the question
# behind almost every question is "is this the website's problem or ours".
PREAMBLE = """You are helping with OTOY Studio Automation, a Windows app that drives a real
browser against otoy.studio to exercise around 1,150 AI models, so OTOY's web team learns which
ones are broken.

The person asking is the app's owner. They are technically minded but not a programmer: answer in
plain English, no code, no file paths, no function names.

What is most useful:
  * whether a failure is the WEBSITE's or the APP's, and what in the evidence says so
  * for a website failure, what to put in a bug report
  * for an app failure, whether it is the kind that can be fixed by remembering a value (a
    format, a size limit, an accepted option) or the kind that needs the app's own logic changed
  * plain answers to plain questions, including ones not about this app at all

Be brief. If the facts below do not settle something, say which fact is missing rather than
guessing."""


def build_prompt(question, history=None, env_key=None):
    """The whole thing Claude is sent: who it is helping, what the app knows, then the question.

    History is trimmed to the last few turns — enough to follow up, short enough that a long
    afternoon of questions does not quietly become expensive.
    """
    parts = [PREAMBLE, "", app_context(env_key=env_key)]
    for turn in (history or [])[-KEEP_TURNS:]:
        who = "The owner asked" if (turn or {}).get("role") == "user" else "You answered"
        said = ((turn or {}).get("text") or "").strip()
        if said:
            parts.append("")
            parts.append("%s: %s" % (who, said[:1200]))
    parts.append("")
    parts.append("The owner asks: %s" % (question or "").strip())
    return "\n".join(parts)
