"""A vector result shows its picture, like every other kind of result.

ASKED DIRECTLY: "why arent these queue cards showing thumbnails, can we not display vector? if
so, why not?" — pointing at Recraft v4 (Vector), Recraft v4.1 (Vector) and Recraft v4.1 [Pro]
Vector, every one of them a green card with a broken-picture icon on it.

WE CAN. An <img> draws SVG natively, at any size, which is rather the point of vector art. Two
separate places in our own code called it undisplayable:

  THE CACHE WROTE IT UNDER THE WRONG NAME. SVG arrives as `image/svg+xml`, which passes the
  "is this an image" test, so it took the still-image path and was written as <key>.jpg. The
  cached files on disk begin "<svg version" — downloaded perfectly, then handed to the browser
  labelled JPEG. The extension is what carries the type over HTTP, so it has to be the real one.

  AND THE PREVIEW CHECK MARKED IT UNDRAWABLE. That check reads the first bytes and compares them
  against a list of signatures — JPEG, PNG, GIF, WEBP, MP4, WebM — every one of them a RASTER
  format. An SVG matches none, fell through to "the site returned something unrecognised", and
  the card was told there was no preview to show.

Neither had anything to do with vector art being hard to display. This suite drives the real
verdict function with real bytes, and then renders the real cached file in a real browser,
because "the file is on disk" was true the entire time it was broken.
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


import oa_dashboard as od                                                # noqa: E402

# The real shape: what Recraft actually returns, and what the check gets to look at.
SVG = (b'<svg version="1.1" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
       b'<rect width="100" height="100" fill="#3aa"/><circle cx="50" cy="50" r="30" '
       b'fill="#fff"/></svg>')
SVG_XML_FIRST = b'<?xml version="1.0" encoding="UTF-8"?>\n' + SVG

print("1. A VECTOR FILE IS NOT 'AN UNRECOGNISED FORMAT'")
d = od.Dashboard.__new__(od.Dashboard)
d.results, d.edit_results, d.log_entries = {}, {}, []
d._save_log = lambda *a, **k: None
d._print_status = lambda e: None

for label, head in (("plain <svg>", SVG[:32]),
                    ("with an XML declaration first", SVG_XML_FIRST[:32])):
    d.results = {"M": {"status": "success"}}
    d._record_preview_verdict("M", "http://x/y", head, None)
    got = d.results["M"]
    chk("%s is accepted as a picture" % label, got.get("thumbnail_ok") is not False,
        "marked undrawable with the note %r — the signature list is raster formats only, and "
        "vector art matches none of them" % (got.get("thumbnail_note"),))

# AND THE LIST HAS NOT BEEN WIDENED INTO ACCEPTING ANYTHING. A mesh, an archive or an audio file
# is genuinely not a picture, and saying so is how the card explains itself instead of showing a
# broken image. Loosening the SVG test until these pass too would trade one wrong answer for
# several.
for label, head in (("an FBX 3D model", b"Kaydara FBX Binary  \x00\x1a\x00"),
                    ("a glTF/GLB mesh", b"glTF\x02\x00\x00\x00" + b"\x00" * 20),
                    ("a zip archive", b"PK\x03\x04" + b"\x00" * 28),
                    ("an MP3", b"ID3\x03\x00" + b"\x00" * 27)):
    d.results = {"M": {"status": "success"}}
    d._record_preview_verdict("M", "http://x/y", head, None)
    chk("  %s is still refused" % label, d.results["M"].get("thumbnail_ok") is False,
        "this is not a picture and the card needs to say so rather than show a broken image")

print("2. AND THE CACHE KEEPS ITS REAL TYPE, so the browser is told the truth")

# DRIVEN, NOT READ. The first version of this check looked for the .svg filename in the source
# and passed with the writing removed entirely — the name also appears in the line that returns
# an already-cached file, so the check was matching its own neighbour. The real function is run
# instead, against a stand-in for the site that answers exactly as Recraft does.
import shutil as _shutil                                                # noqa: E402
import tempfile as _tempfile                                            # noqa: E402


class _Resp:
    def __init__(self, body, ctype):
        self.status, self._b, self.headers = 200, body, {"content-type": ctype}

    async def body(self):
        return self._b


class _Req:
    def __init__(self, body, ctype):
        self._b, self._c = body, ctype

    async def get(self, url, **kw):
        return _Resp(self._b, self._c)


class _Page:
    def __init__(self, body, ctype):
        self.request = _Req(body, ctype)


async def _cache(body, ctype, key):
    return await od._cache_thumbnail_local(_Page(body, ctype), "https://x/y", key)


# The real cache is load-bearing user data — every card in every past run points into it — so
# this writes to a temporary directory and puts the module back afterwards.
_sandbox = _tempfile.mkdtemp(prefix="otoy_thumbcache_")
_real_dir = od._THUMB_CACHE_DIR
od._THUMB_CACHE_DIR = _sandbox
try:
    rel = asyncio.run(_cache(SVG, "image/svg+xml", "probe_vector"))
    chk("caching a vector result returns an .svg url (%s)" % rel,
        bool(rel) and rel.endswith(".svg"),
        "written under some other name — the file downloads perfectly and the browser then "
        "refuses it, which is exactly what the broken-picture icons were")
    if rel:
        on_disk = os.path.join(_sandbox, os.path.basename(rel))
        chk("  and the file on disk really is the drawing",
            os.path.exists(on_disk) and io.open(on_disk, "rb").read(4).lower() == b"<svg",
            "the returned url does not point at the bytes that were downloaded")

    # AND A RASTER RESULT IS COMPLETELY UNAFFECTED, which is most of them. A change that sent
    # every image down the vector path would pass every check above.
    PNG = bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"0" * 40
    rel2 = asyncio.run(_cache(PNG, "image/png", "probe_raster"))
    chk("  and an ordinary image still caches as before (%s)" % rel2,
        bool(rel2) and rel2.endswith(".jpg"),
        "the raster path has been diverted; every normal thumbnail in the app goes through it")
finally:
    od._THUMB_CACHE_DIR = _real_dir
    _shutil.rmtree(_sandbox, ignore_errors=True)

print("3. AND A BROWSER ACTUALLY DRAWS THE RESULT")


async def main():
    from playwright.async_api import async_playwright
    import http.server
    import socketserver
    import tempfile
    import threading

    # SERVED OVER HTTP, from a directory, exactly as the app serves _thumb_cache — because the
    # bug was never in the bytes. It was in what the server said the bytes WERE, which only a
    # real request can show. A file:// load would guess from the extension and pass either way.
    tmp = tempfile.mkdtemp(prefix="otoy_svg_")
    io.open(os.path.join(tmp, "good.svg"), "wb").write(SVG)
    io.open(os.path.join(tmp, "bad.jpg"), "wb").write(SVG)      # the old, broken way

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=tmp, **kw)

        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), Quiet)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch()
            try:
                pg = await b.new_page()
                await pg.set_content(
                    '<img id="good" src="http://127.0.0.1:%d/good.svg">'
                    '<img id="bad" src="http://127.0.0.1:%d/bad.jpg">' % (port, port))
                await pg.wait_for_timeout(900)
                r = await pg.evaluate("""() => {
                    const g = document.getElementById('good')
                    const b = document.getElementById('bad')
                    return {good: g.complete && g.naturalWidth > 0,
                            bad: b.complete && b.naturalWidth > 0}
                }""")
                chk("the same drawing served as .svg renders", r["good"],
                    "the browser could not draw it even with the right type, which would mean "
                    "the problem really is vector art and not the name we gave it")
                chk("  and served as .jpg it does not — which is what the cards showed",
                    not r["bad"],
                    "this is the control: if it drew either way, the fix above is not what "
                    "repaired the cards and something else is going on")
            finally:
                await b.close()
    finally:
        srv.shutdown()


asyncio.run(main())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
