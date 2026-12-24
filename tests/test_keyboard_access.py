"""The interface can be operated without a mouse, and nothing is reachable by hover alone.

WHY THIS EXISTS. An independent review scored this app's controls 58 out of 100 — its lowest
score after readability — and every point of that was the same thing: the interface assumed a
mouse. There was no visible keyboard focus anywhere, the shared dialog had no Escape handler
and no focus trap, and the heart and remove buttons on every queue card existed only while the
pointer was over them.

This is the least visible work in the app and the easiest to leave undone, because nothing
looks wrong. It fails silently for anyone using a keyboard, and it fails silently for the owner
too, on the ordinary day when a hand is on the keyboard and the mouse is across the desk.

WHAT IS CHECKED, and each of these is a real defect that was here:

  1. A VISIBLE FOCUS RING. Without it, tabbing through the app moves an invisible cursor. This
     is the one that makes every other keyboard fix pointless if it is missing.
  2. DIALOGS BEHAVE LIKE DIALOGS. Escape closes, focus moves in and is trapped, focus returns
     where it came from, and assistive tech is told it is a dialog. Fourteen files use the
     shared Modal, so fixing it once fixes all of them — which is exactly why it must not
     regress in that one place.
  3. NOTHING IS HOVER-ONLY. A control revealed by `opacity-0 group-hover:opacity-100` cannot be
     reached by keyboard at all: it is invisible, and tabbing to something invisible is worse
     than it not existing. Each one must also reveal on focus.
  4. MOTION IS OPTIONAL. Already true here, and asserted so it stays true.

WHAT THIS DOES NOT CLAIM. It reads source, so it proves the mechanisms are wired, not that a
real tab order is sensible. Actually tabbing through the app is still worth doing by hand.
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
# COMMENTS OUT BEFORE ANYTHING IS JUDGED. Every rule this suite checks is documented at length
# beside the code that implements it, so a check reading the raw text finds the paragraph
# explaining the rule and reports it as the rule. That happened three separate times while these
# suites were being written — the blur ban matched the comment banning blur, and the focus-ring
# check matched its own note about :focus-visible. It is this project's most repeated defect in
# its own tests, and stripping first is the only reliable answer.
CSS = re.sub(r"/\*.*?\*/", "",
             io.open(os.path.join(SRC, "index.css"), encoding="utf-8").read(), flags=re.S)


def read(*parts):
    return io.open(os.path.join(SRC, *parts), encoding="utf-8").read()


def strip_comments(s):
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
    return re.sub(r"^\s*//.*$", "", s, flags=re.M)


print("1) THERE IS A VISIBLE KEYBOARD FOCUS RING")
# :focus-visible, not :focus — a plain :focus ring also fires on mouse clicks, which is why
# people delete focus rings in the first place. focus-visible is the browser deciding the user
# is actually navigating by keyboard.
chk("the stylesheet defines a focus-visible ring", ":focus-visible" in CSS,
    "without this, tabbing moves an invisible cursor and every other keyboard fix is moot")
# The SELECTOR is what says how broadly the ring applies, and the selector sits BEFORE the
# `:focus-visible` — counting commas in the text after it measured the declarations instead,
# and would have passed a ring applied to exactly one element.
# THE RULE THAT PAINTS THE RING, not merely the first one mentioning :focus-visible. A rule
# scoped `:not(:focus-visible)` exists precisely to stay OUT of the ring's way — matching it here
# reported "3 roles" and failed, describing the rule that suppresses itself on keyboard focus.
sel = next((m for m in re.finditer(r"([^{};]*:focus-visible[^{]*)\{([^}]*)\}", CSS)
            if ":not(:focus-visible)" not in m.group(1) and ".sheen" not in m.group(1)), None)
chk("a focus-visible rule was found", bool(sel))
selector, body = (sel.group(1).strip(), sel.group(2)) if sel else ("", "")
targets = [t for t in re.split(r"[,()]", selector.split(":focus-visible")[0]) if t.strip()]
print(f"     the ring covers: {selector.splitlines()[-1].strip()[:90]}")
chk(f"it is applied broadly, not to one component ({len(targets)} roles)", len(targets) >= 4,
    "a ring on one control is not a keyboard-navigable app")
chk("the ring uses a theme colour so it works in both themes", "var(--color-" in body, body[:120])
# A universal selector here is not the answer either: toggling any attribute while a rule
# matches `*` invalidates styles for the whole document, which was measured at 55ms on a
# pointer-down and removed from the Rows slider for exactly that reason.
chk("...and does not reach for a universal selector",
    not re.match(r"^\s*\*", selector), selector[:60])


print("\n2) THE DIALOG'S BEHAVIOUR IS ASKED OF A BROWSER, NOT OF THIS FILE")
# SEVEN CHECKS USED TO LIVE HERE and every one of them asked whether a word appeared in
# Modal.tsx: 'role="dialog"' in code, "Escape" in code, "focus()" in code, "activeElement" in
# code. That is the weakest possible form of this question, and this project has already shipped
# the exact failure it cannot see — both pickers contained correct Escape handling that had never
# run once, because the dialog took the key first in the capture phase. The word was there. The
# behaviour was not.
#
# They live in test_keyboard_access_for_real.py now, which opens a real dialog, presses a real
# Escape, and reads where focus actually went. What stays here is the question that genuinely is
# about the source: whether the fix is in ONE place rather than copied.
modal = read("components", "Modal.tsx")
code = strip_comments(modal)

# Fourteen files use this component, and a hand-rolled dialog somewhere else would miss all of
# the behaviour the browser suite checks — so "is it shared" is worth asking of the source.
count = sum(1 for r, _d, fs in os.walk(SRC) for f in fs
            if f.endswith(".tsx") and "<Modal" in io.open(os.path.join(r, f), encoding="utf-8").read())
print(f"     {count} files use the shared dialog")
chk("the shared dialog is genuinely shared", count >= 8, count)


print("\n3) NOTHING IS REACHABLE BY HOVER ALONE")
# A control that is opacity-0 until hovered cannot be reached by keyboard: it is invisible, and
# focusing something invisible is worse than it not being there. Each must reveal on focus too.
hover_only = []
for root, _dirs, files in os.walk(SRC):
    for fn in files:
        if not fn.endswith(".tsx"):
            continue
        path = os.path.join(root, fn)
        for i, line in enumerate(strip_comments(io.open(path, encoding="utf-8").read()).split("\n")):
            if "opacity-0" in line and "group-hover:opacity" in line:
                # Acceptable when the same element also reveals on keyboard focus.
                if not re.search(r"(group-focus-within:opacity|focus-visible:opacity|focus:opacity)", line):
                    hover_only.append(f"{os.path.relpath(path, SRC)}:{i+1}")
chk("every hover-revealed control also reveals on focus", not hover_only,
    f"{hover_only} — invisible to a keyboard user")


print("\n4) MOTION IS OPTIONAL — the rule is here, the EFFECT is measured next door")
# `"animation: none" in reduced` counts declarations. It cannot tell whether they reach anything,
# which is the only thing that matters to somebody who set the preference. The browser suite asks
# Chromium to honour prefers-reduced-motion and then reads every element's computed animation
# duration; this keeps only the cheap structural half — that the block exists and is not a token
# gesture — because a missing block is worth catching without starting a browser.
chk("the app honours prefers-reduced-motion", "prefers-reduced-motion" in CSS)
reduced = CSS[CSS.find("prefers-reduced-motion"):]
chk("...and the block is not a token gesture",
    "animation: none" in reduced and reduced.count("animation: none") >= 4,
    "a reduced-motion block that silences one animation is decoration")

print("\n5) THE THING YOU CLICK MOST IS A BUTTON")
# THE PRIMARY ACTION OF THE WHOLE APP WAS MOUSE-ONLY. Clicking a catalogue card adds or removes a
# model from the queue; clicking a finished queue card's badge row opens the generated result.
# Both were a bare <div onClick> with an inline cursor:pointer — no role, no tabIndex, no key
# handler. To the keyboard they did not exist, and to a screen reader they announced nothing. Only
# the nested heart and checkbox were focusable, so the tab order arrived at a card's decorations
# and skipped the card.
#
# 1,147 of them. And the focus ring was already built and simply had nothing to attach to, since
# index.css scopes it to real roles and [tabindex] rather than to *.
CARDS = (("components/ModelCard.tsx", "the catalogue card"),
         ("components/QueueCard.tsx", "the queue card's result row"))
for rel, what in CARDS:
    body = io.open(os.path.join(SRC, rel), encoding="utf-8").read()
    body = re.sub(r"^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", body, flags=re.S), flags=re.M)
    chk(f"{what} says it is a button", 'role="button"' in body or "role={canOpen ? 'button'" in body)
    chk("  ...is reachable by tab", "tabIndex={0}" in body or "tabIndex={canOpen ? 0" in body)
    chk("  ...and answers Enter and Space", "onKeyDown" in body
        and "'Enter'" in body and "' '" in body)
    # Space scrolls the page on a focused element. Without this the grid jumps a screen every
    # time somebody queues a model, which is worse than not having the shortcut.
    chk("  ...without Space scrolling the grid", "preventDefault()" in body)

print("\n6) A BUTTON THAT RENDERS ONLY A GLYPH STILL HAS A NAME")
# `title` IS TWO THINGS AT ONCE and that is the trap. On a control with visible text it is only a
# tooltip; on an icon-only button it is ALSO the accessible name — what a screen reader announces
# and what an automated test finds it by.
#
# Converting every browser tooltip to the app's own bubble changed the first and silently removed
# the second. Four schedule suites went red on a locator that could no longer match, and the
# calendar's "new run" button announced nothing at all. `data-tip` is a styling hook; nothing in
# the accessibility tree can see it.
#
# DELIBERATELY NARROW. My first version walked backwards from each data-tip to find its element and
# guessed at whether that element had text — it landed on the wrong tag whenever attributes wrapped
# across lines, and reported fifteen controls of which most were fine. A check that cries wolf gets
# switched off. This one only judges what it can read exactly: a <button> whose entire content is
# one or two characters, which is an icon by definition.
# NOT WORD CHARACTERS. "On" is two characters and is perfectly good text; an icon is one or
# two NON-word characters — the arrows, ticks, crosses and hearts this app uses as glyphs.
GLYPH_BUTTON = re.compile(r"<button\b([^>]*)>\s*([^<>\s\w]{1,2})\s*</button>", re.S)
unnamed = []
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if not fn.endswith(".tsx"):
            continue
        path = os.path.join(here, fn)
        body = re.sub(r"^\s*//.*$", "",
                      re.sub(r"/\*.*?\*/", "", io.open(path, encoding="utf-8").read(), flags=re.S),
                      flags=re.M)
        for m in GLYPH_BUTTON.finditer(body):
            attrs, glyph = m.group(1), m.group(2)
            if "aria-label" in attrs or "aria-labelledby" in attrs:
                continue
            if "{" in glyph:                      # a variable, not a glyph — cannot judge it
                continue
            unnamed.append(f"{os.path.relpath(path, SRC)}:"
                           f"{body.count(chr(10), 0, m.start()) + 1} '{glyph}'")

print(f"   {len(unnamed)} icon-only button(s) with no accessible name")
chk("every button that renders only a glyph has an accessible name", not unnamed,
    f"{unnamed} — a screen reader announces nothing, and a test locating by name cannot find it")

print("\nTHE FOCUS RING DOES NOT RESHAPE WHAT IT LANDS ON")
# `border-radius: inherit` IS THE TRAP, and it is trap-shaped: it reads as "keep the radius this
# element already has" and means "take the PARENT's". The focus rule is unlayered while
# Tailwind's utilities live in @layer utilities, so unlayered wins regardless of specificity and
# every focused control was handed its container's radius. Most buttons sit in plain flex boxes
# computing to 0, so tabbing to one turned its 8px corners SQUARE and the pill-shaped animation
# switch became a rectangle — on the app's primary accessibility affordance, on every control.
#
# Nothing else could have caught this: it is not a colour, so the contrast suite has no opinion,
# and the rule's own comment says the ring "follows border-radius on every element", which was
# true of the box-shadow and was being undone by the line beneath it.
#
# IT IS AN OUTLINE NOW, and this check used to REQUIRE box-shadow. The reason box-shadow was
# chosen — that outline drew a rectangle around rounded cards — expired: outline has followed
# border-radius since 2021, and box-shadow was costing three real defects (it replaced each
# element's own elevation, it was cropped by `.sheen { overflow: hidden }` on both card types,
# and it lost outright to a plain `input:focus` rule that is also a box-shadow, so no text field
# in the app ever showed the ring at all). A check that pins the IMPLEMENTATION rather than the
# property blocks its own fix; this one asks for a ring that follows the corners, by either means.
focus_rule = next((m for m in re.finditer(r"([^{};]*:focus-visible[^{]*)\{([^}]*)\}", CSS)
                   if ":not(:focus-visible)" not in m.group(1) and ".sheen" not in m.group(1)),
                  None)
chk("the focus ring rule was found", bool(focus_rule))
if focus_rule:
    body = focus_rule.group(2)
    paints = re.search(r"\boutline\s*:\s*(?!none)", body) or "box-shadow" in body
    chk("  it paints a ring that follows each element's own corners", bool(paints), body.strip())
    chk("  and it does not restate border-radius", "border-radius" not in body,
        "border-radius here takes the PARENT's value and squares off every rounded control; "
        "both outline and box-shadow already follow the element's own")


print("\nA CLASS THAT GENERATES NOTHING IS WORSE THAN NO CLASS")
# TAILWIND v4 CHANGED THE BARE-VARIABLE SYNTAX and the old spelling fails silently. `bg-[--x]`
# used to mean `background-color: var(--x)`; in v4 it emits `background-color: --x`, which is
# invalid at computed-value time, so the browser drops the declaration and the element renders
# with nothing applied. There is no error, no warning, and the class name still looks right in
# the source — which is why twelve of them shipped.
#
# The four `accent-[--color-accent]` were the visible ones: they are on real checkboxes, nothing
# else sets accent-color, so those boxes rendered in Windows default blue in a teal app. The
# seven `bg-[--color-input]` were masked because index.css already paints that background on
# inputs, and the one `ring-[--color-accent]` simply had no ring.
#
# The token form (`bg-input`, `accent-accent`) is what the design system generates anyway, so the
# fix is also the more consistent spelling. Checked against the SOURCE rather than the built CSS,
# because the built file is gitignored and a fresh checkout has no bundle to read.
dead_syntax = []
for _here, _dirs, _files in os.walk(SRC):
    for _fn in _files:
        if not _fn.endswith((".tsx", ".ts")):
            continue
        _body = strip_comments(io.open(os.path.join(_here, _fn), encoding="utf-8").read())
        for _m in re.finditer(r"(?<![\w-])[a-z-]+-\[--[a-z0-9-]+\]", _body):
            dead_syntax.append(f"{_fn}: {_m.group(0)}")
chk(f"no Tailwind v3 bare-variable classes ({len(dead_syntax)})", not dead_syntax,
    f"{sorted(set(dead_syntax))[:4]} — v4 emits an invalid value for these and the browser drops "
    f"the declaration; use the token utility (bg-input) or the v4 form (bg-(--color-input))")


print("\nTHE THINGS A SCREEN READER IS TOLD")
# THIS APP'S ENTIRE PURPOSE IS REPORTING WHAT A RUN IS DOING, over hours, and it announced none
# of it. One live region existed in the whole interface, on the offline banner. The run status
# sentence — the single most important line on the screen — changed on every poll in silence.
status_src = strip_comments(io.open(os.path.join(SRC, "components", "StatusBar.tsx"),
                           encoding="utf-8").read())
chk("the run status is a live region",
    'role="status"' in status_src and 'aria-live="polite"' in status_src,
    "the sentence that says what the run is doing changes on every poll and is never announced")
chk("  and re-reads the whole sentence, not the changed word",
    'aria-atomic="true"' in status_src,
    "without aria-atomic a screen reader may read only the fragment that changed, which on its "
    "own says nothing")

app_src = strip_comments(io.open(os.path.join(SRC, "App.tsx"), encoding="utf-8").read())
chk("the nav says which page is current", "aria-current" in app_src,
    "which tab is active was carried by colour alone")

# THE SWITCH ITSELF, not the two components that use it. Both header toggles were the same
# six pixels and the same three attributes written out twice; they share one Switch now, so
# the name and the state live in one place and this reads that place. A per-file check would
# have gone red on a dedup that made the thing it guards STRONGER - which is what happened.
switch_src = strip_comments(io.open(os.path.join(SRC, "components", "Switch.tsx"),
                            encoding="utf-8").read())
chk("the sliding switch has an accessible name",
    "aria-label" in switch_src,
    "its only child is an unlabelled knob, so it announced as an anonymous button")
chk("  and exposes whether it is on", "aria-pressed" in switch_src,
    "the state was visible only as a colour and a knob position")
# AND EVERY SWITCH IN THE APP GOES THROUGH IT. Sharing the component is what makes the two
# checks above cover both toggles rather than one; a third toggle hand-rolled beside them
# would inherit neither.
for _t in ("ThemeToggle.tsx", "AnimationsToggle.tsx"):
    _b = strip_comments(io.open(os.path.join(SRC, "components", _t), encoding="utf-8").read())
    chk(f"  {_t} uses the shared Switch", "<Switch" in _b,
        "it hand-rolls its own button again, so it carries none of the above")

# AND THE SELECTOR THAT COULD NEVER MATCH. index.css reveals every tooltip bubble on
# :focus-visible as well as :hover, and says in a comment that this is what makes the 39
# explanations readable without a mouse. :focus-visible only applies to something focusable, and
# the InfoTip was a plain span — so the rule was written, shipped, and did nothing at all.
tip_src = strip_comments(io.open(os.path.join(SRC, "components", "InfoTip.tsx"), encoding="utf-8").read())
chk("the info badge can be focused, so its bubble can be read without a mouse",
    "tabIndex" in tip_src,
    "index.css's :focus-visible rule for .info-tip cannot match a non-focusable element")
chk("  and its text is announced, not only drawn", "aria-label" in tip_src,
    "the bubble is CSS generated content, which is not reliably in the accessibility tree")


print("\nTHERE ARE SHORTCUTS, AND THEY KNOW WHEN TO KEEP OUT OF THE WAY")
# EVERY KEYDOWN LISTENER IN THIS APP BELONGED TO A DIALOG OR A PICKER — Escape, the Tab trap, the
# time wheel's arrows. Nothing at the app level. So reaching a search box that filters 1,147 models
# meant tabbing past everything in front of it: on the Dashboard, roughly thirty controls before
# the grid, every time.
#
# A shortcut layer is easy to add badly, and the three ways it goes wrong are checked here rather
# than described in a comment: swallowing a letter somebody is typing into a field, stealing a key
# the browser or the OS owns, and firing while a dialog has the keyboard.
sc = strip_comments(io.open(os.path.join(SRC, "hooks", "useShortcuts.ts"), encoding="utf-8").read())
chk("a shortcut layer exists", "addEventListener('keydown'" in sc)
chk("  it keeps out of text fields", "isContentEditable" in sc and "'input'" in sc,
    "a bare letter belongs to whatever field has focus")
chk("  it ignores keys the browser or the OS owns",
    "e.ctrlKey" in sc and "e.metaKey" in sc and "e.altKey" in sc,
    "Ctrl/Alt/Meta combinations are not ours to take")
chk("  and it does nothing while a dialog is open", 'role="dialog"' in sc,
    "an open dialog owns the keyboard; both pickers portal to <body>, so a containment check "
    "against any panel would not see them")

# AND NOTHING THAT SPENDS CREDITS IS ON A KEY. Starting, stopping or cancelling a run is exactly
# the kind of action that must stay a deliberate press of a visible button, not something a stray
# keystroke can do while somebody is reading the screen.
for _danger in ("run-automation", "cancel-automation", "onStart", "onStop", "onCancel"):
    chk("  no shortcut for " + _danger, _danger not in sc,
        "an action that spends real credits must not be reachable by a single keystroke")

sheet_src = strip_comments(io.open(os.path.join(SRC, "components", "ShortcutSheet.tsx"),
                                   encoding="utf-8").read())
app_src = strip_comments(io.open(os.path.join(SRC, "App.tsx"), encoding="utf-8").read())
chk("the shortcuts are discoverable",
    "Keyboard shortcuts" in sheet_src and "<ShortcutSheet" in app_src,
    "a shortcut nobody can find is not a feature — `?` should list what exists, and App has to "
    "actually render the sheet")
for _key in ("'/'", "'1'", "'2'", "'?'"):
    chk("  the sheet lists " + _key, _key in sheet_src,
        "the hook implements this key and the sheet does not mention it — a partial list is "
        "worse than none, because it teaches you to stop looking")


print("\nTHE PAGE HAS A SHAPE A SCREEN READER CAN NAVIGATE")
# A SCREEN READER'S TWO FASTEST WAYS AROUND A PAGE are its landmark list and its heading list.
# Both were empty: no <main>, no <h1>, nothing anywhere in the interface. Every visit meant
# tabbing in from the top of the document, through the whole header cluster, every time.
chk("there is a main landmark", "<main" in app_src,
    "without one there is nothing to skip to, and the content has no boundary")
chk("there is a top-level heading", "<h1" in app_src,
    "the heading list was empty, so there was no outline to jump through")


print("\nREDUCED MOTION REACHES EVERY ANIMATION, NOT THE REMEMBERED ONES")
# ELEVEN ANIMATIONS WERE WRITTEN AS INLINE UTILITIES — both pickers, the split button, the
# quick-groups popover, the environment panel, both modal layers, the page transition, the scan
# bar and the pulsing queue card — and the reduced-motion block named classes, so it covered none
# of them. Somebody who has asked their operating system to stop moving things still had every
# popover drop in and every card pulse.
#
# The check is for a UNIVERSAL rule rather than for a longer list of names, because a list is only
# ever as complete as the day it was written. That is the whole defect being fixed.
css = io.open(os.path.join(SRC, "index.css"), encoding="utf-8").read()
_rm = css[css.index("@media (prefers-reduced-motion: reduce)"):]
_rm = _rm[:_rm.index("\n}\n\n")] if "\n}\n\n" in _rm else _rm
chk("reduced motion applies to everything, not a list of classes",
    re.search(r"\*,\s*\*::before,\s*\*::after\s*\{[^}]*animation-duration", _rm) is not None,
    "inline [animation:...] utilities cannot be named, so they must be covered by a universal rule")
chk("  and infinite loops are stopped, not merely sped up",
    "animation-iteration-count: 1" in _rm,
    "a 0.01ms animation repeating forever is still work every frame")

_inline = re.findall(r"\[animation:(\w+)", strip_comments(
    "".join(io.open(os.path.join(_h, _f), encoding="utf-8").read()
            for _h, _d, _fs in os.walk(SRC) for _f in _fs if _f.endswith(".tsx"))))
print(f"   ({len(_inline)} inline animation utilities exist; the rule covers them by construction)")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
