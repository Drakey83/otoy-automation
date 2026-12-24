"""A stated limit is learned even when the site does not say which field it is about.

HEYGEN AVATAR 3 AND 4 (DIGITAL TWIN) FAILED THREE TIMES EACH IN ONE RUN with:

    Server rejected generation: Invalid form configuration
    Validation error: must be <= 2

and no field name anywhere in it. The bound parsed perfectly; there was simply nothing to attach
it to, so nothing was learned and every attempt repeated the same mistake.

WHY NEITHER EXISTING GUARD COULD CATCH IT. The proactive clamp reads a field's own bounds from the
DOM and from the model's tooltips. The site renders this control as `min=0, max=9999` — its label
literally reads "voice.speed input. From undefined to undefined" — while its API rejects anything
above 2. So the DOM says one thing, the API means another, and the tooltip says nothing at all.
The only place the truth appears is the rejection, which names no field.

AND THE FORM ANSWERS THE QUESTION THE MESSAGE LEAVES OPEN. This model has exactly ONE number input.
A bound with no field name is unattachable in general and perfectly unambiguous here — there is
nothing to guess between.

BOUNDED BY BEING UNAMBIGUOUS RATHER THAN BY BEING CLEVER: with two or more numeric fields the
guess is silent. Attaching a limit to the wrong field would clamp a setting nobody asked about and
quietly change what the run is testing, which is worse than not learning it.
"""

import asyncio
import io
import json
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


import oa_form_prefill as fp                                             # noqa: E402
import oa_selfheal as sh                                                 # noqa: E402

# The real rejection, verbatim from the run log.
ERR = ("Server rejected generation: Invalid form configurationValidation error: must be <= 2\n"
       "Validation error: must be null\nValidation error: must match a sch")

# HeyGen's shape: one number input, labelled the way the site labels it.
ONE_NUMBER = """<!doctype html><body>
  <div><span>voice.speed input. From undefined to undefined</span>
       <input type="number" min="0" max="9999" step="0.1" value="1"></div>
  <div><span>Prompt</span><textarea></textarea></div>
</body>"""

# The same form with a second number, where guessing would be a coin flip.
TWO_NUMBERS = """<!doctype html><body>
  <div><span>voice.speed input. From undefined to undefined</span>
       <input type="number" min="0" max="9999" step="0.1" value="1"></div>
  <div><span>Seed</span><input type="number" min="0" max="99999" value="42"></div>
</body>"""


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            print("1. THE FORM NAMES THE FIELD THE MESSAGE DOES NOT")
            pg = await b.new_page()
            await pg.set_content(ONE_NUMBER)
            label = await fp._sole_numeric_label(pg)
            chk("the only number input is identified", bool(label) and "speed" in (label or ""),
                "got %r — without a label there is nothing to attach the limit to" % (label,))
            await pg.close()

            pg = await b.new_page()
            await pg.set_content(TWO_NUMBERS)
            two = await fp._sole_numeric_label(pg)
            chk("  and with two numbers it declines to choose", two is None,
                "got %r — attaching a limit to the wrong field clamps a setting nobody asked "
                "about and changes what the run is testing" % (two,))
            await pg.close()

            print("2. AND THE LIMIT IS LEARNED FROM THE REAL REJECTION")
            store = os.path.join(BASE, "learned_constraints.json")
            before = io.open(store, encoding="utf-8").read() if os.path.exists(store) else None
            try:
                learned = sh._learn_constraint_from_error("__probe_model__", ERR, label)
                chk("the bound is attached and persisted", learned is True,
                    "the site stated 'must be <= 2' and nothing was learned, so the next attempt "
                    "repeats the same mistake — three times, in the run this comes from")
                if learned:
                    saved = json.load(io.open(store, encoding="utf-8")).get("__probe_model__") or {}
                    got = next(iter(saved.values())) if saved else {}
                    chk("  and it is the limit the site actually stated (max 2)",
                        got.get("max") == 2,
                        "stored %r" % (got,))
                # WITHOUT the hint it must still decline — the hint is what makes it possible, and
                # if it learned anyway the one-field rule would be decorative.
                chk("  and without an unambiguous field it still declines",
                    sh._learn_constraint_from_error("__probe_model_2__", ERR) is False,
                    "a bound with no field and no single candidate was attached to something")
            finally:
                # The store is real, load-bearing data — put it back exactly as it was.
                if before is None:
                    if os.path.exists(store):
                        os.remove(store)
                else:
                    io.open(store, "w", encoding="utf-8").write(before)
        finally:
            await b.close()


asyncio.run(main())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
