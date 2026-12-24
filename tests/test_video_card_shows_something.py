"""A video result's card must show a picture, and must start playing the moment it is hovered.

TWO FAILURES, BOTH REPORTED LIVE OFF THE SAME SCREENSHOT, both in the same caching path.

1. A GREEN CARD WITH NOTHING ON IT. "LTX 2.3 : 22B (Reference) has no image." The card was
   correct in every other respect — tick, type, credits, duration, "Success (2 of 2) 119.6s" —
   and simply blank where the picture goes. It was not blank. The cached still was the video's
   literal FIRST frame, and that video opens on a fade from black, so the file on disk was
   3,176 bytes of near-solid black against 458,253 for a real frame from the same run. Drawn
   at half opacity over a dark card, a black rectangle and no rectangle look identical.

   Nothing could catch it. The download succeeded, the file existed, it was valid JPEG, and
   `onError` never fired — every check the app has said the picture was there. The only thing
   that knew was the person looking at it.

2. THE HOVER TOOK SECONDS TO START. "The video files take a few seconds to start playing in
   the queue card, this used to start instantly." Not a rendering problem: hovering pointed a
   <video> at a signed remote url for a whole multi-megabyte generation that nothing had
   touched yet, so it began a cold download and the card sat there. Once every result had a
   locally cached STILL, the remote video was never fetched for any other reason, so there was
   nothing warm left to play from — which is exactly why it used to be instant and stopped
   being.

WHAT THIS SUITE DOES. It builds real videos with ffmpeg — one that fades in from black, one
that is black throughout — and drives the real functions against them. No mocking: the failure
was ffmpeg returning a technically-valid frame nobody could see, and only real frames can
prove that is over.

Skips cleanly when ffmpeg is not installed, since the app itself degrades to the remote url
in that case and there is nothing here to test.
"""
import asyncio
import io
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import oa_dashboard as d  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


FFMPEG = d._find_ffmpeg()
if not FFMPEG:
    print("SUITE SKIPPED — ffmpeg is not installed — the app falls back to the remote url here too")
    print("\nALL PASS")
    sys.exit(0)
d._FFMPEG_PATH = FFMPEG

tmp = tempfile.mkdtemp(prefix="otoy_thumb_")
try:
    fade = os.path.join(tmp, "fade.mp4")        # 6s, fades in from black over the first 2s
    dark = os.path.join(tmp, "dark.mp4")        # 6s, black from beginning to end

    # Built with a plain subprocess rather than through d._ffmpeg: that helper adds
    # -rw_timeout, which is a protocol option (fine for http and for a real file, which is all
    # the app ever hands it) and which lavfi — a generator, with no stream to time out —
    # rejects outright. Test fixtures are the one place lavfi appears.
    def build(args):
        subprocess.run([FFMPEG, "-y", *args], capture_output=True, timeout=120)
    build(["-f", "lavfi", "-i", "testsrc=s=512x512:d=6:r=25",
           "-vf", "fade=t=in:st=0:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", fade])
    build(["-f", "lavfi", "-i", "color=c=black:s=512x512:d=6:r=25",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", dark])
    chk("built a real fade-in-from-black video to test against", os.path.getsize(fade) > 0)
    chk("and a video that is black the whole way through", os.path.getsize(dark) > 0)

    print("\n1) THE BUG ITSELF — the old way really does produce a picture of nothing")
    # This is the premise the whole suite rests on. If ffmpeg ever stops handing back a blank
    # first frame here, the fix below is testing nothing and this line says so.
    old = os.path.join(tmp, "old.jpg")
    plain = asyncio.run(d._one_frame(fade, old, 30, representative=False))
    chk(f"the literal first frame comes out near-empty ({plain} bytes)",
        0 < plain < d._BLANK_JPEG_BYTES,
        f"{plain} bytes — if this is no longer blank, re-measure before trusting section 2")

    print("\n2) THE FIX — the cached still now has something in it")
    got = os.path.join(tmp, "got.jpg")
    chk("a frame was cached", asyncio.run(d.grab_representative_frame(fade, got, 30)))
    new = os.path.getsize(got)
    chk(f"and it is NOT the blank opening frame ({new} bytes)", new >= d._BLANK_JPEG_BYTES,
        f"{new} bytes — this is what shows as a green card with no picture on it")
    chk("which is substantially more picture than the old way found",
        new > plain * 3, f"{new} vs {plain}")

    print("\n3) A VIDEO THAT IS BLANK ALL THE WAY THROUGH still leaves a usable file")
    # There is nothing to find here, and the card must not be left with NO picture as a
    # result — a missing file reads as a broken result rather than a dark one.
    allblack = os.path.join(tmp, "allblack.jpg")
    chk("it still caches a frame rather than giving up",
        asyncio.run(d.grab_representative_frame(allblack and dark, allblack, 30, label="test")))
    chk("the file is real", os.path.getsize(allblack) > 0)
    chk("and the extra looks left no scratch file behind",
        not os.path.exists(allblack + ".try"),
        "a .try beside every still would accumulate one per dark video, per run")

    print("\n4) THE HOVER CLIP — local, bounded, and playable")
    clip = os.path.join(tmp, "clip.mp4")
    chk("a clip was cut", asyncio.run(d.remux_preview_clip(fade, clip, 30)))
    size = os.path.getsize(clip)
    chk(f"it is a real file ({size} bytes)", size > 0)
    chk("and small enough to be worth keeping", size <= d._CLIP_MAX_BYTES)
    # Long enough to loop on, short enough not to be the whole generation. Read it back out of
    # the file rather than trusting the flag that was passed in.
    probe = os.path.join(tmp, "probe.jpg")
    chk("there is real video near the end of the requested window",
        asyncio.run(d._one_frame(clip, probe, 20, seek=d._CLIP_SECONDS - 1)) > 0)
    chk("and nothing at all beyond it — the whole generation was not copied",
        asyncio.run(d._one_frame(clip, probe, 20, seek=d._CLIP_SECONDS + 30)) == 0,
        f"expected about {d._CLIP_SECONDS}s of video")

    # THE STALE-FILE TRAP, asserted rather than remembered. Every look writes to the same path,
    # and the size of the file there is the ONLY evidence that ffmpeg produced anything. A look
    # that produces nothing must report nothing — not the previous look's frame.
    reused = os.path.join(tmp, "reused.jpg")
    chk("a first look produces a frame", asyncio.run(d._one_frame(fade, reused, 20)) > 0)
    chk("and a look that finds nothing reports nothing, not the frame still lying there",
        asyncio.run(d._one_frame(fade, reused, 20, seek=600)) == 0,
        "reading a stale file as a fresh result is how a 'better look' becomes an older one")
    # A CODEC THAT WILL NOT SIT IN AN .MP4 must still get a clip, by re-encoding.
    #
    # Measured on the run that reported this: the site returned LTX 2.3 : 22B (Reference) as
    # ProRes 4444 in a .mov, which cannot be copied into an .mp4 at all. Those are the very
    # results the site already marks as undrawable by a browser, so leaving them clipless
    # would deny a local copy to exactly the cards that have nothing else.
    prores = os.path.join(tmp, "prores.mov")
    build(["-f", "lavfi", "-i", "testsrc=s=512x512:d=6:r=24",
           "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", prores])
    chk("built a ProRes .mov, the shape the site actually returned",
        os.path.exists(prores) and os.path.getsize(prores) > 0)
    # The premise: a straight remux of this genuinely cannot work.
    straight = os.path.join(tmp, "straight.mp4")
    subprocess.run([FFMPEG, "-y", "-i", prores, "-t", "6", "-an", "-c:v", "copy", straight],
                   capture_output=True, timeout=120)
    chk("a straight copy of it really does fail",
        not os.path.exists(straight) or os.path.getsize(straight) == 0,
        "if ProRes now remuxes into mp4, the re-encode below is untested")
    pclip = os.path.join(tmp, "prores_clip.mp4")
    chk("but a clip is still produced, by re-encoding",
        asyncio.run(d.remux_preview_clip(prores, pclip, 60)))
    chk("and it is a real, bounded file",
        0 < os.path.getsize(pclip) <= d._CLIP_MAX_BYTES,
        f"{os.path.getsize(pclip) if os.path.exists(pclip) else 0} bytes")

    # A clip is a nicety. Anything unusable must leave NOTHING behind, or the card would offer
    # a broken local file in place of a working remote one — strictly worse than before.
    junk = os.path.join(tmp, "junk.mp4")
    with io.open(os.path.join(tmp, "notavideo.txt"), "w", encoding="utf-8") as f:
        f.write("this is not a video")
    chk("a source that is not a video produces no clip",
        not asyncio.run(d.remux_preview_clip(os.path.join(tmp, "notavideo.txt"), junk, 20)))
    chk("and leaves no empty file behind for the card to try to play",
        not os.path.exists(junk) or os.path.getsize(junk) == 0)

    print("\n5) THE STILL AND THE CLIP ARE FOUND BY THE SAME NAME")
    # There is no second piece of state saying whether a clip exists — it is derived from the
    # key. That only holds while both sides spell the key identically, which is why the
    # sanitiser is one function and not three copies of a regex.
    key = "job_1786569903768/djxx 5c0ws"
    safe = d._safe_key(key)
    os.makedirs(d._THUMB_CACHE_DIR, exist_ok=True)
    made = os.path.join(d._THUMB_CACHE_DIR, f"{safe}.mp4")
    had = os.path.exists(made)
    try:
        chk("no clip on disk means no clip reported", d.local_clip_for(key) is None or had)
        shutil.copyfile(clip, made)
        chk("a clip on disk is found under the key the still uses",
            d.local_clip_for(key) == f"/_thumb_cache/{safe}.mp4", d.local_clip_for(key))
        with io.open(made, "wb") as f:
            f.write(b"")
        chk("an empty file is not offered as a clip", d.local_clip_for(key) is None,
            "a zero-byte clip would give the card a video that can never play")
    finally:
        if not had:
            try: os.remove(made)
            except OSError: pass
finally:
    shutil.rmtree(tmp, ignore_errors=True)


print("\n6) THE CARD PREFERS THE LOCAL CLIP, and the run records one")
card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
               encoding="utf-8").read()
# The hover <video> must take the local clip when there is one. Checked on the SOURCE of the
# value it plays, not on a comment about it: a comment describing this fix sat in the file
# for as long as the bug did.
chk("the hover plays the local clip when there is one, and the remote url only without one",
    "src={localClip}" in card and "const hoverSrc = thumbUnusable ? null : resultThumb" in card,
    "the local clip has its own pre-warmed element; the remote fallback is the only reader of hoverSrc (C25)")
# THE LOCAL CLIP IS MOUNTED BEFORE THE POINTER ARRIVES, which is the third and last fix for
# "the video is not playing instantly on hover". The first two made the DATA arrive sooner (a
# local clip rather than a signed remote url, then a 512px re-encode rather than a 1440p stream
# copy) and both were real; neither could finish the job, because the remaining delay was that
# the <video> ELEMENT did not exist until the mouse arrived. No file size removes a round of
# element creation, a src assignment and a decoder starting up.
#
# So this checks the SHAPE that makes it instant, not merely which url is preferred: the local
# element is mounted unconditionally for a video model that has a clip, and hover only toggles
# it. A revert to hover-only mounting brings the delay straight back and reads as "it broke
# again", which is what happened three times.
chk("the local clip is mounted before the hover, not created by it",
    # `warm` is the queue's drag gate (C17): false only while a card is being dragged, when nobody
    # hovers to play; outside a drag every built card is still mounted before the pointer arrives.
    "{isVideoModel && !!localClip && warm && (" in card,
    "the local clip element is created on hover again - mounting, fetching and starting a "
    "decoder after the pointer arrives is the delay itself, whatever the file size")
chk("  and it is warm rather than playing", 'preload="metadata"' in card and "loop" in card,
    "without preload the mounted element still has nothing decoded to show")
chk("  and hover only starts it", "void v.play().catch(() => {})" in card,
    "hover has to do nothing but play() for this to be instant")
chk("  and leaving rewinds it", "v.currentTime = 0" in card,
    "resuming mid-clip on the next hover reads as a stutter")
# The REMOTE fallback keeps the old behaviour, and must: those are whole multi-megabyte
# generations and pre-warming a gridful of them is the thing not to do.
chk("the remote fallback is still hover-only",
    "hoverPlay && isVideoModel && !localClip && !!hoverSrc" in card and "src={hoverSrc}" in card,
    "pre-warming remote generations would fetch a gridful of multi-megabyte files unasked")
dash = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
chk("the backfill records the clip alongside the still",
    "dashboard.set_local_clip(nm, _clip, phase=_ph)" in dash,
    "without this the file is cut and then never told to anyone")
chk("the still is grabbed representatively, not as frame one",
    "grab_representative_frame(url, out_jpg, 30" in dash)
chk("and the key sanitiser is shared, not copied",
    dash.count("re.sub(r'[^A-Za-z0-9_.-]', '_'") == 1,
    "two spellings of the key = a clip written under one name and looked for under another")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
