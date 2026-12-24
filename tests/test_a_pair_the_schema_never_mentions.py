"""Two fields the site will not take together, when its schema never says so.

Wan v2.7 [I2V], run of 2026-08-30:

    "body: Value error, Cannot provide both image_url and video_url. Use image_url for
     first-frame-to-video, or video_url for video continuation."

fields_that_cannot_be_combined reads that rule out of the field DESCRIPTIONS, which works for
the models that document it and returns nothing for the ones that do not. This is the second
kind, and its server states the rule in full — naming both fields as schema keys — every single
time it refuses.

THE PAIR IS LEARNED, NOT CLEARED HERE. The pass that runs before Create already knows how to
empty a slot, already keeps the side matching what the model MAKES (an [I2V] model keeps its
image), and already runs on every attempt. It only ever lacked the pair. Teaching it means the
next attempt is right and every future run is right on the FIRST attempt.

TWO TRAPS, and both cost a lesson that gets written down and never found again:

  * THE NAME IT IS FILED UNDER. A rejection is recorded against the CATALOGUE name, which
    carries a suffix the site never shows, while the pre-Create pass looks the model up by its
    PLATFORM name. Written under one and read by the other, this would have been learned on
    every run and applied on none.
  * THE SCHEMA WE HOLD IS NOT ALWAYS THE FORM BEING FILLED. What is stored for Wan v2.7 is the
    text-to-video variant: nine fields, not one of them a media URL. So neither `image_url` nor
    `video_url` resolves against it, and a reader that insisted on resolving them would drop the
    pair at the last step — on the one model whose message states the rule outright.

    A name the site writes as a schema KEY is therefore taken at face value. What makes that
    safe rather than reckless is the consumer: it finds its control by label, so a name that
    matches nothing on the page costs a no-op instead of a wrong repair. Prose is still refused,
    and the last section here is what holds that line.
"""
import asyncio
import io
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_model_knowledge as mk                                          # noqa: E402
import oa_selfheal as S                                                  # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

WAN = ("body: Value error, Cannot provide both image_url and video_url. Use image_url for "
       "first-frame-to-video, or video_url for video continuation.")

print("WHAT THE REFUSAL SAYS, READ AS A PAIR")
chk("the two field names are read", mk.the_pair_a_refusal_forbids(WAN, "Wan v2.7")
    == ("image_url", "video_url"),
    f"got {mk.the_pair_a_refusal_forbids(WAN, 'Wan v2.7')}")

# THE REWORDED REFUSAL. Bytedance - Seed Audio v1.0 said "not both together" on 3 September
# and "can't use both ... choose either" on 11 September; the reader knew the first wording
# and not the second, so a refusal it had healed once came back as unrepairable.
SEED = ("You can't use both image and audio references in the same request. Please choose "
        "either images or audio.")
_pair = mk.the_pair_a_refusal_forbids(SEED, "Bytedance - Seed Audio v1.0")
chk("the reworded refusal is read as the image/audio pair",
    _pair is not None and set(_pair) == {"image_url", "audio_urls"}, f"got {_pair!r}")

print("\n...and the sentences that must NOT be read as one")
for msg, why in [
    ("We can't process requests that combine images and audio.",
     "prose, not keys — the schema states this one and owns it"),
    ("Cannot provide both the first thing and the second thing.", "plain English"),
    ("Either audio_url or video_url must be provided.",
     "an AT-LEAST-ONE rule; filling both is legal here and clearing one breaks it"),
    ("Please provide both image_url and mask_url.", "a demand for both, not a prohibition"),
]:
    chk(f"not a forbidden pair ({why})", mk.the_pair_a_refusal_forbids(msg, "Wan v2.7") is None,
        f"got {mk.the_pair_a_refusal_forbids(msg, 'Wan v2.7')}")

# ── the learned pair survives the two names ───────────────────────────────────────────────
scratch = os.path.join(tempfile.gettempdir(), "otoy_conflict_probe.json")
io.open(scratch, "w", encoding="utf-8").write("{}")
_rp, _rc, _rm = (mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS, mk._MODEL_CONSTRAINTS)
mk._learned_constraints_path = lambda: scratch
mk._LEARNED_CONSTRAINTS = None
mk._MODEL_CONSTRAINTS = None
try:
    RUN.model_name = "Wan v2.7 [I2V]"          # the CATALOGUE name, suffix and all
    RUN.platform_name = "Wan v2.7"             # what the form pass looks it up by
    print("\nTHE HEAL LEARNS IT")
    # LEARNED, not True: this cure teaches the pass before the NEXT Create; the page in front
    # of the browser is unchanged, so it must not read as "fixed — press again".
    chk("the heal reports it learned something (LEARNED, not a repair of the page)",
        asyncio.run(S._heal_two_fields_that_cannot_both_be_sent(None, WAN)) is S.LEARNED)
    mk._LEARNED_CONSTRAINTS = None
    mk._MODEL_CONSTRAINTS = None
    got_cat = mk.fields_that_cannot_be_combined("Wan v2.7 [I2V]")
    mk._MODEL_CONSTRAINTS = None
    got_plat = mk.fields_that_cannot_be_combined("Wan v2.7")
    chk("  and it is found under the CATALOGUE name",
        ("image_url", "video_url") in got_cat, f"{got_cat}")
    chk("  and under the PLATFORM name, which is the one that reads it",
        ("image_url", "video_url") in got_plat, f"{got_plat}")

    print("\n...and learning twice does not stack duplicates")
    asyncio.run(S._heal_two_fields_that_cannot_both_be_sent(None, WAN))
    mk._LEARNED_CONSTRAINTS = None
    mk._MODEL_CONSTRAINTS = None
    again = mk.fields_that_cannot_be_combined("Wan v2.7")
    chk("still exactly one pair", len(again) == 1, f"{again}")
finally:
    mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS = _rp, _rc
    mk._MODEL_CONSTRAINTS = _rm
    if os.path.exists(scratch):
        os.remove(scratch)

print("\nAND A MODEL THAT PUBLISHES ITS RULE IS UNAFFECTED")
# The learned source is merged alongside the published one, not in place of it.
pub = mk.fields_that_cannot_be_combined("Bytedance - Seed Audio v1.0")
chk("Bytedance - Seed Audio v1.0 still reads its own schema",
    ("image_url", "audio_urls") in pub, f"{pub}")

# AND THE ENGINE REACHES THE HEAL — an unconsumed reader is this project's recurring defect.
_src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("the heal chain calls it",
    "await _heal_two_fields_that_cannot_both_be_sent(page, error_text)" in _src)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
