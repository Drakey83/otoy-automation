"""A start we set past its end is ours to move, and a JSON example is a value.

Two more failures from the run of 25 August whose answers were already written down.

THE START. Two models, two teams' wording, one complaint:

    "The start time you entered (37.38s) is after the video ends (4.0s). Please choose a
     start time within the video's duration."          Workflow Utilities (Trim Video)
    "The segment's start time must be before its end time. Please check that the 'start_s'
     value is less than 'end_s' for each segment."     Mirelo Ai - SFX v1.6 (Inpaint Audio)

The cure is a smaller start, not a different file — and it has to move EVERY start on the
form, because Mirelo says "for each segment".

THE JSON EXAMPLE. Bria - Eraser (Keypoints) publishes its keypoints as the string
"{'x': 765, 'y': 344, 'type': 'positive'}" and failed three times with "The keypoints you
provided are not in a valid format. Please ensure they are structured correctly as a JSON
string." The example was thrown away for having spaces in it, and the field was filled with
prose. It is also not valid JSON as published — those are single quotes, which is Python
printing a dict — so it has to be re-encoded through a parser, not pasted.
"""
import asyncio
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.async_api import async_playwright               # noqa: E402
import oa_model_knowledge as K                                  # noqa: E402
import oa_selfheal as S                                         # noqa: E402
import oa_text_fields as T                                      # noqa: E402
from oa_current_model import RUN                                # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


K._MODEL_SCHEMAS = json.load(io.open("model_schemas.json", encoding="utf-8"))

# ── 1. which messages mean "your start is not before your end" ────────────────────────────
print("\nthe two wordings, and what must not be mistaken for them")
TRIM = ("The start time you entered (37.38s) is after the video ends (4.0s). Please choose "
        "a start time within the video's duration.")
MIRELO = ("The segment's start time must be before its end time. Please check that the "
          "'start_s' value is less than 'end_s' for each segment.")
chk("Trim Video's wording is recognised", S.a_start_is_not_before_its_end(TRIM))
chk("Mirelo's wording is recognised", S.a_start_is_not_before_its_end(MIRELO))
for msg, why in (("The guidance scale must be 5 or less.", "a numeric rule"),
                 ("Your video is too long.", "a duration limit"),
                 ("Please use a start-of-the-art model.", "the word start in prose")):
    chk(f"left alone ({why})", not S.a_start_is_not_before_its_end(msg))


# ── 2. the live repair ────────────────────────────────────────────────────────────────────
PAGE = """
<div class="generation-field-label">Start Time</div>
<input type="number" id="s1" value="37.38">
<div class="generation-field-label">End Time</div>
<input type="number" id="e1" value="3">
<div class="generation-field-label">Segment 2 Start</div>
<input type="number" id="s2" value="90">
<div class="generation-field-label">Segment 2 End</div>
<input type="number" id="e2" value="8">
<div class="generation-field-label">Prompt</div>
<textarea id="p">a starry night</textarea>
"""


async def live():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)
        RUN.model_name = RUN.platform_name = "Workflow Utilities (Trim Video)"

        print("\nevery start moves, and nothing else does")
        did = await S._heal_a_start_that_is_not_before_its_end(page, TRIM)
        chk("the heal reports it repaired something", did is True)
        v = await page.evaluate("""() => ['s1','e1','s2','e2','p'].map(
            id => document.getElementById(id).value)""")
        # "the video ends (4.0s)" → a quarter of that is 1.0, and 1 is also above Mirelo's
        # published floor of 1s. Zero would satisfy Trim Video and break Mirelo.
        chk("the first start moved to 1", float(v[0]) == 1.0)
        chk("the second start moved too (Mirelo says 'for each segment')", float(v[2]) == 1.0)
        # AN END SET TO ONE SECOND WOULD BE WORSE THAN THE BUG. "End Time" carries no start
        # word of its own, but a careless read of the surrounding block would match it.
        chk("the first end was not touched", float(v[1]) == 3)
        chk("the second end was not touched", float(v[3]) == 8)
        chk("a prompt containing the word 'starry' was not touched", v[4] == "a starry night")

        print("\nand a form with no start field is reported, not silently passed")
        await page.set_content("<div class='generation-field-label'>Prompt</div>"
                               "<textarea id='p'>hello</textarea>")
        chk("the heal declines", await S._heal_a_start_that_is_not_before_its_end(
            page, MIRELO) is False)
        await b.close()


asyncio.run(live())


# ── 3. the JSON example ───────────────────────────────────────────────────────────────────
print("\nan array field is answered the way its own schema declares it")
# THE SCHEMA SAYS WHICH KIND OF ARRAY IT IS, and the three below want three different
# things. Guessing from what the members look like got each of them wrong in turn during
# the live run of 2026-08-26; the declared type gets all three right.
#
#   Bria - Eraser (Keypoints)  keypoints  items {"type": "string"}
#   SAM 2 (Seg)                prompts    items {"$ref": ".../PointPrompt"}
#   Smart Resize               target_sizes  array of plain sizes
RUN.platform_name = RUN.model_name = "Bria - Eraser (Keypoints)"
got = T._schema_published_value("Keypoints", "keypoints")
# ITEMS ARE STRINGS: a repeating group whose boxes each hold ONE of them, not the list.
#
# AND THE SITE'S PARSER OUTRANKS THE SITE'S PROSE. Bria documents the format with single
# quotes — "Format like so: {'x':100, 'y':100, 'type':'positive/negative'}" — and sending
# exactly that earned "Please ensure they are in a valid JSON format with correct syntax,
# like proper quotation marks and brackets", which is the site saying its own documentation
# is written in Python. Re-encoded through a parser, so an apostrophe inside a value could
# never corrupt it the way a search-and-replace would.
chk("one member, re-encoded as the JSON its parser actually accepts",
    got == '{"x": 765, "y": 344, "type": "positive"}')
chk("...and it really parses", isinstance(json.loads(got), dict))

RUN.platform_name = RUN.model_name = "SAM 2 (Seg)"
pts = T._schema_published_value("Prompts", "prompts")
# OBJECT ITEMS: one JSON value, and the whole list belongs in the box.
chk("object items come back as the whole JSON array",
    isinstance(pts, str) and pts.startswith("[{") and len(json.loads(pts)) > 1)
chk("...with real objects inside, not strings of Python",
    all(isinstance(m, dict) for m in json.loads(pts)))

RUN.platform_name = RUN.model_name = "Smart Resize"
# PLAIN SCALARS: a scalar member is itself a valid value, so one of them is the answer.
chk("an array of plain strings still yields ONE of them",
    T._schema_published_value("Target Sizes", "target_sizes") == "1024x1024")

print("\n...and the fields it must not change")
for model, label, key, want in (
        ("Sync Lipsync v2", "Sync Mode", "sync_mode", None),):
    RUN.platform_name = RUN.model_name = model
    v = T._schema_published_value(label, key)
    if want:
        chk(f"{model}: still {want!r}", v == want)
    else:
        # An enum picks at random among its members, so the check is membership.
        chk(f"{model}: still an enum member",
            v in ("cut_off", "loop", "bounce", "silence", "remap"))

# A PROSE EXAMPLE IS STILL PROSE. HeyGen's prompt example is the site showing what a prompt
# looks like; taking it would make every run of that model say the same thing.
RUN.platform_name = RUN.model_name = "HeyGen Avatar 5 (Digital Twin)"
chk("a prose example is still left to the prompt bank",
    T._schema_published_value("Prompt", "prompt") is None)

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
