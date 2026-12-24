"""The census names the heal layer as the writer of what a heal wrote.

WHAT IT COST. The census is printed at Create and says who last set each box:

    textarea  'PROMPT …' = 'Add aurora borealis in the sky …'   ← set by fill_prompt
    textarea  'NEGATIVE PROMPT' = 'blurry, low quality, …'      ← set by fill_missing_required_groups
    textarea  'PATH' = 'https://v3.fal.media/files/rabbit/F6dv'

On 2026-09-08 the third line is the whole bug — a LoRA adapter replaced by a media link —
and it is the ONLY line with no name against it. Attribution is recorded by the profile-fill
timer, and heals do not run through it, so the layer most likely to write something
surprising was the one layer that never signed its work. Three runs went into finding a
writer one line could have named.

WRAPPED AROUND THE DISPATCHER, once, rather than added to each branch or to each of the
three call sites. This project's signature defect is a rule with writers that never consult
it, and "every healer must remember to sign" is that rule waiting to happen: there are more
than twenty branches and each new one would have to remember. Around the dispatcher, a
branch written next year is signed without being asked.
"""

import asyncio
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


import oa_selfheal as sh                    # noqa: E402
from oa_current_model import FIELD_WRITER    # noqa: E402

# Shaped like a real generation form rather than two bare boxes. The snapshot names a box by
# the OUTERMOST container whose text still fits in seventy characters, which on the real site
# is the field's own group; on a two-box page it is <body>, and both boxes end up sharing one
# name. That is the fixture being unrealistic, not the reader being wrong — so the fixture is
# the thing that gets fixed.
PAGE = """<!doctype html><body>
<h2>LTX v2.3 - [Quality] Inpaint LoRA — settings for this generation, filled automatically</h2>
<div class="field"><div class="generation-field-label">Prompt</div>
     <div><textarea id="p">a cinematic shot</textarea></div></div>
<div class="field"><div class="generation-field-label">Path</div>
     <div><textarea id="q">https://huggingface.co/x/y/resolve/main/a.safetensors</textarea></div></div>
</body>"""


async def main():
    global ok
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        pg = await b.new_page()
        await pg.set_content(PAGE)
        await pg.wait_for_timeout(60)

        # A heal that writes into a box. Standing in for the twenty-odd real branches,
        # because what is under test is the WRAPPER — that whatever the dispatcher did
        # gets signed — and not any one repair.
        async def wrote_something(page, error_text):
            await page.evaluate("""() => {
                const el = document.getElementById('q');
                const set = Object.getOwnPropertyDescriptor(
                    window.HTMLTextAreaElement.prototype, 'value').set;
                set.call(el, 'https://v3.fal.media/files/rabbit/F6dv');
                el.dispatchEvent(new Event('input', {bubbles: true}));
            }""")
            return True

        real = sh._the_repair_this_message_asks_for
        try:
            FIELD_WRITER.clear()
            sh._the_repair_this_message_asks_for = wrote_something
            did = await sh._reactive_self_heal(pg, "something the site refused")
            chk("the repair still runs and its answer still reaches the caller", did is True)
            named = {k: v for k, v in FIELD_WRITER.items() if "path" in k.lower()}
            chk("the box the heal wrote is attributed to the heal layer",
                any(v == "self-heal" for v in named.values()),
                f"FIELD_WRITER holds {dict(FIELD_WRITER)}")
            # NOT GREEN BECAUSE EVERYTHING IS CALLED self-heal. A box nothing touched must
            # not be signed, or the census would blame the healer for every value on the form.
            chk("  and a box the heal never touched is NOT",
                not any("prompt" in k.lower() and v == "self-heal"
                        for k, v in FIELD_WRITER.items()),
                f"FIELD_WRITER holds {dict(FIELD_WRITER)}")

            # A heal that raises must not take the run down, and must not swallow the error.
            async def blew_up(page, error_text):
                raise RuntimeError("the repair itself failed")
            sh._the_repair_this_message_asks_for = blew_up
            try:
                await sh._reactive_self_heal(pg, "x")
                chk("a repair that raises still raises", False, "it was swallowed")
            except RuntimeError:
                chk("a repair that raises still raises", True)

            # And attribution never becomes the thing that fails a run.
            class Dead:
                async def evaluate(self, *a, **k):
                    raise RuntimeError("the page is gone")
            sh._the_repair_this_message_asks_for = lambda p, e: _false()
            chk("a dead page does not turn a heal into a crash",
                await sh._reactive_self_heal(Dead(), "x") is False)
            # ── AND THE FIRST FILL PASS KEEPS ITS CREDIT ──────────────────────────────
            # The fix above nearly took something away. Attribution is recorded AFTER each
            # step, so with no baseline the first step was credited with the whole form —
            # wrong, but at least it was credited. Refusing to blame anyone on a fresh page
            # would have made the first pass invisible instead, which is the same blindness
            # pointed the other way. So the timer takes the baseline BEFORE it runs the step.
            print()
            print("the first fill pass is credited with what it wrote, and only that")
            import oa_profiles as prof                                   # noqa: E402
            pg2 = await b.new_page()
            await pg2.set_content(PAGE)
            await pg2.wait_for_timeout(60)
            prof._LAST_TEXT_SNAPSHOT.pop(id(pg2), None)
            FIELD_WRITER.clear()

            async def first_pass(page):
                await page.evaluate("""() => {
                    const el = document.getElementById('q');
                    const set = Object.getOwnPropertyDescriptor(
                        window.HTMLTextAreaElement.prototype, 'value').set;
                    set.call(el, 'written by the very first pass');
                    el.dispatchEvent(new Event('input', {bubbles: true}));
                }""")

            await prof._timed("first_pass", first_pass, pg2)
            chk("the very first pass is named", FIELD_WRITER.get("Path") == "first_pass",
                f"FIELD_WRITER holds {dict(FIELD_WRITER)}")
            chk("  and it is not credited with the rest of the form",
                FIELD_WRITER.get("Prompt") != "first_pass",
                f"FIELD_WRITER holds {dict(FIELD_WRITER)}")
            await pg2.close()
        finally:
            sh._the_repair_this_message_asks_for = real
            await b.close()


async def _false():
    return False


asyncio.run(main())
print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
