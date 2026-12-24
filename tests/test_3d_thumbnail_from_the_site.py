"""A 3D result gets the picture the SITE draws, read out of its own history page.

FOUR WRONG ANSWERS PRECEDED THIS, and the reason each was wrong is the reason this file
exists.

  1. "It already works."          A file existed in the cache, so it looked done. The file was
                                  the INPUT photo that went into the model, not the mesh that
                                  came out. Confirming a file exists is not confirming it is
                                  the right picture.
  2. "Use meta.thumbnail_url."    For a 3D job that field is the .glb — byte-identical to
                                  download_url. Preferring it made things worse than the input
                                  photo it replaced: every card dropped to a cube icon,
                                  because an undrawable URL draws nothing.
  3. "There is no render."        The history page shows one for every mesh.
  4. "It's a WebGL canvas."       Read off a right-click menu that offered no "Save image
                                  as...". The page reports ZERO canvases while showing six
                                  renders. The menu was generic because the pointer was over
                                  the "Click to View Mesh" overlay that covers the picture.

WHAT IS ACTUALLY TRUE, from asking the page: each render is an ordinary <img> whose src is an
inline data:image/jpeg;base64 — around 400px wide and 4-15 KB — and each tile carries
data-generation-id, which equals the generations record's own id. So the picture is real, it
is already in the page, and it can be tied to OUR generation exactly.

The two properties worth defending, and why:

  IT MUST BE THE RIGHT TILE.   Addressed by data-generation-id, never by position or name. A
                               model that ran twice in a session (main run and edit test)
                               shares one name, and picking "the newest 3D tile" would hand one
                               card the other run's mesh — the same class of bug that once gave
                               every "Grok Imagine (Edit)" variant the same picture.

  IT MUST BE A REAL PICTURE.   The bytes are checked for a JPEG/PNG signature before being
                               cached. Without that, an inline SVG placeholder or a 1px spacer
                               gets stored as this model's result and reads as success.

Driven against a real browser, because "is the tile addressable", "does an inline data URI
survive being read back out of the DOM" and "does scrolling reach a lazy tile" are facts about
a page, not about Python.
"""
import asyncio
import base64
import io
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import oa_dashboard as dash  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# Two distinct JPEG payloads. Real signature and end marker, deliberately different contents,
# so "did the right tile's bytes come back" is answerable by comparison. Section 1b below
# separately proves a genuine browser-made JPEG survives the round trip.
RED_JPEG = b"\xff\xd8\xff\xe0" + (b"OTOY-OUR-MESH-" * 60) + b"\xff\xd9"
BLUE_JPEG = b"\xff\xd8\xff\xe0" + (b"OTOY-THE-OTHER-" * 60) + b"\xff\xd9"
RED_URI = "data:image/jpeg;base64," + base64.b64encode(RED_JPEG).decode()
BLUE_URI = "data:image/jpeg;base64," + base64.b64encode(BLUE_JPEG).decode()
SVG_URI = ("data:image/svg+xml;base64,"
           + base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'><rect/></svg>" * 30).decode())

MINE = "52e29481-9744-4234-acd4-4d0af59c6e88"
THEIRS = "dd78b21a-1e33-4b63-b1fd-e2abd99caab6"


def history_page(mine_src=RED_URI, theirs_src=BLUE_URI, spacer=""):
    """The shape the real page has: sibling tiles, each tagged with its generation id."""
    return f"""<!doctype html><html><body>
      <button aria-label="Grid view" aria-pressed="true"></button>
      <div aria-label="Photo album">
        <div data-generation-id="{THEIRS}">
          <img alt="someone else's mesh" src="{theirs_src}">
          <span>Click to View Mesh</span>
        </div>
        {spacer}
        <div data-generation-id="{MINE}">
          <img alt="our mesh" src="{mine_src}">
          <span>Click to View Mesh</span>
        </div>
      </div>
    </body></html>"""


async def capture(html, generation_id):
    """Serve the page AT the real history URL, so the function's own navigation runs.

    It decides whether to navigate by looking at page.url, so handing it a set_content page
    on about:blank would send it to the live site. Intercepting the request instead exercises
    the goto, the grid-view switch and the tile lookup exactly as they run for real, while
    never leaving the machine."""
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_3dthumb_")
    out = os.path.join(prof, "out.jpg")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.route("**/*", lambda route: asyncio.ensure_future(
                route.fulfill(status=200, content_type="text/html", body=html)))
            got = await dash._capture_3d_render(page, generation_id, out)
            data = io.open(out, "rb").read() if os.path.exists(out) else b""
            await ctx.close()
            return got, data
    finally:
        shutil.rmtree(prof, ignore_errors=True)


print("1) THE RIGHT TILE — addressed by generation id, not by position")
try:
    got, data = asyncio.run(capture(history_page(), MINE))
    chk("a render is found and written", got is True and len(data) > 600, f"{got} {len(data)}b")
    chk("it is OUR mesh, not the neighbouring tile's", data == RED_JPEG,
        "picking the newest or nearest tile is how one card ends up with another's picture")
except Exception as e:
    chk("the capture ran against a real page", False, repr(e))

print("\n1b) A GENUINE browser-made JPEG survives the round trip")
# The site's renders are produced in the browser and inlined, so this makes one the same way —
# a canvas drawn and handed to toDataURL('image/jpeg') — and checks that what lands on disk is
# a real JPEG. Bytes crafted by hand cannot prove the decode step; this can.
CANVAS_PAGE = f"""<!doctype html><html><body>
  <button aria-label="Grid view" aria-pressed="true"></button>
  <div data-generation-id="{MINE}"><img id="m" alt="our mesh"><span>Click to View Mesh</span></div>
  <script>
    const c = document.createElement('canvas'); c.width = 96; c.height = 96;
    const g = c.getContext('2d');
    g.fillStyle = '#556'; g.fillRect(0, 0, 96, 96);
    g.fillStyle = '#dde'; g.beginPath(); g.arc(48, 48, 30, 0, 7); g.fill();
    document.getElementById('m').src = c.toDataURL('image/jpeg', 0.8);
  </script>
</body></html>"""
try:
    got, data = asyncio.run(capture(CANVAS_PAGE, MINE))
    chk("a real JPEG is written to disk", got is True and data[:3] == b"\xff\xd8\xff",
        f"{got} {data[:8]!r}")
    chk("and it is a whole file, not a stub", len(data) > 600, f"{len(data)} bytes")
except Exception as e:
    chk("the real-JPEG case ran", False, repr(e))

print("\n2) THE OTHER TILE is reachable by ITS id — proving the match is real")
try:
    got, data = asyncio.run(capture(history_page(), THEIRS))
    chk("asking for the sibling returns the sibling", got is True and data != RED_JPEG,
        "if both ids returned the same bytes, the id would not be doing anything")
except Exception as e:
    chk("the sibling case ran", False, repr(e))

print("\n3) A TILE THAT ISN'T THERE is reported, not faked")
try:
    got, data = asyncio.run(capture(history_page(), "no-such-generation-id"))
    chk("an absent generation yields nothing", got is False and data == b"")
except Exception as e:
    chk("the absent case ran", False, repr(e))

print("\n4) NOT EVERY data: URI IS A PICTURE")
# An SVG placeholder or a spacer would otherwise be cached as this model's result and read as
# a success. Only JPEG/PNG bytes are accepted.
try:
    got, data = asyncio.run(capture(history_page(mine_src=SVG_URI), MINE))
    chk("an inline SVG placeholder is refused", got is False,
        "it would be cached as the mesh render and look like the job worked")
except Exception as e:
    chk("the placeholder case ran", False, repr(e))

print("\n5) A LAZY TILE is scrolled to, not given up on")
# The real grid is virtualised; the tile we want is usually below the fold.
try:
    got, data = asyncio.run(capture(
        history_page(spacer="<div style='height:4000px'></div>"), MINE))
    chk("a tile far down the page is still captured", got is True and data == RED_JPEG,
        f"{got} {len(data)}b")
except Exception as e:
    chk("the lazy-tile case ran", False, repr(e))

print("\n6) IT CANNOT FAIL A RESULT IT WAS TRYING TO ILLUSTRATE")
class Hostile:
    url = "https://x/history"
    async def evaluate(self, *a, **k):
        raise RuntimeError("page is gone")

try:
    got = asyncio.run(dash._capture_3d_render(Hostile(), MINE, os.devnull))
    chk("a page that raises is survivable and returns False", got is False)
except Exception as e:
    chk("a page that raises is survivable", False, repr(e))

print("\n7) WIRED IN — a 3D result actually reaches it")
src = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
chk("the cache path can be told which render to read",
    "async def _cache_thumbnail_local(page, url, key, render_of=None, render_hint=None):" in src,
    "render_hint carries the model name, so the history page is opened already filtered to it")
# ANCHORED ON CODE, NOT ON A COMMENT. This used to order itself against the words "SNIFF THE
# TYPE", which exist only in a section heading — so rewording the note moved the boundary this
# check measures against, and deleting it broke the check outright. An ordering assertion is
# only as real as the two things it orders.
# ANCHORED ON CODE, NOT ON A COMMENT. This used to order itself against the words "SNIFF THE
# TYPE", which exist only in a section heading — so rewording the note moved the boundary this
# check measures against, and deleting it broke the check outright. An ordering assertion is
# only as real as the two things it orders. The download is the ranged fetch; that is the thing
# the render attempt has to come before.
_render_at = src.index("_capture_3d_render(await _mesh_page(page), render_of")
_download_at = src.index('headers={"Range": "bytes=0-65535"}')
chk("and it tries the site's render before downloading", _render_at < _download_at,
    "downloading first would just fetch the .glb again — that is the bug this replaces")
chk("the record id is remembered when the generation is matched",
    "_LAST_RECORD_ID[str(search_name)]" in src)
chk("and keyed by queue job too, so two runs of one model don't collide",
    "_LAST_RECORD_ID[str(queue_id)]" in src,
    "main run and edit test share a name")
chk("the backfill prefers the queue-job key",
    "_LAST_RECORD_ID.get(str(_qid))" in src)

print("\n8) IT HAPPENS WHEN THE JOB FINISHES, not at the end of the run")
# The first version only ran in the end-of-run backfill. Every finished 3D card therefore
# showed the PHOTO THAT WENT IN for the whole length of the run — which looked exactly like
# nothing had been fixed, and was reported as such.
watcher = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
chk("the watcher grabs the render as soon as a result is confirmed",
    "capture_mesh_thumbnail_now(" in watcher)
chk("and it is imported, not hoped for", "import" in watcher.split("capture_mesh_thumbnail_now")[0][-400:])
chk("the card is updated immediately", "dashboard.set_local_thumb(name, rel, phase=phase)" in src)

print("\n8b) A MESH IS RECOGNISED BY ITS FILE, not by the model's name")
# TripoSR was the one 3D card in a sixteen-model run left without a render, and the reason was
# a name test: the check was `"3d" in the model slug`, and TripoSR's slug is
# `otoy-studio/triposr` — no "3d" anywhere in it.
#
# Names were never the right test. Rodin returns .fbx and Triposplat returns .ply, so neither
# is gltf either. What actually matters is whether the job produced a MESH, because a mesh has
# no picture to download — and the output file says so outright.
chk("the mesh check reads the output file", "_MESH_EXTENSIONS" in src and "file_extension" in src)
chk("and the containers the site really returns are all covered",
    all(e in src for e in ('"glb"', '"fbx"', '"ply"')),
    "Rodin is .fbx and Triposplat is .ply — a gltf-only check misses both")
chk("model/* content types count too", 'startswith("model/")' in src)
chk("the name is kept only as a fallback", 'or "3d" in _cp' in src,
    "some records come back with no file metadata at all")
chk("and the record id follows the same test", '_rid = rec.get("id") if _is_mesh else None' in src,
    "if the id is not stored, the capture has nothing to address the tile with — which is "
    "exactly how TripoSR ended up with a cube icon")

print("\n8c) CAPTURES DO NOT RUN OVER EACH OTHER")
# Six of sixteen 3D cards in a real run came back without a render. The renders were not slow:
# timing every mesh tile on the history page showed almost all of them already drawn at the
# first look, so waiting longer would have fixed nothing.
#
# They were running CONCURRENTLY. Each finished job fires its own background grab, the run keeps
# ten jobs in flight, and several 3D models finish moments apart — so multiple captures drove
# one shared tab at the same time, scrolling it, reloading it, and stealing each other's tile
# mid-lookup. Intermittent by nature, which is exactly how it presented.
chk("captures are serialised", "_MESH_LOCK" in src and "async with _MESH_LOCK" in src)
chk("and the lock wraps the whole lookup, not part of it",
    "_capture_3d_render_locked" in src,
    "taking the lock inside the scroll loop would still let two captures interleave")

async def _no_interleaving():
    """Two captures started together must not be inside the tab at the same time."""
    depth = {"now": 0, "max": 0}

    # `saw` matches the real signature: the capture now reports which of the site's three
    # tile states it found, so the caller can open the viewer on a placeholder.
    async def fake(page, gid, out, search_hint=None, saw=None):
        depth["now"] += 1
        depth["max"] = max(depth["max"], depth["now"])
        await asyncio.sleep(0.05)
        depth["now"] -= 1
        return True

    real = dash._capture_3d_render_locked
    dash._capture_3d_render_locked = fake
    try:
        await asyncio.gather(*[dash._capture_3d_render(None, f"gid-{i}", "x.jpg")
                               for i in range(6)])
    finally:
        dash._capture_3d_render_locked = real
    return depth["max"]

try:
    peak = asyncio.run(_no_interleaving())
    chk("six simultaneous captures never overlap", peak == 1,
        f"{peak} were inside the tab at once — that is the bug, one tab cannot serve two "
        f"lookups")
except Exception as e:
    chk("the concurrency case ran", False, repr(e))

print("\n8d) A MESH IS NOT WRITTEN OFF AFTER ONE LOOK")
# Everything else gets one attempt, correctly: the picture either downloads or it does not. A
# mesh render is read off a live page, so a single miss can just be a tile that has not
# arrived — and giving up leaves the card showing the photo that went in.
chk("a failed mesh capture is retried", "_mesh_tries[(nm, _ph)]" in src)
chk("but not forever", "_mesh_tries[(nm, _ph)] >= 3" in src)
chk("a non-mesh result still gets exactly one attempt", "if _local or not _mesh:" in src,
    "retrying a download that failed for real would just slow the end of every run")

print()
print("8e) IT OPENS THE HISTORY PAGE ALREADY FILTERED")
# The site now reads its gallery search from the URL. The grid is paginated and lazy, so
# finding one tile used to mean scrolling — and scrolling is where a capture gives up and leaves
# a card without its render. ?search=<model> puts that model's handful of generations on the
# first page. Verified against dev: ?search=Meshy renders 8 tiles with the box pre-filled, and a
# name matching nothing renders none.
chk("the capture asks for a filtered page", "?search=" in src)
chk("and its reload keeps the filter", src.count("await page.goto(_want") == 2,
    "reloading the bare page would drop the filter and put the tile back behind the scrolling "
    "it was there to avoid")
chk("the tile is still matched by id, not by the search",
    "data-generation-id=" in src,
    "the search narrows the list; it must never be what identifies the generation")

print()
print("8f) OUR INTERNAL SUFFIX NEVER REACHES THE SITE'S SEARCH BOX")
# Our catalogue calls it "Meshy v6 (Multi Image) [I23D]". The website has never shown that
# suffix anywhere, so searching it matches nothing — the link would land on an empty gallery
# and the capture would find no tile at all, which is strictly worse than the unfiltered page
# it replaced. Two of the three callers can fall back to the raw internal name, so the strip
# lives at the point the URL is built rather than at each caller.
chk("a trailing input-type suffix is stripped",
    dash._site_search_term("Meshy v6 (Multi Image) [I23D]") == "Meshy v6 (Multi Image)")
chk("a bracket the SITE really shows is kept",
    dash._site_search_term("Kling Video o3 [Pro] Reference to Video")
    == "Kling Video o3 [Pro] Reference to Video",
    "[Pro] sits mid-name and is part of the site's own display name — only a TRAILING "
    "bracket is ours")
chk("an ordinary name is untouched", dash._site_search_term("LTX 2.3") == "LTX 2.3")
chk("an empty name does not explode", dash._site_search_term(None) == "")
chk("both URLs go through it",
    src.count("_site_search_term(") >= 3,
    "the card's link, the capture's first look and its reload must all strip alike")

print("\n9) IT READS THE RENDER IN A TAB OF ITS OWN")
# The watcher polls /history in LIST view every cycle and scrapes rows out of it. Navigating
# that page, or flipping it to grid mid-cycle, would break a scrape looking for a row.
chk("a dedicated page is used, not the caller's", "async def _mesh_page(page)" in src)
chk("it is reused rather than opened per capture", "_MESH_PAGE.get(\"page\")" in src)
chk("a closed tab is re-made", "pg.is_closed()" in src)
chk("and it is shut when the run's thumbnails are done",
    "await close_mesh_page()" in src)

async def _tab_is_separate():
    """The real property: the caller's page must not be navigated by a capture."""
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_meshtab_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto("about:blank")
            await page.set_content("<title>watcher</title><body>list view</body>")
            before, n_before = await page.title(), len(ctx.pages)
            tab = await dash._mesh_page(page)
            same = tab is page
            await dash.close_mesh_page()
            after = await page.title()
            await ctx.close()
            return same, before, after, n_before
    finally:
        shutil.rmtree(prof, ignore_errors=True)

try:
    same, before, after, n_before = asyncio.run(_tab_is_separate())
    chk("the mesh tab is not the page it was handed", same is False)
    chk("and the caller's page is left exactly where it was", before == after == "watcher",
        f"{before!r} -> {after!r}")
except Exception as e:
    chk("the separate-tab case ran", False, repr(e))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
