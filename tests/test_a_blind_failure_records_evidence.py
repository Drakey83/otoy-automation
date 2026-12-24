"""The one failure nothing can explain must at least write down what it saw.

Three models ended the run of 25 August with

    "Could not click Create button — every required field is filled and the site gave no
     reason on the page"

— Decart - Lucy2 VTON (Realtime), Meshy v6 (Multi Image), Minimax Video-01 (Director) — and
the report carried that sentence and nothing else. The schema said every required field was
filled, the form marked nothing Required that was empty, and the page showed no message, so
the run genuinely had nothing left to say. It then said nothing, and the next run would have
started exactly as blind as the last.

A failure that records no evidence cannot be diagnosed by anyone, and that is our fault
rather than the site's. The state now travels with the failure.

READ-ONLY AND ONLY ON THAT PATH, so a working model pays nothing for it — and it must never
raise, because a diagnostic that breaks the failure path it exists to describe is worse than
no diagnostic at all.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.async_api import async_playwright              # noqa: E402
from oa_create import _what_the_form_looked_like               # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


PAGE = """
<div class="generation-field-label">Prompt</div>
<textarea id="p">a cinematic shot</textarea>
<div class="generation-field-label">Garment Image</div>
<input type="file" id="g" accept="image/png">
<div class="generation-field-label">Seed</div>
<input type="number" id="seed" value="42" aria-required="true">
<div class="generation-field-label">Reference Name</div>
<input type="text" id="ref" value="" aria-required="true" aria-invalid="true">
<div class="generation-field-label">High Quality</div>
<button role="switch" aria-checked="false" id="hq">HQ</button>
<div class="generation-field-label">Steps</div>
<div role="slider" aria-valuenow="20" id="st">slider</div>
"""


async def main():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)

        print("\nthe form's state travels with the failure")
        got = await _what_the_form_looked_like(page)
        chk("something was recorded at all", bool(got))
        print(f"    {got}")

        chk("a filled text box is reported as set", "Prompt:set" in got)
        chk("an empty file slot is reported as EMPTY", "Garment Image:EMPTY" in got)
        chk("a required field says so", "Seed:set/req" in got)
        # THE MOST USEFUL LINE OF ALL: the site marked this one invalid and nothing else on
        # the page said a word about it. That is precisely the case the three models hit.
        chk("a field the SITE marked invalid is called out",
            "Reference Name:EMPTY/req/invalid" in got)
        chk("an off switch is reported as EMPTY", "High Quality:EMPTY" in got)
        chk("a slider with a value is reported as set", "Steps:set" in got)

        # THE EMPTY ONES FIRST, because that is what a reader is hunting for.
        empties = [i for i, part in enumerate(got.split("; ")) if "EMPTY" in part]
        sets = [i for i, part in enumerate(got.split("; ")) if "EMPTY" not in part]
        chk("the empty fields are listed before the filled ones",
            not empties or not sets or max(empties) < min(sets))

        print("\nand it never raises, whatever the page is")
        await page.set_content("<p>nothing here</p>")
        chk("an empty form returns a blank string, not an error",
            await _what_the_form_looked_like(page) == "")

        # A DIAGNOSTIC THAT BREAKS THE FAILURE PATH IS WORSE THAN NONE.
        class Dead:
            async def evaluate(self, *a, **k):
                raise RuntimeError("the page is gone")
        chk("a dead page returns a blank string rather than raising",
            await _what_the_form_looked_like(Dead()) == "")

        # A form with hundreds of controls must not produce an unreadable failure message.
        await page.set_content(
            "".join(f'<div class="generation-field-label">F{i}</div>'
                    f'<input type="text" value="">' for i in range(200)))
        big = await _what_the_form_looked_like(page)
        chk("a huge form is capped to something readable", 0 < len(big) <= 600)
        chk("...and says how many it left out", "more)" in big)

        await b.close()


asyncio.run(main())
print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
