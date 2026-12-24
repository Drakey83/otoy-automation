"""Choosing a real file to upload, and making it fit.

The curated pools under media_upload/ and the rules for picking from them: a face photo for a
model that needs a face, speech for one that needs a voice, a garment for a try-on. Plus the
ffmpeg work that makes a chosen file acceptable — trimming a clip to a model's stated length
and converting it to a format the model will actually take.

EACH POOL EXISTS BECAUSE OF A SPECIFIC REJECTION. They are not interchangeable folders of
sample media; every one was curated to get past a particular check the site makes, and the
25/75 split between using a local file and the site's own picker is a deliberate rule, not a
default. Do not "simplify" either.

WHAT MAKES A FILE ACCEPTABLE IS NOT WHAT IS EASIEST TO WRITE. Everything built here used to
come out .mp3 or .mp4 regardless of what the slot accepted, so a model that rejected that
format was re-sent it on every attempt — the learning existed and could not take effect. The
codec table below is the single place that decides an output container, and it is chosen from
what the slot accepts.

A leaf: it needs nothing from the engine, which is what lets the much larger upload code above
it move next.
"""
import json
import os as _os
import subprocess
import time as _time
import random
import re

import oa_tools as _tools
from oa_current_model import RUN
# A leaf that answers one question — how big is this picture — read from the file header rather
# than by running ffprobe, because the answer is wanted on every image pick.
from oa_image_size import within as _image_within
# Mutated in place and never reassigned, so this binds the one shared dict.
from oa_learning import formats_allowed_for, _NEEDS_BODY_MODELS, _NEEDS_FACE_MODELS
# the one measurer of a media file, from the module that owns it
from oa_masks import the_shape_of
from oa_model_knowledge import (
    _NEEDS_SPEECH_MODELS,
    schema_for,
    the_image_and_prompt_must_be_one_pair,
    the_pair_the_site_publishes,
    _image_max_side,
    _fps_is_acceptable,
    _input_duration_for,
    _input_fps_for,
    _media_duration,
    _model_needs_face_image,
    _model_needs_speech_audio,
    _prefers_smallest,
)
import environment_config as _env_cfg


_MEDIA_DIR = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "media_upload")


# EVERY FILENAME WE COULD EVER UPLOAD OURSELVES, lowercased. Measured 2026-08-23: 24% of
# the site's whole Uploaded-files library (≈6,000 of 24,659) are copies of these files,
# left there by weeks of past runs — so an honest random platform pick returned "those
# same 10 local images" a quarter of the time, and the owner correctly counted twice as
# many local-looking cards as the 25% roll produces. A platform pick's entire purpose is
# variety the local pool cannot give; a pick that lands one of our own files is local by
# content whatever the census calls it. Every platform pick path (both API URL sources
# and the picker-dialog click) excludes these names. Built once, on first use.
_LOCAL_POOL_NAMES_CACHE = None


def local_pool_names():
    """The lowercased basenames of every file in media_upload/ and reference_images/."""
    global _LOCAL_POOL_NAMES_CACHE
    if _LOCAL_POOL_NAMES_CACHE is None:
        names = set()
        base = _os.path.dirname(_os.path.abspath(__file__))
        for root in (_MEDIA_DIR, _os.path.join(base, "reference_images")):
            for _dirpath, _dirs, files in _os.walk(root):
                for fn in files:
                    if not fn.lower().endswith(('.md', '.txt')):
                        names.add(fn.lower())
        _LOCAL_POOL_NAMES_CACHE = frozenset(names)
    return _LOCAL_POOL_NAMES_CACHE


def local_pool_stems():
    """Every pool file's name WITHOUT its extension, lowercased.

    THE SITE RENAMES WHAT WE UPLOAD. Our pool holds "44.jpg"; the copy sitting in the site's
    Uploaded-files library is "44_1024x1024.png" — a size stamped into the name and a different
    extension. Matching whole basenames therefore never fired, and the library is roughly a
    quarter our own files by weeks of past runs, so a "platform" pick kept landing one of the
    same fifty numbered images. That is what "why are there so many apple images" looks like
    from the owner's side: the roll was honest, the split was 26/74 exactly as designed, and
    both halves were serving the same fifty pictures.

    DERIVED RATHER THAN CACHED SEPARATELY. local_pool_names() is already built once from disk
    and held, so a second cache beside it would be a second mutable global for a strip() over
    a hundred-odd strings — and the audit that counts those globals exists because each one is
    a place two readers can disagree about what the pool is.

    THIS IS ALSO WHAT THE PICKER'S JAVASCRIPT MATCHES ON. The library grid is filtered against
    these stems rather than against whole filenames, and both sides need a boundary on EITHER
    end of the match: the left one stops "4" tripping on "14" (the reason the JS matched whole
    names to begin with), the right one stops a stem as short as "1" swallowing
    "1080p_clip.mp4". Stripping here rather than there is what stops the two drifting apart.
    """
    return frozenset(s for s in (n.rsplit('.', 1)[0] for n in local_pool_names()) if s)


def is_local_pool_name(name):
    """True when this filename is one of our own pool files, however the site renamed it.

    Boundaries on BOTH sides, which is what keeps a stem as short as "1" from swallowing the
    library: "1_1024x1024.png" is ours, "1080p_clip.mp4" is not, and "14.png" must never trip
    on "4.png" — the reason the original matched whole names in the first place.
    """
    if not name:
        return False
    base = str(name).replace('\\', '/').rsplit('/', 1)[-1].split('?')[0].strip().lower()
    if base in local_pool_names():
        return True
    stem = base.rsplit('.', 1)[0]
    for ours in local_pool_stems():
        if stem == ours:
            return True
        # "44_1024x1024" — our stem, then a separator, then whatever the site appended.
        if stem.startswith(ours) and not stem[len(ours):len(ours) + 1].isalnum():
            return True
    return False


_LOCAL_IMAGES = _os.path.join(_MEDIA_DIR, "images")


_LOCAL_VIDEOS = _os.path.join(_MEDIA_DIR, "videos")


_LOCAL_AUDIO  = _os.path.join(_MEDIA_DIR, "audio")


# Curated clips with clear, audible speech — usage-history analysis (319 failed
# generations) showed lipsync/translate/dub-family models reliably fail with
# "We couldn't detect any speech in your video" against the general video pool,
# since a random pick from _LOCAL_VIDEOS or the platform's own media library has
# no guarantee of containing speech at all (most are silent b-roll style clips).
_LOCAL_VIDEOS_SPEECH = _os.path.join(_MEDIA_DIR, "videos_speech")


# Curated clean single-voice speech clips for voice-clone / reference-audio TTS
# models (Zonos, Dia Voice Clone, Minimax Voice Clone, F5 TTS, Resemble, Tada,
# Qwen TTS, …). Same rationale as videos_speech: a random audio pick has no
# guarantee of clean speech, which these models require. See its README.
_LOCAL_AUDIO_SPEECH = _os.path.join(_MEDIA_DIR, "audio_speech")

# Sung tracks — music WITH vocals, which is a different thing again from clean speech.
#
# Minimax Music asks for one outright: reference_audio_url is "a reference song, should contain
# music and vocals", and its refusal says the same. Every file in the general pool is spoken
# word, so it was refused every attempt of every run, and the duration rules the app was
# carefully obeying could never have helped.
#
# A FOLDER, NOT A FILENAME. The first version of this matched names — song, lyric, track — which
# works until a song is called "Ballad.mp3" or a speech clip is called "track_04.mp3". Being in
# this folder is a fact about the file; being called something is a guess about it. Same
# reasoning that gave speech its own folder rather than a naming rule.
_LOCAL_AUDIO_SUNG = _os.path.join(_MEDIA_DIR, "Songs")


# Curated clear single-face portraits for avatar / character / face-edit models
# (HeyGen Avatar, Sora Characters, Kling Image o3, Image Apps Headshot/Portrait,
# …). A random image has no guarantee of a detectable face → "couldn't detect a
# face" failures. See its README.
_LOCAL_IMAGES_FACE = _os.path.join(_MEDIA_DIR, "images_face")


# Curated clear UPPER-BODY / half-body person photos for motion-control /
# animate / pose / character-animation models (e.g. Kling Video v3 [Pro] Motion
# Control). A face-only headshot or a random image fails these with "We
# couldn't detect your complete upper body." See its README.
_LOCAL_IMAGES_BODY = _os.path.join(_MEDIA_DIR, "images_body")


# Curated clothing-item-only product photos (flat-lay/ghost-mannequin, no
# person) for Virtual Try-on models' "Garment Image"/"Clothing Image" upload
# slot (Cat-VTON, Image Apps v2 (Virtual Try-on)) — a random general-pool
# image has no guarantee of showing an isolated garment, which is the same
# "wrong content for a content-specific slot" problem images_face/images_body
# solve for their own fields. See _fill_tryon_upload_images.
_LOCAL_IMAGES_GARMENT = _os.path.join(_MEDIA_DIR, "images_garment")


# Curated isolated-product photos (a bottle, mug, earbuds case, etc. on a
# plain background, no model/hands) for product-shot/product-photography
# models' image-upload slot — same "wrong content for a content-specific
# slot" problem as garment/face/body. See _PRODUCT_MODEL_RE / _fill_tryon_
# upload_images.
_LOCAL_IMAGES_PRODUCT = _os.path.join(_MEDIA_DIR, "images_product")


# Curated black-and-white line-art sketches (not photorealistic) for
# sketch-to-3d models' image-upload slot. See _SKETCH_MODEL_RE.
_LOCAL_IMAGES_SKETCH = _os.path.join(_MEDIA_DIR, "images_sketch")


_IMG_EXTS   = {'jpg', 'jpeg', 'png', 'webp', 'gif'}


_VIDEO_EXTS = {'mp4', 'mov'}   # only formats every video model accepts.


# webm/avi deliberately excluded: models like Sora v2 (Characters) reject them
# ("Unsupported file type. Supported formats: MP4, MOV."), which failed a submit.
# _VIDEO_EXTS is used only for LOCAL file picking, so narrowing it just steers
# the local pool to safe formats (any .webm/.avi in media_upload/videos/ is skipped).
_AUDIO_EXTS = {'mp3', 'wav', 'ogg', 'flac', 'm4a'}


# ── Media-source odds (the "25/75 rule" — see AUTOMATION_BLUEPRINT.md §3) ─────
# When a model needs a media INPUT, this is the probability of using a LOCAL
# file from media_upload/ instead of the platform's own "Browse Uploaded Files"
# picker. General case: 25% local / 75% platform. For models that NEED a
# specific kind of asset a random pick can't guarantee (a face, single-voice
# speech, or speech-in-video) the odds flip to mostly the curated local pool,
# because a random platform/general pick usually FAILS the model's own content
# check there. Defined once so the rule can't silently drift between the image/
# video/audio paths that each apply it.
_LOCAL_MEDIA_ODDS = 0.25          # general models: 25% local, 75% platform


_SPEECH_MODEL_RE = re.compile(
    r'lipsync|lip.sync|translate|dub(?:bing)?|talk|hummingbird'
    r'|caption|subtitle|transcri|closed.?caption|\bsrt\b|\bvtt\b|\bsdh\b',
    re.IGNORECASE,
)


def _model_needs_speech_video(model_name: str) -> bool:
    """True for models whose name suggests they need a video with audible
    speech in it (lipsync/translate/dubbing/talking-avatar tools), OR that have
    LEARNED the need from a "couldn't detect speech" rejection — see
    _LOCAL_VIDEOS_SPEECH."""
    return (model_name in _NEEDS_SPEECH_MODELS
            or bool(_SPEECH_MODEL_RE.search(model_name or '')))


# UPPER-BODY / person-animation routing. Motion-control, animate, pose and
# dance models need a photo showing a clear UPPER BODY (not a face-only
# headshot, not a random scene) — else "We couldn't detect your complete upper
# body." Detected two ways: (1) the name (motion control / animate / pose /
# dance / character animation), and (2) LEARNED — any model that has hit that
# upper-body error is remembered in model_hints (needs_body) and routed to the
# body pool on every future run (see classify_error/record_failure/load_hints).
_BODY_MODEL_RE = re.compile(
    r'\bmotion\b|\banimate\b|animation|\bpose\b|\bdance\b|full.?body|upper.?body|body.?swap|\bmove\b|\breplace\b',
    re.I)


def _model_needs_body_image(model_name: str) -> bool:
    """True if the model needs an upper-body person photo — by name OR because a
    previous run learned it (the upper-body error). Route to _LOCAL_IMAGES_BODY."""
    if not model_name:
        return False
    return model_name in _NEEDS_BODY_MODELS or bool(_BODY_MODEL_RE.search(model_name))


# Product-shot models (Bria (Product shot), Image Apps v2 (Product
# Photography)) whose single image-upload slot has a generic label ("Image
# File", not "Product Image File") — the field-context routing in
# _fill_tryon_upload_images can't catch these (nothing in the slot's OWN
# nearby text says "product"), so they're routed by MODEL NAME instead, same
# idiom as _BODY_MODEL_RE. Image Apps v2 (Product Holding) is NOT matched
# here on purpose — its page has 2 DIFFERENT slots (Person + Product) that
# need 2 DIFFERENT pools, which only field-context routing can tell apart;
# a single whole-model pool choice would wrongly feed both from one folder.
_PRODUCT_MODEL_RE = re.compile(r'product.?shot|product.?photo', re.I)


# Sketch-to-3D models whose input slot is generically labeled ("Input Image
# File") but need a line-art sketch, not a photorealistic photo.
_SKETCH_MODEL_RE = re.compile(r'sketch.?to.?3d|sketch.?to.?model', re.I)


_EXAMPLE_CACHE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "_example_cache")



def the_repo_and_file_a_lora_url_names(url):
    """(repo id, weight name) for a Hugging Face link, or (url, "") when it is not one.

    THE SITE TAKES A LORA TWO WAYS AND ONLY ONE OF THEM IS RELIABLE. The owner filled the form
    by hand on 2026-09-05 and reported both:

        PATH  https://huggingface.co/joyfox/…/ltx2.3-transition.safetensors   WEIGHT NAME blank
        PATH  joyfox/LTX-2.3-Transition-LORA        WEIGHT NAME ltx2.3-transition.safetensors

    Both worked on [Distilled] LoRA [I2V]. On [Distilled] LoRA [V2V] the URL form produced "The
    LoRA file you provided is invalid or corrupted" and the repo-id form is what FIXED it —
    reported with a screenshot of the working panel. So the repo-id pair is what the app sends:
    it is the form proven on the harder case, and the weight name is exactly what it exists for.

    A non-Hugging-Face link is returned unchanged with no weight name, which is the URL form and
    still correct — there is no repository to name.
    """
    m = re.match(r'https?://huggingface\.co/([^/]+/[^/]+)/resolve/[^/]+/(.+)$', str(url or ''))
    return (m.group(1), m.group(2)) if m else (str(url or ''), "")

def the_example_image_folder(model_name):
    """A folder holding ONLY this model's own published example image, or None.

    WHY A FILE AND NOT A LINK. Promoting the published URL to the front of the hosted pool was
    the obvious fix and it fixed nothing, because a PLATFORM roll never reads that pool: it
    opens the site's own picker and clicks something in the owner's library. The live log said
    so in two lines — the prompt went out as 'car', and the picture that went with it was
    'a weathered lighthouse keeper reads by l…'. Downloading it makes the pair real on every
    path there is, because from then on it is simply a local file like any other.

    NOT IN media_upload/. That folder is the owner's curated data and this one is a cache: it
    is keyed by model, safe to delete, and rebuilt on demand.
    """
    try:
        if not the_image_and_prompt_must_be_one_pair(model_name):
            return None
        url, _prompt = the_pair_the_site_publishes(model_name)
        if not url:
            return None
        safe = re.sub(r'[^A-Za-z0-9._-]+', '_', str(model_name))[:60]
        folder = _os.path.join(_EXAMPLE_CACHE, safe)
        ext = _os.path.splitext(url.split('?')[0])[1].lower() or '.jpg'
        if ext not in _IMG_EXTS:
            ext = '.jpg'
        dest = _os.path.join(folder, 'published_example' + ext)
        if _os.path.exists(dest) and _os.path.getsize(dest) > 0:
            return folder
        _os.makedirs(folder, exist_ok=True)
        import urllib.request
        with urllib.request.urlopen(url, timeout=20) as r:
            blob = r.read()
        if not blob:
            return None
        tmp = dest + '.part'
        with open(tmp, 'wb') as fh:
            fh.write(blob)
        _os.replace(tmp, dest)
        print(f"  published example: fetched {_os.path.basename(dest)} for {model_name} "
              f"({len(blob) // 1024} KB) — its prompt names what is in this picture")
        return folder
    except Exception as e:
        # A dead link is ordinary; the caller falls back to the general pool and the model
        # fails honestly rather than the run stopping here.
        print(f"  published example: could not fetch it ({str(e)[:60]}) — using the usual pool")
        return None


def _image_pool_for_model(model_name: str):
    """The right LOCAL image folder for this model: upper-body person photos for
    motion/animate/pose models, single-face portraits for avatar/face models,
    product shots for product-photo models, line-art for sketch-to-3d models,
    else the general image pool. One place so every image-upload path agrees."""
    # THEIR OWN PICTURE FIRST, when the prompt has to describe it. Checked before every other
    # routing rule because it is not a preference about variety like the rest of them — the
    # alternative simply cannot work, which is the same argument the mask rule makes.
    _theirs = the_example_image_folder(model_name)
    if _theirs:
        return _theirs
    if _model_needs_body_image(model_name):
        return _LOCAL_IMAGES_BODY
    # THE LEARNED HALF FIRST, because it is evidence and the predicate below is inference.
    # _model_needs_face_image reads help text and the model's name; neither Bytedance - Lynx
    # nor FLUX - PuLID (Identity) mentions a face in either, so both were handed scenery
    # until the site said "We couldn't detect a face in your image" (2026-08-25). A model
    # the SITE has told us needs a face gets portraits from then on — the same shape as
    # needs_body directly above.
    if model_name in _NEEDS_FACE_MODELS or _model_needs_face_image(model_name):
        return _LOCAL_IMAGES_FACE
    if model_name and _PRODUCT_MODEL_RE.search(model_name):
        return _LOCAL_IMAGES_PRODUCT
    if model_name and _SKETCH_MODEL_RE.search(model_name):
        return _LOCAL_IMAGES_SKETCH
    return _LOCAL_IMAGES


def _video_pool_for_model(model_name: str):
    """The right LOCAL video folder. Motion/animate/pose models (and any model
    LEARNED to need a body via the upper-body error) need a clip that actually
    contains a PERSON — the general b-roll pool is scenery (sunsets, etc.), which
    fails "we couldn't detect your complete upper body" on the VIDEO slot too.
    videos_speech/ is people on camera, so it doubles as the person-video pool.
    Speech/subtitle/dub models already route here for the audible-speech reason."""
    if _model_needs_body_image(model_name) or _model_needs_speech_video(model_name):
        return _LOCAL_VIDEOS_SPEECH
    return _LOCAL_VIDEOS


# WHAT "A SONG" LOOKS LIKE IN A SCHEMA. Asked of the field's own words, so this covers a model
# nobody has listed — the same reason _model_needs_speech_audio reads rather than enumerates.
_WANTS_SUNG = re.compile(r'\bsong\b|\bmusic and vocals\b|\blyrics\b|\bsung\b|\bvocal track\b', re.I)


def _model_wants_a_sung_reference(model_name):
    """Does any audio field of this model ask for a SONG rather than any audio? Never raises."""
    try:
        props = (schema_for(model_name) or {}).get('properties') or {}
        for key, spec in props.items():
            if not isinstance(spec, dict) or 'audio' not in str(key).lower():
                continue
            if _WANTS_SUNG.search(spec.get('description') or ''):
                return True
    except Exception:
        pass
    return False




def _audio_pool_for_model(model_name: str):
    """The right LOCAL audio folder: voice-clone/ASR/talking-avatar models
    need a clip with actual detectable speech (see _model_needs_speech_audio),
    else the general pool. Mirrors _image_pool_for_model/_video_pool_for_model
    — one place so every audio-upload path (schema safety net, platform
    picker) agrees, instead of only the platform-picker path knowing about
    this and the schema-driven local-file path silently ignoring it."""
    # A MODEL THAT ASKS FOR A SONG GETS THE SONGS FOLDER.
    #
    # Minimax Music publishes it outright — reference_audio_url is "a reference song, should
    # contain music and vocals" — and its refusal says the same. Every file in the general pool
    # is spoken word, so it was refused every attempt of every run, and the duration rules the
    # app was carefully obeying could never have helped.
    #
    # Asked of the SCHEMA rather than a list of model names, so the next music model is covered
    # without being written down anywhere. Falls through when the folder is missing or empty, so
    # a checkout without it behaves exactly as it did before.
    if _model_wants_a_sung_reference(model_name) and _pool_listing(_LOCAL_AUDIO_SUNG):
        return _LOCAL_AUDIO_SUNG
    if _model_needs_speech_audio(model_name):
        return _LOCAL_AUDIO_SPEECH
    return _LOCAL_AUDIO


# ── Recent-pick tracking — reduces same-file repetition without strict cycling ──
# Stores the last _AVOID_LAST filenames/item-keys used per media type.
# Picks are filtered to exclude recent ones; if nothing else is available, falls back to all.
# HOW MANY RECENT FILES A POOL REFUSES TO REPEAT. This was 3, against an image pool of FIFTY —
# so a picture could come back after four picks, and roughly thirty local picks in a run meant
# the same handful over and over: "I should not see this much repetition!"
#
# Deep enough to walk most of a pool before anything returns. Both call sites already fall back
# to the full list when everything is recent, so a deep memory can never empty a pool — it only
# changes the ORDER things come out in, from "any of the 47 not used in the last three" to
# "something genuinely different".
_AVOID_LAST = 32


_recent_local   = {'image': [], 'video': [], 'audio': []}



# The upload pools, listed once per folder per file-version rather than on every pick.
#
# WHAT THIS COST. Every media pick — every slot, of every model — did a listdir plus an isfile
# stat for each entry, and the prefers-smallest path added a getsize stat per candidate on top.
# These folders are curated and essentially static during a run: they are what the app ships
# with, and nothing writes to them while it works.
#
# STAMPED ON THE DIRECTORY'S OWN MTIME, not held for the process's life, because a pool CAN
# change — media_upload is the folder somebody drops a new clip into, and a run that went on
# using the listing it saw at startup would never see it. One stat to check, against a listdir
# plus a stat per file to rebuild.
_POOL_CACHE = {}


def _pool_scan(folder):
    """(names, sizes) for a pool folder, cached against the folder's modification time."""
    try:
        stamp = _os.path.getmtime(folder)
    except OSError:
        return [], {}
    hit = _POOL_CACHE.get(folder)
    if hit and hit[0] == stamp:
        return hit[1], hit[2]
    names, sizes = [], {}
    try:
        with _os.scandir(folder) as it:
            for e in it:
                # scandir carries the type and the size from the directory read itself on
                # Windows, so this is one syscall for the folder rather than one per entry.
                if e.name.startswith('.'):
                    continue
                try:
                    if not e.is_file():
                        continue
                    sizes[e.name] = e.stat().st_size
                except OSError:
                    continue
                names.append(e.name)
    except OSError:
        return [], {}
    _POOL_CACHE[folder] = (stamp, names, sizes)
    return names, sizes


def _pool_listing(folder):
    return _pool_scan(folder)[0]


def _pool_sizes(folder):
    return _pool_scan(folder)[1]


def _pick_local_media(folder, extensions, media_type=None):
    """Return a random file path, preferring files not used recently.
    media_type: 'image', 'video', or 'audio' — used to look up the recent list."""
    if not _os.path.isdir(folder):
        return None
    # Apply any LEARNED per-model format constraint for this media type (from a
    # prior "use .wav or .mp3"-type rejection) — narrows the eligible extensions
    # so a model that rejected a format never gets it again, while models that
    # haven't rejected anything still exercise every advertised format.
    _asked_for = set(extensions)
    if media_type and RUN.model_name:
        extensions = _allowed_exts_for(RUN.model_name, media_type, extensions)
    _pool = _pool_listing(folder)
    files = [f for f in _pool if f.rsplit('.', 1)[-1].lower() in extensions]
    if not files:
        # A FORMAT THE POOL DOES NOT HOLD.
        #
        # Not a reason to give up. This happens the moment a model rejects the format we
        # normally send and the rejection is learned: the eligible set narrows to something
        # like wav only, and there is not one .wav recording in the pool — so this returned
        # nothing and the learning it had just done could never help. Convert one instead,
        # from any file of the same kind. Still returns None when even that fails, so the
        # caller's fallbacks are unchanged.
        _same_kind = [f for f in _pool if f.rsplit('.', 1)[-1].lower() in _asked_for]
        if _same_kind and media_type:
            _src = _os.path.join(folder, random.choice(_same_kind))
            return _transcode_media(_src, media_type, extensions)
        return None
    # INPUT-MEDIA DURATION FIT: if the current model's tooltip says its uploaded
    # video/audio must be a certain length ("duration must be less than 5s",
    # "3-10s"), prefer a pool clip that fits — and if NONE fits, trim one to fit
    # with ffmpeg. Prevents "your video is too long/short"-type rejections.
    if media_type in ('video', 'audio') and RUN.model_name:
        _dur = _input_duration_for(RUN.model_name, media_type)
        if _dur:
            fitted = _media_fitting_duration(folder, files, media_type, _dur[0], _dur[1],
                                             allowed=extensions)
            if fitted:
                return fitted
    # THIS MODEL HAS ALREADY TOLD US OUR UPLOADS ARE TOO BIG.
    #
    # LTX 2.3 [Quality] Water Simulation: 'The video you uploaded is too long or too high
    # resolution. Please try a shorter video, fewer frames, or a lower resolution.' Three
    # dimensions of too-big and a number for none of them, so there is nothing to fit against
    # — but there is something obvious to do, which is to stop sending the biggest file we
    # have. Smallest on disk is a good proxy for all three: shorter, fewer frames and lower
    # resolution all make a file smaller.
    #
    # Only after the model has actually said so. Every other model keeps the random pick,
    # which is what gives the run its variety.
    if media_type and RUN.model_name and _prefers_smallest(RUN.model_name, media_type):
        # Sizes come from the same cached scan as the listing — this was a getsize stat per
        # candidate file, on top of the isfile stat per entry the listing already did.
        _sizes = _pool_sizes(folder)
        _sized = sorted(files, key=lambda f: _sizes.get(f, 0))
        if _sized:
            _pickd = _os.path.join(folder, _sized[0])
            print(f"  media: {RUN.model_name!r} rejected a large {media_type} before — "
                  f"using the smallest in the pool ({_sized[0]}, "
                  f"{_os.path.getsize(_pickd) // 1024}KB)")
            return _pickd
    # AND AN IMAGE THAT IS NOT NEEDLESSLY HUGE, before anything has told us to care.
    #
    # Measured across these pools: 18 of the 54 images are over 1920 on a side, up to
    # 2816x1536. The run of 20 August lost six attempts — three each on Luma Dream Machine -
    # Ray 2 [I2V] and Ray 2 (Flash) [I2V] — to "The image you uploaded is too large. Please
    # resize it to be no more than 1920x1920 pixels and try again."
    #
    # The learning that should have caught that is fixed too, but learning only ever helps the
    # SECOND attempt. A picture is never REQUIRED to be bigger, 1920 is the commonest cap a
    # site states, and every pool holds in-bounds files — so this spends no attempt discovering
    # something avoidable.
    #
    # A PREFERENCE, NOT A FILTER, and the fallback is the point: if a pool holds nothing within
    # the bound, the pick is unchanged. A too-large image is still better than no image, and a
    # model whose only suitable file is 2048 wide must still be exercised. An image whose
    # header cannot be read counts as within — see oa_image_size.within for why.
    if media_type == 'image':
        _fits = [f for f in files if _image_within(_os.path.join(folder, f))]
        if _fits and len(_fits) < len(files):
            files = _fits
    recent = _recent_local.get(media_type, []) if media_type else []
    fresh  = [f for f in files if f not in recent]
    chosen = random.choice(fresh if fresh else files)
    if media_type and media_type in _recent_local:
        _recent_local[media_type].append(chosen)
        if len(_recent_local[media_type]) > _AVOID_LAST:
            _recent_local[media_type].pop(0)
    _picked = _os.path.join(folder, chosen)
    # AND WHEN THIS MODEL HAS NAMED ITS CEILING, honour it — with a copy, not by narrowing the
    # choice. The preference above helps only while the pool holds something inside the bound;
    # a model that says "no more than 1920x1920" and a pool that is 2048 throughout leaves it
    # nothing to prefer, which is how two Luma models failed three attempts each. Made once and
    # cached, so this costs one conversion per picture per limit, and the pool is untouched.
    if media_type == 'image' and RUN.model_name:
        _cap = _image_max_side(RUN.model_name)
        if _cap:
            _smaller = image_within_max_side(_cap, source=_picked)
            if _smaller:
                return _smaller
    return _picked


_TRIMMED_DIR = _os.path.join(_MEDIA_DIR, "_trimmed")

# Pairs BUILT from the pool live here, never in media_upload's own folders — that tree is the
# owner's curated pool and nothing generated may be written into it.
_PAIRS_DIR = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "_generated_pairs")

# The one curated pair, kept as the fallback for when ffmpeg is missing or the pool is too thin.
_CURATED_FIRST = _os.path.join(_MEDIA_DIR, "frame_pairs", "first_frame.png")
_CURATED_LAST = _os.path.join(_MEDIA_DIR, "frame_pairs", "last_frame.png")


def a_frame_pair(seed_name=None):
    """Two DIFFERENT pool images at one shared size — (first, last). Never raises.

    WHY THIS EXISTS. Fifty-three models take a "first frame / last frame" pair, and every one of
    them was handed the same curated apple, every run, for months. The owner spotted it from the
    board: "why do you keep using these same damn apple pictures soo much?! there is an obvious
    lack of randomness". They were right, and it was not the random picker — it was one fixed
    pair serving fifty-three models.

    IT WAS FIXED FOR A REASON, and the reason still holds: the site refuses a pair whose halves
    differ in size ("The start and end images must have the same width and height"), so two
    images picked at random cannot simply be handed over. They can be MADE to match, which is
    what this does — same machinery that already trims clips to a model's stated length.

    TWO DIFFERENT PICTURES, deliberately. A start and an end that are nearly identical barely
    exercise a transition; two unrelated frames make the model do the work it exists to do.

    Falls back to the curated pair for every reason it might not work — no ffmpeg, a pool with
    fewer than two images, an unreadable file — so this can only ever add variety, never remove
    a working input.
    """
    first, last = _CURATED_FIRST, _CURATED_LAST
    try:
        folder = _os.path.join(_MEDIA_DIR, "images")
        pool = sorted(f for f in _os.listdir(folder) if f.lower().endswith(tuple(_IMG_EXTS)))
        if len(pool) < 2 or not _tools.find_tool("ffmpeg"):
            return first, last
        # SEEDED ON THE MODEL, so one model's two halves are decided together and stay stable
        # across its retries — a retry that silently changes the input is not a retry of the
        # same thing. Different models get different pairs.
        rnd = random.Random(seed_name or random.random())
        a, b = rnd.sample(pool, 2)
        _os.makedirs(_PAIRS_DIR, exist_ok=True)
        # ONE SHARED SIZE. 1024x1024 rather than either picture's own: padding to a square
        # keeps both whole (no crop) and lands on a size every one of these models accepts.
        out = []
        for src in (a, b):
            dest = _os.path.join(_PAIRS_DIR, "pair_%s_%s.png" % (
                re.sub(r'[^A-Za-z0-9]+', '_', _os.path.splitext(src)[0])[:24], "1024"))
            if not _os.path.exists(dest):
                r = subprocess.run(
                    [_tools.find_tool("ffmpeg") or "ffmpeg", "-y", "-i", _os.path.join(folder, src), "-vf",
                     "scale=1024:1024:force_original_aspect_ratio=decrease,"
                     "pad=1024:1024:(ow-iw)/2:(oh-ih)/2:color=black",
                     "-frames:v", "1", dest],
                    capture_output=True, text=True, timeout=90,
                    creationflags=(0x08000000 if _os.name == "nt" else 0))
                if r.returncode != 0 or not _os.path.exists(dest):
                    return first, last
            out.append(dest)
        return out[0], out[1]
    except Exception:
        return first, last


# The shortest input clip the PLATFORM will accept, regardless of what a model's tooltip
# advertises as its maximum. Taken from the site's own validation message, not guessed:
#   "Your audio is too brief. Please use a file that is at least 3 seconds long to ensure
#    proper processing."
# 3.2 rather than 3.0 for the same reason every other bound here carries margin — a clip
# trimmed to exactly the limit lands on the wrong side of it often enough to matter.
# Audio only. There is deliberately no video entry: the site has never stated one, and
# inventing a floor is the kind of assumption that causes bugs like this rather than fixing
# them. Add one only when the site says so.
_INPUT_MEDIA_MIN_SECONDS = {'audio': 3.2}


# How to WRITE each container, so a file we produce ourselves comes out in a format the
# model will actually take.
#
# Everything we build with ffmpeg used to come out as .mp3 or .mp4, whatever the slot said.
# That is fine until a model rejects a format: the rejection is learned (see
# _allowed_exts_for), the eligible pool narrows to, say, wav only — and then the trim wrote
# an .mp3 anyway and was rejected again, identically, for as many attempts as it had. The
# learning could never take effect on any model whose fix required a different container,
# which is the case it exists for.
#
# Order matters: the first entry for a media type is the preferred one, so a model with no
# learned constraint keeps getting exactly what it got before.
_FFMPEG_WRITE = {
    'audio': [
        ('mp3',  ['-c:a', 'libmp3lame']),
        ('wav',  ['-c:a', 'pcm_s16le']),
        ('m4a',  ['-c:a', 'aac']),
        ('aac',  ['-c:a', 'aac']),
        ('flac', ['-c:a', 'flac']),
        ('ogg',  ['-c:a', 'libvorbis']),
        ('opus', ['-c:a', 'libopus']),
    ],
    'video': [
        ('mp4',  ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                  '-movflags', '+faststart']),
        ('mov',  ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac']),
        ('webm', ['-c:v', 'libvpx-vp9', '-b:v', '1M', '-c:a', 'libopus']),
        ('mkv',  ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac']),
    ],
    'image': [
        ('png',  []), ('jpg', []), ('jpeg', []), ('webp', []), ('bmp', []),
    ],
}


def _allowed_exts_for(model_name, media_type, default_exts):
    """Intersect default_exts (BARE exts, e.g. {'mp3','wav'}) with any LEARNED
    accepted formats for this model + media type. Returns default_exts unchanged
    when nothing was learned, else the learned subset intersected with it.

    NO OVERLAP AT ALL is not a reason to ignore the model. default_exts is the set the
    LOCAL POOL is curated for — _VIDEO_EXTS is deliberately just mp4/mov, for instance —
    so a model whose own rejection named webm intersects it to nothing, and falling back to
    the default meant sending the very format that was just refused, over and over. When we
    can WRITE what the model asked for, the model's answer wins: it is the one backed by an
    actual rejection message, and _pick_local_media converts a pool file into it.

    Only falls back when there is nothing to act on — nothing learned, or a format no
    encoder here can produce.
    """
    learned = formats_allowed_for(model_name, media_type)
    if not learned:
        return default_exts
    want = {x.lstrip('.').lower() for x in learned}
    keep = {x for x in default_exts if x.lstrip('.').lower() in want}
    if keep:
        return keep
    writable = {ext for ext, _args in (_FFMPEG_WRITE.get(media_type) or [])}
    return (want & writable) or default_exts


def the_rules_a_pick_must_satisfy(media_type):
    """(min_seconds, max_seconds, allowed_exts) this model imposes on a platform pick.

    MOVED HERE FROM oa_platform_picks, which had grown past its ceiling: deciding what a
    model will accept in a media slot is this module's job, and the duration half already
    sat beside the format half it calls.

    THE RULE, learned twice the hard way: any path that can hand a model a file must
    carry EVERY constraint the local path carries — duration caps (Minimax's 15s audio),
    duration minimums, and the per-model learned formats (a JPEG/PNG-only model handed
    a library WEBP is a guaranteed rejection). A platform pick that cannot be proven to
    satisfy them is refused; the local pool, which is curated and trimmable, carries the
    slot and the census says so."""
    lo = hi = None
    if media_type != 'image':
        try:
            rng = _input_duration_for(RUN.model_name, media_type)
            if rng:
                lo = float(rng[0]) if rng[0] else None
                hi = float(rng[1]) if rng[1] else None
        except Exception:
            pass
    exts = None
    try:
        # from_the_slot=False: this is the one caller that REFUSES a pick rather than
        # preferring one, and the slot's accept attribute is not about URLs. See there.
        got = formats_allowed_for(RUN.model_name, media_type, from_the_slot=False)
        if got:
            exts = [str(x).lower().lstrip('.') for x in got]
    except Exception:
        pass
    return lo, hi, exts


def the_longest_a_pick_may_be(media_type):
    """The model's upper duration bound for this media type, or None.

    Moved here from oa_platform_picks with the_rules_a_pick_must_satisfy, whose job it
    shares: what a model will accept in a media slot is this module's business, and the
    picks module was at its ceiling again.

    Minimax H3 (Reference), 2026-08-23: a library audio pick ran past the model's
    15-second limit — local files are duration-checked and even trimmed, but platform
    picks skipped the check entirely. The site rejected the clip, the retry inherited
    the broken form, and Create sat disabled 'with no reason on the page'. Platform
    picks obey the same limits local files always did; when nothing in the library
    fits, the local pool (which can trim) is the honest fallback."""
    if media_type == 'image':
        return None
    try:
        rng = _input_duration_for(RUN.model_name, media_type)
        return float(rng[1]) if rng and rng[1] else None
    except Exception:
        return None


def the_order_to_try_urls_in(pool, media_type, model_name):
    """The hosted pool, shuffled, with the links this model can actually use asked first.

    THE FORMAT RULE APPLIES TO A LINK EXACTLY AS IT APPLIES TO A FILE. The local pool
    (_narrow_to_learned_formats, just above) and the platform picks both obey what a model has
    published or been refused for. The hosted-URL pool — the third source — did not, so a model
    that says "JPEG, PNG, GIF" could still be handed one of the fifteen .webp links in the image
    pool. Bria - Product Dimensions and Sam 3 (3d Objects) were failing on exactly that, against
    a rule that had already been learned and was already applied everywhere else.

    SORTED, NOT FILTERED, which is the rule this whole area is built on: narrowing a pool to
    nothing costs a pick on every single draw, while an unsuitable link costs one honest failure
    the site will name. Anything allowed simply gets asked first, and a model with no rule keeps
    the full shuffled pool it always had.
    """
    pool = list(pool or [])
    random.shuffle(pool)
    try:
        want = {str(x).lower().lstrip('.')
                for x in (formats_allowed_for(model_name, media_type) or [])}
    except Exception:
        want = set()
    if want:                       # stable, so the shuffle still decides order within a group
        pool.sort(key=lambda u: u.lower().split('?')[0].rsplit('.', 1)[-1] not in want)
    # AND A MODEL WHOSE PROMPT DESCRIBES ITS PICTURE ASKS FOR ITS OWN PICTURE FIRST.
    #
    # Sam 3 (3d Objects) is handed a word and a photograph and has to find the word in the
    # photograph, so any link from the shared pool is a coin flip however well-typed it is —
    # "We couldn't detect any distinct objects based on your prompt", three runs running. The
    # prompt filler is putting the site's published example prompt in the box; this puts the
    # published example image it was written about in the slot beside it.
    #
    # PROMOTED, NOT SUBSTITUTED, in keeping with the rule above: if their example link has
    # rotted, the rest of the pool is still there behind it and the draw carries on.
    if media_type == 'image':
        try:
            if the_image_and_prompt_must_be_one_pair(model_name):
                theirs, _ = the_pair_the_site_publishes(model_name)
                if theirs:
                    pool = [theirs] + [u for u in pool if u != theirs]
        except (AttributeError, KeyError, TypeError, ValueError):
            # A schema this model has no entry for is ordinary; a NameError is a wiring
            # fault and must not be quietly absorbed. It already was once, right here.
            pass
    return pool


_CONTENT_TYPE_SEEN = {}


def remember_content_type(url, headers):
    """File away what a host said it was serving, the one time we already had it in hand.

    The reachability probe makes a ranged GET and reads only the status off it, so the header
    that would have caught Topaz (Colorize)'s refusal was being thrown away on every draw.
    Kept here rather than beside the probe because it is the POOL that acts on it."""
    try:
        _CONTENT_TYPE_SEEN[url] = str((headers or {}).get('content-type', '')
                                      ).split(';')[0].strip().lower()
    except Exception:
        pass


def the_content_type_seen(url):
    """What this URL's host said it was serving last time we asked, or None."""
    return _CONTENT_TYPE_SEEN.get(url)


def a_content_type_fits(ctype, media_type):
    """Whether what a host SAYS it is serving agrees with the kind of slot it is going into.

    A LINK THAT ANSWERS IS NOT YET A LINK THAT WORKS. Some hosts serve an .mp4 as
    application/octet-stream, and part of this site's backend refuses that outright rather than
    sniffing the bytes — "Invalid content type: application/octet-stream. Expected: video/"
    (Topaz (Colorize)), for a link the reachability probe had just called healthy. The extension
    in the path says nothing about what the host puts in the header.

    UNKNOWN FITS, for the same reason unknown passes the reachability probe: a host that sends
    no content-type, or one we could not read, must not be dropped. Only a header that is
    present and plainly disagrees counts against a link — and even then the caller prefers
    rather than requires, so a pool with nothing better still yields.
    """
    if media_type not in ('image', 'video', 'audio') or not ctype:
        return True
    return str(ctype).startswith(media_type + '/')


def _writable_format(media_type, allowed):
    """(extension, ffmpeg args) for the best container we can write that this slot accepts.

    `allowed` is the eligible extension set — already narrowed by anything the model has
    rejected before. Falls back to the media type's preferred format when the set is empty
    or holds nothing we know how to encode, which keeps the old behaviour exactly.
    """
    options = _FFMPEG_WRITE.get(media_type) or []
    if not options:
        return None, []
    if allowed:
        want = {str(x).lstrip('.').lower() for x in allowed}
        for ext, args in options:
            if ext in want:
                return ext, args
    return options[0][0], options[0][1]


def _transcode_media(src, media_type, allowed):
    """Convert a pool file into a format this slot accepts. Returns the new path, or None.

    Reached when the pool holds nothing in the required format at all — a model that will
    only take .wav, say, against a pool of .mp3 recordings. That used to return no file and
    fall through to the platform picker or a failure; converting one is both cheap and
    already possible, since ffmpeg is here for the duration trimming anyway.
    """
    ext, args = _writable_format(media_type, allowed)
    if not ext:
        return None
    if _os.path.splitext(src)[1].lstrip('.').lower() == ext:
        return src
    try:
        _os.makedirs(_TRIMMED_DIR, exist_ok=True)
        stem = re.sub(r'[^A-Za-z0-9]+', '_', _os.path.splitext(_os.path.basename(src))[0])[:40]
        out = _os.path.join(_TRIMMED_DIR, f"{stem}_as.{ext}")
        if not _os.path.exists(out):
            cmd = [_tools.find_tool('ffmpeg') or 'ffmpeg', '-y', '-i', src] + list(args) + [out]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            if r.returncode != 0 or not _os.path.exists(out):
                print(f"  input-media: could not convert {_os.path.basename(src)} to .{ext} "
                      f"({r.returncode}) — {(r.stderr or '').strip()[-160:]}")
                return None
        print(f"  input-media: the pool has no .{ext} {media_type}; converted "
              f"{_os.path.basename(src)}")
        return out
    except Exception as e:
        print(f"  input-media: convert error ({e})")
        return None


def trim_target_seconds(dmin, dmax):
    """How long a clip to build when no pool file fits the model's advertised range.

    LIFTED OUT SO IT CAN BE TESTED. The suite that covers this used to carry its own
    hand-written copy of the arithmetic and check the copy, so flipping a comparison here
    would not have failed anything — while the symptom is the one the whole floor exists to
    prevent: two-second clips sent to a model that rejects anything under three, over and
    over, each one a wasted generation.

    Aims for the middle of the range with a margin at both ends, because a clip on the exact
    boundary is rejected by a site that means 'less than' when it says 'up to'.
    """
    lo = dmin if dmin is not None else 0.0
    hi = dmax if dmax is not None else 1e9
    target = max((lo if lo > 0 else 0.5) + 0.3,
                 min((hi - 0.5) if dmax is not None else 8.0,
                     ((lo if lo > 0 else 1.0) + (hi if dmax is not None else 8.0)) / 2.0))
    return round(max(0.5, target), 1)

def _media_fitting_duration(folder, files, media_type, dmin, dmax, allowed=None):
    """Return a clip path whose duration fits [dmin, dmax]: a pool clip if one
    fits, else a trimmed copy (ffmpeg) of a long-enough source. None if we can't
    produce one (caller then falls back to the normal pick).

    `allowed` is the eligible extension set, so a clip WE build lands in a format the model
    accepts — see _FFMPEG_WRITE for why writing mp3/mp4 regardless was a real failure."""
    lo = dmin if dmin is not None else 0.0
    hi = dmax if dmax is not None else 1e9
    scored = []
    for fn in files:
        fp = _os.path.join(folder, fn)
        d = _media_duration(fp)
        if d is None:
            continue
        scored.append((fp, d))
    # 1) a pool clip that already fits (strictly under a "less than" max via -0.1)
    fits = [(fp, d) for fp, d in scored if lo <= d <= (hi - 0.1 if dmax is not None else hi)]
    # AND AT A FRAME RATE THE MODEL WILL ACCEPT, where one has been stated. A rule about the
    # clip's rate is as binding as a rule about its length, and is filtered in the same place
    # so a single pass answers both — Bria's keypoint eraser wants 20 to 30, and a clip outside
    # that is rejected however perfect its duration. Skipped entirely when no rule is known,
    # which is almost every model, so this costs nothing to have.
    _fps_rule = _input_fps_for(RUN.model_name) if media_type == 'video' else None
    if _fps_rule and fits:
        _ok = [(fp, d) for fp, d in fits
               if _fps_is_acceptable((the_shape_of(fp) or (0, 0, 0, None))[3], _fps_rule)]
        if _ok:
            fits = _ok
        else:
            print(f"  input-media: no pool clip is between {_fps_rule[0]} and {_fps_rule[1]} "
                  f"fps — using the best duration match and letting the site say so")
    if fits:
        # WHEN THE SITE HAS STATED A MINIMUM, TAKE THE LONGEST CLIP THAT FITS — do not pick at
        # random from everything that merely clears the bar.
        #
        # LTX v2.3 (Retake Video), three attempts, three rejections: "at least 5.5 seconds"
        # (ours was 5.04), then "at least 5.9", then "at least 5.9" again. Each rejection was
        # learned correctly and each retry aimed just past the number the site had last quoted —
        # 5.5 → 5.7, 5.9 → 6.1 — so every attempt sat within a few tenths of a limit that kept
        # moving, while the pool held eleven-second clips that would have cleared all of them
        # outright.
        #
        # A stated minimum is a hard validation; hugging it buys nothing. Variety still matters
        # and is preserved exactly as before when the model states NO minimum, which is almost
        # all of them — this only changes behaviour for the models that have already told us
        # they are fussy.
        # CLEARING THE BAR IS THE POINT; BEING THE LONGEST IS NOT.
        #
        # This returned the single longest clip, which satisfies the argument above and throws
        # variety away completely: the same file, every pick, every run, for every model with a
        # stated minimum. Reported on Minimax Music — five sung tracks supplied specifically so
        # there would be variety, and forty consecutive picks returned track one. All five are
        # 59.9 seconds against a 15-second rule, so "the longest" is a coin that always lands
        # the same way up.
        #
        # The real requirement is DISTANCE FROM THE BAR, not maximality. Anything comfortably
        # clear satisfies the LTX lesson — the failure there was clips a few tenths above a
        # moving limit, not clips that were merely not the longest — so the choice is made
        # among everything with real headroom, and only falls back to the longest when nothing
        # has any.
        if lo > 0:
            _clear = [fd for fd in fits if fd[1] >= max(lo * 1.5, lo + 3.0)]
            if _clear:
                return random.choice([fp for fp, _ in _clear])
            return max(fits, key=lambda fd: fd[1])[0]
        return random.choice([fp for fp, _ in fits])
    # 2) trim a source to a target safely inside the range. VARY the source per
    #    pick (random among long-enough clips, avoiding recently-used ones) and
    #    cache PER (source, length) — so the tight-constraint models cycle through
    #    different trimmed inputs across runs instead of all reusing one clip.
    #    More input variety = better bug-surfacing (the whole point of testing).
    target = trim_target_seconds(dmin, dmax)

    # THE PLATFORM'S OWN FLOOR, which the tooltips do not mention.
    #
    # Reported live: "Wan v2.6 [T2V] — Your audio is too brief. Please use a file that is at
    # least 3 seconds long to ensure proper processing", three attempts, every one a 2-second
    # clip. Nothing was wrong with the pool — every file in it is 12-24s. WE built the 2-second
    # clip: when a tooltip advertises only a maximum, the target lands mid-range, so an
    # advertised max of 3s produces 2.0s, 4s produces 2.5s and 2s produces 1.5s. All three are
    # below a minimum the site enforces but never advertises.
    #
    # And retrying could not possibly help. The SOURCE rotates deliberately (see the
    # random pick among long-enough clips), so the three attempts used three different
    # recordings — the user confirmed by listening to them — but the TARGET LENGTH is
    # computed the same way every time. Three different files, all cut to the same
    # rejected 2 seconds. Varying the input while keeping the fatal parameter fixed is
    # why more attempts made no difference.
    #
    # Only audio, and only 3s, because that is what the site actually stated. No guess is made
    # about video — an invented floor there would be exactly the kind of assumption that
    # causes this sort of bug rather than fixing it.
    _floor = _INPUT_MEDIA_MIN_SECONDS.get(media_type)
    if _floor and target < _floor:
        if dmax is not None and _floor > hi:
            # The advertised maximum and the enforced minimum contradict each other. The
            # minimum is a hard validation the site prints; the maximum came from a tooltip we
            # parsed. Trust the validation, and say so loudly — a site that cannot be satisfied
            # is the web team's to see, not ours to paper over.
            print(f"  input-media: {media_type} — this model advertises a max of {hi}s but the "
                  f"platform rejects anything under {_floor}s. SITE CONTRADICTION; using "
                  f"{_floor}s so the upload is at least valid.")
        else:
            print(f"  input-media: raising {media_type} target {target}s → {_floor}s "
                  f"(the platform rejects anything shorter, whatever the tooltip says)")
        target = _floor
    long_enough = [fp for fp, d in scored if d and d >= target + 0.3]
    if not long_enough:
        long_enough = [fp for fp, d in scored if d]   # fallback: any clip (trim just caps it)
    if not long_enough:
        return None
    recent = _recent_local.get(media_type, [])
    fresh = [fp for fp in long_enough if _os.path.basename(fp) not in recent]
    src = random.choice(fresh if fresh else long_enough)
    if media_type in _recent_local:   # rotate sources across picks
        _recent_local[media_type].append(_os.path.basename(src))
        if len(_recent_local[media_type]) > _AVOID_LAST:
            _recent_local[media_type].pop(0)
    try:
        _os.makedirs(_TRIMMED_DIR, exist_ok=True)
        # The format the SLOT accepts, not whatever we happen to encode fastest.
        out_ext, _codec = _writable_format(media_type, allowed)
        if not out_ext:
            out_ext, _codec = ('mp4', []) if media_type == 'video' else ('mp3', [])
        _src_stem = re.sub(r'[^A-Za-z0-9]+', '_', _os.path.splitext(_os.path.basename(src))[0])[:40]
        out = _os.path.join(_TRIMMED_DIR, f"{_src_stem}_{str(target).replace('.', '_')}s.{out_ext}")
        if not _os.path.exists(out):
            if media_type == 'video':
                cmd = [_tools.find_tool('ffmpeg') or 'ffmpeg', '-y', '-ss', '0', '-i', src, '-t', str(target)] + \
                      list(_codec) + [out]
            else:
                cmd = [_tools.find_tool('ffmpeg') or 'ffmpeg', '-y', '-i', src, '-t', str(target)] + list(_codec) + [out]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if r.returncode != 0 or not _os.path.exists(out):
                print(f"  input-media: trim failed ({r.returncode}) — falling back to full clip")
                return None
        print(f"  input-media: {media_type} needs {dmin}-{dmax}s; no clip fit → trimmed "
              f"{_os.path.basename(src)} to {target}s")
        return out
    except Exception as e:
        print(f"  input-media: trim error ({e})")
        return None


# ---------------------------------------------------------------------------
# EVERY REAL HOSTED FILE WE CAN SUPPLY, in one place.
#
# WHY IT EXISTS. Two passes fill the same text boxes. An early one knows about our curated
# hosted assets — LoRA weights, rigged meshes, frame pairs — and puts a real working link in.
# A later pass recalculates every secondary text box from scratch, treats itself as the final
# authority, and overwrites whatever the first one typed.
#
# On the four LTX LoRA models it BLANKED the real LoRA weights link we had already supplied,
# so the site correctly greyed out Create and no job was ever submitted. The proof sits in
# the same run: four sibling LoRA models that happen not to expose that box succeeded minutes
# apart using the identical file. On Meshy (Rigging) it blanked our curated rigged-humanoid
# mesh, a fallback quietly substituted a generic test shape, and the site said — correctly —
# that the mesh is not a valid humanoid.
#
# Six of twenty-one failures in one run, from one habit.
#
# The fix is not to reorder the passes, which would just move the argument. It is to give
# them a shared source of truth: a box already holding one of OUR OWN files is a box that
# has been answered, and no later pass may blank it. Fields we genuinely cannot supply are
# still left empty and still fail loudly — that is deliberate and stays.


# ─────────────────────────────────────────────────────────────────────────────────────────────
# THE HOSTED-URL POOLS — our own files, on the open web, addressable by the site
#
# THESE ARE HERE TO BREAK A CYCLE, and the honest version of the story is that they were always
# in the wrong place. This is the pools module. Three pools lived in oa_randomize and oa_upload
# instead, so _our_hosted_assets() — which has to know every URL we might legitimately put in a
# text field — reached UPWARD for them with two deferred imports, carrying a docstring that said
# in as many words: "a top-level import would be a cycle". It was right. Together with a third
# back-edge in oa_learning, those two welded seven modules into one strongly-connected
# component that could not be loaded, read or tested in any order.
#
# Nothing here is behaviour. They are three literal collections of strings, with no dependency
# on anything in either module they came from, which is exactly why the deferred import felt
# harmless: the data did not care where it lived, so nobody moved it. The modules that use them
# import them back by name, which is an ordinary downward edge and closes nothing.
# ─────────────────────────────────────────────────────────────────────────────────────────────


# Real, user-hosted 3D asset files for models whose schema requires a plain-
# text URL to an external mesh — there is no upload widget for these fields
# (verified live: Trellis v2 (Retexture)'s "Mesh Url" and its siblings are
# genuine <textarea>s with a "https://.../....glb" placeholder, same shape
# as the LoRA fields), so the only way to satisfy them is a real, working
# URL. Each verified via direct download + magic-byte check (real FBX/GLB,
# not an error page) before being wired in.
#
# FIX (2026-07-10): "Meshy (Rigging)" kept failing live with "The 3D model
# you uploaded isn't a .glb file" even though the URL served a genuine,
# verified .glb. Root cause, confirmed by testing the actual site behavior
# (not just the theory that curl-verified content was enough): the site
# validates the URL's own PATH, not just the fetched content or the raw
# string — Google Drive download links (`uc?export=download&id=...` /
# `drive.usercontent.google.com/download?id=...`) can NEVER have a real
# extension in their path, only in query params or the Content-Disposition
# header, so no amount of appending `&filename=X.glb` to the query string
# ever satisfies a path-based check. Fixed by moving all of these files to
# a public GitHub repo (github.com/Drakey83/otoy-mesh-files) — a
# raw.githubusercontent.com URL has the real filename as part of the actual
# path, and is also more reliable at team scale than Drive (no per-file
# daily view quota).
# A REAL 3D DATASET for trainer models whose "Data Url" field wants a .zip OF MESHES rather
# than a mesh. Trellis v2 (LoRA Trainer) failed 3 times on 21 August with data_url sent as ""
# — nothing in any pool was a dataset — and then "We couldn't access the 3D dataset" when a
# guess was tried. The trainer's own documentation (read 2026-08-21): a .zip of .glb/.gltf/
# .obj/.fbx/.stl/.ply files; fewer than 10 objects is accepted and simply billed as 10. The
# file is four of our own verified meshes zipped (37 MB), hosted in the same GitHub repo as
# every other mesh — the path carries the real .zip extension, which this site checks.
_DATASET_URL_POOL = {
    '3d_assets_zip': 'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/trellis_dataset.zip',
}


_MESH_URL_POOL = {
    'object':        'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/object.glb',   # generic untextured object
    'humanoid_glb':  'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/humanoid.glb',   # rigging-ready character
    'humanoid_fbx':  'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/humanoid.fbx',   # converted copy of the same mesh, for FBX-only inputs
}


# Real, PUBLICLY-hosted LoRA .safetensors files for the LTX "LoRA"-family
# models whose "LoRAs" array field is REQUIRED (confirmed live 2026-07-10:
# a genuine URL-paste <textarea> inside a default "LoRAInput #1" entry,
# placeholder "https://example.com/path/to/lora.safetensors" — no upload
# widget). Unlike mesh/frame/face/garment, no user-hosting needed here —
# real LoRAs for these exact architectures are already published on
# HuggingFace by Lightricks (the LTX-2 maker) / the community, verified via
# HEAD request (real file, correct size, under the "3 GB per LoRA" schema
# limit). HuggingFace's own `/resolve/main/...` URL is a stable permanent
# link (redirects to a freshly-signed CDN URL on every request), so this
# never goes stale the way a signed download link would.
_LORA_URL_POOL = {
    '19b': 'https://huggingface.co/Lightricks/LTX-2-19b-IC-LoRA-Detailer/resolve/main/ltx-2-19b-ic-lora-detailer.safetensors',
    # PROVEN BY HAND BY THE OWNER on 2026-09-05, on LTX 2.3 : 22B [Distilled] LoRA — they
    # filled the form themselves and it generated. That settles ours-vs-theirs for this
    # whole family: the adapter is fine and the fetch works, so anything still failing is
    # on our side of the form. Range-fetched here too (HTTP 206, real safetensors bytes).
    #
    # Replaces a third-party OUTPAINT mirror that was being handed to inpaint, extend and
    # plain LoRA variants alike — a transition adapter is the general-purpose one of the
    # two and is what the owner's own working form used.
    '22b': 'https://huggingface.co/joyfox/LTX-2.3-Transition-LORA/resolve/main/ltx2.3-transition.safetensors',
    # FLUX.2 [klein] 9B: a real klein-9B-trained LoRA (linoyts = HF diffusers
    # team's reference DreamBooth output, 33.6 MB, verified listed on HF
    # 2026-07-21). Scoped to klein-9B ONLY: FLUX.1 LoRAs are NOT compatible with
    # FLUX.2 (different transformer + LoRA key namespace) and 4B LoRAs won't
    # attach to the 9B — so this must never be handed to a non-klein flux model.
    'flux2_klein_9b': 'https://huggingface.co/linoyts/flux2-klein-lora/resolve/main/pytorch_lora_weights.safetensors',
    # FLUX.2 [klein] 4B needs its OWN, and the comment above already said so: a 9B LoRA does not
    # attach to a 4B model. It was being handed one anyway, and the run split exactly on that
    # line — every 9B LoRA variant succeeded, both 4B ones failed with the site saying precisely
    # what was wrong: "The LoRA you're using isn't compatible with the current model."
    #
    # A plain STYLE LoRA, like the 9B entry, rather than one of the control LoRAs also published
    # for klein-4B (depth, pose, outpaint): those expect conditioning we are not supplying, so a
    # failure would say more about our prompt than about the model. 92 MB, listed and range-
    # fetched on 2026-08-18.
    'flux2_klein_4b': 'https://huggingface.co/Norod78/flux2-klein-4b-lora-old-gods/resolve/main/flux2-klein-4b-lora-old-gods.safetensors',
    # MiniMax H3, for the three models that had no adapter at all and were being handed an LTX
    # one — "The LoRA you selected isn't compatible with this model." Published by fal, which is
    # the same infrastructure the site runs these on, and its filename says what it covers:
    # t2v-i2v-r2v, which is exactly the three variants that need it —
    #   Minimax H3 (LoRA) · Minimax H3 (LoRA) [I2V] · Minimax H3 (Reference : LoRA)
    # A plain STYLE LoRA for the same reason the klein entry is one: the control LoRAs published
    # beside it (camera motion, prompt rewriter, turbo) expect conditioning or step counts we do
    # not supply, so a failure would say more about our form than about the model. 125.2 MB,
    # HEAD-verified 200 on 2026-08-28.
    'minimax_h3': 'https://huggingface.co/fal/MiniMax-H3-Realism-People-LoRA/resolve/main/h3-realism-people-t2v-i2v-r2v.safetensors',
    # TRELLIS.2, whose model refused every attempt with "To proceed, please provide at least one
    # TRELLIS.2 LoRA URL for sparse structure, geometry, or texture" — three optional fields of
    # which one is needed, and we had none. Two real TRELLIS2-trained adapters, so the texture
    # field and the geometry field each get one built for it rather than sharing a file trained
    # for the other. 35.7 MB and 71.3 MB, HEAD-verified 200 on 2026-08-28.
    'trellis_texture': 'https://huggingface.co/unfundedResearcher/TRELLIS2-Minecraft-Texture-LoRA-v1/resolve/main/adapter_model.safetensors',
    'trellis_geometry': 'https://huggingface.co/unfundedResearcher/TRELLIS2-Minecraft-LoRA-v1/resolve/main/peft/adapter_model.safetensors',
}


# General-purpose hosted image URLs for the "Use URL" toggle path (see
# _fill_media_url_via_toggle): when a model's REQUIRED image field keeps
# rejecting file uploads because the site's background upload→https-URL
# round trip loses the race against Create (confirmed live on "Sam 3 (3d
# Objects)": blob: preview renders instantly but the server never got a real
# https URL, so submits failed with "Missing value for field Image Url" /
# "must start with https://"), pasting an already-hosted https URL into the
# field's own Use-URL mode sidesteps that race entirely — there is no upload
# to wait on.
_IMAGE_URL_POOL = [
    'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/person.png',
    'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/face_1.png',
    'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/face_2.png',
]

# A URL FIELD HAS A TYPE, AND THERE WAS ONLY ONE POOL.
#
# `video_url` is a plain string field with no file input beside it, so nothing can be uploaded
# to it - a URL is the only way to fill it. The only pool that existed held IMAGES, so a video
# field was handed a picture, and the site said what you would expect: "We couldn't access the
# video from the provided URL. Please check the link and try again, ensuring it's a valid,
# publicly accessible video URL." LTX v2.3 (Retake Video) and Sora v2 (Characters) both failed
# that way in one run.
#
# THESE ARE THE SITE'S OWN EXAMPLES, harvested from the `examples` in its published input
# schema - 92 video and 52 audio URLs are offered there. Using the site's own sample media is
# strictly better than hosting our own: it is what its backend already fetches successfully in
# its own documentation, so "can the server reach this" stops being a question. The ones below
# are the most-referenced, which are the least likely to be retired.
#
# Kept short on purpose. This is a fallback for the handful of fields that cannot take an
# upload - the curated LOCAL pools remain the primary path for everything that can.
# EVERY ONE OF THESE WAS CHECKED REACHABLE, and the first draft was not: two of the five urls I
# picked by popularity were on the BARE `fal.media` host, which does not resolve at all. A pool
# where one entry in three is dead is worse than a short pool - it fails one generation in three
# at random, which reads as flakiness rather than as a bad url. `v3b.fal.media`,
# `v3.fal.media` and `storage.googleapis.com` all resolve; the bare host does not.
# tests/test_the_url_pools_are_alive.py re-checks them, so a retired one is a failed check
# rather than a failed generation.
_VIDEO_URL_POOL = [
    'https://v3b.fal.media/files/b/0a8824b1/sdm0KfmenrlywesfzY1Y1_if6euPp1.mp4',
    'https://storage.googleapis.com/falserverless/web-examples/wan/t2v.mp4',
    'https://v3b.fal.media/files/b/0a8d03c4/zy-MD131DqeVEi8VRMUmD_out_9sec.mp4',
    'https://v3b.fal.media/files/b/0a963ecf/eVoII1AsconU8SpPx5xoE_output.mp4',
]

# REAL TYPEFACES, because a font field cannot be answered any other way. Ideogram v3 (Layerize
# Text) will not enable Create until four font FILE urls are filled — "the form still wants: Font
# File H2 Url, Font File Body Url, Font File Small Url" — and its schema publishes an example for
# none of the eight font fields, so there is nothing to fall back on and no font in any local
# pool. The model could not be run at all.
#
# Google's own font repository is the obvious source: public, stable paths, and every one of
# these was fetched and checked before being written down — HTTP 200 and a real TrueType magic
# number (00010000), not a 404 page with a .ttf on the end. A sixth candidate (Roboto) answered
# 404 and is deliberately absent rather than left in to fail one field in six at random, which is
# the lesson the video pool records above.
_FONT_URL_POOL = [
    'https://raw.githubusercontent.com/google/fonts/main/ofl/lato/Lato-Regular.ttf',
    'https://raw.githubusercontent.com/google/fonts/main/ofl/opensans/OpenSans%5Bwdth%2Cwght%5D.ttf',
    'https://raw.githubusercontent.com/google/fonts/main/ofl/montserrat/Montserrat%5Bwght%5D.ttf',
    'https://raw.githubusercontent.com/google/fonts/main/ofl/inter/Inter%5Bopsz%2Cwght%5D.ttf',
]

_AUDIO_URL_POOL = [
    'https://storage.googleapis.com/falserverless/model_tests/diffrythm/rock_en.wav',
    'https://v3.fal.media/files/rabbit/9_0ZG_geiWjZOmn9yscO6_output.mp3',
    'https://storage.googleapis.com/falserverless/canary/18e15559-ab3e-4f96-9583-be5ddde91e43.mp3',
]


def image_at_exact_size(width, height, source=None):
    """A copy of a pool image at EXACTLY width x height, or None if one cannot be made.

    WHY THIS EXISTS. Kandinsky v5 rejected three attempts in a row with

        The image you uploaded isn't the right size. Please use an image that is 768 pixels
        wide and 512 pixels tall.

    and then Create stayed dead, which surfaced as the opaque "a required field is likely
    missing or invalid". The model states its sizes in its own tooltip - one of 768x512,
    512x768, 512x512 - and the curated pool holds NOT ONE image at any of them. No amount of
    picking a better file from the pool can satisfy a demand for exact dimensions; the file has
    to be made.

    COVER, THEN CENTRE-CROP, so the result is exactly the asked-for box with nothing letterboxed
    and nothing squashed - a distorted subject is a worse test of a model than a cropped one.
    ffmpeg is already a hard dependency here (it measures every clip and builds every hover
    preview), so this adds no new requirement.

    Cached by size and source, because a run may need the same size for several models and the
    conversion is the expensive part.
    """
    try:
        w, h = int(width), int(height)
    except (TypeError, ValueError):
        return None
    if not (0 < w <= 8192 and 0 < h <= 8192):
        return None
    src = source or _pick_local_media(_image_pool_for_model(getattr(RUN, 'model_name', '') or ''),
                                      _IMG_EXTS, media_type='image')
    if not src or not _os.path.exists(src):
        return None
    out_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '_sized_cache')
    try:
        _os.makedirs(out_dir, exist_ok=True)
    except OSError:
        return None
    stem = re.sub(r'[^A-Za-z0-9]+', '_', _os.path.splitext(_os.path.basename(src))[0])[:40]
    out = _os.path.join(out_dir, f'{stem}_{w}x{h}.png')
    if _os.path.exists(out) and _os.path.getsize(out) > 0:
        return out
    ff = _tools.find_tool('ffmpeg')
    if not ff:
        print('  exact-size image: ffmpeg was not found (PATH or the winget folder), so the size cannot be produced')
        return None
    vf = (f'scale={w}:{h}:force_original_aspect_ratio=increase,'
          f'crop={w}:{h}')
    try:
        subprocess.run([ff, '-y', '-i', src, '-vf', vf, '-frames:v', '1', out],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    except Exception as e:
        print(f'  exact-size image: ffmpeg failed ({str(e)[:60]})')
        return None
    if _os.path.exists(out) and _os.path.getsize(out) > 0:
        print(f'  exact-size image: made {_os.path.basename(out)} from '
              f'{_os.path.basename(src)} for a model that demands {w}x{h}')
        return out
    return None


def images_at_one_size(how_many, width, height):
    """`how_many` DIFFERENT pictures, every one exactly width x height. Fewer if the pool
    is small; [] if none can be made.

    WHY DIFFERENT PICTURES MATTER. This exists for the rejections that demand two of our
    files agree — "The start and end images must be the same size" (Rife), "Your mask and
    image must be the same size" (Ideogram v2 (Edit)) — and the lazy answer, one picture
    put in both slots, satisfies the letter of that while making the test worthless: a
    frame-interpolation model handed identical start and end frames has nothing to
    interpolate. Distinct sources, one size.

    The equality is what the site asked for; the variety is what keeps the run a test.
    """
    try:
        n = int(how_many)
    except (TypeError, ValueError):
        return []
    folder = _image_pool_for_model(getattr(RUN, 'model_name', '') or '')
    out, seen = [], set()
    # A BOUNDED HUNT, not a loop until success: _pick_local_media draws at random, so a
    # small folder would otherwise spin here for as long as it kept drawing repeats.
    for _ in range(max(1, n) * 6):
        if len(out) >= n:
            break
        src = _pick_local_media(folder, _IMG_EXTS, media_type='image')
        if not src or src in seen:
            continue
        seen.add(src)
        made = image_at_exact_size(width, height, source=src)
        if made and made not in out:
            out.append(made)
    return out


def image_within_max_side(max_side, source=None):
    """A copy of an image no wider or taller than `max_side`, or the original if it already is.

    THE SIBLING OF image_at_exact_size ABOVE, for the other thing the site says about size. Two
    Luma models failed the run of 20 August with

        The image you uploaded is too large. Please resize it to be no more than 1920x1920
        pixels and try again.

    and the cure that existed — prefer the smallest file in the pool — could not work: three of
    the curated pools are 2048x2048 throughout, so the smallest file is also too big and every
    retry sent another one.

    ASPECT PRESERVED, NOTHING CROPPED. A ceiling is a limit, not a shape: `decrease` only ever
    shrinks, so a picture already inside the limit is returned untouched and a portrait stays a
    portrait. The exact-size maker crops because a model demanding 768x512 wants that box; this
    one must not, because nothing here asked for a different composition.

    THE POOLS ARE NEVER MODIFIED. The copy goes in the same _sized_cache the exact-size maker
    uses — the curated files are load-bearing and stay exactly as they are.
    """
    try:
        side = int(max_side)
    except (TypeError, ValueError):
        return None
    if not (16 <= side <= 16384):
        return None
    src = source or _pick_local_media(_image_pool_for_model(getattr(RUN, 'model_name', '') or ''),
                                      _IMG_EXTS, media_type='image')
    if not src or not _os.path.exists(src):
        return None
    # ALREADY SMALL ENOUGH IS THE COMMON CASE, and re-encoding one of those would cost a
    # subprocess and lose quality for nothing. Unknown dimensions count as within, exactly as
    # the pre-emptive preference treats them: a guess is not a reason to rewrite a file.
    if _image_within(src, side):
        return src
    out_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '_sized_cache')
    try:
        _os.makedirs(out_dir, exist_ok=True)
    except OSError:
        return None
    stem = re.sub(r'[^A-Za-z0-9]+', '_', _os.path.splitext(_os.path.basename(src))[0])[:40]
    out = _os.path.join(out_dir, f'{stem}_max{side}.png')
    if _os.path.exists(out) and _os.path.getsize(out) > 0:
        return out
    ff = _tools.find_tool('ffmpeg')
    if not ff:
        print('  max-side image: ffmpeg was not found (PATH or the winget folder), so a smaller copy cannot be made')
        return None
    # `force_original_aspect_ratio=decrease` with both sides set to the ceiling fits the whole
    # picture inside a side x side box whichever way round it is.
    vf = f'scale={side}:{side}:force_original_aspect_ratio=decrease'
    try:
        subprocess.run([ff, '-y', '-i', src, '-vf', vf, '-frames:v', '1', out],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    except Exception as e:
        print(f'  max-side image: ffmpeg failed ({str(e)[:60]})')
        return None
    if _os.path.exists(out) and _os.path.getsize(out) > 0:
        print(f'  max-side image: made {_os.path.basename(out)} from '
              f'{_os.path.basename(src)} for a model that takes no more than {side}x{side}')
        return out
    return None


# ── THE SITE'S OWN EXAMPLE MEDIA, harvested from the schemas it publishes ────────────────
#
# WHY THIS EXISTS. Our hosted pools are files on raw.githubusercontent.com. That host serves
# an .mp4 as application/octet-stream and refuses some fetchers outright, and the site says
# so in its own words — collected on 2026-08-26 while the URL-family guard was being
# verified, all four from models the guard had just corrected:
#
#     "Invalid content type: application/octet-stream. Expected: video/"   FFMpeg Compose
#     "We couldn't access the image link you provided..."                  FFMpeg Compose
#     "We couldn't open the file from that link..."                        FLUX 3 Draft Enhance
#     "We can't process this video. Please upload a video in .mp4 or .mov" Blend Video
#
# Meanwhile every model's schema carries `examples` — real media the site chose to
# demonstrate its own fields with, on hosts it fetches from all day (v3.fal.media,
# storage.googleapis.com). 439 of them across the catalogue: 300 images, 89 videos, 50
# audio. They are public, correctly typed, and by construction acceptable to the site.
#
# So they go first and our own pool stays as the fallback. Read once per process from the
# schema file on disk — no network, no run-state dependency, and a missing or unreadable
# file simply leaves the pools as they were.
_EXAMPLE_URL_CACHE = None

_EXAMPLE_EXTS = {
    'image': ('jpg', 'jpeg', 'png', 'webp', 'gif'),
    'video': ('mp4', 'mov', 'webm', 'm4v'),
    # mpga AND aac were dropped, and one of the two mpga links is the only thing that can
    # satisfy Minimax Music: its reference_audio_url wants "a reference song, should contain
    # music and vocals", and every file in our own audio pool is spoken word. The site
    # publishes the song itself as that field's example — and the harvest skipped it purely on
    # the extension, so the model was sent speech every run and refused every run.
    #
    # Three URLs across the whole catalogue, which is the point: the harvest is only worth
    # having if it does not quietly drop the one example a model cannot run without. (glb and
    # fbx are also dropped and correctly so — meshes have their own pool.)
    'audio': ('mp3', 'wav', 'ogg', 'm4a', 'flac', 'mpga', 'aac'),
}


def _example_urls_the_site_publishes():
    """{'image': [...], 'video': [...], 'audio': [...]} from model_schemas.json. Never raises."""
    global _EXAMPLE_URL_CACHE
    if _EXAMPLE_URL_CACHE is not None:
        return _EXAMPLE_URL_CACHE
    found = {k: [] for k in _EXAMPLE_EXTS}
    seen = set()
    try:
        path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "model_schemas.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        def walk(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k == "examples":
                        for e in (v if isinstance(v, list) else [v]):
                            if not isinstance(e, str) or not e.startswith("http") or e in seen:
                                continue
                            tail = e.split("?")[0].rsplit(".", 1)[-1].lower()
                            for fam, exts in _EXAMPLE_EXTS.items():
                                if tail in exts:
                                    seen.add(e)
                                    found[fam].append(e)
                                    break
                    else:
                        walk(v)
            elif isinstance(node, list):
                for x in node:
                    walk(x)

        walk(data)
    except (OSError, ValueError):
        pass
    _EXAMPLE_URL_CACHE = found
    return found


def url_pool_for(media_type):
    """The hosted-URL pool matching a field's type. Never guesses across types.

    The single point of choice, so a new URL-mode caller cannot repeat the original mistake by
    reaching for whichever pool is imported at the top of its file.

    THE SITE'S OWN EXAMPLES COME FIRST (2026-08-26). Ours are on raw.githubusercontent, which
    serves an .mp4 as application/octet-stream and which the site's fetcher refuses for some
    models; the schemas publish 439 pieces of real media on hosts the site fetches from
    constantly. Our files stay at the end of the list, so a model with no published example
    of that kind is exactly as well served as before.
    """
    ours = {'video': _VIDEO_URL_POOL,
            'audio': _AUDIO_URL_POOL,
            'font': _FONT_URL_POOL,
            'image': _IMAGE_URL_POOL}.get(media_type) or _IMAGE_URL_POOL
    # A FONT HAS NO PUBLISHED EXAMPLES TO PREFER. The site's own harvest holds media, not
    # typefaces, so mixing them in here would hand a .mp4 to a field that wants a .ttf.
    if media_type == 'font':
        return list(ours)
    theirs = _example_urls_the_site_publishes().get(media_type) or []
    pool = (theirs + list(ours)) if theirs else list(ours)
    return _without_what_the_site_refused(pool)


# ── WHAT THE SITE ITSELF SAID ABOUT OUR LINKS ────────────────────────────────────────────
#
# THE SITE'S REFUSAL IS THE ONLY VERDICT THAT COUNTS, and until 2026-08-26 it was the one
# opinion nothing recorded. Five models in a run of twenty failed all three attempts on
# "we couldn't access the link you provided" — FFMpeg Compose, Extract frame, Merge
# audio-video, FLUX 3 (Draft Enhance), LTX v2 [I2V] — and every retry pasted the SAME link,
# because the only health check we had was a ranged GET from our own browser and that link
# answered it perfectly well.
#
# It would: our browser and the site's backend fetcher are different clients on different
# networks with different rules about content types, hotlinking and user agents. A link we
# can read is not a link the site can read, and no amount of probing from this side will
# ever discover that. The site is the only party who can answer the question, it answers it
# every time it rejects one, and the answer was being thrown away.
#
# So a refusal is written down here, survives the run, and is subtracted from every pool at
# the single point of choice above — which means one model's rejection protects every other
# model that would have drawn the same link.
_URL_HEALTH_PATH = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "url_health.json")
_REFUSED_URLS = None          # {url: {'why': str, 'at': float}} — lazily loaded


def _refused_urls():
    """The links the site has told us it cannot fetch. Never raises; a broken file reads
    as 'nothing refused yet', which costs a retry rather than emptying the pools."""
    global _REFUSED_URLS
    if _REFUSED_URLS is None:
        try:
            with open(_URL_HEALTH_PATH, encoding="utf-8") as f:
                data = json.load(f)
            _REFUSED_URLS = data.get("refused") if isinstance(data, dict) else {}
            if not isinstance(_REFUSED_URLS, dict):
                _REFUSED_URLS = {}
        except (OSError, ValueError):
            _REFUSED_URLS = {}
    return _REFUSED_URLS


def _host_of(url):
    m = re.match(r'https?://([^/?#]+)', (url or '').strip(), re.I)
    return (m.group(1) if m else '').lower()


def the_site_refused_this_link(url, why=""):
    """Record that the site could not fetch `url`. True if this is news.

    Written through immediately rather than at the end of the run: the value of the lesson
    is highest for the very next attempt, and a run that is killed mid-way (which is how the
    long ones end) would otherwise take every lesson with it."""
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return False
    store = _refused_urls()
    if url in store:
        return False
    store[url] = {"why": (why or "")[:200], "at": _time.time()}
    try:
        _env_cfg.atomic_write_json(_URL_HEALTH_PATH, {"refused": store}, indent=1)
    except OSError:
        pass                    # the in-memory half still protects the rest of this run
    return True


def _without_what_the_site_refused(pool):
    """Drop refused links, and send a host the site keeps refusing to the back.

    TWO STRENGTHS, because the two facts differ in confidence. That the site refused THIS
    link is certain, so it is removed. That the site dislikes the whole HOST is an inference
    from repetition, so those links are demoted rather than dropped — if a host turns out to
    be the only source of some kind of media, a demoted pool still serves it, while a
    dropped one would leave the field empty and fail for a different reason.

    NEVER RETURNS EMPTY. A pool with nothing in it is a worse failure than a bad link: the
    box is left blank and the site's complaint changes to one about a missing field, which
    reads as a different bug. If the lessons would empty a pool, they are set aside and the
    original is handed back."""
    store = _refused_urls()
    if not store:
        return pool
    bad_hosts = {}
    for u in store:
        h = _host_of(u)
        if h:
            bad_hosts[h] = bad_hosts.get(h, 0) + 1
    kept = [u for u in pool if u not in store]
    if not kept:
        return pool
    suspect = {h for h, n in bad_hosts.items() if n >= 3}
    if not suspect:
        return kept
    good = [u for u in kept if _host_of(u) not in suspect]
    return (good + [u for u in kept if _host_of(u) in suspect]) if good else kept


def _our_hosted_assets():
    """Every hosted URL this project can legitimately put in a text field.

    The pools are defined above, so this is a plain read. It used to be two deferred imports
    reaching into oa_randomize and oa_upload, wrapped in bare excepts that would have swallowed
    a genuine breakage as silently as they swallowed the cycle — a pool that failed to load
    contributed nothing and said nothing, and the check quietly got weaker."""
    urls = set()
    for pool in (_LORA_URL_POOL, _MESH_URL_POOL, _DATASET_URL_POOL):
        for v in (pool or {}).values():
            if isinstance(v, str):
                urls.add(v)
            elif isinstance(v, (list, tuple)):
                urls.update(x for x in v if isinstance(x, str))
    urls.update(x for x in (_IMAGE_URL_POOL or []) if isinstance(x, str))
    urls.update(x for x in (_VIDEO_URL_POOL or []) if isinstance(x, str))
    urls.update(x for x in (_AUDIO_URL_POOL or []) if isinstance(x, str))
    # AND THE SITE'S OWN EXAMPLES, which became part of the pools on 2026-08-26 and are now
    # most of what we put in a URL box. "One of ours" means "a value this app chose", not
    # "a file we host" — and the passes that replace a wrong-kind value ask exactly that
    # question before touching a box. Without this an audio track holding an image WE put
    # there read as somebody else's deliberate choice and was left in place forever.
    for _fam_urls in (_example_urls_the_site_publishes() or {}).values():
        urls.update(x for x in (_fam_urls or []) if isinstance(x, str))
    return {u.strip() for u in urls if u and u.strip()}


def is_one_of_our_assets(value):
    """Is this text one of OUR OWN hosted files?

    Exact match on the whole trimmed string, deliberately. A substring or hostname test would
    also protect any URL the SITE happened to put in the box as an example — and reading the
    site's example as an answer we chose is a different bug, in the other direction."""
    if not value or not isinstance(value, str):
        return False
    if value.strip() in _our_hosted_assets():
        return True
    # A REPO ID IS ONE OF OURS TOO, and it is not a link so nothing above recognises it.
    #
    # The LoRA path is sent as "joyfox/LTX-2.3-Transition-LORA" now rather than as the full
    # URL — the form the owner proved on the harder variant. This guard exists to stop a later
    # pass BLANKING something we deliberately put there, and it went on comparing against
    # links, so the smart-fill wiped the repo id straight back out: the census read PATH as
    # empty on every model, one line after the opener reported writing it.
    #
    # Matched against the pools themselves rather than by shape, so only a repo we actually
    # send counts — an arbitrary "a/b" in some other box is still fair game.
    _bare = value.strip()
    for _u in _our_hosted_assets():
        _repo, _file = the_repo_and_file_a_lora_url_names(_u)
        if _repo and _bare in (_repo, _file):
            return True
    return False
