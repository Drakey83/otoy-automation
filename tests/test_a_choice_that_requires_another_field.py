"""A choice made on the form can require another field, and the schema says so in advance.

Lightx Recamera failed all three attempts of two consecutive runs with

    "To use the 'target' camera, please also provide a 'target_pose'. Specify where you want
     the camera to look."

and its own published schema carries

    target_pose: "Target camera pose [theta, phi, radius, x, y] (required when
                  camera='target')", examples [[10, -15, 0.2, 0, 0]]

The site told us before we submitted and again after we failed, and neither was read. Forty-
seven models publish a conditional requirement like this in their field descriptions; twelve
of them state it in a shape a parser can hold.

WHY IT IS A HEAL AND NOT A PRE-SUBMIT PASS. A pass that ran before every Create would touch
all 1,135 models to fix the handful that fail — the wrong risk for the reward. This fires
only on a rejection that is already happening.

WHY IT FILLS THE FIELD RATHER THAN AVOIDING THE CHOICE. Setting the camera back to 'traj'
would also pass, and would stop the run ever exercising the branch the site was asking
about. That is the opposite of what this app is for.
"""
import asyncio
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.async_api import async_playwright                    # noqa: E402
import oa_model_knowledge as K                                       # noqa: E402
import oa_selfheal as S                                              # noqa: E402
from oa_current_model import RUN                                     # noqa: E402

ok = True


def chk(name, cond, detail=""):
    """detail, when given, is printed ONLY on failure — what the check actually saw."""
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    if not cond and detail:
        print(f"          {detail}")
    ok = ok and bool(cond)
    return bool(cond)


# The live cache is empty outside a run; these tests are about reading the real catalogue.
K._MODEL_SCHEMAS = json.load(io.open("model_schemas.json", encoding="utf-8"))


# ── 1. reading the conditions the site publishes ──────────────────────────────────────────
print("\nthe six shapes the site writes a conditional requirement in")
SHAPES = [
    ("Lightx Recamera", "target_pose", ("camera", "equals", "target"),
     "(required when camera='target')"),
    ("Kling Video v3 [Pro]", "shot_type", ("multi_prompt", "provided", None),
     "Required when multi_prompt is provided."),
    ("LTX v2", "prompt", ("image_url", "absent", None),
     "Required if image_url is not provided."),
    ("Beeble SwitchX - Video Compositing", "alpha_uri", ("alpha_mode", "equals", "custom"),
     'Required when alpha_mode is "custom" or "select".'),
    ("HeyGen Avatar 5 (Digital Twin)", "prompt", ("audio_url", "absent", None),
     "Required when audio_url is not provided."),
    ("Minimax Music v2.5", "lyrics", ("is_instrumental", "equals", "false"),
     "Required when is_instrumental is false."),
]
for model, field, (trig, kind, val), quoted in SHAPES:
    conds = K.conditional_requirements_for(model)
    got = conds.get(field) or []
    hit = any(t == trig and k == kind and (val is None or val in [str(x).lower() for x in v])
              for t, k, v in got)
    chk(f"{model[:26]}: {field} needs {trig} — {quoted[:44]}", hit)

print("\n...and the values it publishes for those fields")
chk("Lightx Recamera's target_pose comes back as its own example",
    K.the_value_the_schema_publishes_for("Lightx Recamera", "target_pose")
    == "[10, -15, 0.2, 0, 0]")
chk("an array is JSON text, because the control on the page is a text box",
    isinstance(K.the_value_the_schema_publishes_for("Lightx Recamera", "target_pose"), str))
chk("a field with nothing published returns None",
    K.the_value_the_schema_publishes_for("Lightx Recamera", "not_a_real_field") is None)


# ── 2. finding the field from the rejection ───────────────────────────────────────────────
print("\ntwo routes from the rejection to the field")
RECAM = ("To use the 'target' camera, please also provide a 'target_pose'. Specify where "
         "you want the camera to look.")
chk("by name: the message quotes 'target_pose' and the model has it",
    S.what_the_message_says_is_also_needed(RECAM, "Lightx Recamera") == "target_pose")
# ROUTE B IS WHAT MAKES THIS GENERAL. This wording names no field at all — only the VALUE
# that switched the requirement on — and a message about a conditional requirement always
# quotes that value, because it is the thing being objected to.
chk("by value: 'target' alone is enough, via the schema's own condition",
    S.what_the_message_says_is_also_needed(
        "To use the 'target' camera, please also provide a target pose.",
        "Lightx Recamera") == "target_pose")
chk("a rejection about something else finds nothing",
    S.what_the_message_says_is_also_needed(
        "The guidance scale must be 5 or less.", "Lightx Recamera") is None)
# A NAME FROM PROSE THAT THE MODEL HAS NEVER HEARD OF IS HOW 'texturingfirst' HAPPENED.
chk("a quoted name this model does not have is refused",
    S.what_the_message_says_is_also_needed(
        "Please also provide a 'flux_capacitor'.", "Lightx Recamera") is None)
chk("a model with no schema at all is refused rather than guessed at",
    S.what_the_message_says_is_also_needed(RECAM, "No Such Model") is None)


# ── 3. the live repair ────────────────────────────────────────────────────────────────────
PAGE = """
<div class="generation-field-label">Camera</div>
<input type="text" id="cam" value="target">
<div class="generation-field-label">Target Pose</div>
<input type="text" id="pose" value="">
<div class="generation-field-label">Prompt</div>
<textarea id="p">a cinematic shot</textarea>
"""


async def live():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)
        RUN.model_name = "Lightx Recamera"
        RUN.platform_name = "Lightx Recamera"

        print("\nthe live repair, on a form shaped like Lightx Recamera's")
        did = await S._heal_a_field_the_site_says_is_also_needed(page, RECAM)
        chk("the heal reports it repaired something", did is True)
        pose = await page.eval_on_selector("#pose", "e => e.value")
        cam = await page.eval_on_selector("#cam", "e => e.value")
        prm = await page.eval_on_selector("#p", "e => e.value")
        chk("the field the site named now holds the schema's own example",
            pose == "[10, -15, 0.2, 0, 0]")
        # FILLING BEATS AVOIDING: moving the camera back to 'traj' would also pass, and would
        # stop the run ever testing what the site was asking about.
        chk("the choice that triggered it was NOT quietly undone", cam == "target")
        chk("an unrelated field was left alone", prm == "a cinematic shot")

        print("\nand a form without that control is reported, not silently passed")
        await page.set_content("<div class='generation-field-label'>Camera</div>"
                               "<input type='text' id='cam' value='target'>")
        did2 = await S._heal_a_field_the_site_says_is_also_needed(page, RECAM)
        chk("the heal declines when the named control is not on the page", did2 is False)

        await b.close()


asyncio.run(live())

# ── 4. the third wording, and the two refinements it forced ───────────────────────────────
#
# Lightx Relight publishes its requirement a third way, naming VALUES and no field at all:
#
#     relit_cond_img_url: "URL of conditioning image (required for ref/hdr)"
#
# The field those values belong to is inferable — only one property on the model has them in
# its enum — so the trigger is resolved from the schema rather than from the sentence.
print("\nthe wording that names values and no field")
_rel = K.conditional_requirements_for("Lightx Relight")
chk("Relight's conditioning image is tied to the type field",
    ("relit_cond_type", "equals", ["ref", "hdr"]) in (_rel.get("relit_cond_img_url") or []))

RELIGHT = ("relight_condition_image_url is required when relight_condition_type is "
           "'ref', 'hdr', or 'bg'.")
# SCORED, NOT FIRST-PAST-THE-POST. Two of Relight's fields hang off the same control, and
# the rejection quotes values from both — 'ref' and 'hdr' from one, 'bg' from the other.
# Taking whichever came first in the schema answered with the wrong field.
chk("the field the message matches MOST of is the one it is about",
    S.what_the_message_says_is_also_needed(RELIGHT, "Lightx Relight")
    == "relit_cond_img_url")
# THE SITE ABBREVIATES ITS OWN KEYS. The rejection says relight_condition_image_url; the
# schema calls it relit_cond_img_url — the same four words, three of them shortened.
chk("an abbreviated key still names the same field",
    S.what_the_message_says_is_also_needed(
        "Please also provide a 'relight_condition_image_url'.", "Lightx Relight")
    == "relit_cond_img_url")
chk("...and a genuinely different name still finds nothing",
    S.what_the_message_says_is_also_needed(
        "Please also provide a 'shutter_angle_offset'.", "Lightx Relight") is None)

# ── 5. a condition is not a menu ──────────────────────────────────────────────────────────
#
# THE WORST KIND OF HEAL IS ONE THAT MAKES THE REJECTION MORE TRUE. Relight's message quotes
# three values — 'ref', 'hdr', 'bg' — and they describe WHEN the missing field is needed.
# Read as a list of choices, they made the invalid-choice branch press "Ref" on the form,
# switching ON the very condition that demanded the field. Live, on 2026-08-26:
#
#     self-heal: invalid choice → set an allowed value (button:Ref), retrying
#
# It reached that branch because this file's own gate wanted the word "also" or "either",
# and the site's plainest wording has neither.
print("\na conditional requirement is not read as a list of choices")
_GATE = re.compile(r'\b(also|either|at least one|in addition)\b|\bis required\b'
                   r'|\brequired (?:when|if|for)\b')
chk("the conditional branch's gate matches the plainest wording",
    _GATE.search(RELIGHT.lower()) is not None)

_HEAL_SRC = io.open("oa_selfheal.py", encoding="utf-8").read()
chk("the engine's gate is the same one",
    r"\brequired (?:when|if|for)\b" in _HEAL_SRC)
# AND THE INVALID-CHOICE BRANCH DECLINES THE SAME SENTENCE, so that even if the ordering
# ever changes, the values in a condition are never pressed.
#
# ANCHORED ON THE CODE, NOT ON ITS COMMENT. A first draft searched for the comment heading
# above the guard, and the project's own anchor rule caught it: a comment can be reworded
# without the behaviour changing, so a check pinned to one proves nothing.
# THE GUARD IS ON THE BLOCK, NOT ON THE DISPATCHER. Until 2026-09-10 this was `if True:` over the
# whole enum block with a `return False` inside it — so a conditional sentence returned from the
# entire dispatcher and the number cure, the file cure, the named cures, the final-attempt clear
# and the Claude escalation never ran for it (A21).
_GUARD = r"""if not re.search(r'\bis required\b|\brequired (?:when|if|for)\b', e):"""
chk("the invalid-choice block is guarded by the conditional-sentence test — on that block only",
    _GUARD in _HEAL_SRC and "        if True:" not in _HEAL_SRC,
    "an `if True:` is a block with no guard; a guard that returns from the whole dispatcher "
    "skips every cure below it")
# ...and it refuses BEFORE it starts filtering candidate values, or it would already have
# read them as a menu by the time it declined.
chk("...and it does so before any option is considered",
    0 < _HEAL_SRC.find(_GUARD) < _HEAL_SRC.find("_looks_like_a_template"))
chk("...and a conditional sentence no longer returns from the dispatcher",
    "                return False" not in
    _HEAL_SRC[_HEAL_SRC.find(_GUARD):_HEAL_SRC.find("_looks_like_a_template")])

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
