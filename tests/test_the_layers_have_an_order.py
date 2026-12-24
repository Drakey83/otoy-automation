"""Stacking order is a named scale, and the app-level layers are on it.

FIFTEEN MAGIC NUMBERS AND THREE COLLISIONS, one of which actually mis-painted: a card hover
bubble was 2000 and a dialog was 1000, so a bubble could paint straight over an open dialog.
The scan bar across the bottom and the compact group menu were both 900 and are on screen at
the same time, so whichever mounted last won. Two pickers in the same dialog shared 1100.

The scale is roles rather than numbers - raised, sticky, float, chrome, menu, dialog, picker,
tooltip - with wide gaps so something can be slipped between two layers without renumbering
the rest. This suite holds three things: the roles keep climbing in the right order, the
app-level layers use them instead of literals, and the tooltip stays on top, since being above
everything it can be triggered from is the entire reason it is at the top.

THE LOW NUMBERS ARE LEFT ALONE ON PURPOSE. z-10 inside a card, z-1 on a pseudo-element - those
are local stacking within one component, where a literal is clearer than a token and cannot
collide with anything outside the component. Only layers that compete ACROSS components are
the scale's business.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "frontend", "src")
CSS = io.open(os.path.join(SRC, "index.css"), encoding="utf-8").read()
failures = []

print("1. THE ROLES CLIMB, IN ORDER")
ORDER = ["raised", "sticky", "float", "chrome", "menu", "dialog", "picker", "tooltip"]
vals = {}
for name in ORDER:
    m = re.search("--z-" + name + ":\\s*(\\d+)", CSS)
    if not m:
        failures.append("--z-" + name + " is gone; the scale is not a scale with a rung missing")
    else:
        vals[name] = int(m.group(1))
if len(vals) == len(ORDER):
    climbing = all(vals[a] < vals[b] for a, b in zip(ORDER, ORDER[1:]))
    print("   " + ", ".join(f"{k}={v}" for k, v in vals.items()))
    if not climbing:
        failures.append(
            "the layers no longer climb: " + str(vals) + ". A scale whose order does not match "
            "its meaning is fifteen magic numbers with nicer names")
    else:
        print("   every role sits above the one before it")

print("2. THE APP-LEVEL LAYERS USE THE SCALE, NOT A LITERAL")
# Only the layers that compete across components. A literal here is what caused all three
# collisions, and it is invisible until two of them are on screen together.
MUST_USE = {
    "Modal.tsx": "z-dialog",
    "ScanProgressBar.tsx": "z-chrome",
    "QuickGroupsCompact.tsx": "z-menu",
    "DateField.tsx": "z-picker",
    "TimeField.tsx": "z-picker",
}
for fn, token in sorted(MUST_USE.items()):
    body = io.open(os.path.join(SRC, "components", fn), encoding="utf-8").read()
    if ("var(--" + token + ")") in body:
        print("   " + fn + " -> " + token)
    else:
        failures.append(fn + " no longer uses " + token + " - it is back to a bare number, which "
                        "is what collided")

print("3. NO NEW HIGH LITERAL ANYWHERE")
# A literal in the app-level range is the thing that goes wrong: it silently outranks or ties
# a named layer and nothing says so until two of them are visible at once.
stray = []
for here, _dirs, files in os.walk(SRC):
    for fn in files:
        if not (fn.endswith(".tsx") or fn.endswith(".css")):
            continue
        body = re.sub("/[*].*?[*]/", "", io.open(os.path.join(here, fn), encoding="utf-8").read(), flags=re.S)
        for m in re.finditer("z-\\[(\\d+)\\]|z-index:\\s*(\\d+)", body):
            v = int(m.group(1) or m.group(2))
            if v >= 100:
                stray.append(fn + ": " + str(v))
if stray:
    failures.append(str(sorted(set(stray)))
                    + " - put it on the scale in index.css and say what it is above")
else:
    print("   no bare number at or above 100 outside the scale")

print("3b. NO TEST PINS ITSELF TO A STYLING CLASS")
# THIS IS THE COST OF THE SCALE, AND IT WAS PAID BEFORE IT WAS NOTICED. Five sites across two
# browser suites located the dialog overlay as `div.fixed.inset-0.z-[1000]` - by its z-index
# utility. Moving the stacking order onto named tokens renamed that class and every one of them
# started timing out after thirty seconds, which is a failure that reads like a broken app.
#
# The fix is not to keep the class stable. It is that a locator should hold something that
# exists in order to be held: the overlay carries data-dialog-overlay now. A test pinned to a
# styling class is a test that fails when the styling changes and passes when the behaviour
# breaks, which is the wrong way round.
pinned = []
for _f in sorted(x for x in os.listdir(os.path.join(BASE, "tests")) if x.endswith(".py")):
    if _f == os.path.basename(__file__):
        continue
    _b = io.open(os.path.join(BASE, "tests", _f), encoding="utf-8").read()
    for _m in re.finditer("[.]z-" + chr(92)*2 + "?[[]" + chr(92) + "d+", _b):
        pinned.append(_f)
if pinned:
    failures.append(
        str(sorted(set(pinned)))
        + " locate an element by its z-index class. Use a data- attribute, which exists in "
        + " order to be held; a locator pinned to styling fails when the look changes and "
        + " passes when the behaviour breaks")
else:
    print("   no suite locates anything by a z-index class")
print("4. THE TOOLTIP IS STILL ON TOP")
if vals and vals.get("tooltip", 0) <= max(v for k, v in vals.items() if k != "tooltip"):
    failures.append(
        "a hover bubble no longer outranks everything. It can be triggered from a control "
        "inside a dialog, so anything above it hides the explanation of the thing being hovered")
elif vals:
    print("   tooltip=" + str(vals["tooltip"]) + ", above every layer it can be triggered from")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: the stacking order is a scale, and the layers that compete are on it")
