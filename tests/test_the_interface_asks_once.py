"""Three mounts share one poll, an unchanged answer costs a header, and a hidden window costs
nothing at all.

WHAT WAS BEING PAID FOR. `useEnvironments` is mounted three times — the environment selector,
the Dashboard and the Catalog — and each instance had its own five-second timer and its own
fetch, so the same endpoint was asked three times every five seconds for the whole life of the
app. That endpoint changes only when somebody switches environment or edits a URL, and it was
rebuilt and sent in full every time.

The project already had the answer to both halves: `useSharedPoll`, which `useRunLog` uses for
exactly this reason ("ONE POLL, HOWEVER MANY CALLERS"), and `_answered_not_modified`, which
every other polled endpoint here uses. Neither needed inventing — they needed applying.

AND THE GPU LAYERS. `will-change` reserves a compositor layer for as long as it applies. The
stylesheet pauses every ambient animation while the window is in the tray, but only RELEASED
those layers for the user's own animations-off toggle — so a minimised app held sixty to a
hundred layers for hours with nothing moving on any of them. Pausing and releasing are the same
decision and now read as one rule.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


def code(rel):
    return "\n".join(ln for ln in io.open(os.path.join(BASE, rel), encoding="utf-8").read()
                     .splitlines() if not ln.strip().startswith(("//", "*", "/*")))


print("1) ONE POLL, HOWEVER MANY MOUNTS")
env = code("frontend/src/hooks/useEnvironments.ts")
chk("the environments hook uses the shared feed", "useSharedPoll<EnvironmentsState>" in env,
    "three mounts x one timer each is three requests every five seconds, for ever")
chk("  and no longer keeps a timer of its own",
    "visibleInterval(reload" not in env,
    "a second timer beside the shared one is the duplication back again")

# It is mounted three times, and that is WHY this matters — if it ever becomes one, the
# reasoning above stops applying and somebody should know.
mounts = []
for here, dirs, files in os.walk(os.path.join(BASE, "frontend", "src")):
    dirs[:] = [d for d in dirs if d != "node_modules"]
    for f in files:
        if not f.endswith((".ts", ".tsx")) or f == "useEnvironments.ts":
            continue
        rel = os.path.relpath(os.path.join(here, f), BASE).replace("\\", "/")
        if "useEnvironments()" in code(rel):
            mounts.append(os.path.basename(rel))
chk(f"it really is mounted more than once ({sorted(mounts)})", len(mounts) >= 2,
    "with a single mount the shared feed is harmless but the comment would be wrong")


print("\n2) AN UNCHANGED ANSWER COSTS A HEADER")
srv = code("server.py")
block = srv[srv.index("def _get_environments"):]
block = block[:block.index("\n    def ", 1)]
chk("the environments endpoint can answer 304", "_answered_not_modified(" in block,
    "polled by three parts of the interface and rebuilt in full every time")
chk("  from the files it is actually derived from",
    "ENVIRONMENTS_FILE" in block and "UI_PREFS_FILE" in block,
    "a tag built from one of the two reports 'unchanged' across a change to the other")
chk("  and falls back to sending the whole thing when it cannot tell",
    "_tags = None" in block,
    "a missing file must mean 'cannot answer cheaply', never 'nothing changed'")


print("\n3) A HIDDEN WINDOW HOLDS NO GPU LAYERS")
css = io.open(os.path.join(BASE, "frontend", "src", "index.css"), encoding="utf-8").read()
rule = re.search(r"([^\n]*will-change: auto[^\n]*)", css)
chk("the will-change release exists", rule is not None)
if rule:
    # The selector list immediately above the declaration.
    at = css.index(rule.group(1))
    # The declaration and the selectors that carry it — a multi-selector rule puts
    # the declaration on the LAST of them, so a window that stops at the declaration
    # misses the very selector being asked about.
    sel = css[max(0, at - 260):at] + rule.group(1)
    chk("it covers the animations-off toggle", 'data-no-anim="true"' in sel)
    chk("  AND the window being in the tray", 'data-window-hidden="true"' in sel,
        "the animations are paused there but the layers were still reserved — sixty to a "
        "hundred of them, for hours, for a window that is not on screen")

# The pause and the release must agree about WHICH attribute means hidden, or one of them is
# guarding a state the other never enters.
chk("and the pause rule uses the same attribute",
    'data-window-hidden="true"' in css and "animation-play-state: paused" in css)


print("\n4) THE STYLE-RESOLUTION SWEEPS SKIP WHAT CANNOT MATTER")
dens = code("frontend/src/hooks/useSidebarDensity.ts")
chk("the density measurement checks the rect before the style",
    "if (bottom <= painted) continue" in dens,
    "getComputedStyle on every descendant resolves style for the whole subtree, every 400ms")
# the media-browse scroller hunt moved to oa_platform_picks with the picker (E5, 2026-08-24)
up = code("oa_platform_picks.py")
chk("and the media-browse scroller hunt does too",
    "if (el.scrollHeight <= el.clientHeight + 40) continue" in up,
    "only a scroller can be the answer, and overflow is the cheap half of that question")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
