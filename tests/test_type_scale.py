"""Every text size in the interface comes from one scale, and nothing a person reads is tiny.

WHAT THIS IS FOR. The app had grown twenty-three distinct font sizes — 6.5, 7, 7.5, 8, 8.5, 9,
9.5, 10, 10.5, 11, 11.5, 12, 12.5, 13, 15, 16, 17, 18, 19, 20, 22, 24, 28 — with no relationship
between any of them. Each was picked on its own, in the moment, and each was defensible; the
pile was not. An independent review scored the interface's readability 47 out of 100 and named
this as the reason, and the smallest text a person had to READ was 6.5px.

Neither half of that fixes itself. A scale decays one hurried `text-[11.5px]` at a time, and
nobody notices because each addition is half a pixel from something that already exists. So the
rule is enforced rather than remembered.

FOUR THINGS ARE CHECKED, and each one fails for a different real reason:

  1. THE SCALE EXISTS AND HAS A FLOOR, and the floor is a ratchet that may only rise. It began
     at 9px and is 10px since the scale stepped up a notch. This is the readability rule itself —
     if a future tuning pass drops a step to win back some space, that is the 47 coming back and
     it should not pass silently.

  2. TEXT USES THE SCALE. A raw pixel size on ordinary text is what the scale replaced.

  3. ICON GLYPHS ARE EXEMPT, BUT THE EXEMPTION ONLY SHRINKS. About seventeen sizes are single
     characters used as icons (✨ ☾ ☀ 📦 ◻ ♥ ×, the carets, the credit mark), sized by eye
     against the control they sit in. Pinning a picture to a text step would resize icons to
     satisfy a rule about prose. So they keep literal values — and the count is a ratchet, so
     the exemption cannot quietly become the place new one-off sizes go to hide.

  4. THE CARD TITLE STILL FITS ITS PLATE. This is the one that actually bit. Card titles size
     themselves to the plate: a short name gets two larger lines, a long one gets three smaller
     ones. Those sizes come from the scale, which is the point — but it means tuning the scale
     upward pushes three lines past the plate, and the failure is a title clipped mid-word on the
     busiest surface in the app, on some models and not others. Nothing else would catch it: it
     renders, it looks deliberate, and only a person reading a long model name would ever know.
     It fired on the first step up, and the plate went 36px -> 38px in response.

     Its quieter half: an empty spacer stands in for the title in the flow, and its value is the
     plate minus the card's top padding — a subtraction written nowhere. Both sides are read from
     the real code here, so the plate cannot grow without the spacer following it.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


SRC = os.path.join(BASE, "frontend", "src")
CSS = io.open(os.path.join(SRC, "index.css"), encoding="utf-8").read()

# The smallest a person should have to read. Below this, small text stops being compact and
# starts being a squint — 6.5px was the build stamp and the brand eyebrow.
FLOOR_PX = 10.0   # a ratchet: raised from 9 when the scale stepped up, and may only rise

# Ratchet. Raw pixel sizes left in the interface, all of them icon glyphs. May only come DOWN.
# Raising this number is how the scale would rot, so raising it is the edit that has to be
# argued for in a commit message rather than made in passing.
MAX_RAW_SIZES = 17


print("1) THE SCALE EXISTS, AND NOTHING ON IT IS TOO SMALL TO READ")
scale = {m.group(1): float(m.group(2))
         for m in re.finditer(r"--text-(ui-[a-z0-9]+):\s*([\d.]+)px;", CSS)}
chk(f"the scale is declared as tokens ({len(scale)} steps)", len(scale) >= 5, scale)
for name in ("ui-2xs", "ui-xs", "ui-sm", "ui-md", "ui-lg"):
    chk(f"  --text-{name} exists", name in scale)
# ONE NAMED EXCEPTION, AND IT IS CHECKED RATHER THAN TRUSTED.
#
# The build stamp is a diagnostic marker, not text anyone reads — it exists so a UI change that
# "didn't work" can be told apart from a window still running the old build. Raising it to the
# floor with everything else made it shout, and that was reported the first time it shipped.
#
# The danger of any exception is that it becomes the place one-off sizes go to hide, so it is
# permitted BY NAME and only by name, and it must be used in exactly one place. Widening it is
# an edit to this file, which is the point.
BELOW_FLOOR_OK = {"ui-stamp"}
too_small = {n: v for n, v in scale.items() if v < FLOOR_PX and n not in BELOW_FLOOR_OK}
chk(f"no step is below the {FLOOR_PX:g}px reading floor", not too_small,
    f"{too_small} — this is the 47/100 readability score coming back")
for name in BELOW_FLOOR_OK:
    uses = sum(io.open(os.path.join(r, f), encoding="utf-8").read().count(f"text-{name}")
               for r, _d, fs in os.walk(SRC) for f in fs if f.endswith((".tsx", ".ts")))
    chk(f"the below-floor exception --text-{name} is used exactly once ({uses})", uses == 1,
        f"{uses} uses — an exception used more than once is not an exception, it is a step")
chk("the steps are distinct", len(set(scale.values())) == len(scale),
    f"{scale} — two steps at the same size is not a scale, it is a rename")


print("\n2) TEXT USES THE SCALE; ONLY ICON GLYPHS KEEP A LITERAL SIZE")
RAW = re.compile(r"text-\[(\d+(?:\.\d+)?)px\]")
raw_hits = []
for root, _dirs, files in os.walk(SRC):
    for fn in files:
        if not fn.endswith((".tsx", ".ts")):
            continue
        path = os.path.join(root, fn)
        lines = io.open(path, encoding="utf-8").read().split("\n")
        for i, line in enumerate(lines):
            for m in RAW.finditer(line):
                # A GLYPH IS RECOGNISED BY WHAT IT RENDERS, not by sitting on an allow-list of
                # file names and line numbers. An allow-list rots the first time a file is
                # edited above one of its entries; this reads the element itself. The window is
                # the tag and what follows it, with comments stripped so an em dash in a note
                # above cannot vouch for the line below it.
                #
                # Five lines, not three: a className can wrap, and the glyph it sizes then sits
                # further down than the size does — the card's ♥ button is exactly that shape.
                # And matched case-INSENSITIVELY, because the two spellings are `{icon}` and
                # `<CreditIcon />` and a check that only knew the capitalised one flagged five
                # real icons on its first run.
                window = "\n".join(lines[i:i + 5])
                window = re.sub(r"//.*|/\*.*?\*/", "", window, flags=re.S)
                is_glyph = ("icon" in window.lower()               # {icon} or <SomethingIcon />
                            or any(ord(c) > 127 for c in window))  # ✨ ☾ ☀ 📦 ◻ ♥ × ▾ ▸
                if not is_glyph:
                    raw_hits.append(f"{os.path.relpath(path, SRC)}:{i+1} {m.group(0)}")

chk("no ordinary text carries a literal pixel size", not raw_hits,
    f"{raw_hits[:6]} — put it on the scale in index.css")

# AND THE STYLESHEET ITSELF, which the first version of this check walked straight past.
#
# It scanned .tsx/.ts only, so nine `font-size: 13px` declarations sitting in plain CSS rules —
# the info tooltip, the card error bubble, the scan progress bar — were never looked at. The
# check reported a clean scale while a third of the offenders were in the same file the scale
# is declared in. A guard that only covers the places you happened to think of reads exactly
# like a guard that covers everything.
css_raw = re.findall(r"font-size:\s*[\d.]+px", CSS)
chk("the stylesheet's own rules use the scale too", not css_raw,
    f"{css_raw} — these live in index.css, not in a component")

total_raw = sum(len(RAW.findall(io.open(os.path.join(r, f), encoding="utf-8").read()))
                for r, _d, fs in os.walk(SRC) for f in fs if f.endswith((".tsx", ".ts")))
print(f"     {total_raw} literal size(s) remain, all icon glyphs (ratchet: {MAX_RAW_SIZES})")
chk("the glyph exemption has not grown", total_raw <= MAX_RAW_SIZES,
    f"{total_raw} > {MAX_RAW_SIZES} — the exemption is where one-off sizes would hide")
chk("...and the ratchet is not slack", total_raw >= MAX_RAW_SIZES - 3,
    f"{total_raw} vs {MAX_RAW_SIZES} — tighten MAX_RAW_SIZES, or this stops catching anything")

# The inline size on the card title must come from the scale too, or the busiest text in the
# app is the one piece exempt from the rule.
card = io.open(os.path.join(SRC, "components", "QueueCard.tsx"), encoding="utf-8").read()
chk("the card title's size comes from the scale, not a number",
    "var(--text-ui-" in card and not re.search(r"size:\s*\d", card),
    "an inline fontSize written as a number is off the scale by definition")


print("\n3) THE CARD TITLE STILL FITS ITS PLATE")
# Both sides of the arithmetic are read from the real code — the plate's height from the class
# that draws it, and each title step from the token it names.
plate = re.search(r"qcard-plate[^\"]*h-\[(\d+)px\]", card)
chk("found the title plate's height", bool(plate), "the plate class changed shape")
plate_px = int(plate.group(1)) if plate else 0
print(f"     the plate is {plate_px}px tall")

steps = re.findall(r"size:\s*'var\(--text-(ui-[a-z0-9]+)\)',\s*lines:\s*(\d+),\s*lh:\s*([\d.]+)",
                   card)
chk(f"found the title's size steps ({len(steps)})", len(steps) >= 2, steps)
for tok, lines_s, lh_s in steps:
    px = scale.get(tok)
    if px is None:
        chk(f"  {tok} is a real scale step", False, f"{tok} is not in index.css")
        continue
    needed = px * float(lh_s) * int(lines_s)
    chk(f"  {int(lines_s)} line(s) of --text-{tok} ({px:g}px x {lh_s}) needs {needed:.1f}px",
        needed <= plate_px,
        f"{needed:.1f}px in a {plate_px}px plate — long model names clip mid-word")

# AND THE SPACER UNDER IT IS THE PLATE'S HEIGHT IN DISGUISE. The title is positioned against the
# card's top edge and takes no space in the flow, so an empty div reserves the room the badges
# must start below. Its value is the plate minus the card's 13px top padding — a subtraction
# written nowhere, with nothing in the markup tying the two together. Grow the plate, forget the
# spacer, and the badges slide under the glass; that is a silent visual bug, not an error.
CARD_PAD_TOP = 13
spacer = re.search(r'aria-hidden="true" className="h-\[(\d+)px\]"', card)
chk("found the spacer that stands in for the title", bool(spacer))
if spacer and plate_px:
    got, want = int(spacer.group(1)), plate_px - CARD_PAD_TOP
    chk(f"  the spacer is the plate minus the card's top padding "
        f"({plate_px} - {CARD_PAD_TOP} = {want}px)", got == want,
        f"the spacer says {got}px — the badges will sit {want - got:+d}px off")


# AND THE CATALOGUE CARD RESERVES TWO LINES OF THE SAME NAME. Same arithmetic, different card,
# and this one was silent. Every card in the Catalog grid reserves a fixed height for its name
# so a one-line name does not render shorter than a two-line one beside it — and that height was
# 27px, correct for 10px type at 1.35 line-height. The scale stepped up, the type became 11px, and
# two lines needed 29.7px: a long name clipped by three pixels, or the box grew and dragged its
# whole row with it.
#
# The queue card's plate failed loudly on the same change. This one had nothing watching it. The
# lesson is not "check the catalogue card too" — it is that every fixed height reserving N lines
# of scaled type is the same latent bug, so both are now read from the real values on both sides.
model_card = io.open(os.path.join(SRC, "components", "ModelCard.tsx"), encoding="utf-8").read()
mc = re.sub(r"/\*.*?\*/", "", model_card, flags=re.S)
mc = re.sub(r"^\s*//.*$", "", mc, flags=re.M)
# THE LINE HEIGHT IS A TOKEN NOW, not a literal in the class. This read `leading-[1.35]`
# straight out of the markup; when the line-height axis was closed and that became
# `leading-card`, the pattern stopped matching and this reported that the card had changed
# shape. Resolving the token from the stylesheet is the better read anyway - it now checks
# the value the browser will actually use rather than a copy of it.
m = re.search(r'min-h-\[(\d+)px\][^"]*text-(ui-[a-z0-9]+) leading-([a-z\d.]+)', mc)
chk("found the catalogue card's reserved name height", bool(m), "the name class changed shape")
if m:
    reserved, tok, lh_name = int(m.group(1)), m.group(2), m.group(3)
    _lh = re.search(r'--leading-' + re.escape(lh_name) + r':\s*([\d.]+)', CSS)
    chk(f"  the name line height (--leading-{lh_name}) is a defined token", bool(_lh),
        'the card asks for a line height the stylesheet does not define')
    lh = float(_lh.group(1)) if _lh else 0.0
    px = scale.get(tok, 0)
    needed = px * lh * 2                      # the class clamps to two lines
    print(f"     the name box reserves {reserved}px; two lines of --text-{tok} "
          f"({px:g}px x {lh}) need {needed:.1f}px")
    chk("  two lines of the model name fit the space reserved for them", needed <= reserved,
        f"{needed:.1f}px in {reserved}px — long names clip, or the row grows unevenly")


# AND THE NAME KEEPS CLEAR OF THE CONTROLS IN ITS OWN CORNERS. The strip across the top of a
# queue card is 38px and holds three things: the status mark on the left, the name centred, and
# the remove x on the right. The name is CENTRED, so it grows toward both edges at once, and the
# only thing stopping it reaching a corner control is its own side padding.
#
# That padding was 22px while the controls reached 26 and 30, and the collision was reported with
# a screenshot: "XAI - Grok Imagine (Edit)" with the favourite heart drawn straight through the
# closing bracket. Two separate changes had pushed past it — the type scale stepping up made more
# names long enough to reach, and the confirmed status mark became a short pill for its second
# tick, growing from 16px wide to about 22.
#
# So it is arithmetic, not an eyeball: both sides are read out of the component.
# SPACING COMES IN THREE SPELLINGS NOW, so this reads all three rather than one. It used to match
# `px-\[(\d+)px\]` literally, which meant naming the mark's 3px padding `px-hair` — a rename that
# moved nothing — silently stopped the arithmetic below from finding it. A geometry check that
# only understands one way of writing a number is a check that fails on tidying up.
LADDER = dict(re.findall(r"--spacing-([a-z]+):\s*(\d+)px", CSS))


def spacing(token):
    """Pixels for `[13px]`, `2.5`, or a named ladder step — however it happens to be written."""
    token = token.strip("-")
    if token.startswith("["):
        return float(token.strip("[]").removesuffix("px"))
    if token in LADDER:
        return float(LADDER[token])
    return float(token) * 4          # Tailwind's own scale: the number times four


STEP = r"(?:\[\d+px\]|[\d.]+|[a-z]+)"
pad = re.search(rf"overflow-hidden px-({STEP}) text-center", card)
mark = re.search(rf"absolute top-2 left-({STEP}) [^\"]*?min-w-(\d+)[^\"]*?px-({STEP})", card)
chk("found the name's side padding", bool(pad), "the title class changed shape")
chk("found the status mark's offset, width and padding", bool(mark), "the badge class changed")
if pad and mark:
    padding = spacing(pad.group(1))
    # left-2 is 8px, min-w-4 is 16px. The mark's own side padding applies on both sides, and a
    # two-tick glyph can push past the minimum width.
    offset, min_w, own_pad = spacing(mark.group(1)), int(mark.group(2)) * 4, spacing(mark.group(3))
    reach = offset + min_w + own_pad * 2
    print(f"     the name is padded {padding:g}px; the status mark reaches {reach:g}px")
    chk("  the name cannot reach the status mark", padding >= reach,
        f"{padding:g}px of clearance against a control reaching {reach:g}px — the name is centred, "
        f"this collides on exactly the long names people notice")


print("\n4) THE SCALE IS DOCUMENTED WHERE IT IS TUNED")
# The values are a judgment call the owner is expected to revisit. A bare list of numbers with
# no note of what each is for is how a scale gets a step added to it.
block = CSS[CSS.find("THE TYPE SCALE"):CSS.find("--text-ui-display")]
chk("the scale block explains why it exists", "23 distinct font sizes" in block)
chk("and says the floor is the deliberate change", "9px is gone" in block or "under 9px" in block)
chk("every step says what it is for", block.count("/*") >= len(scale) - 2, block.count("/*"))


print("\n5) THE TYPEFACE THE SCALE IS TUNED FOR IS ACTUALLY THERE")
# THE SUMS WERE RIGHT ABOUT A FONT THAT WAS NOT PRESENT. `font-family: 'Inter'` sat in the
# stylesheet with no @font-face, no font file anywhere in the project, and nothing in index.html
# — and Inter is not on stock Windows, so every screen rendered in Segoe UI Variable. Section 4
# above verifies the card-title clamp arithmetic to a tenth of a pixel against Inter's metrics,
# and it was being applied to a different font's metrics the whole time. Nothing noticed, because
# a missing webfont does not error; it silently substitutes.
import glob                                                              # noqa: E402

FONT_DIR = os.path.join(BASE, "frontend", "src", "fonts")
faces = re.findall(r"@font-face\s*\{(.*?)\}", CSS, re.S)
chk(f"the stylesheet declares @font-face ({len(faces)})", len(faces) >= 1,
    "asking for a font family is not shipping one")

wanted = re.search(r"font-family:\s*'([^']+)'", CSS[CSS.index("body {"):])
family = wanted.group(1) if wanted else None
chk(f"body asks for {family!r}", bool(family))
chk("  ...and an @font-face defines it", any(f"'{family}'" in f for f in faces),
    f"body renders in {family} only if something here provides it")

on_disk = sorted(os.path.basename(p) for p in glob.glob(os.path.join(FONT_DIR, "*.woff2")))
chk(f"the font files are in the project ({len(on_disk)}: {', '.join(on_disk)})", bool(on_disk),
    "an @font-face pointing at a file that is not there fails exactly as silently")

for f in faces:
    m = re.search(r"url\(['\"]?\./fonts/([^'\")]+)", f)
    if m:
        chk(f"  @font-face -> fonts/{m.group(1)} exists",
            os.path.exists(os.path.join(FONT_DIR, m.group(1))))

# A woff2 is 'wOF2'. A helpful 404 page saved under a .woff2 name is not, and would fail the
# same silent way — which is the whole subject of this section.
for name in on_disk:
    with open(os.path.join(FONT_DIR, name), "rb") as fh:
        chk(f"  {name} is a real woff2", fh.read(4) == b"wOF2", "wrong magic bytes")

# SIL Open Font License: shipping the font means shipping the licence.
chk("the font licence ships beside it", os.path.exists(os.path.join(FONT_DIR, "OFL.txt")))

# The fallback is named rather than left to system-ui, because the fallback is what this
# rendered as for months and is therefore the one proven to hold the layout.
chk("a real fallback is named after it",
    "Segoe UI" in CSS[CSS.index("body {"):CSS.index("body {") + 600],
    "if the webfont fails to load, the layout should land on the font it was built against")


print("\n6) HIERARCHY IS CARRIED BY SIZE, NOT ONLY BY WEIGHT AND CAPS")
# THE SCALE HAD A TOP HALF AND NOTHING USED IT. 262 of 274 uses — 95% — were text-ui-2xs, -xs or
# -sm: 10, 11 and 12px. Three sizes inside a two-pixel band, with -md used 8 times and -lg 4.
# Hierarchy was therefore carried entirely by weight, caps and colour, which is the specific
# thing that makes a screen read as engineer-made even when it is perfectly consistent.
#
# A budget, not a target: this is the shape the interface decayed INTO, so it needs a number
# watching it the same way the step count does. It may only come down.
SRC = os.path.join(BASE, "frontend", "src")
steps = [s for s in scale if s.startswith("ui-") and s not in ("ui-stamp", "ui-num", "ui-display")]
counts = {}
for path in glob.glob(os.path.join(SRC, "**", "*.tsx"), recursive=True) + \
        glob.glob(os.path.join(SRC, "*.ts")):
    body = io.open(path, encoding="utf-8", errors="replace").read()
    for s in steps:
        counts[s] = counts.get(s, 0) + len(re.findall(rf"\btext-{re.escape(s)}\b", body))

total = sum(counts.values()) or 1
small = counts.get("ui-2xs", 0) + counts.get("ui-xs", 0) + counts.get("ui-sm", 0)
share = small / total
# 0.956 -> 0.952. BARELY MOVED, AND THAT IS THE HONEST RESULT of the change that prompted this
# check: the headings went from 10px to 12px, and 12px is INSIDE the band. The owner chose that
# over 13.5px deliberately — enough that a heading stops being the same size as the badge beneath
# it, without re-spacing the compact rows this interface is built around.
#
# So this number is not currently a lever on hierarchy; it is a floor under how bad the spread is
# allowed to get, and it may only come down. What DID improve is not visible here at all: a
# heading and the row it labels are now different sizes, where before they were both 10px. If a
# later pass wants the number itself to move, the move is taking some headings to text-ui-md.
MAX_ONE_BAND = 0.953
print("   " + "  ".join(f"{s}={counts.get(s, 0)}" for s in steps))
chk(f"no more than {MAX_ONE_BAND:.1%} of type sits in the 10-12px band ({share:.1%})",
    share <= MAX_ONE_BAND,
    "three sizes two pixels apart cannot express a hierarchy; the headings are the lever")
chk(f"the budget matches reality ({share:.1%})", share > MAX_ONE_BAND - 0.02,
    f"it has improved to {share:.1%} — lower MAX_ONE_BAND in this file to lock that in")


print("\n6b) THE TWO TYPE AXES THAT HAD NO SCALE AND NO RATCHET")
# SIZE, SHAPE AND SPACING EACH HAD A CLOSED SET AND A BUDGET. LINE HEIGHT AND WEIGHT HAD
# NEITHER, and they decayed in the same way, for the same reason: pressure goes wherever the
# guard is not. Seven line-heights shipped - three Tailwind names and four written inline, and
# three of those four (1.3, 1.35, 1.4) are within one pixel of each other at the sizes this app
# uses. Five weights shipped, two of them used once and three times.
#
# NAMING THEM CHANGED NO PIXELS. Every value is the value that was already there, so this is a
# rename that makes the count visible - the same move the spacing ladder made, and checkable
# rather than eyeballed. WHETHER THREE NEAR-IDENTICAL LINE HEIGHTS SHOULD BECOME ONE is a
# question about how the app should look, so it is not decided here.
MAX_LINE_HEIGHTS = 7
MAX_WEIGHTS = 5

lh, weights = {}, {}
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if not fn.endswith(".tsx"):
            continue
        # COMMENTS STRIPPED. This suite's own notes name the values it counts, and a
        # check that reads its own explanation is this project's most repeated mistake.
        body = re.sub(r"/[*].*?[*]/", "", io.open(os.path.join(here, fn), encoding="utf-8").read(), flags=re.S)
        body = re.sub(r"^[ 	]*//.*$", "", body, flags=re.M)
        for m in re.finditer(r"(?<![\w-])leading-\[?([\w.]+)\]?", body):
            lh.setdefault(m.group(1), []).append(fn)
        for m in re.finditer(r"(?<![\w-])font-(thin|extralight|light|normal|medium|                             semibold|bold|extrabold|black)(?![\w-])".replace(" ", ""), body):
            weights.setdefault(m.group(1), []).append(fn)

print(f"   line heights: {sorted(lh)}")
print(f"   weights: {sorted(weights)}")
chk(f"no more than {MAX_LINE_HEIGHTS} line heights ({len(lh)})", len(lh) <= MAX_LINE_HEIGHTS,
    f"{sorted(lh)} - name it in index.css beside the others")
chk("  the line-height budget matches reality", len(lh) == MAX_LINE_HEIGHTS,
    f"budget says {MAX_LINE_HEIGHTS}, reality is {len(lh)} - lower it in this file")
chk(f"no more than {MAX_WEIGHTS} font weights ({len(weights)})", len(weights) <= MAX_WEIGHTS,
    f"{sorted(weights)} - a sixth weight is a distinction nobody can see")
chk("  the weight budget matches reality", len(weights) == MAX_WEIGHTS,
    f"budget says {MAX_WEIGHTS}, reality is {len(weights)} - lower it in this file")

# AND NO LINE HEIGHT IS WRITTEN AS A LITERAL ANY MORE. That is the part that closes the axis:
# a named set beside a free-form escape hatch is not a set.
inline = sorted(v for v in lh if v.replace(".", "").isdigit())
chk(f"no line height is written as a raw number ({len(inline)})", not inline,
    f"{inline} - these are --leading-title/head/card/cell now")

print("\n7) A HEADING IS DEFINED ONCE")
# Thirty-two headings were typed inline in six mutually-different specs while SECTION_LABEL — the
# constant written to fix exactly that, with a comment describing the fix — had ZERO importers
# anywhere in the app. The comment claimed a consolidation that had never happened.
UI = io.open(os.path.join(SRC, "ui.ts"), encoding="utf-8").read()
LABELS = re.findall(r"export const ([A-Z_]*LABEL[A-Z_]*)\s*=", UI)
chk(f"the shared heading styles exist ({', '.join(LABELS)})", len(LABELS) >= 2)

importers = set()
inline = []
for path in glob.glob(os.path.join(SRC, "**", "*.tsx"), recursive=True):
    body = io.open(path, encoding="utf-8", errors="replace").read()
    name = os.path.basename(path)
    if any(re.search(rf"\b{L}\b", body) for L in LABELS):
        importers.add(name)
    # An uppercase run carrying its own size is a heading spec typed at the call site.
    for line in body.splitlines():
        if "uppercase" in line and re.search(r"\btext-ui-(2xs|xs|sm|md)\b", line) \
           and "tracking-caps" in line and not any(L in line for L in LABELS):
            inline.append(f"{name}: {line.strip()[:60]}")

chk(f"the shared styles are actually used ({len(importers)} files)", len(importers) >= 12,
    "a constant nobody imports is a comment, not a fix")

# THE ASSERTION THAT ACTUALLY PROTECTS THE CHANGE. The band share above cannot see a revert:
# putting SECTION_LABEL back to text-ui-xs moves its uses from one step in the 10-12 band to
# another, and the percentage does not budge. What must not come back is a heading the same size
# as the thing it labels — which is what it was, at 10px, identical to the badges beneath it.
ORDER = ["ui-2xs", "ui-xs", "ui-sm", "ui-md", "ui-lg"]


def step_of(const):
    m = re.search(rf"export const {const}\s*=\s*\n?\s*'([^']+)'", UI)
    if not m:
        return None
    hit = re.search(r"\btext-(ui-[a-z0-9]+)\b", m.group(1))
    return hit.group(1) if hit else None


sec, grid = step_of("SECTION_LABEL"), step_of("GRID_LABEL")
chk(f"SECTION_LABEL is on the scale ({sec})", sec in ORDER, str(sec))
chk(f"GRID_LABEL is on the scale ({grid})", grid in ORDER, str(grid))
chk(f"a section heading is bigger than a dense-grid column head ({sec} > {grid})",
    sec in ORDER and grid in ORDER and ORDER.index(sec) > ORDER.index(grid),
    "a heading the same size as the cells under it is not a heading — that was the defect")
# AT LEAST THE CONTROL STEP, and this is the version that has teeth. My first attempt here only
# asserted "bigger than the grid column head" — and a mutation putting SECTION_LABEL back to
# text-ui-xs sailed through it, because 11px IS bigger than 10px. The check agreed with a revert
# it existed to prevent.
#
# text-ui-sm is what buttons, controls and sidebar rows use. A heading smaller than the buttons
# beside it is not labelling anything; that is the state this section is about.
CONTROL_STEP = "ui-sm"
chk(f"a section heading is at least the control step ({sec} >= {CONTROL_STEP})",
    sec in ORDER and ORDER.index(sec) >= ORDER.index(CONTROL_STEP),
    f"{sec} is smaller than the buttons it sits among — headings were at 10px, identical to "
    f"the pills and badges above which they were supposed to be a level")
MAX_INLINE_HEADINGS = 0
chk(f"no heading is still typed at its call site ({len(inline)})",
    len(inline) <= MAX_INLINE_HEADINGS,
    "; ".join(inline[:4]) + "  — add a named style in ui.ts instead")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
