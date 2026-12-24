"""The fill presses buttons that are on the model's form, and nothing else.

WHAT THIS COST, and it was reported as the app "taking forever" and "stalling for very long
patches of time" — correctly:

    [slow] pressing '646k': 3.0s
    [slow] pressing '4': 3.0s

Neither is on any form. They are the credits widget and the account button in the app's own
header. Then the recorded button list for ElevenLabs - Voice Changer turned out to hold FORTY-ONE
entries, of which THIRTY were "More actions" — the menus on the result cards in the history grid
— plus a voice ID read off one of those cards. Six real settings; thirty-five things that cannot
be pressed, at up to three seconds apiece.

That is six seconds a model at the very least, on every model of every category. Asked directly:
"do i have to specify that i want this fixed on every specific catagory" — no. It was one bug.

WHY NOT FILTER BY NAME, which was the first attempt and would have shipped a regression: it
matched the SHAPE of the junk — a bare number, or a balance like 646k — and the catalogue says
that breaks real settings. `1`, `2` and `3` are "Number of images to generate" on 240 models;
`2K` and `4K` are resolutions; `32000` is a sample rate. A name cannot tell a setting from
furniture.

WHAT CAN is where the button sits. A form is a bounded region: the header is above it and the
result cards are beside it. So the page is asked once per model which button labels exist INSIDE
the form, and only those are pressed. Nothing needs re-scanning, a catalogue full of junk costs
one query instead of two minutes, and anything the site adds outside the form is excluded for
free — the same bounded-scope rule the upload slots use.

DRIVEN AGAINST A REAL BROWSER on a page built to the site's shape: a header with the credits
widget and the account button, the form with its own controls, and a grid of result cards each
carrying a "More actions" menu. Reading the source cannot tell you which buttons a query returns.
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


import oa_profiles as profiles                                          # noqa: E402

# THE SITE'S SHAPE: a header that is not part of the form, the form itself, and the history grid
# whose cards each have a menu. The real page nests them exactly like this, which is why a scan
# that collected "every button" collected all three.
PAGE = """<!doctype html><body>
  <header>
    <button aria-label="645,866 credits available. Click to purchase more.">646k</button>
    <button aria-label="Signed in as Someone. Open account settings in a new tab.">4</button>
    <button>Sign Out</button>
  </header>

  <main>
    <div class="panel">
      <div class="field">
        <div class="generation-field-label">Voice</div>
        <button>Rachel</button>
        <button>Antoni</button>
      </div>
      <div class="field">
        <div class="generation-field-label">Output Format</div>
        <button>Mp3 44100 128</button>
        <button>Wav</button>
      </div>
      <div class="field">
        <div class="generation-field-label">Number of images to generate</div>
        <button>1</button><button>2</button><button>3</button>
      </div>
      <div class="field">
        <div class="generation-field-label">Resolution</div>
        <button>2K</button><button>4K</button>
      </div>
      <button data-testid="submit-for-generation-button">Create</button>
    </div>

    <div class="history">
      <div class="card"><button aria-label="More actions">More actions</button>
        <span>Kling voice ID: 908256179750182958</span></div>
      <div class="card"><button aria-label="More actions">More actions</button></div>
      <div class="card"><button aria-label="More actions">More actions</button></div>
    </div>
  </main>
</body>"""

# A form with no Create button on it at all — the site mid-load. The answer then must be "I
# cannot tell", and the caller must press what it was going to press: refusing on a failed query
# would silently stop filling forms, which is far worse than filling one slowly.
NO_CREATE = PAGE.replace('data-testid="submit-for-generation-button"', 'data-nothing="x"') \
                .replace(">Create<", ">Nothing<")


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1200, "height": 900})

        await pg.set_content(PAGE)
        labels = await profiles._labels_on_the_form(pg)
        chk("the form's own buttons are found (%s)" % (len(labels or []),), bool(labels))
        if labels:
            for want in ("Rachel", "Antoni", "Mp3 44100 128", "Wav", "1", "2", "3", "2K", "4K"):
                chk("  %r is a setting and is kept" % want, want in labels,
                    "a real control was excluded, so that setting stops being exercised")
            for junk, why in (("646k", "the credits widget"),
                              ("4", "the account button"),
                              ("Sign Out", "the header"),
                              ("More actions", "a result card's menu")):
                chk("  %r is %s and is dropped" % (junk, why), junk not in labels,
                    "three seconds a model, every model, waiting for a button that is not there")

        # AND '4' IS THE CASE THAT MATTERS MOST, because it is both: the account button's text on
        # this site, and a legitimate option elsewhere ("Number of images"). Whether it is pressed
        # has to depend on where it is, which is the whole point of asking the page.
        await pg.set_content(PAGE.replace("<button>1</button><button>2</button><button>3</button>",
                                          "<button>4</button>"))
        both = await profiles._labels_on_the_form(pg)
        chk("'4' inside the form IS kept, while the header's '4' is not",
            bool(both) and "4" in both,
            "filtering by the name would have dropped a real 'Number of images' option — which "
            "is what the first attempt at this fix did")

        print()
        print("2) AND WHEN IT CANNOT TELL, IT DOES NOT REFUSE")
        await pg.set_content(NO_CREATE)
        chk("no Create button means 'cannot tell', not 'nothing'",
            await profiles._labels_on_the_form(pg) is None,
            "an empty answer would filter every button away and quietly stop filling forms")
        await b.close()


asyncio.run(main())

# ── AND THE FILL USES IT ────────────────────────────────────────────────────────────────────
print()
print("3) WIRED INTO THE STEP THAT WAS SLOW")
import ast  # noqa: E402
import io  # noqa: E402

src = io.open(os.path.join(BASE, "oa_profiles.py"), encoding="utf-8").read()
fn = next((n for n in ast.walk(ast.parse(src))
           if isinstance(n, ast.AsyncFunctionDef) and n.name == "_click_req_buttons"), None)
body = ast.unparse(fn) if fn else ""
chk("the button step asks which are on the form", "_labels_on_the_form(page)" in body,
    "it presses whatever was recorded, including the header and the cards")
chk("  and a 'cannot tell' answer presses everything as before",
    "if on_form is not None:" in body,
    "a failed query filters every button away, which stops forms being filled at all")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
