"""A 3D card gets its render, or the icon — never a blank square for the rest of the run.

REPORTED THREE TIMES, the last with arrows drawn at half a grid of them: "you keep saying that
you are fixing these no thumbnail Complete issue but it keep popping up, IT NEEDS FIXED!!", then
"this one shows a zip file icon on the website, what happened to falling back to icons?", then
"so many no icon cards".

ALL THREE WERE THE SAME TWO FAULTS.

  the render was asked for once     The site draws a mesh render a few SECONDS after the job
                                    finishes, and the app asked at the moment it finished. It
                                    now asks again at 8, 15, 30 and 60 seconds.
  the icon waited for the whole run The card's fallback existed and was gated on the RUN being
                                    over — which followed a real instruction, "I only want to
                                    see that as a very last resort", but per-run is the wrong
                                    grain: a card confirmed ten minutes into a two-hour run sat
                                    blank for the remaining hour and fifty.

AND THEN THE THIRD REPORT, card by card, which showed the third fault: "this should work" on
five blank cards in a row, and on a sixth "this is the only one that should be a zip or a 3d
icon". The app was deciding by CONTAINER — a hand-kept list of formats it believed the site
never renders — and the list was wrong. Proven wrong from one run's own data: Tripo3d h3.1
returns an FBX and has a render; Tripo3d h3.1 (t2-3d) returns an FBX and has none.

WHAT THE SITE ACTUALLY DOES, read off its own history page an hour after that run finished:

    data:image/jpeg;base64,...          it has a render
    /placeholder.svg?type=mesh&id=...   it has NOT drawn one — and does not draw one on its
                                        own; seven were still placeholders an hour later
    /mediainfo/zip-image.png            it shows a FILE ICON for this container, and offers
                                        Download instead of View Mesh

And pressing the tile's own "Click to View Mesh" makes it draw one: four of six placeholders
became real renders within a minute of being opened once. So the app asks the site which of the
three it is, and opens the mesh when the answer is "none yet" — the same thing a person does.

This suite pins those three states and what each one leads to, because that is the part of the
fix which is a claim about the site rather than about the app.
"""

import asyncio
import io
import os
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


import oa_dashboard as D                                                 # noqa: E402
import oa_watcher as W                                                   # noqa: E402


class Dash:
    """Just enough dashboard to see what the card would be told."""

    def __init__(self, note=None, thumb=None):
        self.results = {"M": {"status": "success"}}
        self.edit_results = {}
        if note:
            self.results["M"]["thumbnail_note"] = note
        if thumb:
            self.results["M"]["local_thumb"] = thumb
        self.saves = 0

    def _save_log(self, *a, **k):
        self.saves += 1

    mark_no_thumbnail = D.Dashboard.mark_no_thumbnail
    set_local_thumb = D.Dashboard.set_local_thumb


print("1) THE FLAG THE CARD READS CAN BE SET FOR ONE MODEL, NOT ONLY AT THE END OF A RUN")
d = Dash()
d.mark_no_thumbnail("M", "the site returned a zip archive")
chk("it is recorded on the card", d.results["M"].get("no_thumbnail") is True, d.results["M"])
chk("  with the reason in plain words",
    "zip archive" in (d.results["M"].get("thumbnail_note") or ""), d.results["M"])
chk("  and it was saved, or the interface never sees it", d.saves == 1)

# A PICTURE ALWAYS BEATS THE FLAG. Being wrong about this must cost an icon that gets replaced,
# never a render that gets thrown away.
d = Dash(thumb="/_thumb_cache/x.jpg")
d.mark_no_thumbnail("M", "anything")
chk("a card that already has a render is left alone",
    d.results["M"].get("no_thumbnail") is None and d.results["M"]["local_thumb"],
    d.results["M"])
chk("  and an unknown model is not invented", Dash().mark_no_thumbnail("nope", "x") is None)

print()
print("2) THE SITE'S ANSWER IS READ OFF THE TILE, using the site's own strings")
# EVERY STRING BELOW WAS COPIED OUT OF THE REAL PAGE on 21 August, not invented. This is the
# check that would have caught the fault: the app was deciding from the output FORMAT, and
# the same format appears in two different states here.
for srcs, want, why in (
        (None, None, "no tile on the page at all"),
        (["https://dev.example.com/placeholder.svg?type=mesh&id=937f3828-c1db-46f9-9172"],
         "placeholder", "a mesh with no render — Hyper3d Rodin v2, an FBX"),
        (["https://dev.example.com/placeholder.svg?type=mesh&id=df83b763-a30e-42ae-bc1f"],
         "placeholder", "a mesh with no render — World Labs Marble, a GLB"),
        (["https://dev.example.com/mediainfo/zip-image.png"],
         "file-icon", "Hunyuan World, which the site offers as a download"),
        (["data:image/jpeg;base64," + "Q" * 16000],
         "render", "Tripo3d h3.1 — same FBX format as the placeholder above"),
        (["data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="],
         "waiting", "a tiny inline placeholder is not a render"),
        ([], "waiting", "a tile that has not loaded its picture yet")):
    got = D.what_the_tile_is_showing(srcs)
    chk("   %-11s  %s" % (str((got or {}).get("state") if got else None), why),
        ((got or {}).get("state") if got else None) == want,
        "expected %r" % want)
chk("   and a file icon says WHICH kind, so the card can say so too",
    (D.what_the_tile_is_showing(["/mediainfo/zip-image.png"]) or {}).get("kind") == "zip")

print()
print("3) THE SITE'S OWN THREE ANSWERS EACH LEAD SOMEWHERE DIFFERENT")
tried = []
nudged = []


def capture_that_sees(state, kind=None, succeed_after=None):
    """A capture that reports what the tile is showing, the way the real one does."""
    async def cap(page, dashboard, name, search_name, queue_id, phase="main", saw=None):
        tried.append(state)
        if isinstance(saw, dict):
            saw.clear()
            saw["state"] = state
            if kind:
                saw["kind"] = kind
        if succeed_after is not None and len(tried) > succeed_after:
            dashboard.set_local_thumb(name, "/_thumb_cache/late.jpg", phase=phase)
            return True
        return False
    return cap


async def records_the_nudge(page, gid, search_hint=None, hold_s=20):
    nudged.append(gid)
    return True


_real = W.capture_mesh_thumbnail_now
_real_waits = W._MESH_RENDER_WAITS_S
_real_nudge = W.nudge_the_site_to_draw_it
_real_page = W._mesh_page
_real_gid = W.generation_id_for


async def _no_page(page):
    return page


W._mesh_page = _no_page
W.generation_id_for = lambda *a, **k: "gen-1"
W.nudge_the_site_to_draw_it = records_the_nudge
# SHORTENED so the waiting cases can be exercised without the suite taking two minutes. The
# real numbers are checked as numbers in section 4.
W._MESH_RENDER_WAITS_S = (0, 0, 0, 0)
try:
    print("   a FILE ICON stops everything at once — no waiting, no viewer")
    tried.clear(); nudged.clear()
    d = Dash()
    W.capture_mesh_thumbnail_now = capture_that_sees("file-icon", kind="zip")
    got = asyncio.run(W._keep_after_the_mesh_render(None, d, "M", "M", "job", "main"))
    chk("     it gives up on the first look", got is False and len(tried) == 1,
        "%d look(s) — the site offers Download rather than View Mesh for these, so waiting "
        "only keeps the card blank" % len(tried))
    chk("     it never opens the viewer", nudged == [], nudged)
    chk("     and the card is told, in the site's own terms",
        d.results["M"].get("no_thumbnail") is True
        and "zip" in (d.results["M"].get("thumbnail_note") or ""), d.results["M"])

    print("   a PLACEHOLDER is opened in the site's own viewer, then looked at again")
    tried.clear(); nudged.clear()
    d = Dash()
    W.capture_mesh_thumbnail_now = capture_that_sees("placeholder")
    asyncio.run(W._keep_after_the_mesh_render(None, d, "M", "M", "job", "main"))
    chk("     the viewer is opened exactly once", nudged == ["gen-1"], nudged)
    chk("     and it keeps looking afterwards", len(tried) == 4,
        "%d look(s) — opening it and not looking again is the same as never opening it"
        % len(tried))
    chk("     and it says so plainly when there is still none",
        d.results["M"].get("no_thumbnail") is True
        and "viewer was opened" in (d.results["M"].get("thumbnail_note") or ""),
        d.results["M"])

    print("   a render that turns up AFTER the viewer was opened is taken")
    tried.clear(); nudged.clear()
    d = Dash()
    W.capture_mesh_thumbnail_now = capture_that_sees("placeholder", succeed_after=2)
    got = asyncio.run(W._keep_after_the_mesh_render(None, d, "M", "M", "job", "main"))
    chk("     it is used", got is True and d.results["M"].get("local_thumb"), d.results["M"])
    chk("     and the card is not marked as having none",
        d.results["M"].get("no_thumbnail") is None, d.results["M"])

    print("   and the container is NOT what decides — the same FBX both ways")
    for state, expect_nudge in (("placeholder", True), ("file-icon", False)):
        tried.clear(); nudged.clear()
        d = Dash(note="the site returned an FBX 3D model file, which no browser can draw")
        W.capture_mesh_thumbnail_now = capture_that_sees(state, kind="fbx")
        asyncio.run(W._keep_after_the_mesh_render(None, d, "M", "M", "job", "main"))
        chk("     FBX + %-12s -> viewer opened: %s" % (state, expect_nudge),
            bool(nudged) is expect_nudge,
            "the format in the note is being read as the answer again — it was measured wrong "
            "once and cost five cards their picture")
finally:
    W.capture_mesh_thumbnail_now = _real
    W._MESH_RENDER_WAITS_S = _real_waits
    W.nudge_the_site_to_draw_it = _real_nudge
    W._mesh_page = _real_page
    W.generation_id_for = _real_gid

print()
print("4) A RENDER THAT SIMPLY ARRIVES LATE IS TAKEN WITHOUT OPENING ANYTHING")
# The common case, and the cheapest: most GLB results have a render within seconds of the job
# finishing. Nothing should be opened for those.
calls = {"n": 0}


async def captures_on_the_second_go(page, dashboard, name, search_name, queue_id,
                                    phase="main", saw=None):
    calls["n"] += 1
    if isinstance(saw, dict):
        saw.clear()
        saw["state"] = "placeholder"
    if calls["n"] < 2:
        return False
    dashboard.set_local_thumb(name, "/_thumb_cache/late.jpg", phase=phase)
    return True


nudged.clear()
W._mesh_page = _no_page
W.generation_id_for = lambda *a, **k: "gen-1"
W.nudge_the_site_to_draw_it = records_the_nudge
W.capture_mesh_thumbnail_now = captures_on_the_second_go
W._MESH_RENDER_WAITS_S = (0, 0, 0)
try:
    d = Dash(note="the site returned a glTF/GLB 3D model file")
    got = asyncio.run(W._keep_after_the_mesh_render(None, d, "M", "M", "job", "main"))
    chk("the late render is used", got is True and bool(d.results["M"].get("local_thumb")),
        str(d.results["M"]))
    chk("  and the card is not marked as having none",
        d.results["M"].get("no_thumbnail") is None, str(d.results["M"]))
    chk("  and it stopped asking once it had one", calls["n"] == 2, str(calls))
    chk("  and nothing was opened for it", nudged == [],
        "the viewer costs a mesh download, so it must only be used when there is no render")
finally:
    W.capture_mesh_thumbnail_now = _real
    W._MESH_RENDER_WAITS_S = _real_waits
    W.nudge_the_site_to_draw_it = _real_nudge
    W._mesh_page = _real_page
    W.generation_id_for = _real_gid

print()
print("5) THE REAL WAITS ARE GENEROUS BUT FINITE")
waits = W._MESH_RENDER_WAITS_S
chk("there are several of them (%d)" % len(waits), len(waits) >= 3)
chk("  the first is soon (%gs)" % waits[0], waits[0] <= 10,
    "a render that lands in seconds should not wait a minute to be picked up")
chk("  and they end (%gs in total)" % sum(waits), 30 <= sum(waits) <= 300,
    "either too short to catch a slow render, or long enough that the card is blank for "
    "minutes — which is the complaint")

print()
print("6) AND THE HUNT IS WIRED INTO THE MOMENT A 3D RESULT LANDS")
src = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
# INSIDE THE FUNCTION THAT LANDS A RESULT, not the first mention in the file. The retry helper
# is defined above that call site and mentions the same name, so an index() from the top of the
# file lands in the helper and reads its own body — a check that would pass however the caller
# was wired.
_fn = src.index("async def find_and_record_the_picture(")
i = src.index("capture_mesh_thumbnail_now(", _fn)
# AS FAR AS THE NEXT STATEMENT AFTER IT, rather than a fixed number of characters. The first
# window was 900 and ended inside the comment explaining the fix, so a correctly wired caller
# read as an unwired one.
around = src[i:src.index("_schedule_preview_cache(", i)]
chk("a failed first capture starts the hunt",
    "_keep_after_the_mesh_render(" in around,
    "one attempt and then nothing until the end of the run, which is what left them blank")
chk("  and it runs beside the run rather than inside it",
    "asyncio.create_task(_keep_after_the_mesh_render" in around,
    "awaited, so every 3D model would hold the queue for up to two minutes")

print()
print("7) AND THE CARD PREFERS A PICTURE TO THE FLAG")
card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
               encoding="utf-8").read()
chk("the icon appears once the flag is set",
    "result?.no_thumbnail !== true" in card,
    "the card ignores the flag, so setting it earlier changes nothing on screen")
chk("  and a real render still wins",
    "showLocalThumb" in card and "!!localThumb" in card,
    "a late render would be hidden behind an icon")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
