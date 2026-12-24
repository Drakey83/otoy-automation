"""An image that is too big is not sent once, and never sent twice.

SIX ATTEMPTS LOST IN ONE RUN, three each on Luma Dream Machine - Ray 2 [I2V] and Ray 2 (Flash)
[I2V], to one sentence repeated identically every time:

    The image you uploaded is too large. Please resize it to be no more than 1920x1920 pixels
    and try again.

TWO SEPARATE FAULTS, and the run showed both:

  1. NOTHING WAS LEARNED. The healer has a branch for "this model wants something smaller" which
     remembers it and makes the media picker choose the smallest file from the next attempt on.
     It never fired, because the vocabulary that recognises the complaint was written from ONE
     video message and is all about resolution and frame counts — 'too high resolution', 'fewer
     frames', 'downscale'. The ordinary way a site says a picture is oversized matched none of
     it, so all the run recorded was a note that the heal could not be applied.

  2. AND THE FIRST ATTEMPT WAS AVOIDABLE ANYWAY. Learning only ever helps the SECOND attempt.
     Measured across the pools: 18 of the 54 images are over 1920 on a side, up to 2816x1536.
     A picture is never REQUIRED to be bigger, 1920 is the commonest cap a site states, and
     every pool already holds in-bounds files.

  3. AND ON THREE POOLS NEITHER OF THOSE IS ENOUGH. images_product, images_garment and
     images_sketch are 2048x2048 THROUGHOUT, so "prefer the smallest" and "prefer an in-bounds
     file" both have nothing to choose: every file is too big. A model that needs a product
     photo and states a 1920 cap could not be satisfied from the pool at all.

SO THREE ENDS ARE CLOSED: the picker prefers an in-bounds image before anything has complained, a
complaint is recognised so the model remembers, and when the site NAMES the ceiling a copy inside
it is made and sent. The pools are never modified — the copies live in a cache beside them.

THE VOCABULARY WAS NARROWED AFTER TESTING ITS NEIGHBOURS, which is the part most likely to be
undone by somebody adding "one more phrase". Two obvious additions had to come back out:

    'please resize'  also matches "Please resize your mask to have matching dimensions" — a
                     message about two files DISAGREEING, whose cure is equality, not shrinking.
                     The size branch runs first, so it would have stolen it.
    'no more than'   also matches "Please use a video no more than 10 seconds long" — a duration
                     limit, where the length branch can read the number and trim to it.

Both are checked below, because a check that only tests the case being fixed is how a fix
becomes a regression somewhere else.
"""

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


import oa_image_size as SIZE                                           # noqa: E402
import oa_learning as LEARN                                            # noqa: E402
from oa_selfheal import _heal_means                                    # noqa: E402

LUMA = ("The image you uploaded is too large. Please resize it to be no more than 1920x1920 "
        "pixels and try again.")

print("1. THE COMPLAINT IS RECOGNISED")
chk("the reported message reads as too-big", _heal_means("too_big_for_model", LUMA),
    "the size-learning branch cannot fire, so nothing is remembered and every future run "
    "repeats all three attempts")
chk("  and as being about an IMAGE", _heal_means("image", LUMA),
    "the medium is guessed, so the wrong pool is told to pick smaller — it happened to be right "
    "by falling through to image as the default, which is luck rather than logic")

print()
print("2. AND ITS NEIGHBOURS ARE NOT STOLEN")
NEIGHBOURS = [
    ("Please resize your mask to have matching dimensions.", "must_match_each_other",
     "two files disagreeing — the cure is equality, not a smaller file"),
    ("Please use a video no more than 10 seconds long.", None,
     "a duration limit — the length branch can read the number and trim to it, which is a "
     "better cure than picking the smallest file"),
    ("Your audio is too short. Please upload an audio file that is at least 5 seconds long.",
     None, "the opposite complaint entirely"),
    ("The image you uploaded isn't the right size. Please use an image that is 768 pixels wide "
     "and 512 pixels tall.", None,
     "an EXACT size, which has its own branch and its own cure"),
]
for msg, owner, why in NEIGHBOURS:
    stolen = _heal_means("too_big_for_model", msg)
    chk("not claimed: %s" % msg[:46], not stolen,
        "the size branch claims this message, and it runs first — so %s" % why)
    if owner:
        chk("  and still reads as %s" % owner, _heal_means(owner, msg),
            "the message now matches neither branch, so nothing handles it at all")

print()
print("3. THE FIRST ATTEMPT DOES NOT SEND AN OVERSIZED IMAGE EITHER")
# THE POOLS ARE REAL FILES on this machine, so this measures what a run would actually pick
# rather than a fixture that agrees with itself.
import oa_media_pools as mp                                            # noqa: E402
from oa_current_model import RUN                                       # noqa: E402

RUN.model_name = "Some Model With No History"
folders = [d for d in (mp._LOCAL_IMAGES, mp._LOCAL_IMAGES_FACE, mp._LOCAL_IMAGES_BODY,
                       mp._LOCAL_IMAGES_PRODUCT, mp._LOCAL_IMAGES_GARMENT,
                       mp._LOCAL_IMAGES_SKETCH) if os.path.isdir(d)]
if not folders:
    print("  SKIP  no image pools on this machine")
for d in folders:
    everything = [f for f in os.listdir(d)
                  if f.rsplit(".", 1)[-1].lower() in mp._IMG_EXTS]
    over = [f for f in everything
            if not SIZE.within(os.path.join(d, f))]
    if not over:
        print("     %-16s nothing over %d to avoid" % (os.path.basename(d),
                                                       SIZE.DEFAULT_MAX_SIDE))
        continue
    if len(over) == len(everything):
        # A POOL WITH NOTHING IN BOUNDS MUST STILL BE USED. This is the fallback, and it is
        # deliberate: a too-large image is better than no image, and a model whose only
        # suitable file is 2048 wide still has to be exercised.
        picks = [mp._pick_local_media(d, mp._IMG_EXTS, media_type="image") for _ in range(6)]
        chk("%-16s every file is oversized — still picks one"
            % os.path.basename(d), all(p for p in picks),
            "the preference became a filter and the pool went unusable")
        continue
    picks = [mp._pick_local_media(d, mp._IMG_EXTS, media_type="image") for _ in range(30)]
    bad = [p for p in picks if p and not SIZE.within(p)]
    chk("%-16s %d of %d oversized, 30 picks -> %d oversized"
        % (os.path.basename(d), len(over), len(everything), len(bad)), not bad,
        "a run still reaches for pictures it did not need to, and spends an attempt finding out")

print()
print("4. AND THE MEASUREMENT ITSELF IS RIGHT")
# The dimensions are read from the file header rather than by running ffprobe — 150ms a file is
# eight seconds of a run spent measuring pictures that have not changed. Worth checking against
# real files, because a header parser that silently returns None for everything would make the
# preference above a no-op that passes every check.
readable = unreadable = 0
for d in folders:
    for f in os.listdir(d):
        if f.rsplit(".", 1)[-1].lower() not in mp._IMG_EXTS:
            continue
        if SIZE.dimensions(os.path.join(d, f)):
            readable += 1
        else:
            unreadable += 1
chk("dimensions are readable for the pools (%d read, %d not)" % (readable, unreadable),
    readable > 0 and unreadable == 0,
    "the header reader returns nothing for real files, which makes the preference above a "
    "no-op that still passes — every image counts as 'within' when it cannot be measured")
chk("  and an oversized file is correctly called oversized",
    not SIZE.within(os.path.join(mp._LOCAL_IMAGES_PRODUCT, "product_1.png"))
    if os.path.exists(os.path.join(mp._LOCAL_IMAGES_PRODUCT, "product_1.png")) else True,
    "a known 2048x2048 file is reported as within bounds")
chk("  and an unreadable path is 'unknown', not an error",
    SIZE.dimensions(os.path.join(BASE, "no-such-file.png")) is None
    and SIZE.within(os.path.join(BASE, "no-such-file.png")) is True,
    "a missing file raises, or is treated as oversized and quietly stops being used")

print()
print("5. WHEN THE SITE NAMES THE NUMBER, THE NUMBER IS READ")
# A message carries several numbers — seconds, megabytes, a frame count — and taking the wrong
# one would resize a picture to nothing. Each of these is a real message.
READS = [
    ("The image you uploaded is too large. Please resize it to be no more than 1920x1920 "
     "pixels and try again.", 1920),
    ("Maximum dimensions of 2048x2048 exceeded", 2048),
    ("Please use an image at most 1024 pixels wide", 1024),
]
IGNORES = [
    ("Your audio is too short. Please upload an audio file that is at least 5 seconds long, "
     "or reduce the number of frames you are requesting.", "a length, in seconds"),
    ("The file is too large. Please keep it under 10MB.", "a file size, in megabytes"),
    ("For videos longer than 10 seconds, please use 1080p resolution. Your current resolution "
     "is too high for the requested duration.", "a resolution name, not a pixel count"),
    ("The image you uploaded isn't the right size. Please use an image that is 768 pixels wide "
     "and 512 pixels tall.", "an EXACT size, which has its own cure that crops to fit"),
]
for text, want in READS:
    got = LEARN.max_pixels_the_site_asked_for(text)
    chk("  %r is read as %s" % (text[:44], want), got == want, "read %r instead" % (got,))
for text, why in IGNORES:
    got = LEARN.max_pixels_the_site_asked_for(text)
    chk("  and a message about %s is left alone" % why, got is None,
        "read %r out of it, which would resize a picture on the strength of an unrelated "
        "number" % (got,))

print()
print("6. AND A COPY INSIDE THE LIMIT IS ACTUALLY MADE")
# Driven against the real pools and real ffmpeg, because the whole point is a FILE that did not
# exist before. A source check can only say the call is written.
_big = None
for _d in folders:
    for _f in sorted(os.listdir(_d)):
        _p = os.path.join(_d, _f)
        _dim = SIZE.dimensions(_p)
        if _dim and max(_dim) > 1920:
            _big = _p
            break
    if _big:
        break
chk("the pools hold an oversized picture to work from", bool(_big),
    "nothing here is over 1920, so this section proves nothing")
if _big:
    # THE CACHE WOULD OTHERWISE ANSWER THIS. A copy is made once and kept, which is right for a
    # run and wrong for a check: with yesterday's file already there ffmpeg is never invoked, so
    # breaking the conversion outright still passes. Proven — a mutation that squashed the
    # picture to a square went unnoticed here until this deletion was added. Ask once to learn
    # the path, remove it, then measure a conversion that really happened.
    made = mp.image_within_max_side(1920, source=_big)
    if made and os.path.dirname(os.path.abspath(made)) != os.path.dirname(_big):
        os.remove(made)
    made = mp.image_within_max_side(1920, source=_big)
    dim = SIZE.dimensions(made) if made else None
    chk("  a copy was made (%s)" % (os.path.basename(made or ""),), bool(made))
    chk("  it is inside the limit (%s)" % (dim,), bool(dim) and max(dim) <= 1920,
        "the copy is still too big, so the retry sends another rejected file")
    src_dim = SIZE.dimensions(_big)
    chk("  and it is not squashed or cropped to fit",
        bool(dim) and bool(src_dim)
        and abs((dim[0] / dim[1]) - (src_dim[0] / src_dim[1])) < 0.02,
        "a ceiling is a limit, not a shape — %s became %s" % (src_dim, dim))
    chk("  the original is untouched", SIZE.dimensions(_big) == src_dim
        and os.path.dirname(os.path.abspath(made or "")) != os.path.dirname(_big),
        "the curated pools are load-bearing; a copy goes in the cache beside them")
    chk("  and a picture already inside the limit is returned as it is",
        mp.image_within_max_side(1920, source=made) == made,
        "it re-encodes a file that needed nothing, losing quality for a subprocess")
chk("a nonsensical limit makes nothing", mp.image_within_max_side(0, source=_big) is None
    and mp.image_within_max_side("wide", source=_big) is None)

print()
print("7. AND THE CURE IS WIRED TO THE COMPLAINT")
heal = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("the healer reads the number out of the message",
    "_max_side_the_site_asked_for(e)" in heal,
    "the reader exists and nothing calls it — the state the URL-mode guard was deleted for")
chk("  remembers it against the model", "_learn_image_max_side(RUN.model_name" in heal)
chk("  and puts a copy inside the limit into the slot",
    "_image_within_max_side(_side)" in heal and "_replace_image_in_slot(page, _smaller)" in heal,
    "it learns the limit and sends the same oversized file anyway")
pool_src = io.open(os.path.join(BASE, "oa_media_pools.py"), encoding="utf-8").read()
chk("and the next run does not rediscover it by failing",
    "_image_max_side(RUN.model_name)" in pool_src
    and "image_within_max_side(_cap, source=_picked)" in pool_src,
    "the limit is recorded and the picker ignores it, so tomorrow starts by failing again")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
