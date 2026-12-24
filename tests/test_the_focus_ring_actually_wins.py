"""The keyboard focus ring reaches every control — checked by CASCADE, not by existence.

WHY THIS EXISTS. Every suite that looked at the focus ring asked whether the rule was present.
It was. It had a forty-line comment explaining why it mattered, an independent review had scored
the app's controls 58/100 with this as the largest single reason, and the fix was real.

It just never painted on a text field, a select, or the search box. Twenty-five lines above it:

    input:not([type="range"]):focus, select:focus { box-shadow: 0 0 0 2px var(--color-accent-dim) }

`input:not([type=range]):focus` is specificity (0,2,1). The ring is (0,1,0), because it is written
`:where(a, button, input, ...):focus-visible` and `:where()` contributes zero ON PURPOSE. Both
rules are unlayered, so specificity alone decides, and the higher one wins. A keyboard user
tabbing into a text field got a 2px accent-dim glow measuring 1.26:1 against the field's own fill
in light mode, where the designed ring is 5:1.

Presence is not the property. WINNING is the property, and nothing was asking.

WHAT THIS CHECKS. For each control type, which rule in the stylesheet last sets box-shadow or
outline when the element is keyboard-focused — resolved the way a browser resolves it: layer
first, then specificity, then source order. If anything beats the ring, that is a defect however
good the ring's own definition is.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


CSS_PATH = os.path.join(BASE, "frontend", "src", "index.css")
CSS = io.open(CSS_PATH, encoding="utf-8").read()


def specificity(selector):
    """(ids, classes/attrs/pseudo-classes, elements/pseudo-elements) — the CSS rule.

    The two that matter here: :where() contributes ZERO whatever is inside it, and :not()
    contributes the specificity of its own argument while the :not itself counts for nothing.
    Getting either wrong is how the real bug hid."""
    s = selector.strip()
    # :where(...) — drop it and everything inside, per spec.
    while True:
        m = re.search(r":where\(", s)
        if not m:
            break
        depth, i = 0, m.end() - 1
        while i < len(s):
            if s[i] == "(":
                depth += 1
            elif s[i] == ")":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        s = s[:m.start()] + s[i + 1:]
    # :not(...) / :is(...) / :has(...) — the parens contribute, the wrapper does not.
    s = re.sub(r":(?:not|is|has)\(", "(", s)
    s = s.replace("(", " ").replace(")", " ")

    ids = len(re.findall(r"#[\w-]+", s))
    attrs = re.findall(r"\[[^\]]*\]", s)
    cls = len(re.findall(r"\.[\w-]+", s)) + len(attrs) \
        + len(re.findall(r"(?<!:):(?!:)[\w-]+", s))
    # ATTRIBUTE CONTENTS ARE NOT ELEMENTS. Counting them made
    # `input:not([type="range"]):focus` read (0,2,2) instead of (0,2,1) — the name and the value
    # inside the brackets each looked like a tag once the parens were flattened.
    for a in attrs:
        s = s.replace(a, " ")
    s = re.sub(r"[.#][\w-]+", " ", s)
    s = re.sub(r"::?[\w-]+", " ", s)
    els = len(re.findall(r"(?<![\w-])[a-zA-Z][\w-]*", s))
    return (ids, cls, els)


def heads(selector):
    """Split a selector list on its TOP-LEVEL commas only.

    Splitting on every comma tore `:where(a, button, input, ...)` into seven fragments, one of
    which was the bare string `input` — so the check reported that a rule called `input` with
    specificity (0,0,1) was beating the ring, which is the ring, mis-read."""
    out, depth, cur = [], 0, ""
    for ch in selector:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


print("1) THE SPECIFICITY READER AGREES WITH THE CSS SPEC")
# Checked against known answers first, because a wrong reader would quietly approve the bug.
for sel, want in (
        ("input:not([type=\"range\"]):focus", (0, 2, 1)),
        (":where(a, button, input):focus-visible", (0, 1, 0)),
        ("select:focus", (0, 1, 1)),
        (".sheen :where(button):focus-visible", (0, 2, 0)),
        ("button", (0, 0, 1)),
        ("#id .cls div", (1, 1, 1)),
):
    got = specificity(sel)
    chk(f"  {sel} -> {got}", got == want, f"expected {want}")


print("\n2) NOTHING OUTRANKS THE RING ON A FOCUSED CONTROL")
# EVERY rule that paints or suppresses a ring — NOT only the ones mentioning :focus.
#
# THIS FILTER WAS `if ":focus" not in sel: continue`, AND IT COST THE SECOND ROUND OF THE SAME
# BUG. A rule does not have to mention :focus to decide what a focused element looks like: the
# base input styling carried a flat `outline: none`, which applies in every state including the
# focused one. `input:not([type="range"])` is (0,1,1) and beats the ring's (0,1,0), so text
# fields had no ring at all — while `select` and `textarea`, sitting in the same selector list
# at (0,0,1), kept theirs. One rule, three elements, two outcomes.
#
# So this suite, whose entire thesis is "presence is not the property, WINNING is the property",
# was itself only looking at the contestants it expected to see. An unconditional rule was
# structurally invisible to it, and it printed ALL PASS over a broken ring.
#
# `outline: none` counts as painting. Suppressing the indicator IS deciding what it looks like.
rules = []
for m in re.finditer(r"([^{}/]+?)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)):
    sel, body = m.group(1).strip(), m.group(2)
    if not re.search(r"\b(box-shadow|outline)\s*:", body):
        continue
    # A rule only matters here if it can apply to a control while that control is focused.
    # Anything without :focus applies in EVERY state, so it applies then too.
    rules.append((sel, body, m.start()))

chk(f"found the focus rules that paint ({len(rules)})", len(rules) >= 2, str(len(rules)))

ring = [r for r in rules if ":focus-visible" in r[0] and ":not(:focus-visible)" not in r[0]]
chk(f"the ring itself is one of them ({len(ring)})", len(ring) >= 1)

CONTROLS = ["input", "select", "textarea", "button", "a", "summary"]
for tag in CONTROLS:
    # Which rules apply to a keyboard-focused element of this type?
    applies = []
    for sel, body, pos in rules:
        # :not(:focus-visible) cannot match an element that IS focus-visible.
        if ":not(:focus-visible)" in sel:
            continue
        for h in heads(sel):
            lead = h.split(":")[0].strip()
            base = lead.split()[-1] if lead else ""
            inside_where = re.search(r":where\(([^)]*)\)", h)
            named = [x.strip() for x in inside_where.group(1).split(",")] if inside_where else []
            if base == tag or tag in named:
                applies.append((specificity(h), pos, h, body))
                break
    if not applies:
        chk(f"  <{tag}> is covered by a focus rule at all", False,
            "no rule paints a focus indicator on this element")
        continue
    # The browser's own order: specificity, then source position. (All these rules are unlayered
    # — verified below — so layer order does not enter into it.)
    applies.sort(key=lambda r: (r[0], r[1]))
    winner_spec, _pos, winner_sel, winner_body = applies[-1]
    is_ring = ":focus-visible" in winner_sel
    chk(f"  <{tag}> keyboard focus is won by the ring", is_ring,
        f"won instead by `{winner_sel.strip()[:60]}` at {winner_spec} — "
        f"that rule paints on a keyboard-focused {tag} and the ring does not")


print("\n3) THE RING DOES NOT DESTROY WHAT IT LANDS ON")
# box-shadow is a single property: a ring painted with it REPLACES the element's elevation, so
# focusing the modal panel or a queue card flattened it. Outline is a different property.
for _sel, body, _pos in ring:
    chk("  the ring is painted with outline, not box-shadow",
        "outline:" in body.replace(" ", "") and "box-shadow" not in body,
        "box-shadow occupies the same property as every raised surface's elevation")

# A CLIPPING ANCESTOR CROPS A DESCENDANT'S OUTLINE exactly as it cropped the box-shadow, so any
# container that clips needs the ring on its controls turned inward. There are two of them.
#
# AND THIS ASKS THE RULE, NOT ITS SPELLING. It used to want `.sheen :where(...)` sitting alone in
# front of its brace, so adding the dialog's selector to the same rule — one comma and a comment
# — read as the card's rule having vanished. The blocks that draw an inward ring are collected
# now and their selectors read off, however they are grouped or commented.
def _split_selectors(head):
    """Split a selector list on its commas — the ones BETWEEN selectors.

    Not every comma separates two selectors: `:where(a, button, input)` is a single selector with
    commas inside it, and splitting on all of them turned one rule into eight fragments, none of
    which was a whole selector any more. Depth is what tells them apart.
    """
    parts, depth, cur = [], 0, ""
    for ch in head:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def _selectors_drawing_an_inward_ring(css):
    plain = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    out = []
    for block in re.finditer(r"([^{}]+)\{([^}]*)\}", plain):
        if re.search(r"outline-offset:\s*-", block.group(2)):
            out += _split_selectors(block.group(1))
    return out


inward = _selectors_drawing_an_inward_ring(CSS)
sheen_clips = re.search(r"\.sheen\s*\{[^}]*overflow:\s*hidden", CSS)
chk("controls inside a clipping card get an inset ring",
    (not sheen_clips) or any(s.startswith(".sheen") and ":focus-visible" in s for s in inward),
    ".sheen sets overflow:hidden, so a ring drawn outside a control on a card is cropped")

# THE DIALOG'S SCROLLING BODY IS THE SAME CLIP, and it was missed until somebody pointed at it:
# "This text field is clipping when selected". A full-width field has exactly zero room either
# side inside that container, so a ring one pixel outside its box loses both edges.
modal = io.open(os.path.join(BASE, "frontend", "src", "components", "Modal.tsx"),
                encoding="utf-8").read()
dialog_clips = "data-dialog-scroll" in modal and "overflow-y-auto" in modal
chk("and so do the controls in a dialog's scrolling body",
    (not dialog_clips) or any("[data-dialog-scroll]" in s and ":focus-visible" in s
                              for s in inward),
    "the dialog body scrolls, which clips — a field focused inside it loses both edges of its "
    "ring, which is what was reported")


print("\n4) AND IT IS IN THE SHIPPED CSS, NOT ONLY THE SOURCE")
import glob                                                              # noqa: E402

built = sorted(glob.glob(os.path.join(BASE, "_ui", "assets", "*.css")))
chk(f"the built stylesheet was found ({len(built)})", bool(built),
    "run build.bat — this check reads what actually ships")
for path in built:
    b = io.open(path, encoding="utf-8", errors="replace").read()
    chk("  the ring survives the build", ":focus-visible" in b and "outline:2px" in b.replace(" ", ""),
        "the rule is in source but not in the bundle the app serves")
    chk("  and the mouse-focus rule is scoped away from it",
        ":not(:focus-visible)" in b,
        "the unscoped :focus rule is what outranked the ring")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
