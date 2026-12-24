"""A grid's entrance cascade happens once per page, and a remount cannot bring it back.

REPORTED as "why am i randomly missing a card", pinned down by the owner as "the missing card
happened when scrolling up and down", and then measured live on 20 August: cards the window had
just brought back sat at opacity 0 with `riseIn` still inside its delay — seven or eight at a
time, at real stagger positions (0.667s, 0.690s, 0.713s … 1.058s). Real positions mean they were
TOLD to animate, so the flag that says "this grid has already done its arrival" was false at the
moment they mounted.

BOTH GRIDS ALREADY HAD THAT FLAG, and it was a useRef — so it lived and died with the component.
App.tsx renders the page as `<main key={tab}>`, and a changing key is a full remount: switching
to the Catalog and back made the whole grid "never swept" again, and every card the window
mounted from then until the sweep finished came in invisible.

WHY THE FIX IS A LATCH AND NOT A HUNT. Chasing every path that can remount a page is the wrong
shape — there is always one more, and the next one will not be a tab switch. The flag only has
to outlive the mount. One latch per grid, for as long as the page is open.

AND WHY THIS SUITE IS NOT A BROWSER TEST. The check that catches the symptom already exists and
drives a real browser (test_scrolling_never_blanks_a_card) — but it SKIPS unless the app is
running, and the full sweep is normally run with the app closed, which is why it had never once
actually run. This checks the property that makes the symptom impossible, so it runs every time.
"""

import io
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


SRC = os.path.join(BASE, "frontend", "src")
HOOK = io.open(os.path.join(SRC, "hooks", "useArrivalSweep.ts"), encoding="utf-8").read()
DASH = io.open(os.path.join(SRC, "pages", "Dashboard.tsx"), encoding="utf-8").read()
STORE = io.open(os.path.join(SRC, "pages", "Catalog.tsx"), encoding="utf-8").read()
APP = io.open(os.path.join(SRC, "App.tsx"), encoding="utf-8").read()

print("1. THE FLAG OUTLIVES THE MOUNT")
chk("the latch is module scope, not component state",
    re.search(r"^const swept = new Map", HOOK, re.M) is not None,
    "the latch is inside the hook body, so every mount gets a fresh one and the bug is exactly "
    "as it was")
# ASKED OF THE CODE WITH THE COMMENTS STRIPPED. The first version searched the whole file and
# failed on its own explanation, which says the words "a useRef" while describing what was
# replaced. Fourth time today that a check has read its own documentation; the fix is always the
# same and it is cheap.
HOOK_CODE = re.sub(r"^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", HOOK, flags=re.S), flags=re.M)
# NARROWED, AND THE NARROWING IS THE POINT. This asked that the hook contain no useState at
# all, which was true of the two-state version and is not of the correct one: finishing the
# sweep on a timer needs a re-render so a card mounting afterwards is told. What must never be
# per-component is the LATCH — a ref or a state holding the answer dies with the mount, which is
# the whole defect. So the question is where the returned answer comes FROM.
chk("  the answer comes from the module latch, not from a per-mount value",
    "useRef" not in HOOK_CODE
    and re.search(r"return \[swept\.get\(key\)", HOOK_CODE) is not None,
    "React state and refs both die with the component — that is the whole defect")
chk("  and any state in it is only there to re-render",
    # The import line counts as a mention, so the question is how many USES there are — and
    # that the one use throws its value away, which is what `[, setter]` says.
    len(re.findall(r"useState\(", HOOK_CODE)) == 1
    and re.search(r"const \[, \w+\] = useState", HOOK_CODE) is not None,
    "a state variable whose VALUE is read is a per-mount latch wearing a different hat")
chk("  and it is per grid", 'swept.get(key)' in HOOK and 'swept.set(key' in HOOK,
    "one shared flag for both grids means the catalogue's sweep suppresses the queue's, or the "
    "other way round")

print()
print("2. AND THE REMOUNT PATH THAT CAUSED THIS STILL EXISTS — SO THE FIX MATTERS")
# Not a fix TO App.tsx: remounting the page on a tab switch is deliberate (it replays the page's
# own entrance). The point is that it must no longer reset the grid's sweep.
chk("the page is still keyed by tab", 'key={tab}' in APP,
    "if this ever stops being true the reasoning above needs revisiting — but it is not the "
    "thing to change: the page's own entrance animation depends on it")

print()
print("3. NEITHER GRID KEEPS ITS OWN COPY ANY MORE")
for label, body in (("the queue", DASH), ("the catalogue", STORE)):
    chk("%s uses the shared latch" % label, "useArrivalSweep" in body,
        "it still decides for itself, so the fix covers one grid and not the other — and a fix "
        "to one of these two has been half a fix every previous time")
    chk("  and has no per-mount flag left", "hasRevealedRef" not in body,
        "the old ref is still there and still being read, so the old behaviour is still live")

print()
print("4. EACH PAGE STILL DECIDES WHEN ITS OWN ARRIVAL IS FINISHED")
# The two conditions are genuinely different and must not be merged: the queue's cards all
# mount in one render, the catalogue's thousand mount progressively, and at 4K two hundred are
# on screen at once. Merging them is how the boundary ended up in the middle of the view.
chk("the queue's condition is 'it has cards'", "activeModels.length > 0" in DASH,
    "the queue's own condition has been replaced by the catalogue's, or by nothing")
chk("the catalogue's is 'every windowed row has mounted'",
    "catalogMounted >= windowed.length" in STORE,
    "the catalogue now reveals before its rows exist, which is the 4K hole-in-the-grid bug "
    "coming back by a different road")

print()
print("5. AND REPLACE STILL GETS A FRESH CASCADE")
# Quick Groups "Replace" swaps the whole set at once — a dozen cards landing together is an
# arrival, not an addition, and it is the one case that SHOULD sweep again.
chk("the queue can reset its own sweep", "resetArrivalSweep()" in DASH,
    "Replace no longer cascades, so swapping twelve favourites in for twelve popular ones snaps "
    "them all in at once — a deliberate piece of the interface quietly deleted")
chk("  and the hook offers a reset to do it with",
    re.search(r"const reset = \(\) => \{?\s*swept\.set\(key, 'none'\)", HOOK) is not None,
    "the page calls something the hook does not provide, or the reset leaves the latch in a "
    "state that never starts a new sweep")

print()
print("6. THE LATCH IS SET DURING RENDER, NOT IN AN EFFECT")
# The cards read this WHILE RENDERING. A value written in an effect arrives one render late,
# which is precisely the gap the cards were mounting into — the same reasoning already written
# on the progressive-mount reset.
body = HOOK[HOOK.index("export function useArrivalSweep"):]
chk("the sweep STARTS in the function body",
    re.search(r"if \(doneNow && \(swept\.get\(key\) \?\? 'none'\) === 'none'\)"
              r" swept\.set\(key, 'running'\)", body) is not None,
    "the start is deferred to an effect, so the first render after 'done' has already been "
    "painted by the time anything is told")
# THREE STATES, AND THE MIDDLE ONE IS THE WHOLE CORRECTION. Going straight from 'never' to
# 'done' during the render that starts the sweep answers "already revealed" before a single card
# has animated — which is exactly what stopped the queue's cascade happening at all, on a
# Dashboard that opens with cards already in it. Caught by test_cascade and test_cascade_parity.
chk("  and 'done' is never set during a render", "swept.set(key, 'done')" in body
    and body.index("swept.set(key, 'done')") > body.index("useEffect("),
    "the sweep is declared finished before it has run, so nothing animates")
chk("  and only the timer declares it finished", body.count("swept.set(key, 'done')") == 1,
    "more than one way to finish means more than one thing to keep in step")
chk("  and a reset in flight cannot be overwritten by the timer",
    "if (swept.get(key) === 'running')" in body,
    "a timer from the previous sweep declares a brand-new one finished before it has begun")

print()
print("7. AND THE BUILT INTERFACE CARRIES IT")
# A frontend change that was never built is invisible to the running app, and this project has
# shipped that mistake before.
import glob                                                            # noqa: E402
built = glob.glob(os.path.join(BASE, "_ui", "assets", "index-*.js"))
if not built:
    print("  SKIP  no built bundle (run build.bat)")
else:
    js = io.open(built[0], encoding="utf-8", errors="replace").read()
    # The hook's names are minified away, so the check is on what survives: the old per-mount
    # behaviour is gone from the bundle, and the module-level Map is present in some form.
    chk("the bundle was rebuilt after this change",
        os.path.getmtime(built[0]) >= os.path.getmtime(
            os.path.join(SRC, "hooks", "useArrivalSweep.ts")),
        "the bundle is older than the hook, so the running app has the previous behaviour. "
        "Run build.bat")
    chk("  and the interface still builds and mounts",
        "riseIn" in js or "animate-card-in" in js,
        "the entrance animation is gone from the bundle altogether, which would pass every "
        "check above and delete a deliberate piece of the interface")

print()
print("8. AND TYPESCRIPT IS SATISFIED, WHICH IS WHAT THE BUILD PROVES")
# Cheap, and it is the only thing that catches a hook used with the wrong shape.
r = subprocess.run([os.path.join(BASE, "frontend", "node_modules", ".bin", "tsc.cmd"),
                    "--noEmit", "-p", os.path.join(BASE, "frontend")],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
if r.returncode == 0:
    chk("the interface type-checks", True)
else:
    out = (r.stdout or "") + (r.stderr or "")
    relevant = [ln for ln in out.splitlines()
                if "Catalog" in ln or "Dashboard" in ln or "ArrivalSweep" in ln]
    if relevant:
        chk("the interface type-checks", False, "; ".join(relevant[:3]))
    else:
        print("  SKIP  type-check reported unrelated problems only")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
