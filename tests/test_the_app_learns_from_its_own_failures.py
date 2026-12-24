"""The app learns from ITS OWN failures, refuses a wrong answer, and undoes what did not help.

ASKED FOR: "can we also build in a self learning routine for any errors that are on our side after
each run? Activly, automatically, fix our program to be better and not get these error using claude
to facilitate that. Is this something we could build into even the installer version of the app?"

It ships in the installer because the whole loop is DATA: the run already reads these values from
its learning files before it fills a form, so writing one changes the very next attempt. No repo,
no code, nothing to install.

WHAT THIS SUITE IS REALLY FOR is the four things that make an automatic learner safe rather than
frightening, because a learner that teaches the app something WRONG is worse than one that learns
nothing:

  a closed set of levers    Claude picks from a list; an invented action has nowhere to land
  validation                the site's own published schema is the referee for any option, and a
                            number has to be credible before it is written
  our failures only         a site-side failure is never touched — the web team's bugs have to
                            keep failing visibly, which is what this whole app exists for
  verify, then revert       what did not help is taken back out and never tried again

NO CLAUDE IS CALLED HERE. Every answer below is canned, including the malicious and the
malformed, so the suite is fast, free, and can test the answers a real one would rarely give.
That the real thing works was confirmed separately, by hand: 17 seconds, two values learned from
four failures, the site's own hiccup left alone, and the "Could not click Create" left alone
because it needs the app's logic changed rather than a value remembered.
"""

import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_model_knowledge as mk                                        # noqa: E402
import oa_selflearn as sl                                              # noqa: E402
import qa_report as QA                                                # noqa: E402

# ITS OWN FILES. A suite that wrote into the real learning files would be teaching the owner's app
# things out of a test, and the next real run would act on them.
SANDBOX = tempfile.mkdtemp(prefix="otoy_learn_test_")
sl.LEDGER_FILE = os.path.join(SANDBOX, "ledger.json")
mk._learned_constraints_path = lambda: os.path.join(SANDBOX, "learned_constraints.json")
# AND THE HINTS FILE, which is the OTHER place a fix can land — force_local and the pool routing
# live there. Missing this, an earlier run of this suite wrote a real force_local into the app's
# own hints for a model invented in this file. Sandboxing one of two destinations is sandboxing
# neither.
import oa_learning as _learn                                           # noqa: E402
_learn.HINTS_FILE = os.path.join(SANDBOX, "model_hints.json")

# Four failures in the site's own words, one of each kind that matters.
RESULTS = {
    "Luma Ray 2 [I2V]": {
        "status": "failed", "duration": 9.0,
        "error": "The image you uploaded is too large. Please resize it to be no more than "
                 "1920x1920 pixels and try again."},
    "Some Avatar": {
        "status": "failed", "duration": 9.2,
        "error": "Your audio is too short. Please upload an audio file that is at least 5 "
                 "seconds long."},
    "A Site Wobble [I2V]": {
        "status": "failed", "duration": 4.1,
        "error": "We're experiencing a temporary technical hiccup. Please try again in a few "
                 "moments. We apologize for any inconvenience!"},
    "Something Fine": {"status": "success", "duration": 30.0},
}
KNOWN = set(RESULTS)
# One model whose choices the site publishes, so an option can be checked against them.
SCHEMAS = {"Luma Ray 2 [I2V]": {"properties": {
    "resolution": {"title": "Resolution", "enum": ["540p", "720p", "1080p"]}}}}

print("1) IT ONLY LOOKS AT OUR OWN FAILURES")
ours = sl.our_own_failures(RESULTS, QA.whose_problem)
names = [n for n, _ in ours]
chk("the app's own failures are picked up (%d)" % len(ours), len(ours) >= 2)
chk("  and the site's own trouble is left out", "A Site Wobble [I2V]" not in names,
    "the web team's bugs must keep failing visibly — a learner that works around them is "
    "laundering exactly what this app exists to report")
chk("  and a success is not a lesson", "Something Fine" not in names)

print()
print("2) AN ANSWER IS CHECKED BEFORE ANYTHING IS WRITTEN")
CASES = [
    ({"model": "Luma Ray 2 [I2V]", "lever": "image_max_side", "args": {"side": 1920}},
     True, "the site named the ceiling"),
    ({"model": "Nothing Like This", "lever": "image_max_side", "args": {"side": 1920}},
     False, "a model this environment does not have"),
    # PROTECTED TWICE, which is worth knowing: removing the "is this a known lever" check does
    # NOT make this pass, because the dispatch below it is exhaustive and ends in a refusal. A
    # mutation of that one guard is expected not to bite — it is the belt, and the exhaustive
    # dispatch is the braces.
    ({"model": "Luma Ray 2 [I2V]", "lever": "rewrite_the_engine", "args": {}},
     False, "a lever that was invented"),
    ({"model": "Luma Ray 2 [I2V]", "lever": "image_max_side", "args": {"side": 3}},
     False, "a pixel limit of three"),
    ({"model": "Luma Ray 2 [I2V]", "lever": "image_max_side", "args": {"side": "big"}},
     False, "a limit that is not a number"),
    ({"model": "Some Avatar", "lever": "media_min_seconds",
      "args": {"media": "audio", "seconds": 900}}, False, "a nine-hundred-second minimum"),
    ({"model": "Some Avatar", "lever": "media_min_seconds",
      "args": {"media": "text", "seconds": 5}}, False, "text has no length in seconds"),
    ({"model": "Luma Ray 2 [I2V]", "lever": "accepted_options",
      "args": {"field": "Resolution", "options": ["720p", "1080p"]}},
     True, "options the site itself publishes"),
    ({"model": "Luma Ray 2 [I2V]", "lever": "accepted_options",
      "args": {"field": "Resolution", "options": ["8K"]}},
     False, "an option the site does not list"),
    ({"model": "Luma Ray 2 [I2V]", "lever": "accepted_options",
      "args": {"field": "Vibes", "options": ["nice"]}},
     False, "a field the site does not publish"),
]
for fix, want, why in CASES:
    got, said = sl.validate(fix, KNOWN, SCHEMAS, {})
    chk("  %-46s %s" % (why, "accepted" if want else "refused"), got is want,
        "it said %r" % (said,))

print()
print("3) A MALFORMED OR EMPTY ANSWER CHANGES NOTHING")
for text, why in (("", "nothing at all"),
                  ("I would rather not say.", "prose with no JSON in it"),
                  ('{"fixes": "not a list"}', "the wrong shape"),
                  ("{not json at all", "broken JSON")):
    chk("  %-30s yields no fixes" % why, sl.parse_answer(text) == [],
        "it parsed something out of %r" % text[:30])
chk("  and a fenced answer is still read",
    len(sl.parse_answer('```json\n{"fixes": [{"model": "x", "lever": "force_local"}]}\n```')) == 1,
    "a reply wrapped in backticks is the ordinary case, not a reason to discard it")

print()
print("4) IT WRITES WHERE THE RUN READS, AND RECORDS WHAT IT DID")


def canned(_prompt):
    return json.dumps({"fixes": [
        {"model": "Luma Ray 2 [I2V]", "lever": "image_max_side", "args": {"side": 1920},
         "why": "the site named the ceiling"},
        {"model": "Some Avatar", "lever": "media_min_seconds",
         "args": {"media": "audio", "seconds": 5}, "why": "the site named the length"},
        # And one the validator must throw away, mixed in with the good ones.
        {"model": "A Site Wobble [I2V]", "lever": "force_local", "args": {},
         "why": "should never be applied — this failure is the site's"},
    ]})


said = sl.learn_from_this_run(RESULTS, whose=QA.whose_problem, ask=canned,
                              known_models=KNOWN, schemas=SCHEMAS)
learned = sl._read(mk._learned_constraints_path(), {})
chk("the pixel ceiling was written", "/image_max_side" in (learned.get("Luma Ray 2 [I2V]") or {}),
    "nothing was written where the run will read it: %s" % json.dumps(learned)[:120])
chk("  and the clip length too",
    any(k.startswith("/input_audio_min") for k in (learned.get("Some Avatar") or {})),
    json.dumps(learned)[:160])
chk("  and nothing was written for the site's own failure",
    "A Site Wobble [I2V]" not in learned,
    "a site-side failure was worked around, which hides it from the web team")
ledger = sl.load_ledger()
# THE HOLE THIS FOUND, and it is the reason the count is checked rather than just the contents:
# the canned answer above includes a fix for the SITE's failure, and it was applied — the
# validator asked whether the model existed and the lever was known, and nothing asked whose
# failure it was. Two entries, not three, is that guard working.
chk("  each change is recorded with the failure it was meant to cure (%d)" % len(ledger),
    len(ledger) == 2 and all(r.get("cured") and r.get("why") for r in ledger.values()),
    json.dumps(ledger)[:200])
chk("  and the site's own failure is not in the record either",
    not any("Wobble" in k for k in ledger),
    "a fix was applied to a failure that was not the app's — which is how a website bug gets "
    "quietly worked around instead of reported")
chk("  and the report says what happened", any("learned" in s for s in said), said)

print()
print("5) AND WHAT DID NOT HELP IS TAKEN BACK OUT")
# Next run: the picture limit worked; the clip length did not, failing identically.
NEXT = {
    "Luma Ray 2 [I2V]": {"status": "success", "duration": 30.0},
    "Some Avatar": {"status": "failed", "duration": 9.3,
                    "error": "Your audio is too short. Please upload an audio file that is at "
                             "least 5 seconds long."},
}
verdicts = dict((m, what) for m, _lever, what in sl.review_previous(NEXT, QA.whose_problem))
chk("the one that worked is kept", "helped" in (verdicts.get("Luma Ray 2 [I2V]") or ""))
chk("  and the one that did not is undone",
    "did not help" in (verdicts.get("Some Avatar") or ""), verdicts)
left = sl._read(mk._learned_constraints_path(), {})
chk("  its learned value is gone", "Some Avatar" not in left, json.dumps(left)[:160])
chk("  and the one that worked is still there", "Luma Ray 2 [I2V]" in left)
# AND IT IS NEVER TRIED AGAIN, which is what stops a loop.
again, why = sl.validate({"model": "Some Avatar", "lever": "media_min_seconds",
                          "args": {"media": "audio", "seconds": 5}},
                         KNOWN, SCHEMAS, sl.load_ledger())
chk("  and the same idea is refused next time", again is False and "did not help" in why, why)

print()
print("5b) AN UNDO TAKES BACK EXACTLY WHAT THE LEVER WROTE — AND ONLY THAT")
# accepted_options is filed under the REAL label, not a slash key; the old undo swept every slash
# key of the model and never touched the label, so four records read "did not help — taken back
# out" with the value still on disk (2026-09-10). Here the model also carries a slash key the
# engine learned on its own, which the undo must leave alone.
_path = mk._learned_constraints_path()
_data = sl._read(_path, {})
_data["Probe Undo"] = {"/image_max_side": {"max_side": 1024},
                       "sync mode": {"accepts": ["cut_off", "loop"]}}
import environment_config as _env_cfg_mod                                # noqa: E402
_env_cfg_write = _env_cfg_mod.atomic_write_json
_env_cfg_write(_path, _data)
mk._LEARNED_CONSTRAINTS = None
chk("an accepted_options undo removes its own label key",
    sl.undo_fix({"model": "Probe Undo", "lever": "accepted_options",
                 "args": {"field": "sync mode", "options": ["cut_off", "loop"]}}) is True
    and "sync mode" not in (sl._read(_path, {}).get("Probe Undo") or {}),
    json.dumps(sl._read(_path, {}).get("Probe Undo"))[:160])
chk("  and leaves the fact the engine learned on its own",
    "/image_max_side" in (sl._read(_path, {}).get("Probe Undo") or {}),
    json.dumps(sl._read(_path, {}).get("Probe Undo"))[:160])
chk("  and a refused accepted_options is reported as NOT applied",
    sl.apply_fix({"model": "Probe Undo", "lever": "accepted_options",
                  "args": {"field": "Image URL", "options": ["a", "b"]}}) is False,
    "the writer refuses a field that names a file or a location; saying 'applied' put phantom "
    "records in the ledger")

print()
print("5c) 'THE SAME FAILURE' IS THE SAME COMPLAINT, NOT THE SAME FIRST EIGHTY CHARACTERS")
_led = sl.load_ledger()
_led[sl._key("Probe Compare", "image_max_side")] = {
    "model": "Probe Compare", "lever": "image_max_side", "args": {"side": 1024},
    "why": "probe", "outcome": "applied", "applied_at": "2026-09-10T00:00:00",
    "cured": "Server rejected generation: Invalid form configuration. Validation failed for field "
             "\"Aspect Ratio\": not one of the allowed values"}
sl._save_ledger(_led)
_v = dict((m, what) for m, _lever, what in sl.review_previous(
    {"Probe Compare": {"status": "failed", "duration": 3.0,
                       "error": "Server rejected generation: Invalid form configuration. Validation "
                                "failed for field \"Image Size\": must be one of 1024x1024"}},
    QA.whose_problem))
chk("a DIFFERENT refusal sharing the first 80 characters is 'fails differently' — the fix is kept",
    "helped" in (_v.get("Probe Compare") or ""), json.dumps(_v))
_led = sl.load_ledger()
_led[sl._key("Probe Compare 2", "image_max_side")] = {
    "model": "Probe Compare 2", "lever": "image_max_side", "args": {"side": 1024},
    "why": "probe", "outcome": "applied", "applied_at": "2026-09-10T00:00:00",
    "cured": "The image you uploaded is too large. Please resize it to be no more than 1920x1920 pixels."}
sl._save_ledger(_led)
_v = dict((m, what) for m, _lever, what in sl.review_previous(
    {"Probe Compare 2": {"status": "failed", "duration": 3.0,
                         "error": "Server rejected generation: The image you uploaded is too large. "
                                  "Please resize it to be no more than 1920x1920 pixels."}},
    QA.whose_problem))
chk("  while the SAME complaint behind the run's own lead is still 'did not help'",
    "did not help" in (_v.get("Probe Compare 2") or ""), json.dumps(_v))

print()
print("6) WITHOUT CLAUDE IT SAYS SO AND CHANGES NOTHING")
shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(SANDBOX, exist_ok=True)
said = sl.learn_from_this_run(RESULTS, whose=QA.whose_problem, ask=None,
                              known_models=KNOWN, schemas=SCHEMAS)
chk("it reports the failures it could not examine", any("not switched on" in s for s in said),
    said)
chk("  and wrote nothing", not sl._read(mk._learned_constraints_path(), {}))

shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("7) AND THE ENGINE RUNS IT AFTER THE REPORT")
src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the run calls the learner", "_learn_from_our_own_failures(results)" in src)
chk("  after the report is written, not before",
    src.index("write_qa_report(") < src.index("_learn_from_our_own_failures(results)"),
    "the report is the deliverable and must not wait on a learner")
chk("  and it uses the report's own ownership rulebook",
    "whose=_q.whose_problem" in src,
    "a second opinion about whose failure it is would let it act on the site's")
chk("  and hands it THE ASKER, not the (asker, reason) pair",
    "ask=_claude_asker(purpose='failure learning')[0]" in src
    and "ask=_claude_asker()," not in src
    and "ask=_claude_asker(purpose='failure learning')," not in src,
    "the pair is truthy, so it passes the switch check and dies at call time inside a try — "
    "Claude's half of the learning was silently off for an evening exactly this way")

print()
print("8) A BROKEN ASKER IS A REPORT LINE, NEVER A SILENT SKIP")
# The failure mode above, driven for real: a tuple where a function belongs.
said = sl.learn_from_this_run(
    {"M": {"status": "failed", "error": "Your image is too large. Please resize it."}},
    whose=lambda e, **k: ("ours", "named our input"),
    ask=(lambda q: "[]", "a reason riding along"),        # the exact wrong shape
    known_models={"M"})
chk("it says the connection arrived broken", any("BROKEN" in x for x in said), said)
chk("  and blames the wiring, not the switch",
    any("wiring fault" in x for x in said) and not any("not switched on" in x for x in said),
    "somebody reading the report would go flip a switch that was on the whole time")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
