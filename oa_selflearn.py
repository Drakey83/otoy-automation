"""After a run, teach the app what its OWN failures taught — and undo what did not help.

ASKED FOR: "can we also build in a self learning routine for any errors that are on our side after
each run? Activly, automatically, fix our program to be better and not get these error using claude
to facilitate that. Is this something we could build into even the installer version of the app?"

Yes to the installer, and here is the honest boundary of it. There are two kinds of fix:

    A VALUE the app can remember   how big a picture may be, how long a clip must be, which
                                   options a field accepts, which pool a model needs, whether to
                                   avoid the site's own file picker. The run already reads all of
                                   these from its learning files before it fills a form, so
                                   writing one changes the very next attempt. No code, no repo,
                                   nothing to install — this is what runs on a teammate's machine.
    THE APP'S REASONING            a slot chooser asking the wrong question, a picker that gives
                                   up instead of falling back. Those change how the app THINKS
                                   and proving such a change safe is what the test suites are
                                   for. This module never attempts one; it writes the diagnosis
                                   into the report instead, which is the queue back to the repo.

WHAT KEEPS IT SAFE, and every one of these is load-bearing:

  A CLOSED SET OF LEVERS. Claude cannot propose an action; it chooses from the list below, each
  of which maps to a writer this app already used before any of this existed. An idea outside the
  list has nowhere to land, so a confident wrong answer is inert rather than dangerous.

  VALIDATED BEFORE IT IS WRITTEN. A number has to be inside a sane range; an option has to be one
  the site's own schema lists for that field; a model has to be one this environment has. The
  schema is the referee, not the answer's confidence.

  ONLY FOR OUR OWN FAILURES. A site-side failure is never touched. The standing rule in this
  project is that the website's bugs must keep failing visibly for the web team, and a learner
  that quietly worked around them would be laundering exactly what the app exists to report.

  VERIFY, THEN KEEP OR REVERT. Everything written is recorded with the failure it was meant to
  cure. If that model fails the same way again on a later run, the change is taken back out and
  marked as no help, so it is never tried again. A learner that teaches the app something WRONG
  is worse than one that learns nothing, and this is the part that makes the difference.

  AND IT ASKS ONCE. One question per run, carrying every app-side failure together — not one per
  model. The credits switch governs it, like everything else automated here.
"""

import io
import json
import os
import time

# AT THE TOP, NOT INSIDE THE FUNCTIONS. These were deferred to keep this module a leaf, and the
# structural gate was right to object: nothing here is imported by any of them, so the graph
# stays acyclic and there is no cycle for a deferred import to dodge. The rule in CLAUDE.md says
# a deferred import between modules is a smell rather than a tool, and this is what it means.
import claude_help as _ch
import environment_config as _env_cfg
import oa_learning as _learn
import oa_model_knowledge as _mk
from oa_current_model import _the_same_rejection

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# THE LEDGER: what was learned, why, and what became of it. Its own file rather than a corner of
# the learning files, because this is the record of the LEARNER — a reader has to be able to see
# what was changed automatically, separately from everything the app worked out for itself.
LEDGER_FILE = os.path.join(BASE_DIR, "self_learning_ledger.json")

# HOW MANY AT ONCE. A run of 1,147 models can produce a long list of app-side failures, and
# writing forty learned values off one answer is not learning, it is a guess at scale.
MAX_PER_RUN = 8


# ── THE CLOSED SET OF LEVERS ────────────────────────────────────────────────────────────────
#
# Each entry: what it means in plain words, and what the value has to look like. The words are
# what Claude is shown; the shape is what the validator enforces. Nothing else is accepted.
LEVERS = {
    "image_max_side": {
        "means": "this model refuses pictures bigger than N pixels on a side; remember N and "
                 "send a copy inside it",
        "needs": {"side": "a whole number of pixels between 64 and 8192"},
    },
    "media_min_seconds": {
        "means": "this model refuses a clip shorter than N seconds; remember N and pick or "
                 "build a longer one",
        "needs": {"media": "'audio' or 'video'", "seconds": "a number between 0.5 and 120"},
    },
    "prefer_smallest": {
        "means": "this model said an upload was too big without saying how big is allowed; "
                 "always send the smallest file in the pool",
        "needs": {"media": "'image', 'audio' or 'video'"},
    },
    "accepted_options": {
        "means": "this model refused a choice and named the ones it does accept for a field; "
                 "remember only those",
        "needs": {"field": "the field's label as the site writes it",
                  "options": "the list of values the site said it accepts"},
    },
    "needs_pool": {
        "means": "this model needs a particular kind of subject: a clear upper body, or a clip "
                 "with audible speech",
        "needs": {"which": "'needs_body' or 'needs_speech'"},
    },
    "force_local": {
        "means": "this model rejected a file from the site's own library; always upload one of "
                 "ours instead",
        "needs": {},
    },
}


def _read(path, default):
    try:
        with io.open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def load_ledger():
    got = _read(LEDGER_FILE, {})
    return got if isinstance(got, dict) else {}


def _save_ledger(ledger):
    """Written through the app's own atomic writer, so a lost write cannot lose the record."""
    try:
        _env_cfg.atomic_write_json(LEDGER_FILE, ledger)
        return True
    except Exception:
        return False


def _key(model, lever):
    return "%s :: %s" % (model, lever)


# ── WHAT TO ASK ABOUT ───────────────────────────────────────────────────────────────────────
def our_own_failures(results, whose):
    """The failures this run decided were the APP's, as (model, message) pairs.

    `whose` is passed in rather than imported so this module stays a leaf and the report's
    rulebook remains the single place that decides ownership — the same rulebook that writes the
    two lists a person reads.
    """
    out = []
    for name, r in (results or {}).items():
        if not isinstance(r, dict) or r.get("status") != "failed":
            continue
        msg = (r.get("error") or "").strip()
        if not msg:
            continue
        try:
            owner, _why = whose(msg, seconds=r.get("duration"))
        except Exception:
            continue
        if owner == "ours":
            out.append((name, msg))
    return out


def build_question(failures, schemas=None):
    """The one question a run asks: which of these can the app fix by remembering something.

    THE ANSWER'S SHAPE IS DICTATED, not requested politely. A free-text answer would have to be
    interpreted, and interpreting is where a wrong fix gets in.
    """
    lines = [
        "You are helping an app that drives a real website to exercise AI models. Some models "
        "failed because of something the APP did — the wrong file, a value the model does not "
        "accept, a picture too large. The app can remember things about a model and act on them "
        "next time, but it can only remember the kinds of thing listed below.",
        "",
        "THE ONLY THINGS IT CAN REMEMBER:",
    ]
    for name, spec in LEVERS.items():
        needs = ", ".join("%s (%s)" % (k, v) for k, v in spec["needs"].items()) or "nothing else"
        lines.append("  %-20s %s" % (name, spec["means"]))
        lines.append("  %-20s needs: %s" % ("", needs))
    lines += [
        "",
        "THE FAILURES, each with the site's exact words:",
    ]
    for model, msg in failures:
        lines.append("  %s" % model)
        lines.append("      %s" % msg[:300])
        spec = (schemas or {}).get(model) or {}
        enums = []
        for field, fs in (spec.get("properties") or {}).items():
            # ASK ONCE AND USE THE ANSWER. The condition was moved to the shared reader and the
            # body left on fs["enum"], which a nullable enum does not have — it lives under
            # anyOf — so every model written that way raised KeyError('enum') and took the whole
            # post-run learning pass down with it.
            _vals = _mk.the_enum_a_field_publishes(fs) if isinstance(fs, dict) else []
            if _vals:
                enums.append("%s: %s" % (fs.get("title") or field,
                                         ", ".join(str(e) for e in _vals[:8])))
        if enums:
            lines.append("      the site says this model's choices are: %s" % "; ".join(enums[:4]))
    lines += [
        "",
        "Reply with JSON and nothing else: a list under \"fixes\". Each item is",
        '  {"model": "<exactly as written above>", "lever": "<one from the list>",',
        '   "args": {...}, "why": "<one sentence>"}',
        "Include an item ONLY where the site's own words say what the answer is. Leave a failure "
        "out if it needs the app's logic changed rather than a value remembered — those are "
        "reported to the developer instead, and a guess here is worse than nothing.",
    ]
    return "\n".join(lines)


def parse_answer(text):
    """The fixes out of Claude's reply, or an empty list. Never raises.

    TOLERANT OF THE WRAPPING, strict about the content: a reply may arrive fenced in backticks or
    with a sentence in front of it, and that is not worth discarding an answer over. What is not
    tolerated is anything that fails validation below.
    """
    if not text:
        return []
    body = str(text).strip()
    if "```" in body:
        parts = [p for p in body.split("```") if "{" in p]
        if parts:
            body = parts[0]
            if body.lstrip().lower().startswith("json"):
                body = body.lstrip()[4:]
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        return []
    try:
        got = json.loads(body[start:end + 1])
    except ValueError:
        return []
    fixes = got.get("fixes") if isinstance(got, dict) else None
    return [f for f in (fixes or []) if isinstance(f, dict)]


# ── VALIDATION: THE SCHEMA IS THE REFEREE ───────────────────────────────────────────────────
def validate(fix, known_models, schemas=None, ledger=None, ours=None):
    """(ok, why). Nothing is written until this says yes.

    EVERY REASON HERE IS A REAL WAY AN ANSWER GOES WRONG: a model that does not exist in this
    environment, a lever that was invented, a number outside anything sensible, an option the
    site's own schema does not list, or a fix already tried and found not to help.
    """
    model = str(fix.get("model") or "").strip()
    lever = str(fix.get("lever") or "").strip()
    args = fix.get("args") if isinstance(fix.get("args"), dict) else {}
    if not model or model not in known_models:
        return False, "no model of that name in this environment"
    # THE FAILURE HAS TO BE OURS. The question only describes our own failures, but an answer can
    # name any model it likes — and this module's own suite caught it applying a fix to a model
    # whose failure was the SITE's, which is the one thing it must never do: a site-side failure
    # worked around is a bug the web team never hears about. `ours` is the list the report's
    # rulebook produced, so this cannot drift from the two lists a person reads.
    if ours is not None and model not in ours:
        return False, "that failure was not the app's, so it is not the app's to work around"
    if lever not in LEVERS:
        return False, "not something the app knows how to remember"
    if (ledger or {}).get(_key(model, lever), {}).get("outcome") == "did not help":
        return False, "tried before and it did not help"

    if lever == "image_max_side":
        try:
            side = int(args.get("side"))
        except (TypeError, ValueError):
            return False, "the pixel limit is not a whole number"
        if not (64 <= side <= 8192):
            return False, "a pixel limit of %d is not credible" % side
        return True, "pictures no larger than %dx%d" % (side, side)

    if lever == "media_min_seconds":
        media = str(args.get("media") or "").lower()
        if media not in ("audio", "video"):
            return False, "only audio or video have a length"
        try:
            secs = float(args.get("seconds"))
        except (TypeError, ValueError):
            return False, "the length is not a number"
        if not (0.5 <= secs <= 120):
            return False, "a minimum of %s seconds is not credible" % secs
        return True, "%s of at least %.1fs" % (media, secs)

    if lever == "prefer_smallest":
        media = str(args.get("media") or "").lower()
        if media not in ("image", "audio", "video"):
            return False, "not a kind of file this app uploads"
        return True, "the smallest %s in the pool" % media

    if lever == "needs_pool":
        which = str(args.get("which") or "")
        if which not in ("needs_body", "needs_speech"):
            return False, "not a pool this app keeps"
        return True, which.replace("_", " ")

    if lever == "force_local":
        return True, "always our own file, never the site's library"

    if lever == "accepted_options":
        field = str(args.get("field") or "").strip()
        options = [str(o) for o in (args.get("options") or []) if str(o).strip()]
        if not field or not options:
            return False, "no field or no options"
        # THE SITE'S OWN SCHEMA DECIDES. This is the check that stops an invented option being
        # written as fact: every value has to appear in what the site published for that field.
        spec = (schemas or {}).get(model) or {}
        allowed = None
        for key, fs in (spec.get("properties") or {}).items():
            _vals = _mk.the_enum_a_field_publishes(fs) if isinstance(fs, dict) else []
            if not _vals:
                continue
            label = str(fs.get("title") or key).strip().lower()
            if label == field.lower() or label.replace("_", " ") == field.lower():
                allowed = [str(e) for e in _vals]
                break
        if allowed is None:
            return False, "the site publishes no choices for a field called %r" % field
        unknown = [o for o in options if o not in allowed]
        if unknown:
            return False, "the site does not list %s for %r" % (", ".join(unknown[:3]), field)
        return True, "%s accepts %s" % (field, ", ".join(options[:4]))

    return False, "unhandled lever"


# ── APPLYING, THROUGH THE WRITERS THE APP ALREADY USED ──────────────────────────────────────
def apply_fix(fix):
    """Write it where the run reads it. True if it landed. Never raises.

    EVERY BRANCH CALLS SOMETHING THAT EXISTED BEFORE THIS MODULE DID. That is the point: this
    adds no new way to change the app's behaviour, it only reaches the same levers the app
    already pulled for itself when the site happened to word a rejection in a way it recognised.
    """
    model = str(fix.get("model") or "")
    lever = str(fix.get("lever") or "")
    args = fix.get("args") if isinstance(fix.get("args"), dict) else {}
    try:
        if lever == "image_max_side":
            _mk._learn_image_max_side(model, int(args["side"]))
            return True
        if lever == "media_min_seconds":
            _mk._learn_input_media_min(model, str(args["media"]).lower(), float(args["seconds"]))
            return True
        if lever == "prefer_smallest":
            _mk._learn_prefer_smallest(model, str(args["media"]).lower())
            return True
        if lever == "accepted_options":
            # THE WRITER'S OWN ANSWER. remember_accepted_options refuses in three guarded
            # cases (no field, a field that names a file or a location, a field that must
            # name something real on the account); saying "applied" for a refusal put four
            # phantom records in the ledger that review_previous later "took back out".
            return bool(_mk.remember_accepted_options(model, str(args["field"]),
                                                      [str(o) for o in args["options"]]))
        if lever in ("needs_pool", "force_local"):
            # THESE TWO LIVE IN THE HINTS FILE, which is where the media pickers read them at the
            # start of every run. Written through the app's own hints writer so the atomic-write
            # behaviour and the file's shape stay in one place.
            hints = _learn.load_hints() or {}
            entry = hints.setdefault(model, {})
            if lever == "force_local":
                entry["force_local"] = True
                # STAMPED, or the latch is stillborn: an un-timestamped force_local
                # reads as the pre-2026-08-22 poisoned era and expires on sight
                # (see _force_local_still_stands). Claude's lever gets the same
                # one-week life as the engine's own latch, and the same paper trail.
                import time as _t
                entry["force_local_at"] = _t.time()
                entry["force_local_because"] = "Claude self-learn lever"
                _learn.remember_for_this_session("force_local", model)
            else:
                which = str(args["which"])
                entry[which] = True
                _learn.remember_for_this_session(which, model)
            _learn.save_hints(hints)
            return True
    except Exception as e:
        print("  [learn] could not apply %s for %r: %s" % (lever, model, str(e)[:60]))
    return False


def _keys_this_lever_writes(model, lever, args):
    """The learned-constraints key(s) a lever writes - the same derivation the writer uses,
    so an undo removes what an apply put there and nothing beside it."""
    media = str(args.get("media") or "").lower()
    if lever == "image_max_side":
        return [_mk._MAX_SIDE_KEY]
    if lever == "media_min_seconds":
        return [_mk._INPUT_MEDIA_LEARN_KEY.format(mt=media)]
    if lever == "prefer_smallest":
        return [_mk._PREFER_SMALL_KEY.format(mt=media)]
    if lever == "accepted_options":
        field = str(args.get("field") or "")
        options = [str(o) for o in (args.get("options") or [])]
        label = _mk._the_label_this_model_really_uses(model, field, options) or field
        return [label.strip().lower()]
    return []


def undo_fix(fix):
    """Take a learned value back out, for one that did not help. True if it was removed."""
    model = str(fix.get("model") or "")
    lever = str(fix.get("lever") or "")
    args = fix.get("args") if isinstance(fix.get("args"), dict) else {}
    try:
        # EXACTLY THE KEY THIS LEVER WROTE, and nothing else. This used to pop force_local,
        # needs_body AND needs_speech whatever the lever, and every slash-prefixed constraint
        # of the model - facts the engine had learned on its own - while the one lever whose
        # key is a REAL label (accepted_options) was not touched at all: four records read
        # "did not help - taken back out" with the value still on disk (2026-09-10).
        if lever in ("needs_pool", "force_local"):
            hints = _learn.load_hints() or {}
            entry = hints.get(model) or {}
            if lever == "force_local":
                for field in ("force_local", "force_local_at", "force_local_because"):
                    entry.pop(field, None)
            else:
                entry.pop(str(args.get("which") or ""), None)
            _learn.save_hints(hints)
            return True
        path = _mk._learned_constraints_path()
        data = _read(path, {})
        entry = data.get(model) or {}
        for field in _keys_this_lever_writes(model, lever, args):
            entry.pop(field, None)
        if entry:
            data[model] = entry
        else:
            data.pop(model, None)
        _env_cfg.atomic_write_json(path, data)
        return True
    except Exception as e:
        print("  [learn] could not undo %s for %r: %s" % (lever, model, str(e)[:60]))
    return False


# ── THE VERIFY STEP, WHICH IS WHAT MAKES IT TRUSTWORTHY ─────────────────────────────────────
def review_previous(results, whose):
    """Judge what was learned last time against what happened this time.

    KEPT if the model no longer fails that way. TAKEN BACK OUT if it fails the same way again —
    and marked, so the same idea is never tried twice. Anything not tried this run is left alone
    rather than judged on silence.
    """
    ledger = load_ledger()
    if not ledger:
        return []
    verdicts = []
    for rec in list(ledger.values()):
        if rec.get("outcome") not in (None, "", "applied"):
            continue
        model = rec.get("model")
        r = (results or {}).get(model)
        if not isinstance(r, dict):
            continue                      # not tried this run: no evidence either way
        if r.get("status") == "success":
            rec["outcome"] = "helped"
            rec["confirmed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            verdicts.append((model, rec.get("lever"), "helped"))
            continue
        # THE SAME COMPLAINT, not the same first eighty characters: five distinct "Invalid form
        # configuration. Validation failed for field ..." refusals share one 80-char prefix,
        # so a fix that helped was judged "did not help" and blacklisted. The engine already
        # owns this comparison (oa_current_model._the_same_rejection strips the run's own lead
        # and compares the site's sentence).
        same = _the_same_rejection(r.get("error"), rec.get("cured"))
        if same:
            rec["outcome"] = "did not help"
            rec["reverted_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            undo_fix(rec)
            verdicts.append((model, rec.get("lever"), "did not help — taken back out"))
        else:
            # A different failure means the first one was cured; the new one is its own question.
            rec["outcome"] = "helped"
            rec["confirmed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            verdicts.append((model, rec.get("lever"), "helped (it fails differently now)"))
    if verdicts:
        _save_ledger(ledger)
    return verdicts


# ── THE WHOLE THING, AS THE ENGINE CALLS IT ─────────────────────────────────────────────────
def answer_queued_questions(ask, known_models=None, schemas=None):
    """Drain a few questions saved while Claude was unreachable. Returns lines for the report.

    THE OTHER HALF OF "not make the same mistakes twice no matter if … connected to Claude"
    (owner, 2026-08-23): an unknown rejection on a machine that could not ask still left its
    QUESTION behind (claude_help.queue_question). The next run that can ask answers up to
    three of them here — ownership first, only app-side mistakes become lessons, and every
    lesson goes through the same validate/apply/ledger path as the live learner, so the
    review-and-revert cycle owns these too. Never raises."""
    applied_any = False
    said = []
    try:
        pending = _ch.pending_questions("selfheal")
        if not pending:
            return said
        if not callable(ask):
            said.append("  %d saved question(s) are still waiting for a run that can ask "
                        "Claude." % len(pending))
            return said
        ledger = load_ledger()
        drained = 0
        for q in reversed(pending):          # freshest first
            if drained >= 3:
                break
            p = q.get("payload") or {}
            model = str(p.get("model") or "")
            error = str(p.get("error") or "")
            fields = p.get("fields") or []
            if not (model and error):
                _ch.resolve_question("selfheal", q.get("key"))
                continue
            drained += 1
            flines = []
            for f in fields[:24]:
                line = "- " + str(f.get("name") or "")[:60]
                line += _ch.choices_line(f.get("options"))
                flines.append(line)
            prompt = (
                "A previous automated run failed and could not ask you at the time. The model "
                f"'{model}' was rejected with:\n\n  {error[:500]}\n\n"
                "The form's fields were:\n" + "\n".join(flines) + "\n\n"
                "First decide WHOSE mistake this was. It is the APP's only when the message "
                "clearly complains about a value the app chose in a listed field; anything "
                "else is the SITE's own failure, which the app exists to surface, never fix.\n\n"
                "Answer with ONLY one JSON object:\n"
                '  {"whose": "site", "why": "<one sentence>"}\n'
                "or\n"
                '  {"whose": "app", "lever": "accepted_options", '
                '"args": {"field": "<field name>", "options": ["<value>"]}, '
                '"why": "<one sentence>"}\n'
                "(other levers allowed: image_max_side {side}, media_min_seconds "
                "{media, seconds}, prefer_smallest {media})"
            )
            answer = ask(prompt)
            if not answer:
                said.append("  a saved question about %s got no answer — it stays queued."
                            % model)
                drained -= 1
                break                        # the route is down; stop burning the budget
            v = _ch.parse_one_json_object(answer)
            if not v:
                said.append("  a saved question about %s came back unusable — dropped." % model)
                _ch.resolve_question("selfheal", q.get("key"))
                continue
            if v.get("whose") != "app":
                said.append("  %s — Claude judged the saved failure the WEBSITE's "
                            "(%s); nothing changed, it stays visible."
                            % (model, str(v.get("why") or "")[:80]))
                _ch.resolve_question("selfheal", q.get("key"))
                continue
            fix = {"model": model, "lever": str(v.get("lever") or ""),
                   "args": v.get("args") if isinstance(v.get("args"), dict) else {},
                   "why": str(v.get("why") or "")}
            ok, why = validate(fix, known_models or {model}, schemas, ledger, ours={model})
            # THE FORM'S OWN CHOICES AS A SECOND REFEREE: with no schema snapshot every
            # accepted_options fix dies at validate (its referee is empty) — but the queued
            # question CARRIES the choices the form itself displayed, which is the same
            # ground truth. Accept when Claude's value is verbatim one of them.
            if not ok and fix["lever"] == "accepted_options":
                fld = str((fix["args"] or {}).get("field") or "").lower()
                opts = [str(o) for o in (fix["args"] or {}).get("options") or []]
                shown = next((f.get("options") or [] for f in fields
                              if fld and fld in str(f.get("name") or "").lower()), [])
                if opts and shown and all(
                        any(o.lower() == s.lower() for s in shown) for o in opts):
                    ok, why = True, "the form's own displayed choices confirm it"
            if not ok:
                said.append("  %s — the saved question's fix was refused: %s" % (model, why))
                _ch.resolve_question("selfheal", q.get("key"))
                continue
            if apply_fix(fix):
                applied_any = True
                ledger[_key(model, fix["lever"])] = {
                    "model": model, "lever": fix["lever"], "args": fix["args"],
                    "why": fix["why"][:200], "cured": error[:200],
                    "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "outcome": "applied",
                }
                said.append("  %s — a failure from an offline run became a lesson: %s (%s)"
                            % (model, fix["lever"], fix["why"][:80]))
            else:
                said.append("  %s — the saved fix could not be written" % model)
            _ch.resolve_question("selfheal", q.get("key"))
        if applied_any:                      # not "does a line contain the word lesson"
            _save_ledger(ledger)
    except Exception as e:
        said.append("  the saved-question pass could not finish (%s)" % str(e)[:80])
    return said


def learn_from_this_run(results, whose, ask, known_models, schemas=None):
    """One question, validated answers, written down, recorded. Returns lines for the report.

    NEVER RAISES and never blocks a run: this happens after everything is submitted and
    confirmed, and a learner that could break a finished run would be a poor trade.
    """
    said = []
    try:
        verdicts = review_previous(results, whose)
        for model, lever, what in verdicts:
            said.append("  %s — %s: %s" % (model, lever, what))

        failures = our_own_failures(results, whose)
        if not failures:
            return said
        # A BROKEN ASKER IS SAID OUT LOUD, not died on quietly. The engine's asker grew into a
        # (ask, why-not) pair and one call site kept passing the whole pair here; a tuple is
        # truthy, so it sailed past the switch check and blew up at call time — inside the
        # outer try, so Claude's half of the learning was simply OFF, with nothing anywhere
        # saying so, until the owner noticed the answers were not improving and said so in
        # capitals. Anything that reaches this point not callable is a wiring fault worth a
        # line in the report, never a silent skip.
        if ask is not None and not callable(ask):
            said.append("  %d of our own failures went unexamined — Claude's connection "
                        "arrived BROKEN (not something that can be asked). This is a wiring "
                        "fault in the app, not a switched-off Claude." % len(failures))
            return said
        if not ask:
            said.append("  %d of our own failures went unexamined — Claude is not switched on "
                        "for runs, so nothing was asked and nothing was changed."
                        % len(failures))
            return said

        answer = ask(build_question(failures[:MAX_PER_RUN * 2], schemas))
        fixes = parse_answer(answer)
        if not fixes:
            said.append("  %d of our own failures were put to Claude and nothing came back that "
                        "the app could act on." % len(failures))
            return said

        ledger = load_ledger()
        applied = 0
        for fix in fixes:
            if applied >= MAX_PER_RUN:
                said.append("  (stopping at %d changes for one run)" % MAX_PER_RUN)
                break
            ok, why = validate(fix, known_models, schemas, ledger,
                               ours={n for n, _m in failures})
            model = str(fix.get("model") or "")
            lever = str(fix.get("lever") or "")
            if not ok:
                said.append("  %s — %s: not applied, %s" % (model or "?", lever or "?", why))
                continue
            if not apply_fix(fix):
                said.append("  %s — %s: could not be written" % (model, lever))
                continue
            applied += 1
            cured = next((m for n, m in failures if n == model), "")
            ledger[_key(model, lever)] = {
                "model": model, "lever": lever, "args": fix.get("args") or {},
                "why": str(fix.get("why") or "")[:200],
                "cured": cured[:200],
                "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "outcome": "applied",
            }
            said.append("  %s — learned: %s (%s)" % (model, why, str(fix.get("why") or "")[:80]))
        if applied:
            _save_ledger(ledger)
            said.append("  %d change(s) will take effect on the next run, and each will be kept "
                        "or taken back out depending on whether that model still fails the same "
                        "way." % applied)
    except Exception as e:
        said.append("  the learning pass could not finish (%s)" % str(e)[:80])
    return said
