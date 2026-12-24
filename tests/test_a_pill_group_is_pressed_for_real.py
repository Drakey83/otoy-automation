"""A pill group is pressed with the mouse, because a synthetic click does nothing here.

Sync Lipsync v2 and v3 failed every attempt of every run with

    "The sync mode you entered isn't valid. Please choose from: 'cut_off', 'loop',
     'bounce', 'silence', or 'remap'."

and the run log shows the right answer being chosen each time:

    self-heal: invalid choice → set an allowed value (button:Cut off), retrying

Opening the form settled it: sync mode is a row of pill buttons reading "Cut off", "Loop",
"Bounce", "Silence", "Remap" — the display forms of the site's own five values, which the
matcher already normalises correctly. The button found was the right one. It simply was not
pressed: the setter called `el.click()`, and this site's React does not act on that.

THE PROJECT HAD ALREADY PAID FOR THIS TWICE. `click_create` drives the mouse by coordinate,
with a comment saying why; so does the "Add another" opener, confirmed live on 2026-07-21.
The pill groups are the same kind of control and were still using the synthetic call.

THE PAGE BELOW ONLY LISTENS FOR REAL POINTER EVENTS, which is what makes this a test rather
than a restatement: `el.click()` dispatches no pointerdown, so a synthetic press leaves the
selection where it was and the check fails.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.argv.append("--no-browser")

from playwright.async_api import async_playwright                # noqa: E402
from oa_widgets import _ensure_enum_field, _set_enum_field       # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


# Sync Lipsync's real shape: a heading, then pills whose text is the DISPLAY form of the
# site's values ('cut_off' → "Cut off").
PAGE = """
<div class="field-block">
<div class="generation-field-label">Sync Mode</div>
<div id="pills">
  <button type="button">Cut off</button>
  <button type="button">Loop</button>
  <button type="button">Bounce</button>
  <button type="button">Silence</button>
  <button type="button">Remap</button>
</div>
</div>
<div class="generation-field-label">Chosen</div>
<input type="text" id="chosen" value="">
<script>
  // ONLY A REAL POINTER COUNTS, exactly like the site's own controls. A synthetic
  // el.click() dispatches no pointerdown, so it leaves this untouched.
  for (const b of document.querySelectorAll('#pills button')) {
    b.addEventListener('pointerdown', () => {
      document.getElementById('chosen').value = b.textContent.trim();
    });
  }
</script>
"""


async def main():
    global ok
    async with async_playwright() as pw:
        br = await pw.chromium.launch()
        page = await br.new_page()
        await page.set_content(PAGE)

        print("\nthe site's value finds the button showing its display form")
        got = await _set_enum_field(page, "sync mode", ["cut_off", "loop", "bounce"])
        chosen = await page.eval_on_selector("#chosen", "e => e.value")
        chk("the setter reports it pressed a button", bool(got) and "button" in str(got))
        chk("...and the page actually registered the press", chosen != "")
        # 'cut_off' is offered first, and its display form is "Cut off".
        chk("the button that moved is the one the value names", chosen == "Cut off")

        print("\nand a synthetic click on this page would NOT have counted")
        await page.set_content(PAGE)
        await page.evaluate("""() => {
            const b = Array.from(document.querySelectorAll('#pills button'))
                .find(x => x.textContent.trim() === 'Loop');
            b.click();
        }""")
        chk("a plain el.click() leaves the selection where it was",
            await page.eval_on_selector("#chosen", "e => e.value") == "")

        print("\nthe underscore/space difference is handled, in both directions")
        for value, want in (("cut_off", "Cut off"), ("remap", "Remap"), ("silence", "Silence")):
            await page.set_content(PAGE)
            await _set_enum_field(page, "sync mode", [value])
            chk(f"{value!r} presses {want!r}",
                await page.eval_on_selector("#chosen", "e => e.value") == want)

        print("\nand a value the group does not offer presses nothing")
        await page.set_content(PAGE)
        res = await _set_enum_field(page, "sync mode", ["nonexistent_mode"])
        chk("nothing is pressed", await page.eval_on_selector("#chosen", "e => e.value") == "")
        chk("...and the setter says so", not res or "button" not in str(res))

        # THE HEALER WAS ONLY ONE OF THREE. The same synthetic click sat in the FILL-time
        # setter too — twice, once for an inline group and once for an option in an opened
        # dropdown — so a model could be given a valid choice at fill time and submit
        # without it, with nothing in the log to say so. Fixing the healer alone would have
        # left the ordinary path broken for every model with a pill group.
        print("\nthe fill-time setter presses for real as well")
        await page.set_content(PAGE)
        state = await _ensure_enum_field(page, "Sync Mode",
                                         ["cut_off", "loop", "bounce", "silence", "remap"])
        chosen = await page.eval_on_selector("#chosen", "e => e.value")
        chk("it reports a selection", state == "selected")
        chk("...and the page registered the press", chosen != "")
        chk("...and what it pressed is one of the offered pills",
            chosen in ("Cut off", "Loop", "Bounce", "Silence", "Remap"))

        # A GROUP THAT ALREADY HAS A SELECTION IS LEFT ALONE, or every run would re-roll a
        # value the site had already settled on.
        await page.set_content(PAGE.replace(
            '<button type="button">Loop</button>',
            '<button type="button" aria-pressed="true">Loop</button>'))
        state2 = await _ensure_enum_field(page, "Sync Mode", ["cut_off", "loop"])
        chk("an already-selected group is not touched",
            state2 == "already"
            and await page.eval_on_selector("#chosen", "e => e.value") == "")

        await br.close()


asyncio.run(main())
print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
