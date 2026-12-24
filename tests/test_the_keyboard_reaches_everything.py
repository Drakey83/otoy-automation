"""What is under a dialog is out of service, and a grid of days is not a queue of buttons.

Three keyboard defects that no focus trap could catch, because none of them goes through focus.

  1. `inert` and `aria-disabled` appeared ZERO times in the whole interface. The Tab trap in
     Modal stops the key walking out of an open dialog, which is most of the problem - but the
     page underneath stayed in the accessibility tree and stayed clickable. A screen reader could
     browse the covered page freely.

  2. The date picker's day grid was 42 buttons, every one a tab stop, with no arrow keys.
     Reaching the 28th meant twenty-eight presses of Tab, and Tab was also the only way out, so
     opening the picker by accident meant walking the whole month to leave it.

  3. Twenty-five focusable elements carried `role="note"`. The tab stop is deliberate and
     load-bearing - the tooltip is revealed on :focus-visible, which only applies to something
     focusable - but `note` is a document-structure role, and nobody expects Tab to stop on
     prose. They are glyphs standing in for sentences, which is what role="img" says.

Each is one attribute or one handler away from being gone again, and none of them is visible on
screen, which is exactly the kind of thing that gets removed by accident.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "frontend", "src")
failures = []


def strip(t):
    t = re.sub(r"/[*].*?[*]/", "", t, flags=re.S)
    return re.sub("^[ \\t]*//.*$", "", t, flags=re.M)


print("1. A DIALOG PUTS THE PAGE BEHIND IT OUT OF SERVICE")
modal = strip(io.open(os.path.join(SRC, "components", "Modal.tsx"), encoding="utf-8").read())
# BOTH HALVES. Asking whether ".inert" appears anywhere passed with the SET deleted, because
# the cleanup still cleared it - a dialog that never blocks the page and dutifully unblocks
# it afterwards. Set and clear are checked separately.
if "inert = true" not in modal or "inert = false" not in modal:
    failures.append(
        "Modal no longer marks the page inert. The Tab trap is not a substitute: it does not "
        "remove the covered page from the accessibility tree and it does not stop a pointer "
        "reaching a control nobody can see"
    )
else:
    print("   #root is inert while a dialog is open")

# COUNTED, NOT A BOOLEAN. Two dialogs open at once - the schedule form opens its delete
# confirmation over itself - and a boolean would have the inner one restore the page while the
# outer one is still up.
# SAME TRAP ONE LINE DOWN: a pattern matching either sign passed when the increment was
# removed, because the decrement still matched. Each direction is its own check.
if "openDialogs += 1" not in modal or "openDialogs -= 1" not in modal:
    failures.append(
        "the open-dialog count is gone. With a plain boolean, closing a dialog opened on top of "
        "another restores the page while the first one is still covering it"
    )
else:
    print("   and the dialogs are counted, so a nested one cannot restore it early")

print("2. THE DAY GRID IS A GRID")
date_field = strip(io.open(os.path.join(SRC, "components", "DateField.tsx"), encoding="utf-8").read())
for needle, what in (
    ('role="grid"', "the container no longer announces itself as a grid"),
    ('role="gridcell"', "the days are not cells"),
    ("ArrowLeft", "arrow keys no longer move within the month"),
    ("tabIndex={key ===", "the roving tabindex is gone - every day is a tab stop again"),
):
    if needle in date_field:
        print(f"   {needle}")
    else:
        failures.append(f"{needle} missing - {what}")

# THE STOP MUST LAND SOMEWHERE SENSIBLE. A roving tabindex where nothing matches gives a grid
# with NO tab stop at all, which is worse than 42 of them: the picker becomes unreachable.
if "selectedKey ?? todayKey" not in date_field:
    failures.append(
        "the roving stop no longer falls back to today. If nothing matches, the grid has no tab "
        "stop at all and the picker cannot be reached from the keyboard"
    )
else:
    print("   and the stop falls back to the selected day, then today")

print("3. NOTHING FOCUSABLE CLAIMS TO BE PROSE")
notes = []
for here, _dirs, files in os.walk(SRC):
    for fn in files:
        if not fn.endswith(".tsx"):
            continue
        t = strip(io.open(os.path.join(here, fn), encoding="utf-8").read())
        _bs, Q = chr(92), chr(34)
        _pat = ("tabIndex=" + _bs + "{0" + _bs + "}[^>]*?role=" + Q + "note" + Q
                + "|role=" + Q + "note" + Q + "[^>]*?tabIndex=" + _bs + "{0" + _bs + "}")
        for _m in re.finditer(_pat, t, re.S):
            notes.append(fn)
if notes:
    failures.append(
        f"{sorted(set(notes))} put a tab stop on a note role. It is a "
        "document-structure role; a focusable glyph standing in for a sentence is an img "
        "role with an aria-label"
    )
else:
    print("   no focusable role=note anywhere")

# AND THE TAB STOPS THEMSELVES STAY. Removing them is the obvious way to make the check above
# pass and it would take the tooltips with it - :focus-visible needs something focusable.
tips = io.open(os.path.join(SRC, "components", "InfoTip.tsx"), encoding="utf-8").read()
if "tabIndex={0}" not in tips:
    failures.append(
        "InfoTip is no longer focusable, so the CSS that reveals its bubble on :focus-visible "
        "can never fire and 39 explanations are mouse-only again"
    )
else:
    print("   and the info tips are still reachable without a mouse")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("ALL PASS: dialogs, the day grid and the tooltips all answer to a keyboard")
