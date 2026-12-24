"""An option the site has refused is not offered to that model again.

READ OFF A LIVE RUN. Ideogram v3 (Transparent) publishes this in its own inputSchema:

    rendering_speed  enum ['FLASH', 'TURBO', 'BALANCED', 'QUALITY']  default 'BALANCED'

and its server answers:

    "The rendering speed setting you chose is not valid. Please select one of the
     following options: 'TURBO', 'BALANCED', or 'QUALITY'."

FLASH is advertised and refused. Nothing on our side can know that in advance — the schema is
the only description of the field there is, and it is wrong. The healer picks a valid value and
the retry succeeds, so nothing looks broken; what it costs is one of that model's three attempts,
every run, to be told something the site had already spelled out in full.

So the accept-list is remembered and the filler picks from it on the FIRST attempt. This is the
same shape as the learned numeric limits and lives in the same file, so it survives a restart.

WHAT THIS SUITE IS MOSTLY FOR is making sure it stays narrow. A learned list that leaked to
another field or another model would silently stop offering values that are perfectly valid
there — and that failure looks like nothing at all, because the run still succeeds with whatever
is left. Nothing about a passing run would ever reveal it.
"""

import io
import json
import os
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

# A SANDBOX FILE. learned_constraints.json is load-bearing real data on this machine — 383
# limits across 170 models — and a suite that writes into it is a suite that quietly changes how
# every future run fills its forms.
SANDBOX = tempfile.mkdtemp(prefix="otoy_enum_suite_")
_real_path = mk._learned_constraints_path
mk._learned_constraints_path = lambda: os.path.join(SANDBOX, "learned_constraints.json")

MODEL = "Ideogram v3 (Transparent)"
ACCEPTS = ["TURBO", "BALANCED", "QUALITY"]

try:
    print("1. NOTHING IS ASSUMED BEFORE THE SITE HAS SAID ANYTHING")
    chk("an unlearned field returns None, not an empty list",
        mk.accepted_options_for(MODEL, MODEL, "Rendering Speed") is None,
        "an empty list and 'nothing known' are the same answer, and the first would narrow a "
        "field to nothing on a model that has never been rejected")

    print()
    print("2. AND WHAT THE SITE SAID IS REMEMBERED")
    mk.remember_accepted_options(MODEL, "rendering speed", ACCEPTS)
    got = mk.accepted_options_for(MODEL, MODEL, "Rendering Speed")
    chk("the accept-list comes back", got == ACCEPTS,
        "got %r — the site listed its options in full and we still cannot recall them" % (got,))
    chk("  matched despite the wording differing ('rendering speed' vs 'Rendering Speed')",
        got == ACCEPTS,
        "the message's noun and the schema's title differ in case and spacing on most fields; "
        "an exact match would find nothing almost every time")
    chk("  and it is on disk, not just in memory",
        "accepts" in io.open(mk._learned_constraints_path(), encoding="utf-8").read(),
        "learned in memory only, so the next run is told again — which is the cost this "
        "removes")

    print()
    print("3. AND IT DOES NOT LEAK")
    chk("another field on the same model is unaffected",
        mk.accepted_options_for(MODEL, MODEL, "Aspect Ratio") is None,
        "one field's accept-list narrows another's, so valid values stop being offered and "
        "nothing about a passing run would ever show it")
    chk("another model is unaffected",
        mk.accepted_options_for("Some Other Model", "Some Other Model", "Rendering Speed")
        is None,
        "a rejection on one model silences an option everywhere — the single most damaging way "
        "this could go wrong, and invisible")

    print()
    print("4. AND AN EMPTY OR MISSING LIST IS NEVER RECORDED")
    for bad in (None, [], ""):
        before = io.open(mk._learned_constraints_path(), encoding="utf-8").read()
        mk.remember_accepted_options(MODEL, "some field", bad)
        after = io.open(mk._learned_constraints_path(), encoding="utf-8").read()
        chk("  %r writes nothing" % (bad,), before == after,
            "an empty accept-list was stored, and a field whose learned list is empty can "
            "never be filled again")
    chk("a nameless field writes nothing",
        not mk.remember_accepted_options(MODEL, "", ACCEPTS),
        "a list stored under no label at all, which nothing can look up and nothing can undo")

    print()
    print("5. AND THE FILLER ACTUALLY CONSULTS IT")
    src = io.open(os.path.join(BASE, "oa_form_prefill.py"), encoding="utf-8").read()
    # THE NARROWING MOVED, and it moved because ONE pass doing it was not enough: the failsafe
    # pass runs last and was picking from the raw published list, so a value this store had
    # already recorded as refused came straight back. Both passes now ask one function, which
    # is why this looks for the call rather than for the store's own name.
    i_ask = src.index("the_values_worth_offering(")
    # ANCHORED ON THE CALL, NOT ITS FULL ARGUMENT LIST. Pinning every argument made this
    # suite fail twice for a reason that has nothing to do with what it checks: the setter
    # gained `published=` so a control the page names nothing can be found by the value it is
    # showing, and an anchor that breaks on any new keyword is a tripwire, not a check.
    i_set = src.index("await _ensure_enum_field(page, title, enum")
    chk("the enum filler asks before it picks", i_ask < i_set,
        "it narrows the options after choosing one, which changes nothing at all")
    chk("  and the failsafe pass asks too, since it runs last and wins",
        src.count("the_values_worth_offering(") >= 2,
        "_enforce_schema_enum_selection overwrote a correctly-narrowed value on both Hi3D "
        "models, every attempt, because it read the published list instead")
    pairs = io.open(os.path.join(BASE, "oa_field_pairs.py"), encoding="utf-8").read()
    chk("  and what it asks really does consult this store",
        "accepted_options_for(" in pairs,
        "the shared narrowing must still read what the site has refused before")
    chk("  and only narrows, never widens",
        "for o in values if str(o) in" in pairs,
        "a learned list that ADDS options would offer values the schema never published — "
        "guessing at the site's API rather than reading it")
    heal = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
    chk("and the healer records it when the site lists the options",
        "remember_accepted_options(RUN.model_name" in heal,
        "the site spells out its accept-list and we throw it away, so every run pays the same "
        "wasted attempt")

    # THE TWO ENDS OF THIS WERE NEVER MEETING, and Sync Lipsync v2 and v3 are what it cost.
    #
    # The healer stores under the SUBJECT NOUN it matched the control by — 'mode', out of
    # "The sync mode you entered isn't valid" — and its comment claims that is "a label the
    # filler can find again". The filler looks up by SCHEMA TITLE, "Sync Mode". The run
    # recorded the accept-list three times over and offered the refused value on every
    # attempt of every run, because the two spellings never compared equal.
    print()
    mk._LEARNED_CONSTRAINTS = None
    mk._save_learned_constraint(MODEL, "mode",
                                {"accepts": ["cut_off", "loop", "bounce"]})
    chk("a noun the site used finds the field the schema titles",
        mk.accepted_options_for(MODEL, MODEL, "Sync Mode") == ["cut_off", "loop", "bounce"],
        "'mode' is a whole-word part of 'Sync Mode' — the lesson is about that field")
    chk("...and an unrelated field is not given someone else's lesson",
        mk.accepted_options_for(MODEL, MODEL, "Aspect Ratio") is None)
    # EXACT STILL WINS, so a form carrying both "Mode" and "Sync Mode" keeps them apart when
    # each was learned separately.
    mk._save_learned_constraint(MODEL, "sync mode", {"accepts": ["remap"]})
    chk("an exact match beats the looser one",
        mk.accepted_options_for(MODEL, MODEL, "Sync Mode") == ["remap"])
    # AND A LABEL IS NOT A SUBSET OF ITSELF-PLUS-NOTHING: a stored label with words the
    # title does not have must not match, or every lesson would leak onto every field.
    mk._save_learned_constraint(MODEL, "camera motion mode", {"accepts": ["pan"]})
    chk("a stored label with extra words of its own does not leak",
        mk.accepted_options_for(MODEL, MODEL, "Motion") is None)
finally:
    mk._learned_constraints_path = _real_path

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
