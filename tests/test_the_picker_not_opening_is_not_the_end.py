"""When the site's file picker will not open, a local file goes in instead.

WHAT HAPPENED. Moonvalley - Marey [I2V] requires an image. The 25/75 rule sent that upload to the
site's own picker, and the picker was not there:

    open_file_browser: found 0 Browse button(s)
    open_file_browser: no visible Browse button found
    !! an image was asked for and the slot is still empty — this model is about to be submitted
       without it
    ⚠️  submitting 'Moonvalley - Marey' WITHOUT an image

Thirty minutes later the site said "We couldn't create your video at this time. Please try again
later, or try with different content." It had been handed no picture at all. That is not the
site's fault, and it is not a fair test of the model either — the one input the model exists to
use was missing.

THE ROUTE THAT WAS MISSING is the mirror of one that already existed. A failed LOCAL upload falls
through to the picker; a picker that will not open fell through to nothing. All three pickers —
image, video and audio — gave up the same way, so the fix is one function all three call.

WHAT THIS SUITE HAS TO PROVE, and it is not "the call is written":
  the fallback fires        a page with no Browse button still ends up with a file in the slot
  it is the right kind      an audio slot gets audio, not whatever pool came first
  it does not loop          when the local route was already spent, it is not spent again
  and it is honest          an empty pool reports failure rather than claiming success

Driven against a real browser and the real pools. A source check cannot tell you whether a file
reached the input.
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


import oa_platform_picks as up     # the doors live here since E5       # noqa: E402
from oa_current_model import RUN                                        # noqa: E402

# THE SHAPE THAT BROKE, as the catalogue records it: one required Image File slot, its own accept
# list, its own placeholder — and NO "Browse Uploaded Files" button anywhere on the page.
NO_BROWSE = """<!doctype html><body><div style="width:600px">
  <div class="slot">
    <div class="generation-field-label">Image File</div>
    <div class="dropzone">
      <input type="file" accept=".jpg,.jpeg,.png,.gif,.webp">
      <span>Click to upload or drag &amp; drop</span>
    </div>
  </div>
  <button>Create</button>
</div></body>"""

AUDIO_NO_BROWSE = NO_BROWSE.replace("Image File", "Audio File").replace(
    ".jpg,.jpeg,.png,.gif,.webp", ".mp3,.wav,.ogg,.m4a,.flac,.aiff")


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 900, "height": 700})

        async def files_in_slot():
            return await pg.evaluate(
                "() => { const i = document.querySelector('input[type=file]');"
                " return i && i.files ? i.files.length : -1 }")

        async def name_in_slot():
            return await pg.evaluate(
                "() => { const i = document.querySelector('input[type=file]');"
                " return i && i.files && i.files[0] ? i.files[0].name : '' }")

        print("1) THE WHOLE PATH — the picker is absent and the slot still gets filled")
        # Force the platform route, which is what the run did: a general-pool model at 25/75
        # picking the 75. Nothing about the fallback depends on which route was chosen, but the
        # bug only appears on that one, so it is the one driven here.
        RUN.model_name = "Moonvalley - Marey [I2V]"
        RUN.platform_name = "Moonvalley - Marey"
        _real_random = up.random.random
        up.random.random = lambda: 0.99          # → the platform picker, every time
        try:
            await pg.set_content(NO_BROWSE)
            got = await up.upload_image_from_platform(pg)
            chk("the upload reports success", got is True,
                "it returned %r, and the decorator then records 'an image was asked for and "
                "the slot is still empty'" % (got,))
            n = await files_in_slot()
            chk("  and a file really is in the slot (%s)" % n, n == 1,
                "the model would be submitted without the one input it exists to use")
            nm = await name_in_slot()
            chk("  a picture, from the pool (%s)" % nm,
                nm.rsplit(".", 1)[-1].lower() in up._IMG_EXTS, nm)
        finally:
            up.random.random = _real_random

        print()
        print("2) AND THE RIGHT KIND FOR THE SLOT")
        # WHAT THIS ASKS, and why it is not "is the file in the slot an audio file". The floor
        # every file lands on substitutes a correct-type file when a caller aims a wrong one at
        # a slot — so reading the slot afterwards passes even when this function reaches for the
        # picture pool. Proven: a mutation swapping the audio pool for the image pool went
        # unnoticed here until this was changed to watch the CHOICE instead of the outcome.
        # The floor covering for a caller is exactly the bug class this session started with.
        _asked = []
        _real_pick_kind = up._pick_local_media
        up._pick_local_media = lambda f, e, media_type=None, **k: (
            _asked.append(media_type) or _real_pick_kind(f, e, media_type=media_type, **k))
        try:
            await pg.set_content(AUDIO_NO_BROWSE)
            got = await up._local_file_because_the_picker_will_not_open(pg, "audio")
        finally:
            up._pick_local_media = _real_pick_kind
        chk("an audio slot gets audio", got is True and await files_in_slot() == 1)
        chk("  and the audio pool is the one it reached for (%s)" % (_asked,),
            _asked and all(k == "audio" for k in _asked),
            "it asked for %r — the floor then substitutes an audio file and hides it" % (_asked,))
        nm = await name_in_slot()
        chk("  ending in an audio file (%s)" % nm,
            nm.rsplit(".", 1)[-1].lower() in up._AUDIO_EXTS, nm)

        print()
        print("3) IT DOES NOT REPEAT A ROUTE THAT ALREADY FAILED")
        await pg.set_content(NO_BROWSE)
        got = await up._local_file_because_the_picker_will_not_open(
            pg, "image", already_tried=True)
        chk("a local upload already spent is not spent again", got is False,
            "the local route failed once in this call; running it again repeats a failure "
            "rather than recovering from one")
        chk("  and nothing was put in the slot", await files_in_slot() == 0)

        print()
        print("4) AND AN EMPTY POOL IS REPORTED, NOT PAPERED OVER")
        _real_pick = up._pick_local_media
        up._pick_local_media = lambda *a, **k: None
        try:
            await pg.set_content(NO_BROWSE)
            got = await up._local_file_because_the_picker_will_not_open(pg, "image")
            chk("nothing to upload means no", got is False,
                "it claims success with an empty slot, which is the failure this whole thing "
                "is about")
        finally:
            up._pick_local_media = _real_pick

        RUN.model_name = RUN.platform_name = None
        await b.close()


asyncio.run(main())

# ── AND ALL THREE PICKERS USE IT ────────────────────────────────────────────────────────────
# The point of one function is that the next picker added inherits it. Asked of the source
# because there are three call sites and this suite drives one of them; what it checks is that
# the other two are not still returning a bare False.
print()
print("5) EVERY PICKER, NOT JUST THE IMAGE ONE")
import ast  # noqa: E402
import io  # noqa: E402

src = io.open("oa_platform_picks.py", encoding="utf-8").read()
tree = ast.parse(src)


def body_of(name):
    for n in ast.walk(tree):
        if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name == name:
            return ast.unparse(n)
    return ""


# The image picker's panel-open fallback moved WITH the platform flow into
# _pick_image_from_platform (shared by the odds function and the split door) — so the check
# follows the delegate: the caller must delegate, and the fallback must live in the delegate.
_delegate = body_of("upload_image_from_platform")
chk("the image uploader delegates its platform flow",
    "_pick_image_from_platform" in _delegate,
    "the platform section was extracted; a caller that stopped delegating has no picker at all")
for fn, kind in (("_pick_image_from_platform", "image"),
                 ("_open_the_picker_on_the_videos_tab", "video"),
                 ("select_audio_from_platform", "audio")):
    body = body_of(fn)
    chk("the %s picker falls back to a local file" % kind,
        "_local_file_because_the_picker_will_not_open" in body,
        "%s still gives up when the panel will not open, so a required slot goes empty and "
        "the model is submitted without it" % fn)
    # AND NOT AT THE WRONG MOMENT: the fallback belongs where the panel failed to open, not
    # where the picker opened and simply had nothing of this type — that case has its own
    # type-detecting fallback and must keep it.
    if fn == "_open_the_picker_on_the_videos_tab":
        chk("  and the videos tab keeps its own type-detecting fallback",
            "_detect_slot_media_type" in body,
            "the 'picker opened but holds no video' case lost the fallback that reads what the "
            "slot actually wants")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
