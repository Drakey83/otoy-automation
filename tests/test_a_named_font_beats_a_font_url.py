"""A box that publishes named answers is never handed a link.

    "We couldn't download the font you selected. Please check that the font path is correct
     and try again."                                       Auto caption, reported 2026-09-03

The answer was in the field's own tooltip the whole time:

    "Font for generated captions. Choose one in 'Arial','Standard','Garamond',
     'Times New Roman','Georgia', or pass a url to a .ttf file"

Five values that cannot fail to download, and one that can. The media router claimed the field
because its LABEL contains the word "font" — which is right for Ideogram v3 (Layerize Text),
whose four Font File Url fields genuinely take links and publish no examples at all, and wrong
here. The distinguishing fact is not in the label; it is that this field publishes names.

TWO HALVES, because the owner asked for both:
  the fill    a field publishing named choices is not a media field, so no link is reached for
  the heal    and if a link is ever refused anyway, the tooltip's names are what goes in next

AND ONE RULE, NOT TWO COPIES. oa_text_fields already read those names when choosing what to
TYPE; the pass that decides whether a box wants a FILE never saw them. Both read the same
regex out of oa_model_knowledge now, which is the only reason the two can agree.
"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
failures = []

import oa_form_prefill as fp                                             # noqa: E402
import oa_model_knowledge as mk                                          # noqa: E402
import oa_selfheal as sh                                                 # noqa: E402
import oa_text_fields as tf                                              # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

print("1. THE FIELD'S OWN TOOLTIP IS READ AS A LIST OF ANSWERS")
_names = mk.the_names_a_field_offers("Auto caption", "txt_font")
if sorted(_names) != sorted(["Arial", "Standard", "Garamond", "Times New Roman", "Georgia"]):
    failures.append(f"Auto caption's font names came back as {_names} — the sentence-shaped "
                    f"enum in its description is what this whole suite depends on")
else:
    print(f"   'Choose one in …' yields {_names}")

# ASKED BY THE NOUN TOO, because the error message says "font", not "txt_font".
if not mk.the_names_a_field_offers("Auto caption", "font"):
    failures.append("the bare noun 'font' resolves to no field — the heal below reads its noun "
                    "out of the site's sentence and has nothing else to look it up by")
else:
    print("   and the bare word 'font' finds the same field")

# AND ONLY WHERE THE SITE REALLY OFFERS NAMES.
if mk.the_names_a_field_offers("Ideogram v3 (Layerize Text)", "font_file_h1_url"):
    failures.append("Ideogram's Font File Url appears to publish names — it does not, and "
                    "treating it as though it does would stop the only link that works")
else:
    print("   while a genuine font-FILE field publishes none")

print("2. THE FILL DOES NOT REACH FOR A LINK")
RUN.model_name = RUN.platform_name = "Auto caption"
_fam = fp._family_a_field_is_asking_for("Txt Font", "", ["txt_font"], None)
if _fam is not None:
    failures.append(f"'Txt Font' is still claimed as a {_fam} field, so a link from the "
                    f"{_fam} pool goes in and the site cannot download it")
else:
    print("   'Txt Font' is no longer claimed by the media router")

_typed = tf._schema_published_value("Txt Font", "txt_font")
if _typed not in _names:
    failures.append(f"the value typed into the font box is {_typed!r}, which is not one of the "
                    f"names the site offers ({_names})")
else:
    print(f"   and the value typed into it is one of the site's own names ({_typed!r})")

# THE OTHER DIRECTION STILL WORKS — a wrong True here breaks a model that needs the link.
RUN.model_name = RUN.platform_name = "Ideogram v3 (Layerize Text)"
if fp._family_a_field_is_asking_for("Font File H1 Url", "", ["font_file_h1_url"], None) != "font":
    failures.append("Ideogram's Font File Url is no longer routed to the font pool — that "
                    "model cannot enable Create until four of them hold a link")
else:
    print("   and a real font-FILE field is still given one")

print("3. AND IF A LINK IS REFUSED ANYWAY, THE NAMES ARE WHAT GOES IN NEXT")
# THE PROPERTY, NOT THE SENTENCE. Asserting the exact wording would pass for the wrong reason
# the day the site rephrases it; what must hold is that a complaint about fetching a NAMED
# thing yields that thing's name.
for text, want in (
        ("We couldn't download the font you selected. Please check that the font path is "
         "correct and try again.", "font"),
        ("We could not fetch the voice you provided.", "voice"),
        ("Unable to load the style you chose, try again.", "style"),
        ("Something else entirely went wrong.", None)):
    m = sh._A_THING_IT_COULD_NOT_FETCH.search(text)
    got = (m.group(1).strip() if m else None)
    if got != want:
        failures.append(f"the site saying {text[:44]!r} yields {got!r}, expected {want!r} — the "
                        f"heal looks the field up by this noun and can do nothing without it")
if not any("yields" in f for f in failures):
    print("   the noun the site complains about is read out of its own sentence")

# AND THE HEAL ITSELF IS RUN, not merely the regex it happens to contain.
#
# The first version of this section stopped at the pattern above, and blinding the heal's own
# use of it — `m = None`, one line, the whole branch dead — sailed straight through. Testing a
# rule is not testing the thing that consults it, which is the same lesson the slot guards
# taught four times over the same week.
import asyncio                                                           # noqa: E402

RUN.model_name = RUN.platform_name = "Auto caption"
_asked = []
_real_typer = sh.type_into_the_box_under_the_label


async def _record(page, label, value):
    _asked.append((label, value))
    return True


sh.type_into_the_box_under_the_label = _record
try:
    _fired = asyncio.run(sh._heal_a_named_choice_the_site_could_not_fetch(
        None, "We couldn't download the font you selected. Please check that the font path "
              "is correct and try again."))
    _quiet = asyncio.run(sh._heal_a_named_choice_the_site_could_not_fetch(
        None, "The generation timed out. Please try again."))
finally:
    sh.type_into_the_box_under_the_label = _real_typer

if not _fired:
    failures.append("the heal declined the very message it was written for — the site said it "
                    "could not download the font and nothing put a name in")
elif not _asked or _asked[-1][1] not in _names:
    failures.append(f"the heal typed {_asked[-1:] or 'nothing'} — it must be one of the names "
                    f"the field itself publishes ({_names}), or it has fixed nothing")
elif _quiet:
    failures.append("the heal fired on an unrelated timeout message — it would overwrite a "
                    "field the site never complained about")
else:
    print(f"   and running it puts {_asked[-1][1]!r} into {_asked[-1][0]!r}, "
          f"while an unrelated failure leaves the form alone")

# AND THE HEAL IS REACHABLE. A branch nothing dispatches to is the defect this project keeps
# paying for — four separate fill paths had to be found for one slot rule the same week.
with open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8") as _fh:
    _src = _fh.read()
if _src.count("_heal_a_named_choice_the_site_could_not_fetch") < 2:
    failures.append("the heal is defined but never dispatched to — it will never run")
else:
    print("   and the heal it feeds is wired into the dispatcher")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: a published name beats a link the site has to fetch")
