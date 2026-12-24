"""A single failure is reported once, and a sidebar bubble stays inside the sidebar.

TWO THINGS THAT MADE PROBLEMS LOOK BIGGER THAN THEY WERE.

1. EVERY TERMINAL FAILURE WAS RECORDED TWICE, at the same second, with the same duration. The
   submit path records the failure and re-raises so the caller can diagnose it; the retry loop
   that catches it records it again. Both are reasonable on their own and neither knows about the
   other. Three real "Could not click Create" failures in one run therefore arrived as six, which
   is most of why that message keeps being reported as "a ton of errors".

   Coalesced on status, error AND duration together, in the dashboard rather than in either
   caller — so a third writer cannot reintroduce it. A model that genuinely fails twice the same
   way has a different duration and a different moment and still gets both entries.

2. THE SIDEBAR BUBBLES WERE PUSHED OUT OF THE SIDEBAR by the hover-placement helper. `--tip-x` is
   a nudge applied on top of a -50% centring transform, so it is only meaningful for a bubble
   whose CSS actually centres it — `.hover-tip`. The other three placements are pinned to an edge
   deliberately: `.info-tip` and `.legend-tip` are `right: 0` so they grow LEFTWARD, because the
   sidebar is 228px wide and clips horizontal overflow on both sides. Shifting those by half their
   own width, with nothing centring them, sent every sidebar explanation out through the left edge.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


print("1. ONE EVENT, ONE ENTRY")
import oa_dashboard as od                                                # noqa: E402

d = od.Dashboard.__new__(od.Dashboard)
d.results, d.log_entries, d.edit_results = {}, [], {}
d._print_status = lambda e: None
d._save_log = lambda *a, **k: None

d.update("M", "failed", error="Could not click Create button", duration=13.0)
d.update("M", "failed", error="Could not click Create button", duration=13.0)
chk("the identical re-record of one event is dropped", len(d.log_entries) == 1,
    "%d entries — the same failure reaches the card twice, and every count of it doubles"
    % len(d.log_entries))

# A REAL SECOND FAILURE IS NOT A DUPLICATE. Over-coalescing would hide a model failing twice,
# which is worse than showing it twice: the retry history is how a flaky model is recognised.
d.update("M", "failed", error="Could not click Create button", duration=21.4)
chk("  but a genuine second failure still records", len(d.log_entries) == 2,
    "a real repeat was swallowed — the attempt history is what shows a model failing repeatedly")

d.update("M", "running")
d.update("M", "failed", error="Could not click Create button", duration=13.0)
chk("  and the same error after a retry records again", len(d.log_entries) == 4,
    "a failure following a fresh attempt was treated as a duplicate of the earlier one")

# Only failures coalesce. A repeated 'running' is a real state change worth seeing.
before = len(d.log_entries)
d.update("N", "running")
d.update("N", "running")
chk("  and only failures are coalesced", len(d.log_entries) == before + 2,
    "a non-failure update was dropped; this guard is about double-recorded failures only")

print("2. THE SIDEBAR BUBBLES ARE LEFT WHERE THEIR CSS PUTS THEM")
placer = io.open(os.path.join(BASE, "frontend", "src", "utils", "tipPlacement.ts"),
                 encoding="utf-8").read()
code = re.sub(r"/\*.*?\*/", "", placer, flags=re.S)
code = re.sub(r"^\s*//.*$", "", code, flags=re.M)

chk("the horizontal nudge is restricted to the centred placement",
    "classList.contains('hover-tip')" in code,
    "--tip-x is being set on every trigger again. It is a nudge on top of a -50% centring "
    "transform, so on a right-pinned sidebar tip it shifts the bubble out through the left edge")

# THE NUDGE ITSELF MUST STILL EXIST, or the pill-bar fix is gone and bubbles run off the window.
chk("  and the nudge still happens for the ones that are centred",
    "--tip-x" in code and "innerWidth" in code,
    "the clamp is gone entirely — a pill near the edge of the window has its explanation cut off")

# And a stale value from an earlier hover must not linger on an edge-pinned trigger.
chk("  and a previously-set nudge is cleared from the others",
    "removeProperty('--tip-x')" in code,
    "an element that got --tip-x before this rule existed keeps it for the life of the page")

css = io.open(os.path.join(BASE, "frontend", "src", "index.css"), encoding="utf-8").read()
for cls, anchor in ((".info-tip::after", "right: 0"), (".legend-tip::after", "right: 0"),
                    (".card-error-tip::after", "left: 0")):
    m = re.search(re.escape(cls) + r"\s*\{([^}]*)\}", css)
    chk("  %s is still pinned (%s)" % (cls, anchor), bool(m) and anchor in m.group(1),
        "this placement is deliberate: the sidebar is 228px wide and clips on both sides, so "
        "these grow away from their edge rather than being centred")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
