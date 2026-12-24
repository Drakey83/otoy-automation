"""When a field asks for the image INLINE, uploading a file is not a worse answer — it is a
meaningless one.

SIX WASTED ATTEMPTS ACROSS TWO MODELS, and the message made it look like the site was broken:

    "We couldn't find the page or feature you requested. Please double-check the URL or try
     navigating from our home page to find what you're looking for."

That reads as a 404 on the page. It is not. The page loaded, the form filled, Create was
pressed — and what we sent was not something the endpoint could use, so it reported the
feature as missing.

The site had said what it wanted, in its own description of the field:

    FLUX.2 [klein] Realtime        "Base64-encoded image data URI for editing. CDN URLs are
                                    not supported for realtime."
    Decart - Lucy 2.5 (Realtime)   "Reference image (data URI, JPEG/PNG/WebP, min 512x512)"
    Decart - Lucy 2 (Realtime)     "Image data URI or HTTP(S) URL... Data URI format: data:"

A realtime endpoint takes the image inline, as text. An upload reference means nothing to it.

THE PROOF IT IS OURS AND NOT THEIRS is in the same run: four sibling Decart models on the same
page succeeded — Lucy (Restyle), Lucy Edit (Pro) and the rest — and every one of them takes a
*Video File* described as "URL of the video to edit", an ordinary upload. Same page, same
account, same minute. The difference was entirely in what we sent.

WHY IT IS CHECKED BEFORE THE UPLOAD PATHS, not after them as a fallback. For an ordinary model
a real upload is the best answer and URL modes are a last resort — that ordering was learned
from a live diagnostic and is deliberate. For these fields it is inverted: the upload cannot
work at all, so trying it first only wastes the attempt.
"""
import base64
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import oa_platform_picks as u  # the URL-route cluster lives here since E5  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) RECOGNISING the request — from the site's real wording")
WANTS_IT = [
    "Base64-encoded image data URI for editing. CDN URLs are not supported for realtime.",
    "Reference image (data URI, JPEG/PNG/WebP, min 512x512) for character swap or style",
    "Image data URI or HTTP(S) URL for realtime frame input. Data URI format: data:image/...",
]
for d in WANTS_IT:
    chk(f"asks for one: {d[:52]}…", u._wants_a_data_uri({"description": d}))

DOES_NOT = [
    "URL of the video to edit",
    "Upload or paste a URL to the video you want to subtitle.",
    "The image to use as the first frame",
    "URL of the image containing humans",
]
for d in DOES_NOT:
    chk(f"does NOT: {d[:52]}", not u._wants_a_data_uri({"description": d}),
        "treating an ordinary upload field as inline would break models that work today")

chk("an empty spec asks for nothing", not u._wants_a_data_uri({}))
chk("a None-ish spec is survivable", not u._wants_a_data_uri({"description": None}))
chk("the title is read too, not just the description",
    u._wants_a_data_uri({"title": "Image Data URI", "description": ""}))

print("\n2) ENCODING — a real file becomes a usable data URI")
import tempfile  # noqa: E402

tmp = tempfile.mkdtemp(prefix="otoy_duri_")
try:
    # A real 1x1 PNG, so the bytes and the mime type are both genuine.
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==")
    p_png = os.path.join(tmp, "one.png")
    with open(p_png, "wb") as f:
        f.write(png)

    uri = u._as_data_uri(p_png)
    chk("a URI is produced", bool(uri))
    chk("it starts the way the site's example does", bool(uri) and uri.startswith("data:image/png;base64,"),
        uri[:40] if uri else None)
    chk("and the payload decodes back to the original bytes",
        bool(uri) and base64.b64decode(uri.split(",", 1)[1]) == png,
        "a truncated or re-encoded payload is a corrupt image the endpoint will reject")

    # The mime type must follow the actual file, not be assumed.
    p_jpg = os.path.join(tmp, "one.jpg")
    with open(p_jpg, "wb") as f:
        f.write(png)                      # content is irrelevant; the extension is what is read
    chk("the mime type follows the file's own type",
        (u._as_data_uri(p_jpg) or "").startswith("data:image/jpeg;base64,"),
        "declaring a jpeg as png is a rejection that looks like a corrupt file")

    print("\n3) IT REFUSES rather than sending something unusable")
    big = os.path.join(tmp, "huge.png")
    with open(big, "wb") as f:
        f.write(b"\0" * (5 * 1024 * 1024))
    chk("a file too large to inline returns nothing", u._as_data_uri(big) is None,
        "a data URI carries the whole file; past a few MB a form field truncates or rejects "
        "it, and a smaller file from the pool is a better answer than a broken value")
    chk("a missing file returns nothing rather than raising",
        u._as_data_uri(os.path.join(tmp, "not-here.png")) is None)
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)

print("\n4) IT RUNS BEFORE THE UPLOAD PATHS")
# For an ordinary model a real upload is the best answer and URL modes are a deliberate last
# resort — learned from a live diagnostic. For these fields that ordering is inverted, because
# the upload cannot work at all.
src = open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
i_uri = src.index("_wants_a_data_uri(_spec_now)")
i_platform = src.index("await upload_image_from_platform(page")
chk("the data-URI branch precedes the platform-picker upload", i_uri < i_platform,
    "after it, an upload that cannot work would still be attempted first and the attempt wasted")
chk("and it marks the field as filled so nothing overwrites it",
    "uploaded = True" in src[i_uri:i_uri + 900],
    "leaving it unmarked invites a later pass to swap in a file and undo the fix")

print("\n5) THE SIBLING MODELS THAT WORK are untouched")
# Same page, same run, four of them succeeded — all taking a Video File. Nothing here may
# change what they do.
for d in ("URL of the video to edit", "Resolution of the generated video"):
    chk(f"a video-upload model is unaffected: {d[:44]}", not u._wants_a_data_uri({"description": d}))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
