"""The two discovery safeguards that stop a bad read destroying the catalogue.

BOTH OF THESE EXIST BECAUSE OF A REAL LOSS, both are pure data functions taking plain
dictionaries, and neither had a single test.

FAVOURITES. The write is MEMBERSHIP-BASED: every model not in the scraped set is set to
favorited=False, so a scrape that under-reads does not lose a little, it wipes the lot. And the
scrape does under-read — it returned zero on six occasions in the retained logs. The one that
happened during a sync was refused by this guard. The four during discovery wrote favorited=false
to every model, saved, and printed "Done! 0 errors". The dev catalogue was watched going 9 -> 0
-> 9 across three runs ninety seconds apart with nobody touching a star.

What that costs is not cosmetic: a scheduled "Favourites" run resolves its queue from this flag
when it fires, so a favourites run after a bad discovery executes ZERO models and reports
success.

HIDING. "Hidden" means "not in the site list I just read", so an incomplete read makes a whole
tail of live models look missing. Genuine removals between runs are a handful; a partial read
looks like hundreds.

WHY THESE ARE WORTH TESTING RATHER THAN READING. Both are a THRESHOLD — half the previous rows,
ninety percent of the catalogue, a cap of thirty or three percent. A threshold is exactly the
thing a source check cannot verify: the comparison can be inverted, off by one, or measured in
the wrong unit, and the code still contains all the right names. The favourites guard had that
last fault once already — it compared scraped NAMES against existing ROWS, and one name can own
four rows, so a healthy scrape scored 6 against 9 and looked like a failure.
"""
import copy
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")          # MUST precede the import or a browser window opens

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import discover_models as D                                            # noqa: E402

# Nothing here may touch the real catalogue on disk. Both functions save when they act, and the
# app is one folder away — a test that writes there would edit the user's own model list.
saved = []
D.save_discovered = lambda *a, **k: saved.append(True)
D._stop_requested = lambda: False


def catalogue(favourited_rows, plain_rows=0):
    """A catalogue where several ROWS can share one platform_name — the shape that broke the
    first version of the guard, since one scraped name can own four rows."""
    models = []
    for i in range(favourited_rows):
        models.append({"name": f"Fav {i} [T2V]", "platform_name": f"Fav {i // 4}",
                       "favorited": True})
    for i in range(plain_rows):
        models.append({"name": f"Plain {i} [T2I]", "platform_name": f"Plain {i}",
                       "favorited": False})
    return {"models": models}


def favourited(cat):
    return sum(1 for m in cat["models"] if m.get("favorited"))


print("1) A HEALTHY SCRAPE IS APPLIED")
cat = catalogue(9, plain_rows=20)
names = {m["platform_name"] for m in cat["models"] if m["favorited"]}
D._apply_favorited_scrape_guarded(cat, names, rows_before=9)
chk(f"the nine favourites survive a scrape that found them all ({favourited(cat)})",
    favourited(cat) == 9,
    "a healthy scrape must still be written, or the flag freezes forever")

# ...and a genuine un-favourite still lands. A guard that never lets anything through is the
# same bug from the other side.
cat = catalogue(9, plain_rows=20)
keep = {m["platform_name"] for m in cat["models"] if m["favorited"]} - {"Fav 0"}
D._apply_favorited_scrape_guarded(cat, keep, rows_before=9)
chk(f"un-starring a model still takes effect ({favourited(cat)} left of 9)",
    favourited(cat) == 5,
    "Fav 0 owns four rows; removing that one name should clear exactly those four")


print("\n2) AN UNDER-READING SCRAPE IS REFUSED")
# THE MEASURED BUG, reproduced: a scrape that comes back empty must not be believed.
cat = catalogue(9, plain_rows=20)
D._apply_favorited_scrape_guarded(cat, set(), rows_before=9)
chk(f"an empty scrape leaves all nine alone ({favourited(cat)})", favourited(cat) == 9,
    "this is the exact write that took the dev catalogue 9 -> 0, saved it, and reported "
    "'Done! 0 errors'")

cat = catalogue(9, plain_rows=20)
D._apply_favorited_scrape_guarded(cat, {"Fav 0"}, rows_before=9)   # 4 rows of 9 — under half
chk(f"so does one that found under half ({favourited(cat)})", favourited(cat) == 9,
    "4 rows against 9 is the shape of a partial scroll, not of somebody un-starring five")

cat = catalogue(9, plain_rows=20)
D._apply_favorited_scrape_guarded(cat, None, rows_before=9)
chk(f"a scrape that failed outright changes nothing ({favourited(cat)})", favourited(cat) == 9)

# A STOP MID-SCRAPE IS NOT AN ANSWER — the scroll loop breaks and returns what it had, so a
# cancelled scrape looks exactly like a small one.
cat = catalogue(9, plain_rows=20)
D._stop_requested = lambda: True
D._apply_favorited_scrape_guarded(cat, set(), rows_before=9)
D._stop_requested = lambda: False
chk(f"a cancelled scrape is not persisted ({favourited(cat)})", favourited(cat) == 9)


print("\n3) BUT THE GUARD DOES NOT SEIZE UP ON A SMALL CATALOGUE")
# Below five rows the guard steps aside on purpose: with two favourites, "under half" is one,
# and refusing there would make un-starring impossible for anybody with a short list.
cat = catalogue(2)
D._apply_favorited_scrape_guarded(cat, set(), rows_before=2)
chk(f"with only two favourites, un-starring both is allowed ({favourited(cat)})",
    favourited(cat) == 0,
    "a guard that never yields is a feature nobody can use")


print("\n4) HIDING IS REFUSED WHEN THE SITE READ CAME BACK SHORT")
def pairs(n, offset=0):
    return {(f"Model {i}", "T2V") for i in range(offset, offset + n)}


def rows_for(ps):
    return {p: {"name": p[0], "type": p[1], "hidden": False} for p in ps}


ours = pairs(1000)
by_pair = rows_for(ours)
cat = {"models": list(by_pair.values())}

# A read that returned a third of the catalogue is a partial scroll, not 660 deletions.
missing, hidden = D._hide_models_the_site_no_longer_lists(cat, ours, pairs(340), by_pair)
chk(f"a third-length read hides nothing ({hidden} hidden of {len(missing)} that looked missing)",
    hidden == 0,
    "hiding on a partial read takes a tail of live models out of every list and count")

# A full-length read with an implausible number missing is the same doubt from another angle.
ours = pairs(1000)
by_pair = rows_for(ours)
cat = {"models": list(by_pair.values())}
site = pairs(940) | pairs(60, offset=5000)      # right size, but 60 of ours absent
missing, hidden = D._hide_models_the_site_no_longer_lists(cat, ours, site, by_pair)
chk(f"a full-length read with 60 missing still hides nothing ({hidden})", hidden == 0,
    "the cap is 3% or thirty, whichever is larger — 60 removals between two runs is not real")


print("\n4b) ONE HIDING GUARD, AND THE ARITHMETIC THAT LETS IT BE ONE")
# THERE USED TO BE TWO, and the second could never be the deciding vote. The refusal read
#
#     if not _read_ok or len(extra_in_ours) > _hide_cap:
#
# where _read_ok asked whether the site list came back at least 90% the size of ours.
# Switching it permanently True changed nothing this suite could observe, by arithmetic:
# extra_in_ours is our_pairs minus site_pairs, so satisfying a cap of 3% means the read
# already held 97% of ours - comfortably over 90%. A read short enough to fail the length
# test always leaves far more than the cap looking missing, so the cap fired first, every
# time. Deleted on the owner's call, 19 August.
#
# IT WAS ONLY UNREACHABLE WHILE THE CAP STAYS SMALL, so that assumption is asserted here
# rather than left standing as a line that cannot run. Raise the cap past the length test's
# own margin and the deleted term starts mattering - and this goes red and says to put it
# back. A check that fails when the assumption breaks is worth more than code that cannot
# execute.
_disc = io.open(os.path.join(BASE, "discover_models.py"), encoding="utf-8").read()
_frac = re.search(r"_HIDE_CAP_FRACTION = ([0-9.]+)", _disc)
chk("the hide cap is a named fraction", bool(_frac),
    "the cap is a bare literal again, so nothing can check the assumption that follows")
chk("  and the deleted guard really is gone", "_read_ok = " not in _disc,
    "the read-length guard is still there, so this section describes something that exists")
if _frac:
    _f = float(_frac.group(1))
    chk("  and the cap is small enough that a short read still trips it "
        "(%.0f%% against a 10%% margin)" % (_f * 100), _f < 0.10,
        "the cap now allows more missing models than a ten-percent-short read produces, so "
        "the read-length guard deleted as unreachable would start carrying real weight - "
        "restore it, or lower the cap")
    chk("  and the floor of thirty is still there", "max(30," in _disc,
        "a small catalogue gets a cap of almost nothing and hides models on ordinary churn")
ours = pairs(1000)
by_pair = rows_for(ours)
cat = {"models": list(by_pair.values())}
short_read = pairs(500)
_missing, _hidden = D._hide_models_the_site_no_longer_lists(cat, ours, short_read, by_pair)
chk(f"a short read is refused ({_hidden} hidden of {len(_missing)} missing)", _hidden == 0)
chk("  ...but it is the CAP doing the refusing, not the read-length test",
    len(_missing) > max(30, int(0.03 * len(ours))),
    f"{len(_missing)} missing against a cap of {max(30, int(0.03 * len(ours)))} — if this ever "
    f"stops being true the read-length test starts carrying real weight and needs its own case")


print("\n5) AND A GENUINE REMOVAL IS STILL HIDDEN")
# The other half of the same decision. A guard that hides nothing, ever, leaves the catalogue
# full of models the site has actually dropped — and every one of them fails on the next run.
ours = pairs(1000)
by_pair = rows_for(ours)
cat = {"models": list(by_pair.values())}
site = {p for p in ours if p[0] not in ("Model 3", "Model 7")}
missing, hidden = D._hide_models_the_site_no_longer_lists(cat, ours, site, by_pair)
chk(f"two models the site really dropped are hidden ({hidden})", hidden == 2,
    f"looked missing: {sorted(missing)}")
chk("  and they are HIDDEN, not deleted",
    all(p in by_pair for p in (("Model 3", "T2V"), ("Model 7", "T2V")))
    and by_pair[("Model 3", "T2V")]["hidden"] is True,
    "the profile has to stay — it un-hides itself the moment the site lists it again")
chk("  and everything else is left alone",
    sum(1 for r in by_pair.values() if r["hidden"]) == 2)
chk("  and the change was written to disk", bool(saved),
    "hiding in memory only means the next run rediscovers them all")


print("\n5b) COLLAPSING DUPLICATES LOSES NOTHING")
# The same model can end up stored twice under names differing only by trailing whitespace —
# 'FLUX.2 [Pro] ' and 'FLUX.2 [Pro]'. Collapsing them is easy; collapsing them without dropping
# a star or un-queuing something is the part worth checking, because the survivor is chosen by a
# sort and the flags are folded in by hand.
# THE LOSING COPY HAS TO CARRY THE STAR, or this proves nothing. The survivor is chosen by a
# sort on (visible, active, favorited, settings) — so if the starred copy also wins the sort, it
# keeps its own star and the fold-in line never runs. My first fixture did exactly that and the
# mutation that deletes the fold sailed through. Here the survivor wins on ACTIVE and the star
# belongs to the one being discarded, which is the only arrangement that exercises it.
dupes = {"models": [
    {"name": "FLUX.2 [Pro] ", "platform_name": "FLUX.2 [Pro] ", "type": "T2I",
     "active": True,  "favorited": False, "hidden": False, "settings": []},
    {"name": "FLUX.2 [Pro]",  "platform_name": "FLUX.2 [Pro]",  "type": "T2I",
     "active": False, "favorited": True,  "hidden": False, "settings": [1, 2, 3]},
    {"name": "Kling v3", "platform_name": "Kling v3", "type": "T2V",
     "active": False, "favorited": False, "hidden": False, "settings": []},
]}
removed = D._dedupe_catalog(dupes)
survivors = dupes["models"]
chk(f"the duplicate pair becomes one entry ({len(survivors)} rows, {removed} removed)",
    len(survivors) == 2 and removed == 1)
flux = next((m for m in survivors if "FLUX" in m["name"]), None)
chk("  the survivor keeps the star from one copy", bool(flux and flux["favorited"]),
    "a star on the copy that loses is a star the user set and we threw away")
chk("  and the queue place from the other", bool(flux and flux["active"]),
    "the two copies disagreed; the survivor has to inherit both")
chk("  and it is visible", bool(flux and not flux["hidden"]),
    "keeping the hidden flag would make a live model vanish from every list")
# AND A SECOND UNREACHABLE LINE, found the same way as the read-length one above. The fold
# includes `if not other.get("hidden"): primary["hidden"] = False` — but "visible" is the FIRST
# key in the sort that picks the survivor, so a visible copy always wins. The primary is
# therefore already visible whenever any copy is, and that line can never change anything.
# Deleting it passes every check here, and would pass any check that could be written, because
# reaching it needs a state the sort makes impossible. Recorded, not tested around.
chk("  and its name is tidied", bool(flux and flux["name"] == flux["name"].strip()),
    f"{flux['name']!r} — leaving the whitespace means it duplicates again next run")
chk("  the unrelated model is untouched",
    any(m["name"] == "Kling v3" for m in survivors))

# IDEMPOTENT, because it runs at the end of every scan. A second pass that keeps "fixing"
# things would churn the file and, worse, suggest the first pass had not worked.
again = D._dedupe_catalog(dupes)
chk(f"running it twice changes nothing the second time ({again} removed)", again == 0,
    "it runs after every scan — a pass that never settles rewrites the catalogue forever")


print("\n6) THE SMALL PARSERS, which nothing had ever called either")
chk("a display name keeps its own words", D._clean_name("Kling Video v3 [Pro]").strip() != "")
chk("  and an empty one does not crash", isinstance(D._clean_name(""), str))
chk("a text-to-video url reads as T2V", D.url_to_type_code("/text-to-video") == "T2V",
    repr(D.url_to_type_code("/text-to-video")))
chk("  an image-to-video one as I2V", D.url_to_type_code("/image-to-video") == "I2V",
    repr(D.url_to_type_code("/image-to-video")))
# A NEW PAGE TYPE GETS A CODE RATHER THAN AN ERROR, and that is deliberate: the site adds
# categories, and discovery has to carry on with a usable short name rather than refusing. I
# first asserted that an unrecognised path returned nothing and it returned 'WHAT' — my
# assertion was wrong, not the code. The real contract is that it always produces something,
# and that an X-to-Y path produces the X2Y form even when it has never been seen before.
chk("a brand-new '-to-' page type is derived, not rejected",
    D.url_to_type_code("/image-to-3d") == "I23D", repr(D.url_to_type_code("/image-to-3d")))
chk("  and a path with no '-to-' still yields a short usable code",
    D.url_to_type_code("/upscaling").isalnum() and 0 < len(D.url_to_type_code("/upscaling")) <= 4,
    repr(D.url_to_type_code("/upscaling")))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
