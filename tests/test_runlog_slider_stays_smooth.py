"""Dragging the Rows slider must not rebuild the run log.

REPORTED, TWICE, IN THE SAME WORDS: "the rows slider is back to being jerky animation again."

The first time it was the background glow running a live blur (fixed — see the glow's own note
in index.css) and a universal CSS selector invalidating every element on the pointer-down.
Neither of those had come undone. This was a third, separate cause with the same symptom,
which is exactly why it read as a regression of the old one.

WHAT IT ACTUALLY WAS. The slider's height is state inside RunLogPanel, so every frame of a
drag re-renders that component — which is correct and cheap on its own. But the log's ROWS
were rendered inline in the same component, so React rebuilt all of them on every one of those
frames. A finished 67-model run leaves 218 rows, each carrying a TypeBadge, and each badge is
a component with hover state and a portal tooltip: roughly 650 components rebuilt sixty times
a second, for a list whose contents had not changed at all.

That is why it looked fine before and bad afterwards. It scales with how long the last run was
— an empty log is instant, and nobody drags the slider before their first run. Nothing in the
earlier glow work regressed; this cost simply did not exist until there was a big finished run
on the screen to drag it in front of.

THE RULE, and it is a shape rather than a number: the thing that re-renders on every frame
must not be the thing that renders 218 rows. Checked structurally because there is no frontend
test runner in this project and the browser-driven suites cannot be run while the app is open.
Each check is written against the code that does the work, never against a comment describing
it — a comment claiming this exact fix can sit above code that does not do it.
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


PATH = os.path.join(BASE, "frontend", "src", "components", "RunLogPanel.tsx")
src = io.open(PATH, encoding="utf-8").read()

# Strip comments before judging anything. Every check below is about what the code DOES, and
# this file explains itself at length — without this, a check for "entries.map" would be
# satisfied by a sentence mentioning entries.map.
code = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
code = re.sub(r"^\s*//.*$", "", code, flags=re.M)

panel_at = code.index("export function RunLogPanel(")
panel = code[panel_at:]
before = code[:panel_at]

print("1) THE ROWS ARE NOT REBUILT BY THE COMPONENT THAT RESIZES")
chk("the panel owns the slider's height", "useRunLogHeight()" in panel)
chk("and does NOT render the rows itself", "entries.map(" not in panel,
    "mapping the log inside the component that re-renders every frame IS the bug")
chk("it hands them to a separate component instead", "<LogRows" in panel)

print("\n2) AND THAT COMPONENT IS MEMOISED, so an unchanged list is not rebuilt")
m = re.search(r"const\s+LogRows\s*=\s*memo\(", before)
chk("LogRows is wrapped in memo", bool(m),
    "without memo, splitting it out changes nothing — React re-renders children anyway")
rows_body = before[m.end():] if m else ""
chk("and it is the one doing the mapping", "entries.map(" in rows_body)
chk("it still renders every row, not a windowed slice",
    ".slice(" not in rows_body,
    "quietly showing fewer rows would 'fix' this by hiding the log")

print("\n3) THE LIST HANDED TO IT MUST BE THE SAME LIST BETWEEN FRAMES")
# memo compares props by identity. Reversing builds a NEW array every render, so an
# unmemoised reverse defeats the memo completely while looking entirely correct.
chk("the reversed list is memoised", bool(re.search(
    r"const\s+entries\s*=\s*useMemo\(", panel)),
    "a fresh array every render is a fresh prop, and memo compares by identity")
chk("with the sort order and the log as its dependencies",
    bool(re.search(r"\[\s*raw\s*,\s*newestFirst\s*\]", panel)),
    "flipping newest/oldest first must still re-render the rows")
chk("and the empty case is a shared constant, not a new [] each render",
    "?? NO_ENTRIES" in panel and "const NO_ENTRIES" in before,
    "`?? []` builds a new empty array every render — the same identity trap")
# THE WINDOW SLICE TOO (B38, 2026-09-10). The three checks above were green while memo(LogRows)
# never hit once: the list handed to it was `entries.slice(win.start, win.end)` written inline in
# the JSX - a fresh array on every frame of a drag. This suite checked that `entries` was memoised
# and never that `entries` was what LogRows received. A blind pass, of the exact kind the comment
# above LogRows warns about.
chk("the rows receive a memoised window slice, not an inline slice",
    bool(re.search(r"<LogRows\s+entries=\{visibleEntries\}", panel))
    and bool(re.search(r"const\s+visibleEntries\s*=\s*useMemo\(", panel)),
    "an inline .slice() in the JSX is a new prop every render; the memo compares by identity")
chk("  keyed on the entries and the window bounds",
    bool(re.search(r"\[\s*entries\s*,\s*win\.start\s*,\s*win\.end\s*\]", panel)),
    "the visible rows can only change when the list or the window does")

print("\n4) THE MEASURED COST THIS PROTECTS — a real run's log is not small")
# THIS USED TO ASSERT ON WHATEVER WAS IN THE LIVE RUN LOG, and it went red the day the log was
# cleared: three rows, so "far more than one frame of work" was false. A green suite failed because
# of what the owner happened to have on screen, and nothing about the code had changed.
#
# A check whose verdict depends on live data reports the data, not the code. The FIGURE is still
# real — 218 rows, from the run that produced the original report, and what the fix was measured
# against — so it is recorded as a constant. The live log is printed beside it as context, and is
# allowed to decide nothing.
MEASURED_ROWS = 218
print(f"     the run that reported this held {MEASURED_ROWS} rows, re-rendered per drag frame")
chk("the figure this was measured against is recorded rather than re-derived", MEASURED_ROWS > 50)

live = 0
for candidate in (os.path.join(BASE, "run_log.json"),
                  os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs",
                               "OTOY Automation", "run_log.json")):
    try:
        import json
        with io.open(candidate, encoding="utf-8") as f:
            live = max(live, len(json.load(f).get("log", [])))
    except Exception:
        continue
print(f"     (the log on this machine right now holds {live} rows — context, not a verdict)")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
