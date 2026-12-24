"""When the refusal's words do not match any heading, the VALUES it named still find the control.

WHAT THIS IS FOR. `_set_enum_field` is handed a subject noun — whatever the refusal called the
field — and will only touch a control with that noun in its surrounding text. That guard is
load-bearing: without it, a message about one field can rewrite another, which is a defect this
project has already paid for (a five-ancestor text sweep once let a "tile stride" complaint
reach the SEED box).

But the site does not promise its refusal uses the same words as its own heading. Sync Lipsync
v2 and v3 are refused

    "The sync mode you selected isn't valid. Please choose from 'cut_off', 'loop', 'bounce',
     'silence', or 'remap' to fix this."

and those five values are on the page as a pill group whose heading discovery reads as "Model
Selection". So `matchesSubj` excluded every button, the heal reported nothing to set, and both
models spent all three attempts resending the same value.

WHAT MAKES THE FALLBACK SAFE IS THE GROUP, and that is most of what this checks. A LONE button
whose text happens to be "loop" could be almost anything on a page this dense. Two or more of
the values the site just named, sitting side by side under one parent, is a choice group and can
be little else — the same evidence values_a_partner_allows already uses to name a field the
words could not.

Driven through a real browser, because the matching happens in the page.
"""
import asyncio
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


from oa_widgets import _set_enum_field                                   # noqa: E402

MODES = ["cut_off", "loop", "bounce", "silence", "remap"]

# The heading is the one discovery actually reads on this form, and it is not "Sync Mode".
MISLABELLED = """<!doctype html><body>
<div class="row"><div class="generation-field-label">Model Selection</div>
  <div id="grp">""" + "".join(
    f'<button id="b{i}">{m.replace("_", " ").capitalize()}</button>' for i, m in enumerate(MODES)
) + """</div></div>
<script>document.querySelectorAll('#grp button').forEach(b =>
  b.addEventListener('click', () => b.setAttribute('data-picked','1')));</script>
</body>"""

# A LONE BUTTON IS NOT A GROUP. One allowed word, nowhere near the subject, must stay untouched:
# this is the case the fallback would break if it matched on a single value.
LONE = """<!doctype html><body>
<div class="generation-field-label">Playback</div>
<button id="only">Loop</button>
<script>document.querySelectorAll('button').forEach(b =>
  b.addEventListener('click', () => b.setAttribute('data-picked','1')));</script>
</body>"""

# AND THE SUBJECT STILL WINS WHEN IT MATCHES. The fallback runs only after the ordinary path
# finds nothing; if it started pre-empting a correct heading match, every field the healer
# already sets correctly would start being chosen by value instead.
LABELLED = """<!doctype html><body>
<div class="row"><div class="generation-field-label">Decoy</div>
  <div id="wrong"><button id="w0">Loop</button><button id="w1">Bounce</button></div></div>
<div class="row"><div class="generation-field-label">Sync Mode</div>
  <div id="right"><button id="r0">Loop</button><button id="r1">Bounce</button></div></div>
<script>document.querySelectorAll('button').forEach(b =>
  b.addEventListener('click', () => b.setAttribute('data-picked','1')));</script>
</body>"""


async def main():
    from playwright.async_api import async_playwright
    global ok
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            print("\nTHE HEADING DOES NOT SAY 'SYNC MODE', AND THE VALUES DO")
            pg = await b.new_page()
            await pg.set_content(MISLABELLED)
            got = await _set_enum_field(pg, "sync mode", MODES)
            picked = await pg.eval_on_selector_all(
                "#grp button[data-picked]", "els => els.map(e => e.textContent)")
            chk("a value was set despite the heading", bool(got), f"returned {got!r}")
            chk("  and exactly one option was pressed", len(picked) == 1, f"pressed {picked}")
            chk("  and it is one the site said it would accept",
                bool(picked) and picked[0].lower().replace(" ", "_") in MODES,
                f"pressed {picked}")
            await pg.close()

            print("\n...but a LONE button matching one value is never pressed")
            pg = await b.new_page()
            await pg.set_content(LONE)
            got = await _set_enum_field(pg, "sync mode", MODES)
            hit = await pg.eval_on_selector_all("button[data-picked]", "els => els.length")
            chk("nothing was clicked", hit == 0,
                "one stray button whose text happens to be an allowed word is not a choice "
                "group, and pressing it changes what the run is testing")
            chk("  and it reports that it did nothing", not got, f"returned {got!r}")
            await pg.close()

            print("\n...and a control the subject DOES name still wins")
            pg = await b.new_page()
            await pg.set_content(LABELLED)
            await _set_enum_field(pg, "sync mode", MODES)
            right = await pg.eval_on_selector_all("#right button[data-picked]", "e => e.length")
            wrong = await pg.eval_on_selector_all("#wrong button[data-picked]", "e => e.length")
            chk("the control under the matching heading was used", right == 1, f"got {right}")
            chk("  and the decoy group was left alone", wrong == 0,
                "the fallback must run AFTER the subject match, never instead of it")
            await pg.close()
        finally:
            await b.close()


asyncio.run(main())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
