"""A mask is built from the file it masks, not picked out of a folder.

WHAT WAS HAPPENING. A model that erases part of a picture takes two inputs that belong
together: the picture, and a mask the same size marking what to remove. Both were being chosen
at random from the media pool, so they almost never matched, and the site said so in as many
words:

    Bria - Eraser (Mask)   "The data provided has a mismatch in its dimensions (960 vs. 720)."

The owner's own test is what settles it: "Alot of these errors are passing when I do them
manually." Of course they do — a person's mask is the right size because they drew it on that
picture. Two files pulled from a folder of fifty assorted sizes match only by luck.

So the mask is MADE from the file already in the sibling slot: same width, same height, and for
a video the same duration and frame rate. It cannot mismatch, and it works for a mask model
nobody has seen yet — which is the half the owner asked for ("the automation needs to be smart
enough to learn all of this stuff on its own").

FIVE OF THEM, per the owner's decision: "i want you to generate 5 to match, so that we have some
variety". One shape would exercise one code path in the model over and over.

THIS BUILDS REAL FILES AND MEASURES THEM. A mask that is the wrong size is the entire bug, and
no amount of reading the source can tell you what ffmpeg actually produced.
"""
import asyncio
import io
import os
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


import oa_masks as M                                                     # noqa: E402
import oa_upload as U                                                    # noqa: E402

if not M._tool("ffmpeg") or not M._tool("ffprobe"):
    print("SUITE SKIPPED: ffmpeg/ffprobe not on this machine")
    sys.exit(0)

_IMG = os.path.join(BASE, "media_upload", "images", "18.jpg")
_VID_DIR = os.path.join(BASE, "media_upload", "videos")
_VID = next((os.path.join(_VID_DIR, f) for f in sorted(os.listdir(_VID_DIR))
             if f.lower().endswith((".mp4", ".mov"))), None) if os.path.isdir(_VID_DIR) else None

_TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_masks")
os.makedirs(_TMP, exist_ok=True)
import subprocess as _sp
_black = os.path.join(_TMP, "black.png")
_white = os.path.join(_TMP, "white.png")
for _p, _c in ((_black, "black"), (_white, "white")):
    _sp.run([M._tool("ffmpeg"), "-y", "-loglevel", "error", "-f", "lavfi",
             "-i", "color=c=%s:s=320x320" % _c, "-frames:v", "1", _p], timeout=60)
_real = os.path.join(_TMP, "real.png")
_sp.run([M._tool("ffmpeg"), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
         "color=c=black:s=320x320", "-vf", "drawbox=x=90:y=90:w=140:h=140:color=white:t=fill",
         "-frames:v", "1", _real], timeout=60)

print("A MASK FOR A PICTURE IS THE PICTURE'S OWN SIZE")
if not os.path.exists(_IMG):
    print("   SECTION SKIPPED: no pool image on this machine")
else:
    src = M.the_shape_of(_IMG)
    made = M.masks_that_match(_IMG)
    chk("the source can be measured", bool(src), repr(src))
    chk("five masks are made (the owner asked for five)", len(made) == 5, str(len(made)))
    for p in made:
        shape = M.the_shape_of(p)
        chk("  %s is %dx%d, the same" % (os.path.basename(p), (shape or (0, 0))[0],
                                         (shape or (0, 0))[1]),
            bool(shape) and shape[0] == src[0] and shape[1] == src[1],
            "%r vs source %r" % (shape, src))
    chk("  and it is a still, not a one-frame clip",
        all((M.the_shape_of(p) or (0, 0, 1))[2] is None for p in made))
    # FIVE OF THE SAME THING IS NOT VARIETY.
    blobs = {io.open(p, "rb").read() for p in made}
    chk("  and the five genuinely differ from each other", len(blobs) == len(made),
        "%d distinct of %d" % (len(blobs), len(made)))

print("\nA MASK FOR A VIDEO MATCHES ITS LENGTH TOO")
if not _VID:
    print("   SECTION SKIPPED: no pool video on this machine")
else:
    src = M.the_shape_of(_VID)
    made = M.masks_that_match(_VID)
    chk("five video masks are made", len(made) == 5, str(len(made)))
    for p in made[:3]:
        shape = M.the_shape_of(p)
        same_size = bool(shape) and shape[0] == src[0] and shape[1] == src[1]
        # NEVER LONGER THAN THE SOURCE. `d=` rounds up to a whole frame, which made a 5.042s
        # source produce a 5.083s mask — over the line for a model whose rule is "duration
        # must be less than 5s", so the frame count is pinned instead.
        over = (shape[2] or 0) - (src[2] or 0) if shape else 99
        chk("  %s matches size and is not longer" % os.path.basename(p),
            same_size and over <= 0.02, "%r vs source %r (over by %.3fs)" % (shape, src, over))
    chk("  and it really is a clip, not a still",
        all((M.the_shape_of(p) or (0, 0, None))[2] for p in made[:3]))

print("\nTHE SWAP ONLY HAPPENS IN A SLOT THAT ASKS FOR A MASK")


class FakePage:
    """Answers the one question the swap asks: what does this slot's own text say?"""

    def __init__(self, words):
        self.words = words

    async def evaluate(self, js, arg=None):
        return self.words


def swap(words, idx=1, given=None):
    return asyncio.get_event_loop().run_until_complete(
        M.the_file_this_slot_should_get(FakePage(words), idx, given or _IMG))


asyncio.set_event_loop(asyncio.new_event_loop())

U.reset_slot_record()
U.record_slot_upload(0, "image", _IMG)      # the uploader's own call — it records into oa_masks
out = swap("upload the mask image for this edit")
chk("a mask slot gets a generated mask", out != _IMG and "mask_" in os.path.basename(out),
    out)
chk("  matching the file in the sibling slot",
    M.the_shape_of(out)[:2] == M.the_shape_of(_IMG)[:2])

out = swap("drop your source image here")
chk("an ordinary slot is untouched", out == _IMG, out)

print("\nAND IT NEVER GUESSES WHEN THERE IS NOTHING TO MATCH")
U.reset_slot_record()          # nothing in any sibling slot
out = swap("mask image")
chk("with no sibling it returns what it was given", out == _IMG, out)

print("\nAND NOTHING IS EVER WRITTEN INTO THE OWNER'S OWN POOL")
# media_upload/ is curated by hand and load-bearing; generated files live apart from it.
chk("masks land outside media_upload",
    "media_upload" not in M._MASK_DIR.replace("\\", "/"), M._MASK_DIR)
chk("  in their own folder", M._MASK_DIR.replace("\\", "/").endswith("_generated_masks"))

print()
print('A REAL SILHOUETTE BEATS A DRAWN SHAPE, BUT ONLY IF IT MARKS SOMETHING')
# THE 14 THAT CAME BACK EMPTY. Of 50 images the segmenter built, 13 were entirely black and one
# entirely white — landscapes and interiors with no distinct foreground, where finding nothing is
# the right answer and the mask is useless. An empty mask is WORSE than a rectangle: it marks
# nothing to erase, and the dimension check waves it through because the size is perfect.
chk("a mask that marks nothing is refused", not M.a_mask_marks_something(_black),
    "%.1f%% white" % ((M.the_white_fraction_of(_black) or 0) * 100))
chk("  and one that marks everything is too", not M.a_mask_marks_something(_white))
chk("  while a real silhouette passes", M.a_mask_marks_something(_real),
    "%.1f%% white" % ((M.the_white_fraction_of(_real) or 0) * 100))
chk("  and an unreadable file is not refused on a measurement we could not take",
    M.a_mask_marks_something(os.path.join(BASE, "does_not_exist.png")))

print()
print('AND A STILL\'S MASK IS NEVER OFFERED TO A CLIP')
# The pool numbers images and videos from 1 independently, so 1.jpg and 1.mp4 share a stem. The
# size check happened to reject the still's mask for the clip, which is luck: a video the same
# size as some image's mask would have taken it.
_vid = next((os.path.join(BASE, "media_upload", "videos", f)
             for f in sorted(os.listdir(os.path.join(BASE, "media_upload", "videos")))
             if f.lower().endswith((".mp4", ".mov", ".webm"))), None)
if _vid:
    _m = M.the_real_mask_for(_vid)
    chk("a clip's mask, if any, is itself a clip",
        _m is None or M._kind_of(_m) == "video", str(_m))

print()
print('AND EVERY BUILT MASK ON THIS MACHINE MATCHES ITS OWN SOURCE')
# The end state, not the mechanism. A crossed-over result — one file's mask saved under
# another's name — is the exact failure the whole feature exists to prevent, and it happened:
# 7.mp4 (960x960) was handed 6.webm's 1280x720 mask because the result was matched by recency
# rather than by identity.
_built = os.path.join(BASE, "_object_masks")
if not os.path.isdir(_built) or not os.listdir(_built):
    print("   SECTION SKIPPED: no built masks on this machine")
else:
    _wrong = []
    for _f in sorted(os.listdir(_built)):
        _stem, _ext = os.path.splitext(_f)
        if _ext not in (".png", ".mp4"):
            continue
        _src = None
        for _d, _exts in (("images", (".jpg", ".jpeg", ".png", ".webp")),
                          ("videos", (".mp4", ".mov", ".webm"))):
            for _e in _exts:
                _p = os.path.join(BASE, "media_upload", _d, _stem + _e)
                if os.path.exists(_p) and M._kind_of(_p) == M._kind_of(_f):
                    _src = _p
                    break
            if _src:
                break
        _a = M.the_shape_of(_src) if _src else None
        _b = M.the_shape_of(os.path.join(_built, _f))
        if not (_a and _b and _a[0] == _b[0] and _a[1] == _b[1]):
            _wrong.append("%s is %s, source is %s" % (_f, _b[:2] if _b else "?",
                                                      _a[:2] if _a else "no source"))
    chk("no built mask belongs to a different file (%d checked)"
        % len([f for f in os.listdir(_built) if f.endswith((".png", ".mp4"))]),
        not _wrong, "; ".join(_wrong[:3]))

print()
print('AND THE FINISHED FORM GETS ONE LAST CHECK')
# TWICE PHOTOGRAPHED, both times on Bria - Eraser (Mask): a 960x960 clip in the video slot and a
# completely unrelated 1280x720 one in the mask slot. Both files were ours — the forced-local
# roll worked — but the MASK SLOT WAS FILLED FIRST, so the swap at upload time had no sibling to
# match and no caption on the page to read either. The finished form has both.


class CaptionPage:
    """Answers with the slot captions the site prints under each filled slot."""

    def __init__(self, slots):
        self.slots = slots

    async def evaluate(self, js, arg=None):
        return self.slots


def _check(slots):
    return asyncio.get_event_loop().run_until_complete(
        M.a_mask_slot_that_does_not_match(CaptionPage(slots)))


_MISMATCH = [{"idx": 0, "isMask": False, "size": {"w": 960, "h": 960, "secs": 3.0}},
             {"idx": 1, "isMask": True, "size": {"w": 1280, "h": 720, "secs": 3.0}}]
_got = _check(_MISMATCH)
chk("a mask beside a differently sized source is caught", bool(_got), str(_got))
if _got:
    chk("  and it names the mask slot, not the source", _got[0] == 1, str(_got[0]))
    _shape = M.the_shape_of(_got[1])
    chk("  and the replacement is the SOURCE's size", _shape and _shape[:2] == (960, 960),
        str(_shape))
    chk("  and its length matches too", _shape and abs((_shape[2] or 0) - 3.0) < 0.1, str(_shape))

_MATCHING = [{"idx": 0, "isMask": False, "size": {"w": 1280, "h": 720, "secs": 3.0}},
             {"idx": 1, "isMask": True, "size": {"w": 1280, "h": 720, "secs": 3.0}}]
chk("a mask that already fits is left alone", _check(_MATCHING) is None)
chk("  and a form with no mask slot is left alone",
    _check([{"idx": 0, "isMask": False, "size": {"w": 800, "h": 600, "secs": None}}]) is None)
chk("  and nothing is done when a slot has not said its size yet",
    _check([{"idx": 0, "isMask": False, "size": None},
            {"idx": 1, "isMask": True, "size": None}]) is None)

_src_create = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the finish pass runs it and places what it returns",
    "a_mask_slot_that_does_not_match(page)" in _src_create
    and "place_file_in_slot(page, _wrong[0], _wrong[1])" in _src_create)

print("\nA MASK-NAMED FIELD IS NOT ALWAYS A MASK FILE")
# Fifty-six models carry a field with "mask" in its name; thirty-six want a file and twenty want
# a NUMBER or a SWITCH. Matching the name forced all fifty-six onto our own media pool, which is
# the opposite of the variety the owner asked for — and did it for twenty models that would never
# be handed a mask at all. The question routes through the one test that already answers "is this
# field a file", so there is no second opinion to drift.
import json as _json_k                                                     # noqa: E402
from oa_masks import the_model_wants_a_mask                                # noqa: E402
from oa_model_knowledge import _schema_file_media_type                     # noqa: E402

_sch = _json_k.load(io.open(os.path.join(BASE, "model_schemas.json"), encoding="utf-8"))
_named = [n for n, s in _sch.items()
          if any("mask" in str(k).lower() for k in ((s or {}).get("properties") or {}))]
_wants = [n for n in _named if the_model_wants_a_mask(n)]
chk("the catalogue has models with a mask-named field", len(_named) > 40, str(len(_named)))
chk("  and only the ones asking for a FILE want a mask (%d of %d)" % (len(_wants), len(_named)),
    0 < len(_wants) < len(_named))
# THE RULE, ACROSS ALL OF THEM, rather than a handful of names. A run refreshes the schema file
# while it works, so a model pinned here by name can lose the field it was pinned for — one did,
# mid-suite. What cannot go stale is the invariant: a model wants a mask exactly when one of its
# mask-named fields is a file.
_wrong = [n for n in _named
          if the_model_wants_a_mask(n) != any(
              _schema_file_media_type(k, v)
              for k, v in ((_sch[n] or {}).get("properties") or {}).items()
              if "mask" in str(k).lower())]
chk("  every one of the %d agrees with the file test" % len(_named), not _wrong, str(_wrong[:4]))
# The two the owner reported by hand, which is what this whole module exists for.
for _m in ("Bria - Eraser (Mask)", "Bria Video (Erase : Mask)"):
    chk("  wants one: %s" % _m, the_model_wants_a_mask(_m))
# A NUMBER IS NOT A FILE: seconds, a pixel count, a switch. These twenty were being forced onto
# our own media pool for a mask they have no slot for.
_numeric = [n for n in _named if not the_model_wants_a_mask(n)]
chk("  and %d ask only for a number or a switch" % len(_numeric), len(_numeric) >= 15,
    str(len(_numeric)))
chk("    among them the audio inpainters, whose mask is two timestamps",
    any("Stable Audio" in n for n in _numeric), str(_numeric[:6]))
# AND A FIELD THAT SAYS IT IS WORDS IS NEVER A FILE — Void Video's mask_prompt is a sentence,
# and came back from the file test as an IMAGE slot.
chk("mask_prompt is text, not an image slot",
    _schema_file_media_type("mask_prompt", {"type": "string",
                                            "description": "Text description of the mask"}) is None)
chk("  while mask_url beside it is still an image",
    _schema_file_media_type("mask_url", {"type": "string"}) == "image")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
