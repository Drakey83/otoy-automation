"""The site's style list is the site's, and "no style" is asked for by meaning.

WHAT CHANGED. On 2026-09-09 dev turned the Style control from a lightbox into a dropdown and
renamed its first entry from "Auto" to "None". Beta-prod and prod have not had that change, so
BOTH names are live at once and the app runs against all three environments.

WHY THAT IS DANGEROUS RATHER THAN COSMETIC. Nothing about the submission changed: style rides
as a top-level multipart field on /api/generate —

    name="styleId"  ->  vintage

— a slug, exactly as before. So when _set_the_style_to looks for an option reading "Auto",
finds nothing, and returns False, the request still goes out carrying the site's DEFAULT of
"auto". In the recorded request bodies that is indistinguishable from a style we chose. A
failure that leaves correct-looking evidence behind is the kind this project keeps paying for.

THREE PLACES HARD-CODED THE WORD: the picker's own bank, the test that tells a built-in preset
from a custom saved style (where "None" would have been offered to a Recraft model as somebody's
saved style), and the avatar repair, which resets the style and reports success to the run.

AND THE VOCABULARY WAS HELD TWICE. oa_text_banks.STYLES to choose from, and a separate
oa_profiles._BTN_STYLE to keep style names OUT of the generic button pass — already drifted:
the second still named Photorealism and Watercolor and had never heard of Classic Anime, Anime
Figure, Ultra Realism V2 or Landscape. A style name it does not know is one that pass may press
at random. Derived from the one list now, with the live list read from the page.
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
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}" + ("" if cond else "   " + extra))
    ok = ok and bool(cond)
    return bool(cond)


import oa_profiles as prof                                               # noqa: E402
import oa_widgets as w                                                   # noqa: E402
from oa_text_banks import STYLES                                         # noqa: E402

# The two shapes the site has right now, verbatim from the picker.
DEV_DROPDOWN = ["None", "Classic Anime", "Modern Anime", "Anime Figure",
                "Ultra Realism", "Ultra Realism V2", "Landscape"]
PROD_LIGHTBOX = ["Auto", "Steampunk", "Cyberpunk", "Noir", "Vintage"]

print("no style is asked for by meaning, not by name")
chk("dev's dropdown -> 'None'", w.the_option_that_means_no_style(DEV_DROPDOWN) == "None",
    repr(w.the_option_that_means_no_style(DEV_DROPDOWN)))
chk("prod's lightbox -> 'Auto'", w.the_option_that_means_no_style(PROD_LIGHTBOX) == "Auto",
    repr(w.the_option_that_means_no_style(PROD_LIGHTBOX)))
chk("a picker with neither says so", w.the_option_that_means_no_style(["Vintage"]) is None)
chk("an empty list says so", w.the_option_that_means_no_style([]) is None)
# VERBATIM, because the answer goes straight back to _set_the_style_to, which matches on exact
# text. Reading a name one way and using it another is what made the picker refuse every
# custom style it was handed.
chk("the site's own spelling comes back untouched",
    w.the_option_that_means_no_style(["Preset\nAuto"]) == "Preset\nAuto")
chk("and a style merely CONTAINING the word is not it",
    w.the_option_that_means_no_style(["Automotive", "Nonered"]) is None,
    "a substring match would reset the style to a real one")

print()
print("one vocabulary, not two")
missing = [s for s in STYLES if s not in prof._BTN_STYLE]
chk(f"every style the bank knows is kept out of the button pass ({len(STYLES)})", not missing,
    f"the generic pass may press: {missing}")
for name in ("Classic Anime", "Anime Figure", "Ultra Realism V2", "Landscape", "None", "Auto"):
    chk(f"  {name!r} is excluded", name in prof._BTN_STYLE,
        "this pass presses ungrouped unknown buttons at random")
# The check that would have caught the drift: the two lists must not be independently written.
import io                                                                # noqa: E402
import re                                                                # noqa: E402
_src = io.open(os.path.join(BASE, "oa_profiles.py"), encoding="utf-8").read()
_code = re.sub(r'"""[\s\S]*?"""', "", "\n".join(l.split("#", 1)[0] for l in _src.splitlines()))
_assign = re.search(r"_BTN_STYLE\s*=\s*(.+?)\n(?=\S|\n)", _code, re.S)
chk("_BTN_STYLE is derived from STYLES rather than written out again",
    bool(_assign) and "STYLES" in _assign.group(1),
    "a second hand-written copy is how it drifted the first time")


print()
print("the picker reads the page, and handles both shapes of picker")


class FakePage:
    """Enough of a page to drive the reader: a picker button and a list of rows."""

    def __init__(self, options, role="radio", has_button=True):
        self.options, self.role, self.has_button = options, role, has_button
        self.escaped = False

    async def evaluate(self, js, *a):
        if "Select style" in js and "querySelectorAll" not in js:
            return self.has_button          # the has-picker probe, and the click
        if "querySelectorAll" in js:
            return list(self.options)
        return None

    async def wait_for_selector(self, sel, timeout=0):
        assert '[role="radio"]' in sel and '[role="option"]' in sel, sel
        if not self.options:
            raise RuntimeError("nothing appeared")
        return True

    async def wait_for_timeout(self, ms):
        return None

    class _KB:
        def __init__(self, outer):
            self.outer = outer

        async def press(self, key):
            self.outer.escaped = key == "Escape"

    @property
    def keyboard(self):
        return FakePage._KB(self)


async def main():
    global ok
    pg = FakePage(DEV_DROPDOWN, role="option")
    got = await w.the_styles_this_site_offers(pg)
    chk("dev's dropdown is read", got == DEV_DROPDOWN, f"got {got}")
    chk("  and the popup is closed behind it", pg.escaped,
        "a picker left open covers Create — that is a dead run, not a cosmetic problem")

    pg = FakePage(PROD_LIGHTBOX, role="radio")
    chk("prod's lightbox is read too", await w.the_styles_this_site_offers(pg) == PROD_LIGHTBOX)

    # A MODEL WITH NO STYLE CONTROL is most of them, and must cost nothing and raise nothing.
    chk("no picker -> no styles", await w.the_styles_this_site_offers(
        FakePage(DEV_DROPDOWN, has_button=False)) == [])
    chk("a picker that will not open -> no styles",
        await w.the_styles_this_site_offers(FakePage([])) == [])

    class Dead:
        async def evaluate(self, *a, **k):
            raise RuntimeError("the page is gone")

        @property
        def keyboard(self):
            raise RuntimeError("gone")
    chk("a dead page is not an error", await w.the_styles_this_site_offers(Dead()) == [])


asyncio.run(main())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
