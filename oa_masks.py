"""A mask that matches the thing it masks.

WHY THESE FAILED, EVERY RUN. A model that erases part of a picture wants two inputs that belong
together — the picture, and a mask the same size marking what to remove. The app was choosing
both from the media pool at random, so it handed over two unrelated files and the site said so:

    Bria - Eraser (Mask)      "The data provided has a mismatch in its dimensions (960 vs. 720)."
    Bria Video (Erase : Mask) the same, on video

Reported as the thing that gives it away: "Alot of these errors are passing when I do them
manually." Of course they do. A person looks at the picture, and the mask they draw is the right
size because they drew it ON that picture. Picking a second file out of a folder cannot be right
except by luck, and with fifty files of assorted sizes luck is rare.

So a mask is MADE from the file it accompanies, not chosen. Same width, same height, and for a
video the same duration and frame rate — matching by construction rather than by coincidence,
which also means it works for a mask model nobody has seen yet.

FIVE OF THEM, per the owner's decision (2026-08-31): "i want you to generate 5 to match, so that
we have some variety". A single mask shape would test one code path in the model over and over —
these five put the region in the middle, in a corner touching two edges, down one side, across
the bottom, and near the top. They are cached, so the second model to use the same source pays
nothing.

WHAT THESE ARE NOT, so nobody has to discover it from a result. They are hard-edged rectangles
that mask a REGION, not an object: nothing here looks at the picture, so the white box lands
wherever the fraction puts it rather than over the thing a person would have selected. That is
enough to prove the pair matches and the model runs — which is what was failing — and it is not
the same test a person doing it by hand performs. Feathered edges and content-aware placement
are the two obvious next steps if a model turns out to care.

WHAT A MASK MEANS HERE: white is the region the model acts on, black is what it leaves alone.
That is the near-universal convention and the one Bria's own documentation uses. A model that
wants it the other way round will say so, and that is a lesson for the learning layer rather
than a guess to make here.
"""

import hashlib
from functools import lru_cache
import json
import os

from oa_tools import find_tool
import subprocess

from oa_model_knowledge import schema_for, _schema_file_media_type
from oa_slot_boundary import with_slot_stop

# CREATE_NO_WINDOW: these are console programs and the app is a windowed one. Without it every
# call flashes a black console over whatever the user is doing — see _media_duration, which
# learned this the same way.
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# Generated masks live in their own folder and NEVER in media_upload/. That folder is the
# owner's own curated pool and nothing here may write into it.
_MASK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_generated_masks")

HOW_MANY = 5

# THE FIVE REGIONS, as fractions of the frame: (x, y, w, h). Chosen to be genuinely different
# from each other rather than five variations of a centred box — a model that only ever sees a
# middle rectangle is not being tested on its edge handling.
_REGIONS = (
    (0.30, 0.30, 0.40, 0.40),    # the middle
    (0.05, 0.05, 0.35, 0.35),    # a corner, touching two edges
    (0.55, 0.20, 0.40, 0.60),    # a tall band down the right
    (0.10, 0.60, 0.80, 0.32),    # a wide band across the bottom
    (0.25, 0.15, 0.50, 0.30),    # a broad shallow box near the top
)


# ffmpeg/ffprobe come from the one shared locator (E12). This module used to carry a copy of
# oa_dashboard's, because importing upward is the cycle the structure gate refuses - a leaf
# below both is what the DAG allows, and it is what oa_tools is.
_tool = find_tool


def the_shape_of(path):
    """(width, height, seconds, fps) for a media file, or None if it cannot be measured.

    seconds is None for a still. Everything is read in ONE ffprobe call, because this runs
    per mask-model per run and two calls would be two console spawns."""
    probe = _tool("ffprobe")
    if not probe or not path or not os.path.exists(path):
        return None
    try:
        out = subprocess.run(
            [probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,avg_frame_rate,nb_frames:format=duration",
             "-of", "json", path],
            capture_output=True, text=True, timeout=25, creationflags=_NO_WINDOW).stdout
        data = json.loads(out or "{}")
        stream = (data.get("streams") or [{}])[0]
        w, h = int(stream.get("width") or 0), int(stream.get("height") or 0)
        if w <= 0 or h <= 0:
            return None
        try:
            seconds = float((data.get("format") or {}).get("duration"))
        except (TypeError, ValueError):
            seconds = None
        # A STILL LOOKS LIKE A ONE-FRAME VIDEO to ffprobe, and a PNG reports no duration at
        # all. Either way, anything under a blink is a picture and must not become a clip.
        if seconds is not None and seconds < 0.05:
            seconds = None
        fps = 25.0
        raw = str(stream.get("avg_frame_rate") or "")
        if "/" in raw:
            num, den = raw.split("/", 1)
            try:
                if float(den):
                    fps = float(num) / float(den)
            except (TypeError, ValueError, ZeroDivisionError):
                pass
        if not (1.0 <= fps <= 120.0):
            fps = 25.0
        return w, h, seconds, fps
    except Exception:
        return None


def _box(w, h, region):
    """The white rectangle in pixels, never empty and never outside the frame."""
    fx, fy, fw, fh = region
    x, y = int(w * fx), int(h * fy)
    bw, bh = max(2, int(w * fw)), max(2, int(h * fh))
    bw, bh = min(bw, w - x), min(bh, h - y)
    return x, y, max(2, bw), max(2, bh)


def _name_for(source, index, ext):
    """A stable file name, so the same source and index always resolve to the same mask and the
    cache actually hits. The digest covers the source's own name and its size on disk."""
    try:
        stamp = "%s-%d" % (os.path.basename(source), os.path.getsize(source))
    except OSError:
        stamp = os.path.basename(source)
    digest = hashlib.sha1(stamp.encode("utf-8", "replace")).hexdigest()[:12]
    return "mask_%s_%d.%s" % (digest, index, ext)


def masks_that_match(source, count=HOW_MANY):
    """Up to `count` mask files matching `source` in size (and length, for a video).

    Returns [] rather than raising for every reason it might not work — no ffmpeg, an
    unreadable source, a codec that will not encode. A caller that gets nothing back falls
    through to whatever it did before, so a mask model is never made WORSE by this being
    unavailable.
    """
    shape = the_shape_of(source)
    ff = _tool("ffmpeg")
    if not shape or not ff:
        return []
    w, h, seconds, fps = shape
    is_video = seconds is not None
    ext = "mp4" if is_video else "png"
    try:
        os.makedirs(_MASK_DIR, exist_ok=True)
    except OSError:
        return []

    out = []
    for i in range(max(1, min(int(count or 1), len(_REGIONS)))):
        dest = os.path.join(_MASK_DIR, _name_for(source, i, ext))
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            out.append(dest)
            continue
        x, y, bw, bh = _box(w, h, _REGIONS[i])
        source_spec = "color=c=black:s=%dx%d" % (w, h)
        if is_video:
            source_spec += ":d=%.3f:r=%.3f" % (max(0.2, seconds), fps)
        cmd = [ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i", source_spec,
               "-vf", "drawbox=x=%d:y=%d:w=%d:h=%d:color=white:t=fill" % (x, y, bw, bh)]
        if is_video:
            # AN EXACT FRAME COUNT, NOT A DURATION. `d=` rounds UP to a whole frame, so a
            # 5.042s source produced a 5.083s mask — longer than the thing it masks, and over
            # the line for a model whose own rule is "duration must be less than 5s". Asking
            # for the frames the source has cannot overshoot.
            cmd += ["-frames:v", str(max(1, int(round(seconds * fps))))]
            # yuv420p is what every player and most backends expect, and it requires EVEN
            # dimensions — a mask must keep the source's exact size, so an odd one keeps its
            # own pixel format rather than being quietly resized to fit the codec's taste.
            cmd += ["-c:v", "libx264", "-pix_fmt",
                    "yuv420p" if (w % 2 == 0 and h % 2 == 0) else "yuv444p"]
        else:
            cmd += ["-frames:v", "1"]
        cmd.append(dest)
        try:
            subprocess.run(cmd, capture_output=True, timeout=90, creationflags=_NO_WINDOW)
        except Exception:
            continue
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            out.append(dest)
    return out


# The words a slot uses when it wants a MASK rather than a picture. Read from the slot's own
# text, bounded by SLOT_STOP so a neighbour's heading can never answer for this one — the same
# boundary rule the type check and the Required check use, and for the same reason.
SLOT_SAYS_MASK_JS = with_slot_stop("""(idx) => {
    const inp = document.querySelectorAll('input[type=file]')[idx];
    if (!inp) return '';
    let el = inp.parentElement, words = '';
    for (let i = 0; i < 10 && el; i++) {
        if (SLOT_STOP(el)) break;
        words = (el.innerText || '').slice(0, 300);
        el = el.parentElement;
    }
    return words.toLowerCase();
}""")


def _kind_of(path):
    """image / video / audio from the extension, so this module needs nothing from the uploader."""
    ext = str(path or "").rsplit(".", 1)[-1].lower()
    if ext in ("mp4", "mov", "webm", "mkv", "avi", "m4v"):
        return "video"
    if ext in ("mp3", "wav", "flac", "m4a", "aac", "ogg", "opus"):
        return "audio"
    return "image"


# WHICH FILE WENT INTO WHICH SLOT, for the model being filled right now. Kept here rather than
# in the uploader because this is the only thing that ever asks: a mask has to match the file in
# the sibling slot, and nothing else in the app cares which file that was. The uploader records
# into it from the one place every file lands.
_SLOT_FILES = {}


def remember_slot_file(idx, path):
    """The uploader telling us what it just put in slot `idx`."""
    try:
        _SLOT_FILES[int(idx)] = str(path)
    except (TypeError, ValueError):
        pass


def forget_slot_file(idx):
    """...and that a slot was cleared. A record that outlives its file would have a mask built
    to match something no longer there."""
    try:
        _SLOT_FILES.pop(int(idx), None)
    except (TypeError, ValueError):
        pass


def forget_every_slot_file():
    """A new model's form: nothing from the last one may vouch for a slot in this one."""
    _SLOT_FILES.clear()


def the_file_in_another_slot(idx, kind=None):
    """The file we put in some OTHER slot, newest first — on a two-slot form the one filled
    just before this is the one it belongs with. Narrowed to a kind, so a video mask looks for
    a video."""
    for slot in sorted(_SLOT_FILES, reverse=True):
        if slot == idx:
            continue
        path = _SLOT_FILES.get(slot)
        if path and os.path.exists(path) and (not kind or _kind_of(path) == kind):
            return path
    return None


# WHAT THE OTHER SLOT IS HOLDING, read off the form itself. The site captions every filled slot
# with its size and length — "1280 × 720 · 3.00s" — so even when we did not put that file there
# and have no path for it, the shape a mask must match is written on the page.
_SIBLING_SIZE_JS = with_slot_stop("""(idx) => {
    const inputs = document.querySelectorAll('input[type=file]');
    const mine = inputs[idx];
    if (!mine) return null;
    let scope = mine.parentElement;
    for (let i = 0; i < 10 && scope; i++) {
        if (SLOT_STOP(scope)) break;
        scope = scope.parentElement;
    }
    const re = /(\\d{2,5})\\s*[x\\u00d7]\\s*(\\d{2,5})(?:\\s*\\u00b7\\s*([\\d.]+)\\s*s)?/i;
    for (const el of document.querySelectorAll('div,span,p')) {
        if (el.children.length) continue;
        if (scope && scope.contains(el)) continue;      // never this slot's own caption
        const m = re.exec((el.textContent || '').trim());
        if (m) return {w: +m[1], h: +m[2], secs: m[3] ? +m[3] : null};
    }
    return null;
}""")


def _draw_a_mask(w, h, secs=None):
    """A drawn mask of exactly this size (and length, if a clip). Cached; None if it cannot."""
    ff = _tool("ffmpeg")
    if not ff or w <= 0 or h <= 0:
        return None
    try:
        os.makedirs(_MASK_DIR, exist_ok=True)
    except OSError:
        return None
    x, y, bw, bh = _box(w, h, _REGIONS[(w + h) % len(_REGIONS)])
    ext = "mp4" if secs else "png"
    dest = os.path.join(_MASK_DIR, "fit_%dx%d_%s.%s" % (w, h, str(secs or "still"), ext))
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return dest
    spec = "color=c=black:s=%dx%d" % (w, h)
    cmd = [ff, "-y", "-loglevel", "error", "-f", "lavfi"]
    box = "drawbox=x=%d:y=%d:w=%d:h=%d:color=white:t=fill" % (x, y, bw, bh)
    if secs:
        spec += ":d=%.3f:r=25" % max(0.2, float(secs))
        cmd += ["-i", spec, "-vf", box, "-frames:v", str(max(1, int(round(float(secs) * 25)))),
                "-c:v", "libx264", "-pix_fmt",
                "yuv420p" if (w % 2 == 0 and h % 2 == 0) else "yuv444p"]
    else:
        cmd += ["-i", spec, "-vf", box, "-frames:v", "1"]
    try:
        subprocess.run(cmd + [dest], capture_output=True, timeout=90, creationflags=_NO_WINDOW)
    except Exception:
        return None
    return dest if os.path.exists(dest) and os.path.getsize(dest) > 0 else None


async def _a_mask_the_size_the_form_says(page, idx):
    """A drawn mask matching whatever the OTHER slot is holding, or None.

    THE LAST RESORT AT UPLOAD TIME, for when the source is not ours (a library pick) or the
    mask slot is simply reached first. When even this cannot answer — the other slot is still
    empty, so the form says nothing — the finished form is checked again later; see
    a_mask_slot_that_does_not_match."""
    try:
        want = await page.evaluate(_SIBLING_SIZE_JS, idx)
    except Exception:
        return None
    if not isinstance(want, dict) or not want.get("w") or not want.get("h"):
        return None
    return _draw_a_mask(int(want["w"]), int(want["h"]), want.get("secs"))


def is_already_a_mask(path):
    """Did this file come out of one of the mask folders? Then it needs no swapping.

    IDEMPOTENCE, because the swap runs at more than one door: place_file_in_slot calls itself
    the floor every file lands on, but the chooser path hands the file straight to the browser's
    dialog and never reaches it, and the finished form is checked once more after that. Asking
    twice must be the same as asking once."""
    try:
        low = os.path.abspath(path or "").lower()
    except (TypeError, ValueError):
        return False
    return any(low.startswith(os.path.abspath(d).lower())
               for d in (_MASK_DIR, _OBJECT_MASK_DIR, _YOUR_MASK_DIR))


async def the_file_this_slot_should_get(page, idx, file_path):
    """A generated mask when THIS slot asks for one, else the file it was given.

    Falls back to the original file for every reason it might not work — no ffmpeg, nothing in
    a sibling slot, a source that will not measure — so a mask model is never made worse by
    this being unavailable."""
    if is_already_a_mask(file_path):
        return file_path
    try:
        words = await page.evaluate(SLOT_SAYS_MASK_JS, idx)
    except Exception:
        return file_path
    if "mask" not in (words or ""):
        return file_path
    try:
        source = the_file_in_another_slot(int(idx), _kind_of(file_path))
    except (TypeError, ValueError):
        source = None
    if not source:
        # ORDER IS NOT GUARANTEED, and the source may not be ours at all — a platform pick is a
        # clip we never held. Rather than upload an unrelated file and let the site reject the
        # pair on dimensions, read the size the form itself states for the other slot and draw
        # one to fit.
        drawn = await _a_mask_the_size_the_form_says(page, idx)
        if drawn:
            print("  mask slot: no file of ours to match, so drew one at the size the form "
                  "states for the other slot (%s)" % os.path.basename(drawn))
            return drawn
        print("  mask slot: nothing to match and the form does not say what the other slot "
              "holds — using the pool file, which the site will likely refuse")
        return file_path
    made = a_mask_for(source)
    if not made:
        print("  mask slot: could not build a matching mask (ffmpeg?) — using the pool file")
        return file_path
    print("  mask slot: built a mask to match %s (%s) — same size and length, so the pair "
          "cannot mismatch" % (os.path.basename(source), os.path.basename(made)))
    return made


# WHERE A REAL SILHOUETTE LIVES. Two folders, checked in this order:
#
#   my_masks/             yours, by hand, never written to by this app. NOT under media_upload:
#                         that tree is the curated upload POOL, and an empty pool there breaks
#                         the packaging manifest that counts what each pool holds
#   _object_masks/        built once from the site's own segmentation and cached forever
#
# A mask is matched to its source by STEM: 44.jpg is masked by 44.png, and a video 3.mp4 by
# 3.mp4 or 3.mov. That way a mask can be dropped in beside the pool with no index to update.
_YOUR_MASK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "my_masks")
_OBJECT_MASK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_object_masks")
_MASK_EXTS = (".png", ".webp", ".jpg", ".jpeg", ".mp4", ".mov", ".webm")


# A MASK HAS TO MARK SOMETHING, and neither extreme does. Measured over the 50 the segmenter
# built: 36 were real silhouettes, 13 came back entirely black (a landscape or an interior with
# no foreground — the model correctly found nothing to isolate) and one entirely white (it
# decided the whole frame was the subject). An empty mask is WORSE than a drawn rectangle: it
# marks nothing to erase, so the model either refuses or does nothing, and the dimension check
# waves it straight through because the size is perfect.
_MASK_MIN_WHITE = 0.01      # under 1% of the frame is nothing
_MASK_MAX_WHITE = 0.95      # over 95% is the whole picture


@lru_cache(maxsize=512)
def the_white_fraction_of(path):
    """How much of the frame the mask actually marks, 0..1, or None if it cannot be read.

    One ffmpeg call, scaling the whole frame to a single grey pixel — its brightness IS the
    mean, which for a black-and-white mask is the white fraction. Cached, because this is asked
    on every mask lookup and the answer cannot change for a file we built."""
    out = None
    ff = _tool("ffmpeg")
    if ff:
        try:
            raw = subprocess.run(
                [ff, "-v", "error", "-i", path, "-vf", "format=gray,scale=1:1",
                 "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                capture_output=True, timeout=40, creationflags=_NO_WINDOW).stdout
            if raw:
                out = raw[0] / 255.0
        except Exception:
            out = None
    return out


def a_mask_marks_something(path):
    """True unless the mask is (near) all black or all white. Unreadable counts as usable —
    refusing on a measurement we could not take would throw away good masks."""
    frac = the_white_fraction_of(path)
    if frac is None:
        return True
    return _MASK_MIN_WHITE <= frac <= _MASK_MAX_WHITE


def the_model_wants_a_mask(model_name):
    """Does this model's own schema ask for a mask alongside its media?

    WHY THE ROLL HAS TO KNOW. A mask only means anything next to the file it was made from, and
    the app can only make one from a file it HAS. When the media roll sends a mask model to the
    site's library instead of our own pool, the source is a clip we never held — so there is
    nothing to build a mask from and nothing to look one up by, and the mask slot falls back to
    whatever the pool offers. That is exactly what the owner photographed: Bria - Eraser (Mask)
    with a city aerial in one slot and an unrelated snow-and-chimney clip in the other.

    Asked of the schema rather than a list of model names, so a mask model nobody has seen yet
    is covered on its first run.

    A MASK-NAMED FIELD IS NOT ALWAYS A MASK FILE. Fifty-six models in the catalogue have a
    field with "mask" in its name and only thirty-six of them want a file: the other twenty ask
    for a number or a switch — `mask_start_seconds` on the six Stable Audio inpainters,
    `apply_mask` on SAM 3, `mask_expansion` on Object removal, `create_masks` on the two FLUX
    trainers. Matching the NAME sent all twenty down the forced-local road, narrowing their
    media to our own pool for a mask none of them would ever be given. So the question goes to
    the one place that already answers "is this field a file, and of what kind" for every other
    slot on the form, rather than being answered a second way here."""
    try:
        props = (schema_for(model_name) or {}).get('properties') or {}
    except Exception:
        return False
    return any('mask' in str(k).lower() and _schema_file_media_type(k, v)
               for k, v in props.items())


def the_real_mask_for(source):
    """A hand-made or site-built silhouette matching `source`, or None.

    THE SHAPES THIS MODULE DRAWS ARE NOT WHAT A MASK LOOKS LIKE — the owner's own example is a
    crab traced to its legs, and a white rectangle is not that ("these are awful!"). A geometric
    mask proves the pair matches and the model runs, which was the failure being fixed, and it
    is a stand-in. A real one wins whenever there is one.

    THE SIZE STILL HAS TO MATCH, and is checked rather than assumed: a silhouette drawn for a
    different picture is the exact bug this whole module exists to stop."""
    want = the_shape_of(source)
    if not want:
        return None
    stem = os.path.splitext(os.path.basename(source))[0].lower()
    for folder in (_YOUR_MASK_DIR, _OBJECT_MASK_DIR):
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            base, ext = os.path.splitext(name)
            if base.lower() not in (stem, stem + "_mask") or ext.lower() not in _MASK_EXTS:
                continue
            # AND THE SAME KIND. The pool numbers images and videos from 1 independently, so
            # 1.jpg and 1.mp4 share a stem and the still's mask was being offered to the clip.
            # The size check happened to reject it, which is luck rather than a rule: a video
            # the same size as some image's mask would have taken it.
            if _kind_of(name) != _kind_of(source):
                continue
            path = os.path.join(folder, name)
            got = the_shape_of(path)
            if got and got[0] == want[0] and got[1] == want[1]:
                if not a_mask_marks_something(path):
                    print("  mask: %s is the right size but marks nothing (%.0f%% white) — "
                          "falling back to a drawn one"
                          % (name, (the_white_fraction_of(path) or 0) * 100))
                    continue
                return path
            print("  mask: %s is %s but %s is %s — not using it"
                  % (name, got[:2] if got else "unreadable", os.path.basename(source), want[:2]))
    return None


def a_mask_for(source, pick=None):
    """One mask matching `source`, or None. `pick` chooses which of the five (default random).

    A REAL SILHOUETTE FIRST, always. The drawn shapes are the fallback for a source nobody has
    a real mask for yet — see the_real_mask_for."""
    real = the_real_mask_for(source)
    if real:
        print("  mask: using the real silhouette %s" % os.path.basename(real))
        return real
    made = masks_that_match(source)
    if not made:
        return None
    if pick is None:
        import random
        return random.choice(made)
    return made[int(pick) % len(made)]


# ── THE LAST WORD ON A MASK SLOT ─────────────────────────────────────────────────────────────
#
# The swap at upload time can only use what exists WHEN IT RUNS, and the mask slot is not always
# filled last. Photographed twice by the owner on Bria - Eraser (Mask): the video slot holding a
# 960x960 clip and the mask slot a completely unrelated 1280x720 one. Both were ours — the
# forced-local roll worked — but the mask slot was filled FIRST, so there was no sibling to
# match and no caption on the page to read either.
#
# So the form gets one more look once it is finished, when both captions are there and the
# mismatch is plain. This does not guess: it compares the two sizes the SITE prints and only
# acts when they disagree.
_SLOT_CAPTIONS_JS = with_slot_stop(r"""() => {
    const out = [];
    const re = /(\d{2,5})\s*[x\u00d7]\s*(\d{2,5})(?:\s*\u00b7\s*([\d.]+)\s*s)?/i;
    const inputs = Array.from(document.querySelectorAll('input[type=file]'));
    inputs.forEach((inp, idx) => {
        let scope = inp.parentElement, words = '', size = null;
        for (let i = 0; i < 10 && scope; i++) {
            if (SLOT_STOP(scope)) break;
            words = (scope.innerText || '');
            const m = re.exec(words);
            if (m) size = {w: +m[1], h: +m[2], secs: m[3] ? +m[3] : null};
            scope = scope.parentElement;
        }
        out.push({idx, isMask: /mask/i.test(words), size});
    });
    return out;
}""")


async def a_mask_slot_that_does_not_match(page):
    """(slot index, a mask built to fit) when a mask slot holds the wrong thing, else None.

    Returns the PATH rather than uploading it, because the uploader imports this module and the
    graph is a DAG — the caller does the placing.
    """
    try:
        slots = await page.evaluate(_SLOT_CAPTIONS_JS)
    except Exception:
        return None
    if not isinstance(slots, list):
        return None
    masks = [s for s in slots if s.get("isMask") and s.get("size")]
    others = [s for s in slots if not s.get("isMask") and s.get("size")]
    if not masks or not others:
        return None
    want = others[0]["size"]
    for m in masks:
        got = m["size"]
        if got.get("w") == want.get("w") and got.get("h") == want.get("h"):
            continue          # already the right shape; leave it alone
        # FROM THE FILE, NOT FROM THE CAPTION, whenever we know which file it is. The caption
        # gives width, height and seconds — but not the frame RATE, so a mask drawn from it ran
        # at 25fps against a 24fps source and the site refused a second time: "the data provided
        # has mismatched dimensions, please ensure all array dimensions are consistent". Three
        # numbers matching out of four is still a mismatch. Building from the source file itself
        # pins the frame count exactly, and lets a real silhouette be used when there is one.
        source = the_file_in_another_slot(m["idx"])
        built = a_mask_for(source) if source else None
        if not built:
            built = _draw_a_mask(int(want["w"]), int(want["h"]), want.get("secs"))
        if built:
            print("  mask slot: it held a %sx%s next to a %sx%s source — replaced with a mask "
                  "built to fit (%s)" % (got.get("w"), got.get("h"), want.get("w"),
                                         want.get("h"), os.path.basename(built)))
            return m["idx"], built
    return None
