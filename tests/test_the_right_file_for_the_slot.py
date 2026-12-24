"""What kind of file a field wants, and what kind a file is — the two decisions behind
every wrong-file-in-the-wrong-slot failure.

THREE PURE FUNCTIONS IN oa_upload.py, each written after a real failure, none with a test.
They take a dictionary or a filename and return a string; there is no reason they were ever
untested except that the module around them needs a browser and these do not.

  _schema_file_media_type — is this field a file at all, and of what kind?
  _media_type_of          — what kind of file is this, by its own extension?
  _wants_a_data_uri       — does the field want the image inline as TEXT rather than uploaded?

WHY EACH ONE MATTERS, in the words of the bug that produced it:

  * "image" is a substring of "num_images". A plain integer was treated as an image upload:
    its default never got set, a spurious upload could fire, and the description of what was
    missing looked for a file input that did not exist, so it silently omitted the real
    missing field. The fix is a TYPE guard, and a type guard is precisely the thing that can
    be subtly wrong while the code still reads correctly.
  * A video slot legitimately shows an <img> poster frame for a moment, and reading THAT
    instead of the extension deleted correct files 44 times in one run.
  * Two models failed six times with "We couldn't find the page or feature you requested",
    which reads like a broken page and is not: they are realtime endpoints that want the
    image inline as base64, and we kept uploading a file. Their sibling models, which take an
    ordinary upload, passed in the same run.

ALL THREE ARE CLASSIFIERS, and a classifier is only as good as its NEGATIVE cases. Saying yes
to an image field is easy; the whole value is in saying no to num_images, no to an enum, no to
a nullable integer, and no to a description that merely mentions a URL.
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_upload as U                                                   # noqa: E402
import oa_platform_picks as P  # _wants_a_data_uri lives here since E5  # noqa: E402

print("1) WHICH SCHEMA FIELDS ARE FILES, AND OF WHAT KIND")
for key, spec, want in (
        ("image_url",        {"type": "string"},  "image"),
        ("reference_image",  {"type": "string"},  "image"),
        ("mask_url",         {"type": "string"},  "image"),
        ("audio_url",        {"type": "string"},  "audio"),
        ("voice_file",       {"type": "string"},  "audio"),
        ("video_url",        {"type": "string"},  "video"),
        ("footage_file",     {"type": "string"},  "video"),
):
    got = U._schema_file_media_type(key, spec)
    chk(f"{key} is a {want} field", got == want, f"got {got!r}")

print("\n2) AND WHICH ONLY LOOK LIKE ONE — the substring trap")
# THE MEASURED BUG. Every one of these has a media word inside its name and is a plain value.
for key, spec in (
        ("num_images",             {"type": "integer"}),
        ("image_strength",         {"type": "number"}),
        ("image_guidance_scale",   {"type": "number"}),
        ("mask_threshold",         {"type": "number"}),
        ("enable_audio",           {"type": "boolean"}),
        # A nullable number is usually spelled as a branch, not a plain type — the guard has to
        # look inside anyOf/oneOf or it waves these through.
        ("video_length",           {"anyOf": [{"type": "integer"}, {"type": "null"}]}),
        ("image_size",             {"oneOf": [{"type": "number"}, {"type": "null"}]}),
        # An enum is a choice, never an upload, whatever its name suggests.
        ("image_format",           {"type": "string", "enum": ["png", "jpg"]}),
):
    got = U._schema_file_media_type(key, spec)
    chk(f"{key} is NOT a file", got is None,
        f"got {got!r} — a plain value treated as an upload means its default is never set, "
        f"and the report of what is missing looks for a file input that does not exist")

chk("a prompt is not a file", U._schema_file_media_type("prompt", {"type": "string"}) is None)
chk("nor is a bare text field", U._schema_file_media_type("text", {"type": "string"}) is None)
chk("and a nameless field does not crash it",
    U._schema_file_media_type("", {}) is None and U._schema_file_media_type(None, None) is None)


print("\n3) WHAT KIND OF FILE THIS IS, BY ITS OWN EXTENSION")
for path, want in (("shot.png", "image"), ("shot.JPG", "image"), ("art.webp", "image"),
                   ("clip.mp4", "video"), ("clip.MOV", "video"), ("clip.webm", "video"),
                   ("clip.mkv", "video"), ("clip.avi", "video"), ("clip.m4v", "video"),
                   ("speech.mp3", "audio"), ("speech.WAV", "audio")):
    got = U._media_type_of(path)
    chk(f"{path} is {want}", got == want, f"got {got!r}")
chk("something unrecognised is left alone", U._media_type_of("notes.txt") is None,
    repr(U._media_type_of("notes.txt")))
chk("  and so is nothing at all",
    U._media_type_of("") is None and U._media_type_of(None) is None)

# A LIST IS A REAL CALLER, not a defensive flourish: the multi-view 3D profile drops eight
# angles into one dropzone. Without this, str(list) gets parsed as a filename — the extension
# comes out as "jpg']" — and every multi-view upload records no type at all.
chk("a list of angles takes its type from the first one",
    U._media_type_of(["a/one.jpg", "a/two.jpg", "a/three.jpg"]) == "image",
    repr(U._media_type_of(["a/one.jpg", "a/two.jpg"])))
chk("  and an empty list does not become a filename",
    U._media_type_of([]) is None, repr(U._media_type_of([])))


print("\n4) WHICH FIELDS WANT THE IMAGE INLINE, NOT UPLOADED")
# The site says so in its own words and we were not listening — six failures across two models
# with a message that reads like a broken page: "We couldn't find the page or feature you
# requested."
for spec, want, why in (
        ({"description": "Base64-encoded image data URI for editing. CDN URLs are not "
                         "supported for realtime."}, True, "FLUX.2 [klein] Realtime"),
        ({"description": "Reference image (data URI, JPEG/PNG/WebP, min 512x512) for "
                         "character swap"}, True, "Decart - Lucy 2.5 (Realtime)"),
        ({"title": "Image as base64"}, True, "the word can be in the title too"),
        # THE NEGATIVES ARE THE POINT. Its siblings take an ordinary upload and passed in the
        # same run; treating those as inline would break four working models to fix two.
        ({"description": "URL of the video to edit"}, False, "the sibling Decart models"),
        ({"description": "Reference image for the character"}, False, "an ordinary upload"),
        ({}, False, "a field that says nothing"),
):
    got = P._wants_a_data_uri(spec)
    chk(f"{'wants it inline' if want else 'takes an upload'}: {why}", got == want,
        f"got {got!r} for {spec}")

print()
print("A MEDIA URL MUST BE THE KIND ITS FIELD ASKS FOR — the pre-Create guard")
# The site says this outright when we get it wrong ("Invalid content type: image/png.
# Expected: video/") and said it four times in the run of 2026-08-25: three FFMpeg models
# whose schema reads "URL of the video file to use as the video track" were handed images,
# and LTX v2 [I2V] was handed a .flac where an image belongs. All four were knowable from
# the form itself before Create. Driven against a real page, not read from the source.
import asyncio as _aio2                                                 # noqa: E402
import oa_form_prefill as _P   # the guard lives with the site-stated rules  # noqa: E402
from oa_current_model import RUN as _RUN2                               # noqa: E402

_FORM = """<!doctype html><html><body>
 <div><div class="generation-field-label">Video Url</div>
   <textarea>https://cdn.example.com/otoy_pic.png</textarea></div>
 <div><div class="generation-field-label">Audio Url</div>
   <textarea>https://cdn.example.com/otoy_pic.png</textarea></div>
 <div><div class="generation-field-label">Prompt</div>
   <textarea>a cat on a table</textarea></div>
 <div><div class="generation-field-label">Reference Url</div>
   <textarea>https://cdn.example.com/mystery.bin</textarea></div>
</body></html>"""


async def _drive_the_guard():
    from playwright.async_api import async_playwright
    async with async_playwright() as _pw:
        _b = await _pw.chromium.launch(headless=True)
        _pg = await _b.new_page()
        await _pg.goto("about:blank")
        await _pg.set_content(_FORM)
        _RUN2.model_name = _RUN2.platform_name = "FFMpeg API (Merge audio-video)"
        _n = await _P.media_urls_must_match_their_fields(_pg)
        _vals = await _pg.evaluate(
            "() => Array.from(document.querySelectorAll('textarea')).map(t => t.value)")
        await _b.close()
        return _n, _vals


_swaps, _vals = _aio2.run(_drive_the_guard())
_ext = lambda u: u.split("?")[0].rsplit(".", 1)[-1].lower()
chk("a video field holding an image is corrected before Create", 
    _swaps >= 1 and _ext(_vals[0]) in ("mp4", "mov", "webm", "m4v", "avi", "mkv"),
    f"{_vals[0][:70]} — this exact state is what the FFMpeg models failed on three times")
chk("  and an audio field holding an image is too",
    _ext(_vals[1]) in ("mp3", "wav", "ogg", "m4a", "flac", "aiff", "aac"),
    f"{_vals[1][:70]}")
chk("  a prompt is not a media URL and is left alone", _vals[2] == "a cat on a table",
    "a guard that rewrites prose would break every model on the site")
chk("  and a URL whose kind cannot be told is left alone",
    _vals[3].endswith("mystery.bin"),
    "guessing at an unclassifiable file is how a working form gets broken")
chk("the guard runs before Create, from the engine",
    "await media_urls_must_match_their_fields(page)" in open(
        os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read(),
    "a guard nothing calls is a comment")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
