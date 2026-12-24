"""A scan must never silently un-star every model.

THIS ONE IS MEASURED, not theorised. The catalog's `favorited` flag is written by two paths
that run the SAME ~90-line scrape of the model picker — one in a Popular & Favourites sync, one
at the end of a catalog scan. The scrape logic in the two is character-identical. The CALLERS
are not: sync refuses an implausible result, discovery applied it unconditionally.

The write is MEMBERSHIP-BASED — every model not in the scraped set is set to favorited=False —
so an under-read does not lose a little, it wipes the lot. And the scrape does under-read.
Across the retained logs it returned 0 on six separate occasions:

  * the one during a sync was refused, by the guard sync already has:
        [Favorites] scrape found only 0 vs 36 already favorited — likely incomplete;
        keeping existing favorites this run
  * the four during discovery each wrote favorited=false to every model, saved the catalog,
    and printed  "Done!  0 new models added, 0 hidden, 0 restored, 0 errors".

The dev catalog was observed going 9 -> 0 -> 9 across three discovery runs ninety seconds apart
with nobody touching a star.

WHAT IT COSTS. run_scheduled resolves a "Favorites" queue from this flag at fire time, so a
scheduled favourites run firing after a bad discovery run executes ZERO models and reports
success. That is the worst shape a failure can take here: nothing runs and nothing complains.

ROWS ON BOTH SIDES. A scraped name can expand to several catalog rows — on the live dev catalog
9 favorited rows collapse to 6 platform_names, with "XAI - Grok Imagine (Edit)" alone owning 4.
Comparing 6 scraped names against 9 existing rows compares different units and mis-calibrates
the trigger, so the scrape is projected onto rows before anything is judged.

The fixture below is that exact real shape.
"""
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import discover_models as D  # noqa: E402

# The live dev shape: 9 favorited rows, 6 distinct site names, one name owning 4 rows.
NAMES = ["XAI - Grok Imagine (Edit)", "XAI - Grok Imagine", "LTX 2.3 : 22B (Reference)",
         "Kling Video o3 [Pro] Edit", "Kling Video v3 [Pro] Motion Control", "Veed - Lipsync"]
ROWS = ([{"name": f"XAI - Grok Imagine (Edit) [{t}]", "platform_name": NAMES[0]}
         for t in ("V2V", "I2V", "I2I", "T2V")]
        + [{"name": n, "platform_name": n} for n in NAMES[1:]]
        + [{"name": "Some Other Model", "platform_name": "Some Other Model"}])
ALL_SIX = set(NAMES)


def catalog(starred):
    models = [dict(r) for r in ROWS]
    for m in models:
        m["favorited"] = m["platform_name"] in starred
    return {"models": models}


def starred_rows(c):
    return sum(1 for m in c["models"] if m.get("favorited"))


def apply(scraped, starting=ALL_SIX):
    c = catalog(starting)
    before = starred_rows(c)
    D._apply_favorited_scrape_guarded(c, scraped, before)
    return before, starred_rows(c)


print("1) BEHAVIOUR — the measured failures, and the cases that must still get through")
b, a = apply(ALL_SIX)
chk("a healthy scrape applies (6 names -> 9 rows, unchanged)", (b, a) == (9, 9), f"{b} -> {a}")

b, a = apply(set())
chk("THE MEASURED WIPE: a scrape of 0 is REFUSED, not written", (b, a) == (9, 9),
    f"{b} -> {a} — this is the run that printed 'Done!  0 errors' having un-starred everything")

b, a = apply({"Veed - Lipsync"})
chk("a severe under-read (1 of 6) is refused", (b, a) == (9, 9), f"{b} -> {a}")

b, a = apply(ALL_SIX - {"Veed - Lipsync"})
chk("A GENUINE UN-STAR STILL APPLIES", (b, a) == (9, 8), f"{b} -> {a} — a guard that refuses "
    "real changes is just a different way of being wrong")

b, a = apply(ALL_SIX - {"Veed - Lipsync", "Kling Video o3 [Pro] Edit"})
chk("un-starring two of six still applies", (b, a) == (9, 7), f"{b} -> {a}")

# The 4-row name is the one that makes name-counting wrong: losing it alone drops 4 rows.
b, a = apply(ALL_SIX - {"XAI - Grok Imagine (Edit)"})
chk("losing the 4-row family is judged on ROWS (9 -> 5, above half, so applied)",
    (b, a) == (9, 5), f"{b} -> {a}")

c = catalog(ALL_SIX)
D._apply_favorited_scrape_guarded(c, None, starred_rows(c))
chk("a scrape that failed outright changes nothing", starred_rows(c) == 9)

print("\n2) the guard does not fire on a small, legitimate favourites list")
# Below the >= 5 floor there is no reliable baseline to judge against, so the write goes
# through — same rule sync uses. Otherwise a user with two favourites could never clear them.
b, a = apply(set(), starting={"Veed - Lipsync", "XAI - Grok Imagine"})
chk("with only 2 starred, a scrape of 0 is applied", (b, a) == (2, 0), f"{b} -> {a}")

print("\n3) a Stop mid-scrape is not an answer")
# The scroll loop breaks on the stop flag and STILL returns what it had, so a cancelled scrape
# is indistinguishable from a small one by size alone.
_real = D._stop_requested
try:
    D._stop_requested = lambda: True
    b, a = apply(ALL_SIX - {"Veed - Lipsync"})
    chk("a partial set from a cancelled scrape is not persisted", (b, a) == (9, 9),
        f"{b} -> {a} — it breaks out of the scroll and returns what it had so far")
finally:
    D._stop_requested = _real

print("\n4) the shape that made this possible")
src = io.open(os.path.join(BASE, "discover_models.py"), encoding="utf-8").read()
chk("the scan's apply goes through the guard",
    "_apply_favorited_scrape_guarded(discovered, fav_set, _fav_rows_before)" in src)
chk("no unguarded membership write is left",
    'm["favorited"] = nm in fav_set' not in src,
    "that line sets every model it did not see to false")
chk("the baseline is read BEFORE the verification pass",
    src.index("_fav_rows_before = sum(") < src.index("catalog_verification = await verify_catalog_deep"),
    "verify_catalog_deep writes its own favorited reading, so a baseline taken after it "
    "measures an already-decayed count and the guard compares bad against bad")
chk("and outside the cancelled check, so it is always defined",
    src.index("_fav_rows_before = sum(") < src.index("catalog_verification = None"))
sync = io.open(os.path.join(BASE, "sync_popular_favorites.py"), encoding="utf-8").read()
chk("the sync still has its own guard, which is where this rule came from",
    "keeping existing favorites this run" in sync)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
