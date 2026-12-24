"""The words on screen are the owner's words, and one thing has one name.

The person who runs this app is technically minded and is NOT a programmer. That is not a
footnote about tone — it decides whether a sentence on screen is useful or useless. "Server
unreachable — restart server.py if this persists" named a file they do not run and would not
know where to find, and asked for an action that is not the one that fixes it. The only person
who could act on that sentence is the person who wrote it.

TWO RULES, both of which had already been broken:

  1. NOTHING ON SCREEN NAMES A FILE, SCRIPT, PROCESS OR FLAG. The interface talks about those
     constantly and correctly in its comments; what it must never do is put one in front of the
     reader. The scan therefore strips comments and skips code, and looks only at what renders.

  2. ONE STATE HAS ONE NAME. The two-stage result — submitted, then verified against the site's
     own history — was called three different things on three surfaces you look at at the same
     time: "Confirmed 2/2" in the status key, "Confirmed" in the metrics row, and "Success (2 of
     2)" on the cards. Each was defensible alone. Together they make the reader work out that
     all three are the same thing, every time they look.

     The cards were also the least accurate: BOTH stages said "Success", differing only by a
     number, so a job the site had not confirmed yet still read as a success at a glance — which
     is exactly the distinction the two stages exist to draw.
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


def read(*p):
    return io.open(os.path.join(SRC, *p), encoding="utf-8").read()


print("1) NOTHING ON SCREEN NAMES A FILE, A SCRIPT OR A PROCESS")
# Deliberately narrow so it stays true rather than becoming noise: real filenames with real
# extensions, plus the two ways a developer accidentally writes "the local server".
JARGON = re.compile(r"\b[\w-]+\.(?:py|bat|vbs|flag|exe)\b|\blocalhost\b|\b127\.0\.0\.1\b")
leaks = []
for root, _dirs, files in os.walk(SRC):
    for fn in files:
        if not fn.endswith((".tsx", ".ts")):
            continue
        path = os.path.join(root, fn)
        text = io.open(path, encoding="utf-8").read()
        # Comments out first: this codebase discusses server.py, the running flag and the JSON
        # files at length and should keep doing so. The rule is about what RENDERS.
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
        for i, line in enumerate(text.split("\n")):
            if re.match(r"\s*(?:import|export|from)\b", line):
                continue
            m = JARGON.search(line)
            # Four or more words: a sentence, not `res.json()` or a fetch path.
            if m and len(re.findall(r"[A-Za-z]{2,}", line)) >= 4 and ".json()" not in line:
                leaks.append(f"{os.path.relpath(path, SRC)}:{i + 1}  {line.strip()[:80]}")
chk("no file or process name reaches the screen", not leaks,
    f"{leaks} — the reader does not run these and cannot act on them")


print("\n2) THE TWO-STAGE RESULT HAS ONE NAME EVERYWHERE")
card, legend, metrics = read("components", "QueueCard.tsx"), \
    read("components", "StatusLegend.tsx"), read("components", "MetricsRow.tsx")

label_fn = card[card.index("function statusLabel"):card.index("function QueueCardBase")]
chk("the card calls the confirmed state 'Confirmed'", "Confirmed (2 of 2)" in label_fn,
    "the key and the metrics row both say Confirmed; the card said Success")
chk("...and the half-done state 'Started', not 'Success'",
    "Started (1 of 2)" in label_fn and "Success (1 of 2)" not in label_fn,
    "a job the site has not confirmed must not read as a success")
chk("the status key agrees", "Confirmed" in legend and "Started" in legend)
chk("the metrics row agrees",
    'label="Confirmed"' in metrics and 'label="Started"' in metrics)

# The specific regression this guards: the word "Success" coming back as the name of a stage.
# It is fine elsewhere (a run summary, a tooltip sentence) — it is the STAGE LABELS that must
# not use it, because that is where it competes with Confirmed.
#
# Comments stripped, for the fourth time in these suites. QueueCard's own notes quote the old
# wording while explaining why it changed — which is exactly what a comment should do, and
# exactly what a check reading raw text mistakes for the thing it forbids.
def code_only(s):
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
    return re.sub(r"^\s*//.*$", "", s, flags=re.M)


stage_success = re.findall(r"Success \(\d of 2\)", code_only(card + legend + metrics))
chk("no surface labels a stage 'Success (n of 2)'", not stage_success, stage_success)


print("\n3) THERE IS ONE TOOLTIP BUBBLE, NOT FOUR COPIES OF ONE")
# The rule that matters is NOT how many class names exist — four placements is a reasonable
# number of placements, and the names read well at the call site. What matters is whether the
# BUBBLE is defined once.
#
# It was defined four times: .info-tip, .hover-tip, .legend-tip and .card-error-tip each carried
# their own ground, border, radius, padding, type, line-height, colour, shadow, entrance travel
# and timing — identical in all of it. .legend-tip and .info-tip differed by two pixels of gap
# and nothing else. Four copies is four places to update and three to forget, and the visible
# symptom is bubbles that are almost but not quite the same as each other. One of them had
# already drifted: the reduced-motion rule named two of the four, so the other two kept their
# travel with motion turned off.
#
# So: one `content: attr(data-tip)` in the stylesheet. That single declaration IS the bubble —
# a second one means somebody started a fifth copy rather than adding a placement.
css = io.open(os.path.join(SRC, "index.css"), encoding="utf-8").read()
bubbles = css.count("content: attr(data-tip)")
print(f"     bubble definitions in the stylesheet: {bubbles}")
chk("the tooltip bubble is defined exactly once", bubbles == 1,
    f"{bubbles} — a placement is three lines of overrides, not a copied block")

# And the placements themselves, which are allowed to exist but must stay thin: a placement may
# only set where it sits and how wide it is. Anything setting the bubble's PAINT is a copy
# starting to grow back.
PAINT = ("background:", "border-radius:", "box-shadow:", "font-weight:", "line-height:",
         "padding:", "color:")
fat = []
for m in re.finditer(r"^\.([a-z-]+-tip[a-z-]*)::after\s*\{([^}]*)\}", css, flags=re.M):
    for prop in PAINT:
        if prop in m.group(2):
            fat.append(f"{m.group(1)} sets {prop}")
chk("every placement only positions, never repaints", not fat, fat)

# The reduced-motion rule must cover all of them, which is the drift that had already happened.
reduced = css[css.find("prefers-reduced-motion"):]
for name in ("info-tip", "hover-tip", "legend-tip", "card-error-tip"):
    chk(f"  reduced motion covers .{name}", name in reduced)

components = sorted(f[:-4] for f in os.listdir(os.path.join(SRC, "components"))
                    if f.endswith("Tip.tsx"))
print(f"     portal components (a separate, deliberate mechanism): {components}")
# These are NOT duplicates of the CSS one — they render through a portal specifically to escape
# a card's overflow, which a ::after bubble cannot do. Ratcheted so the count does not creep.
chk("no more than three portal tooltip components", len(components) <= 3, components)

print("\n4) ONE KIND OF HOVER BUBBLE, NOT TWO")
# TWO COMPLETELY DIFFERENT BUBBLES WERE ON SCREEN AT ONCE, and it was noticed straight away:
# "why do some of the speech bubbles look like this, and others look like this?" — with two
# screenshots. One is the app's own: styled, instant, themed. The other is the one the operating
# system draws for a `title` attribute: about a second of delay, its own font, its own colours in
# both themes, and it never appears at all for someone using the keyboard.
#
# It is not a small difference. Half the controls explaining themselves in a different visual
# language reads as two applications sharing a window.
#
# `title` IS STILL ALLOWED ON A HANDFUL OF THINGS, and the list is named rather than inferred: an
# <a> or a link-like control where the browser's own affordance is expected, and any element that
# ALSO carries the app's bubble (a native tooltip is then the accessible-name fallback, not a
# competing bubble). Everything else that explains itself has to do it in the app's voice.
# WHERE A CSS BUBBLE CANNOT GO, AND WHY THAT IS A LIST OF ONE FILE RATHER THAN A SHRUG.
#
# The app's bubble is a ::after on the trigger. A queue card is overflow-hidden and sits inside a
# grid that is overflow-y-scroll, so a ::after hung off anything in there is clipped by both — it
# does not appear at all, which is indistinguishable from having forgotten it. That is not a
# theory: it is why BadgeTip, CardErrorTip and TruncationTip exist, all three rendering to <body>.
#
# So inside that card the browser's own tooltip is the honest fallback for a control that does not
# warrant a portal, and the check below says so by name. The file is required to actually USE the
# portal components, so this cannot become a way to opt out of explaining anything.
CSS_BUBBLE_CANNOT_REACH = {"QueueCard.tsx"}

tsx = []
for here, _dirs, filenames in os.walk(SRC):
    for fn in filenames:
        if fn.endswith(".tsx"):
            tsx.append(os.path.join(here, fn))

native = []
for path in tsx:
    body = re.sub(r"^\s*//.*$", "",
                  re.sub(r"/\*.*?\*/", "", io.open(path, encoding="utf-8").read(), flags=re.S),
                  flags=re.M)
    for m in re.finditer(r'\btitle=(?:"([^"]*)"|\{`([^`]*)`\}|\{([^}]*)\})', body):
        line_no = body.count("\n", 0, m.start()) + 1
        # The element this sits on, roughly: the enclosing tag's text.
        start = body.rfind("<", 0, m.start())
        chunk = body[start:body.find(">", m.start()) + 1]
        # A React component prop named `title` is not an HTML tooltip. <Modal title="…"> and
        # <AppHead title="…"> are the page's heading, not a hover bubble.
        if re.match(r"<[A-Z]", chunk):
            continue
        if "hover-tip" in chunk or "data-tip" in chunk:
            continue                       # carries the app's bubble too; this is the fallback
        if os.path.basename(path) in CSS_BUBBLE_CANNOT_REACH:
            continue
        native.append(f"{os.path.relpath(path, SRC)}:{line_no}")

print(f"   {len(native)} element(s) still explain themselves in the browser's voice")
qcard = io.open(os.path.join(SRC, "components", "QueueCard.tsx"), encoding="utf-8").read()
chk("...and the one exempt file uses the portal bubbles rather than opting out",
    all(t in qcard for t in ("BadgeTip", "CardErrorTip")),
    "the exemption is for controls a portal would be overkill on, not for the card's explanations")

chk("no control relies on the browser's own tooltip", not native,
    f"{native} — use .hover-tip + data-tip, or BadgeTip inside a card where a CSS bubble is "
    f"clipped by the grid's scroll box")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
