"""No card ever decodes a picture bigger than a card, from any source.

THIS CRASH HAS KILLED TWO FINISHED RUNS. Measured on the dashboard itself, against the real log
of the 165-model run of 31 August:

    decoded        863.4 MB   across sixteen pictures
    heaviest       664.9 MB   13202x13202   drawn at 171x130

One generation was 174 megapixels and cost 665 MB in a single allocation, to fill a card 171
pixels wide. "Error code: Out of Memory", on a run that had already finished.

THERE ARE TWO SOURCES AND BOTH WERE UNBOUNDED, which is why the first fix was only half of one:

  * THE REMOTE STILL is the full generation at full size. loading="lazy" was the guard and
    cannot be one — it defers the FETCH, then the picture is decoded and held for as long as
    the card is mounted; scrolling the whole grid returned 60 MB of the 863. The card cannot
    decide by size either, because naturalWidth is only knowable AFTER the decode that does the
    damage. So a card does not draw it at all.
  * THE CACHED STILL is ours and was supposed to be bounded. _shrink_if_oversized has done that
    correctly for months and was wired into exactly ONE of the three paths that fill
    _thumb_cache. The 3D render capture and the copy-of-our-own-input path wrote whatever they
    had: 90 cached stills came to 396.8 MB, the heaviest 3824x2192 at 33.5 MB.

The second was missed because the first was declared done on a sample — the first few cached
stills read 560px and the rest were assumed. Both are checked here, by source, so neither half
can quietly come back.
"""
import io
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_dashboard as D                                                 # noqa: E402

print("THE CARD DOES NOT DRAW A REMOTE GENERATION")
_card = io.open(os.path.join(BASE, "frontend/src/components/QueueCard.tsx"),
                encoding="utf-8").read()
# The flag that switched the branch off is gone with the branch (C25); what is pinned is the
# thing itself - no <img> anywhere on the card is sourced from the site's own thumbnail.
_imgs = re.findall(r"<img\b[^>]*>", _card, re.S)
chk("the remote-still branch is gone, and no <img> draws the site's own picture",
    "showImageThumb" not in _card and not any("resultThumb" in t for t in _imgs),
    "a full-resolution generation drawn into a 171px card is what killed two runs")
chk("  and no <img> is pointed at the site's own thumbnail_url",
    "src={resultThumb ?? undefined}" not in _card,
    "that was the element holding 665 MB")
# WHAT MUST SURVIVE. The hover video and the cached still are the card's whole appearance, and
# an earlier attempt at this crash removed the hover video without asking. It stays.
chk("the hover video is untouched", "preload=\"metadata\"" in _card
    and "showVideoThumb" in _card,
    "the video thumbnail and hover-to-play are not what was leaking")
chk("  and the cached local still is untouched", "showLocalThumb" in _card)

print("\nEVERY CACHING PATH IS BOUNDED, BECAUSE THE BOUND IS AT THE POINT THEY SHARE")
_dash = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
_i = _dash.index("def set_local_thumb")
_body = _dash[_i:_i + 900]
chk("set_local_thumb bounds what it is handed",
    "_bound_the_cached_still(local_url)" in _body,
    "three separate paths write _thumb_cache and only one of them shrank")
chk("  and the bound caps the LONG edge, not the width",
    "if(gt(iw,ih),min(" in _dash,
    "a width-only bound leaves a portrait still at full height — 560x996 is 2.1 MB for a "
    "card 130 pixels high")

print("\nAND IT REALLY SHRINKS A REAL OVERSIZED PICTURE")
# Driven with ffmpeg against a picture the size the run actually produced, because a bound
# nobody has watched work is a comment.
_tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(_tmp, exist_ok=True)
_ff = D._find_ffmpeg()
if not _ff:
    print("   SECTION SKIPPED: no ffmpeg on this machine")
else:
    _real = os.path.join(_tmp, "giant.jpg")
    subprocess.run([_ff, "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", "testsrc=size=3840x2160:duration=1:rate=1",
                    "-frames:v", "1", "-q:v", "2", _real],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)

    # ONLY THE FILENAME. ffmpeg lives under ".../ffmpeg-8.1.1-full_build/bin/ffmpeg.EXE" on
    # this machine, so replacing "ffmpeg" across the whole path renames the DIRECTORY too and
    # the probe is not there any more.
    _probe = os.path.join(os.path.dirname(_ff),
                          os.path.basename(_ff).lower().replace("ffmpeg", "ffprobe"))

    def dims(p):
        out = subprocess.run([_probe, "-v", "error",
                              "-select_streams", "v:0", "-show_entries", "stream=width,height",
                              "-of", "csv=p=0:s=x", p],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        w, h = (int(x) for x in out.split("x")[:2])
        return w, h

    if os.path.exists(_real) and os.path.getsize(_real) > 0:
        _w0, _h0 = dims(_real)
        _keep, D._THUMB_CACHE_DIR = D._THUMB_CACHE_DIR, _tmp
        try:
            D._bound_the_cached_still("/_thumb_cache/giant.jpg")
        finally:
            D._THUMB_CACHE_DIR = _keep
        _w1, _h1 = dims(_real)
        chk(f"a {_w0}x{_h0} still is bounded to {_w1}x{_h1}", max(_w1, _h1) <= 560,
            f"still {_w1}x{_h1} — {_w1 * _h1 * 4 / 1e6:.0f} MB decoded for a 171px card")
        chk("  which is under 1.3 MB decoded", _w1 * _h1 * 4 <= 1_300_000,
            f"{_w1 * _h1 * 4 / 1e6:.2f} MB")
        os.remove(_real)
    else:
        print("   SECTION SKIPPED: could not synthesise a test picture")

print("\nAND THE HEADER READER SEES EVERY SHAPE THE CACHE ACTUALLY HOLDS")
# The bound asks _image_is_wider_than first, so anything that reader cannot measure is left
# alone as if it were small. Two blind spots kept the cache unbounded for months:
#
#   a JPEG whose size marker sits at byte 193,246, behind a very large leading segment — the
#     reader slurped a fixed 64 KB window and never reached it
#   a WEBP wearing a .jpg name — the cache writes every still as "<key>.jpg" whatever the site
#     served, so the extension says nothing and the first two bytes are not a JPEG's
#
# Both answered "cannot tell", which is False, which means "small enough".
if _ff:
    for _name, _args, _why in (
        ("deep.jpg", ["-f", "lavfi", "-i", "testsrc=size=1024x1024:duration=1:rate=1",
                      "-frames:v", "1", "-q:v", "2"], "a JPEG"),
        ("named.jpg", ["-f", "lavfi", "-i", "testsrc=size=920x920:duration=1:rate=1",
                       "-frames:v", "1", "-c:v", "libwebp"], "a WEBP called .jpg"),
    ):
        _p = os.path.join(_tmp, _name)
        subprocess.run([_ff, "-y", "-loglevel", "error"] + _args + [_p],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        if os.path.exists(_p) and os.path.getsize(_p) > 0:
            chk(f"{_why} over 560px is seen as over 560px",
                D._image_is_wider_than(_p, 560) is True,
                "unmeasurable reads as small, and the bound never fires")
            os.remove(_p)

print("\nAND EVERY CACHED STILL ON THIS MACHINE IS ACTUALLY BOUNDED")
# The end state, not the mechanism: whatever wrote them, whatever format they are in.
_dir = next((d for d in (os.path.join(BASE, "_thumb_cache"),
                         os.path.join(os.environ.get("LOCALAPPDATA", ""),
                                      "Programs", "OTOY Automation", "_thumb_cache"))
             if os.path.isdir(d)), None)
if not _dir:
    print("   SECTION SKIPPED: no thumbnail cache on this machine yet")
else:
    _pics = [f for f in os.listdir(_dir)
             if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    _over = [f for f in _pics if D._image_is_wider_than(os.path.join(_dir, f), 560)]
    chk(f"no cached still is over 560px ({len(_pics)} of them)", not _over,
        f"{_over[:4]} — each is megabytes of decoded pixels for a card 171 pixels wide")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
