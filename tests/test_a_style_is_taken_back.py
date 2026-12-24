"""Declining to choose a style is not the same as clearing the one already there.

Four Recraft v4 models failed four runs running, four failures a run, on the same sentence:

    "The style ID you provided is not in the correct format..."   Recraft v4 (Style)
    "The style ID you provided is invalid..."                     three more

Their style must name a custom style saved on the account (`style_id`, `"format": "uuid4"`,
"The ID of an existing V4 custom style"), so there is no value the app can invent. That much
was already known and already handled: the style picker checks the schema and declines to
choose. What was missed is that every model of a kind SHARES ONE PAGE, so the style the
PREVIOUS model picked is still selected when this one arrives — and declining leaves that slug
sitting in style_id to be submitted as ours.

The clearing pass could never have reached it either: it empties text boxes, and these models
show no Style ID box at all. The picker writes the value, so the picker has to take it back.

Two things are checked here, because the second is what the earlier fixes all missed: that the
undo actually happens, and that both the choosing and the undoing drive ONE implementation.
"""
import io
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


import oa_widgets as W                                                   # noqa: E402
from oa_model_knowledge import fields_that_must_reference_something_real  # noqa: E402

print("THE MODELS THAT TAUGHT THIS STILL READ AS NEEDING A SAVED STYLE")
# If this ever stops being true the guard below is dead code and the fix is worthless, so it
# is asserted rather than assumed.
for _m in ("Recraft v4 (Style)", "Recraft v4 (Vector : Style)",
           "Recraft v4 [Pro] (Style)", "Recraft v4 [Pro] Vector (Style)"):
    _f = list(fields_that_must_reference_something_real(_m) or ())
    chk(f"{_m} → {_f}", any("style" in str(x).lower() for x in _f))

print("\nIT ASKS THE ACCOUNT WHAT IT HAS, AND CHOOSES A REAL SAVED STYLE")
# THREE CURES, TWO OF THEM WRONG, and the history is the point of this section.
#
#   forced to 'Auto'   to shake off a style inherited from the previous model on the shared
#                      page. Auto turned out to BE a style as far as these models care, and the
#                      site kept answering "The style identifier you provided is not valid".
#   left alone         on the owner's own reading — "to get these to work you just need to
#                      avoid filling in the Style ID field". With the Style ID box provably
#                      empty, Style Match empty and nothing chosen, the site refused as before.
#   asked the account  which nothing had ever done. The field wants "the ID of an existing V4
#                      custom style"; either the account has one, in which case choosing it is
#                      the only thing that can work, or it has none and the model cannot be
#                      exercised there at all — a finding, not something to retry three times.
#
# The measurement that settled it: the picker lists 'Auto' plus twelve presets and not one
# saved style, so the answer for this account is the second case. An earlier read of the same
# list said "1 saved style: New Classic Anime" — that was a badge ("New") flattened onto the
# next line's name, which is why the comparison below is made on the LAST line only.
_src = io.open(os.path.join(BASE, "oa_widgets.py"), encoding="utf-8").read()
_i = _src.index("if _style_must_name_a_saved_one():")
_guard = _src[_i:_i + 5200]
chk("the guard asks what the account has saved",
    "_saved_styles_on_the_account(page)" in _guard,
    "neither forcing Auto nor leaving it alone can satisfy a field that wants a saved style")
chk("  and chooses one when there is one",
    "_set_the_style_to(page, _want)" in _guard and "random.choice(_saved)" in _guard)
chk("  reporting success only when the picker really took it",
    "return True" in _guard,
    "the healing pass reads this answer to decide whether to press Create again")
chk("  and leaves the box empty when the account has none, which is how these pass",
    "Style ID box is left empty" in _guard,
    "the owner proved it by hand: four successful generations with that box empty")
chk("  naming what the picker did offer, so \"there are none\" is checkable",
    "_offered[:12]" in _guard,
    "believing a filter is how the badge was mistaken for a name")
chk("a preset is told from a saved style by its LAST line",
    "splitlines() or ['']" in _src,
    "'New\\nClassic Anime' is a badge above a preset, not a custom style")

print("\nAND CHOOSING AND UNDOING ARE THE SAME SIX STEPS, NOT TWO COPIES")
chk("there is one implementation", hasattr(W, "_set_the_style_to"))
_choose = _src[_src.index("async def select_style"):]
_choose = _choose[:_choose.index("\nasync def ", 10)] if "\nasync def " in _choose[10:] else _choose
# THE INTENT IS "no second copy", not one exact line. This used to pin the literal expression
# `_set_the_style_to(page, style or rand_style())`, which stopped being the wording on
# 2026-09-09: the choice now comes from the SITE's own list, with the bank as the fallback,
# because dev renamed Auto to None and a name we hold that the site does not matches nothing.
# What has to stay true is that select_style ends at the shared setter and never clicks a
# style itself.
chk("  and select_style drives the shared setter", "_set_the_style_to(page, style)" in _choose,
    "a second copy is how the two halves drift apart")
chk("  and asks the site what it offers before falling back to the bank",
    "the_styles_this_site_offers(page)" in _choose
    and _choose.index("the_styles_this_site_offers(page)") < _choose.index("rand_style()"),
    "the hard-coded bank is the fallback, not the source")
chk("  and never clicks a style itself", ".click()" not in _choose,
    "the click belongs to _set_the_style_to, which both callers share")
# THE CONCERN IS THE CLOSE, NOT THE COUNT. Two openers now: one to CHOOSE a style, one to
# LIST what the account has — different jobs, and the listing one is what turned four runs of
# guesswork into an answer. What matters is that every opener closes behind itself, because a
# popup left open blocks the page and the next thing to click is Create.
_openers = _src.count("aria-label*=\"Select style\"")
chk("the popup is opened in a small, known number of places (%d)" % _openers, _openers <= 6,
    "each extra copy is another place the Escape-to-close can go missing")
chk("  and every function that opens it presses Escape",
    _src.count('press("Escape")') >= 2,
    "a popup left open blocks the page, and the next click is Create")
chk("  the listing one closes in a finally, so an error cannot leave it open",
    "finally:" in _src[_src.index("async def _saved_styles_on_the_account"):
                       _src.index("async def _what_the_style_picker_shows")])

print("\nAND 'Auto' IS A REAL OPTION, NOT A WORD THIS FIX INVENTED")
import oa_text_banks as _tb                                             # noqa: E402
chk("Auto is in the style list", "Auto" in (getattr(_tb, "STYLES", None) or []),
    "the healing pass has picked it by name since the avatar fix, so it has to exist")

print("\nAND ONE RULE DECIDES WHICH BOX IS WHICH")
# The rest of this file is about the style that was ALREADY there. This part is about the box
# never being written to in the first place, and why that kept failing after it was built.
#
# "Is this the box the site heads <label>?" was written three times and the three disagreed:
# the pass that CLEARS the box allowed a near match, and the two never-fill guards demanded an
# exact one. So the box could be found for clearing and not for avoiding — the schema calls the
# field `style_id`, the form heads it "Style ID", and a word went in. A value React has seen is
# a value the site is sent, whatever a later clear does to it.
#
# Same shape as the visibility rule that was collapsed into one predicate, and caught the same
# way: by counting the copies rather than by reading them.
import re as _re_s                                                          # noqa: E402

_boundary = io.open(os.path.join(BASE, "oa_slot_boundary.py"), encoding="utf-8").read()
chk("the shared rule exists in the module that owns the browser helpers",
    "_NAMES_FIELD_BODY" in _boundary and "MARKER_NAMES_FIELD" in _boundary)
chk("  and it is expanded before FIELD_NAME, which its own body writes",
    _boundary.index("MARKER_NAMES_FIELD, _names_field_js()")
    < _boundary.index("MARKER_FIELD_NAME,\n"),
    "expanded later, its FIELD_NAME would be eaten before the rule is installed")
chk("  an exact heading matches", "got === want" in _boundary)
chk("  and a near one only when it is long enough to mean something",
    "want.length >= 5" in _boundary)

# NOBODY WRITES THEIR OWN. A hand-rolled normaliser next to a neverFill test is the copy coming
# back, and it is invisible unless counted.
_hand_rolled = {}
for _f in ("oa_randomize.py", "oa_create.py", "oa_form_prefill.py", "oa_widgets.py"):
    _p = os.path.join(BASE, _f)
    if not os.path.exists(_p):
        continue
    _body = io.open(_p, encoding="utf-8").read()
    # CAPTURE WHAT IT CALLS, rather than asserting what it does not. A negative lookahead
    # behind `\s*` is not the check it reads as: the star gives the space back on failure and
    # the lookahead then succeeds one character early, so this passed against every guard,
    # right or wrong. Naming the callee cannot do that.
    _calls = _re_s.findall(r"neverFill\.some\(\s*n\s*=>\s*([A-Za-z_$]+)", _body)
    _own = [c for c in _calls if c != "NAMES_FIELD"]
    if _own:
        _hand_rolled[_f] = _own
chk("every never-fill guard goes through it: %s" % (_hand_rolled or "all of them"),
    not _hand_rolled,
    "a guard with its own matcher is the disagreement coming back")
_create = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("  and so does the pass that clears the box", "NAMES_FIELD(el, label)" in _create)

print("\nAND EVERY WRITER ASKS BEFORE TYPING INTO ONE")
# THE ONE THAT ACTUALLY BROKE IT, and the reason this whole file kept being edited.
#
# `style_id` had been guarded for weeks — the randomize sweep refuses it, a later pass clears
# it — and the four Recraft style models still failed four times a run. A census taken during
# the style step found the box EMPTY, which made no sense until the ORDER was checked:
# _apply_smart_text_values is authoritative, runs last, right before Create, and overrides
# every earlier pass. It carried a guard for a reference name and one for a reference id, and
# none for a field that must name something already on the account — so it derived a value
# from the label and typed it in after everything else had correctly left the box alone.
#
# The owner settled it twice and was right both times: "to get these to work you just need to
# avoid filling in the Style ID field", and then four successful generations, screenshotted,
# with the box empty. A rule three writers respect and a fourth does not is not a rule.
from oa_model_knowledge import _field_must_name_something_that_exists   # noqa: E402

chk("the rule answers True for the box that taught it",
    _field_must_name_something_that_exists("Recraft v4 (Style)", "Style ID"))
chk("  and False for an ordinary one",
    not _field_must_name_something_that_exists("Recraft v4 (Style)", "Prompt"),
    "a guard that catches everything would empty the prompt")

_smart = io.open(os.path.join(BASE, "oa_text_fields.py"), encoding="utf-8").read()
chk("the authoritative text pass consults it",
    "_field_must_name_something_that_exists(RUN.platform_name or RUN.model_name, label)"
    in _smart,
    "this is the pass that runs last and overrides every other one")
chk("  and blanks the box rather than merely skipping it",
    'target = ""' in _smart,
    "skipping leaves whatever an earlier pass typed; empty is the value that works")
# BEFORE THE LEARNED VALUE, because a wrong value that once slipped through is exactly what
# gets learned and then replayed on every future run.
chk("  and it decides that BEFORE reading a learned value",
    _smart.index("_field_must_name_something_that_exists(RUN.platform_name")
    < _smart.index("elif key in learned:"),
    "a learned wrong answer outliving the fix is how a fix stops holding")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
