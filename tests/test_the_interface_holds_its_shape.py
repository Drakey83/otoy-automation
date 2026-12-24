"""The interface's structure holds — the second Section C pass of 2026-09-11 (rows C22–C26, C28).

None of these changed a pixel. Each is a place where the interface kept two copies of one thing,
or wrote onto the DOM what React should have rendered, or carried a comment describing a shape
that no longer existed: the header's extra padding written onto an element React owns; the model
type list and the Unpublished pill's gate declared in two pages; a flag that switched off a branch
which was then deleted around it; two completion effects with one phase ref each and the same
seeding trap explained twice; a stylesheet with no index and three notes about earlier code.

Read from the source with comments stripped, like every interface suite here — a check that
matches its own explanation is this project's most repeated defect.
"""
import glob
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "frontend", "src")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


def read(rel):
    return io.open(os.path.join(SRC, *rel.split("/")), encoding="utf-8").read()


def code(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"^\s*//.*$", "", text, flags=re.M)


app_raw = read("App.tsx")
app = code(app_raw)
head = code(read("components/AppHead.tsx"))
card = code(read("components/QueueCard.tsx"))
sched = code(read("components/ScheduleFormModal.tsx"))
css_raw = read("index.css")
css = re.sub(r"/\*.*?\*/", "", css_raw, flags=re.S)

print("1) THE HEADER RENDERS ITS OWN EXTRA ROW (C22)")
# The nav-pill measurement used to set head.style.paddingBottom and head.dataset.navExtra on an
# element React owns - the pattern Dashboard.tsx documents as having shipped a permanent dashed
# border. The measurement decides; the header renders the decision from a context.
chk("no style or data attribute is written onto the header from outside",
    "head.style." not in app and "head.dataset." not in app,
    "a DOM write React never cleans up is how the permanent dashed border shipped")
chk("  the decision travels as a context value",
    "<NavExtraContext.Provider value={navExtra}>" in app and "setNavExtra(" in app,
    "state that nothing provides is state nothing can render")
chk("  and the header reads it and renders the padding itself",
    "useContext(NavExtraContext)" in head and "paddingBottom: navExtra" in head,
    "the header must draw the row from the value, or the measurement has nowhere to land")
chk("  the measurement subtracts what is painted, from a ref synced after each commit",
    "const prevExtra = navExtraRef.current" in app
    and "useLayoutEffect(() => { navExtraRef.current = navExtra }, [navExtra])" in app,
    "subtracting what was just asked for, before it is painted, mis-measures row one for a frame")

print("\n2) ONE COPY OF EACH SHARED THING (C23)")
tsx = sorted(glob.glob(os.path.join(SRC, "**", "*.ts*"), recursive=True))
declared = [os.path.relpath(f, SRC).replace("\\", "/") for f in tsx
            if "const ALL_TYPES = [" in code(io.open(f, encoding="utf-8").read())]
chk("the model types are declared once", declared == ["utils/modelTypes.ts"], declared)
for page in ("pages/Catalog.tsx", "components/AddModelsPanel.tsx"):
    src = code(read(page))
    chk(f"  {page} imports the types and the shared ranking, and gates Unpublished through the hook",
        "from '../utils/modelTypes'" in src and "rankByName(list, q)" in src
        and "useUnpublishedFilter(models)" in src and "fuzzyScore" not in src,
        "a local copy of any of the three is the duplication coming back")
scorers = [os.path.relpath(f, SRC).replace("\\", "/") for f in tsx
           if "fuzzyScore(" in code(io.open(f, encoding="utf-8").read())
           and not f.endswith("fuzzySearch.ts")]
chk("  the fuzzy scorer is called from the shared step and the schedule picker only",
    sorted(scorers) == ["components/ScheduleFormModal.tsx", "utils/rankByName.ts"], scorers)
# ALL THREE SCORE THE SAME TEXT NOW (G9, owner decision 2026-09-11). The shared step used to
# score the CATALOGUE name, which is the app's internal key and carries a "[V2V]"-style
# suffix the site never shows - so typing "v2v" found models in the Catalog and the
# Add-models panel and nothing in the schedule form's picker, which had always scored the
# display name. Two of the three were matching text nobody has seen on screen.
chk("  the schedule picker scores the display name",
    "fuzzyScore(q, displayName(m))" in sched)
chk("  and so does the shared step the other two use",
    "fuzzyScore(q, displayName(m))" in read("utils/rankByName.ts"),
    "scoring the internal key means a query matches a suffix the person never saw")
chk("  including the tie-break, so equal matches are not ordered by a hidden suffix",
    "displayName(a.m).localeCompare(displayName(b.m))" in read("utils/rankByName.ts"))

print("\n3) DEAD SURFACE IS GONE, WITH ITS REASONS KEPT (C25)")
chk("the remote-still flag is gone from the card", "showImageThumb" not in card,
    "a constant that is always false is a branch nobody can see is dead")
chk("  and so is the card prop nobody read", "editVerificationEnabled" not in card,
    "a prop declared and passed but never destructured")
chk("  the reason for the missing branch is still written down",
    "665 MB" in app_raw or "665 MB" in read("components/QueueCard.tsx"),
    "the 25-line comment IS the reason; deleting it invites the branch back")
# THE BRIEF NAMED TWO TOOLTIP CLASSES AS DEAD, "ZERO CALL SITES", AND BOTH ARE LIVE: .card-error-tip
# is the schedule calendar's day cell and .info-tip--left-anchor sits on two rows of the environment
# editor. A first grep of ours missed them too - its output was cut short after the stylesheet's own
# hits. A review's "zero call sites" is a grep to repeat, not a fact to act on; the rules stay.
chk("the two tooltip classes the review called dead keep their rules, because they are used",
    ".card-error-tip::after" in css and ".info-tip--left-anchor::after" in css
    and "card-error-tip" in read("components/ScheduleCalendarModal.tsx")
    and read("components/EnvironmentEditPanel.tsx").count("info-tip--left-anchor") == 2,
    "removing a rule its call sites rely on moves bubbles off their rows")
chk("  the schedule form no longer portals a component that portals itself",
    "createPortal" not in sched, "Modal portals to <body> on its own")

print("\n4) THE STYLESHEET SAYS WHERE THINGS ARE, AND ITS NOTES ARE CURRENT (C26)")
chk("index.css opens with a section index", "WHERE THINGS ARE" in css_raw,
    "1,900 lines with no index")
chk("  the off-screen-cards note no longer claims the Catalog keeps every card rendered",
    "USED TO keep all 1,147 cards" in css_raw and "That is what useWindowedRows is now" in css_raw,
    "the premise stopped being true when the grids windowed")
chk("  the cascade note no longer describes per-place caps",
    "caps at 40 chips rather than 200" not in css_raw and "ONE cap everywhere" in css_raw,
    "one --cascade-cap variable replaced them")
chk("  the pill-ground note no longer rests on an override that was removed",
    "since the queue card overrides it" not in css_raw,
    "the override went on the owner's decision; the rationale outlived it")

print("\n5) ONE COMPLETION EFFECT, SEEDED SAFELY (C28)")
refs = re.findall(r"const (wasPhase\w*) = useRef([^\n]*)", app)
chk("one phase ref serves both kinds of run", [n for n, _ in refs] == ["wasPhase"], refs)
chk("  seeded undefined, not with the current phase",
    "useRef<typeof progress.phase | undefined>(undefined)" in app,
    "seeding from progress.phase makes the first observed transition look like a live edge")
chk("  both edges are still tested, in one effect",
    "const editMode = editVerificationEnabled || progress.editRoundFollows" in app
    and "prevPhase === 'main' || prevPhase === 'draining'" in app
    and "prevPhase === 'edit_running' || prevPhase === 'edit_draining'" in app
    and app.count("wasPhase.current = progress.phase") == 1,
    "the fold must keep every announcement, not just the code size")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
