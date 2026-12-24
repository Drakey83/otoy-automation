"""Every finished card ends up with a picture: the render, else the photo we sent, else the icon.

THE REPORT, pointing at "Meshy v6 (Multi Image) Preview": "why is there no thumbnail... it
should [show] its thumbnail, then fall back to its upload picture and then fall back to the
icon."

That card had nothing. It finished as started-but-never-confirmed, so the site never produced a
generation record for it — and the middle step of that chain, the photo that went in, was being
read out of the SITE's copy of our input, off that very record. No record, no fallback. The one
case where the fallback is most needed is the one case it could not work.

We know what we uploaded. It is a file on this machine, and it was ours before the site ever
saw it. Remembering it as it is sent makes the fallback unconditional.

TWO PROPERTIES, both defended below:
  * it NEVER pre-empts a real result — it runs once, at the very end, over cards that have no
    picture at all, so a mesh render or a video frame always wins;
  * it is per MODEL, not "the last thing uploaded" — the fallback is applied at the end of the
    run, by which point eighty other models have been filled, and a single remembered value
    would give every card the same picture.
"""
import io
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import asyncio  # noqa: E402

import oa_dashboard as dash  # noqa: E402
import oa_upload as up
import oa_current_model as cm  # noqa: E402
from oa_current_model import RUN  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


TMP = tempfile.mkdtemp(prefix="otoy_cardpic_")
_REAL_CACHE = dash._THUMB_CACHE_DIR
dash._THUMB_CACHE_DIR = os.path.join(TMP, "_thumb_cache")

PIC_A = os.path.join(TMP, "dragon_front.jpg")
PIC_B = os.path.join(TMP, "chair.jpg")
io.open(PIC_A, "wb").write(b"\xff\xd8\xff" + b"A" * 900 + b"\xff\xd9")
io.open(PIC_B, "wb").write(b"\xff\xd8\xff" + b"B" * 900 + b"\xff\xd9")


class FakeDash:
    def __init__(self, results):
        self.results = results
        self.edit_results = {}
        self.saved = []

    def set_local_thumb(self, name, url, phase='main'):
        store = self.edit_results if phase == 'edit' else self.results
        if name in store:
            store[name]['local_thumb'] = url
            self.saved.append((name, url, phase))


def remember(model, path):
    """Record an upload exactly the way the uploader does — through RUN."""
    RUN.reset_for_run()
    RUN.begin_model(name=model, platform_name=model, model_type="I23D",
                    text_fields=[], help_tooltips=[], started_at=0)
    cm.record_uploaded_image(path)


try:
    print("1) THE MODEL IT WAS REPORTED FOR — finished, never confirmed, no record")
    cm._LAST_UPLOADED_IMAGE.clear()
    remember("Meshy v6 (Multi Image) Preview", PIC_A)
    d = FakeDash({"Meshy v6 (Multi Image) Preview": {"status": "success_pending"}})
    asyncio.run(dash._fall_back_to_what_we_uploaded(d))
    got = d.results["Meshy v6 (Multi Image) Preview"].get("local_thumb")
    chk("the card gets a picture", bool(got), "it had none at all — not even the icon path")
    chk("and it is the file we actually sent",
        bool(got) and io.open(os.path.join(dash._THUMB_CACHE_DIR,
                                           os.path.basename(got)), "rb").read()
        == io.open(PIC_A, "rb").read())

    print("\n2) IT NEVER OVERRIDES A REAL RESULT")
    cm._LAST_UPLOADED_IMAGE.clear()
    remember("Has A Render", PIC_A)
    d = FakeDash({"Has A Render": {"status": "success", "local_thumb": "/_thumb_cache/real.jpg"}})
    asyncio.run(dash._fall_back_to_what_we_uploaded(d))
    chk("a card with a render keeps it",
        d.results["Has A Render"]["local_thumb"] == "/_thumb_cache/real.jpg",
        "the mesh render is the point; the input photo is the consolation")
    chk("and nothing was written for it", d.saved == [], d.saved)

    print("\n3) A FAILED MODEL is not dressed up as a result")
    cm._LAST_UPLOADED_IMAGE.clear()
    remember("Broke", PIC_A)
    d = FakeDash({"Broke": {"status": "failed", "error": "site said no"}})
    asyncio.run(dash._fall_back_to_what_we_uploaded(d))
    chk("a failure gets no picture", not d.results["Broke"].get("local_thumb"),
        "a red card showing a nice photo reads as though something was produced")

    print("\n4) PER MODEL — not 'whatever was uploaded last'")
    # This is the one that matters at the end of a run: by then every model has been filled,
    # and a single remembered value would hand every card the same picture.
    cm._LAST_UPLOADED_IMAGE.clear()
    remember("First Model", PIC_A)
    remember("Second Model", PIC_B)
    d = FakeDash({"First Model": {"status": "success"}, "Second Model": {"status": "success"}})
    asyncio.run(dash._fall_back_to_what_we_uploaded(d))
    a = io.open(os.path.join(dash._THUMB_CACHE_DIR,
                             os.path.basename(d.results["First Model"]["local_thumb"])), "rb").read()
    b = io.open(os.path.join(dash._THUMB_CACHE_DIR,
                             os.path.basename(d.results["Second Model"]["local_thumb"])), "rb").read()
    chk("each card gets its own upload", a == io.open(PIC_A, "rb").read()
        and b == io.open(PIC_B, "rb").read(),
        "both cards showing the same photo is the failure this guards")

    print("\n5) ONLY THE FIRST image of a model is kept")
    cm._LAST_UPLOADED_IMAGE.clear()
    remember("Multi Image", PIC_A)
    cm.record_uploaded_image(PIC_B)     # same model, second slot
    chk("a multi-image model keeps its first upload",
        cm.last_uploaded_image("Multi Image") == PIC_A,
        "later slots are usually a back view or a texture, not the subject")

    print("\n6) NOTHING TO FALL BACK TO is survivable")
    cm._LAST_UPLOADED_IMAGE.clear()
    d = FakeDash({"Text To Audio": {"status": "success"}})
    asyncio.run(dash._fall_back_to_what_we_uploaded(d))
    chk("a model that uploaded nothing keeps its icon",
        not d.results["Text To Audio"].get("local_thumb"),
        "an audio model has nothing to show, and inventing something would be worse")
    remember("Vanished", os.path.join(TMP, "deleted.jpg"))
    d = FakeDash({"Vanished": {"status": "success"}})
    asyncio.run(dash._fall_back_to_what_we_uploaded(d))
    chk("a file that no longer exists is skipped, not crashed on",
        not d.results["Vanished"].get("local_thumb"))

    print("\n6b) THE PHOTO IS NEVER SHOWN FIRST AND THEN SWAPPED")
    # Reported after the fallback shipped: "the upload images are showing up first on the 3d
    # cards as thumbnails and then switching to the generated mesh thumbnails."
    #
    # There were TWO fallbacks. The old one fired the instant a result appeared — the moment
    # the preview check found the site's "thumbnail" to be the mesh file — and put the site's
    # copy of our input photo on the card. Seconds later the real render arrived and replaced
    # it, in full view. That eager path was written when the input photo was the best a 3D card
    # could ever get; it is not any more, so it is gone entirely. One fallback, at the end,
    # in one direction.
    src = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
    chk("the eager promotion is gone", "_LAST_3D_FALLBACK" not in src,
        "it fired on the preview verdict, long before any render had been fetched")
    chk("nothing substitutes an input image when a preview is missing",
        "if not th:\n                th = _fallback" not in src,
        "that put the photo in the card's own thumbnail slot, with the same visible swap")
    chk("there is exactly ONE moment it can fire",
        src.count("await _fall_back_to_what_we_uploaded(") == 1,
        "a second call site is a second moment the photo can appear — which is precisely "
        "what produced the visible swap")

    print("\n7) IT RUNS AT THE END, after every real attempt")
    src = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
    chk("the backfill calls it", "_fall_back_to_what_we_uploaded(dashboard)" in src)
    # Compare positions INSIDE the backfill, not against the function's own definition —
    # which sits earlier in the file and made this read the wrong two offsets.
    body = src[src.index("async def _backfill_all_result_urls"):]
    chk("after the thumbnail loop has finished",
        body.index("_fall_back_to_what_we_uploaded(dashboard)") > body.index("_mesh_tries[(nm, _ph)]"),
        "running it earlier would put the input photo on a card whose render was still coming")
    upsrc = io.open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
    chk("the upload is recorded at the single chokepoint",
        "record_uploaded_image(file_path)" in upsrc,
        "every image upload routes through _upload_image_smart — recording anywhere else "
        "would cover some models and not others")
finally:
    dash._THUMB_CACHE_DIR = _REAL_CACHE
    shutil.rmtree(TMP, ignore_errors=True)

print("\nAND EVERY FINISHED CARD ENDS UP WITH SOMETHING TO OPEN")
# A PICTURE AND A LINK ARE DIFFERENT THINGS, and giving up on one was giving up on both.
#
# Reported from the board: an audio card, green and confirmed, showing nothing at all. Its
# entire record was status, duration and a queue id — no link, so there was nothing to click
# even though the generation exists and the site's history page can find it. One of forty-one
# on that run, and it will be an audio one every time: audio never grows the thumbnail this
# backfill waits for, so it always reaches the give-up branch.
#
# The link was never per-generation anyway — it is a search into /history — so it needs no
# record matched and could always have been written.
import io as _io_l                                                       # noqa: E402
import os as _os_l                                                       # noqa: E402

_dash = _io_l.open(_os_l.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
_giveup = _dash[_dash.index("elif _fetch_tries.get((nm, _ph), 0) >= ("):]
_giveup = _giveup[:_giveup.index("_cache_tried.add((nm, _ph))") + 40]
chk("giving up on the picture still leaves a link",
    "dashboard.set_result_url(nm, _fallback, None, phase=_ph)" in _giveup,
    "a green card with nothing to click is what was reported")
chk("  and the link is a history search, which needs no record matched",
    "history?search=" in _giveup,
    "requiring the exact generation is why it was thrown away")
chk("  written only when the card has none of its own",
    "if not (_st.get(nm) or {}).get('result_url'):" in _giveup,
    "a real per-generation link must never be overwritten by the fallback")
chk("  and it says so, rather than filling the field silently",
    "a link to its generation in the history instead" in _giveup)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
