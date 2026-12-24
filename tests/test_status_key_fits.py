"""The Status Key lists every colour on screen, and fits without collapsing.

TWO REQUESTS, one change: "can we fit a tan info into the status key, also rearrange the key so
that everything fits properly, even with edit verification, without collapsing, maybe make 2
rows?"

WHY IT WAS RUNNING OUT OF ROOM. The key was a stacked list, one entry per line. Five statuses,
the amber retry, and — new — the tan no-thumbnail warning is seven lines; turning Edit
Verification on adds a heading and two more. That is enough to exceed the sidebar's height on a
shorter window, at which point the whole section drops to its compact swatches-only form and the
labels disappear. Paired into two columns the same nine entries take five lines.

WHY THE LABELS HAD TO SHRINK. The sidebar is 228px wide with 14px of padding, so a column is
about 97px, of which the swatch, the info icon and their gaps take roughly 28. "Confirmed
(2 of 2)" does not fit in what is left — it would wrap, or push the icon out of its column.
"Confirmed 2/2" says the same in a third of the width and the full sentence is one hover away.

THE RULE THIS PROTECTS: a key that omits a colour you can see on the cards is worse than no key.
That is why the amber retry was added after being asked about twice, and why the tan warning is
in here the same day it started appearing.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


SRC = io.open(os.path.join(BASE, "frontend/src/components/StatusLegend.tsx"),
              encoding="utf-8").read()
CARD = io.open(os.path.join(BASE, "frontend/src/components/QueueCard.tsx"),
               encoding="utf-8").read()

print("1) THE TAN WARNING IS IN THE KEY")
chk("it has an entry", "'No thumbnail'" in SRC)
chk("in the same tan the card uses",
    "bg-unpublished" in SRC and "bg-unpublished/12" in CARD,
    "a swatch in a different tan to the card teaches the wrong colour")
chk("its explanation says it MIGHT be the site",
    "MIGHT be something wrong" in SRC,
    "the wording has to match the card's: some 3D results legitimately have no render")
chk("and says audio is never marked this way", "Audio is never marked" in SRC)
chk("and that it is in the run log too", "run log" in SRC)

print("\n2) EVERY COLOUR ON A CARD IS LISTED")
# The amber retry was missing for a long time and was asked about more than once. Both extras
# now come from one list, so adding a third cannot land in one variant and not the other.
chk("the extras are declared once", SRC.count("const EXTRAS") == 1)
chk("both extras are in it", "'Retrying'" in SRC and "'No thumbnail'" in SRC)
chk("the full form renders them", "...EXTRAS," in SRC,
    "spread into the same entry list as the statuses, so they cannot drift apart")
chk("and so does the compact form", "EXTRAS.map" in SRC,
    "the compact form is what shows on a short window — an extra missing there is invisible "
    "exactly when the key matters most")

print("\n3) TWO COLUMNS — the LAYOUT is measured next door, the SHARING is checked here")
# WHETHER TWO COLUMNS APPEAR IS NOT A QUESTION ABOUT SOURCE TEXT. `"entries.slice(i, i + 2)" in
# SRC` proves a pairing expression was typed. tests/test_status_key_really_fits.py renders the
# key and reads the x-positions — two columns at 14 and 118, no label ellipsised, the lone last
# entry still half-width, and the whole thing still worded with Edit Verification on at the size
# the app actually opens at.
#
# The one thing worth asking of the source is that both blocks go through the SAME component,
# because the failure that caused this rearrangement was the edit rows staying stacked while the
# status rows paired. That is a question about there being one implementation, not about pixels.
chk("both blocks use the same pairing component", SRC.count("<LegendRows") == 2,
    "leaving the edit rows stacked is what pushed the key over the height again")

print()
print("3b) AND THE TOOLTIP CANNOT BE CLIPPED — the two-column regression")
# The bubble is 170px wide with `right: 0`, so it grows LEFTWARD from its anchor. With one
# column every icon sat at the sidebar's right edge and that was always safe. In two columns the
# LEFT column's icon is near the middle, and 170px leftward from there runs off the sidebar —
# and off the window, since the sidebar is the leftmost thing on screen. It cannot even scroll
# into view: overflow-y:auto forces overflow-x to auto too, so it is simply clipped. Reported
# within a minute of shipping, with half a sentence cut off at the edge of the app.
#
# AND THIS CHECK SHIPPED THE BUG IT WAS WRITTEN TO PREVENT. It asserted the row carried
# `tip-anchor-row` — a class that is defined nowhere. The class that exists, and that does the
# one thing this section is about, is `tip-row`. So the assertion passed, the row was never a
# positioning context, and every bubble resolved against the sidebar instead: the exact clipping
# described above, still happening, with a green check next to it.
#
# The lesson is not "be careful with names". It is that a check comparing source text to a name
# only proves the two strings agree — it cannot know whether the name means anything. What
# catches this is tests/test_interface_budget.py section 4, which asks the stylesheet whether the
# class exists at all; this section can only say which class was intended.
# SO THE CLIPPING ITSELF IS MEASURED NOW, in test_status_key_really_fits.py: every legend
# tooltip is opened and its bounding box compared against the window. That is the only check
# that could have caught the failure described above, because it asks where the bubble ENDED UP
# rather than which class somebody meant to type.
#
# What is left here is the structural half — that the anchor is the row and not the whole block.
# Both stop the clipping, so the measurement cannot tell them apart, and the difference matters:
# `bottom: calc(100% + 7px)` is measured from the anchor, so anchoring to the block would float
# every bubble above the entire key.
chk("the anchor is the ROW, not the whole block", SRC.count("tip-row") == 1,
    "anchoring to the whole block also stops the clipping, but `bottom: calc(100% + 7px)` is "
    "measured from the anchor — every bubble would then float above the entire key")

chk("no entry is left as a bare stacked row",
    "flex flex-col gap-1\">\n        {STATUS_ORDER" not in SRC)

print("\n4) THE LABELS FIT THE COLUMN")
# ~97px per column, minus ~28px for swatch + icon + gaps, leaves ~69px of text. At roughly
# 0.54em per character in this face, that is 69 / (size * 0.54) characters.
#
# THE SIZE IS READ FROM THE TYPE SCALE, not written here. It used to be the literal 9.5px the
# label happened to carry, and when the interface moved onto a shared scale (index.css) this
# budget silently described a size the app no longer uses. A budget derived from a constant
# that lives somewhere else is a budget that is right until the day it quietly isn't.
# The 0.558em coefficient is not invented: it is this project's own prior calibration, backed
# out of the rule this replaced (13 characters fit in ~69px at 9.5px type → 69/(13*9.5)).
#
# It is read from WHICHEVER STEP THE LABEL ACTUALLY USES, found in the component, rather than a
# step named here — so moving the label up or down the scale re-derives the budget instead of
# leaving a check that describes a size the label no longer has. That is exactly what happened
# the first time: the label moved from a literal 9.5px onto the scale, the budget did not, and
# it went on passing while describing nothing.
_css = io.open(os.path.join(BASE, "frontend", "src", "index.css"), encoding="utf-8").read()
_step = re.search(r"truncate\s+text-(ui-[a-z0-9]+)", SRC).group(1)
_label_px = float(re.search(rf"--text-{_step}:\s*([\d.]+)px;", _css).group(1))
_budget = int(69 / (_label_px * 0.558))
print(f"     labels use --text-{_step} at {_label_px:g}px, so about {_budget} characters fit")
def _block(name):
    """The contents of one `const <name> ... = { ... }` table, and nothing around it."""
    i = SRC.index(f"const {name}")
    return SRC[SRC.index("{", i):SRC.index("}", i)]


labels = (re.findall(r":\s+'([^']+)'", _block("LABEL:"))
          + re.findall(r":\s+'([^']+)'", _block("EDIT_LABEL:"))
          + re.findall(r"label: '([^']+)'", SRC))
chk("some labels were actually found", len(labels) >= 7, labels)
toolong = [x for x in labels if len(x) > _budget]
chk("every label fits in a column", not toolong,
    f"too long for ~97px at {_label_px:g}px type: {toolong}")
chk("the long form is still reachable on hover",
    "const TIP" in SRC and "InfoTip tip={tip}" in SRC,
    "shortening the label is only acceptable because the sentence is one hover away")

print("\n5) THE CELL CANNOT SPILL OUT OF ITS COLUMN")
chk("cells are allowed to shrink", "min-w-0" in SRC,
    "without this a long label makes the grid column grow instead of truncating")
# Asserted as the PROPERTY, not the pixel value it happened to be set at. This read
# `"truncate text-[9.5px]" in SRC` and broke the day the interface moved onto a shared type
# scale — not because anything about the label changed, but because the check was pinned to a
# number that had deliberately moved somewhere else.
chk("labels truncate rather than wrap",
    bool(re.search(r"truncate\s+text-ui-[a-z0-9]+", SRC)),
    "the label must truncate, at whatever step of the scale it is set to")
chk("and the info icon keeps its size", "ml-auto flex-shrink-0" in SRC,
    "the tooltip anchors to this icon and grows leftward — it must stay inside the sidebar")

print("\n6) ONE CELL COMPONENT, not four copies")
chk("every entry renders through the same cell", SRC.count("function LegendItem") == 1)
chk("and there are no hand-built rows left",
    SRC.count("rounded-full ${swatch}") == 1,
    "a copy is how the amber row ended up with different spacing to the others")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
