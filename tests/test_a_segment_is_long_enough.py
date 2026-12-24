"""A start before its end is not enough — the site often wants a GAP, and says so in words.

TWO MODELS, TWO DIFFERENT WAYS OF SAYING IT, run of 2026-08-30:

    Mirelo Ai - SFX v1.6 (Inpaint Audio)
        "The start and end times for your segment need to be at least one second apart."
    Workflow Utilities (Blend Video)
        "Your end time must be after your start time."

The healer answered both by setting every START to 1.0 and never looking at the end. For Mirelo
that leaves a segment of 1.0 -> 1.4 when the roll was low, which is refused for exactly the same
reason. For Blend Video it is worse than useless: with an end of 0.4 already on the form, moving
the start to 1.0 CREATES the fault the message is complaining about, and the retry earns the
identical sentence.

THE NUMBER IS A WORD. "at least one second apart" carries no digit, so the existing reader — a
digits-only pattern — found nothing and the whole rule evaporated. The site writes small counts
out in words more often than not.

WHAT MUST NOT HAPPEN is the end being dragged in on a form where it was fine. A segment the
model needs is not ours to shorten: an end that already clears the start is left exactly where
it is, and only one at or below the start is moved. That case is the last check here and it is
the one that keeps this from trading a rejection for a different rejection.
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


import oa_selfheal as S                                                  # noqa: E402


def form(start, end):
    """Wrapped the way the site wraps a field — the label is a sibling heading, and the reader
    that finds it deliberately stops before <body>."""
    return """<!doctype html><body><div class="panel">
    <div class="row"><div class="generation-field-label">Start Time</div>
      <div><input id="s" type="number" value="%s"></div></div>
    <div class="row"><div class="generation-field-label">End Time</div>
      <div><input id="e" type="number" value="%s"></div></div>
    </div></body>""" % (start, end)


MIRELO = ("The start and end times for your segment need to be at least one second apart. "
          "Please adjust the duration.")
BLEND = "Your end time must be after your start time. Please adjust the times."


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        try:
            async def run(msg, start, end):
                pg = await b.new_page()
                await pg.set_content(form(start, end))
                did = await S._heal_a_start_that_is_not_before_its_end(pg, msg)
                s = await pg.eval_on_selector("#s", "e => parseFloat(e.value)")
                e = await pg.eval_on_selector("#e", "e => parseFloat(e.value)")
                await pg.close()
                return did, s, e

            print("\nA GAP NAMED IN WORDS — 'at least one second apart'")
            did, s, e = await run(MIRELO, "0.2", "0.6")
            chk("it repaired something", did is True)
            chk("  and the segment is now at least a second long", e - s >= 1.0,
                f"start {s}, end {e}, gap {round(e - s, 2)} — the same refusal again")

            print("\n...and 'the end must be after the start', with an end that is not")
            # The fault this one has to avoid CREATING: moving the start past a low end.
            did, s, e = await run(BLEND, "0.1", "0.4")
            chk("it repaired something", did is True)
            chk("  and the end really is after the start", e > s,
                f"start {s}, end {e} — moving the start alone puts it AFTER the end, which is "
                f"the very thing the site is complaining about")

            print("\n...but an end that already clears the start is LEFT ALONE")
            # A segment the model needs is not ours to shorten. This is the check that keeps
            # the repair from trading one rejection for another.
            did, s, e = await run(BLEND, "0.1", "9.5")
            chk("the end was not touched", e == 9.5,
                f"end became {e}: shortening a segment nobody complained about swaps this "
                f"rejection for a different one")
            chk("  and the start still moved", s == 1.0, f"start {s}")
        finally:
            await b.close()


asyncio.run(main())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
