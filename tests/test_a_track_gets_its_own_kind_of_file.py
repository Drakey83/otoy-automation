"""An FFMpeg track gets the kind of file IT takes, on every run and not just the first.

THE MAPPING IS NOT THE OBVIOUS ONE, and it was settled by two rejections rather than by
reading the form. A track's Type names its OUTPUT stream, not its input file:

    a track typed 'video'  is COMPOSED FROM STILL IMAGES
    a track typed 'audio'  takes audio

Handing every box an image was rejected on the audio track ('Validation failed for field
"Tracks", item No.: 1'). Matching the file to the track's own name — the reading anyone
would take — was rejected on the video one ('Invalid content type: application/octet-stream.
Expected: image/'). Each half of the mapping is held up by one of those.

MEASURED ON THE REAL FORM, 19 August, by opening FFMpeg API (Compose) and dumping every
control after our fill. Three separate faults were visible at once, and each had been hidden
by the one before it:

  1. Track 2 is typed 'audio' — our own fill types it that way, a few lines above — and it
     was handed a PNG. The site's answer was 'Invalid form configuration. Validation failed
     for field "Tracks", item No.: 1', which is exactly right, and had been read for months
     as an opaque FFMpeg mystery. `url_pool_for` already existed for precisely this, and its
     docstring says it is there "so a new URL-mode caller cannot repeat the original mistake
     by reaching for whichever pool is imported at the top of its file". This caller was
     doing exactly that.

  2. THE SITE REMEMBERS THIS FORM. The URL pass only ran when step 1 reported a "Use URL"
     toggle newly flipped on, so on every run after the very first the toggles were already
     on, the count was zero, and the whole pass was skipped. Nothing said so, because a pass
     that does not run prints nothing. The probe found both switches already true and both
     boxes still holding a file from a much earlier run.

  3. And because the pass skips non-empty boxes — right everywhere else — the wrong file
     stayed put forever once written.

WHAT KEEPS (3) SAFE is that only OUR OWN hosted files are replaced. A URL from anywhere else
is somebody's deliberate choice, and this must never overwrite it; there is a case for that
below and it is the one that matters most.

Driven through a real browser, because the matching is done in the page by document order —
every control of track 1 appears before every control of track 2, so the nearest PRECEDING
'Type' box is a URL box's track type. Climbing the DOM for a track container is the fragile
version of this: the nesting is React's and has changed before, while the order on screen is
what a person reads.
"""

import asyncio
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


import oa_form_fillers as fp                                            # noqa: E402
from oa_current_model import RUN                                        # noqa: E402
from oa_media_pools import url_pool_for                                 # noqa: E402

AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".m4v")

# One of OUR OWN image URLs, so the "wrong kind of file, but ours" case is exercised with a
# real value rather than an invented one — the replacement is deliberately keyed on the URL
# being from our pools.
OURS_IMAGE = url_pool_for("image")[0]
NOT_OURS = "https://example.invalid/somebody-elses-choice.png"


def page_html(track2_url):
    """Two tracks, shaped the way the real form is: an Id and a Type box, then a URL box whose
    placeholder is an https example. The toggles are ALREADY ON, which is the state every run
    after the first actually meets."""
    def track(n, kind, url):
        return (
            '<div class="track">'
            '<div>Id</div><textarea>track%d</textarea>'
            '<div>Type</div><textarea>%s</textarea>'
            '<div>Timestamp</div><input type="number" value="0">'
            '<div>Duration</div><input type="number" value="3000">'
            '<div>Use URL</div><button role="switch" aria-checked="true"></button>'
            '<textarea placeholder="https://example.com/image.jpg">%s</textarea>'
            '</div>' % (n, kind, url))
    return ("<!doctype html><body>"
            + track(1, "video", "")
            + track(2, "audio", track2_url)
            + "</body>")


async def read_urls(pg):
    return await pg.evaluate(
        "() => Array.from(document.querySelectorAll('textarea'))"
        ".filter(t => /^https?:/.test(t.placeholder || ''))"
        ".map(t => (t.value || ''))")


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            RUN.model_name = RUN.platform_name = "FFMpeg API (Compose)"

            print("1. EACH TRACK GETS ITS OWN KIND, with the toggles ALREADY on")
            pg = await b.new_page()
            await pg.set_content(page_html(""))
            await pg.wait_for_timeout(100)
            await fp._fill_ffmpeg_form(pg)
            await pg.wait_for_timeout(300)
            got = await read_urls(pg)
            chk("both URL boxes were filled at all (%d)" % len([g for g in got if g]),
                len([g for g in got if g]) == 2,
                "the pass was gated on having just flipped a toggle, and the site remembers "
                "this form — so on every run after the first it did nothing at all, silently")
            # A VIDEO TRACK TAKES A VIDEO — and this assertion said the exact opposite for a
            # year, on a real measurement: "Invalid content type: application/octet-stream.
            # Expected: image/", returned for a video track handed an .mp4. The site's
            # answer has since changed, and it was measured twice on 2026-08-26 with the
            # old mapping still in force: "Invalid content type: image/png. Expected:
            # video/" on Compose, then the same on Extract frame. Two rejections naming
            # video/ outrank one naming image/. An IMAGE track still takes an image, because
            # that one has never been ambiguous.
            #
            # KEPT AS AN ASSERTION RATHER THAN DELETED: the mapping is the thing that broke
            # three models in the run of 2026-08-25, and if the site changes its mind again
            # this is where that shows up as a failing test rather than as three models
            # quietly failing all night.
            chk("  the video track got a VIDEO, which is what the site now asks for (%s)"
                % (got[0].split("/")[-1] if got and got[0] else "nothing"),
                bool(got) and got[0].lower().endswith(VIDEO_EXTS),
                "a video track was handed something else; the site answers 'Expected: video/'")
            chk("  the audio track got an audio file (%s)"
                % (got[1].split("/")[-1] if len(got) > 1 and got[1] else "nothing"),
                len(got) > 1 and got[1].lower().endswith(AUDIO_EXTS),
                "this is the whole bug: an audio track holding a picture, and the site "
                "answering that Tracks item No. 1 failed validation, every single time")
            await pg.close()

            print("2. AND A FILE OF OURS OF THE WRONG KIND IS REPLACED")
            pg = await b.new_page()
            await pg.set_content(page_html(OURS_IMAGE))
            await pg.wait_for_timeout(100)
            await fp._fill_ffmpeg_form(pg)
            await pg.wait_for_timeout(300)
            got = await read_urls(pg)
            chk("the audio track's leftover image is replaced with audio (%s)"
                % (got[1].split("/")[-1] if len(got) > 1 else "?"),
                len(got) > 1 and got[1].lower().endswith(AUDIO_EXTS),
                "skipping a box that already has something is right everywhere else, and "
                "here it kept the wrong file in place forever — the site remembers the form, "
                "so it is never empty again after the first run")
            await pg.close()

            print("3. AND A URL THAT IS NOT OURS IS NEVER TOUCHED")
            pg = await b.new_page()
            await pg.set_content(page_html(NOT_OURS))
            await pg.wait_for_timeout(100)
            await fp._fill_ffmpeg_form(pg)
            await pg.wait_for_timeout(300)
            got = await read_urls(pg)
            chk("somebody else's URL survives", len(got) > 1 and got[1] == NOT_OURS,
                "it overwrote a value this project did not put there — the replacement is "
                "only ever allowed to correct OUR OWN files, and without that limit this "
                "pass silently discards a deliberate choice")
            await pg.close()
        finally:
            await b.close()


asyncio.run(main())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
