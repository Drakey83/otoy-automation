"""A badge inside a queue card has ONE fill, and it is the blurred one.

THE REPORT, two messages, one cause: "why are these badges no longer feathered like they were"
and "i dont think they are as transparent as they were, this needs to be fixed in both dark and
light theme".

The badge appears in seven places — the Add-models grid, the catalog catalog, the run log,
the delete and discovery modals — and only inside a queue card does it get the soft-edged
treatment, because only there does it sit over a result picture. Applying the blur everywhere
put roughly 1,100 blur filters on screen the moment the catalog opened, which is what made
"All" glitch; so the blurred layer is scoped to the card's badge row and everywhere else paints
a plain fill.

WHAT WENT WRONG. The plain fill was painted INLINE, with a comment saying the queue card's own
rule would override it. It cannot. An inline style beats every selector short of !important, so
inside a card the badge kept its hard-edged background AND grew the blurred layer behind it:

  * the hard edge sat on top of the soft one, so there was no feather to see, and
  * two coats of the same 65% fill composite to about 88%, so the pills went visibly solid.

Both symptoms, one line. The fill is now published as a custom property and painted by a RULE,
which the card's two-class selector outranks honestly.

WHY THIS FILE EXISTS RATHER THAN A NOTE. Nothing about the broken version looks wrong in the
source — the CSS was correct, the badge was correct, and the interaction between them was
invisible in both. The only place it shows up is the built stylesheet and the inline style
attribute, so that is what gets checked.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


FRONT = os.path.join(BASE, "frontend", "src")
BADGES = ["components/TypeBadge.tsx", "components/UnpublishedBadge.tsx",
          "components/QueueCard.tsx"]

print("1) NO BADGE PAINTS ITS OWN FILL INLINE")
for rel in BADGES:
    src = io.open(os.path.join(FRONT, rel), encoding="utf-8").read()
    # An inline `background:` whose value is the pill ground — the exact thing that outranked
    # the card's rule. Other inline backgrounds (none today) would be a different question.
    inline = re.findall(r"^\s*background:\s*[`'\"].*--color-pill-ground.*$", src, flags=re.M)
    chk(f"{rel} publishes the fill, does not paint it",
        not inline,
        f"{len(inline)} inline fill(s) — an inline style cannot be overridden by the card's "
        f"rule, so the pill keeps a hard edge AND doubles its opacity")

for rel in BADGES:
    src = io.open(os.path.join(FRONT, rel), encoding="utf-8").read()
    chk(f"{rel} still publishes --pill-fill", "--pill-fill" in src,
        "without the variable the rule paints nothing and the badge disappears — which is how "
        "this was broken once before")

print()
print("2) THE STYLESHEET PAINTS IT, AND THE CARD CANCELS IT")
css = io.open(os.path.join(FRONT, "index.css"), encoding="utf-8").read()
chk("every badge gets a plain fill from the variable",
    re.search(r"\.qcard-pill\s*\{[^}]*background:\s*var\(--pill-fill\)", css) is not None,
    "the six non-card places a badge appears have no blurred layer, so this rule is their "
    "only fill")
chk("inside a card's badge row that fill is removed",
    re.search(r"\.qcard-badges\s+\.qcard-pill,\s*\n?\s*\.qcard-text\s*\{[^}]*background:\s*none",
              css) is not None,
    "two classes beat one, so no !important is needed — but if the scoped rule loses its "
    "second class the hard fill comes back")
chk("and the blurred layer is what remains",
    re.search(r"\.qcard-badges\s+\.qcard-pill::before[^{]*\{[^}]*filter:\s*blur", css)
    is not None)
chk("the blur is scoped to the card, not app-wide",
    ".qcard-pill::before" not in css.replace(".qcard-badges .qcard-pill::before", ""),
    "unscoped, opening the catalog built ~1,100 blur filters in one frame — that is the 'All' "
    "glitch")

print()
print("3) IT IS A PLAIN FILTER, NEVER backdrop-filter")
# The white-lines glitch. A backdrop-filter on these cards makes WebView2 mis-sample the shared
# backdrop texture and paint artifacts onto cards half a grid away.
# Comments stripped first: the rules around here TALK about backdrop-filter at length, saying
# not to use it, and a plain substring search reads that warning as the offence it warns about.
declarations = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
# BOTH ENDS ASSERTED, because str.find returns -1 rather than raising. A renamed class made the
# lower bound -1, the slice `[-1:something]` came out EMPTY, and "backdrop-filter" is not in an
# empty string — so the ban below passed while examining nothing at all. That ban is one of the
# six rules in CLAUDE.md, and it is the one that cost weeks to find.
_pill_at, _plate_at = declarations.find(".qcard-pill"), declarations.find(".qcard-plate")
chk("the card block was found at all", _pill_at >= 0 and _plate_at > _pill_at,
    f".qcard-pill at {_pill_at}, .qcard-plate at {_plate_at} — the slice below is empty or "
    f"backwards, and every ban applied to it would pass without looking at anything")
card_css = declarations[_pill_at:_plate_at]
chk("no backdrop-filter anywhere near the cards", "backdrop-filter" not in card_css,
    "this is the WebView2 white-lines glitch, and it is not subtle")
# THE NEGATIVE CONTROL HAS TO USE THE REAL HAYSTACK. This searched a literal typed on its own
# line — proving only that Python can find a substring in a string it was just handed. It was
# labelled "a check that can only pass is not a check", which was exactly right about itself.
#
# The real question is whether the SLICE is still pointing at the card rules. An empty or
# mislocated slice is the actual failure mode here: comment-stripping, a renamed class or a
# reordered stylesheet all silently reduce `card_css` to nothing, and "backdrop-filter is not in
# an empty string" passes forever.
chk("the slice really is looking at the card rules",
    len(card_css) > 200 and ".qcard" in card_css,
    f"{len(card_css)} chars — an empty or mislocated slice passes the check above no matter "
    f"what the stylesheet says")

print()
print("4) THE CAPTION HAS ROOM FOR ITS FEATHER TO TURN THE CORNER")
chk("the status line is padded at each end",
    re.search(r"\.qcard-text\s*\{[^}]*width:\s*max-content[^}]*padding:\s*0\s+5px", css)
    is not None,
    "sized to its own text with no padding, the fill starts at the first glyph and the soft "
    "edge has to fade across the letters instead of around them")
chk("and it still must not clip its own blur",
    re.search(r"\.qcard-text\s*\{[^}]*overflow:\s*visible", css) is not None,
    "clipping here is what flattened the feather into a hard rounded edge once already; the "
    "truncation belongs on the inner span")

print()
print("5) WHAT THE BROWSER ACTUALLY LOADS — the built stylesheet, not the source")
# The source can be right while the shipped bundle is stale: build.bat leaves every previously
# hashed stylesheet sitting in the folder, so reading "the css file" there can easily read one
# from an hour ago. Follow the hash index.html actually references.
built = None
for root in (os.path.join(BASE, "_ui"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation",
                          "_ui")):
    idx = os.path.join(root, "index.html")
    if not os.path.exists(idx):
        continue
    m = re.search(r'assets/[^"]*\.css', io.open(idx, encoding="utf-8").read())
    if not m:
        continue
    p = os.path.join(root, m.group(0).replace("/", os.sep))
    if os.path.exists(p):
        built = p
        break
if built is None:
    print("  (skipped one section: no built stylesheet found (run build.bat))")
else:
    b = io.open(built, encoding="utf-8").read()
    where = "the installed app" if "Programs" in built else "the repo"
    print(f"  ({where}: {os.path.basename(built)})")
    chk("the plain fill rule shipped", ".qcard-pill{background:var(--pill-fill)}" in b)
    chk("the card's cancellation shipped",
        re.search(r"\.qcard-badges \.qcard-pill,\.qcard-text\{[^}]*background:0 0", b)
        is not None,
        "minified, `background: none` becomes `background:0 0`")
    chk("the blurred layer shipped",
        re.search(r"\.qcard-badges \.qcard-pill:before[^{]*\{[^}]*blur\(2\.5px\)", b) is not None)
    chk("the caption padding shipped",
        re.search(r"\.qcard-text\{[^}]*padding:0 5px", b) is not None)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
