"""Every animation that never stops can be stopped.

THE APP HAS TWO MOTION GATES and both match by CLASS NAME: one for the user's animations-off
toggle, one for a window that is minimised or covered. The running queue card's pulse was
written inline - [animation:pulse_2.2s_ease-in-out_infinite] - so it had no class name for
either gate to match. It pulsed with animations switched off, and it pulsed on a minimised
window, on up to eight cards at once, all night.

That is not a bug in a card. It is a hole in a MECHANISM: any continuous animation written
inline is invisible to both gates by construction, and nothing said so. This suite closes the
hole rather than the instance - a new infinite animation anywhere in the interface fails here
until it is named and listed.

The one-shot entrances are deliberately not covered. They must finish or an element is stranded
at its hidden opening frame, which is why both gates leave them alone and why this does too.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "frontend", "src")
CSS = io.open(os.path.join(SRC, "index.css"), encoding="utf-8").read()
failures = []


def uncommented(t):
    return re.sub("/[*].*?[*]/", "", t, flags=re.S)


print("1. NO CONTINUOUS ANIMATION IS WRITTEN INLINE")
# An inline arbitrary animation has no class, so neither gate can reach it. This is the exact
# shape of the defect and the cheapest thing to check.
inline = []
for here, _dirs, files in os.walk(SRC):
    for fn in files:
        if not fn.endswith(".tsx"):
            continue
        body = uncommented(io.open(os.path.join(here, fn), encoding="utf-8").read())
        for m in re.finditer(r"\[animation:[^\]]*infinite[^\]]*\]", body):
            inline.append(fn + ": " + m.group(0)[:44])
if inline:
    failures.append(
        str(sorted(set(inline))) + " - give it a class in index.css and add that class to both "
        "gates, or it runs on a minimised window for the length of a run")
else:
    print("   none")

print("2. EVERY NAMED CONTINUOUS ANIMATION IS IN BOTH GATES")
# The gates are two lists and they must agree. A class in one and not the other is the harder
# version of the same bug: it looks handled, and it is handled in one of the two situations.
no_anim = re.search(r"\n((?::root\[data-no-anim[^\n]*,\n)+[^\n]*)\s*{\s*animation: none", CSS)
hidden = re.search(r"\n((?::root\[data-window-hidden[^\n]*,\n)+[^\n]*)\s*{\s*animation-play-state", CSS)
if not no_anim or not hidden:
    failures.append("one of the two motion gates is gone or has changed shape - "
                    + ("no-anim missing " if not no_anim else "")
                    + ("window-hidden missing" if not hidden else ""))
else:
    def classes(block):
        return set(re.findall(r"\.([a-z][a-z0-9-]*)", block))
    a, b = classes(no_anim.group(1)), classes(hidden.group(1))
    print("   animations-off covers: " + ", ".join(sorted(a)))
    only_a, only_b = sorted(a - b), sorted(b - a)
    if only_a or only_b:
        failures.append(
            "the two gates disagree. Only in animations-off: " + str(only_a)
            + "; only in window-hidden: " + str(only_b)
            + ". A class in one list and not the other is handled in one situation and not "
            "the other, which reads as handled")
    else:
        print("   and the window-hidden gate covers exactly the same set")

print("3. THE ONE THAT STARTED IT")
# Named explicitly, because it is the most-seen animation in the app: up to eight cards pulse
# at once for the whole of a run.
qc = uncommented(io.open(os.path.join(SRC, "components", "QueueCard.tsx"), encoding="utf-8").read())
if "card-pulse" not in qc:
    failures.append("the running card no longer uses card-pulse, so neither gate can stop it")
# THE RULE, not the substring. ".card-pulse" in CSS was still true after the rule was renamed
# to .card-pulse-unused - the card would have had no pulse at all and this stayed green.
elif not re.search(r"\.card-pulse\s*{", CSS):
    failures.append("card-pulse is used but not defined - the running card has no pulse at all")
else:
    print("   the running card pulses through a named class")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: nothing animates forever where the gates cannot reach it")
