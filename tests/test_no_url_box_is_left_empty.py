"""A URL box that is visible and empty is never submitted that way.

READ OFF THE SITE'S OWN RECORD of the FFMpeg runs from 21 July, which settles two arguments at
once:

    submitted WITH a url   fetched and inspected — one came back "Your video has multiple video
                           tracks. Please re-export your video to include only one video track",
                           which the site could only know by reading our file
    submitted with NONE    "We couldn't access the provided URL. Please verify the link is
                           active, publicly accessible, and correctly entered."

So the failure was never about fetching. It was a form submitted with a URL box revealed and
EMPTY, and the site being asked to fetch nothing. The pass that would have filled it existed and
was deleted on 15 August for two reasons, each half right: it was called by nothing — correct,
which is how a sweep for disconnected safeguards found it — and "the dev backend cannot fetch any
external URL", which is measurably wrong. Dev has fetched pexels, shutterstock, unsplash,
googleapis, HuggingFace and raw.githubusercontent.

RESTORED AS A PRE-CREATE GUARD rather than as an alternative to uploading, and wired into the
submit chokepoint where the other pre-Create rules live, so it covers every caller including the
ones added later.

EVERY KIND OF BOX, as of 21 August. It filled image boxes and skipped the rest, which left Wan
v2.7 [I2V] submitting a revealed, empty audio box — "The audio URL you provided is invalid.
Please use a secure HTTPS URL or a Data URI." Each box now gets a URL of its own kind.

WHAT KEEPS IT SAFE IS THE TARGETING, and that is what this suite spends most of its time on. It
writes only into a box that is EMPTY, whose placeholder is an https example, whose own
surrounding text names a kind of media, and which is not a pointmap, LoRA, mask, depth or
controlnet field. Filling the wrong box is worse than filling none: it puts a picture where a
model expected a control map, and the run still looks like it worked.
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


import oa_form_fillers as fp                                            # noqa: E402

# One page carrying every case at once, so a rule that fires too widely shows up as damage to a
# neighbour rather than as a missing pass somewhere else.
PAGE = """<!doctype html><body>
  <div><span>Reference Image</span>
       <input id="img" type="text" placeholder="https://example.com/image.jpg"></div>
  <div><span>Portrait Photo</span>
       <textarea id="photo" placeholder="https://example.com/photo.png"></textarea></div>
  <div><span>Image URL</span>
       <input id="filled" type="text" placeholder="https://example.com/image.jpg"
              value="https://already.example/there.png"></div>
  <div><span>Pointmap URL</span>
       <input id="pointmap" type="text" placeholder="https://example.com/pointmap.png"></div>
  <div><span>LoRA weights</span>
       <input id="lora" type="text" placeholder="https://example.com/weights.safetensors"></div>
  <div><span>Depth map</span>
       <input id="depth" type="text" placeholder="https://example.com/depth.png"></div>
  <!-- IMAGE-ISH AND EXCLUDED AT THE SAME TIME, which is the only shape that tells the two
       rules apart. Without it, "is this a pointmap" can be deleted entirely and every check
       still passes, because "pointmap" happens not to contain an image word either. This is
       what a ControlNet field really looks like on the site. -->
  <div><span>ControlNet depth image</span>
       <input id="badimg" type="text" placeholder="https://example.com/depth-image.png"></div>
  <!-- THE OTHER KINDS, which this used to skip. Wan v2.7 [I2V] has four slots — two
       images, a video and an audio — each with its own "Use URL" switch. The site asked for
       them on, and the two boxes that were skipped for not being image-ish went to the site
       empty: "The audio URL you provided is invalid. Please use a secure HTTPS URL or a Data
       URI." Each box must now be filled with a URL of ITS OWN kind. -->
  <div><span>Audio track URL</span>
       <input id="audio" type="text" placeholder="https://example.com/audio.mp3"></div>
  <div><span>Video File</span>
       <input id="video" type="text" placeholder="https://example.com/video.mp4"></div>
  <!-- AND A BOX WHOSE KIND CANNOT BE WORKED OUT AT ALL. Without it, "does this box name a
       kind of media" can be deleted and nothing notices, because every other box either
       names one or is excluded for being a pointmap, a LoRA, a depth map, already filled,
       hidden, or not a URL box. -->
  <div><span>Webhook endpoint</span>
       <input id="nokind" type="text" placeholder="https://example.com/callback"></div>
  <div><span>Prompt</span><textarea id="prompt" placeholder="Describe your image"></textarea></div>
  <div style="display:none"><span>Hidden image</span>
       <input id="hidden" type="text" placeholder="https://example.com/image.jpg"></div>
</body>"""

# WHICH KIND EACH BOX MUST END UP WITH — a URL's type has to match its field's, so this
# checks what went in rather than only that something did.
# AN IMAGE BOX WANTS AN IMAGE, NOT SPECIFICALLY A PNG. This asked for ".png" and the image pool
# is three hand-picked PNGs plus 303 links harvested from the site's own published examples,
# plenty of them .jpg — so the check failed whenever the draw came up jpg and passed the rest of
# the time. It refused a commit on 2026-08-29 over d51f4dd0b5c95eabb7b294e5.jpg, which is exactly
# the right thing to put in an image box. A check that fails at random for a correct value trains
# everyone to re-run it until it goes green, which is worse than not having it.
# AND THE SAME APPLIES TO AUDIO AND VIDEO, which this file argued for images and then did not
# do for the other two. The pools hold every format the site publishes examples in, so the draw
# legitimately comes up .flac for audio and .webm for video — and this refused a commit for each
# of them, on values that are exactly right for the box they went in. Twice in one day, each
# time passing on the re-run, which is precisely the "re-run it until it goes green" habit the
# comment above warns about.
#
# The property worth checking is the KIND, not the container. Both lists are the same media
# vocabulary the engine itself routes by.
FILL = {"img": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp"),
        "photo": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp"),
        "audio": ("mp3", "wav", "flac", "m4a", "ogg", "opus", "aac", "aiff"),
        "video": ("mp4", "webm", "mov", "mkv", "avi", "m4v")}
LEAVE = ["filled", "pointmap", "lora", "depth", "badimg", "nokind", "prompt", "hidden"]


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page()
            await pg.set_content(PAGE)
            await pg.wait_for_timeout(120)
            await fp._fill_visible_urlmode_image_fields(pg, "Probe")
            vals = await pg.evaluate(
                "(ids) => Object.fromEntries(ids.map(i =>"
                " [i, document.getElementById(i).value]))", list(FILL) + LEAVE)

            for i, want in FILL.items():
                chk("the empty %r URL box is filled" % i,
                    vals[i].startswith("http"),
                    "left empty — the form goes to the site asking it to fetch nothing, and "
                    "comes back 'We couldn't access the provided URL'")
                wants = (want,) if isinstance(want, str) else want
                chk("  and with a URL of its own kind (%s)" % vals[i][-28:],
                    any(w in vals[i].lower() for w in wants),
                    "a URL of the wrong kind is its own failure: 'We couldn't access the video "
                    "from the provided URL' is what a picture in a video box gets")

            # WIDENING A CHECK CAN QUIETLY NEUTER IT. The image expectation above was loosened
            # from ".png" to the image extensions, because a .jpg in an image box is correct and
            # was failing at random. Loosen it once more — to "anything containing http" — and it
            # would pass for a video in an image box, which is the whole failure it exists to
            # catch. So the matcher is asked, here, to still say no.
            _img_wants = FILL["img"]
            chk("  and the kind check still rejects a video in an image box",
                not any(w in "https://x.example/clip.mp4" for w in _img_wants),
                "widened until it accepts anything — the check is decoration now")
            chk("  and still rejects an image in a video box",
                not any(w in "https://x.example/photo.jpg" for w in FILL["video"]),
                "the video expectation would take a picture")

            chk("  and a box that already had a value keeps it",
                vals["filled"] == "https://already.example/there.png",
                "it overwrote a URL somebody had already put there")
            chk("  and an image field that is ALSO a depth map is left alone",
                vals["badimg"] == "",
                "the exclusion lost to the image words beside it — this is the one shape where "
                "the two rules disagree, and a picture in a control-map slot still looks like a "
                "successful run")
            chk("  and a box whose kind cannot be worked out is left alone",
                vals["nokind"] == "",
                "it fills any URL box it can see, which is how a pointmap gets a photograph")
            for i in ("pointmap", "lora", "depth"):
                chk("  and the %s box is left alone" % i, vals[i] == "",
                    "a picture was put where the model expects a control map, which is worse "
                    "than leaving it empty: the run still looks like it worked")
            chk("  and the prompt box is left alone", vals["prompt"] == "",
                "a URL was typed into the prompt")
            chk("  and a hidden box is left alone", vals["hidden"] == "",
                "a field the user cannot see was filled, which can enable a mode nobody chose")
        finally:
            await b.close()


asyncio.run(main())

print()
print("AND IT RUNS BEFORE CREATE IS PRESSED")
create = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the submit path calls it", "_fill_visible_urlmode_image_fields(page" in create,
    "restored and wired to nothing, which is exactly the state it was deleted for")
chk("  at the same moment as the other pre-Create rules",
    create.index("_enforce_published_field_rules(page")
    < create.index("_fill_visible_urlmode_image_fields(page")
    < create.index("for i in range(60)"),
    "it runs somewhere a later pass can undo, which is how the field rules were defeated for "
    "months before they were moved here")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
