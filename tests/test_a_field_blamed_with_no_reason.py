"""When the site blames a field and says nothing else, the field goes back to its own default.

REPORTED FROM A REAL RUN, 19 August:

    Patina - Material · 32.0s · Server rejected generation:
    Invalid form configurationValidation failed for field "Strength"

and the question that came with it was the right one — why is this not self-healing?

BECAUSE EVERY OTHER REPAIR READS THE CURE OUT OF THE COMPLAINT. A list to choose from, a number
the message offers, a size it states in pixels. This rejection has none of that: it names the
control and stops. So every branch looked at it and correctly declined, and the model failed the
same way on every attempt with nothing to learn from.

THE CURE IS IN THE SCHEMA, NOT THE SENTENCE. That field is published as "from undefined to 1,
default 0.75" — the site never states a lower bound, so our own randomiser is free to pick a
value the server will not take. A published default is by definition a value the site is willing
to receive, so putting the control back to it asks the same source that just refused us. That is
not guessing; guessing would be inventing a number.

WHAT THIS SUITE IS REALLY FOR is the restraint, and most of it is spent there. A repair that
fires on any rejection mentioning a quoted word would quietly overwrite good values on messages
that were about something else entirely — and it would look like a fix while changing what the
run is testing. So: it must decline when the message DOES say what it wants, decline when the
schema has no default to offer, and never touch a switch.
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


import oa_selfheal as sh                                                # noqa: E402
import oa_model_knowledge as mk                                         # noqa: E402
from oa_current_model import RUN                                        # noqa: E402

print("1. IT RECOGNISES THE SHAPE, AND ONLY THAT SHAPE")

# The exact text off the card, doubled-up wording and all — the site runs the two sentences
# together, and a pattern written against a tidied-up version of it would not match the real one.
REAL = 'Server rejected generation: Invalid form configurationValidation failed for field "Strength"'

for text, want in (
        (REAL, "Strength"),
        ('Validation failed for field Aspect Ratio', "Aspect Ratio"),
        ("Invalid form configuration. Validation failed for field 'Tile Stride'", "Tile Stride"),
        # MESSAGES THAT SAY WHAT THEY WANT must fall to the branches that can answer them.
        ("Please choose either 81 or 85 frames", ""),
        ("The image you uploaded isn't the right size. Please use an image that is "
         "768 pixels wide and 512 pixels tall", ""),
        ("The 'Tile Stride' value needs to be an even number (like 2, 4, or 6).", ""),
        ("We're experiencing a temporary technical issue.", "")):
    got = sh.the_field_the_message_names(text)
    chk("%-52s -> %r" % (text[:52], got), got == want,
        "expected %r — %s" % (want, "a message that names its own cure must be left to the "
                              "branch that can use it, or this overwrites a good value with a "
                              "default and calls it a repair" if not want else
                              "the field name is what the whole repair hangs on"))

print()
print("2. AND IT TAKES THE VALUE FROM THE SITE, NOT FROM THIN AIR")

RUN.model_name = RUN.platform_name = "Patina - Material"
_real_schemas = getattr(mk, "_MODEL_SCHEMAS", None)
mk._MODEL_SCHEMAS = {
    "Patina - Material": {
        "properties": {
            # As the site publishes it: a title that reads like the label, a key that does not.
            "strength": {"type": "number", "title": "Strength", "default": 0.75,
                         "maximum": 1},
            "tile_stride": {"type": "number", "title": "Tile Stride", "default": 4},
            "no_default_here": {"type": "number", "title": "Mystery"},
            "some_switch": {"type": "boolean", "title": "Enhance", "default": True},
        }
    }
}
try:
    chk("the default is found by the label the message used",
        sh.the_value_the_site_itself_suggests("Strength") == 0.75,
        "the message says 'Strength' and the schema calls the key 'strength' — matching only "
        "the key would find nothing on most fields, which is every field with a space in it")
    chk("  and by a label whose key looks nothing like it",
        sh.the_value_the_site_itself_suggests("Tile Stride") == 4,
        "'Tile Stride' against tile_stride is the ordinary case, not the exception")
    chk("  and a field with no default gives nothing rather than a guess",
        sh.the_value_the_site_itself_suggests("Mystery") is None,
        "it invented a value for a control the site is already unhappy about")
    chk("  and a field the schema has never heard of gives nothing",
        sh.the_value_the_site_itself_suggests("Nonesuch") is None,
        "an unknown field returned something, so the match is far too loose")
finally:
    if _real_schemas is not None:
        mk._MODEL_SCHEMAS = _real_schemas

print()
print("3. AND IT IS WIRED IN WHERE IT CANNOT STEAL A BETTER REPAIR")

src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
i_num = src.index("_cure_said = await _heal_a_number_the_error_names(page, e, error_text)")
# BY THE NAME IN THE DISPATCH, not by the shape of the line around it. Three repairs that
# share a shape are dispatched from one list now (the chain is the engine's longest function
# and each new repair lengthened it), so anchoring on "if await …(page, error_text):" made
# this suite fail over a refactor that changed no behaviour at all. The name still has to
# appear in the dispatch, and it still has to appear in the right PLACE — which is what the
# two ordering checks below are really about.
i_new = src.index("_heal_a_field_the_site_would_only_name,")
# ANCHORED ON THE CODE, not on the comment that introduces it. A comment can be
# reworded without changing a thing, and an ordering check that hangs on one is
# measuring the prose. `_clear_secondary_text_fields` IS that last resort.
i_last = src.index("_clear_secondary_text_fields(page)")
chk("the healer calls it", i_new > 0,
    "the branch exists and nothing runs it, which is the state the original pass was deleted in")
chk("  after the branches that read the message", i_num < i_new,
    "it would answer a message that says what it wants with a default instead — a worse repair "
    "than the one that was available, and indistinguishable from a good run afterwards")
chk("  and before the last resort that only clears text", i_new < i_last,
    "that branch fires only on a model's final attempt and can only blank TEXT fields, which "
    "does nothing for a number — putting this after it wastes every earlier attempt")

print()
print("4. AND A SWITCH IS LEFT TO THE PASS THAT UNDERSTANDS SWITCHES")
fn = src[src.index("async def _heal_a_field_the_site_would_only_name"):]
fn = fn[:fn.index("\nasync def ", 10)]
chk("a boolean default is declined here", "isinstance(want, bool)" in fn and "return False" in fn,
    "it would set a switch from this branch, while the prerequisite pass — which knows which "
    "direction a rule runs and refuses to guess — is the thing that should")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
