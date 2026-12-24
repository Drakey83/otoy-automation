"""The Unpublished pill: present in both pill rows, NARROWS rather than replaces, and is
absent where it could only ever return nothing.

Asked for by pointing at two screenshots — the Catalog's category row and the Add Models
to Queue row — with a box drawn after A2A in each.

Every other pill in that row answers "what does this model DO", and exactly one can be
selected because a model has one type. Unpublished is a different question: "is it live on
the site yet". A model is both at once — 79 unpublished in Development, and every one of them
is also a T2I or a V2V. So the pill TOGGLES alongside the type filter:

    ALL + Unpublished  -> all of them, which is what a plain tenth pill would have given
    T2V + Unpublished  -> the unpublished video models, which a plain tenth pill could not give

Nothing is lost and the simple case behaves as it looks.

The last section is the one that matters most and is the least obvious. Tailwind builds CSS by
SCANNING SOURCE for complete class strings. A class assembled at runtime — `border-${type}` —
generates no CSS at all, silently: the pill renders, the colour is simply absent. PillBar's own
comment says so in as many words. Reading the source cannot catch that; only reading the BUILT
stylesheet can.
"""
import glob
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


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


def code_only(text):
    """Executable lines only — no // comments, no /* */ blocks. A test that matches the
    comment EXPLAINING a rule reports the rule as kept when it is not."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("//"))


pill = code_only(read("frontend/src/components/PillBar.tsx"))
store = code_only(read("frontend/src/pages/Catalog.tsx"))
addp = code_only(code_only(read("frontend/src/components/AddModelsPanel.tsx")))

print("1) the pill exists, in the shared row component")
chk("PillBar takes a toggle handler", "onToggleUnpublished" in pill)
chk("and an on/off state", "unpublishedOn" in pill)
# SPELLED OUT, not abbreviated. The type codes are shortened because they are a set of nine
# identical-looking things; this is not one of them, and "UNPUB" read as a tenth code the
# reader had failed to learn. User-reported.
chk("it renders the label the user asked for", '>Unpublished<' in pill,
    "the pill is the only one with room to be a word, and it is a different kind of thing")
chk("and not the old abbreviation", '>UNPUB<' not in pill)
chk("only when a caller supplies the handler", "onToggleUnpublished &&" in pill,
    "a caller with no use for it should get the row exactly as it was")
chk("it is a toggle, not a radio", "aria-pressed" in pill,
    "it does not replace the type selection, so it must not read as one of the type pills")

print("\n2) it is in BOTH rows — the two places pointed at")
for label, src in (("Catalog", store), ("Add Models to Queue", addp)):
    chk(f"{label} passes the toggle to PillBar", "onToggleUnpublished=" in src)
    chk(f"{label} passes the state", "unpublishedOn=" in src)

print("\n3) it NARROWS on top of the type, it does not replace it")
for label, src in (("Catalog", store), ("Add Models to Queue", addp)):
    # Both lines must survive together: the type filter, and a SEPARATE unpublished filter.
    has_type = re.search(r"if \(typeFilter\) list = list\.filter", src)
    has_unpub = re.search(r"if \(unpubActive\) list = list\.filter\(m => m\.unpublished\)", src)
    chk(f"{label} still filters by type", bool(has_type))
    chk(f"{label} filters unpublished separately", bool(has_unpub),
        "folded into the type filter, T2V + Unpublished could not both apply")
    if has_type and has_unpub:
        chk(f"{label} applies them in sequence, so both can be on",
            has_type.start() < has_unpub.start())
    # A stale memo is the classic way a filter looks wired but never re-runs.
    chk(f"{label} re-runs the filter when the toggle changes",
        re.search(r"\}, \[[^\]]*unpubActive[^\]]*\]\)", src) is not None,
        "left out of the dependency list, the toggle changes nothing on screen")

print("\n4) the heading tells the truth when both are on")
chk("the Catalog heading names the status too", "· Unpublished" in read("frontend/src/pages/Catalog.tsx"),
    'a heading reading only "Text to Video" while hiding 172 of them is a lie by omission')

print("\n5) THE TAILWIND TRAP — the colour must exist in the BUILT stylesheet")
# PillBar's own comment: "Every possible resolved class string must exist here as a literal —
# Tailwind's scanner only recognizes complete strings in source, not ones built at runtime."
chk("the active class is a complete literal in source",
    "'border-unpublished bg-unpublished/20 text-unpublished'" in pill,
    "assembled at runtime, Tailwind generates nothing and the pill has no colour")

css_files = sorted(glob.glob(os.path.join(BASE, "_ui", "assets", "*.css")))
chk("a built stylesheet was found", bool(css_files),
    "run build.bat — this check is the only one that can see a silently-missing class")
if css_files:
    css = "\n".join(io.open(f, encoding="utf-8", errors="replace").read() for f in css_files)
    chk("the deployed CSS really defines the unpublished colour",
        "--color-unpublished" in css)
    for cls in ("border-unpublished", "text-unpublished"):
        chk(f"and the .{cls} utility was generated", cls in css,
            "present in source but absent here = Tailwind never saw the literal")
    # The tan is shared with the badge on the cards on purpose: the pill and the badge are
    # the same fact, so a divergence here would be two colours for one meaning.
    chk("the badge uses the same colour token",
        "text-unpublished" in read("frontend/src/components/UnpublishedBadge.tsx"))

print("\nABSENT WHERE IT COULD ONLY RETURN NOTHING")
# Production has 0 unpublished models; Development has 124 and Beta-Prod 78. A pill that can
# only ever empty the grid is worse than no pill, so both callers hide it — read from the
# catalog rather than by naming environments, so it stays right on its own.
# ONE HOOK HOLDS THE RULE FOR BOTH ROWS (C23, 2026-09-11): useUnpublishedFilter reads the
# catalogue, gates the filter, and hands each page the same names. The two pages carried the
# block twice, comment and all; a rule kept in two places is a rule that drifts.
hook = code_only(read("frontend/src/hooks/useUnpublishedFilter.ts"))
chk("the hook asks the catalog whether this environment has any",
    "models.some(m => m.unpublished)" in hook,
    "naming the environments would go stale the moment Production gets one")
# THE TRAP, and it is the reason there is a second name at all. Turn the filter on in
# Development, switch to Production: the pill disappears but the state stays true. If the
# FILTER read that raw state, every model would vanish with no visible control left to
# turn it back off. Gating the filter too means the switch simply drops it.
chk("the hook gates the FILTER, not only the pill",
    "const unpubActive = envHasUnpublished && unpubOnly" in hook,
    "hiding the control while the filter stays live strands the user on an empty grid")
for label, path in (("Catalog", "frontend/src/pages/Catalog.tsx"),
                    ("Add Models to Queue", "frontend/src/components/AddModelsPanel.tsx")):
    src = code_only(read(path))
    chk(f"{label} takes its state from the hook", "useUnpublishedFilter(models)" in src,
        "a page with its own copy of the block is the duplication coming back")
    chk(f"{label} withholds the handler, which is what removes the pill",
        "onToggleUnpublished={envHasUnpublished ?" in src,
        "PillBar renders the pill only when it is given a handler")
    chk(f"{label} never filters on the raw toggle state, and keeps no copy of the test",
        "if (unpubOnly)" not in src and "models.some(m => m.unpublished)" not in src,
        "that is the ungated read the hook exists to prevent - or a second copy of it")

print("\nAN EMPTY RESULT SAYS WHY IT IS EMPTY")
# Reported as a bug and it was not one: the panel only offers models that are NOT queued, and
# all 124 unpublished dev models were already queued. "No models available to add." is true
# and explains nothing, so a filter working perfectly read as a broken one.
add = read("frontend/src/components/AddModelsPanel.tsx")
chk("the empty state is computed, not a fixed string", "emptyReason" in add)
chk("it names the queue as the cause",
    "already in the queue" in add,
    "the whole point is distinguishing 'nothing matches' from 'you already queued them all'")
chk("it distinguishes the unpublished case specifically",
    "Every unpublished" in add)
chk("and a search that matches nothing says so",
    "Nothing matches" in add)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
