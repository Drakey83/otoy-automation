"""A numbered row is not a field name, and an aspect is not a size.

Two causes, found by opening the real forms and writing down every control on them rather
than reasoning about them.

ONE — THE ROW. The site renders an array field as numbered rows with an "Add" button, so the
box's own label is "Item #1". That says nothing about what belongs in it, so the filler
correctly declined to guess and left it empty. The run log says what that cost, identically
for two models:

    smart-fill [label]: 'Item #1' → (blank)

The site then said "Please use the format 'WIDTHxHEIGHT'" (Smart Resize) and "Please ensure
they are in a valid JSON format" (Bria - Eraser (Keypoints)) about boxes that held nothing.
Both models publish exactly what those boxes want — under the field's real name, which is
the heading sitting above the row.

TWO — THE RATIO. Vidu Q2 Pro (Reference) failed every attempt with

    "The aspect ratio you entered is invalid. Please use 'auto' or a W:H format (e.g., 16:9)."

and the live form showed that box already holding the site's own default of "16:9". We
replaced it with "1024x1024", because one rule treated `aspect` as a synonym for `size`. The
site was quoting back the very value it had started with.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.argv.append("--no-browser")

from playwright.async_api import async_playwright                    # noqa: E402
import oa_text_fields as T                                           # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


# ── 1. the guesser knows a ratio from a size ──────────────────────────────────────────────
print("\nan aspect is a ratio; a size is a size")
chk("Vidu's 'Aspect Ratio' gets a ratio, not a pixel size",
    T._smart_text_value("Aspect Ratio", "", "Enter text here", True) == "16:9")
chk("...and so does one named only in its description",
    T._smart_text_value("Setting", "Aspect ratio of the generated video",
                        "Enter text here", True) == "16:9")
# THE LABEL IS ASKED BEFORE THE DESCRIPTION, and that ordering is the reason the rule is
# written twice rather than once. A description that says "describe the aspect ratio you
# want" contains the word the prose rule looks for, and the prose rule sits between the two
# copies — so without the first one this field is handed a sentence about a scene. Mutating
# the second copy alone does not show this; mutating the first alone does.
chk("a label that names the kind beats a prose-sounding description",
    T._smart_text_value("Aspect Ratio", "Describe the aspect ratio you want for the scene",
                        "Enter text here", True) == "16:9")
chk("...and the same for a size label",
    T._smart_text_value("Image Size", "Describe the size of the output scene",
                        "Enter text here", True) == "1024x1024")
# THE PLURAL. `\bsize\b` does not match "Sizes" — the boundary fails on the s — so Smart
# Resize's "Target Sizes" fell past every size rule and was handed a sentence.
chk("'Target Sizes' is recognised despite the plural",
    T._smart_text_value("Target Sizes", "", "Enter text here", True) == "1024x1024")
for _lab in ("Resolution", "Image Size", "Video Size", "Dimensions"):
    chk(f"{_lab!r} still gets a size",
        T._smart_text_value(_lab, "", "Enter text here", True) == "1024x1024")

print("\n...and the fields these rules must not steal")
# BOTH ARE RECORDED TRAPS. A description mentioning a size or a language must not hijack a
# field that is asking for a sentence — Bria - Fibo's `instruction` is the case that proved
# it, and it failed every run when "en" was typed into it.
chk("an instruction described in prose still gets prose",
    len(str(T._smart_text_value(
        "Instruction", "The full natural language command describing what to replace",
        "Enter text here", True))) > 20)
chk("a caption still gets prose",
    len(str(T._smart_text_value("Caption", "", "Enter text here", True))) > 20)
chk("a language field still gets a language code",
    T._smart_text_value("Language", "", "Enter text here", True) == "en")
chk("a colour field still gets a colour",
    T._smart_text_value("Hex Color", "", "Enter text here", True) == "#3B82F6")


# ── 2. the row finds its field, on a form shaped like the real ones ───────────────────────
#
# This is the shape the live page showed for both models: a field heading, then a numbered
# row heading, then the box.
PAGE = """
<div class="generation-field-label">Prompt</div>
<textarea id="p">a photograph</textarea>
<div class="generation-field-label">Target Sizes</div>
<div class="generation-field-label">Item #1</div>
<textarea id="row1" placeholder="Enter text here"></textarea>
<div class="generation-field-label">Item #2</div>
<textarea id="row2" placeholder="Enter text here"></textarea>
<div class="generation-field-label">Seed</div>
<input type="text" id="seed" value="42">
"""


async def live():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)

        print("\na numbered row is asked what field it belongs to")
        chk("the first row belongs to Target Sizes",
            await T.the_field_an_item_row_belongs_to(page, "Item #1") == "Target Sizes")
        # THE SECOND ROW MUST NOT BORROW THE FIRST ROW'S NAME. The walk keeps going up past
        # any further "Item #N" headings until it reaches a real one.
        chk("the second row belongs to Target Sizes too",
            await T.the_field_an_item_row_belongs_to(page, "Item #2") == "Target Sizes")
        chk("an ordinary field is not treated as a row",
            await T.the_field_an_item_row_belongs_to(page, "Seed") == "")
        chk("a row that is not on the form answers with nothing",
            await T.the_field_an_item_row_belongs_to(page, "Item #9") == "")

        print("\nand it never raises, whatever the page is")
        class Dead:
            async def evaluate(self, *a, **k):
                raise RuntimeError("the page is gone")
        chk("a dead page answers with nothing rather than raising",
            await T.the_field_an_item_row_belongs_to(Dead(), "Item #1") == "")

        await b.close()


asyncio.run(live())


# ── 3. and the borrowed name is what gets looked up ───────────────────────────────────────
#
# The point of the lookup is the VALUE it then finds. Both models publish one; neither could
# be reached while the field was known as "Item #1".
print("\nthe borrowed name reaches the value the site publishes")
import io                                                            # noqa: E402
import json                                                          # noqa: E402
import oa_model_knowledge as K                                       # noqa: E402
from oa_current_model import RUN                                     # noqa: E402
K._MODEL_SCHEMAS = json.load(io.open("model_schemas.json", encoding="utf-8"))

RUN.platform_name = RUN.model_name = "Smart Resize"
chk("Smart Resize: 'Target Sizes' finds a real size",
    T._schema_published_value("Target Sizes", "targetsizes") == "1024x1024")
chk("...where 'Item #1' finds nothing at all",
    T._schema_published_value("Item #1", "item1") is None)

RUN.platform_name = RUN.model_name = "Bria - Eraser (Keypoints)"
chk("Bria: 'Keypoints' finds the site's own example",
    T._schema_published_value("Keypoints", "keypoints")
    == '{"x": 765, "y": 344, "type": "positive"}')
chk("...where 'Item #1' finds nothing at all",
    T._schema_published_value("Item #1", "item1") is None)

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
