"""When the site quotes the value it wants but names no field, the schema says which field.

VERBATIM, FROM HeyGen Avatar 4, three attempts in the run of 20 August and that same sentence
every time:

    Your input must be "happy." Please ensure your entry matches exactly.

And the run reported "we could not work out which control the site wanted turned on" — because
there is no control named in it. "Your input" and "your entry" are not field names, so the heal
that works from a named field had nothing to hold and the message fell through to the branch
about dependent switches, which is about something else entirely.

THE SCHEMA KNOWS WHICH FIELD IT IS. HeyGen Avatar 4 has exactly one field whose allowed values
include "happy" — Expression, enum ['default', 'happy'] — so the field the site declined to name
is not ambiguous; it just has to be looked up by its VALUE rather than by its label. Same move
as asking the schema for a default: the answer comes from the source that just refused us.

TWO THINGS HAD TO BE RIGHT, and the second is the one that would have wasted the fix:

  1. Only act when EXACTLY ONE field accepts the value. Two candidates means the sentence
     really is ambiguous, and writing a value into the wrong control is worse than failing
     visibly — the reasoning that keeps every other heal here narrow.

  2. The full stop inside the quotes has to go. The site writes 'must be "happy."' with the
     period inside the quotes, so the value read straight out is `happy.` — and setting the
     field to that fails with the identical message a fourth time. This is the kind of detail
     that makes a correct fix look like a broken one.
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


import oa_selfheal as SH                                               # noqa: E402
from oa_current_model import RUN                                       # noqa: E402

HEYGEN = {"required": ["image_url", "prompt", "voice"],
          "properties": {
              "prompt": {"type": "string", "title": "Prompt"},
              "expression": {"type": "string", "title": "Expression",
                             "enum": ["default", "happy"], "default": "default"},
              "talking_style": {"type": "string", "title": "Talking Style",
                                "enum": ["stable", "expressive"], "default": "stable"},
              "resolution": {"type": "string", "title": "Resolution",
                             "enum": ["360p", "720p", "1080p"], "default": "720p"}}}

MSG = 'Your input must be "happy." Please ensure your entry matches exactly.'


class FakePage:
    """Enough of a page for the heal to reach the setter; the setter itself is spied on."""

    async def evaluate(self, *a, **k):
        return None

    async def wait_for_timeout(self, *a, **k):
        return None

    async def query_selector_all(self, *a, **k):
        return []


async def run_heal(message, schema, page=None):
    """Drive the real heal with a stubbed schema and a spied setter.

    Returns (healed, what_was_set) where what_was_set is a list of (field, options).
    """
    calls = []

    async def spy_set(_page, subj, opts):
        calls.append((subj, list(opts)))
        return True

    real = (SH.schema_for, SH._set_enum_field, SH.remember_accepted_options)
    SH.schema_for = lambda _n: schema
    SH._set_enum_field = spy_set
    SH.remember_accepted_options = lambda *a, **k: None
    try:
        healed = await SH._reactive_self_heal(page or FakePage(), message)
    finally:
        (SH.schema_for, SH._set_enum_field, SH.remember_accepted_options) = real
    return healed, calls


async def main():
    RUN.model_name = "HeyGen Avatar 4"
    RUN.platform_name = "HeyGen Avatar 4"

    print("1. THE REPORTED SENTENCE, HEALED")
    healed, calls = await run_heal(MSG, HEYGEN)
    chk("the heal fired", bool(healed),
        "this is the exact message that failed three times in a row while the answer sat in "
        "the sentence")
    chk("  and it set Expression", any(c[0] == "Expression" for c in calls),
        "it set %r. The schema has exactly one field whose allowed values include happy, so "
        "there is nothing to guess at" % (calls,))
    chk("  to 'happy' with no trailing full stop",
        any(c[1] == ["happy"] for c in calls),
        "it tried %r. The site writes the period INSIDE the quotes, so a value taken straight "
        "from between them is 'happy.' — and that fails with the identical message, which "
        "would make this whole fix look broken" % (calls,))

    print()
    print("2. AND IT REFUSES TO GUESS WHEN THE VALUE IS AMBIGUOUS")
    # Two fields accepting the same value means the sentence really is ambiguous. Writing into
    # the wrong control is worse than failing visibly.
    ambiguous = {"properties": {
        "expression": {"title": "Expression", "enum": ["default", "stable"]},
        "talking_style": {"title": "Talking Style", "enum": ["stable", "expressive"]}}}
    healed2, calls2 = await run_heal('Your input must be "stable." Please match exactly.',
                                     ambiguous)
    chk("nothing was set when two fields accept the value",
        not any(c[1] == ["stable"] for c in calls2),
        "it picked one of two equally plausible fields (%r) — a wrong write into a control the "
        "site is already unhappy about is the failure mode every heal here is built to avoid"
        % (calls2,))

    print()
    print("3. AND IT DOES NOT FIRE ON A SENTENCE THAT QUOTES SOMETHING ELSE")
    # The narrowness is the whole safety margin: a quoted word in an unrelated message must
    # not be treated as a value to write somewhere.
    unrelated = 'We couldn\'t access "your image" from that link. Please check the URL.'
    _, calls3 = await run_heal(unrelated, HEYGEN)
    chk("an unrelated quoted phrase sets nothing",
        not any(c[1] and c[1][0] in ("your image", "happy") for c in calls3),
        "it wrote %r off a message that was about a broken link" % (calls3,))

    print()
    print("4. AND A VALUE NO FIELD ACCEPTS IS LEFT ALONE")
    _, calls4 = await run_heal('Your input must be "elated." Please match exactly.', HEYGEN)
    chk("a value outside every enum sets nothing",
        not any("elated" in (c[1] or []) for c in calls4),
        "it invented a place to put a value the model does not accept (%r)" % (calls4,))


import asyncio                                                         # noqa: E402
asyncio.run(main())

# AND THE REAL SCHEMA, not only the hand-written one above — because the fix is only worth
# anything if the live catalogue actually has one field accepting "happy" for this model.
print()
print("5. AGAINST THE REAL CATALOGUE")
import json                                                            # noqa: E402
CFG = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation",
                   "model_schemas.json")
if not os.path.exists(CFG):
    CFG = os.path.join(BASE, "model_schemas.json")
if os.path.exists(CFG):
    real = json.load(io.open(CFG, encoding="utf-8")).get("HeyGen Avatar 4") or {}
    props = real.get("properties") or {}
    hits = [(sp.get("title") or k) for k, sp in props.items()
            if isinstance(sp, dict) and "happy" in [str(o).strip().lower()
                                                    for o in (sp.get("enum") or [])]]
    chk("exactly one real field accepts 'happy' (%s)" % (hits,), len(hits) == 1,
        "the live schema disagrees with the premise of the fix — if no field accepts it the "
        "heal can never fire, and if two do it will correctly refuse to guess forever")
else:
    print("  SKIP  no schema cache on this machine to check against")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
