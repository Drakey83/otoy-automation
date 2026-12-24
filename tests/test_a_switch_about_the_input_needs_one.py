"""A switch about the input picture is not flipped on a model that has no input picture.

HIDREAM o1 [Dev] is text-to-image. We turned on "keep original aspect", and the site refused the
job:

    To preserve the image's original shape, please provide only one reference image.

We had provided none, and could not have — a text-to-image model has no input picture. Four
attempts, every one identical, read back off the site's own record where `image_urls` is null and
`input_file_ids` is empty.

SAME REASONING AS THE MEDIA GROUPS we no longer open on a T2* model, and the same shared list of
types says which is which: the first letter of a model's type is what it eats. A switch that
speaks about the ORIGINAL, the REFERENCE, the INPUT or the SOURCE has nothing to speak about on a
model that eats text, so it is left in whatever state the form chose rather than flipped on a
coin toss.

DELIBERATELY NARROW ON BOTH SIDES. On a model that DOES take media in, every switch is flipped
exactly as before — that is most of the catalogue and the variety is the point of the run. And it
only ever declines to flip: it never forces one off, because a form that ships a switch already
on has its own reason.
"""

import asyncio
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


import oa_randomize as rnd                                              # noqa: E402

# The real shape, from HiDream's own form: a switch about the input picture beside two that are
# about the output. The site renders switches as <button role=switch> with no accessible name,
# labelled by a sibling heading — see reference/site_switch_labels.
FORM = """<!doctype html><body>
  <div><h3 class="generation-field-label">Keep Original Aspect</h3>
       <button type="button" role="switch" aria-checked="false" id="orig"></button></div>
  <div><h3 class="generation-field-label">Enable Safety Checker</h3>
       <button type="button" role="switch" aria-checked="false" id="safety"></button></div>
  <div><h3 class="generation-field-label">Sync Mode</h3>
       <button type="button" role="switch" aria-checked="false" id="sync"></button></div>
  <script>
    window.__clicked = []
    for (const s of document.querySelectorAll('[role=switch]'))
      s.addEventListener('click', () => window.__clicked.push(s.id))
  </script>
</body>"""

# The randomizer flips on a coin toss, so one pass proves nothing either way. Enough passes that
# a switch which CAN be flipped effectively always is: at even odds, twenty-five passes leave a
# one-in-thirty-million chance of never touching it.
PASSES = 25


async def main():
    from playwright.async_api import async_playwright
    from oa_current_model import RUN
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            for mtype, expect_input_switch in (("T2I", False), ("T2V", False),
                                               ("I2I", True), ("V2V", True)):
                clicked = set()
                for _ in range(PASSES):
                    pg = await b.new_page()
                    await pg.set_content(FORM)
                    RUN.begin_model(name="Probe", platform_name="Probe", model_type=mtype,
                                    text_fields=[], help_tooltips={}, started_at=0)
                    await rnd._randomize_remaining_elements(pg)
                    clicked |= set(await pg.evaluate("() => window.__clicked") or [])
                    await pg.close()

                chk("%s: the input-picture switch is %s"
                    % (mtype, "flipped" if expect_input_switch else "left alone"),
                    ("orig" in clicked) == expect_input_switch,
                    "clicked %s over %d passes — a text-in model has no original to preserve, "
                    "and turning that on is what the site refused" % (sorted(clicked), PASSES))

                # AND THE REST OF THE FORM IS STILL EXERCISED. A rule that quietly stopped
                # flipping everything would pass the check above on every model type and remove
                # the variety the run exists to produce.
                chk("  and the other switches are still flipped",
                    {"safety", "sync"} <= clicked,
                    "only %s was touched in %d passes — the randomizer has stopped randomizing"
                    % (sorted(clicked), PASSES))
        finally:
            await b.close()


asyncio.run(main())

print()
print("AND IT USES THE ONE SHARED LIST OF TYPES")
src = io.open(os.path.join(BASE, "oa_randomize.py"), encoding="utf-8").read()
chk("the media-consuming types are not written out again", "MEDIA_IN_TYPES" in src
    and "'I2I', 'I2V', 'I23D', 'V2V', 'A2A'" not in src,
    "a second copy of the list; the next type the site adds gets added to one of them")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
