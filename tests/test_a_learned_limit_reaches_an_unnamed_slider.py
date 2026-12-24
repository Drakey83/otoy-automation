"""A learned limit must reach the control it was learned about, even one with no name.

Bria - Fibo (Edit) failed three attempts, twice over, on

    "The guidance scale must be 5 or less. Please choose a lower value to proceed."

and the run recorded the answer on the FIRST attempt — the live log reads

    learned_constraints: recorded 'Bria - Fibo (Edit)' / 'guidance scale' → {'max': 5.0}

...and then attempt two re-randomised the same control anyway. The proactive clamp matches a
constraint against the control's OWN accessible name, and a Radix slider's accessible name is
"Slider thumb 1" — the widget's name, not the field's. So nothing the site said about the
guidance scale could ever find the guidance scale.

WHY NOT JUST WALK UP. That was tried and is banned in the clamp's own comment: a wide
ancestor walk once let a single constraint match three keyframes at once, clamping all of
them to one number. Reading order is not a wide walk — a field's label is the last label
ABOVE it, which is what a person uses and cannot bleed sideways. It is consulted ONLY when
the control's own name is missing or is the widget's rather than the field's.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.async_api import async_playwright                       # noqa: E402
from oa_form_prefill import _APPLY_CONSTRAINTS_JS                       # noqa: E402
from oa_slot_boundary import with_slot_stop                             # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


# A Radix slider carries the widget's name, not the field's — exactly as the real one does.
PAGE = """
<div class="generation-field-label">Guidance Scale</div>
<input type="number" id="gs" aria-label="Slider thumb 1" value="12">
<div class="generation-field-label">Steps</div>
<input type="number" id="steps" aria-label="Steps" value="30">
<div class="generation-field-label">Seed</div>
<input type="number" id="seed" aria-label="Slider thumb 1" value="777">
"""


async def main():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)

        print("\nthe limit the site stated reaches the unnamed control")
        out = await page.evaluate(with_slot_stop(_APPLY_CONSTRAINTS_JS),
                                  {"guidance scale": {"max": 5}})
        gs = await page.eval_on_selector("#gs", "e => e.value")
        steps = await page.eval_on_selector("#steps", "e => e.value")
        seed = await page.eval_on_selector("#seed", "e => e.value")

        chk("something was clamped", bool(out))
        chk("the guidance scale came down to the stated maximum", float(gs) == 5)
        # THE NEIGHBOURS ARE THE POINT. The banned wide walk clamped three keyframes to one
        # number; a second unnamed control on the same form is the shape that would do it
        # again, and reading order is what keeps them apart.
        chk("the other unnamed control was NOT clamped", float(seed) == 777)
        chk("the named control was not touched either", float(steps) == 30)

        print("\nand a control with a real name of its own still matches by it")
        await page.set_content(PAGE)
        await page.evaluate(with_slot_stop(_APPLY_CONSTRAINTS_JS), {"steps": {"max": 10}})
        chk("the named control is clamped by its own name",
            float(await page.eval_on_selector("#steps", "e => e.value")) == 10)
        chk("...and the unnamed ones are left alone",
            float(await page.eval_on_selector("#gs", "e => e.value")) == 12)

        print("\nand a value already inside the limit is not disturbed")
        await page.set_content(PAGE)
        await page.evaluate(with_slot_stop(_APPLY_CONSTRAINTS_JS),
                            {"guidance scale": {"max": 50}})
        chk("a value under the maximum stays where it was",
            float(await page.eval_on_selector("#gs", "e => e.value")) == 12)

        print("\nand a form with no matching label clamps nothing")
        await page.set_content(PAGE)
        res = await page.evaluate(with_slot_stop(_APPLY_CONSTRAINTS_JS),
                                  {"cadence weighting": {"max": 1}})
        chk("an unknown constraint changes nothing", not res)

        await b.close()


asyncio.run(main())
print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
