"""The entrance cascade is not run over by the mount that happens underneath it.

THE REPORT: "there is still something very wrong with all the cascade animations, they all
glitch during different circumstances and 'all' always glitches when its first open."

WHAT IS ACTUALLY HAPPENING, measured rather than reasoned about. Choosing "All" in Add-models
renders 1,080 chips — the whole dev catalogue minus what is queued — into a box 210px tall that
shows about a dozen. The Catalog grid renders 1,147 cards the same way. All of it is built in
one blocking burst, and the entrance cascade is animating THROUGH that burst: the first frames
are starved, so the sweep stutters or arrives all at once. The animation was never the problem.

WHY THE EARLIER FIXES DID NOT HOLD. Both previous attempts adjusted the ANIMATION — capping how
many items are staggered, freezing each item's index so a background poll cannot collapse the
delay. Both were correct and both were necessary, and neither touched the mount, which is where
the cost is. A cap on the stagger does not make 1,080 elements cheaper to build.

WHAT IS NOT DONE, deliberately: rendering only what is visible. That fixes the cost and changes
the thing — the scrollbar starts short and grows, and the list stops being "all there". The
mount is SPREAD ACROSS FRAMES instead: every item still renders, the layout and scrolling are
untouched, and within a few frames the grid is exactly what it was. Only the timing changes.
"""
import io
import json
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


FRONT = os.path.join(BASE, "frontend", "src")
hook = io.open(os.path.join(FRONT, "hooks", "useProgressiveMount.ts"), encoding="utf-8").read()
panel = io.open(os.path.join(FRONT, "components", "AddModelsPanel.tsx"), encoding="utf-8").read()
store = io.open(os.path.join(FRONT, "pages", "Catalog.tsx"), encoding="utf-8").read()

print("1) THE SIZE OF THE PROBLEM IS REAL — from the catalogues on disk, not from memory")
counts = {}
for env in ("dev", "betaprod", "prod"):
    p = os.path.join(BASE, f"models_discovered_{env}.json")
    if not os.path.exists(p):
        continue
    ms = (json.load(io.open(p, encoding="utf-8")) or {}).get("models") or []
    counts[env] = (len(ms), sum(1 for m in ms if m.get("active")))
if counts:
    for env, (total, act) in counts.items():
        print(f"    {env:9} {total:5} models — Add-models 'All' shows {total - act}, "
              f"Catalog shows {total}")
    worst = max(t for t, _ in counts.values())
    chk("at least one grid really does build a thousand-plus items", worst > 800, counts)
else:
    print("  (skipped one section: no catalogues on disk to measure)")

print()
print("2) THE MOUNT IS SPREAD ACROSS FRAMES")
# CODE ONLY: the comment above the scheduler explains why an idle callback is the wrong tool,
# so a plain search finds the very name it is arguing against. Comments are stripped first —
# the same trap caught twice today, in two different files.
hook_code = re.sub(r"/\*[\s\S]*?\*/|//.*", "", hook)
chk("a frame is what advances it, not an idle callback",
    "requestAnimationFrame" in hook_code and "requestIdleCallback" not in hook_code,
    "idle callbacks can be deferred for hundreds of milliseconds under load — which is "
    "precisely when this runs")
chk("the first chunk covers everything that is staggered",
    re.search(r"first = (\d+)", hook) and int(re.search(r"first = (\d+)", hook).group(1)) >= 40,
    "only the first --cascade-cap (40) items are staggered; if the opening chunk is smaller "
    "than that, the eye is watching items that have not mounted yet")
chk("the growth is cancelled on unmount", "cancelAnimationFrame" in hook,
    "an orphaned frame loop keeps scheduling after the panel is gone, and nothing on screen "
    "would show it — which is why this one stays a source check")
# TWO CHECKS MOVED OUT: that the loop terminates, and that it never reports more than exists.
# Both were substring tests for `"if (shown >= total) return"` and `"Math.min(shown, total)"`,
# and both describe an OUTCOME that can be watched instead —
# tests/test_cascade_mounts_progressively.py opens the real list and counts the DOM frame by
# frame: 48, then 168, 288, 408, and on up to all 1,075, which is the loop terminating and never
# overshooting, demonstrated rather than asserted about.

print()
print("3) BOTH BIG GRIDS USE IT — the report was 'they ALL glitch'")
chk("the Add-models grid", "useProgressiveMount(windowed.length" in panel,
    "it paces the WINDOWED set now (G10) - pacing the whole list again would be pacing "
    "rows that are not being built")
chk("the Catalog catalog", "useProgressiveMount(\n" in store or "useProgressiveMount(" in store)
# THE CHIP GRID SLICES TWICE NOW TOO (G10, 2026-09-11) - the same two cuts as the Catalog,
# for the same reason: "All" is about 1,080 chips into a box that shows two and a half rows.
chk("the Add-models grid builds only the windowed chips",
    "filtered.slice(win.start, win.end)" in panel)
chk("  ...and paces that set rather than every match",
    "windowed.slice(0, mountedCount).map" in panel,
    "holding a count and then rendering the whole list anyway is the shape of a fix that "
    "measures well and does nothing")
chk("  ...and reserves the height of what it did not build",
    "win.padTop" in panel and "win.padBottom" in panel)
# AND THE LATCH IS WHAT MAKES IT SAFE. A windowed grid mounts fresh chips as it scrolls;
# with an entrance animation still armed each one would animate in on its own long after
# the sweep - the hole-in-the-grid bug by a fifth road. Once the sweep has run it is off.
chk("  ...and a chip mounted by scrolling does not animate in on its own",
    "animate={!search.trim() && !hasRevealed}" in panel
    and "index={hasRevealed ? 0 : win.start + i}" in panel)
# THE CATALOG SLICES TWICE NOW, and both cuts have to be real. The window decides which rows
# are worth building at this screen size; the mount counter then paces THAT set across frames.
# Holding either number and rendering the whole list anyway is the shape of a fix that measures
# well and does nothing.
chk("the Catalog builds only the windowed rows", "catalog.slice(win.start, win.end)" in store)
chk("  ...and paces that set rather than the whole catalogue",
    "windowed.slice(0, catalogMounted).map" in store)
chk("  ...and reserves the height of what it did not build, so the scrollbar stays right",
    "win.padTop" in store and "win.padBottom" in store,
    "without the spacers the scrollbar grows as you scroll, which is the objection that sank "
    "windowing here before")

print()
print("4) IT RESETS WHEN THE LIST BECOMES A DIFFERENT LIST")
chk("the panel resets on the same token that remounts its grid",
    "useProgressiveMount(windowed.length, `${cascadeToken}|${search}`)" in panel,
    "a category change remounts the whole grid — that is another 1,080-item burst, and it "
    "needs spreading exactly as much as the first one did")
chk("the Catalog resets on search AND filter, not on length alone",
    "${search}|${typeFilter}" in store,
    "two different filters can yield the same count, so a length-only key would not notice "
    "the list had changed at all")

print()
print("4b) NOTHING IS EXCLUDED FROM THE CASCADE — the hole-in-the-grid bug")
# THE SCREENSHOT: top rows mid-sweep, a block of nothing in the middle, bottom rows already
# fully drawn. Cause: three components each capped WHICH items animate (a fixed 24 or 40). An
# item with no entrance animation is painted immediately, while the items before it are still
# invisible waiting their turn — so the grid fills in with a hole. useFrozenIndex's own
# retired-code note says exactly this, and it shipped in three places anyway.
#
# The cap belongs on the DELAY, which --cascade-cap already does.
#
# AND THE RULE IS THE PROPERTY, NOT A NAME. This used to check only that the string
# "CASCADE_LIMIT" was absent — so `AMBIENT_LIMIT = 18` sat in QueueCard.tsx doing precisely the
# forbidden thing to the float, the breathe and the corner hairline, three lines under a comment
# forbidding it, and this suite stayed green. Reported as "hover animation is only on the top few
# rows": eighteen cards is exactly three rows at six columns, so the grid had a visible line
# across it with everything below dead still.
#
# What is actually banned is comparing a card's POSITION against a limit at all. That is the only
# way to deny one item what its neighbour gets, whatever the constant ends up being called.
_POSITION_GATE = re.compile(r"\b(?:frozenIndex|index)\s*[<>]=?\s*[A-Z_0-9]")
for _name, _src in (("Add-models", panel), ("Catalog", store),
                    ("Queue cards", io.open(os.path.join(FRONT, "components", "QueueCard.tsx"),
                                            encoding="utf-8").read())):
    _code = re.sub(r"/\*[\s\S]*?\*/|//.*", "", _src)
    chk(f"{_name}: no item is denied its animation", "CASCADE_LIMIT" not in _code,
        "an item drawn instantly while earlier ones are still invisible IS the hole")
    _gate = _POSITION_GATE.search(_code)
    chk(f"{_name}: nothing decides by POSITION what an item gets", not _gate,
        f"{_gate.group(0) if _gate else ''} — a limit on which items animate always shows as "
        f"a line across the grid, whichever animation it is applied to")
# NOW ON BOTH COUNTS, because this grid windows too (G10): a search is not an arrival, and
# once the one arrival sweep has run the animation stops for good - otherwise a chip
# scrolled back into view would replay its entrance from opacity 0 and read as a hole.
chk("the Add-models grid animates on everything but a search, and only until it has arrived",
    "animate={!search.trim() && !hasRevealed}" in panel)
# BOTH ITS GRIDS, AND FOR TWO REASONS NOW. A search still cancels the cascade — filtering is not
# an arrival. And once a grid has finished its one arrival sweep it stops animating altogether,
# because these grids WINDOW: a card scrolled out of view is removed from the page and scrolling
# back mounts it again, which replayed the entrance from opacity 0 and left a hole where the card
# should be. Reported as "why am i randomly missing a card", then as "it happened when scrolling
# up and down".
#
# This is not the by-position cap the checks above forbid. Nothing here asks where a card sits;
# the grid decides once, for all of its cards, that the arrival has already happened.
chk("the Catalog does too", store.count("!search.trim()") >= 2,
    "a search filters the list, and filtering is not an arrival")
# THE SAME PROPERTY, THE NEW MECHANISM. The flag used to be a useRef read as
# `!hasRevealedRef.current`; it is now a page-lifetime latch read as `!hasRevealed`, because a
# ref died with the mount and App.tsx remounts the page on every tab switch — which reset it and
# brought the whole bug back. What is being guarded has not changed: both of the catalogue's
# grids must gate their entrance on it.
chk("  and neither grid replays its arrival after scrolling",
    store.count("!hasRevealed") >= 2,
    "a card the window brings back replays the entrance animation, which starts at opacity 0 — "
    "that is the hole in the grid")

print()
print("4c) THE CAP IS SIZED TO THE SCREEN — 4K included")
cap = io.open(os.path.join(FRONT, "hooks", "useCascadeCap.ts"), encoding="utf-8").read()
chk("the cap is computed from the window, not hardcoded",
    "window.innerWidth" in cap and "window.innerHeight" in cap,
    "a fixed cap is wrong on one screen or the other: a 4K monitor shows ~620 items at once "
    "where a laptop shows ~56")
chk("it is large enough to cover a 4K screen",
    re.search(r"MAX_CAP = (\d+)", cap) and int(re.search(r"MAX_CAP = (\d+)", cap).group(1)) >= 620,
    "anything past the cap arrives in one lump — acceptable only when it is below the fold")
chk("the step is floored so a big screen still reads as a sweep",
    re.search(r"MIN_STEP = (\d+)", cap) is not None)
chk("it re-applies when the window changes size",
    "addEventListener('resize'" in cap,
    "moving the app to another monitor must not leave the pace set for the old one")
chk("both values reach the CSS, so all three cascades stay identical",
    "setProperty('--cascade-cap'" in cap and "setProperty('--cascade-step'" in cap)

print()
print("5) THE EARLIER FIXES ARE STILL THERE — this is a third layer, not a replacement")
frozen = io.open(os.path.join(FRONT, "hooks", "useFrozenIndex.ts"), encoding="utf-8").read()
chk("the stagger index is still frozen per item", "useRef(index).current" in frozen,
    "without it a background poll re-rendering mid-cascade collapses every remaining delay "
    "to zero and the sweep becomes 'all at once'")
css = io.open(os.path.join(FRONT, "index.css"), encoding="utf-8").read()
chk("the stagger is still capped, not the animation",
    "min(var(--stagger-index, 0), var(--cascade-cap))" in css,
    "capping which items animate AT ALL makes later cards appear instantly while the early "
    "ones are still waiting — the grid fills bottom-up with a hole at the top")
chk("the cap is a real number", re.search(r"--cascade-cap:\s*\d+", css) is not None)

print()
print("6) WINDOWING WAS NOT DONE BY THE BACK DOOR")
# Rendering only what is visible would change the scrollbar and the feel of the list. The slice
# is a mount schedule, not a viewport — it must always be climbing toward the full length.
chk("the count grows toward the total", "s.shown + chunk" in hook,
    "the slice is a mount SCHEDULE, not a viewport — it has to keep climbing to the full length")
chk("nothing is keyed to scroll position",
    "scrollTop" not in hook and "IntersectionObserver" not in hook,
    "that would be windowing — the scrollbar would start short and grow, and the list would "
    "stop being 'all there'")

print("\nTHE SWEEP IS OVER WHEN THE LIST HAS MOUNTED, NOT WHEN THE DATA ARRIVES")
# THE HOLE-IN-THE-GRID BUG, THIRD VISIT, REACHED BY A THIRD ROAD.
#
# Each grid keeps a "has revealed" flag: once the first sweep is done, a card added later gets
# index 0 so it appears immediately instead of waiting behind a cascade that already ran. Correct
# idea. It was flipped in an effect that fired as soon as the models arrived — which is one
# RENDER, not one SWEEP.
#
# Progressive mounting puts 48 cards on screen in that first render and the remaining thousand
# over the frames after it. Every card mounting after the flip therefore took index 0, delay 0,
# and appeared INSTANTLY while the first forty-eight were still waiting their turn.
#
# ON A LAPTOP IT IS INVISIBLE — about fifty cards fit on screen, so the whole visible area is
# inside the first chunk. At 4K two hundred are visible and the boundary sits mid-view: a band
# that has swept, a band still waiting, then everything solid. Reported three times, from a 4K
# screen every time, while both cascade suites ran at 1600x1000 where it cannot appear.
#
# So the flag must wait for the MOUNT to finish, and this reads the dependency list to prove it.
store = io.open(os.path.join(BASE, "frontend", "src", "pages", "Catalog.tsx"),
                encoding="utf-8").read()
store_code = re.sub(r"^\s*//.*$", "",
                    re.sub(r"/\*.*?\*/", "", store, flags=re.S), flags=re.M)
# THE CONDITION, NOT THE WHOLE STATEMENT. My first version matched from the `if` through the
# dependency array and searched that span — so reverting the condition while leaving the deps
# alone still passed, and the mutation test that should have failed did not. A check that reads
# more text than the rule covers is a check that can be satisfied by the wrong half of it.
# The condition moved out of an effect and into the latch call — same condition, same reason
# for reading only the CONDITION and not the whole statement (see the note above).
m = re.search(r"useArrivalSweep\(\s*'catalogue',\s*([^)]*)\)", store_code)
chk("the reveal flag's condition was found", bool(m),
    "Catalog no longer states when its arrival is finished — the shape changed")
if m:
    cond = m.group(1)
    print(f"     the flag flips when: {cond}")
    chk("  the sweep is not declared over until everything built has mounted",
        "catalogMounted" in cond and ("catalog.length" in cond or "windowed.length" in cond),
        "flipping on models.length alone declares the sweep finished after ONE render, and every "
        "card mounted after that gets delay 0 — a band of the grid appears instantly while the "
        "band above it is still waiting")

print("\nBOTH GRIDS WINDOW, AND BOTH AVOID THE SAME TWO TRAPS")
# THE QUEUE AND THE CATALOGUE HOLD THE SAME CARDS. A full queue is every model in the catalogue,
# so the Dashboard grid was building eleven hundred cards and keeping every one mounted for the
# length of a run — hours — while the Catalog next door had been windowed for a day. The queue
# is the harder half of the two, and it is the one somebody actually sits and watches: a queue
# card carries a result picture, a status plate and a live countdown, so its cost per card is
# higher than a catalogue card's.
#
# Every check below used to name Catalog.tsx and only Catalog.tsx. That is how the second
# grid ended up unwindowed while a suite reported the windowing as covered — the checks were
# right about the file they were reading. They take a list now, so a third grid is one entry.
# ...AND THE THIRD IS A LIST, NOT A GRID: the schedule form's model picker, every model of an
# environment in a box eight rows tall (B46, 2026-09-11). The hook already serves one column for
# the run log, and the checks are the same for a list - a list is a grid with one track.
GRIDS = [("pages/Catalog.tsx", "the catalogue"), ("pages/Dashboard.tsx", "the queue"),
         ("components/ScheduleFormModal.tsx", "the schedule form's model picker")]


def _code(name):
    """The file with comments removed — a check that matches its own explanation is this
    project's most repeated defect, and these files explain themselves at length."""
    raw = io.open(os.path.join(BASE, "frontend", "src", *name.split("/")), encoding="utf-8").read()
    raw = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
    raw = re.sub(r"\{/\*.*?\*/\}", "", raw, flags=re.S)
    return re.sub(r"^\s*//.*$", "", raw, flags=re.M)


for fname, what in GRIDS:
    code = _code(fname)
    # ASKING IS NOT USING. This looked for the `useWindowedRows(` call and nothing else, so
    # deleting the .slice that applies the answer left the file still calling the hook, still
    # rendering every card, and still passing. Verified by doing exactly that. The window has to
    # actually cut the list.
    chk(f"{what} asks the windower which rows to build",
        "useWindowedRows(" in code, f"{fname} builds the whole list")
    chk(f"  {what} builds only what the window returned",
        re.search(r"\.slice\(\s*\w+\.start\s*,\s*\w+\.end\s*\)", code) is not None,
        "the hook is called and its answer is thrown away — every card is still built")
    chk(f"  {what} reserves the space it is not building",
        "padTop" in code and "padBottom" in code,
        "without spacers the scrollbar is wrong and the scroll position jumps")
    chk(f"  {what} anchors on a spacer, not on a card",
        "anchorRef" in code and "probeRef" in code,
        "measuring the block's START from a built card feeds the scroll distance back into the "
        "measurement — that is the blank-window bug")

    # DEFECT 1: re-seeding the progressive mount on the window's own start.
    mount = re.search(r"useProgressiveMount\(\s*([^)]*)\)", code)
    if mount:
        chk(f"  {what} does not re-seed its mount on scroll",
            ".start" not in mount.group(1),
            "the window's start changes every row; re-seeding on it drops the grid to 48 cards "
            "mid-scroll, which is the hole in the grid by a fourth road")

    # DEFECT 2: the scroller not being the positioned ancestor.
    scroll = re.search(r"scrollRef[^>]*?className=\{?[`\"]([^`\"]*)", code, re.S)
    if not scroll:
        scroll = re.search(r"className=\{?[`\"]([^`\"]*relative[^`\"]*)[`\"][^>]*?scrollRef",
                           code, re.S)
    chk(f"  {what}'s scroller is the box offsets are measured against",
        bool(scroll) and "relative" in scroll.group(1),
        "without `relative` offsetTop is measured against #root and includes ~250px of header "
        "and toolbar that do not scroll")

# AND THE ONE PLACE THE QUEUE MUST NOT WINDOW. Reordering is a native HTML drag, and taking the
# dragged element out of the DOM makes the browser cancel the drag outright — which is why the
# dragged card deliberately stays mounted where it started rather than being moved. Windowing
# removes elements by design, so a drag that scrolls far enough would drop the card being
# dragged. The catalogue has no drag and needs no exception.
dash = _code("pages/Dashboard.tsx")
chk("the queue stops windowing while a card is being dragged",
    re.search(r"const\s+windowing\s*=\s*!\s*dragging", dash) is not None,
    "windowing during a drag can unmount the element being dragged, and the browser cancels the "
    "drag when that happens")

print("\nTHE WINDOW CANNOT MEASURE ITSELF")
# IT SHIPPED WITH A FEEDBACK LOOP AND THE WINDOW WENT BLANK. Reported within minutes: "scrolled
# down after moving it all over the place and suddenly it blinked out". A refresh cleared it, which
# is the signature of a render loop rather than damaged state.
#
# The cause is the whole difficulty of this idea in one sentence: the first version measured where
# the block starts from the first BUILT card, and that card is not at the top of the block — it
# sits below a spacer whose height is exactly how far you have scrolled past. So the measurement
# contained its own output. Scroll down, the spacer grows, the probe's position grows with it, the
# maths concludes we are higher up the list than we are, the window jumps backwards, the spacer
# shrinks, and round again until React gives up.
#
# TWO RULES COME OUT OF IT, and both are structural rather than a value to get right:
#
#   1. Measure the block's position from something that DOES NOT MOVE. The top spacer is always
#      rendered — at zero height when nothing is above — so its own edge is row zero whatever the
#      window is doing. The card is still measured, but only for its height.
#   2. Never set state from a ref callback. A ref runs during commit, and the first built card is
#      a different element every time the window moves — so its ref fires, which measures, which
#      moves the window. That is the same loop by another road. Measuring belongs in an effect,
#      which runs once per settled render.
hook = io.open(os.path.join(BASE, "frontend", "src", "hooks", "useWindowedRows.ts"),
               encoding="utf-8").read()
code = re.sub(r"^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", hook, flags=re.S), flags=re.M)

chk("the block's top comes from the anchor, not from a card",
    "anchor.offsetTop" in code and "probe.offsetTop" not in code,
    "measuring the block's start from the first BUILT card makes the result depend on itself")
chk("  ...and the card is used for its height only",
    "probe.offsetHeight" in code)
chk("  ...and the anchor is a real ref this hook hands out", "anchorRef" in code)

# The ref callbacks must be inert — no measuring, no state.
for name in ("anchorRef", "probeRef"):
    body = code[code.index(f"const {name} = useCallback"):]
    body = body[:body.index("\n\n")] if "\n\n" in body else body
    chk(f"  {name} only records the element", "measure()" not in body and "setBox" not in body,
        "a ref callback runs during commit; setting state there rebuilds the same loop")

store = io.open(os.path.join(BASE, "frontend", "src", "pages", "Catalog.tsx"),
                encoding="utf-8").read()
store_code = re.sub(r"^\s*//.*$", "",
                    re.sub(r"/\*.*?\*/", "", re.sub(r"\{/\*.*?\*/\}", "", store, flags=re.S),
                           flags=re.S), flags=re.M)
chk("the anchor spacer is rendered unconditionally",
    "win.padTop > 0 &&" not in store_code and "ref={win.anchorRef}" in store_code,
    "hidden when empty, the anchor disappears exactly when the window is at the top — which is "
    "the one position it must be measurable from")

print("\nTHE WINDOW DOES NOT RE-SEED ITSELF, AND MEASURES AGAINST THE BOX THAT SCROLLS")
# TWO DEFECTS THAT SHIPPED WITH THE WINDOWER AND WERE FOUND BY REVIEW, NOT BY US. Both are one
# line, both put the hole back in the grid, and both are exactly the kind of thing that looks
# correct in the diff.
#
#   1. win.start was in useProgressiveMount's reset key. That hook re-seeds to 48 whenever its key
#      changes, and win.start changes every time you scroll ONE ROW — so every row crossed dropped
#      the grid from its windowed set (about 136 cards on a laptop, 360 at 4K) to 48 for at least
#      one painted frame, then re-paced at 120 a frame. The hole in the grid, by a fourth road.
#
#   2. The scroller had no `relative`, so offsetTop was measured against #root and included about
#      250px of header and toolbar that do not scroll. The window believed it was three rows
#      higher up the list than it was, spending its overscan upward and leaving roughly one row of
#      buffer below — the direction people actually flick.
store_raw = io.open(os.path.join(BASE, "frontend", "src", "pages", "Catalog.tsx"),
                    encoding="utf-8").read()
store_code = re.sub(r"^\s*//.*$", "",
                    re.sub(r"\{/\*.*?\*/\}", "",
                           re.sub(r"/\*.*?\*/", "", store_raw, flags=re.S), flags=re.S), flags=re.M)

mount_call = re.search(r"useProgressiveMount\(\s*([^)]*)\)", store_code)
chk("the windowed mount call was found", bool(mount_call))
if mount_call:
    chk("  scrolling does not re-seed the progressive mount",
        "win.start" not in mount_call.group(1),
        "win.start changes every row; re-seeding on it drops the grid to 48 cards mid-scroll")

scroller = re.search(r"ref=\{win\.scrollRef\}[^>]*?className=\"([^\"]*)\"", store_code, re.S)
chk("the scrolling grid was found", bool(scroller))
if scroller:
    chk("  ...and is a positioned box, so offsetTop means what the window thinks",
        "relative" in scroller.group(1).split(),
        "without it offsetTop is measured against #root and includes the non-scrolling chrome "
        "above the grid, so the window sits three rows off")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
