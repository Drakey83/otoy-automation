"""The interface is measured too, and it can only go one way.

WHY THIS FILE EXISTS. Every structural guard this project is proud of — the length ratchet, the
binding-cohesion checks, the atomic-write family, the awaited-coroutine scan — reads Python and
stops at the front door. About ten thousand lines of interface had no automatic check of any
kind: no size budget, no scan, nothing. An independent structure review named that as its
single biggest finding, and it is not abstract. Two bugs shipped the same day it was written —
a slider that had gone jerky again and a card showing a black rectangle instead of a picture —
and both lived on the unguarded side, where nothing existed to catch them.

The engine's budget was the model for this one, including its central idea: a RATCHET, matched
exactly to reality. It cannot be satisfied by moving code between files, it cannot be argued
with, and when a cut lands the budget below comes down to match. That edit IS the record of
progress and it is the only place the numbers live.

CODE LINES, NOT RAW LINES, AND THAT IS DELIBERATE. This codebase explains itself at length —
QueueCard.tsx is 1,086 lines of which 469 are code and the rest is why. Those comments are the
most valuable thing in the file: they carry the measurements, the rejected alternatives, and
the incidents behind rules that otherwise look arbitrary. A raw-line ratchet would tax exactly
that and reward deleting it, so what is enforced is code, and raw is printed beside it so the
honest picture stays visible.

WHAT THIS DOES NOT CLAIM. A file under the limit is not automatically good, and size is not the
only measure of tangle — how much STATE one component holds matters more for whether it can be
held in your head, which is why the hook count is measured too. And none of it substitutes for
looking at the app: this suite would have caught neither of the bugs that motivated it. It
stops the interface getting quietly harder to change, which is a different job.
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


SRC = os.path.join(BASE, "frontend", "src")

# ── THE BUDGET. Every number here may only come DOWN. ────────────────────────────────────────
LIMIT = 250            # code lines, past which a file is "large"
MAX_LARGE_FILES = 6    # how many are allowed to be
# Up one from 655, and this is the one direction a ratchet should be argued with rather than
# obeyed. The line is a Set that replaced four Array.includes calls inside loops over 1,147
# models — a full scan per row on every render of this modal, i.e. on every keystroke in its
# search box. A budget that forces a real performance bug to stay in is a budget being used
# against the thing it exists to protect.
MAX_LONGEST = 676  # 678 -> 676 (C22-C28, 2026-09-11: the header renders its own extra row, one copy of the type list, the Unpublished gate and the ranking step, twenty-one literals onto the ladder, dead surface gone, one completion effect)  # 676 -> 678 (C16-C21, 2026-09-11: per-source thumbnail retries, the drag gate on pre-warmed decoders, the server's Claude status on its page, a failed save that says so, the scan bar and a refusal announced)  # +14 (B46, 2026-09-11): the schedule form's model picker windows its rows - the hook call, the visible slice, the spacers and the probe  # components/ScheduleFormModal.tsx, in code lines
# 674 -> 672: the report-hosting field moved out to its own component, which is the
# large-file ratchet doing its job — the dialog had crossed the line the day the section
# was written inline.
# 673 -> 674: the schedule dialog's Claude line now names the ONE switch — the wording
# grew a line when the second switch was collapsed into it ("these should both toggle
# on and off together!").
# 656 -> 674: the schedule form says whether Claude will be asked when it fires.
#   Reported as missing: "there is nothing about enabling claude in the sceduled run
#   selection screen" — and there was not, so somebody setting a run for 1am had no
#   way to know whether it would spend anything. It REPORTS rather than switching:
#   the switch lives beside the Claude row, and this app already learned from the
#   Slack panel that two controls for one setting disagree and then neither can be
#   trusted. Seven lines lighter than the first attempt, which fetched the setting
#   here and became a 41st piece of state in the app's longest component — the
#   state budget caught that, and passing it from its owner was the better fix.      # the biggest file, in code lines (ScheduleFormModal.tsx)
# 42 -> 43, the third ratchet argued with today and the one I am least comfortable about. The
# hook is the step that moves a queue card one place, so reordering stops requiring a mouse
# drag — the last mouse-only action in the app. A budget on component complexity that blocks a
# keyboard path to a pointer-only feature is being pointed at the wrong thing.
#
# Dashboard is genuinely too big and this does not help. The drag state, the drop handler and
# this step are one concern and belong in a hook of their own; that is a real cut and it is not
# this commit.
MAX_HOOKS = 40         # the most useState/useEffect/... in one component (Dashboard.tsx)
# 43 -> 40: the arrival-sweep flag left Dashboard. It was a useRef plus a useEffect plus a
#   useMemo for the effect's dependency key — all three gone, because a page-lifetime latch
#   needs none of them. The ref dying with the mount WAS the bug: App.tsx remounts the page
#   on every tab switch, which reset it and blanked whatever the window brought back next.


def strip(s):
    """Source with its comments removed.

    Block comments go first, because a `//` inside one is not a line comment and stripping in
    the other order would eat real code after it. Every measurement below runs on this — a
    check that reads raw source ends up measuring the prose that explains it, which is how five
    separate checks in this project have matched their own comments."""
    return re.sub(r"^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", s, flags=re.S), flags=re.M)


def measure(path):
    """(code lines, raw lines, hook count) for one file.

    Comments are stripped before counting so the budget taxes complexity rather than
    explanation — see the note at the top.

    THE HOOK COUNT USED TO BE MEASURED ON RAW SOURCE, alone among the measures here, and it
    counted the import line: `import { useState, useEffect, useMemo } from 'react'` scored three
    before a single hook was called. Every file's figure was inflated by four to six, so the
    budget was not the quantity its own description claimed. Now counted on stripped source with
    import lines removed — Dashboard.tsx 47 -> 42, App.tsx 38 -> 32."""
    s = io.open(path, encoding="utf-8").read()
    raw = s.count("\n") + 1
    t = strip(s)
    code = sum(1 for line in t.split("\n") if line.strip())
    calls = re.sub(r"^\s*import\b[^\n]*$", "", t, flags=re.M)
    hooks = len(re.findall(r"\buse(?:State|Effect|Callback|Memo|Ref|Reducer)\b", calls))
    return code, raw, hooks


files = []
for root, _dirs, names in os.walk(SRC):
    for name in names:
        if name.endswith((".tsx", ".ts")):
            p = os.path.join(root, name)
            code, raw, hooks = measure(p)
            files.append((code, raw, hooks, os.path.relpath(p, SRC).replace("\\", "/")))
files.sort(reverse=True)

chk("there are interface files to measure", len(files) > 20, len(files))

print("\n1) SIZE")
print(f"   {'code':>5} {'raw':>5} {'hooks':>5}  file")
for code, raw, hooks, name in files[:8]:
    print(f"   {code:5} {raw:5} {hooks:5}  {name}")
total_code = sum(f[0] for f in files)
total_raw = sum(f[1] for f in files)
print(f"   {total_code} code lines of {total_raw} raw "
      f"({100 * (total_raw - total_code) // total_raw}% explanation)")

large = [(c, n) for c, _r, _h, n in files if c > LIMIT]
longest = files[0][0]
chk(f"no more than {MAX_LARGE_FILES} files over {LIMIT} code lines", len(large) <= MAX_LARGE_FILES,
    f"{len(large)}: {[n for _c, n in large]}")
chk(f"the longest is no more than {MAX_LONGEST} code lines", longest <= MAX_LONGEST,
    f"{longest} — {files[0][3]}")

# THE RATCHET'S TEETH. Without these two the budget drifts upward silently: a file shrinks, the
# limit stays where it was, and the next thing to grow has free room it was never granted.
chk("the file-count budget matches reality", MAX_LARGE_FILES == len(large),
    f"budget says {MAX_LARGE_FILES}, reality is {len(large)} — lower MAX_LARGE_FILES in this file")
chk("the longest budget matches reality", MAX_LONGEST == longest,
    f"budget says {MAX_LONGEST}, reality is {longest} — lower MAX_LONGEST in this file")


print("\n2) HOW MUCH STATE ONE COMPONENT HOLDS")
# Size is the unarguable measure; this is the one that actually predicts whether a component can
# be reasoned about. A file with forty pieces of independent state has more orderings than
# anyone can hold, and that is where "it worked yesterday" comes from.
worst_hooks = max(f[2] for f in files)
worst_name = next(n for _c, _r, h, n in files if h == worst_hooks)
print(f"   most state in one component: {worst_hooks} hooks in {worst_name}")
chk(f"no component holds more than {MAX_HOOKS} pieces of state", worst_hooks <= MAX_HOOKS,
    f"{worst_hooks} in {worst_name}")
chk("the hook budget matches reality", MAX_HOOKS == worst_hooks,
    f"budget says {MAX_HOOKS}, reality is {worst_hooks} — lower MAX_HOOKS in this file")


print("\n3) THE RULES THAT COST THIS PROJECT REAL TIME")
# Not style. Each of these is a bug that shipped, was hunted, and is written down so it cannot
# ship twice.
# BOTH CARDS, because the rule says both. CLAUDE.md rule 1 is "never put backdrop-blur on a queue
# OR CATALOGUE card", and rule 3 governs every grid — but this read QueueCard.tsx alone, so a
# backdrop-filter added to ModelCard.tsx (the catalogue card, 1,147 of them in one grid: the worse
# case of the two) shipped green. The rule claimed enforcement it did not have, in the file the
# rule names as its enforcer.
CARD_FILES = ("QueueCard.tsx", "ModelCard.tsx")
card_raw = "\n".join(io.open(os.path.join(SRC, "components", f), encoding="utf-8").read()
                     for f in CARD_FILES)
css = io.open(os.path.join(SRC, "index.css"), encoding="utf-8").read()

# COMMENTS ARE STRIPPED BEFORE ANY OF THESE ARE JUDGED, and that is not a detail. Every rule
# below is documented at length in the file it governs — "do not reintroduce backdrop-filter
# here", "the cap belongs on the STAGGER" — so a check reading the raw text finds the sentence
# forbidding the thing and reports the thing. The first run of this suite did exactly that.
# This project has hit that trap repeatedly: a check that matches its own docstring proves only
# that someone wrote a docstring.
card = re.sub(r"/\*.*?\*/", "", card_raw, flags=re.S)
card = re.sub(r"^\s*//.*$", "", card, flags=re.M)

# A grid of hover-transformed cards with a backdrop blur made this app's browser engine
# mis-sample the shared backdrop texture and paint white lines onto cards half a grid away.
# It was hunted for weeks and proven by elimination.
chk(f"no backdrop blur on either card ({', '.join(CARD_FILES)})",
    not re.search(r"backdrop-(blur|saturate)", card),
    "PROVEN cause of the white-lines glitch — large panels are fine, a grid of cards is not")

# Capping the SET of animated elements leaves a visible line across the grid: everything past
# the cap is drawn immediately while the items before it are still waiting their turn. It has
# now shipped twice, once as the entrance cascade and once as the ambient float.
chk("nothing decides by position what an item gets",
    not re.search(r"\b(?:frozenIndex|index)\s*[<>]=?\s*[A-Z_0-9]", card),
    "the cap belongs on the DELAY (--cascade-cap), never on the set")

# A live blur filter behind translucent panels cost 100ms a frame on any hardware, and was the
# real reason the app felt slow — not the machine, not the animations.
# BOTH ENDS ASSERTED. str.find answers -1 instead of raising, so renaming either selector makes
# this slice empty — and "filter: blur(" is not in an empty string, so the ban below would pass
# while reading nothing. That ban is the one that keeps the 100ms-per-frame blur out; it is the
# single largest performance defect this project has had, and a vacuous check is how it comes
# back unnoticed.
_glow_at, _keyf_at = css.find("body::before, body::after"), css.find("@keyframes aurora-a")
chk("the glow block was found at all", _glow_at >= 0 and _keyf_at > _glow_at,
    f"glow at {_glow_at}, keyframes at {_keyf_at} — the slice is empty or backwards, and the "
    f"live-blur ban below would pass without examining any CSS")
glow = css[_glow_at:_keyf_at]
chk("the background glow is a pre-baked gradient, not a live blur",
    "filter:" not in glow.replace("backdrop-filter", ""),
    "blur(90px) behind the panels measured 100ms/frame; the gradient measured 16.7ms")

print("\n4) EVERY HAND-WRITTEN CLASS ACTUALLY STYLES SOMETHING")
# A MISSPELLED TAILWIND UTILITY FAILS LOUDLY — it is generated on demand, so a typo produces no
# class and the element visibly loses the style. A misspelled HAND-WRITTEN class fails silently:
# the element renders, nothing errors, and the rule it was meant to pick up simply never applies.
#
# It had already happened, in the app's main explanatory affordance. `tip-anchor-row` was written
# in three components and defined nowhere; the class that exists is `tip-row`. Its whole job is
# to be the positioning context for a tooltip whose trigger deliberately sets `position: static`,
# so with the row unstyled the bubbles resolved against the sidebar instead — the Status Key's
# explanations rendered above the entire sidebar rather than above the row being hovered. Three
# rows, one letter-for-letter mistake, no error anywhere.
#
# SEPARATING THE TWO KINDS IS THE WHOLE TRICK. Tailwind's utilities never appear as a rule in the
# stylesheet, so demanding that every class token be declared would flag thousands of correct
# ones. But every hand-written class here belongs to a FAMILY the stylesheet does declare —
# qcard-, tip-, info-, prog-, hd-. So the rule is narrow and exact: inside a family the stylesheet
# declares, every token used must be a token defined.
css_code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)   # the comments discuss class names too
declared = set(re.findall(r"\.([a-z][a-z0-9]*(?:-+[a-z0-9]+)+)", css_code))
families = {d.split("-")[0] for d in declared}

dead = {}
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if not fn.endswith(".tsx"):
            continue
        path = os.path.join(here, fn)
        body = strip(io.open(path, encoding="utf-8").read())
        for m in re.finditer(r'className=(?:"([^"]*)"|\{`([^`]*)`\})', body):
            for tok in (m.group(1) or m.group(2) or "").split():
                # A template literal splices values in; those fragments are not class names.
                if not re.fullmatch(r"[a-z0-9-]+", tok) or "-" not in tok:
                    continue
                if tok.split("-")[0] in families and tok not in declared:
                    dead.setdefault(tok, set()).add(os.path.relpath(path, SRC))

print(f"   {len(declared)} hand-written classes in {len(families)} families")
chk("no class in a declared family is left undeclared",
    not dead, "; ".join(f"{t} used in {sorted(w)} but styles nothing" for t, w in dead.items()))

print("\n5) NO COMPONENT QUOTES A COLOUR THAT ONLY ONE THEME HAS")
# Every colour in this app is meant to be a token, because a token has two halves and swaps when
# the theme does. A colour written out longhand in a component has one half: correct in the theme
# it was picked in, wrong in the other, and silent about it. It survives until somebody happens to
# look at the app in the other theme.
#
# It had survived on the busiest surface there is. The queue card's `waiting` and `running` rows
# carried literal teal while every other row beside them named a token — so in light mode the card
# you actually watch kept a pale dark-mode cyan while its neighbours went deep green and deep red.
# The badge directly above had this same bug found and fixed months earlier; its neighbour was
# missed. The tokens for exactly this existed and were used nowhere.
#
# THE RULE IS NOT "no colour literals". Some are genuinely theme-independent — a black drop
# shadow, a white inset highlight — and banning those would make the check noise, which is how a
# check gets deleted. The precise question is: does this literal appear in ONE theme's token block
# and not the other? That is proof it is one theme's colour, quoted by hand.
theme_at = css_code.index("@theme {")
light_at = css_code.index('[data-theme="light"] {', theme_at)


def _colours(block_text):
    """Every colour in a block, as plain rgb triples so spacing and notation cannot hide a match."""
    found = set()
    for m in re.finditer(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", block_text):
        found.add(tuple(int(m.group(i)) for i in (1, 2, 3)))
    for m in re.finditer(r"#([0-9a-fA-F]{6})\b", block_text):
        h = m.group(1)
        found.add(tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)))
    return found


_dark = _colours(css_code[theme_at:light_at])
_light = _colours(css_code[light_at:css_code.index("\n}", light_at)])
# Pure black and pure white belong to neither theme; they are what a shadow and a highlight are
# made of. Named rather than inferred, so the exemption is exactly two colours wide.
NEUTRAL = {(0, 0, 0), (255, 255, 255)}
dark_only, light_only = (_dark - _light) - NEUTRAL, (_light - _dark) - NEUTRAL

wrong_theme = []
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if not fn.endswith((".tsx", ".ts")):
            continue
        path = os.path.join(here, fn)
        body = strip(io.open(path, encoding="utf-8").read())
        for m in re.finditer(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)|#([0-9a-fA-F]{6})\b", body):
            if m.group(4):
                h = m.group(4)
                rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
            else:
                rgb = tuple(int(m.group(i)) for i in (1, 2, 3))
            side = "dark" if rgb in dark_only else "light" if rgb in light_only else None
            if side:
                wrong_theme.append(f"{os.path.relpath(path, SRC)}:"
                                   f"{body.count(chr(10), 0, m.start()) + 1} {m.group(0)} "
                                   f"is the {side} theme's colour")

print(f"   {len(dark_only)} dark-only and {len(light_only)} light-only colours in the tokens")
chk("no component hardcodes one theme's colour", not wrong_theme, wrong_theme)

print("\n6) THE SHAPE SCALE, AND ONE SHAPE PER JOB")
# SEVENTEEN CORNER RADII AND FOURTEEN LETTER-SPACINGS, every one a one-off — 3, 4, 5, 6, 8, 9,
# 10, 11, 13px plus four Tailwind names and the pill. Exactly the pile the type scale replaced,
# in a different property, and it decays the same way: each addition is a pixel from something
# that already exists, so nobody notices any single one.
#
# Both are ratchets against the real count, not a fixed allowance, so a tidy-up that removes one
# lowers the ceiling with it.
MAX_RADII = 5        # rounded-tight / control / panel / card / full
MAX_TRACKING = 5     # label / caps / brand, plus what Tailwind already had
MAX_REPEATED_SHAPES = 12   # was 13; the two header switches became one Switch component

shape_tokens, radii, tracks = {}, set(), set()
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if not fn.endswith(".tsx"):
            continue
        body = strip(io.open(os.path.join(here, fn), encoding="utf-8").read())
        # The WHOLE class token, greedily — an earlier version stopped after `rounded-t` and
        # so reported `rounded-tight` as a side-variant of a radius that does not exist.
        for m in re.finditer(r"(?<![\w-])rounded(?:-(?:\[[^\]]+\]|[a-z0-9]+))*", body):
            radii.add(re.sub(r"^rounded-(?:[trbl]{1,2})(?=-)", "rounded", m.group(0)))
        for m in re.finditer(r"(?<![\w-])tracking-(?:\[[^\]]+\]|\w+)", body):
            tracks.add(m.group(0))
        # A "shape" is the paint-and-box part of a className, with layout stripped out: two
        # buttons that differ only in flex-1 vs w-full are the same shape wearing two hats.
        for m in re.finditer(r'className="([^"]*)"', body):
            toks = [t for t in m.group(1).split()
                    if t.startswith(("rounded", "border", "bg-", "shadow-", "px-", "py-"))]
            if len(toks) >= 4:
                shape_tokens[" ".join(toks)] = shape_tokens.get(" ".join(toks), 0) + 1

# AND THE STYLESHEET, which this ratchet did not look at for its entire existence. It walked
# .tsx and counted Tailwind class names, so ten `border-radius:` declarations sat in index.css
# the whole time and none of them counted: 20px twice, 3px twice, 9px, 6px, and the scale's own
# values written out as literals. The pile it was built to stop had simply moved next door.
#
# Two of those were pills written as numbers (a 20px radius on an 8px scrollbar, a 3px radius on
# a 5px-tall progress bar — both fully round already), and one was a box disagreeing with its own
# blurred backdrop by a pixel. None of that is visible in a diff of component files.
#
# A radius in the stylesheet is now allowed to be a token, the pill, a circle, or inherited, and
# nothing else. Not a ratchet-with-a-count: there is no reason for a literal to exist here at
# all, so the allowance is zero and the check names the offender.
ALLOWED_CSS_RADII = {"inherit", "50%", "9999px",
                     "var(--radius-tight)", "var(--radius-control)",
                     "var(--radius-panel)", "var(--radius-card)"}
loose_radii = sorted({m.group(1).strip()
                      for m in re.finditer(r"border-radius:\s*([^;]+);", css_code)}
                     - ALLOWED_CSS_RADII)
chk("every radius in index.css is on the scale", not loose_radii,
    f"literal radii: {loose_radii} — use a --radius-* token, or 9999px if it is a pill")

repeated = {s: n for s, n in shape_tokens.items() if n > 1}
print(f"   {len(radii)} radii, {len(tracks)} letter-spacings, "
      f"{len(repeated)} shapes written out more than once")
for name, got, cap in (("corner radii", len(radii), MAX_RADII),
                       ("letter-spacings", len(tracks), MAX_TRACKING),
                       ("retyped shapes", len(repeated), MAX_REPEATED_SHAPES)):
    chk(f"no more than {cap} {name} ({got})", got <= cap,
        f"{got} — put it on the scale in index.css, or name it in Button.tsx / SectionLabel.tsx")
    chk(f"  the {name} budget matches reality", got == cap,
        f"budget says {cap}, reality is {got} — lower it in this file")

print("\n6b) THE SPACING LADDER, AND THE ESCAPE HATCHES OUT OF IT")
# TYPE HAD A SCALE AND A RATCHET. SHAPE HAD A SCALE AND A RATCHET. SPACING HAD NEITHER, and it
# decayed in exactly the way both of those had already decayed once — which is the argument for
# this section: the failure was not that somebody was careless about padding, it was that two
# properties were guarded and the third was not, so the pressure went where the guard was not.
#
# Tailwind's own scale steps by 4px with a single half-step at 2px. That is right for a page and
# too coarse for this app: it is a dense automation dashboard, its controls are small, and people
# reached past the grid constantly with `py-[Npx]`. The result was every whole pixel from 2 to 10
# in simultaneous use — 3px in eleven places, 5px in ten, 7px in eight, 9px in five, 13px in five
# — none of them findable, none of them shared, and each one individually reasonable.
#
# The odd pixels are named now (--spacing-hair/snug/cozy/roomy/inset), and the strays that were
# duplicates of a Tailwind step in disguise say so instead (2px IS 0.5, 10px IS 2.5). Nothing
# moved: every value is the value that was already there, so this was checkable rather than
# eyeballed.
SPACING_PROPS = r"(?:p|px|py|pt|pb|pl|pr|m|mx|my|mt|mb|ml|mr|gap|gap-x|gap-y|space-x|space-y)"

# WHAT IS LEFT, AND WHY IT IS ALLOWED TO BE LEFT. One escape hatch survives and it is not a
# spacing step: it is a CLEARANCE, the width of something else expressed as padding. The queue
# card's title has px-[30px] to clear the mark on one side and the remove x on the other, and
# QueueCard.tsx pulls those offsets out of this very file to compare them. Snapping it to a
# ladder step would break a real geometric relationship to satisfy a rule about rhythm — the
# same reasoning that keeps icon glyphs off the type scale.
#
# 2 -> 1: the search field's pl-[26px] is gone, and not by being snapped to the ladder. It never
# worked. The base rule for form fields is `input:not([type="range"])`, which outscores any
# single class, so the field asked for 26px of clearance, was given the base 10px, and the
# magnifier sat on the first letter of the placeholder — in both search boxes, since they share
# one component. The clearance is a token in index.css now, where it can win.
MAX_SPACING_HATCHES = 1
MAX_LADDER_STEPS = 5      # hair / snug / cozy / roomy / inset

hatches = {}
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if not fn.endswith(".tsx"):
            continue
        body = strip(io.open(os.path.join(here, fn), encoding="utf-8").read())
        for m in re.finditer(rf"(?<![\w-]){SPACING_PROPS}-\[([^\]]+)\]", body):
            hatches.setdefault(m.group(1), []).append(fn)

ladder = sorted(re.findall(r"--spacing-([a-z]+):", css_code))
print(f"   {len(ladder)} named steps ({', '.join(ladder)}), "
      f"{len(hatches)} escape hatches ({', '.join(sorted(hatches)) or 'none'})")

chk(f"no more than {MAX_SPACING_HATCHES} spacing escape hatches ({len(hatches)})",
    len(hatches) <= MAX_SPACING_HATCHES,
    f"{sorted(hatches)} — put it on the ladder in index.css, or say in a comment why it is a "
    f"clearance rather than a step")
chk("  the escape-hatch budget matches reality", len(hatches) == MAX_SPACING_HATCHES,
    f"budget says {MAX_SPACING_HATCHES}, reality is {len(hatches)} — lower it in this file")
chk(f"no more than {MAX_LADDER_STEPS} named spacing steps ({len(ladder)})",
    len(ladder) <= MAX_LADDER_STEPS, "the ladder is growing back")
chk("  the ladder budget matches reality", len(ladder) == MAX_LADDER_STEPS,
    f"budget says {MAX_LADDER_STEPS}, reality is {len(ladder)} — lower it in this file")

# AND EVERY NAMED STEP IS ACTUALLY USED. A step nobody reaches for is not a scale, it is one more
# thing to choose between — which is the problem the ladder exists to solve, re-created inside it.
unused = [n for n in ladder
          if not any(re.search(rf"(?<![\w-]){SPACING_PROPS}-{n}(?![\w-])",
                               strip(io.open(os.path.join(here, fn), encoding="utf-8").read()))
                     for here, _d, fns in os.walk(SRC) for fn in fns if fn.endswith(".tsx"))]
chk("every named spacing step is used somewhere", not unused,
    f"{unused} — an unused step is a choice with no job")


print("\n6c) THE DIMENSIONS THE SPACING RATCHET CANNOT SEE")
# THE SECTION ABOVE REPORTED "2 ESCAPE HATCHES" AND WAS TELLING THE TRUTH ABOUT PADDING ONLY.
# SPACING_PROPS covers p/m/gap/space, so every raw literal written as a WIDTH, a HEIGHT or an
# offset was invisible to it - 87 of them across 43 distinct values, sitting behind a number
# that said 2. A ratchet that measures a third of the surface reads as a clean bill of health
# for all of it, which is worse than having no ratchet, because nobody goes looking.
#
# THIS IS RECORDED AT TODAY'S REALITY, not at an aspiration. The same decision as every other
# budget here: the number IS the record, so it can only be lowered, and lowering it is how a
# cut gets proved. Six of the 87 went in the same pass that added this - the sliding switch was
# six literals written out twice, in two files, sitting side by side in the same header pill.
DIMENSION_PROPS = (r"(?:w|h|min-w|min-h|max-w|max-h|top|bottom|left|right|inset|size|basis)")
# 75 -> 74: the search field's icon offset was a left-[9px] literal and is a token now, so the
# glyph's position and the text's clearance move together instead of being two numbers in two
# files that had to be remembered.
MAX_DIMENSION_LITERALS = 51  # 72 -> 51 (C22-C28, 2026-09-11: the header renders its own extra row, one copy of the type list, the Unpublished gate and the ranking step, twenty-one literals onto the ladder, dead surface gone, one completion effect)  # 74 -> 72: the four hand-typed 7px status dots became one StatusDot component that owns
# the geometry — two sites' literals left, and the next dot cannot come out 6px.

dims = {}
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if not fn.endswith(".tsx"):
            continue
        body = strip(io.open(os.path.join(here, fn), encoding="utf-8").read())
        for m in re.finditer(rf"(?<![\w-]){DIMENSION_PROPS}-\[([^\]]+)\]", body):
            dims.setdefault(f"{m.group(0)}", []).append(fn)

total_dims = sum(len(v) for v in dims.values())
commonest = sorted(dims.items(), key=lambda kv: -len(kv[1]))[:3]
print(f"   {total_dims} raw dimensions across {len(dims)} distinct utilities; commonest: "
      + ", ".join(f"{k} x{len(v)}" for k, v in commonest))
chk(f"no more than {MAX_DIMENSION_LITERALS} raw dimension literals ({total_dims})",
    total_dims <= MAX_DIMENSION_LITERALS,
    "a width or a height written as a pixel literal is a value nobody can find or share - "
    "give it a token in index.css, or share the component that owns the geometry")
chk("  the dimension budget matches reality", total_dims == MAX_DIMENSION_LITERALS,
    f"budget says {MAX_DIMENSION_LITERALS}, reality is {total_dims} - lower it in this file")

# AND THE GEOMETRY THAT WAS DUPLICATED STAYS SHARED. Both header switches declared the same six
# numbers. One component owns them now; two files reaching for the raw pixels again is the
# specific regression this line catches.
switch_literals = [fn for here, _d, fns in os.walk(SRC) for fn in fns if fn.endswith(".tsx")
                   for fn2 in [os.path.join(here, fn)]
                   if re.search(r"[hw]-\[(?:27|54|21)px\]", strip(io.open(fn2, encoding="utf-8").read()))]
chk(f"the switch geometry lives in one place ({len(switch_literals)} files write it raw)",
    not switch_literals,
    f"{sorted(set(switch_literals))} - use the Switch component, or the --*-switch tokens")

print("\n7) THE CATALOGUE GRID DOES NOT SKIP RENDERING ITS OWN CARDS")
# THIS IS A PIN ON A REVERT, not a leftover. `content-visibility: auto` on the catalogue card is
# the obvious one-line answer to 1,147 permanently-rendered cards, it is genuinely tempting, and
# at 4K it puts holes in the grid: cards hold their cells at the stand-in height and paint
# nothing, so a row shows three cards then blank space, and the next row starts midway across.
# Reported with a screenshot an hour after it shipped.
#
# It reads as the hole-in-the-grid bug this project already fixed once, arriving from a different
# direction — and it is exactly what the standing "check it at 4K" rule exists for. The full note,
# including why contain-intrinsic-size cannot fix it and what the real answer would be, is in
# index.css above .card-error-portal.
model_card_src = strip(io.open(os.path.join(SRC, "components", "ModelCard.tsx"),
                               encoding="utf-8").read())
chk("no content-visibility on the catalogue card",
    "content-visibility" not in css_code and "card-skip-offscreen" not in model_card_src,
    "at 4K this leaves blank cells mid-row; see the note in index.css before trying it again")


print("\n7b) ONE TIMER PER ENDPOINT, NOT ONE PER CALLER")
# A POLLING HOOK LOOKS LIKE IT COSTS ONE TIMER AND COSTS ONE PER CALLER, which is invisible in
# the component that calls it and invisible in the hook that defines it. `useScanProgress` was
# mounted four to five times at once — App, ScanProgressBar, and twice more inside
# useEnvironments, which is itself mounted twice on the Dashboard — so the app asked the server
# the same question four or five times a second, for as long as it was open, for a 155-byte
# answer. `useRunLog` was mounted twice, and its file reaches about 1.9 MB on a full run.
#
# None of those callers was doing anything wrong. Each asked for what it needed; the hook had no
# way to say "somebody is already asking". useSharedPoll gives it one, and this keeps it that
# way — a hook that grows its own setInterval around a fetch has quietly gone back to one timer
# per caller, and nothing about the app will look different until somebody counts the requests.
HOOKS = os.path.join(SRC, "hooks")
own_timer = []
for fn in sorted(os.listdir(HOOKS)):
    if not fn.endswith(".ts") or fn in ("sharedPoll.ts", "useVisibleInterval.ts"):
        continue
    body = strip(io.open(os.path.join(HOOKS, fn), encoding="utf-8").read())
    if "fetch(" in body and re.search(r"\bsetInterval\s*\(", body):
        own_timer.append(fn)

print(f"   {len(own_timer)} hook(s) run their own timer around a fetch")
# A RATCHET, not a ban, and each survivor has a reason. useModels and useEnvironments carry
# mutation logic that must not sit behind a shared read; useRunStatus tracks a connection error
# the offline banner depends on; useSchedules and useSlackManualReport are each asked for by one
# component. The number may come down and must not go up — every increase is another endpoint
# asked N times a second instead of once.
# Was 5, then 3, now 0. None of the five was merged into anything: each kept its own fetch, its
# own error handling and its own reasons for existing separately, and gave up only the question of
# how often to ask a window nobody is looking at.
MAX_OWN_POLL_TIMERS = 0
chk(f"no more than {MAX_OWN_POLL_TIMERS} hooks poll on their own timer ({len(own_timer)})",
    len(own_timer) <= MAX_OWN_POLL_TIMERS,
    f"{own_timer} — route it through useSharedPoll unless it is genuinely single-caller")
chk("  the poll-timer budget matches reality", len(own_timer) == MAX_OWN_POLL_TIMERS,
    f"budget says {MAX_OWN_POLL_TIMERS}, reality is {len(own_timer)} — lower it in this file")

# AND THE TWO THAT WERE MEASURED AS MULTI-CALLER STAY SHARED.
for _hook, _what in (("useRunLog.ts", "the run log"), ("useScanProgress.ts", "scan progress")):
    _body = strip(io.open(os.path.join(HOOKS, _hook), encoding="utf-8").read())
    chk(f"  {_what} is fetched through the shared poller",
        "useSharedPoll" in _body and not re.search(r"\bsetInterval\s*\(", _body),
        f"{_hook} polls on its own again")

# AND THE SHARED POLLER SLOWS DOWN WHILE NOBODY IS LOOKING.
#
# THIS APP SPENDS MOST OF ITS LIFE IN THE TRAY — a run takes hours and the window is minimised
# for nearly all of it, which is the documented, intended way to use it. Every poll ran at full
# speed throughout: roughly 9,700 requests an hour across five endpoints, including the run log
# at up to 1.9 MB a time, to paint a window nobody can see.
#
# The comment defending that said the tray icon, the Slack report and the scheduled runner
# depended on it. None of it was true — the frontend never calls Tauri's `invoke`, the tray
# tooltip has no callers, and Slack and the scheduler are separate processes reading files off
# disk. Section 8's exemption below quoted the same false premise, so the ratchet was enshrining
# it.
#
# SLOWED, NOT SKIPPED, and the distinction is the whole reason this is a separate rule from
# section 8's. A skipped layout measurement cannot miss anything — nothing is on screen. A
# skipped POLL can miss a phase transition, and the popup announcing a finished run keys off one.
# THE RULE MOVED, AND THAT MOVE IS THE POINT. It used to live inside the shared feed, so the two
# hooks that do not use the shared feed — the 5.4MB catalogue and the run status — kept their
# plain setInterval and polled a minimised window at full rate for the whole length of a run.
# Half the pollers obeying a rule is not a rule.
poll_src = strip(io.open(os.path.join(HOOKS, "pollSchedule.ts"), encoding="utf-8").read())
# ASKED OF THE EXPRESSIONS, NOT OF THE FILE — and the first version of these three checks is
# why that sentence is here. They searched for `document.hidden`, `visibilitychange` and
# `HIDDEN_MULTIPLIER` anywhere in the source. Both mutations passed: delete the branch that
# lengthens the wait and `document.hidden` still appears in the guard clause underneath; delete
# the listener registration and `visibilitychange` still appears in the cleanup that removes it.
# Presence is not use, which is the exact fault this suite keeps finding in other people's checks.
#
# ASKED OF isAppHidden() NOW, not `document.hidden`, and the reason is the whole of B1: this
# window is hidden by the shell calling Win32 ShowWindow(SW_HIDE), and WebView2's visibilityState
# follows the controller rather than the window — so the signal these two checks were pinning may
# never change, and the rule they guard could have been costing nothing the entire time. See
# frontend/src/utils/appHidden.ts. The lesson above is unchanged and still the reason these are
# regex over expressions rather than substring searches.
chk("the wait itself is longer while the window is hidden",
    re.search(r"isAppHidden\(\)\s*\?.{0,60}HIDDEN_MULTIPLIER", poll_src) is not None,
    "every poll runs at full speed for the hours this app spends minimised")
chk("  and the poller subscribes to being looked at again",
    re.search(r"onAppVisibilityChange\(\s*onVisible\s*\)", poll_src) is not None,
    "without it, what you see on returning is up to a slow tick out of date")
# SLOWED, NOT STOPPED: the next tick is scheduled on whether the feed is still ALIVE, never on
# whether the window is visible. If rescheduling were conditional on visibility the poll would
# stop dead while hidden and could swallow the 'draining' -> 'complete' edge the end-of-run popup
# keys off.
chk("  the next tick is scheduled on liveness, not on visibility",
    poll_src.count(".then(schedule)") >= 2
    and not re.search(r"document\.hidden[^;]{0,40}return", poll_src.split("const onVisible")[0]),
    "a poll that stops entirely while hidden can miss the transition that ends a run")

# AND NO POLLER KEEPS A SCHEDULE OF ITS OWN. This is the check that would have caught the original
# gap: the rule was written, correct, and applied to three endpoints out of five, and nothing
# anywhere asked about the other two.
self_scheduled = []
for fn in sorted(os.listdir(HOOKS)):
    if not fn.endswith(".ts") or fn in ("pollSchedule.ts", "useVisibleInterval.ts"):
        continue
    body = strip(io.open(os.path.join(HOOKS, fn), encoding="utf-8").read())
    if "fetch(" not in body:
        continue
    # THERE ARE EXACTLY TWO SANCTIONED ANSWERS to "what does this timer do while the window is in
    # the tray", and both are already written down. SLOW it (startPolling) when a missed tick could
    # swallow an edge — the end-of-run popup keys off one. SKIP it (visibleInterval) when it could
    # not, because the callback runs the instant the window is looked at again. What is banned is
    # neither: a bare repeat timer around a fetch, asking the server for an answer nobody can see,
    # for the hours this app spends minimised.
    if re.search(r"\bsetInterval\s*\(|\bsetTimeout\s*\(.{0,80}poll", body):
        self_scheduled.append(fn)
chk(f"no hook around a fetch runs a bare repeat timer ({len(self_scheduled)})",
    not self_scheduled,
    f"{self_scheduled} — use startPolling (slow it) or visibleInterval (skip it); a bare timer "
    f"polls at full speed for the hours this app spends minimised")

# AND THE SKIP IS NOT WRITTEN OUT BY HAND. Two hooks had the three-line version copied verbatim,
# which is how a rule ends up applied in some places and not others: nothing connects the copies,
# so improving one improves one.
handrolled = []
for fn in sorted(os.listdir(HOOKS)):
    if not fn.endswith(".ts") or fn == "useVisibleInterval.ts":
        continue
    body = strip(io.open(os.path.join(HOOKS, fn), encoding="utf-8").read())
    if re.search(r"if\s*\(\s*!document\.hidden\s*\)", body) and "visibleInterval" not in body:
        handrolled.append(fn)
chk(f"nobody hand-rolls skip-while-hidden ({len(handrolled)})", not handrolled,
    f"{handrolled} — visibleInterval already does exactly this")

# NO CACHE-BUSTING ON A FILE THE SERVER CAN SAY IS UNCHANGED. `?` + Date.now() makes every
# request unique, so Last-Modified and ETag can never fire and an unchanged answer is re-sent in
# full. The freshness guard it stood in for is the raw-text comparison, which is strictly better.
busting = []
for _here, _dirs, _files in os.walk(SRC):
    for _fn in _files:
        if not _fn.endswith((".ts", ".tsx")):
            continue
        _b = strip(io.open(os.path.join(_here, _fn), encoding="utf-8").read())
        for _m in re.finditer(r"fetch\(\s*['\"`][^'\"`]*\?['\"`]?\s*\+\s*Date\.now\(\)", _b):
            busting.append(_fn)
chk(f"nothing defeats the server's own caching ({len(busting)})", not busting,
    f"{sorted(set(busting))} — a unique URL per request means every poll re-downloads a file "
    f"the server was ready to say had not changed")


print("\n8) NOTHING MEASURES THE LAYOUT FOR A WINDOW NOBODY IS LOOKING AT")
# THIS APP SPENDS MOST OF ITS LIFE IN THE TRAY. A run takes hours and the window is minimised for
# nearly all of it — the documented, intended way to use it. Sixteen timers ran the whole time and
# only four ever asked whether the window was visible.
#
# Three of them are the expensive kind: they force a LAYOUT. Every hairline's rectangle every
# 400ms, the sidebar density every 400ms, the header height every 500ms — a layout the browser
# will never draw, computed for hours, to answer a question about a window nobody can see.
#
# index.css already pauses the ANIMATIONS on a hidden window and says why: "Nothing is on screen,
# so this cannot change how anything looks." The same argument applies to a timer. The rule is
# therefore narrow and exact: a timer whose callback MEASURES must go through visibleInterval.
MEASURING = ("getBoundingClientRect", "offsetHeight", "offsetWidth", "offsetTop", "clientHeight")
unguarded = []
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if not fn.endswith((".ts", ".tsx")) or fn == "useVisibleInterval.ts":
            continue
        path = os.path.join(here, fn)
        body = strip(io.open(path, encoding="utf-8").read())
        if "window.setInterval" not in body:
            continue
        if not any(m in body for m in MEASURING):
            continue          # counts a clock, or polls — see the poll rule in 7b
        if "document.hidden" in body or "visibilitychange" in body:
            continue
        unguarded.append(os.path.relpath(path, SRC))

print(f"   {len(unguarded)} file(s) time a layout measurement without checking visibility")
chk("every layout-measuring timer stops while the window is hidden", not unguarded,
    f"{unguarded} — use visibleInterval; forcing a layout for a window nobody can see is pure "
    f"cost, and this app is minimised for most of every run")

print("\nEVERY WINDOWED LIST IS ITS OWN OFFSET PARENT")
# THE HOOK HAS A PRECONDITION AND IT WAS WRITTEN DOWN IN ONE PLACE. useWindowedRows measures where
# row zero is with offsetTop, which is relative to the nearest POSITIONED ancestor — so the
# scroller must be positioned, or the measurement silently includes however much of the page sits
# above it. The Catalog's grid carries `relative` with a comment saying exactly this.
#
# The run log was windowed later, reusing the hook without its precondition, and inherited about
# 830px of page. The right rows were chosen and drawn where nobody could see them: a half-scrolled
# panel showed blank space. Nothing in the source looked wrong, and two source-level checks passed
# while it was broken.
#
# So it is a rule now rather than a comment in one file. A precondition that lives only next to
# the first caller is a precondition the second caller will not know about.
windowed = []
for _here, _dirs, _files in os.walk(SRC):
    for _fn in _files:
        if not _fn.endswith(".tsx"):
            continue
        _body = io.open(os.path.join(_here, _fn), encoding="utf-8").read()
        if "win.scrollRef" not in _body and "scrollRef=" not in _body:
            continue
        for _m in re.finditer(r"ref=\{win\.scrollRef\}(.{0,600}?)className=\"([^\"]*)\"",
                              _body, re.S):
            if "relative" not in _m.group(2).split():
                windowed.append(f"{_fn}: {_m.group(2)[:60]}…")
chk(f"every windowed scroller is positioned ({len(windowed)} unpositioned)", not windowed,
    f"{windowed} — useWindowedRows measures row zero with offsetTop, which is relative to the "
    f"nearest positioned ancestor; without `relative` the window is offset by whatever sits "
    f"above the scroller on the page")


print("\nNO CONTROL FADES ITS OWN LABEL ON HOVER OR WHEN SWITCHED OFF")
# THE RULE ui.ts ALREADY STATES, now enforced. Ten controls once chose their own
# `disabled:opacity-30/45/50/60`, measured between 1.57:1 and 2.92:1 — every one below the floor
# a control label needs, and NOT ONE visible to the contrast suite, because opacity is applied
# after the colours resolve. So nothing measuring colour can see through it, and that is exactly
# why it needs a rule of its own rather than a threshold.
#
# They were replaced with a --color-disabled ink, which IS checked like every other colour. Three
# survived that cleanup and were found by an outside reviewer a year later: a chevron sitting
# permanently at 2.45:1, a disabled environment button that faded its own label ON HOVER — the
# very symptom CLAUDE.md rule 5 describes, arriving by a different mechanism — and the running
# Update button at 2.49:1.
#
# INTERACTION FADES ONLY. A plain `opacity-N` has legitimate uses here (a decorative icon, the
# thumbnail layer, a card mid-drag) and several are deliberate; what is banned is a control
# dimming itself in response to hover, focus, or being disabled, because that always lands on
# text and always hides from the colour checks.
_fades = []
for _root, _dirs, _files in os.walk(os.path.join(BASE, "frontend", "src")):
    for _f in _files:
        if not _f.endswith((".tsx", ".ts")):
            continue
        _p = os.path.join(_root, _f)
        _body = io.open(_p, encoding="utf-8").read()
        # Comments are not code — ui.ts documents the banned pattern by name.
        _body = re.sub(r"/\*.*?\*/|//.*", "", _body, flags=re.S)
        for _n, _line in enumerate(_body.split("\n"), 1):
            for _m in re.finditer(r"(?:disabled|hover|focus|focus-visible):opacity-(\d+)", _line):
                if _m.group(1) == "100":
                    continue          # revealing something is the opposite problem
                _fades.append(f"{os.path.relpath(_p, BASE)}:{_n} {_m.group(0)}")
chk(f"nothing dims its own label on hover, focus or disable ({len(_fades)})", not _fades,
    "; ".join(_fades[:5]) + " — use the --color-disabled ink instead, which the contrast suite "
    "can actually see; the cursor already carries the 'you cannot press this' message")


print("\nTHE INTERFACE'S PURE LOGIC IS TESTED")
# SEVEN SMALL MODULES DECIDE THINGS THE OPERATOR ACTS ON — when a schedule next fires, whether it
# fires on a given day, how a countdown reads, what a queue will cost, which models a search
# matches and how it ranks them — and not one of them had a test. They were all exported anyway,
# which is usually the sign that somebody meant to write some.
#
# This ratchets WHICH modules are covered, not how many assertions exist. A count of checks is
# trivial to inflate and says nothing; a module named here means somebody sat down and decided
# what it ought to do.
units = io.open(os.path.join(BASE, "tests", "frontend_units.ts"), encoding="utf-8").read()
for _m in ("scheduleTime", "fuzzySearch", "queueCostEstimate", "scheduleLabels"):
    chk(f"  {_m} has unit tests", f"utils/{_m}.ts" in units,
        "it decides something the operator reads, and nothing checks it")

# AND THE POSITIVE CONTROL STAYS. Its absence is how the first draft of that file reported green
# while testing nothing: the fixture was missing a field the code checks first, so every "this
# does NOT happen" assertion passed because nothing happened at all.
chk("  the schedule fixture has a positive control",
    "actually occurs somewhere" in units,
    "without it a malformed fixture makes every negative assertion pass for free")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
