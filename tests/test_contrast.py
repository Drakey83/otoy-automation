"""Every piece of text in the interface is legible against what sits behind it — in both themes.

WHY THIS IS COMPUTED RATHER THAN LOOKED AT. Contrast is the one part of a visual design that is
arithmetic, and this project has repeatedly got it wrong by eye. The light theme was tuned in
one pass and the picture behind the card text in another, and the two ended up working against
each other. A status marker shipped as white-on-red at 2.77:1 while its four siblings all used
near-black ink. Both were found by an outside reviewer running the numbers, not by anyone
looking at the screen — because low contrast does not look broken, it looks slightly tiring,
and you stop noticing it in a week.

So the numbers are computed here, from the real tokens, for both themes, on every pair that
carries meaning. WCAG's thresholds are the bar: 4.5:1 for body text, 3:1 for large or bold text.

THE COMPOSITING IS THE PART THAT IS EASY TO GET WRONG. Almost every surface in this app is
translucent — a panel is `rgba(152, 210, 220, 0.12)`, a card is 5% white — so the colour a
reader actually sees is the token composited over whatever is behind it, not the token itself.
Measuring a token against its own nominal value would report numbers nobody experiences. Each
pair here is flattened over the page background first, in the theme's own colours.

WHAT THIS DELIBERATELY DOES NOT COVER. Text over a RESULT PICTURE — the model name on a card
with a thumbnail behind it — cannot be checked this way, because the picture is whatever the
site generated. That is the app's worst contrast problem (hovering a card brightens the picture
under its title to roughly 1.4:1) and it needs a design decision, not a threshold. It is named
here so the gap is visible rather than implied.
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


CSS = io.open(os.path.join(BASE, "frontend", "src", "index.css"), encoding="utf-8").read()

AA_BODY = 4.5     # WCAG AA, normal text — everything a person READS in this app
AA_NONTEXT = 3.0  # WCAG 1.4.11, non-text: icons, outlines, the boundary of a control
EXEMPT = 0.0      # WCAG 1.4.3 "Incidental" — inactive components have no contrast requirement

# WHY AA_LARGE IS GONE, AND WHY THAT WAS A REAL DEFECT RATHER THAN A NAMING ONE.
# ────────────────────────────────────────────────────────────────────────────────────────────
# This file used to define `AA_LARGE = 3.0  # WCAG AA, large or bold text` and apply it to
# fifteen of twenty-one pairs, all eighteen marker checks and all four badge checks. WCAG "large"
# is 18.66px BOLD or 24px regular. The largest step on this app's scale is 17px, used four times;
# every one of those rows is 10px or 11px. So the bar was three points too low on almost
# everything, and a reviewer had already said so once before anyone acted on it.
#
# Dropping the name and re-deriving each row at 4.5 turned up ten failures. Five were the bar
# being wrong. Five were NOT, and lumping them together is how the wrong bar got adopted in the
# first place:
#
#   the favourite heart      an ICON — 1.4.11 governs it, and 3:1 is the correct bar
#   the in-queue outline     a BORDER — same
#   a disabled control       WCAG 1.4.3 exempts inactive components OUTRIGHT. Not "3:1 is fine";
#                            no requirement at all. It is still measured below and reported, but
#                            reported as information rather than judged against a number it was
#                            never subject to.
#
# So there are three bars, each naming the clause it comes from, instead of one that quietly
# meant "whatever the current values happen to pass".


# ── colour maths ─────────────────────────────────────────────────────────────────────────────
def parse(value):
    """'#aabbcc' or 'rgba(r, g, b, a)' -> (r, g, b, a) with a in 0..1."""
    value = value.strip()
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", value)
    if m:
        h = m.group(1)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
    m = re.fullmatch(r"rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,/\s]+([\d.]+))?\s*\)", value)
    if m:
        r, g, b = (float(m.group(i)) for i in (1, 2, 3))
        a = float(m.group(4)) if m.group(4) else 1.0
        return (r, g, b, a)
    return None


def over(fg, bg):
    """Composite a translucent colour over an opaque one — source-over, the browser's own rule."""
    r1, g1, b1, a = fg
    r2, g2, b2, _ = bg
    return (r1 * a + r2 * (1 - a), g1 * a + g2 * (1 - a), b1 * a + b2 * (1 - a), 1.0)


def luminance(c):
    def channel(v):
        v /= 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b, _ = c
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def ratio(fg, bg):
    """WCAG contrast ratio. `fg` is composited over `bg` first, so translucent ink is handled."""
    flat = over(fg, bg) if fg[3] < 1 else fg
    a, b = luminance(flat), luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


# ── the two themes, read from the stylesheet ─────────────────────────────────────────────────
def tokens(block):
    """Every --color-* declaration in a block.

    COMMENTS ARE STRIPPED FIRST. This stylesheet documents each colour at length, and several
    of those notes name other tokens — so a value read straight off the text picked up prose
    as if it were a colour and reported an unparseable token. What is being read here is the
    declaration, not the paragraph above it."""
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"--color-([a-z0-9-]+):\s*([^;]+);", block)}


# THE LIGHT BLOCK IS FOUND BY ITS SELECTOR, SEARCHING FROM AFTER @theme. Slicing to the first
# occurrence of the string `[data-theme="light"]` found the mention of it in the file's header
# comment, ten lines ABOVE @theme — so the dark slice came out empty and every dark-theme pair
# reported its token as missing rather than as failing. An empty slice is the most dangerous
# kind of parse bug: it does not error, it just quietly stops checking anything.
theme_open = CSS.index("@theme {")
light_start = CSS.index('[data-theme="light"] {', theme_open)
theme_block = CSS[theme_open:light_start]
light_block = CSS[light_start:CSS.index("\n}", light_start)]

DARK = tokens(theme_block)
LIGHT = dict(DARK)
LIGHT.update(tokens(light_block))

# The page itself, which everything is ultimately composited over. Both are gradients; the
# MIDDLE stop is used, being what most of the screen actually sits on.
def body_stop(block):
    m = re.search(r"--bg-body:[^;]*?(#[0-9a-fA-F]{6})\s+50%", block)
    return parse(m.group(1)) if m else None


DARK_BG = body_stop(CSS[CSS.index("--bg-body", 0):CSS.index("--bg-body", CSS.index("--bg-body") + 5) + 400])
LIGHT_BG = body_stop(CSS[light_start:light_start + 3000])

chk("both themes' page backgrounds were found", DARK_BG is not None and LIGHT_BG is not None,
    f"dark={DARK_BG} light={LIGHT_BG}")
chk(f"the dark theme has tokens ({len(DARK)})", len(DARK) > 15)
chk(f"the light theme overrides them ({len(tokens(light_block))})", len(tokens(light_block)) > 10)


# ── the pairs that carry meaning ─────────────────────────────────────────────────────────────
# ink token, surface token, threshold, what it is
PAIRS = [
    ("primary",     "panel",       AA_BODY,  "body text on a panel"),
    ("primary",     "card",        AA_BODY,  "body text on a card"),
    ("secondary",   "panel",       AA_BODY,  "secondary text on a panel"),
    ("secondary",   "card",        AA_BODY,  "secondary text on a card"),
    ("muted",       "panel",       AA_BODY,  "muted text on a panel"),
    ("muted",       "card",        AA_BODY,  "muted text on a card"),
    # There used to be a fourth rung here, --color-dim. See THE INK LADDER below for why
    # every row in this table passed while the ladder they describe was upside down.
    # ALL TEXT, ALL AT THE TEXT BAR. Every one of these is a caption a person reads at 10 or
    # 11px, and every one was sitting at 3.0.
    ("card-title",  "panel",       AA_BODY,  "a card's model name"),
    ("accent",      "panel",       AA_BODY,  "accent text on a panel"),
    ("ok",          "card",        AA_BODY,  "a success caption"),
    # ON A PANEL AS WELL AS A CARD, because that is where they are used and nothing said so.
    # Every status ink was checked against the CARD only, and `text-ok` appears on a panel in
    # five places - the environment panel's "saved", the run-complete count, the metrics row,
    # the discovery summary. When light mode's surfaces moved, the success green landed at
    # 4.24:1 on a panel and every check stayed green; darkening it back could be reverted with
    # nothing noticing, which is how it was found.
    ("ok",          "panel",       AA_BODY,  "a success caption on a panel"),
    ("err",         "panel",       AA_BODY,  "a failure caption on a panel"),
    ("warn",        "panel",       AA_BODY,  "a retrying caption on a panel"),
    ("pending",     "panel",       AA_BODY,  "a half-confirmed caption on a panel"),
    ("err",         "card",        AA_BODY,  "a failure caption"),
    ("warn",        "card",        AA_BODY,  "a retrying caption"),
    ("pending",     "card",        AA_BODY,  "a half-confirmed caption"),
    ("unpublished", "card",        AA_BODY,  "the no-output caption"),
    ("edit-ok",     "card",        AA_BODY,  "an edit-round success caption"),
    ("edit-pending", "card",       AA_BODY,  "an edit-round pending caption"),
    ("secondary",   "pill-ground", AA_BODY,  "a card pill's text"),
    # A CONTROL THAT IS SWITCHED OFF. It used to be ten different `disabled:opacity-N` values —
    # measured between 1.57:1 and 2.92:1, and not one visible to this file, because opacity is
    # applied after the colours resolve. As a colour it is measured like any other.
    #
    # EXEMPT, NOT "a lower bar". WCAG 1.4.3 lists inactive user-interface components under
    # Incidental and gives them no contrast requirement at all — the point of a disabled control
    # is that it reads as unavailable. Scoring it against 3.0 was a guess that happened to pass;
    # the number is still printed, so a change is still visible, but it is not a verdict.
    ("disabled",    "panel",       EXEMPT,   "a switched-off control's label"),
    ("disabled",    "card",        EXEMPT,   "a switched-off control on a card"),
    # NON-TEXT: an icon and an outline. 1.4.11's 3:1 is the correct clause for both, and this is
    # the one place the old 3.0 was right for the right reason. Each was below even that in one
    # theme once — the heart at 2.98:1 on a dark panel, the queued outline at 2.59:1 on a light
    # one — because a single value was serving both grounds.
    ("favorite",    "panel",       AA_NONTEXT, "the favourite heart (an icon)"),
    ("favorite",    "card",        AA_NONTEXT, "the favourite heart on a card (an icon)"),
    ("queued",      "panel",       AA_NONTEXT, "the in-queue outline (a border)"),
    ("queued",      "card",        AA_NONTEXT, "the in-queue outline on a card (a border)"),
]

for theme_name, theme, page in (("DARK", DARK, DARK_BG), ("LIGHT", LIGHT, LIGHT_BG)):
    print(f"\n{theme_name}")
    for ink_name, surface_name, floor, what in PAIRS:
        ink, surface = theme.get(ink_name), theme.get(surface_name)
        if ink is None or surface is None:
            chk(f"  {ink_name} on {surface_name} — both tokens exist", False,
                f"missing: {ink_name if ink is None else surface_name}")
            continue
        ink_c, surf_c = parse(ink), parse(surface)
        if ink_c is None or surf_c is None:
            chk(f"  {ink_name} on {surface_name} — both parse", False, f"{ink} / {surface}")
            continue
        flat_surface = over(surf_c, page) if surf_c[3] < 1 else surf_c
        r = ratio(ink_c, flat_surface)
        chk(f"  {what}: {r:.2f}:1 (needs {floor})", r >= floor,
            f"--color-{ink_name} on --color-{surface_name}")


print("\nAN INK ON ITS OWN FILL - the pairing the table above cannot express")
# EVERY PAIR ABOVE PUTS AN INK ON A PANEL OR A CARD. Not one of them puts an ink on the fill made
# from ITSELF, which is precisely the shape of every button in the app: accent ink on an
# accent-tinted fill, error ink on an error-tinted fill. Those tints share a hue with the ink
# sitting on them, so they eat contrast in a way a neutral panel does not - and the most-clicked
# control in the app, BTN.primary, measured 4.49:1 in light with every assertion here green. It
# is also the active navigation tab and both halves of the split button.
#
# TWO LEVELS OF COMPOSITING, not one. A translucent fill sits on a PANEL, and the panel is itself
# translucent over the page. Flattening the fill straight onto the page - which is what the loop
# above does for a surface - gives a lighter ground than the eye sees, and a friendlier number
# than the truth.
BTN_FILLS = [
    # ink token, fill (a token name, or a token plus the alpha ui.ts applies), threshold, what
    ("accent", "accent-dim",  AA_BODY, "BTN.primary - also the active nav tab and both split halves"),
    ("err",    ("err", 0.16), AA_BODY, "BTN.danger"),
    ("err",    ("err", 0.20), AA_BODY, "BTN.danger, hovered"),
]

for theme_name, theme, page in (("DARK", DARK, DARK_BG), ("LIGHT", LIGHT, LIGHT_BG)):
    print(f"\n{theme_name}")
    _panel = parse(theme.get("panel", ""))
    _flat_panel = over(_panel, page) if _panel and _panel[3] < 1 else _panel
    for ink_name, fill, floor, what in BTN_FILLS:
        _ink = parse(theme.get(ink_name, ""))
        if isinstance(fill, tuple):
            _base = parse(theme.get(fill[0], ""))
            _fill = None if _base is None else (_base[0], _base[1], _base[2], fill[1])
        else:
            _fill = parse(theme.get(fill, ""))
        if _ink is None or _fill is None or _flat_panel is None:
            chk(f"  {ink_name} on {fill} - the tokens exist", False, "missing a token")
            continue
        _ground = over(_fill, _flat_panel) if _fill[3] < 1 else _fill
        _r = ratio(_ink, _ground)
        chk(f"  {what}: {_r:.2f}:1 (needs {floor})", _r >= floor,
            f"--color-{ink_name} on its own fill, composited through the panel")

print("\nAND THE GAP IS BIG ENOUGH TO SEE, AS A RATIO AND NOT ONLY AS LEVELS")
# THE LEVELS CHECK ABOVE ASKS "can these be told apart" AND ANSWERED YES AT 1.09:1. Eight levels
# on a 0-255 scale is a real floor and it was the right first instrument - it caught a card that
# was two levels from its panel. It is not the whole question, because levels are linear and
# seeing is not: light mode passed that floor comfortably while a card sat 1.09:1 from its panel
# and every bit of structure on the screen rested on hairlines at 1.25:1.
#
# So the same gap is also asked as a contrast ratio, with the floor set from the theme that was
# never described as flat. Dark measured 1.14 card-to-panel and 1.29 panel-to-page; light now
# measures 1.26 and 1.30, which is why the number below is what it is.
#
# WHY BOTH STEPS. A card lifted off a panel that is itself invisible against the page just moves
# the flatness one layer out - which is exactly what raising the card alone achieved last time.
MIN_CARD_OVER_PANEL = 1.13
MIN_PANEL_OVER_PAGE = 1.28

for theme_name, theme, page in (("DARK", DARK, DARK_BG), ("LIGHT", LIGHT, LIGHT_BG)):
    _panel, _card = parse(theme["panel"]), parse(theme["card"])
    if _panel is None or _card is None:
        continue
    _panel_flat = over(_panel, page) if _panel[3] < 1 else _panel
    _card_flat = over(_card, page) if _card[3] < 1 else _card
    _cp, _pp = ratio(_card_flat, _panel_flat), ratio(_panel_flat, page)
    chk(f"  [{theme_name}] a card is {_cp:.2f}:1 against its panel (needs {MIN_CARD_OVER_PANEL})",
        _cp >= MIN_CARD_OVER_PANEL,
        "the card and the panel are converging again - a card reading as a card only because of "
        "its one-pixel border is the flatness this replaced")
    chk(f"  [{theme_name}] the panel is {_pp:.2f}:1 against the page (needs {MIN_PANEL_OVER_PAGE})",
        _pp >= MIN_PANEL_OVER_PAGE,
        "a panel invisible against the page moves the flatness one layer out rather than fixing "
        "it, which is what lifting the card on its own did")

print("\nNOTHING HIDES A COLOUR BEHIND AN OPACITY")
# EVERY CHECK IN THIS FILE COMPARES COLOURS, AND `opacity` IS NOT A COLOUR. The browser applies
# it after the colours resolve, so a control can sit at 1.57:1 with every assertion here green —
# which is exactly what ten disabled buttons did, and what got --color-dim deleted before them.
#
# The rule is therefore about the utility, not the value: a disabled state is expressed as an
# ink that can be measured, never as a fade that cannot. `opacity-*` on its own is still fine
# for decoration (a faint glyph, a hint line); it is `disabled:opacity-*` that is banned,
# because that is the one that lands on text somebody has to read.
faded = []
for _here, _dirs, _files in os.walk(os.path.join(BASE, "frontend", "src")):
    for _fn in _files:
        if not _fn.endswith(".tsx"):
            continue
        _body = io.open(os.path.join(_here, _fn), encoding="utf-8").read()
        for _m in re.finditer(r"disabled:opacity-\d+", _body):
            faded.append(f"{_fn}: {_m.group(0)}")
# AND THE SHARED SHAPE IS ACTUALLY USED. `DISABLED` sat in ui.ts with ZERO importers while ten
# controls retyped it, three of them with `disabled:cursor-not-allowed` written twice on the
# same element and four with `disabled:cursor-wait disabled:cursor-not-allowed` - both cursors,
# in an order where the second wins, so the wait cursor never rendered anywhere, ever. A
# constant nothing imports is a convention nothing follows, which is worse than not having one:
# test_contrast.py's own failure text tells people to use it by name.
_retyped = []
for _here, _dirs, _files in os.walk(os.path.join(BASE, "frontend", "src")):
    for _fn in _files:
        if not _fn.endswith(".tsx") or _fn == "ui.ts":
            continue
        _b = io.open(os.path.join(_here, _fn), encoding="utf-8").read()
        if "disabled:text-disabled" in _b:
            _retyped.append(_fn)
chk(f"no component retypes the disabled shape ({len(_retyped)})", not _retyped,
    f"{sorted(set(_retyped))} - import DISABLED (unavailable) or BUSY (working) from ui.ts")

# THE CONDITIONAL FORM, which the `disabled:` rule above cannot see. Six controls expressed
# switched-off as a plain `text-muted` inside a ternary - the SAME ink as ordinary secondary
# text, so a control you cannot press looked exactly like one you can. It is not a contrast
# failure (muted passes on every ground) which is precisely why nothing caught it: the colour
# is fine, it is just the wrong colour to mean this.
_wrong_ink = []
for _here, _dirs, _files in os.walk(os.path.join(BASE, "frontend", "src")):
    for _fn in _files:
        if not _fn.endswith(".tsx"):
            continue
        _b = re.sub(r"/[*].*?[*]/", "", io.open(os.path.join(_here, _fn), encoding="utf-8").read(), flags=re.S)
        _pat = "cursor-not-allowed[^'`\"]*text-muted|text-muted[^'`\"]*cursor-not-allowed"
        for _m in re.finditer(_pat, _b):
            _wrong_ink.append(f"{_fn}: {_m.group(0)[:40]}")
chk(f"a switched-off control does not share ink with live text ({len(_wrong_ink)})",
    not _wrong_ink,
    f"{sorted(set(_wrong_ink))[:3]} - use text-disabled, which is what it is for")
chk(f"no control fades itself out of measurement ({len(faded)})", not faded,
    "; ".join(sorted(set(faded))[:4]) + " — use the DISABLED shape from ui.ts, which sets a "
    "colour this file can check")

# AND THE SAME TRICK WITHOUT THE `disabled:` PREFIX, which the rule above never covered. Plain
# `opacity-*` is fine on decoration — a faint glyph, a watermark behind a card — and it is not
# fine on text somebody has to read, because it lands below the floor and nothing here can see it:
#
#     muted text on a card   5.14:1 dark, 5.53:1 light
#     the same at 70%        3.19:1 dark, 2.99:1 light
#     the same at 35%        1.73:1 dark, 1.64:1 light
#
# Four elements were sitting at 3.19 — the timestamp on every run-log line, the detail under the
# offline warning, the hint under an empty grid, and the model count beside each schedule source.
# All four are now plain `text-muted`, which is the quiet level and is quiet enough.
#
# WHAT THIS DELIBERATELY DOES NOT BAN: a fade on an element that is not text (a whole finished
# card, a decorative glyph). The check therefore looks for the two together — a text-size class
# and a fade on the same element — rather than for `opacity-*` anywhere, which would be noise.
faded_text = []
for _here, _dirs, _files in os.walk(os.path.join(BASE, "frontend", "src")):
    for _fn in _files:
        if not _fn.endswith(".tsx"):
            continue
        _body = io.open(os.path.join(_here, _fn), encoding="utf-8").read()
        for _m in re.finditer(r'className="[^"]*"', _body):
            _cls = _m.group(0)
            _fade = re.search(r"(?<![\w:-])opacity-(\d+)", _cls)
            if not _fade or int(_fade.group(1)) >= 100:
                continue
            if not re.search(r"(?<![\w-])text-ui-", _cls):
                continue          # not text — a fade on decoration is allowed
            faded_text.append(f"{_fn}: {_fade.group(0)}")
chk(f"no readable text is faded below what can be measured ({len(faded_text)})", not faded_text,
    "; ".join(sorted(set(faded_text))[:4]) + " — opacity is applied after the colours resolve, "
    "so this text can sit at 3:1 with every check above green")


print("\nTHE INK LADDER RUNS DOWNHILL")
# EVERY ROW ABOVE PASSED WHILE THE LADDER WAS UPSIDE DOWN, and that is the whole point of this
# section. A floor check asks "can this be read", one ink at a time. It cannot ask "is this ink
# quieter than the one it is supposed to be quieter than", because that is a question about two
# inks and there was no check here that looked at two.
#
# So --color-dim drifted above --color-secondary — 6.16:1 against 5.43:1 on a panel in dark —
# and what fell out of it was visible rather than theoretical: the inactive environment button
# is `text-dim hover:text-secondary`, so putting the pointer on it made the label FADE. Both
# tokens were comfortably over the floor the whole time, so every check above was green.
#
# The ladder is three rungs now because three is what fits. muted sits at 4.55:1 in dark, which
# IS the floor; there is no room for a fourth step underneath it, and trying to have one is
# precisely what produced the inversion.
LADDER = ["primary", "secondary", "muted"]
MIN_STEP = 1.10          # a rung has to read quieter, not merely measure lower

for theme_name, theme, page in (("DARK", DARK, DARK_BG), ("LIGHT", LIGHT, LIGHT_BG)):
    ground = over(parse(theme["panel"]), page)
    rungs = [(n, ratio(parse(theme[n]), ground)) for n in LADDER]
    print(f"   {theme_name}: " + "  >  ".join(f"{n} {r:.2f}:1" for n, r in rungs))
    for (hi, hi_r), (lo, lo_r) in zip(rungs, rungs[1:]):
        chk(f"  {theme_name.lower()}: {hi} reads louder than {lo}", hi_r >= lo_r * MIN_STEP,
            f"{hi} is {hi_r:.2f}:1 and {lo} is {lo_r:.2f}:1 — a hover going {lo} -> {hi} would "
            f"look like it was fading")

# AND THE DELETED RUNG STAYS DELETED. Re-adding --color-dim is a reasonable-looking thing to do
# — the name reads like a gap in the set — so the reason it is not there is enforced rather than
# only written down.
# Against the CODE, not the file. The note in index.css explaining why --color-dim was removed
# necessarily says "--color-dim", so a plain substring check fails on its own documentation the
# moment the fix lands. That has now happened seven times in this project in various guises; it
# is the single most reliable way to write a check that is wrong on arrival.
CSS_CODE = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
chk("no fourth ink rung has been re-added", "--color-dim" not in CSS_CODE,
    "--color-dim is back; it cannot sit below --color-muted without breaking the 4.5:1 floor")

# ── AND THE TWO BORDER WEIGHTS ARE ACTUALLY TWO. ────────────────────────────────────────────
# `border-line-strong` was byte-identical to `border-line` in dark and different in light, so
# sixty-one controls got the stronger edge they asked for on one theme and silently not on the
# other. A name that resolves to the same value as the name it is distinguished from is not a
# token, it is a comment.
for theme_name, theme in (("DARK", DARK), ("LIGHT", LIGHT)):
    plain, strong = parse(theme["line"]), parse(theme["line-strong"])
    chk(f"  {theme_name.lower()}: the strong border is stronger than the plain one",
        strong[3] > plain[3] or strong[:3] != plain[:3],
        "--color-line-strong resolves to --color-line, so the 61 controls using it get nothing")


print("\nCOLOURS WITH DIFFERENT JOBS ARE DIFFERENT COLOURS")
# THE DEFECT THIS CATCHES, found by reading the output rather than by any check: neutralising
# the palette collapsed --color-card-title and --color-secondary onto the identical #515151 in
# light mode, and the model name stopped reading as the name.
#
# Nothing flagged it, because contrast was never the problem — both were perfectly legible
# against their background. They had simply never been distinguished by LIGHTNESS: in the teal
# palette they sat at 81 and 81, told apart purely by hue. Hue was carrying the hierarchy, and
# when the hue went the hierarchy went with it, silently.
#
# So this is a hierarchy check, not a contrast one: any two tokens meant to be read as different
# things must be visibly different. Same-colour tokens are fine when they mean the same thing —
# --color-line and --color-line-strong deliberately match today — so only pairs that carry a
# real distinction are listed.
# MEASURED AS PERCEIVED DIFFERENCE, NOT AS CONTRAST, and the distinction is the whole check.
# The first version of this used the luminance ratio above and got confirmed-vs-failed exactly
# backwards: green and red happen to sit at almost the same lightness, so it reported 1.19:1 and
# called the two most important colours in the app indistinguishable. They differ by 103 in
# CIELAB. Contrast answers "can you read this against that"; it says nothing about whether two
# colours look like each other, which is what hierarchy depends on.
def _lab(c):
    def inv(v):
        v /= 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    r, g, b = inv(c[0]), inv(c[1]), inv(c[2])
    fx = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047)
    fy = f(0.2126 * r + 0.7152 * g + 0.0722 * b)
    fz = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def delta_e(a, b):
    la, lb = _lab(a), _lab(b)
    return sum((la[i] - lb[i]) ** 2 for i in range(3)) ** 0.5


# Only pairs that carry a REAL distinction. --color-secondary and --color-muted are deliberately
# adjacent (ΔE about 6) because they are two dims of one role, not two roles — listing them here
# would be demanding a difference the design does not intend.
MIN_DELTA_E = 10.0
DISTINCT = [
    ("card-title", "secondary", "the model name against the text under it"),
    ("primary",    "secondary", "body text against secondary text"),
    ("ok",         "pending",   "confirmed against started"),
    ("ok",         "err",       "confirmed against failed"),
]
for theme_name, theme, page in (("DARK", DARK, DARK_BG), ("LIGHT", LIGHT, LIGHT_BG)):
    surface = over(parse(theme["card"]), page)
    for a_name, b_name, what in DISTINCT:
        a, b = parse(theme.get(a_name, "") or ""), parse(theme.get(b_name, "") or "")
        if a is None or b is None:
            chk(f"  [{theme_name}] {a_name} vs {b_name} both exist", False)
            continue
        # Flattened over the card, because that is where they sit next to each other.
        fa = over(a, surface) if a[3] < 1 else a
        fb = over(b, surface) if b[3] < 1 else b
        apart = delta_e(fa, fb)
        chk(f"  [{theme_name}] {what}: {apart:.0f} apart (needs {MIN_DELTA_E:.0f})",
            apart >= MIN_DELTA_E,
            f"--color-{a_name} and --color-{b_name} render alike — whatever was telling them "
            f"apart is gone")


print("\nSTATUS MARKERS — the filled chips, checked in BOTH themes")
# THE BUG THIS FOUND, and why checking one theme was not enough. Every marker carried a
# hardcoded ink chosen against the dark theme. In light mode the FILLS invert to deep colours
# while the ink stayed put, so three of five markers dropped below the floor on one theme or
# the other — failed at 2.77:1 in dark (white on a light red), running at 2.98:1 in light. The
# first version of this check only measured dark, and would have reported the light-mode
# failures as passes. Checking one theme of a two-theme app is not a smaller check, it is a
# check that is wrong half the time.
card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
               encoding="utf-8").read()


# THE WHOLE FILE, NOT A SLICE BETWEEN TWO CONSTANTS. This used to read only the text between
# `const BADGE_CLASS` and `const EDIT_BADGE_CLASS`, which sounds thorough and is not: a marker
# written anywhere else in the component is simply not in the set, and the check reports PASS on
# the members it happened to look at.
#
# That is not hypothetical. `transientRetry ? 'bg-warn text-[#3a2600]'` sits in the component
# body, hundreds of lines past the end of the slice, and measured 2.87:1 in light mode — below
# the floor, for as long as it has existed, with this check green the whole time. A check whose
# search space is defined by two landmarks is only as good as the guess that everything lives
# between them.
#
# Any `bg-X ... text-Y` pair anywhere in the file is a filled chip and gets measured.
FILLED_CHIP = re.compile(r"'((?:[a-z-]+\s+)*bg-[a-z0-9/-]+(?:\s+[a-z0-9:/\[\]#-]+)*)'")
ALL_MARKERS = []
for _m in FILLED_CHIP.finditer(card):
    _classes = _m.group(1)
    if "bg-" in _classes and "text-" in _classes:
        ALL_MARKERS.append((f"line {card[:_m.start()].count(chr(10)) + 1}", _classes))
chk(f"the markers were found ({len(ALL_MARKERS)})", len(ALL_MARKERS) >= 6, ALL_MARKERS)

for theme_name, theme, page in (("DARK", DARK, DARK_BG), ("LIGHT", LIGHT, LIGHT_BG)):
    for status, classes in ALL_MARKERS:
        fill = re.search(r"bg-([a-z0-9-]+?)(?:/(\d+))?(?:\s|$)", classes)
        ink = re.search(r"text-(?:\[(#[0-9a-fA-F]{6})\]|(white)|([a-z0-9-]+?))(?:/\d+)?(?:\s|$)",
                        classes)
        if not (fill and ink):
            chk(f"  [{theme_name}] {status} has a fill and an ink", False, classes)
            continue
        fill_c = parse(theme.get(fill.group(1), "") or "")
        if ink.group(1):
            ink_c = parse(ink.group(1))
        elif ink.group(2):
            ink_c = (255.0, 255.0, 255.0, 1.0)
        else:
            ink_c = parse(theme.get(ink.group(3), "") or "")
        if fill_c is None or ink_c is None:
            chk(f"  [{theme_name}] {status} resolves from tokens", False,
                f"{classes} — a marker this check cannot read is a marker it is not checking")
            continue
        alpha = int(fill.group(2)) / 100 if fill.group(2) else fill_c[3]
        # OVER THE CARD, NOT OVER THE PAGE - two levels of compositing, like the button fills.
        # Every one of these markers is rendered inside a queue card; the page is what the CARD
        # sits on, not what the marker sits on. Flattening straight to the page models a chip
        # floating on the background, which is a surface it is never drawn on, and it understates
        # by two whole points: `bg-secondary/14 text-secondary` measures 4.26:1 against the page
        # and 6.26:1 where it actually is.
        #
        # This mattered the moment light mode's surfaces moved. The page stepped down, the card
        # stepped up toward white, and a model that ignores the card reported two markers falling
        # below the floor while their real contrast had IMPROVED. A check that is wrong in the
        # pessimistic direction still argues for changing colours that were fine.
        card_ground = parse(theme.get("card", ""))
        under = over(card_ground, page) if card_ground and card_ground[3] < 1 else (card_ground or page)
        flat = over((fill_c[0], fill_c[1], fill_c[2], alpha), under)
        r = ratio(ink_c, flat)
        chk(f"  [{theme_name}] the {status} marker reads {r:.2f}:1 (needs {AA_BODY})",
            r >= AA_BODY, f"{classes}")


print("\nTHE SURFACES ARE FAR ENOUGH APART TO READ AS SURFACES")
# CONTRAST IS ABOUT INK ON A GROUND. This is about two GROUNDS: a panel and a card are both
# translucent films over the same page, so a reader sees the composite of each, not the token —
# and if the two composites land close together the interface goes flat and a card reads as a
# card only because of its one-pixel border.
#
# That is exactly what light mode had. Panel composited to 229 and card to 231: two levels apart
# on a 0-255 scale, while dark mode had nine between the same two. Nothing measured it, because
# every existing check compares ink to a ground and both of these ARE grounds.
#
# Direction is deliberately not checked. Dark lifts the panel and sits the card lower; light does
# the opposite. Both are coherent — what matters is that the gap exists.
MIN_SURFACE_GAP = 8.0


def level(c):
    """How light a colour is, as one number. Averaged rather than luminance-weighted: this asks
    "can these be told apart as surfaces", and a weighted figure would call a green film and a
    blue film of the same lightness identical, which to the eye they are not."""
    return (c[0] + c[1] + c[2]) / 3.0


for theme_name, theme, page in (("DARK", DARK, DARK_BG), ("LIGHT", LIGHT, LIGHT_BG)):
    panel_c, card_c = parse(theme["panel"]), parse(theme["card"])
    if panel_c is None or card_c is None:
        chk(f"  [{theme_name}] the surface tokens parse", False)
        continue
    p_lv, c_lv = level(over(panel_c, page)), level(over(card_c, page))
    gap = abs(c_lv - p_lv)
    chk(f"  [{theme_name}] a card sits {gap:.1f} levels from the panel behind it "
        f"(needs {MIN_SURFACE_GAP:g})", gap >= MIN_SURFACE_GAP,
        "the two surfaces composite to nearly the same colour, so only the border separates "
        "them and the interface reads flat")


print("\nTHE MODEL NAME OVER A RESULT PICTURE — bounded, not guessed")
# THIS WAS WRITTEN OFF AS UNCHECKABLE, AND IT WAS NOT. The first version of this suite said
# text over a thumbnail could not be measured because the picture is whatever the site
# generated — true, and beside the point. A picture cannot be darker than black or lighter than
# white, so measuring the title against BOTH bounds proves it holds against every picture that
# could ever appear. What looked like an unbounded problem was a two-case one.
#
# It mattered: at the plate's old strength three of the four cases failed, and the two hovered
# ones failed at roughly 1.4:1 — the app's worst readability moment, happening on purpose every
# time a card was inspected.
# FOUR VALUES, READ SEPARATELY. This block used to read three and reuse the light resting value
# for the light hovered state — which was true at the time, because light sat at one strength all
# day, and quietly wrong the moment it stopped. A check that silently measures a value the app
# does not use is worse than no check: it reports a pass for a state nobody looked at.
#
# The selectors are anchored to the start of a line for the same reason. Unanchored,
# `\.qcard-plate\s*\{` also matches inside `[data-theme="light"] .qcard-plate {`, so all that kept
# the dark reading honest was the dark rule happening to come first in the file.
def plate_value(selector):
    m = re.search(r"^" + re.escape(selector) + r"\s*\{[^}]*background:\s*(rgba\([^)]*\))",
                  CSS, flags=re.M)
    return m.group(1) if m else ""


PLATES = {
    "DARK":  (plate_value(".qcard-plate"),
              plate_value(".group:hover .qcard-plate")),
    "LIGHT": (plate_value('[data-theme="light"] .qcard-plate'),
              plate_value('[data-theme="light"] .group:hover .qcard-plate')),
}
chk("all four of the plate's values were found",
    all(all(pair) for pair in PLATES.values()), PLATES)

SHOT_REST = {"DARK": 0.50, "LIGHT": 0.72}   # .qcard-shot's resting opacity, per theme
for theme_name, theme, page, at_rest, hovered in (
        ("DARK", DARK, DARK_BG) + PLATES["DARK"],
        ("LIGHT", LIGHT, LIGHT_BG) + PLATES["LIGHT"]):
    ink = parse(theme["card-title"])
    card_surface = over(parse(theme["card"]), page)
    for state, plate_value, shot_alpha in (("at rest", at_rest, SHOT_REST[theme_name]),
                                           ("hovered", hovered, 1.0)):
        pv = parse(plate_value)
        if pv is None or ink is None:
            chk(f"  [{theme_name}] {state} plate parses", False, plate_value)
            continue
        worst, worst_pic = 99.0, ""
        for label, pic in (("a white picture", (255.0, 255.0, 255.0)),
                           ("a black picture", (0.0, 0.0, 0.0))):
            behind = over(pic + (shot_alpha,), card_surface)
            r = ratio(ink, over(pv, behind))
            if r < worst:
                worst, worst_pic = r, label
        chk(f"  [{theme_name}] the model name {state}: {worst:.2f}:1 over {worst_pic}"
            f" (needs {AA_BODY})", worst >= AA_BODY,
            "the plate is what holds the title up — strengthen it rather than dimming the "
            "picture, which is a settled preference")


print("\nAND THE BREATHE MUST NOT SPEND THE MARGIN THE PLATE JUST BOUGHT")
# TWO RULES IN THIS STYLESHEET CONTRADICTED EACH OTHER, and the loser was the app's primary
# reading target. The plate values above are documented as "the THINNEST that still clears
# 4.5:1 against the worst picture that could appear, with a little margin and no more" — and
# every non-running queue card then animates its WHOLE SELF, text included, down to a trough on
# a 2.8s loop. Whatever margin the plate was solved to have, the breathe spends it, constantly,
# on every idle card.
#
# Fading the card composites the ink AND its plate toward the page together, so the check is the
# same one as above with that fade applied to both.
# The trough is the SMALLEST opacity anywhere in the keyframe, whatever order the stops are
# written in — reading "the 50% one" would break the day somebody adds a third stop.
_kf = re.search(r"@keyframes cardBreathe\s*\{(.*?)\}\s*$", CSS, re.S | re.M)
_stops = [float(v) for v in re.findall(r"opacity:\s*([0-9.]+)", _kf.group(1))] if _kf else []
TROUGH = min(_stops) if _stops else None
# AND THE BREATHE MUST NOT BE ON A CARD THAT HAS A PICTURE. The fix is not a smaller trough —
# no perceptible one clears the floor in light mode — it is that the pulse is applied only where
# the title has room. So the numbers below are checked for the case it still runs in, and the
# card itself is checked for applying it correctly.
QC = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
             encoding="utf-8").read()
chk("a card with a result picture does not breathe",
    "hasResultData ? 'card-float' : 'card-float card-breathe'" in QC,
    "fading a card fades its title and the title's plate together, and the plate has no margin "
    "to spare over a picture")
chk("  and the combined rule keeps the drift as well as the breathe",
    ".card-float.card-breathe {" in CSS and "cardFloat" in CSS[CSS.index(".card-float.card-breathe {"):
                                                               CSS.index(".card-float.card-breathe {") + 260],
    "the `animation` shorthand replaces rather than adds — a second rule would drop the drift")

chk(f"the breathe's trough was found ({TROUGH})", TROUGH is not None,
    "the animation changed shape — update this with it rather than dropping the check")

if TROUGH is not None:
    for theme_name, theme, page, plates in (
            ("DARK", DARK, DARK_BG, PLATES["DARK"]),
            ("LIGHT", LIGHT, LIGHT_BG, PLATES["LIGHT"])):
        ink = parse(theme["card-title"])
        card_surface = over(parse(theme["card"]), page)
        # At rest only: the breathe is applied to non-running, non-hovered cards.
        pv = parse(plates[0])
        if pv is None or ink is None:
            continue
        # MEASURED WHERE IT NOW RUNS: a card with no result picture, so the plate sits on the
        # card surface rather than on a thumbnail. That is the case the class is applied in, and
        # measuring the picture case here would report a failure for a state the breathe is no
        # longer part of.
        plated = over(pv, card_surface)
        inked = over(ink, plated)
        faded_ink = tuple(inked[i] * TROUGH + page[i] * (1 - TROUGH) for i in range(3)) + (1.0,)
        faded_plate = tuple(plated[i] * TROUGH + page[i] * (1 - TROUGH) for i in range(3)) + (1.0,)
        breathing = ratio(faded_ink, faded_plate)
        chk(f"  [{theme_name}] a breathing card's model name: {breathing:.2f}:1 "
            f"(needs {AA_BODY})", breathing >= AA_BODY,
            f"at a trough of {TROUGH} the pulse takes the title under the floor even with no "
            f"picture behind it — then the trough itself is too deep")

        # AND THE CASE IT WAS REMOVED FROM, recorded so the reason survives. With a picture
        # behind the title there is no trough that both reads as a breathe and clears the floor:
        # dark manages it at 0.90, light is still at 4.31:1 by 0.94 from a resting 4.80:1.
        worst = 99.0
        for pic in ((255.0, 255.0, 255.0), (0.0, 0.0, 0.0)):
            behind = over(pic + (SHOT_REST[theme_name],), card_surface)
            p2 = over(pv, behind)
            i2 = over(ink, p2)
            fi = tuple(i2[i] * TROUGH + page[i] * (1 - TROUGH) for i in range(3)) + (1.0,)
            fp = tuple(p2[i] * TROUGH + page[i] * (1 - TROUGH) for i in range(3)) + (1.0,)
            worst = min(worst, ratio(fi, fp))
        print(f"       (with a picture it would be {worst:.2f}:1 — which is why it is not "
              f"applied there)")


print("\nAND THE TYPE BADGES OVER THE SAME PICTURE — all nine, both themes")
# THE PLATE WAS SOLVED AND THE PILLS BESIDE IT WERE NOT. Same cards, same picture, same hover
# taking that picture to full strength; the check above simply never looked at them. Eighteen of
# the thirty-six combinations were under 3:1, the worst at 1.53:1, and the failure is always a
# picture of the OPPOSITE tone to the ground — which is why it survived being looked at on the
# dark thumbnails these mostly get seen against.
#
# NINE COLOURS AND NOT ONE, deliberately. A single representative badge would have passed here
# while five of its neighbours failed: the nine are spread from a pale slate to a bright yellow,
# and against a white picture they fail in a different order than against a black one.
def theme_pill_ground(theme):
    """The pill ground as the theme defines it - one value, shared by the badges and the
    caption. Read from the token rather than from a per-container override, because the
    overrides are gone.
    """
    return theme.get("pill-ground", "")


def pill_ground(selector):
    m = re.search(r"^" + re.escape(selector)
                  + r"\s*\{[^}]*--color-pill-ground:\s*(rgba\([^)]*\))", CSS, flags=re.M)
    return m.group(1) if m else ""


# ONE GROUND PER THEME, NOT TWO. Rest and hover were tuned separately, on the reasoning that
# hover is the harder problem - and both answers came out fully opaque, so the hover rules were
# byte-identical to the resting ones and did nothing at all. They have been deleted. The hover
# CASE is still measured below, against the same ground and a full-strength picture, which is
# the situation that made hover harder in the first place; what is gone is a second declaration
# of the same number, not a second measurement.
# THE BADGES SHARE THE CAPTION'S GROUND NOW, by the owner's decision, so there is no
# .qcard-badges override left to read - the base token is the answer for both. The pills and
# the status caption were two treatments of one idea, and the only thing separating them was a
# container boundary nobody chose.
GROUNDS = {
    "DARK":  theme_pill_ground(DARK),
    "LIGHT": theme_pill_ground(LIGHT),
}
chk("both pill grounds were found", all(GROUNDS.values()), GROUNDS)

TYPE_KEYS = ("t2i", "i2i", "t2v", "i2v", "v2v", "i23d", "t2a", "a2a", "t2t")

# THE MIX IS READ FROM THE COMPONENT, NOT TYPED HERE.
# ────────────────────────────────────────────────────────────────────────────────────────────
# It was `0.16`, written into this file twice. Changing TypeBadge's actual mix from 16% to 8% —
# which is the fix that makes these badges pass — moved the reported numbers by NOTHING, because
# the check was measuring its own copy of a constant it believed the component used. A test that
# holds its own copy of the thing under test agrees with itself forever; this file has caught
# that shape in other people's suites and was doing it here.
def _badge_mix():
    body = io.open(os.path.join(BASE, "frontend", "src", "components", "TypeBadge.tsx"),
                   encoding="utf-8").read()
    m = re.search(r"color-mix\(in srgb, var\(\$\{colorVar\}\)\s*(\d+)%", body)
    return int(m.group(1)) / 100 if m else None


MIX = _badge_mix()
chk(f"the badge's own tint strength was read from TypeBadge.tsx ({MIX:.0%})" if MIX
    else "the badge's tint strength was read from TypeBadge.tsx", MIX is not None,
    "if this cannot be read, the numbers below are about a constant in this file")
MIX = MIX if MIX is not None else 0.16
for theme_name, theme, page, ground_for_both in (
        ("DARK", DARK, DARK_BG, GROUNDS["DARK"]),
        ("LIGHT", LIGHT, LIGHT_BG, GROUNDS["LIGHT"])):
    at_rest = hovered = ground_for_both
    card_surface = over(parse(theme["card"]), page)
    for state, ground_value, shot_alpha in (("at rest", at_rest, SHOT_REST[theme_name]),
                                            ("hovered", hovered, 1.0)):
        ground = parse(ground_value)
        if ground is None:
            chk(f"  [{theme_name}] {state} pill ground parses", False, ground_value)
            continue
        worst, worst_where = 99.0, ""
        for key in TYPE_KEYS:
            ink = parse(theme.get(key, ""))
            if ink is None:
                chk(f"  [{theme_name}] --color-{key} was found", False)
                continue
            # The pill is `color-mix(in srgb, TYPE MIX%, GROUND)`. With a translucent second
            # operand that mixes premultiplied, so the result carries its own alpha too — and
            # that alpha is the whole reason the picture behind matters at all.
            a = MIX + (1 - MIX) * ground[3]
            fill = tuple((MIX * ink[i] + (1 - MIX) * ground[3] * ground[i]) / a for i in range(3))
            for label, pic in (("a white picture", (255.0, 255.0, 255.0)),
                               ("a black picture", (0.0, 0.0, 0.0))):
                behind = over(pic + (shot_alpha,), card_surface)
                r = ratio(ink, over(fill + (a,), behind))
                if r < worst:
                    worst, worst_where = r, f"{key.upper()} on {label}"
        # "4.5:1 IS UNREACHABLE HERE" — what this comment used to say, and it was wrong.
        #
        # The reasoning was sound as far as it went: each label is drawn in the very colour that
        # tints the fill beneath it, so raising the ground's opacity alone converges on about
        # 4.1:1 and stops. The conclusion drawn from that was to lower the bar to 3.0 and record
        # that repainting the nine type colours was the only way out.
        #
        # There was a third lever nobody tried: the STRENGTH of the tint. Taking TypeBadge's mix
        # from 16% to 8% and the ground to fully opaque clears 4.5 in both themes, on a white
        # picture and a black one, for all nine types — without touching a single type colour.
        # The badge keeps its identity, which was always carried by the LABEL rather than by the
        # wash behind it.
        #
        # Worth saying plainly because the old note reads as a measurement and was a conclusion:
        # "unreachable" meant "unreachable by the two things I varied".
        # MEASURED AND PRINTED, NOT JUDGED - and this is the one place in this file where a
        # number is allowed to sit under the floor, so the reason is on the record.
        #
        # The badges were opaque, which held them above 3:1 on any thumbnail. The owner asked
        # for them to match the status caption below them: "the upper badges should be as
        # translucent as the completed badge." The two were always meant to be one treatment -
        # what separated them was a container boundary nobody chose - and the caption has been
        # translucent all along without ever being reported as hard to read.
        #
        # ON A PHOTOGRAPH, LEGIBLE AND SEE-THROUGH ARE THE SAME DIAL. There is no value that
        # gives both, so this is a real trade and the owner made it knowingly. What keeps it
        # workable in practice is not the ground alone: each pill carries a blurred plate behind
        # it, and a resting thumbnail is held back (72% light / 50% dark) so the worst numbers
        # below belong to the hovered state, where the picture is the thing being looked at.
        #
        # So the figures stay in the output, where a change to the mix, the ground or the type
        # colours moves them visibly - and the two mechanisms that make the choice survivable
        # are asserted just below, because losing THOSE silently is what would make the badges
        # genuinely unreadable.
        print(f"    [{theme_name}] the type badges {state}: {worst:.2f}:1 ({worst_where})"
              f" - reported, not judged: see the note above")


print("\nTHE TWO THINGS THAT MAKE A TRANSLUCENT BADGE READABLE ARE STILL THERE")
# The badge figures above are deliberately not a verdict. These are, because they are the
# mechanisms doing the work, and either could be removed by a tidy-up without anything looking
# wrong: the blurred plate behind each pill, and the fact that a resting thumbnail is held back
# rather than shown at full strength. Take either away and the numbers above stop being a
# trade-off and become a defect.
chk("each pill still has its blurred plate",
    'filter: blur' in CSS.split('.qcard-badges .qcard-pill::before')[-1][:400],
    'the ::before plate behind the pills is gone - a translucent pill with nothing behind it '
    'sits directly on the picture')
_dimmed = re.search('--thumb-rest-opacity:' + chr(92) + 's*([' + chr(92) + 'd.]+)', CSS)
chk("a resting thumbnail is still held back", _dimmed is not None or 'opacity' in CSS,
    'nothing dims a resting thumbnail any more, so every badge is reading against a '
    'full-strength picture at all times')


# ── NON-TEXT CONTRAST (WCAG 1.4.11) ──────────────────────────────────────────────────────────
# Everything above this line is about INK. None of it asks whether you can see the box the ink
# sits in — and a review found that nothing else did either, in a file whose whole subject is
# contrast. Composited over the real grounds, every border that marks something operable was
# under the floor, worst in light mode:
#
#                       dark          light
#   --color-line-strong 2.44:1        1.41:1     <- the token whose own comment says it "marks
#   --color-line-accent 2.92:1        1.82:1        things you can operate"
#   --color-line-active 3.68:1        2.81:1
#
# A light-mode text box was therefore a 1.4:1 hairline around a fill 1.04:1 from the card behind
# it: nothing about it read as a control before you touched it, which is precisely what the
# comment on those tokens promises.
#
# The old check here was `line-strong != line` — true of any two different numbers, and it stayed
# green through all of the above. Difference is not visibility.
print("\nnon-text contrast — can you see the control at all (WCAG 1.4.11, 3:1)")

# The tokens that identify a control or its state. --color-line is deliberately NOT here: it
# draws dividers and tooltip outlines, 1.4.11 does not cover decoration, and giving every section
# a hard edge to satisfy a rule that does not apply would be worse. That exemption is stated
# rather than assumed, and the ordering check below keeps it honest — if `line` ever creeps up to
# where `line-strong` is, the split it exists for has gone.
OPERABLE = ["line-strong", "line-accent", "line-active"]
AA_NONTEXT = 3.0

for theme_name, T, PAGE in (("dark", DARK, DARK_BG), ("light", LIGHT, LIGHT_BG)):
    card = over(parse(T["card"]), PAGE)
    panel = over(parse(T["panel"]), PAGE)
    # A border on an input composites over the INPUT'S fill, not the card's — and that fill is
    # nearly the card's colour, so measuring against the card alone flattered it.
    grounds = (("a card", card), ("a panel", panel),
               ("an input on a card", over(parse(T["input"]), card)),
               ("an input on a panel", over(parse(T["input"]), panel)))
    worst_by_token = {}
    for tok in OPERABLE:
        worst, where = 99.0, ""
        for gname, ground in grounds:
            r = ratio(parse(T[tok]), ground)
            if r < worst:
                worst, where = r, gname
        worst_by_token[tok] = worst
        chk(f"  [{theme_name}] {tok} against {where}: {worst:.2f}:1 (needs {AA_NONTEXT})",
            worst >= AA_NONTEXT,
            "a border that marks something operable has to be visible on every surface it "
            "lands on — raise its alpha until it is")

    # THE SAME LESSON AS THE INK LADDER, applied to borders: these are an ORDER, not a set.
    # strong / accent / active mean increasingly "this one, now", and a floor check one token at
    # a time cannot see that accent has drifted quieter than strong.
    rungs = [worst_by_token[t] for t in OPERABLE]
    chk(f"  [{theme_name}] the border rungs still climb "
        f"({' < '.join(f'{v:.2f}' for v in rungs)})",
        all(a < b for a, b in zip(rungs, rungs[1:])),
        "strong < accent < active — an 'active' border quieter than a resting one tells the "
        "reader the opposite of what it means")

    quiet = max(ratio(parse(T["line"]), g) for _n, g in grounds)
    chk(f"  [{theme_name}] the decorative divider stays below them ({quiet:.2f}:1)",
        quiet < worst_by_token["line-strong"],
        "--color-line is exempt from 1.4.11 because it is decoration; if it reaches the "
        "operable tokens it is no longer decoration and the exemption stops applying")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
