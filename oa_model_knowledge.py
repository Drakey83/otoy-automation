"""What we know about a model before we touch its form.

Everything the automation has learned or fetched ABOUT a model, as opposed to anything it does
to a page: which fields it has and what they accept, how long its uploaded clip may be, how many
characters a box will take, whether it wants a face or a voice, what a generation costs, and the
site's own published schema for it.

Nothing here opens a browser or clicks anything. It reads files, parses the site's descriptions
of its own fields, and remembers the answers.

WHY IT IS ITS OWN FILE
This is where the last of the engine's run-varying module globals lived — the load-once caches
for schemas, constraints, character limits, media durations and costs. They could not move
before, because `global` binds inside the module that DEFINES the name: a reader left behind in
the engine would have silently read a stale copy. With the caches and every function that
touches them in one file, that cannot happen — which is the rule tests/test_binding_cohesion.py
enforces.

The dependency arrow points one way: this file must never import otoy_automation.
"""
import ast as _ast
import asyncio
import json
import os as _os
import re
import subprocess

import environment_config as _env_cfg
import oa_tools as _tools
from oa_current_model import RUN

# The active environment's URL, derived the same way the engine derives it — from
# environment_config, once per process. Computed here rather than imported from the engine,
# because importing the engine from an extracted module is the cycle the gate refuses.
BASE_URL = _env_cfg.base_url()


# LEARNED speech-video need: any model that has hit a "couldn't detect speech"
# error is remembered in model_hints (needs_speech) and routed to the speech
# video pool on every future run — mirrors _NEEDS_BODY_MODELS. Populated by
# load_hints; written by record_failure on a NO_SPEECH error.
_NEEDS_SPEECH_MODELS = set()


# ── Data-driven routing sets (built from the discovery scan's help text) ──
# Unlike _model_needs_speech_video's name regex, face- and speech-audio needs
# aren't reliably guessable from the model NAME — but the scan captured each
# model's ⓘ help text, which states them explicitly. We derive the sets once
# from models_discovered.json's help_tooltips (see AUTOMATION_BLUEPRINT.md).
# NOTE: voice-clone models mostly have has_audio_input == False (their
# reference audio is a URL/Browse slot, not a detected file input), so speech-
# audio routing keys on the voice-clone help SIGNAL, not the flag.
_FACE_MODELS = None


_SPEECH_AUDIO_MODELS = None


_FACE_HELP_RE   = re.compile(r'\bface\b|portrait|headshot|main subject|facial|selfie|head ?shot', re.I)

# THE OTHER SENSE OF "FACE". A mesh model's help counts polygon faces — "target face count",
# "face limit", "number of faces" — and five 3D models were handed portraits at 100% odds for
# saying so (2026-10-02, found when the repaired input flags moved the routed count and the
# docs tripwire asked why). Across the 1,207 dev rows these phrases occur 43 times and never
# once beside a human face; they are set aside before the face words are looked for, so a
# genuine face word in the same help text still counts.
_POLYGON_FACE_RE = re.compile(
    r'(?:target|max(?:imum)?|min(?:imum)?|number of|polygon|mesh|triangle|quad)\s+faces?\b'
    r'|\bfaces?\s+(?:count|limit|number|budget|target)s?\b', re.I)


def the_help_speaks_of_a_human_face(help_text):
    """Does this help text ask for a face, portrait or headshot — in the HUMAN sense? A mesh
    model's "target face count" is polygons, and says nothing about the picture it wants."""
    return bool(_FACE_HELP_RE.search(_POLYGON_FACE_RE.sub(' ', help_text or '')))


_VOICE_HELP_RE  = re.compile(r'voice clon|voice-clon|clone.*voice|voice.*clon|voice sample|voice prompt|zero-shot.*(?:voice|tts|speech)|reference audio.*(?:tts|speech|voice)|(?:tts|speech).*reference audio', re.I)


_MUSIC_HELP_RE  = re.compile(r'\bmusic\b|\bsong\b|\blyric|\bmelody|\brhythm|\bbeat\b|instrument', re.I)


def _build_field_intel_sets():
    global _FACE_MODELS, _SPEECH_AUDIO_MODELS
    _FACE_MODELS, _SPEECH_AUDIO_MODELS = set(), set()
    try:
        # THE SHARED, MTIME-STAMPED PARSE. This opened and parsed the 5.9MB catalogue itself,
        # as did two more builders in this file — four parses of one file per engine process,
        # about 98ms and 180MB of allocation, for data one of them already had in hand.
        path = _env_cfg.models_file_path()
        data = _env_cfg.read_catalog(path)
        for m in data.get("models", []):
            name = m.get("name", "")
            help_text = ' '.join(t.get('help', '') for t in m.get('help_tooltips', [])).lower()
            if not help_text:
                continue
            # Face: image-input models whose help calls for a face/portrait. "Takes an
            # image" is read off the recorded slots when there are any — the stored flag
            # was wrong on 315 rows (see input_flags_from_slots) — and off the flag only
            # when discovery recorded no slots at all.
            _takes_image = (input_flags_from_slots(m.get("file_inputs"))["has_image_input"]
                            if m.get("file_inputs") else m.get("has_image_input"))
            if _takes_image and the_help_speaks_of_a_human_face(help_text):
                _FACE_MODELS.add(name)
            # Speech-audio: genuine voice/speech reference-sample models, not music.
            if _VOICE_HELP_RE.search(help_text) and not _MUSIC_HELP_RE.search(help_text) \
                    and not _MUSIC_HELP_RE.search(name.lower()):
                _SPEECH_AUDIO_MODELS.add(name)
    except Exception as _e:
        print(f"  field-intel sets: could not build from models_discovered.json ({_e})")


def _model_needs_face_image(model_name: str) -> bool:
    """True if the model requires a detectable human face (avatar/character/
    face-edit) — from its captured help text, or from the fact that it is an avatar.

    THE NAME COUNTS TOO, and leaving it out cost three attempts each on two models in the run
    of 20 August, both rejected with "We couldn't find a clear subject in your image. Please
    try another image with a more visible main object or person":

        Kling Video v1 - AI Avatar [Pro]
        Kling Video - AI Avatar v2 [Pro]

    Both were handed a picture from the general pool, which is scenery. Neither had help text
    captured saying it wants a face, so this returned False and the pool chooser sent them
    landscapes — while HeyGen Avatar 4, whose help text DOES say so, got portraits.

    THE ASYMMETRY WAS ALREADY WRITTEN DOWN, in the comment on _AVATAR_AUDIO_NAME_RE a few lines
    below: the speech-VIDEO rule "explicitly EXCLUDES 'avatar' because an avatar's IMAGE input
    needs a face, not a speech-video". The intent was stated and the image side never learned
    it — the audio side asked the name and the image side asked only the help text, so the two
    halves of one model disagreed about what the model is.

    Asking the same rule for both closes that. It is the same set of words the audio routing
    has relied on since 10 July (avatar / talking-head / lip-sync), so this widens nothing that
    was not already treated as an avatar elsewhere in the run.
    """
    if _FACE_MODELS is None:
        _build_field_intel_sets()
    if model_name in _FACE_MODELS:
        return True
    return bool(model_name and _AVATAR_AUDIO_NAME_RE.search(model_name))


# ASR / speech-recognition / transcription models take a HUMAN-VOICE audio clip
# as input (to transcribe). Unlike voice-clone models, their need isn't in the
# help text — but it IS obvious from the name ("ASR", "speech to text",
# "transcribe"…). Route them to the curated speech pool so they get a clip with
# actual speech instead of silent b-roll audio.
_ASR_NAME_RE = re.compile(r'\basr\b|speech.to.text|speech.recognition|transcri|dictation', re.I)


# Talking-avatar / lip-sync-from-audio models (AI Avatar, HeyGen Avatar, etc.)
# take a HUMAN-VOICE audio clip to drive lip movement — confirmed live
# 2026-07-10: "AI Avatar (multi)" kept "Create" disabled every attempt when
# its required "First Audio File" got a random general-pool clip (music/sfx/
# ambient — no guaranteed speech). Deliberately SEPARATE from _SPEECH_MODEL_RE
# (video) — that one explicitly EXCLUDES "avatar" because an avatar's IMAGE
# input needs a face, not a speech-video; but an avatar's AUDIO input is the
# opposite case — it specifically needs speech content to lip-sync to.
_AVATAR_AUDIO_NAME_RE = re.compile(r'avatar|talking.?head|lip.?sync', re.I)


def _model_needs_speech_audio(model_name: str) -> bool:
    """True if the model needs a spoken-voice audio clip — either a voice-clone/
    reference sample (from help text), an ASR/transcription input, or a
    talking-avatar/lip-sync-from-audio model (both from the name). Route to
    _LOCAL_AUDIO_SPEECH."""
    if _SPEECH_AUDIO_MODELS is None:
        _build_field_intel_sets()
    return (model_name in _SPEECH_AUDIO_MODELS
            or model_name in _NEEDS_SPEECH_MODELS      # LEARNED from a NO_SPEECH error
            or bool(_ASR_NAME_RE.search(model_name or ''))
            or bool(_AVATAR_AUDIO_NAME_RE.search(model_name or '')))


# ── INPUT-MEDIA DURATION requirements (from tooltips) ────────────────────────
# Many models state how long the UPLOADED video/audio must be — "duration must
# be less than 5s", "3-10s duration", "2-4 second reference audio". Our media
# pool can't satisfy the tight ones (all our videos are 5s, audio 12-24s), so we
# pick a fitting clip when one exists and otherwise TRIM one to fit with ffmpeg.
_MODEL_INPUT_MEDIA = None          # {model_name: {'video': (dmin,dmax), 'audio': (dmin,dmax)}}


_MEDIA_DUR_CACHE = None            # {filepath: seconds}


# a tooltip field that is an UPLOADED media file (not the output "Duration" knob)
_UPLOAD_FIELD_RE = re.compile(r'\b(?:video|audio|mask)\b.*\bfile\b|url of (?:the |a )?(?:source |input |driving |reference )?(?:video|audio)|(?:input|source|driving|reference) (?:video|audio)', re.I)


def _parse_media_duration(help_txt: str):
    """From an upload-field tooltip, extract the required (min,max) seconds for
    the uploaded clip, or None. Handles "3-10s", "3 to 10 seconds", "Duration:
    2-10s", "duration must be less than 5s", "up to 20 seconds"."""
    if not help_txt:
        return None
    t = help_txt.replace('–', '-').replace('—', '-')
    m = re.search(r'(\d+(?:\.\d+)?)\s*(?:-|to)\s*(\d+(?:\.\d+)?)\s*s(?:ec|econds?)?\b', t, re.I)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        return (min(lo, hi), max(lo, hi))
    # THE WORDS BETWEEN THE QUALIFIER AND THE NUMBER. This demanded the number immediately
    # after "maximum", and the site's own rejection reads "Audio duration exceeds the maximum
    # allowed. Maximum is 30 seconds." — two words in the way, so nothing was read, nothing was
    # learned, and attempts 2 and 3 sent the same over-long file. The same sentence parser
    # serves tooltips, schema descriptions and rejections, so widening it here fixes all three.
    m = re.search(r'(?:less than|under|up to|at most|no more than|max(?:imum)?|<)'
                  r'(?:\s+(?:is|of|are|allowed|permitted|duration|length))*\s*:?\s*'
                  r'(\d+(?:\.\d+)?)\s*s(?:ec|econds?)?\b', t, re.I)
    if m:
        return (None, float(m.group(1)))
    # THE CAP WRITTEN AFTER THE NUMBER, which is how a site says it at least as often:
    # "Must be 15 seconds or shorter." Every pattern above expects the qualifier FIRST, so
    # Sync Lipsync - React 1 — which states its 15-second cap on both its Video File and its
    # Audio File tooltips — had neither read, and the run of 2026-08-25 sent it a longer clip
    # and was told "Your audio is too long. Please keep it under 15 seconds for processing."
    # Everything below this (pick a clip in range, else ffmpeg-trim one) already worked; it
    # was simply never given the number.
    m = re.search(r'(\d+(?:\.\d+)?)\s*s(?:ec|econds?)?\b[^.]{0,24}?'
                  r'\b(?:or (?:shorter|less|under)|or below|maximum|max\b|at most)', t, re.I)
    if m:
        return (None, float(m.group(1)))
    # A FLOOR ON ITS OWN, which this could not read at all — it had a range pattern and two
    # ceiling patterns and nothing for "the clip must be at least this long".
    #
    # Three models publish exactly that and were sent something shorter every run:
    #   Minimax Music        reference_audio_url  "longer than 15 seconds"
    #   Minimax Voice Clone  audio_url            "at least 10 seconds"
    #   Sora v2 (Characters) video_url            "longer than 4 seconds"
    #
    # A minimum learned from a REJECTION was already handled (_learn_input_media_min), which is
    # why this went unnoticed: the app could be told by being refused, but not by reading. One
    # of these had learned 10.2s that way while its own description said longer than 15.
    m = re.search(r'\b(?:longer than|at least|minimum(?:\s+of)?|no less than|greater than|'
                  r'more than|over)\s*:?\s*(\d+(?:\.\d+)?)\s*s(?:ec|econds?)?\b', t, re.I)
    if m:
        return (float(m.group(1)), None)
    return None


_INPUT_FPS_LEARN_KEY = "input_video_fps"

# "Please ensure it is between 20 and 30 frames per second." A frame rate is a property of the
# uploaded clip exactly as its duration is, and the site states it the same way — so it is read
# the same way, learned the same way, and obeyed the same way.
_FPS_RANGE_RE = re.compile(
    r'between\s*(\d+(?:\.\d+)?)\s*and\s*(\d+(?:\.\d+)?)\s*(?:fps|frames?\s*per\s*second)', re.I)
_FPS_ONE_RE = re.compile(
    r'(?:at least|minimum(?:\s+of)?|no less than)\s*(\d+(?:\.\d+)?)\s*(?:fps|frames?\s*per\s*second)',
    re.I)
_FPS_CAP_RE = re.compile(
    r'(?:at most|max(?:imum)?(?:\s+of)?|no more than|under|below)\s*(\d+(?:\.\d+)?)'
    r'\s*(?:fps|frames?\s*per\s*second)', re.I)


def _parse_media_fps(text):
    """The (min, max) frame rate a sentence states for an uploaded clip, or None.

    Bria's keypoint eraser answers "The video's frame rate is outside the acceptable range.
    Please ensure it is between 20 and 30 frames per second." — a hard, checkable rule about
    the input, published only in the refusal. Nothing read it, so every retry sent another clip
    from the site's own library at whatever rate it happened to be.
    """
    t = str(text or '').replace('–', '-').replace('—', '-')
    m = _FPS_RANGE_RE.search(t)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        return (min(lo, hi), max(lo, hi))
    lo = _FPS_ONE_RE.search(t)
    hi = _FPS_CAP_RE.search(t)
    if lo or hi:
        return (float(lo.group(1)) if lo else None, float(hi.group(1)) if hi else None)
    return None


def _learn_input_media_fps(model_name, lo, hi):
    """Remember a frame-rate rule the site stated, so the next attempt can satisfy it."""
    try:
        _save_learned_constraint(model_name, _INPUT_FPS_LEARN_KEY, [lo, hi])
        print(f"    learned: {model_name} wants input video between {lo} and {hi} fps")
        return True
    except Exception:
        return False


def _input_fps_for(model_name):
    """(min, max) frame rate for this model's input video, or None if nothing has said."""
    got = (_load_learned_constraints().get(model_name) or {}).get(_INPUT_FPS_LEARN_KEY)
    if isinstance(got, (list, tuple)) and len(got) == 2:
        return (got[0], got[1])
    return None


def _fps_is_acceptable(fps, rule):
    """Does this clip's frame rate satisfy the rule? True when there is no rule to fail."""
    if not rule or fps is None:
        return True
    lo, hi = rule
    if lo is not None and fps < lo:
        return False
    if hi is not None and fps > hi:
        return False
    return True


def _merge_media_limit(store, model, media_type, dur):
    """Record a (min, max) for one model's uploaded media, keeping the TIGHTER of what is
    already there and what has just been read.

    A cap read from the page and a cap read from the schema are both real, and obeying the
    smaller obeys both. Written once here because it is now applied under several keys for the
    same limit — one site name can serve three of our catalogue rows.
    """
    cur = store.setdefault(model, {})
    old = cur.get(media_type)
    if not old:
        cur[media_type] = dur
        return
    lo = max([v for v in (old[0], dur[0]) if v is not None] or [None])
    hi = min([v for v in (old[1], dur[1]) if v is not None] or [None])
    cur[media_type] = (lo, hi)


def _build_input_media_constraints():
    global _MODEL_INPUT_MEDIA
    _MODEL_INPUT_MEDIA = {}
    try:
        # Same shared parse as above — see environment_config.read_catalog.
        data = _env_cfg.read_catalog(_env_cfg.models_file_path())
        for m in (data.get("models", []) if isinstance(data, dict) else data):
            name = m.get("name")
            if not name:
                continue
            for tip in (m.get("help_tooltips") or []):
                label = (tip.get("label") or "").strip().lower()
                help_txt = tip.get("help") or ""
                # only UPLOAD fields carry an input-clip duration requirement
                if not (_UPLOAD_FIELD_RE.search(label) or _UPLOAD_FIELD_RE.search(help_txt)):
                    continue
                mt = 'audio' if 'audio' in label or re.search(r'\baudio\b', help_txt[:40], re.I) else 'video'
                if 'video' in label:
                    mt = 'video'
                dur = _parse_media_duration(help_txt)
                if dur:
                    _MODEL_INPUT_MEDIA.setdefault(name, {})[mt] = dur
        # AND THE SAME SENTENCES WHERE THE SITE ALSO PUBLISHES THEM: the model's schema.
        # This read only the catalogue's captured tooltips, which are a scrape of the page
        # and go missing whenever a tooltip fails to open — while model_schemas.json carries
        # the identical wording for the identical field, straight from the site's own API.
        # Same parser, same store, two sources; a limit stated in either is now obeyed.
        # UNDER THE NAME THE CALLERS ASK WITH. Schemas are keyed by the name the SITE shows;
        # all three callers ask with RUN.model_name, our catalogue name with its [I2V]/[T2V]
        # suffix. So every limit read from a schema was filed under a key nobody looks up —
        # seven models' worth, among them both Mirage - Avatar X entries, whose missing cap the
        # comment in _input_duration_for below blames on the site publishing nothing. The site
        # published it. We filed it wrong. One site name can serve several of our rows (Wan
        # v2.6 is [I2I], [T2V] and [I2V]), so it goes to all of them.
        _rows_of = {}
        for _m in (data.get("models", []) if isinstance(data, dict) else data):
            _p = _m.get("platform_name") or _m.get("name")
            if _p and _m.get("name"):
                _rows_of.setdefault(_p, []).append(_m["name"])
        for name, schema in (_MODEL_SCHEMAS or {}).items():
            for key, spec in ((schema or {}).get("properties") or {}).items():
                if not isinstance(spec, dict):
                    continue
                k = key.lower()
                mt = 'audio' if 'audio' in k else ('video' if 'video' in k else None)
                if not mt:
                    continue
                dur = _parse_media_duration(spec.get("description") or "")
                if not dur:
                    continue
                # THE SITE'S NAME TOO, so a caller holding RUN.platform_name finds it as well.
                for _row in set((_rows_of.get(name) or []) + [name]):
                    _merge_media_limit(_MODEL_INPUT_MEDIA, _row, mt, dur)
    except Exception as _e:
        print(f"  input-media constraints: could not build ({_e})")
    if _MODEL_INPUT_MEDIA:
        print(f"  input-media duration limits: {len(_MODEL_INPUT_MEDIA)} model(s)")


def _input_duration_for(model_name: str, media_type: str):
    if _MODEL_INPUT_MEDIA is None:
        _build_input_media_constraints()
    rng = (_MODEL_INPUT_MEDIA or {}).get(model_name, {}).get(media_type)
    # A minimum the SITE told us, which beats anything a tooltip implied. Learned from a
    # rejection (see _learn_input_media_min) and persisted, so the very next attempt — and
    # every future run — builds a clip that can actually be accepted.
    learned = (_load_learned_constraints().get(model_name) or {}).get(
        _INPUT_MEDIA_LEARN_KEY.format(mt=media_type))
    # A MAXIMUM THE SITE TOLD US, read the same way and for the same reason. Mirage - Avatar X
    # (Reference) publishes no length limit anywhere — not in its schema, not in a tooltip — and
    # answers "Your video is too long. Please upload a video that is 20 seconds or less." Only
    # the minimum half of this was ever learned, so the cap went unrecorded and every attempt
    # sent another over-long clip.
    if isinstance(learned, dict) and learned.get('max') is not None:
        lo, hi = (rng if rng else (None, None))
        cap = float(learned['max'])
        hi = min(hi, cap) if hi is not None else cap
        rng = (lo, hi)
    if isinstance(learned, dict) and learned.get('min') is not None:
        lo, hi = (rng if rng else (None, None))
        lo = max(lo or 0.0, float(learned['min']))
        # DROP A MAXIMUM THAT THE LEARNED MINIMUM CONTRADICTS. A tooltip saying "up to 3s"
        # against a validation error demanding at least 3s cannot both be satisfied, and
        # returning (3.2, 3.0) would hand the picker an impossible window — every clip fails
        # the fits test, and the range reads as nonsense in the log. The site's own rejection
        # outranks a tooltip we parsed, so keep the minimum and say the maximum is unusable.
        if hi is not None and lo >= hi:
            print(f"  input-media: {model_name!r} advertises {media_type} up to {hi}s but the "
                  f"site rejects anything under {lo}s — SITE CONTRADICTION, ignoring the "
                  f"advertised maximum")
            hi = None
        return (lo, hi)
    return rng


# Where a learned input-clip duration is stored inside learned_constraints.json. A synthetic
# field name, deliberately not something a real form field could be called.
#
# The name says "min" and the record now holds BOTH bounds — _save_learned_constraint already
# merges {min, max} for every other field, so a learned maximum rides in the same record. The
# key is left as it was on purpose: renaming it would orphan every limit already learned on
# every installed copy, which is a real cost against a cosmetic gain.
_INPUT_MEDIA_LEARN_KEY = "/input_{mt}_min_seconds"


# Where a learned "this model wants the smallest file we have" flag is stored. Same file and
# same mechanism as the duration minimum above.
_PREFER_SMALL_KEY = "/prefer_smallest_{mt}"


def _learn_prefer_smallest(model_name: str, media_type: str):
    """Remember that this model rejected an upload for being too big.

    Not a number, because the site does not give one. LTX 2.3 [Quality] Water Simulation says
    'too long or too high resolution — try a shorter video, fewer frames, or a lower
    resolution (e.g., 480p)', which names three different dimensions of too-big and commits
    to none of them. What we CAN do is stop sending the largest thing in the pool.

    Persisted like every other limit paid for with a failed generation, so the retry that is
    about to happen benefits, and so tomorrow's run does not rediscover it by failing."""
    if not model_name or not media_type:
        return
    _save_learned_constraint(model_name, _PREFER_SMALL_KEY.format(mt=media_type),
                             {'prefer_smallest': True})
    print(f"  learned: {model_name!r} rejects large {media_type} uploads — will prefer the "
          f"smallest file in the pool from now on")


def _prefers_smallest(model_name: str, media_type: str) -> bool:
    """Has this model already told us its uploads are too big?"""
    try:
        rec = (_load_learned_constraints().get(model_name) or {}).get(
            _PREFER_SMALL_KEY.format(mt=media_type)) or {}
        return bool(rec.get('prefer_smallest'))
    except Exception:
        return False

# Where a learned pixel ceiling is stored — "no more than 1920x1920 pixels", in the site's own
# words. Same file and same mechanism as the two above.
_MAX_SIDE_KEY = "/image_max_side"


def _learn_image_max_side(model_name: str, side: int):
    """Remember the largest picture this model will take, when the site names the number.

    THE DIFFERENCE FROM 'prefer the smallest' above is that there IS a number here, and a number
    can be acted on. Luma Dream Machine - Ray 2 and Ray 2 (Flash) both failed the run of 20
    August with "The image you uploaded is too large. Please resize it to be no more than
    1920x1920 pixels and try again."

    Preferring the smallest file in the pool cannot cure that: three of the curated image pools
    are 2048x2048 throughout, so the smallest file is also too big and the retry sends another
    one. With the number recorded, a copy inside the limit is made instead — the pool is left
    exactly as it is.
    """
    if not model_name or not side:
        return
    try:
        side = int(side)
    except (TypeError, ValueError):
        return
    if not (16 <= side <= 16384):
        return
    _save_learned_constraint(model_name, _MAX_SIDE_KEY, {'max_side': side})
    print(f"  learned: {model_name!r} takes pictures no larger than {side}x{side} — a copy "
          f"inside that limit will be sent from now on, and the pool is untouched")


def _image_max_side(model_name: str):
    """The largest picture this model will take, or None if it has never said."""
    try:
        rec = (_load_learned_constraints().get(model_name) or {}).get(_MAX_SIDE_KEY) or {}
        side = int(rec.get('max_side') or 0)
        return side or None
    except (TypeError, ValueError):
        return None


def _learn_both_inputs_at_one_length(model_name: str, seconds: float,
                                     kinds=('audio', 'video')):
    """Both uploads have to be about the same length, so aim both at the same target.

    NEITHER A FLOOR NOR A CEILING BUT A WINDOW, which is why this cannot be spelled as a call
    to each of the two learners above: they exist to answer "at least N" and "at most N", and
    they add their margins in opposite directions, so handing both the same N would leave a
    window with the top below the bottom and nothing could ever fit it.

    A window is what the media layer already knows how to satisfy. _media_fitting_duration
    prefers a pool clip inside [min, max] and builds a trimmed one when nothing fits, aiming at
    the middle — so writing the same narrow window for the audio and for the video lands both
    within a few tenths of each other without either having to know about the other.

    Heygen v3 (Lipsync : Precision) is what this is for: "The audio and video you uploaded have
    different lengths. Please make sure they are similar in duration." Every cure this app had
    for a paired-file complaint was about pixels.
    """
    if not model_name or not seconds:
        return
    try:
        want = float(seconds)
    except (TypeError, ValueError):
        return
    lo, hi = max(0.5, round(want - 0.4, 1)), round(want + 0.4, 1)
    for mt in kinds:
        _save_learned_constraint(model_name, _INPUT_MEDIA_LEARN_KEY.format(mt=mt),
                                 {'min': lo, 'max': hi})


def _learn_input_media_min(model_name: str, media_type: str, seconds: float):
    """Remember that this model rejects an uploaded clip shorter than `seconds`.

    THE GAP THIS FILLS. The self-healing layer could already read "at least N seconds" out of a
    rejection, but every cure it knew was about GENERATED speech: type more words, or ask for
    fewer frames. When the audio is a FILE WE UPLOADED, neither applies — and nothing existed to
    say "pick a longer file". So the site stated the answer plainly, the layer matched the
    message, reached for two inapplicable cures, and the next attempt uploaded another clip of
    exactly the same rejected length.

    Persisted rather than kept in memory, because the fix has to outlive the process: the
    verification round is a separate program, and tomorrow's run should not have to rediscover
    this by failing again. Stored through the same learned-constraints file as every other limit
    the system has paid for with a failed generation.
    """
    if not model_name or not media_type or not seconds:
        return
    try:
        want = round(float(seconds) + 0.2, 1)      # margin, as everywhere else here
    except (TypeError, ValueError):
        return
    _save_learned_constraint(model_name, _INPUT_MEDIA_LEARN_KEY.format(mt=media_type),
                             {'min': want})
    # And take effect immediately, for the retry that is about to happen.
    global _MODEL_INPUT_MEDIA
    if _MODEL_INPUT_MEDIA is None:
        _build_input_media_constraints()
    cur = (_MODEL_INPUT_MEDIA or {}).setdefault(model_name, {})
    lo, hi = cur.get(media_type, (None, None))
    cur[media_type] = (max(lo or 0.0, want), hi)
    print(f"  self-heal: learned that {model_name!r} needs {media_type} of at least "
          f"{want}s — recorded, and the next attempt will build one that long")


def _learn_input_media_max(model_name: str, media_type: str, seconds: float):
    """Remember that this model rejects an uploaded clip LONGER than `seconds`.

    THE MIRROR OF _learn_input_media_min, and the half that was missing. Everything the app
    knows about clip length came from a tooltip or a schema description, plus a learned minimum
    from a rejection — so a model that states its cap ONLY when refusing had no way to teach it.
    Mirage - Avatar X (Reference) is exactly that model: nothing in its schema or tooltips
    mentions a duration at all, and the site answers "Your video is too long. Please upload a
    video that is 20 seconds or less." The healer read that sentence, found no 'at least',
    and fell through to the two cures for a clip that is too SHORT.

    The margin goes the other way here — a 20-second cap means send something under twenty, not
    over it — which is the one thing that cannot be shared with the minimum's helper.
    """
    if not model_name or not media_type or not seconds:
        return
    try:
        want = max(round(float(seconds) - 0.2, 1), 0.1)
    except (TypeError, ValueError):
        return
    _save_learned_constraint(model_name, _INPUT_MEDIA_LEARN_KEY.format(mt=media_type),
                             {'max': want})
    # And take effect immediately, for the retry that is about to happen.
    global _MODEL_INPUT_MEDIA
    if _MODEL_INPUT_MEDIA is None:
        _build_input_media_constraints()
    cur = (_MODEL_INPUT_MEDIA or {}).setdefault(model_name, {})
    lo, hi = cur.get(media_type, (None, None))
    cur[media_type] = (lo, min(hi, want) if hi is not None else want)
    print(f"  self-heal: learned that {model_name!r} takes {media_type} of at most "
          f"{want}s — recorded, and the next attempt will send one that short")


_MEDIA_DUR_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                "media_durations.json")


def _media_key(filepath):
    """The cache key: the path relative to this project, with forward slashes.

    THE CACHE NEVER ONCE HIT, and this is why. The shipped file is keyed on paths like
    `media_upload/videos/1.mp4`, and every caller passes an ABSOLUTE path, because the pool
    folders are built with an absolute root. Fifty-six entries, none of them reachable — so
    every single media pick paid for an ffprobe subprocess that the cache existed to avoid.

    Relative and slash-normalised, so the key is the same whichever machine it is on and
    whichever separator built it. That also makes the shipped file portable, which it was
    already written as if it were.
    """
    if not _os.path.isabs(filepath):
        # Already relative — from the shipped file, or a caller that never used a full path.
        # relpath() would resolve it against the CURRENT directory, which is not necessarily
        # this one, so leave it alone and only normalise the separator.
        return filepath.replace("\\", "/")
    try:
        rel = _os.path.relpath(filepath, _os.path.dirname(_os.path.abspath(__file__)))
    except ValueError:
        rel = filepath              # a different drive; nothing sensible to relativise against
    return rel.replace("\\", "/")


def _media_duration(filepath: str):
    """Duration of a media file in seconds (ffprobe), cached to media_durations.json."""
    global _MEDIA_DUR_CACHE
    if _MEDIA_DUR_CACHE is None:
        loaded, _safe = _env_cfg.read_json(_MEDIA_DUR_FILE, {}, label="media_durations.json")
        # Both spellings accepted on the way in. The file has always been written with relative
        # keys; anything absolute in there came from a run before this was fixed.
        _MEDIA_DUR_CACHE = {_media_key(k): v for k, v in (loaded or {}).items()}

    key = _media_key(filepath)
    if _MEDIA_DUR_CACHE.get(key) is not None:
        return _MEDIA_DUR_CACHE[key]
    try:
        # CREATE_NO_WINDOW, because this is a console program and the app is a windowed one.
        # Without it every probe flashes a black console over whatever the user is doing —
        # and it runs once per media pick.
        _flags = 0x08000000 if _os.name == "nt" else 0
        out = subprocess.run([_tools.find_tool('ffprobe') or 'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                       '-of', 'default=noprint_wrappers=1:nokey=1', filepath],
                      capture_output=True, text=True, timeout=20, creationflags=_flags)
        dur = float(out.stdout.strip())
    except Exception:
        dur = None
    _MEDIA_DUR_CACHE[key] = dur
    if dur is not None:
        _save_media_durations()
    return dur


def _save_media_durations():
    """Keep what was just measured, so the next run does not measure it again.

    THE OTHER HALF OF THE SAME BUG. The cache was in memory only — nothing ever wrote it back —
    so even once the keys matched, a duration learned on one run was thrown away at the end of
    it. The shipped file covers the pools as they were built; anything added since was re-probed
    for ever.

    MERGED, NEVER REPLACED. This file ships beside the upload pools and is load-bearing, so a
    write that dropped what it did not know about would quietly shrink it every run.
    """
    try:
        on_disk, safe = _env_cfg.read_json(_MEDIA_DUR_FILE, {}, label="media_durations.json")
        if not safe:
            return                  # unreadable: never write our partial view over it
        merged = {_media_key(k): v for k, v in (on_disk or {}).items()}
        merged.update({k: v for k, v in (_MEDIA_DUR_CACHE or {}).items() if v is not None})
        if merged != on_disk:
            _env_cfg.write_machine_json(_MEDIA_DUR_FILE, merged)
    except Exception:
        pass                        # a duration cache that can fail a run is worse than none


# ── Credit-cost tracking (foundation for the credits-awareness feature) ──────
# Persistent per-model cost cache so a PRE-run estimate can sum each queued
# model's last-known cost. Populated live during runs: the "CREDITS REQUIRED"
# form label (estimate, read right before Create) and the billed `cost` from
# the account queue (actual, read by the watcher on success). Survives across
# runs, so estimates are accurate after a model has been run once.
#
# ENVIRONMENT-SCOPED (fixed 2026-07-10): Dev/Beta-Prod/Production can be
# separate accounts with independent credit pools and different per-model
# prices — resolved once at module load via _env_cfg.costs_file_path(),
# exactly mirroring HINTS_FILE above, so costs from one environment can never
# be conflated with another's.
COSTS_FILE = _env_cfg.costs_file_path()


_MODEL_COSTS = None
# False once a load found the file present-but-unreadable: the cache is then an empty
# DEFAULT rather than the file's contents, and saving it would destroy what is on disk.
_MODEL_COSTS_SAFE = True


def load_model_costs():
    global _MODEL_COSTS, _MODEL_COSTS_SAFE
    if _MODEL_COSTS is not None:
        return _MODEL_COSTS
    # Same trap as learned constraints, and this one was fully silent — a bare `except` with no
    # message at all. One bad read cached {}, and the next recorded cost atomically wrote that
    # over every measured per-model credit cost in the file. See read_json.
    _MODEL_COSTS, _MODEL_COSTS_SAFE = _env_cfg.read_json(
        COSTS_FILE, {}, label=_os.path.basename(COSTS_FILE))
    if not isinstance(_MODEL_COSTS, dict):
        _MODEL_COSTS, _MODEL_COSTS_SAFE = {}, False
    return _MODEL_COSTS


def _save_model_costs():
    # REFUSES when the load could not read the file. Writing the empty default we fell back to
    # would replace every measured per-model cost with nothing — atomically and durably.
    if not _MODEL_COSTS_SAFE:
        print("  model costs: NOT saving — the file on disk could not be read, and writing "
              "what is in memory would overwrite it with an empty default.")
        return
    try:
        # Through the shared helper: fsync and a lock retry, rather than a hand-rolled
        # tmp+replace with a fixed temp name and no retry. COMPACT (B33, 2026-09-10): this file
        # is written about 2,300 times a run - the estimate before every press and the duration
        # after every confirmation - and only code reads it; at indent=2 each write serialised
        # and fsynced 686 KB in 12.7 ms, compact is 447 KB in 2.8 ms (measured on the installed
        # file, 1,259 models).
        _env_cfg.write_machine_json(COSTS_FILE, _MODEL_COSTS or {})
    except Exception as _e:
        print(f"  model costs: save failed ({_e}) — this measurement is lost, the file is not.")


# Units that follow a number but are NOT a field-value limit we set (file-size
# caps, pixel dimensions, timeouts) — excluded so "Max size 8MB" / "128-5000px"
# don't get mistaken for a slider/number-input range.
_CONSTRAINT_UNIT_SKIP_RE = re.compile(r'^\s*(mb|gb|kb|px|ms|fps|hz|khz|%)', re.I)


# WHICH FIELD A REFUSAL IS ABOUT — one matcher, because two of them disagreed.
#
# The healer had its own list and it required either the literal word "field", or DOUBLE
# quotes, or the verb "must/should/has to/needs to be". The site's house style for a value
# complaint is none of those:
#
#     The 'Influence' value for your structure is too high. Please reduce it to 1 or less.
#     The 'Guidance Scale' value is too high. Please choose a number between 1 and 5.
#     The sync mode you entered isn't valid. Please choose from: 'cut_off', 'loop', …
#     The image reference name is too long. Please shorten it to 30 characters or less.
#
# Measured over the fifteen rule-stating refusals in the run of 2026-08-25: the old list
# named the field in NONE of them, so every limit the site spelled out was parsed, found to
# have no field to attach to, and dropped. These four shapes name it in eleven.
_FIELD_NAMED_RES = [
    # A) the site names it outright: Validation failed for field "Video Size"
    re.compile(r'field\s+["“‘\']([^"”’\'.,!?]{2,60})["”’\']', re.I),
    # B) The sync mode you entered / The aspect ratio you provided / The image size you chose.
    #    BEFORE the quoted-name patterns on purpose: these sentences usually quote the VALUE
    #    they wanted ("Please use 'auto' or a W:H format"), and a quote-first order returns
    #    the value as though it were the field's name.
    #    "you've chosen" has no space after "you", which an earlier version required — so
    #    Clarity Ai's "The scale factor you've chosen is too large" named no field at all.
    re.compile(r'\bThe\s+([A-Za-z][\w ]{1,40}?)\s+you(?:[\'’]ve|\s+have)?\s*'
               r'(?:entered|provided|chose|chosen|selected|supplied|requested|gave)\b', re.I),
    # C) The bitrate is invalid / The image reference name is too long
    re.compile(r'\bThe\s+([A-Za-z][\w ]{1,40}?)\s+'
               r'(?:is|was|are|must|should|has to|needs? to)\b', re.I),
    # C2) the possessive form the site also uses: "The video's frame rate is outside…"
    re.compile(r'\bThe\s+\w+[’\']s\s+([A-Za-z][\w ]{1,40}?)\s+(?:is|was|are)\b', re.I),
    # D) 'Influence' value / "Guidance Scale" setting — the trailing noun is REQUIRED. Without
    #    it this matches any quoted string in any sentence, which is how "We're experiencing a
    #    technical issue and couldn't…" was reported as a field name.
    re.compile(r'["“‘\']([A-Za-z][\w .:/-]{1,48}?)["”’\']\s+'
               r'(?:value|setting|option|field|parameter)\b', re.I),
    re.compile(r'["“]([^"”.,!?]{2,60})["”]\s+(?:must|should|has to|needs?)', re.I),
    re.compile(r'\b([A-Za-z][\w ]{1,48}?)\s+must\s+be\b', re.I),
    re.compile(r'\b([A-Za-z][\w ]{1,48}?)\s+(?:should|has to|needs? to)\s+be\b', re.I),
    # E) THE NOUN THAT FOLLOWS THE NUMBER — "up to 8 frames", "a maximum of 4 images".
    #
    # This shape names its field and its limit in the same breath and matched none of the
    # patterns above, because none of them is about a quantity. The number was being parsed
    # perfectly well the whole time; the field it belonged to was not, so nothing could be
    # recorded and nothing could be clamped. Three models in one run of fifteen, each
    # failing all three attempts on a sentence that states the answer plainly:
    #
    #     "You can only generate up to 8 frames at a time."        Rife
    #     "You can only request up to 4 frames at a time."         Rife [V2V]
    #     "You can upload a maximum of 4 images."                  Rife [V2V]
    #
    # LAST in the list, because every pattern above reads a sentence ABOUT a named field and
    # this one infers the name from a phrase — the weaker evidence goes at the back.
    re.compile(r'(?:up to|maximum of|at most|no more than|only)\s+\d+\s+'
               r'([A-Za-z][A-Za-z ]{2,28}?)\s*(?:\b(?:at|per|in|for|and|to|when|from)\b|[.,;]|$)',
               re.I),
]

# Words that are never a field name, however the sentence is shaped. Without these the
# third pattern happily reports "file" from "The file you provided" and the learner would
# write a numeric limit against a field that does not exist.
_NOT_A_FIELD_NAME = {
    'file', 'files', 'image', 'video', 'audio', 'request', 'generation', 'model', 'content',
    'url', 'link', 'format', 'feature', 'site', 'server', 'account', 'plan', 'prompt',
}

# A UNIT IS NOT A FIELD. The quantity pattern reads the noun after a number, and in
# "Please use a video no more than 10 seconds long" that noun is the UNIT of a duration —
# which would be written down as a field called 'seconds long' and clamped forever after.
# Durations have their own parser; this keeps the quantity pattern out of its way. 'frames'
# is deliberately absent: for Rife it is a real field with a real limit.
_UNIT_WORDS = {
    'second', 'seconds', 'minute', 'minutes', 'hour', 'hours', 'ms', 'millisecond',
    'milliseconds', 'pixel', 'pixels', 'px', 'byte', 'bytes', 'kb', 'mb', 'gb',
    'character', 'characters', 'word', 'words', 'megabyte', 'megabytes',
}


def field_the_message_names(error_text):
    """The field a refusal is about, as the site wrote it, or None.

    Deliberately conservative: a name it cannot vouch for is worse than no name, because
    the caller persists a limit against it and every later run obeys that limit.
    """
    if not error_text:
        return None
    for rx in _FIELD_NAMED_RES:
        m = rx.search(error_text)
        if not m:
            continue
        name = (m.group(1) or '').strip(" '\"‘’“”.:,")
        if not name or len(name) > 48:
            continue
        if name.strip().lower() in _NOT_A_FIELD_NAME:
            continue
        # A NAME THAT STARTS WITH A UNIT is a measurement, not a field — see _UNIT_WORDS.
        # "10 seconds long" would otherwise be recorded as a field called 'seconds long'.
        if re.split(r'\W+', name.strip().lower())[0] in _UNIT_WORDS:
            continue
        if not re.search(r'[A-Za-z]', name):
            continue
        return name
    return None


def _parse_constraints_from_text(text: str):
    """Extract a {'min': float|None, 'max': float|None} numeric range from free
    text (a help tooltip or a server error). Returns None if nothing found.

    Conservative on purpose: only high-precision phrasings are matched, and a
    number immediately followed by a file-size / pixel / time unit is ignored
    (those aren't the plain scalar field values this layer clamps)."""
    if not text:
        return None
    t = text.replace('–', '-').replace('—', '-')  # en/em dash → hyphen
    # Comma-grouped numbers ("between 20,000 and 2,000,000" — Hyper3d Rodin's
    # real mesh-quality error, confirmed live 2026-07-13) never matched any
    # pattern below (they all expect plain digits), so the constraint was
    # silently never learned and the model kept failing with the same error
    # every run. Strip grouping commas up front; a comma directly between
    # digits with exactly 3 digits following is always a thousands separator
    # in these messages, never a list separator.
    t = re.sub(r'(?<=\d),(?=\d{3}\b)', '', t)
    lo = hi = None

    def _num(s):
        try:
            return float(s)
        except (TypeError, ValueError):
            return None

    def _unit_ok(after: str):
        # after = the slice right after the matched number; reject if it starts
        # with a skipped unit (8MB, 5000px, 30s-timeout handled elsewhere).
        return not _CONSTRAINT_UNIT_SKIP_RE.match(after)

    # 1) "between A and B"  OR  "between A to B"  (the site writes both — the
    #    "to" form ("Must be between 81 to 241 (inclusive)", "between 5 to 30")
    #    was previously MISSED, so frame/fps/etc. ranges never got clamped and
    #    only the reactive self-heal caught them. Anchored by "between", so safe.)
    m = re.search(r'between\s+(-?\d+(?:\.\d+)?)\s+(?:and|to)\s+(-?\d+(?:\.\d+)?)', t, re.I)
    if m and _unit_ok(t[m.end():]):
        lo, hi = _num(m.group(1)), _num(m.group(2))
        if lo is not None and hi is not None:
            return {'min': min(lo, hi), 'max': max(lo, hi)}

    # 1b) "ranging from A to B" / "range of A to B" / "from A to B" — anchored by
    #     an explicit range word so a stray "from 3 to 5 minutes" style value is
    #     still gated by _unit_ok below.
    m = re.search(r'(?:ranging\s+from|ranges?\s+(?:from|of)|from)\s+(-?\d+(?:\.\d+)?)\s+to\s+(-?\d+(?:\.\d+)?)', t, re.I)
    if m and _unit_ok(t[m.end():]):
        lo, hi = _num(m.group(1)), _num(m.group(2))
        if lo is not None and hi is not None:
            return {'min': min(lo, hi), 'max': max(lo, hi)}

    # 1c) scale-description phrasing: "1 being the most strict and 6 being the
    #     most permissive" (Safety Tolerance) → the two numbers ARE the range.
    m = re.search(r'(-?\d+(?:\.\d+)?)\s+being\b[^.]*?\band\s+(-?\d+(?:\.\d+)?)\s+being\b', t, re.I)
    if m:
        lo, hi = _num(m.group(1)), _num(m.group(2))
        if lo is not None and hi is not None:
            return {'min': min(lo, hi), 'max': max(lo, hi)}

    # 2) parenthetical range "(0-1)" / "(0 - 100)"
    m = re.search(r'\(\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*\)', t)
    if m:
        lo, hi = _num(m.group(1)), _num(m.group(2))
        if lo is not None and hi is not None:
            return {'min': min(lo, hi), 'max': max(lo, hi)}

    # 3) "N or less / fewer / shorter / lower" → max ; "or more/greater/longer/higher" → min
    m = re.search(r'(-?\d+(?:\.\d+)?)\s*(?:or\s+)?(less|fewer|shorter|lower|below)', t, re.I)
    if m and _unit_ok(t[m.end(1):]):
        hi = _num(m.group(1))
    m = re.search(r'(-?\d+(?:\.\d+)?)\s*(?:or\s+)?(more|greater|longer|higher|above)', t, re.I)
    if m and _unit_ok(t[m.end(1):]):
        lo = _num(m.group(1))

    # 4) explicit max phrasings
    if hi is None:
        # "under N" and "below N" belong here and were missing: the sibling parser twenty
        # lines up (_parse_media_duration) has known "under" since it was written, while
        # this one — the general numeric reader — did not, so "keep the output under 2048
        # pixels" (Chrono Edit LoRA Upscaler) and "keep it under 15 seconds" both parsed to
        # nothing on 2026-08-25. Same word, same meaning, two parsers, one of them deaf.
        m = re.search(r'(?:at most|no more than|not exceed|cannot exceed|maximum(?:\s+of)?|max(?:\.|imum)?|up to|under|below|less than|fewer than|<=|<|≤)\s*(-?\d+(?:\.\d+)?)', t, re.I)
        if m and _unit_ok(t[m.end():]):
            hi = _num(m.group(1))

    # 5) explicit min phrasings
    if lo is None:
        m = re.search(r'(?:at least|no less than|not less than|minimum(?:\s+of)?|min(?:\.|imum)?|>=|≥)\s*(-?\d+(?:\.\d+)?)', t, re.I)
        if m and _unit_ok(t[m.end():]):
            lo = _num(m.group(1))

    if lo is None and hi is None:
        return None
    return {'min': lo, 'max': hi}


def names_a_file_or_a_location(label):
    """Does this field label name a file, a link or a path — something that has no list of
    choices and can never take a phrase?

    ONE COPY, because the second writer did not have it. remember_accepted_options refused
    to LEARN a value for such a field, and the Claude-judged heal went on WRITING one: on
    2026-09-28 it typed the words "a video file (.mp4)" into XAI - Grok Imagine (Edit)
    [V2V]'s video URL box and the site answered "Failed to construct 'URL': Invalid URL".
    A URL box takes a link and a slot takes a file; neither takes a description of one.

    NARROW, AND NOT VIA _FILE_FIELD_LABEL: that regex exists to spot a file SLOT and counts
    "voice" among its words, so borrowing it here refused Voice — a genuine list of voice
    names, and exactly the kind of field the accepted-options store is for."""
    return bool(re.search(r'\b(url|uri|link|href|path|file|weight\s*name)\b',
                          str(label or ''), re.I))


def remember_accepted_options(model_name, field_label, options):
    """Record the choices a model's own rejection said it WILL accept.

    WHY THIS IS WORTH KEEPING. Ideogram v3 (Transparent) publishes a Rendering Speed enum of
    ['FLASH', 'TURBO', 'BALANCED', 'QUALITY'] in its inputSchema, and its server answers:

        "The rendering speed setting you chose is not valid. Please select one of the
         following options: 'TURBO', 'BALANCED', or 'QUALITY'."

    FLASH is advertised and refused. Nothing on our side can know that in advance — the schema
    is the only description of the field there is, and it is wrong. So the healer picks a valid
    value, the retry succeeds, and one of that model's three attempts is spent learning
    something the site had already said in full.

    Stored beside the numeric limits, in the same file and the same shape, so it survives a
    restart and applies on the FIRST attempt next time.
    """
    if not model_name or not field_label or not options:
        return False
    # A PATH IS NOT AN ENUM, so it has no "accepted options" to learn.
    #
    # This store answers "which of a field's listed choices does the server take", and pinning
    # a reference field to one string freezes it forever. Minimax H3 (Reference : LoRA) had
    # this in learned_constraints.json after 23 failures:
    #
    #     "path": {"accepts": ["fal/MiniMax-H3-Realism-Pe"]}     ← cut off mid-word
    #     "file": {"accepts": ["its"]}
    #
    # Neither is a value anyone chose. They are fragments of what the SITE quoted back while
    # refusing us — it clips at 60 characters ("The LoRA named 'Add rain falling across the
    # entire scene, puddles forming on' could not be loaded") — and a value quoted inside a
    # refusal is the value being REJECTED. Learned as accepted, then replayed into the box on
    # every later run, so the model refused itself in a loop for 23 attempts.
    #
    # Refused at the single chokepoint every caller goes through, rather than at whichever
    # heal happened to be the source: there are five callers and any of them can be handed a
    # quoted fragment.
    # The rule itself lives in names_a_file_or_a_location, shared with the heal that writes.
    if names_a_file_or_a_location(field_label):
        print(f"    not learning an 'accepted value' for {field_label!r} — it names a file or "
              f"a location, which has no list of choices to learn from")
        return False
    # AN EXAMPLE IS NOT A VALUE, and learning one poisons the model permanently.
    #
    # Recraft v4 (Style) failed twelve times in a row, through three separate fixes, because of
    # what was sitting in learned_constraints.json:
    #
    #     "Recraft v4 (Style)": {"style": {"accepts": ["123e4567-e89b-12d3-a456-426614174000"]}}
    #
    # That UUID is the site's own illustration of the FORMAT — "(e.g., 123e4567-...)" — captured
    # from a rejection and stored as though it were a style the account owns. Every later attempt
    # then confidently filled it in and was refused, and because the lesson is written to disk it
    # survived every restart and every fix aimed at the filling code. The learner was working
    # exactly as designed; what it learned was a fiction.
    #
    # A field naming something that must ALREADY EXIST can have no learnable value: whatever the
    # site prints in its error is an example by definition, because the real answer is specific
    # to the account. So nothing is remembered for those fields, by any caller — the guard is
    # here rather than in the four healers that call this, because a fifth will be added.
    try:
        for _f in fields_that_must_reference_something_real(model_name):
            if _re_norm(the_label_the_site_shows_for(model_name, _f)) == _re_norm(field_label):
                print(f"  not remembering a value for '{field_label}' — it names something that "
                      f"must already exist, so anything the error printed is only an example")
                return False
    except Exception:
        pass
    # FILED UNDER A NAME THE FORM ACTUALLY USES, or the lesson is unreachable.
    #
    # A refusal calls the field whatever the sentence needed. One run of Hi3D produced four
    # separate entries — 'image size', 'resolution', 'image' and 'following resolutions' — for
    # one control the page heads "Resolution". Only one of those can ever match anything, so the
    # rest are dead weight at best, and at worst one of them collides with a different control on
    # some other model and narrows a field the site never complained about.
    #
    # The values name the field even when the words do not: a list the site says is acceptable is
    # a subset of that field's published options, and no other field's. So where the wording is
    # unrecognisable, the smallest enum that CONTAINS what the site listed identifies the control,
    # and the lesson is stored under the heading the page really shows.
    field_label = _the_label_this_model_really_uses(model_name, field_label, options) or field_label
    _save_learned_constraint(model_name, field_label, {"accepts": list(options)})
    return True


def _the_label_this_model_really_uses(model_name, field_label, options):
    """The heading this model actually shows for the field a message meant — or None.

    Tried in order: the name is already one of the model's labels; failing that, the values the
    message listed are a subset of exactly one field's published options. See the note in
    remember_accepted_options for why filing it correctly matters.
    """
    try:
        props = (schema_for(model_name) or {}).get('properties') or {}
        if not isinstance(props, dict):
            return None
        want = _re_norm(field_label or "")
        for field in props:
            shown = the_label_the_site_shows_for(model_name, field)
            if shown and _re_norm(shown) == want:
                return shown
        # THE SITE'S PHRASE IS THE CONTROL'S NAME PLUS A WORD OR TWO, far more often than it is
        # the control's name exactly. ESRGAN's slider is headed "Tile" and the refusal says "the
        # tile size you entered"; Deep Filter Net 3's is "Bitrate" against "the audio bitrate you
        # entered". Both lessons were filed verbatim — "tile size", "quality" — under headings no
        # control on those forms has, so nothing could ever read them back, and both models spent
        # all three attempts resending the value the site had already explained.
        #
        # Word SUBSET rather than substring: every word of the control's heading must appear in
        # what the site said. "Bitrate" is inside "audio bitrate"; "Audio Format" and "Audio File"
        # are not, though they share a word — which is exactly the confusion a substring match
        # would make. Most words matched wins, so a longer heading beats a shorter one.
        said = set(re.findall(r"[a-z0-9]+", (field_label or "").lower()))
        if said:
            hits = []
            for field in props:
                shown = the_label_the_site_shows_for(model_name, field)
                words = set(re.findall(r"[a-z0-9]+", (shown or "").lower()))
                if words and words <= said:
                    hits.append((len(words), shown))
            # A TIE REFUSES. Two headings matching the same number of the site's words is not a
            # near miss to be broken by ordering — it is the sentence not saying which control it
            # meant, and filing a limit against the wrong slider is worse than filing it where
            # nothing reads it. Only an outright winner is used.
            if hits:
                hits.sort(reverse=True)
                if len(hits) == 1 or hits[0][0] > hits[1][0]:
                    return hits[0][1]
        listed = {str(v).strip().lower() for v in (options or []) if str(v).strip()}
        if not listed:
            return None
        best = None
        for field, spec in props.items():
            published = {str(v).strip().lower()
                         for v in the_enum_a_field_publishes(spec) if v is not None}
            if published and listed <= published:
                if best is None or len(published) < best[1]:
                    best = (field, len(published))
        if best:
            return the_label_the_site_shows_for(model_name, best[0]) or None
    except Exception:
        pass
    return None


_FORBIDS_BOTH = re.compile(
    # "specify" was missing and it is the verb the site actually uses most: Ideogram v3
    # (Layerize Text) is refused "Cannot specify both font_file_h1_url and font_name_h1." —
    # both schema keys, named outright, on a model that failed every attempt of four runs.
    # "set" and "pass" are here for the same reason before they cost a fifth.
    r"(?:cannot|can(?:'|no)?t|must not)\s+"
    r"(?:provide|send|use|combine|have|include|accept|specify|set|pass)\s+"
    r"both\s+[`'\"]?([a-z][a-z0-9_ ]{2,40}?)[`'\"]?\s+(?:and|or)\s+[`'\"]?([a-z][a-z0-9_ ]{2,40}?)"
    r"[`'\"]?(?:\s*[.,;]|\s+together|\s*$)", re.I)


_CANNOT_COMBINE = ("can't be used together", 'cannot be used together', 'not both together',
                   'at the same time', 'but not both', 'only one of', 'use only one',
                   'are mutually exclusive', 'only entering information in',
                   # "You can't use both image and audio references in the same request.
                   # Please choose either images or audio." — Bytedance - Seed Audio v1.0,
                   # 2026-09-11. The site had reworded the refusal it gave on 3 September
                   # ("not both together") and the healer stopped recognising it.
                   "can't use both", 'cannot use both', "can't be combined",
                   'cannot be combined', 'choose either')


def _heal_says_cannot_combine(text):
    """Is this refusal about two things that cannot be sent together?

    Kept here rather than imported from the healing vocabulary because this module sits BELOW
    oa_learning in the graph — the same reason oa_masks copies its ffmpeg lookup. Two short
    lists that must agree is a smell; one that would be a cycle is worse.
    """
    t = (text or '').lower()
    return any(p in t for p in _CANNOT_COMBINE)


def the_pair_a_refusal_forbids(error_text, model_name):
    """(field_a, field_b) the site says cannot both be sent — or None.

    THE SCHEMA DOES NOT ALWAYS PUBLISH THE RULE. fields_that_cannot_be_combined reads it out of
    the field descriptions, which works for the models that document it and returns nothing for
    the ones that do not. Wan v2.7 [I2V] is the second kind, and its server states the rule in
    full when it refuses:

        "Cannot provide both image_url and video_url. Use image_url for first-frame-to-video,
         or video_url for video continuation."

    Both names are the schema's own keys, so there is nothing to infer — only to read.
    """
    m = _FORBIDS_BOTH.search(error_text or '')
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not m:
        # THE SITE OFTEN NAMES THE KINDS, NOT THE FIELDS — see _the_pair_two_kinds_name.
        return _the_pair_two_kinds_name(error_text, model_name, props)
    a = _the_field_this_names(m.group(1), props)
    b = _the_field_this_names(m.group(2), props)
    if a and b and a != b:
        return (a, b)
    # THE SCHEMA WE HOLD IS NOT ALWAYS THE FORM BEING FILLED. Wan v2.7 [I2V] is refused
    # "Cannot provide both image_url and video_url", and the schema stored for Wan v2.7 is the
    # text-to-video variant: nine fields, not one of them a media URL. So neither name resolves
    # and the pair is lost, on the one model whose rejection states the rule in full.
    #
    # A NAME THE SITE WRITES AS A SCHEMA KEY IS TAKEN AT FACE VALUE. The pass that acts on this
    # finds its control by LABEL, so an identifier naming nothing on the page costs a no-op
    # rather than a wrong repair — which is the only reason this is safe to accept unverified.
    # Prose is still refused: it has to look like a key, not like a sentence.
    _key = re.compile(r'^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$')
    ra, rb = m.group(1).strip().lower(), m.group(2).strip().lower()
    if _key.match(ra) and _key.match(rb) and ra != rb:
        return (a or ra, b or rb)
    # THE NAMES WERE KINDS, NOT KEYS. "You can't use both image and audio references in the
    # same request" has the both-X-and-Y shape, so it arrives here instead of in the branch
    # above — and "audio references in the same request" is no field. Read the kinds before
    # giving up: this is the wording Bytedance - Seed Audio v1.0 switched to on 2026-09-11,
    # and the pair the heal had cleared on 3 September went unrepaired for want of it.
    return _the_pair_two_kinds_name(error_text, model_name, props)


def _the_pair_two_kinds_name(error_text, model_name, props):
    """('image_url', 'audio_urls') when a refusal names two KINDS of media and the schema says
    which field takes each — or None.

    The site often names kinds, not fields:

        "you've tried to combine image and audio references, but they can't be used together."
        "I can only process either an image or audio at a time, not both together."
        "You can't use both image and audio references in the same request."   (2026-09-11)

    Bytedance - Seed Audio v1.0, every attempt of every run until read this way. There is
    nothing to infer — the schema says which field takes an image and which takes audio, so
    two kinds resolve to two fields as surely as two names do. Asked from BOTH exits of
    the_pair_a_refusal_forbids, because the second wording above also matches the named-pair
    shape and used to be lost there."""
    kinds = [k for k in ('image', 'video', 'audio')
             if re.search(r'\b%ss?\b' % k, (error_text or '').lower())]
    if len(kinds) != 2 or not _heal_says_cannot_combine(error_text):
        return None
    byk = {}
    for _f in props:
        _k = the_kind_of_media_a_field_takes(model_name, _f)
        if _k in kinds:
            byk.setdefault(_k, _f)
    return (byk[kinds[0]], byk[kinds[1]]) if len(byk) == 2 else None


def remember_fields_that_conflict(model_name, keep, clear):
    """Persist a pair the site says cannot both be filled, so the NEXT run never sends both.

    Stored the same way and read by the same function as the published rules, so the pre-Create
    pass that already empties one side of a conflicting pair picks this up with no other change.
    """
    if not model_name or not keep or not clear or keep == clear:
        return False
    try:
        cur = list(((_load_learned_constraints().get(model_name) or {}).get(str(keep).lower())
                    or {}).get('conflicts_with') or [])
        if str(clear) in cur:
            return False
        cur.append(str(clear))
        # BOTH NAMES, for the reason _name_variants exists: a rejection is recorded against the
        # CATALOGUE name ("Wan v2.7 [I2V]") and the pre-Create pass looks the model up by its
        # PLATFORM name ("Wan v2.7"). Filed under one and read by the other, the lesson is
        # written down and never found again — which is how this pair would have been learned
        # on every single run and applied on none of them.
        for _key in _name_variants(model_name):
            _save_learned_constraint(_key, keep, {'conflicts_with': cur})
        print(f"  remembered: '{model_name}' cannot send {keep!r} and {clear!r} together")
        return True
    except Exception as e:
        print(f"  could not remember the conflicting pair ({e})")
        return False


def remember_refused_option(model_name, field_label, value):
    """Record one choice this model's server has REFUSED, so it is never offered again.

    THE MIRROR OF remember_accepted_options, and the half that was missing. That one needs the
    rejection to LIST what it would accept, which the site often does — and just as often does
    not. F5 TTS (Speech), 2026-08-30:

        "The voice you selected is no longer available. Please choose a different voice from
         the list to continue."

    A field, a verdict, and no alternatives at all. There was nothing to store, so the sweep
    re-rolled the same twenty voices next attempt and could hand back the one just refused —
    which is the same lottery the numeric ceilings had, wearing a different hat.

    MERGED BY HAND rather than through the constraint merger, because that copies a non-numeric
    key straight through: writing this the ordinary way would replace the whole refused list
    with one entry every time, so the second lesson would erase the first.
    """
    if not model_name or not field_label or not value:
        return False
    try:
        key = str(field_label).strip().lower()
        cur = list(((_load_learned_constraints().get(model_name) or {}).get(key) or {})
                   .get('refuses') or [])
        if str(value) in {str(x) for x in cur}:
            return False
        cur.append(str(value))
        for _key in _name_variants(model_name):     # see remember_fields_that_conflict
            _save_learned_constraint(_key, field_label, {'refuses': cur})
        print(f"  remembered: '{model_name}' refused {value!r} for '{field_label}' — it will "
              f"not be offered again")
        return True
    except Exception as e:
        print(f"  could not remember the refused option ({e})")
        return False


def refused_options_for(model_name, platform_name, field_label):
    """The choices this model has refused before — [] when none are known."""
    try:
        cons = _constraints_for_model(model_name, platform_name) or {}
    except Exception:
        return []
    want = _re_norm(field_label)
    for label, c in cons.items():
        if isinstance(c, dict) and _re_norm(label) == want and c.get('refuses'):
            return list(c['refuses'])
    return []


def accepted_options_for(model_name, platform_name, field_label):
    """The learned accept-list for one field, or None when nothing has been learned.

    Returns None rather than an empty list on purpose: "we know nothing" and "we know it
    accepts nothing" would otherwise be the same answer, and the second would empty a field
    nobody asked about.
    """
    try:
        cons = _constraints_for_model(model_name, platform_name) or {}
    except Exception:
        return None
    want = _re_norm(field_label)
    for label, c in cons.items():
        if not isinstance(c, dict):
            continue
        if _re_norm(label) == want and c.get("accepts"):
            return list(c["accepts"])
    # THE TWO ENDS OF THIS WERE NEVER MEETING, and Sync Lipsync v2 and v3 are what it cost.
    #
    # The healer stores what the site accepts under the SUBJECT NOUN it matched the control
    # by — 'mode', from "The sync mode you entered isn't valid" — and its comment claims
    # that is "a label the filler can find again". It is not: the filler looks a field up by
    # its SCHEMA TITLE, "Sync Mode", and an exact comparison of the two never matches. So
    # the run recorded {'accepts': ['cut_off', 'loop', 'bounce', 'silence', 'remap']} three
    # times over and offered the same refused value on every attempt of every run.
    #
    # A stored label that is a whole-word part of the field's title is about that field.
    # Exact matching is tried first, above, so a form carrying both "Mode" and "Sync Mode"
    # still gives each its own lesson when both were learned separately.
    _words = set(re.findall(r"[a-z0-9]+", str(field_label or "").lower()))
    for label, c in cons.items():
        if not isinstance(c, dict) or not c.get("accepts"):
            continue
        _lw = set(re.findall(r"[a-z0-9]+", str(label or "").lower()))
        if _lw and _lw < _words:
            return list(c["accepts"])
    return None


def _re_norm(s):
    """Compare labels the way the site's own wording differs from its keys: 'Rendering Speed'
    against rendering_speed."""
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def all_schemas():
    """Every input schema loaded this run, as a plain copy. Empty before the first fetch.

    ASKED OF THIS MODULE rather than read out of it: _MODEL_SCHEMAS varies over a run, and a
    reader in another file that reaches in takes a snapshot of whatever it held at that instant
    while looking like it reads the live value. The cohesion gate names that shape, and it is the
    same reason the deferred-import rule exists.
    """
    return dict(_MODEL_SCHEMAS or {})


def _learned_constraints_path():
    return _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                         "learned_constraints.json")


def _load_learned_constraints():
    global _LEARNED_CONSTRAINTS, _LEARNED_CONSTRAINTS_SAFE
    if _LEARNED_CONSTRAINTS is not None:
        return _LEARNED_CONSTRAINTS
    # A file that will not parse must not be replaced by the empty default we fall back to.
    # This used to print the error and then carry the {} straight into _save_learned_constraint,
    # which atomically wrote it over months of learned field limits. See read_json.
    _LEARNED_CONSTRAINTS, _LEARNED_CONSTRAINTS_SAFE = _env_cfg.read_json(
        _learned_constraints_path(), {}, label="learned_constraints.json")
    if not isinstance(_LEARNED_CONSTRAINTS, dict):
        _LEARNED_CONSTRAINTS, _LEARNED_CONSTRAINTS_SAFE = {}, False
    return _LEARNED_CONSTRAINTS


# A FILE FIELD WHOSE FORMAT NO MEDIA POOL OF OURS HOLDS.
#
# Narrow on purpose, and shared by the two callers that must agree: _schema_file_media_type,
# which stops such a field being classified as media at all, and the_slot_labelled_takes_no_media,
# which stops the split door uploading into its slot on the form. Written out once because the
# first attempt at the second caller inferred the rule from "_schema_file_media_type returned
# None" — and None has many causes. `num_images` and `generate_audio` return None too, for
# entirely unrelated reasons, and 788 ordinary fields came back as unfillable.
def _describes_a_format_no_pool_holds(spec):
    return bool(re.search(r'safetensors|embedding file',
                          str((spec or {}).get('description') or ''), re.I))


def the_image_and_prompt_must_be_one_pair(model_name):
    """Does this model's prompt have to name something that is actually IN its image?

    THE SAME PRINCIPLE the media roll already states for masks — "its two inputs have to
    belong together" — applied to the other pair that has it. A segmenter is handed a picture
    and a word, and the word has to describe that picture; there is no such thing as a
    generally-correct prompt for it. Sam 3 (3d Objects) failed three ways in a row on this:
    'lamp' and 'chair' from the site's example (which describes THEIR photograph), then blank
    (which leaves the detector nothing at all), each answered with "We couldn't detect any
    distinct objects based on your prompt".

    The only pair we hold both halves of is the site's own published example, so callers use
    its image AND its prompt, together or not at all. Returns True only when the schema
    publishes both, since a half-pair is what caused the failures above.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return False
    spec = props.get('prompt')
    if not isinstance(spec, dict):
        return False
    desc = str(spec.get('description') or '')
    if not re.search(r'\b(auto-?segment\w*|segmentation|segment(?:ed|ing)?|detect(?:ion|ed)?)\b',
                     desc, re.I):
        return False
    if not the_value_the_schema_publishes_for(model_name, 'prompt'):
        return False
    return any(the_value_the_schema_publishes_for(model_name, k)
               for k in ('image_url', 'image_urls') if k in props)


def headings_a_list_field_may_carry(field):
    """What the page might head this repeating field, most specific first.

    THE SCHEMA'S NAME AND THE SITE'S HEADING ARE DIFFERENT WORDS. The schema calls it
    `image_urls`; the form heads it "Image Files". The row filler demanded a heading starting
    with the schema's own wording, found nothing, and reported `no group headed image urls` on
    every attempt of every run — while the site went on answering "A reference image is
    required: pass image_url, or image_urls with 1-4 images". The mismatch was already written
    down beside the_value_the_schema_publishes_for and nothing acted on it.

    The STEM is what carries over, so `image_urls`, `mask_urls` and `video_urls` all lose the
    url/file suffix and gain whichever word this site prefers. Ordered most-specific first so
    a bare stem can only win when no fuller heading matched — "Image" would otherwise claim
    the first panel on the page that happens to start with the word.
    """
    wordy = re.sub(r'[_-]+', ' ', str(field or '')).strip().lower()
    if not wordy:
        return []
    stem = re.sub(r'\s*(urls?|files?)\s*$', '', wordy).strip()
    out = [wordy]
    for tail in (' files', ' file', ' urls', ' url', 's', ''):
        cand = (stem + tail).strip()
        if cand and cand not in out:
            out.append(cand)
    return out


_CHOICES_IN_PROSE = re.compile(
    r"(?:choose|select|pick|use)\s+(?:one|any)?\s*(?:of|in|from)?\s*:?\s*"
    r"((?:'[^']{2,40}'\s*,?\s*(?:or\s+)?){2,})", re.I)


def the_names_a_field_offers(model_name, label_or_key):
    """The named choices this field's own description holds up, or [].

    AN ENUM WRITTEN AS A SENTENCE IS STILL AN ENUM, and this is the one place that reads it —
    oa_text_fields had the regex and used it when choosing what to TYPE, while the pass that
    decides whether a box wants a FILE never saw it. Auto caption's `txt_font` says:

        "Font for generated captions. Choose one in 'Arial','Standard','Garamond',
         'Times New Roman','Georgia', or pass a url to a .ttf file"

    Its label contains the word "font", so the media router claimed it and pasted a link from
    the font pool, and the site answered "We couldn't download the font you selected. Please
    check that the font path is correct and try again." Five answers that cannot fail to
    download were published right there in the field's own tooltip.

    A name beats a URL wherever both are offered: a name is resolved by the site itself, while
    any link we paste is one more thing that has to be reachable from their backend.
    """
    lab = re.sub(r'[^a-z0-9]+', '', str(label_or_key or '').lower())
    if not lab:
        return []
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return []
    spec = None
    for key, val in props.items():
        norm = re.sub(r'[^a-z0-9]+', '', str(key).lower())
        if norm and (norm == lab or lab in norm or norm in lab):
            spec = val
            break
    if not isinstance(spec, dict):
        return []
    m = _CHOICES_IN_PROSE.search(str(spec.get('description') or ''))
    if not m:
        return []
    names = [o.strip() for o in re.findall(r"'([^']{2,40})'", m.group(1))]
    return [o for o in dict.fromkeys(names) if o]


def this_model_takes_no_media_files_at_all(model_name):
    """Is EVERY file-shaped field on this model one no media pool of ours can fill?

    THE LABEL-FREE HALF OF THE RULE, and the one that actually fires. Its sibling
    the_slot_labelled_takes_no_media resolves a slot's heading against the schema — which
    works only when the page gives that slot a heading FIELD_NAME can find, and for Qwen 3
    TTS it does not. Three guards were placed on that predicate and the live run put a
    recording into the slot anyway, with `slot#0 [audio] filled through the split door` in
    the log for the third run running.

    This asks nothing of the page. Qwen's only file-shaped property is a safetensors speaker
    embedding, so the model has no media slot at all and no file we hold belongs anywhere on
    its form — true whatever the DOM is headed, and true before the page has even rendered.

    Deliberately unanimous: one genuine media field anywhere on the model and this is False,
    so the per-slot rule stays in charge of mixed forms.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return False
    file_shaped = [(k, v) for k, v in props.items()
                   if any(w in str(k).lower()
                          for w in ('url', 'file', 'image', 'audio', 'video', 'mask', 'img'))
                   and (_schema_file_media_type(k, v) or _describes_a_format_no_pool_holds(v))]
    if not file_shaped:
        return False
    return all(_describes_a_format_no_pool_holds(v) for _, v in file_shaped)


def a_slot_no_file_of_ours_belongs_in(model_name, field_label=''):
    """The one question the three fill paths ask, so they cannot answer it differently.

    Three rules, and all are needed: the label-based one handles a mixed form where only some
    slots are unfillable, the model-level one handles the case where the page gives the
    slot no heading to reason about — which is Qwen 3 TTS, the model all of this is for —
    and the third (2026-10-02) is a slot of the kind this model DROPS from a pair it cannot
    send together (the_kinds_this_model_drops): Seed Audio's image, which used to be
    filled, judged, and then found impossible to clear.
    Written once because the split door, the platform picker and place_file_in_slot each held
    their own copy of the pair for a few hours, which is how the second and third of them came
    to be missing the half that fires."""
    return bool(this_model_takes_no_media_files_at_all(model_name)
                or (field_label and the_slot_labelled_takes_no_media(model_name, field_label))
                or (field_label and the_slot_labelled_is_a_side_this_model_drops(model_name,
                                                                               field_label)))


# WHICH SIDE OF A FORBIDDEN PAIR A MODEL KEEPS. Its INPUT kind when its type names one — an
# [I2V] model is about its image, a [V2V] about its video, an [A2A] about its audio — and
# otherwise the kind it MAKES: a text-to-speech model's reference audio is the half that can
# matter, so an image can never be the half to keep. One table, read by the door that fills
# slots and by the pass that empties them, so the two cannot disagree about the same model.
_THE_INPUT_KIND_OF = {'I2I': 'image', 'I2V': 'image', 'I23D': 'image', 'V2V': 'video',
                      'A2A': 'audio'}
_THE_OUTPUT_KIND_OF = {'T2A': 'audio', 'A2A': 'audio', 'T2V': 'video', 'V2V': 'video',
                       'I2V': 'video', 'T2I': 'image', 'I2I': 'image'}


_THE_KIND_A_NAME_SAYS = (('image', re.compile(r'\b(image|photo|picture|img|frame)s?\b', re.I)),
                        ('video', re.compile(r'\b(video|clip|footage)s?\b', re.I)),
                        ('audio', re.compile(r'\b(audio|voice|sound|speech|music|song)s?\b', re.I)))


def the_kind_a_name_says(name):
    """'image' | 'video' | 'audio' from the WORDS of a heading or a field key ('Image File',
    'video_url'), or None. The schema reader answers None for a name it does not hold — which
    is every heading the page shows and every key of a sibling variant's schema — so the
    words are the fallback, exactly as the pass before Create has always matched its slots."""
    text = re.sub(r'[_\-]+', ' ', str(name or ''))
    for kind, rx in _THE_KIND_A_NAME_SAYS:
        if rx.search(text):
            return kind
    return None


def the_kind_this_model_keeps(model_type=None):
    """'image' | 'video' | 'audio' — the side of a cannot-both pair this model holds on to.
    Asked of RUN.model_type unless a type is given; None for a type the tables do not know."""
    t = model_type if model_type is not None else RUN.model_type
    return _THE_INPUT_KIND_OF.get(t) or _THE_OUTPUT_KIND_OF.get(t)


def the_kinds_this_model_drops(model_name):
    """The media KINDS this model will have to leave empty: for every pair it cannot send
    together whose two fields hold different kinds of file, the kind that is not the one it
    keeps. Empty when the model keeps neither side, so nothing is dropped on a guess.

    Bytedance - Seed Audio v1.0 publishes "Cannot be combined with audio references" on its
    image_url; it is text-to-speech, so it keeps audio and this answers {'image'}. The door
    then never fills the image slot — where before (2026-10-02, three attempts) the slot was
    filled, the pass before Create decided correctly to drop it, and the cropped upload had
    left nothing on the page that could be cleared."""
    keeps = the_kind_this_model_keeps()
    if not keeps:
        return set()
    out = set()
    try:
        for a, b in fields_that_cannot_be_combined(model_name) or []:
            ka = the_kind_of_media_a_field_takes(model_name, a) or the_kind_a_name_says(a)
            kb = the_kind_of_media_a_field_takes(model_name, b) or the_kind_a_name_says(b)
            if ka and kb and ka != kb and keeps in (ka, kb):
                out.add(kb if ka == keeps else ka)
    except Exception:
        return set()
    return out


def a_file_of_this_kind_is_dropped_by(model_name, kind):
    """Would a file of this KIND land on the side this model drops? The kind-based twin of
    the label question, for the paths that hold a kind and no heading — the local-upload
    landing, the URL-mode rescue, the ghost-prefill refill. The proving run of 2026-10-02
    showed each of them undoing the door's refusal in turn: the door left Seed Audio's image
    slot empty, the rescue put a library picture in through URL mode, the ghost pass took
    that picture for a leftover and uploaded a local one over it."""
    return bool(kind and kind in the_kinds_this_model_drops(model_name))


def the_slot_labelled_is_a_side_this_model_drops(model_name, field_label):
    """Is the slot under this heading of a kind the model drops from a pair it cannot send?
    The heading names its kind the way a field does ('Image File' -> image)."""
    kind = (the_kind_of_media_a_field_takes(model_name, field_label or '')
            or the_kind_a_name_says(field_label))
    return a_file_of_this_kind_is_dropped_by(model_name, kind)


def the_pair_the_site_publishes(model_name):
    """(image url, prompt) the site itself ships TOGETHER for this model, or (None, None).

    ONE FUNCTION BECAUSE THE TWO HALVES MUST AGREE, and the obvious way of getting them —
    asking the_value_the_schema_publishes_for for each field — returns two halves that do not.
    Sam 3 (3d Objects) publishes:

        image_url  examples[0]  …_car.jpeg
        prompt     default      "car"
        prompt     examples[0]  "Generate a fully textured 3D model of the isolated chair…"

    The general reader prefers `examples` over `default`, which is right nearly everywhere and
    wrong here: their example prompt describes a chair, their example image is a car, and the
    field's own note asks for a bare object word ("e.g., 'chair', 'lamp'") rather than a
    sentence. The DEFAULT is the value the site sends beside its own example image, so for
    this pairing it is the half that belongs — and taking both halves from here is what stops
    a later reader quietly picking the other one again.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return (None, None)
    image = None
    for key in ('image_url', 'image_urls'):
        v = the_value_the_schema_publishes_for(model_name, key) if key in props else None
        if v and str(v).startswith('http'):
            image = v
            break
    spec = props.get('prompt') if isinstance(props.get('prompt'), dict) else {}
    prompt = spec.get('default')
    if not isinstance(prompt, str) or not prompt.strip():
        prompt = the_value_the_schema_publishes_for(model_name, 'prompt')
    return (image, prompt if isinstance(prompt, str) and prompt.strip() else None)


def the_slot_labelled_takes_no_media(model_name, field_label):
    """Does the form show a file slot here that the SCHEMA says is not media at all?

    THE RULE EXISTED AND NOTHING ASKED IT. _schema_file_media_type learned on 2026-09-01 that
    `speaker_voice_embedding_file_url` — "a speaker embedding file in safetensors format" — is
    not audio, and Qwen 3 TTS failed the very next run with the same words it had failed with
    before: "Failed to load the speaker embedding. Please ensure the file is in safetensors
    format." The run log named the reason in one line — `slot#0 [audio] filled through the
    split door` — because the door classifies a slot by the <input>'s own `accept` and the
    format text beside it, and never once asks the schema. This is the caller.

    Kept deliberately timid. A label that matches no schema property returns False and the
    slot is filled exactly as before, because a wrong True skips a genuinely required upload
    and disables Create, while a wrong False costs one honest failure the site will name.
    """
    lab = re.sub(r'[^a-z0-9]+', '', (field_label or '').lower())
    if len(lab) < 3:
        return False
    try:
        props = (schema_for(model_name) or {}).get('properties') or {}
    except Exception:
        return False
    # AN EXACT MATCH WINS, AND A CONTAINING ONE COUNTS ONLY WHEN IT IS THE ONLY CANDIDATE.
    #
    # The rule is the project's own, written beside _IS_THE_LABEL_THE_SITE_HEADS, and writing
    # this without it produced the mistake it was written for within the hour: the label
    # "Voice" — a dropdown — is a substring of `speaker_voice_embedding_file_url`, so a plain
    # containment test called Qwen's voice picker a non-media file slot. Loose matching is
    # right when a label must be FOUND and wrong when a label must be IDENTIFIED.
    # RESOLVED AGAINST EVERY PROPERTY, not only the file-shaped ones — that ordering is the
    # whole correction. Narrowing the field first is what made "Voice" resolve to
    # `speaker_voice_embedding_file_url`: the property it really names, `voice`, had already
    # been filtered out for not looking like a file, leaving the wrong one unopposed.
    exact, cands = None, []
    for key, spec in props.items():
        norm = re.sub(r'[^a-z0-9]+', '', str(key).lower())
        if not norm:
            continue
        if norm == lab:
            exact = (norm, spec)
            break
        if lab in norm or norm in lab:
            cands.append((norm, spec))
    hit = exact or (cands[0] if len(cands) == 1 else None)
    if not hit:
        return False
    norm, spec = hit
    # The ONE reason a slot is skipped, asked directly rather than inferred from a None.
    return _describes_a_format_no_pool_holds(spec)


def _field_must_name_something_that_exists(model_name, field_label):
    """Is this form field one whose value has to name a thing already on the account?

    The two sides speak different languages and always will: the schema calls it `style_id`,
    the form heads it "Style". So this compares them the way the style picker's own guard
    does — on the shorter name being a word inside the longer — rather than demanding they
    match, which they never do. False on any doubt, since the cost of a wrong True is
    forgetting a real lesson."""
    lab = re.sub(r'[^a-z0-9]+', '', (field_label or '').lower())
    if len(lab) < 3:
        return False
    try:
        for f in fields_that_must_reference_something_real(model_name) or ():
            key = re.sub(r'[^a-z0-9]+', '', str(f).lower())
            if key and (key == lab or lab in key or key in lab):
                return True
    except Exception:
        pass
    return False


# A LABEL THAT NAMES A FILE SLOT AND NOTHING ELSE. Deliberately anchored and narrow: "Image",
# "Image File", "Video URL" are slots; "Image Size", "Image Strength", "Aspect Ratio" are
# settings and keep every lesson they earn. The normalised key has no spaces or punctuation,
# which is why the alternatives are written out rather than separated.
_FILE_FIELD_LABEL = re.compile(
    r"^(image|video|audio|photo|picture|clip|mask|voice|reference)(file|url|urls)?$", re.I)


def _save_learned_constraint(model_name: str, field_label: str, constraint: dict):
    """Merge one learned {min,max} for model/field and persist. Also updates the
    in-memory proactive map so it takes effect for the very next Create."""
    if not model_name or not field_label or not constraint:
        return
    data = _load_learned_constraints()
    # FILED UNDER A HEADING THE FORM ACTUALLY HAS. remember_accepted_options learned this the
    # hard way and every OTHER lesson came straight here without it: ESRGAN's minimum tile was
    # stored as "tile size" and "tile value" against a slider headed "Tile", Deep Filter Net 3's
    # bitrate as "quality" against one headed "Bitrate". Both are unreadable, so both models
    # spent three attempts resending a value the site had already explained.
    #
    # A synthetic key is left exactly as it is — "/input_audio_min_seconds" names no control on
    # purpose, and resolving it would file a duration against whatever slider matched a word.
    if not str(field_label).startswith("/"):
        field_label = _the_label_this_model_really_uses(
            model_name, field_label, list(constraint.get("accepts") or [])) or field_label
    key = field_label.strip().lower()
    # AN EXAMPLE IS NOT AN ANSWER, when the field has to name something that already exists.
    # Recraft v4 (Style) was refused with "...please ensure it is a valid UUID version 4",
    # the sentence carried the specimen UUID every such message carries, and the options
    # reader dutifully filed it:
    #
    #     "style": {"accepts": ["123e4567-e89b-12d3-a456-426614174000"]}
    #
    # which is not a style on this account and never will be, so the lesson guaranteed the
    # same refusal for good. For a field whose value must name a real saved thing there is no
    # such thing as a value read out of prose — the only honest answer is none. Every OTHER
    # kind of lesson about the field (a length, a bound) is still worth keeping, so this drops
    # the accepts list rather than the whole lesson.
    if constraint.get("accepts") and _field_must_name_something_that_exists(model_name, key):
        constraint = {k: v for k, v in constraint.items() if k != "accepts"}
        print(f"  learned_constraints: NOT recording example values for {model_name!r} / "
              f"{field_label!r} — it must name something already on the account, and the "
              f"only values a message can offer are specimens")
        if not constraint:
            return
    # AND A SLOT THAT TAKES A FILE HAS NO LIST OF WORDS IT ACCEPTS.
    #
    # The options reader pulls values out of a rejection, and the label it files them against
    # is the nearest one it can find — which for a message about resolutions is sometimes the
    # picture the resolutions describe. Three of these were in the store:
    #
    #   Hi3D                  "image": ["1024", "1536", "1536pro", "1536fast", "1536profast"]
    #   Hi3D (Multi-view)     "image": the same list again
    #   Krea v2 Turbo (Style) "image": ["smaller"]        <- from "use a smaller image"
    #
    # An image slot takes a file. There is no world in which "1536pro" or "smaller" belongs in
    # one, so a lesson that says otherwise can only ever make that model worse — and it is
    # permanent, which is what makes it worth refusing rather than tolerating. The bound and
    # length lessons about the same field are untouched; only the value list is dropped.
    if constraint.get("accepts") and _FILE_FIELD_LABEL.match(key):
        constraint = {k: v for k, v in constraint.items() if k != "accepts"}
        print(f"  learned_constraints: NOT recording values for {model_name!r} / "
              f"{field_label!r} — that slot takes a FILE, and a file has no list of words it "
              f"accepts")
        if not constraint:
            return
    cur = data.setdefault(model_name, {}).setdefault(key, {})
    # Tightest bound wins (smaller max, larger min).
    if constraint.get('max') is not None:
        cur['max'] = min(cur['max'], constraint['max']) if cur.get('max') is not None else constraint['max']
    if constraint.get('min') is not None:
        cur['min'] = max(cur['min'], constraint['min']) if cur.get('min') is not None else constraint['min']
    # NON-NUMERIC FACTS the site has told us about this field, stored alongside the bounds.
    # Not everything a rejection teaches is a number: 'too long OR too high resolution OR too
    # many frames' names three dimensions and commits to none, so the only honest thing to
    # record is the direction — prefer smaller. Copied straight through rather than merged,
    # since there is no tighter-or-looser to reason about.
    for _k, _v in constraint.items():
        if _k not in ('min', 'max'):
            cur[_k] = _v
    # AND THE OTHER HALF OF THAT SENTENCE, WHICH WAS NEVER WRITTEN.
    # The comment below described this exact loss — "the reader swallows the parse error and
    # returns {}, so the next save would replace months of learning with a single entry" — and
    # then the code went ahead and did it. Only the torn-WRITE half was ever fixed. A load that
    # could not read the file now refuses the save outright.
    if not _LEARNED_CONSTRAINTS_SAFE:
        print("  learned_constraints: NOT saving — the file on disk could not be read, and "
              "writing what is in memory would replace every learned limit with one entry.")
        return
    try:
        # ATOMIC. This is the file that holds every numeric field limit the system has paid
        # for with failed generations, it is shared across all three environments, and it has
        # no backup. Written plainly, an interruption mid-write truncated it — and the reader
        # swallowed the parse error and returned {}, which is the hole closed just above.
        _env_cfg.atomic_write_json(_learned_constraints_path(), data, ensure_ascii=True)
        print(f"  learned_constraints: recorded {model_name!r} / {field_label!r} → {cur}")
    except Exception as _e:
        print(f"  learned_constraints: could not save ({_e})")
    # Fold into the proactive map immediately.
    if _MODEL_CONSTRAINTS is not None:
        _MODEL_CONSTRAINTS.setdefault(model_name, {})[key] = dict(cur)


# Labels / help-text signatures that mean "this field is a FILE / media / URL /
# text upload, NOT a scalar number input" — so a number parsed out of its help
# (e.g. "Refer to them as @Video1 … up to @Video15", "max size 8MB") must never
# become a numeric clamp. This is the fix for the seed→15 misfire: the "Video
# Files" tooltip's "up to 15" was clamping a seed input.
# Label matches a FILE / URL field only (ends in "file"/"files", or is a URL) —
# NOT any label that merely contains "image"/"prompt"/"reference", so real
# numeric sliders like "Prompt Influence" or "Reference Strength" are kept.
_NONNUMERIC_LABEL_RE = re.compile(r'files?$|\burls?\b', re.I)


# Help text that describes a file/media/URL upload (reference syntax, formats,
# size caps, "URL of/to") — the primary signal, since it doesn't over-exclude.
_NONNUMERIC_HELP_RE = re.compile(r'@(?:image|video|audio)\d|supported formats?|max(?:imum)?\s+(?:file\s+)?size|file size|url (?:of|to)', re.I)


def _is_non_numeric_field(label: str, help_txt: str) -> bool:
    return bool(_NONNUMERIC_LABEL_RE.search(label or '') or
                _NONNUMERIC_HELP_RE.search(help_txt or ''))


# Text-LENGTH limits stated in a field's tooltip ("Max 2500 characters", "up to
# 500 words", "1000 characters or fewer"). Parsed per (model,label) and applied
# PROACTIVELY before Create — truncate the field to fit — so we never submit an
# over-long prompt and hit "your message is too long" (a real failure, e.g. F5
# TTS). Complements the reactive self-heal, which then rarely needs to fire.
_MODEL_TEXT_LIMITS = None   # {model_name: {field_label: max_chars}}


_CHAR_LIMIT_RE = re.compile(
    r'(?:max(?:imum)?(?:\s+of)?|up\s+to|no\s+more\s+than|limit(?:ed)?\s+(?:to|of)?)\s+([\d,]{2,9})\s*(character|char|word|token)'
    r'|([\d,]{2,9})\s*(character|char|word|token)s?\s*(?:or\s+(?:fewer|less)|max(?:imum)?|limit)',
    re.I)

# A CAP STATED AS A RANGE, which carries no cue word at all. Mirage - Avatar X's required
# `script` reads "Use 50 to 1,500 characters." — no "maximum", no "up to", no "or fewer", so
# every pattern above missed it and the model's 1,500-character ceiling was never known. The
# avatar fill deliberately writes MANY words (that is the cure for a different failure on these
# same models), so an unknown ceiling is not a harmless gap: it is the one field guaranteed to
# be overrun. "Validation failed for field 'Script'", three attempts, every run.
#
# The upper bound is what this takes; the lower one is satisfied by anything the fill writes.
_CHAR_RANGE_RE = re.compile(
    r'\b(?:use|between|from)\s+[\d,]{1,9}\s*(?:to|through|and|[-–—])\s*([\d,]{2,9})\s*'
    r'(character|char|word|token)', re.I)


def _parse_word_limit(text: str):
    """The WORD cap a message states, or None. Words, not an estimate of them.

    "Please shorten your input to 32 words or less" was being turned into max_chars=192 by the
    x6 estimate below, and Bria - Eraser (Text) kept failing on the same sentence: 192
    characters of short words is well over 32 of them, so the trim satisfied the estimate and
    not the rule. An estimate is the right fallback when the cap has to be expressed in
    characters; it is not a substitute for counting the thing the site counted.
    """
    if not text:
        return None
    best = None
    for mm in _CHAR_LIMIT_RE.finditer(text):
        num = mm.group(1) or mm.group(3)
        unit = (mm.group(2) or mm.group(4) or "").lower()
        if not num or not unit.startswith("word"):
            continue
        n = int(num)
        best = n if best is None else min(best, n)
    return best


# THE OTHER END OF THE SAME SENTENCE. "Use 50 to 1,500 characters" states a floor as plainly as
# a ceiling, and only the ceiling was ever read. Mirage - Avatar X's required `script` is that
# sentence, the app does not classify it as speech (its own check says so), and nothing anywhere
# enforced a minimum — so a short generic value went in and the site answered "Invalid form
# configuration / Validation failed for field 'Script'" with nothing more to go on.
_CHAR_MIN_RE = re.compile(
    r"\b(?:use|between|from)\s+([\d,]{1,9})\s*(?:to|through|and|[-–—])\s*[\d,]{2,9}\s*"
    r"(character|char|word|token)"
    r"|\b(?:at\s+least|minimum(?:\s+of)?|no\s+fewer\s+than|min\.?)\s+([\d,]{1,9})\s*"
    r"(character|char|word|token)", re.I)


def _parse_char_minimum(help_txt: str):
    """The smallest text this field will accept, in characters, or None.

    The most demanding floor wins where a description states more than one, for the same reason
    the tightest ceiling does: satisfying the largest satisfies them all. Words are converted at
    the same rate the ceiling uses, so the two halves cannot disagree about what a word is.
    """
    if not help_txt:
        return None
    best = None
    for mm in _CHAR_MIN_RE.finditer(help_txt):
        num = mm.group(1) or mm.group(3)
        unit = (mm.group(2) or mm.group(4) or "").lower()
        n = _as_count(num)
        if n is None:
            continue
        chars = n if unit.startswith("char") else (n * 6 if unit.startswith("word") else n * 4)
        best = chars if best is None else max(best, chars)
    return best


def _as_count(text):
    """"1,500" → 1500. The site writes its larger numbers with separators and every limit
    parser here read them with a bare \\d, so "1,500 characters" was seen as 1 followed by
    stray text — or, where the pattern demanded two digits, not seen at all."""
    try:
        return int(str(text).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _parse_char_limit(help_txt: str):
    """Return a conservative MAX-CHARACTER budget from a field's tooltip, or None.
    Words/tokens are converted to a char estimate (×6 / ×4) so a word/token limit
    still guards against over-long text without over-truncating."""
    if not help_txt:
        return None
    best = None
    for mm in _CHAR_LIMIT_RE.finditer(help_txt):
        num = mm.group(1) or mm.group(3)
        unit = (mm.group(2) or mm.group(4) or "").lower()
        if not num:
            continue
        n = _as_count(num)
        if n is None:
            continue
        chars = n if unit.startswith("char") else (n * 6 if unit.startswith("word") else n * 4)
        best = chars if best is None else min(best, chars)
    for mm in _CHAR_RANGE_RE.finditer(help_txt):
        n = _as_count(mm.group(1))
        if n is None:
            continue
        unit = mm.group(2).lower()
        chars = n if unit.startswith("char") else (n * 6 if unit.startswith("word") else n * 4)
        best = chars if best is None else min(best, chars)
    return best



# A limit stated about a THING rather than about a field: "reduce it to 300,000 faces or less".
# The noun is what the site counted; the field is whatever counts it.
_COUNTED_LIMIT = re.compile(
    r"\b(?:reduce|simplify|lower|keep)\s+(?:it|them|this|the\s+\w+)?\s*(?:to|below|under)\s+"
    r"([\d,]{3,12})\s+([a-z]{3,14})\b", re.I)
_COUNTS_THE_SAME_THING = {
    'faces': ('poly', 'face'), 'face': ('poly', 'face'),
    'polygons': ('poly', 'face'), 'polygon': ('poly', 'face'),
    'triangles': ('poly', 'tri'), 'vertices': ('vert', 'poly'),
}


def _the_field_that_counts(error_text):
    """The field a counted limit is about, when the message names a NOUN and no field.

    Meshy v7 refused with "Your 3D model has too many polygons (faces) for rigging. Please
    reduce it to 300,000 faces or less." There is no field called "faces" — the field is
    `target_polycount`, whose own schema caps it at exactly 300000. The app had set it at or
    near that cap, and a quad mesh triangulated on the way to rigging goes over.

    field_the_message_names finds nothing here, because nothing on the form is called what the
    sentence calls it. Matching the counted noun to the field that counts it is the same move as
    finding a field by its VALUE when the site quotes one — ask the schema what could possibly
    be meant, and only answer when exactly one thing can be.
    """
    m = _COUNTED_LIMIT.search(error_text or "")
    if not m:
        return None
    stems = _COUNTS_THE_SAME_THING.get(m.group(2).lower())
    if not stems:
        return None
    props = (schema_for(RUN.platform_name or RUN.model_name) or {}).get('properties') or {}
    hits = [str((s or {}).get('title') or n)
            for n, s in props.items() if isinstance(s, dict)
            and any(w in n.lower() for w in stems)]
    return hits[0] if len(hits) == 1 else None


def _the_counted_cap(error_text):
    """(label, {'max': n}) when the site caps a counted thing — or None.

    "Please reduce it to 300,000 faces or less" and "Please simplify it to 300,000 faces or
    less" are the same rule about the same field, and neither reached a usable cap before: the
    first fell through to prefer_low, the second to nothing, because one says "too many" and the
    other says "too complex". The number is right there in both.
    """
    m = _COUNTED_LIMIT.search(error_text or "")
    if not m:
        return None
    label = _the_field_that_counts(error_text)
    if not label:
        return None
    try:
        n = float(m.group(1).replace(',', ''))
    except ValueError:
        return None
    # A CAP THAT IS ALREADY THE CAP TEACHES NOTHING. Meshy v7's target_polycount is capped at
    # exactly 300000 by its own schema, and the refusal says "reduce it to 300,000 faces or
    # less" — so remembering max=300000 changes not one thing, and the next attempt picks the
    # same number and fails identically. The site is counting the FACES of the finished mesh,
    # which a quad topology doubles on the way to rigging, so the only honest reading is that
    # whatever we chose was too high. That is a direction, and prefer_low is how this file
    # already says it.
    props = (schema_for(RUN.platform_name or RUN.model_name) or {}).get('properties') or {}
    for spec in props.values():
        if not isinstance(spec, dict):
            continue
        if str(spec.get('title') or '') == label and spec.get('maximum') is not None:
            try:
                if float(spec['maximum']) <= n:
                    return (label, {'prefer_low': True})
            except (TypeError, ValueError):
                pass
    return (label, {'max': n})


# What a site calls the prompt when it declines to name a field. Deliberately short: these are
# self-references ("your input", "your text"), not field names, and anything longer risks
# capturing a real field that happens to contain one of these words.
_GENERIC_INPUT_WORDS = {'input', 'text', 'entry', 'your input', 'your text', 'your entry',
                        'the input', 'the text', 'message', 'request'}
_SELF_REFERENCE = re.compile(
    r"\byour (?:input|text|entry|message|prompt|request)\b|\bthe (?:input|text) you\b", re.I)


def _means_the_prompt(error_text):
    """'prompt' when a message talks about the writing without naming a field, else None."""
    return 'prompt' if _SELF_REFERENCE.search(error_text or "") else None


def the_rule_the_site_stated(error_text):
    """A rule the site spelled out in a refusal, ready to persist. (label, rule) or None.

    THE POINT OF THE WHOLE APP IS TO ONLY NEED TELLING ONCE. In the 1,135-model run of
    2026-08-25 the site stated a precise, obeyable rule in fifteen separate refusals — a
    number to stay under, a set of words to choose from, a character cap — and not one of
    them survived the run. The parsers existed; what was missing was the joining-up: the
    numeric parser was handed a message whose field it could not name, the character-cap
    parser was never pointed at an error at all, and the enum parser wrote its answer under
    a key the reader could not look up.

    So this is the joining-up, in one function, called from the one place every failure
    passes through (record_failure). It returns what to remember, never remembers it
    itself — that keeps it a pure function that a test can drive with a sentence.

    The rule shapes, all of which already have both a store and an applier:
        {'min': n, 'max': n}   → clamped by _apply_constraints_before_create
        {'max_chars': n}       → truncated by _apply_text_limits_before_create
        {'accepts': [...]}     → chosen from by the enum fill

    Deliberately conservative. A rule with no field to attach to is dropped, because it
    would otherwise be written against a name that does not exist and obeyed forever.
    """
    if not error_text:
        return None
    # 0) A CAP STATED ABOUT A COUNTED THING. Checked first because it carries a real number and
    #    the branches below would otherwise settle for 'prefer_low' — or, on the wording that
    #    says "too complex" rather than "too many", for nothing at all. Both of Meshy v7's
    #    sentences mean the same 300,000 and only one of them used a word the other branches
    #    recognise.
    _counted = _the_counted_cap(error_text)
    if _counted:
        return _counted

    label = (field_the_message_names(error_text) or _the_field_that_counts(error_text)
             or _means_the_prompt(error_text))
    if not label:
        return None
    # "TEXT" AND "INPUT" ARE THE PROMPT, on a model whose only writing is the prompt. Bria -
    # Eraser (Text) was refused three times with "Your input is too long. Please shorten your
    # text to 32 words or less" — a rule with a number, about a field, that taught nothing:
    # one wording named no field at all, and the other named "text", which matches no box on a
    # form whose box is labelled "Prompt". The cure was parsed and then filed under a name
    # nothing could look up.
    if str(label).strip().lower() in _GENERIC_INPUT_WORDS:
        label = 'prompt'

    # 1) A NUMBER TO STAY WITHIN. The existing parser, which already reads "between 1 and 5",
    #    "up to 4", "at least 200", "reduce it to 1 or less".
    bounds = _parse_constraints_from_text(error_text)
    if bounds and (bounds.get('min') is not None or bounds.get('max') is not None):
        return (label, {k: v for k, v in bounds.items() if v is not None})

    # 2) A CHARACTER CAP. _parse_char_limit has read these correctly all along and was only
    #    ever pointed at help text, never at a refusal — so "Please shorten it to 30
    #    characters or less" taught nothing, three attempts running, on two models.
    chars = _parse_char_limit(error_text)
    if chars:
        # BOTH, when the site counted words. max_chars keeps the existing applier honest for
        # every field it already trims; max_words is the rule as stated, and is what actually
        # satisfies "32 words or less" — see _parse_word_limit.
        rule = {'max_chars': int(chars)}
        words = _parse_word_limit(error_text)
        if words:
            rule['max_words'] = int(words)
        return (label, rule)

    # 3) TOO HIGH, WITH NO NUMBER OFFERED. "The scale factor you've chosen is too large for
    #    this video's resolution. Please select a lower scale factor or use a video with a
    #    maximum resolution of 5K" (Clarity Ai - Crystal Upscaler [V2V], 2026-08-26) names
    #    the field and the direction and no usable ceiling — the 5K is about the VIDEO, not
    #    about the factor, and reading it as the factor's limit would be worse than reading
    #    nothing. What IS knowable is the direction, so the field is asked to stay at the
    #    bottom of whatever range it has: 'prefer_low', applied by the same range narrowing
    #    that already serves learned minima and maxima. A field the site has never
    #    complained about is untouched.
    _low = re.search(r'\b(too (?:large|high|big|many)|lower (?:value|scale|factor|setting)|'
                     r'reduce the|select a lower|choose a lower)\b', error_text, re.I)
    if _low and not re.search(r'\btoo (?:small|low|short|few)\b', error_text, re.I):
        return (label, {'prefer_low': True})

    return None

def _build_constraint_sets():
    """Parse every model's help tooltips into numeric constraints, then merge in
    anything learned from past errors. Built once, lazily."""
    global _MODEL_CONSTRAINTS, _MODEL_TEXT_LIMITS
    _MODEL_CONSTRAINTS = {}
    _MODEL_TEXT_LIMITS = {}
    try:
        # The tooltip TEXT a constraint is parsed from is a property of the
        # model's own form, so reading the active environment's own catalog
        # (which either copied its profile from Dev's master or was freshly
        # scanned if unique to this environment) gives the same result as
        # reading Dev directly, and also covers an environment-exclusive
        # model Dev doesn't have at all.
        # THROUGH THE SHARED READER (B26, 2026-09-10) - the fourth builder was still parsing the
        # 3.7 MB file itself while its three siblings read the cached copy.
        data = _env_cfg.read_catalog(_env_cfg.models_file_path())
        models = data.get("models", data) if isinstance(data, dict) else data
        for m in models:
            name = m.get("name")
            if not name:
                continue
            fields = {}
            for tip in (m.get("help_tooltips") or []):
                if not isinstance(tip, dict):
                    continue
                label = (tip.get("label") or "").strip().lower()
                help_txt = tip.get("help") or ""
                if not label:
                    continue
                # TEXT char-limit — capture BEFORE the non-numeric skip (a text
                # field like "prompt" is exactly what carries these, and is not a
                # scalar number input). Stored separately from numeric limits.
                _cl = _parse_char_limit(help_txt)
                if _cl:
                    _MODEL_TEXT_LIMITS.setdefault(name, {})[label] = _cl
                if _is_non_numeric_field(label, help_txt):
                    continue   # file/media/URL fields aren't scalar number inputs
                c = _parse_constraints_from_text(help_txt)
                if c:
                    fields[label] = c
            if fields:
                _MODEL_CONSTRAINTS[name] = fields
    except Exception as _e:
        print(f"  constraint sets: could not build from models_discovered.json ({_e})")
    # Merge learned (learned overrides/tightens tooltip-derived).
    for name, flds in _load_learned_constraints().items():
        dst = _MODEL_CONSTRAINTS.setdefault(name, {})
        for label, c in flds.items():
            dst[label] = c
    total = sum(len(v) for v in _MODEL_CONSTRAINTS.values())
    print(f"  constraint sets: {total} field limit(s) across {len(_MODEL_CONSTRAINTS)} model(s)")
    _tl = sum(len(v) for v in (_MODEL_TEXT_LIMITS or {}).values())
    if _tl:
        print(f"  text-length limits: {_tl} field limit(s) across {len(_MODEL_TEXT_LIMITS)} model(s)")


def _text_limits_for_model(model_name: str, platform_name: str = None) -> dict:
    """{field_label: max_chars} parsed from this model's tooltips (both the
    catalog-name and platform-name keys, name winning)."""
    if _MODEL_TEXT_LIMITS is None:
        _build_constraint_sets()
    merged = dict((_MODEL_TEXT_LIMITS or {}).get(platform_name, {})) if platform_name else {}
    merged.update((_MODEL_TEXT_LIMITS or {}).get(model_name, {}))
    # AND WHAT THE SITE ITSELF TOLD US, which outranks a tooltip: a cap read from help text
    # is a description, a cap in a refusal is the server's own answer about the value we
    # actually sent. Learned caps live beside the numeric limits in learned_constraints.json
    # (see the_rule_the_site_stated); without this they were written and never read, which is
    # how "shorten it to 30 characters or less" cost Pixverse c1 three identical attempts.
    try:
        for _label, _c in (_constraints_for_model(model_name, platform_name) or {}).items():
            if isinstance(_c, dict) and _c.get('max_chars'):
                _prior = merged.get(_label)
                _learned = int(_c['max_chars'])
                merged[_label] = min(_prior, _learned) if _prior else _learned
    except Exception:
        pass
    return merged


def _text_minimums_for_model(model_name: str, platform_name: str = None) -> dict:
    """{field key: smallest accepted length in characters} for one model.

    Read straight off the schema rather than through the constraint build, because a floor has
    no learned counterpart to merge with — nothing in a rejection has ever stated one. See
    _parse_char_minimum for what this is answering.
    """
    out = {}
    for name in (platform_name, model_name):
        props = (schema_for(name) or {}).get('properties') if name else None
        if not isinstance(props, dict):
            continue
        for field, spec in props.items():
            if not isinstance(spec, dict):
                continue
            floor = _parse_char_minimum(spec.get('description') or '')
            if floor:
                out[str(field).lower()] = max(out.get(str(field).lower(), 0), floor)
    return out


def _word_limits_for_model(model_name: str, platform_name: str = None) -> dict:
    """{field_label: max_words} the site has stated for this model. Usually empty.

    Kept beside the character caps rather than folded into them because they are different
    rules and only one of them is what the site actually counted — see _parse_word_limit.
    """
    out = {}
    try:
        for label, c in (_constraints_for_model(model_name, platform_name) or {}).items():
            if isinstance(c, dict) and c.get('max_words'):
                n = int(c['max_words'])
                out[label] = min(out[label], n) if label in out else n
    except Exception:
        pass
    return out


def _model_speaks_its_text():
    """True when this model turns one of its text fields into SPEECH.

    Read from the model's own request schema rather than guessed from its name: a `voice`
    field means the server is generating audio from text, which is the only situation where
    the LENGTH of what we type decides whether the job is even accepted.
    """
    for _key in (RUN.model_name, RUN.platform_name):
        schema = (_MODEL_SCHEMAS or {}).get(_key) if _key else None
        props = (schema or {}).get("properties") or {}
        if any(p.lower() in ("voice", "voice_id", "speaker", "voice_name") for p in props):
            return True
    return False


# ── API-schema-guided field population ───────────────────────────────────────
# The site's /api/models exposes an `inputSchema` (JSON Schema) per model listing
# EVERY input parameter, its UI label (`title`), type, and — for choice fields —
# the exact valid options (`enum`). We use this as authoritative guidance so no
# required dropdown/button-group is ever left blank: most models refuse to
# generate (Create stays disabled, or a server-side default silently overrides
# intent) if any enum field is unselected. 871/1234 models have ≥1 enum field.
_MODEL_SCHEMAS = None    # {platform_name: inputSchema}. None = never loaded; a


                         # populated dict = loaded. A FAILED fetch is never cached
                         # (stays None) so it can be retried — see _load_model_schemas.
_SCHEMA_LOAD_TASK = None  # in-flight asyncio.Task, so a background prefetch and the


                          # first inline caller share ONE fetch instead of racing.


async def _fetch_model_schemas_raw(page):
    """The actual network fetch — returns a {name: inputSchema} dict, empty on any
    failure. Touches NO globals, so it's safe to run as a background task and be
    awaited by multiple callers. Uses the page's own authenticated request context
    (cookies + basic-auth for the active env), env-agnostic via BASE_URL."""
    schemas = {}
    try:
        # 60s (was 15s inline): this endpoint returns ALL ~1100 models and is
        # genuinely slow on a cold first hit — the server answered 200 just AFTER
        # the old 15s cap expired, so the old timeout both failed AND blocked the
        # first model's Create click. Because this now runs in the BACKGROUND at
        # run start (see _start_schema_prefetch), a longer wait costs nothing on
        # the hot path.
        resp = await page.request.get(f"{BASE_URL}/api/models?category=all", timeout=60000)
        if resp.status == 200:
            data = await resp.json()
            arr = data if isinstance(data, list) else (data.get("models") or data.get("data") or [])
            for m in arr:
                nm, sc = m.get("name"), m.get("inputSchema")
                if nm and isinstance(sc, dict):
                    schemas[nm] = sc
            print(f"  Loaded input schemas for {len(schemas)} model(s) from API")
        else:
            print(f"  schema load: /api/models returned {resp.status}")
    except Exception as e:
        # ONE LINE, AND NEVER THE REQUEST. A Playwright request failure carries the request
        # it was making, headers included — and this printed the whole thing, so a run stopped
        # while this fetch was in flight wrote the signed-in session cookie into the console
        # log (seen 2026-09-28; the log is rotated, kept, and attached to bug reports). The
        # first line is the reason; nothing after it is ours to print.
        _why = (str(e).splitlines() or [type(e).__name__])[0][:160]
        if "disposed" in _why.lower():
            print("  schema load skipped — the run was stopped before the site answered")
        else:
            print(f"  schema load failed: {_why}")
    return schemas


def _apply_loaded_schemas(schemas):
    """Cache a successfully-fetched schema map, derive numeric constraints from it,
    and dump it to disk. Only ever called with a NON-empty result, so a failed
    fetch is never cached — the empty result is discarded and retried next call."""
    global _MODEL_SCHEMAS
    _MODEL_SCHEMAS = schemas
    _merge_schema_numeric_constraints()
    # Capture the cheat sheet to disk (once per run) so per-model field
    # intelligence can be pre-baked offline from it. Best-effort; never blocks.
    try:
        _sp = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "model_schemas.json")
        # ONLY WHEN IT ACTUALLY CHANGED, and the comment that used to sit here was wrong about
        # why it was written at all. It said this file is "read at the start of every run".
        # Nothing reads it: schemas are fetched live from /api/models, and the only reader of
        # the FILE anywhere in the project is a test fixture. It is a snapshot kept so per-model
        # field intelligence can be pre-baked offline, which is a real use and worth keeping —
        # but it is 3.77MB, serialised and fsynced on every single run, for a file whose
        # contents almost never differ between them.
        #
        # Comparing first costs a read of a file that is already in the OS cache. Writing costs
        # a multi-megabyte serialise plus a durability barrier. The comparison wins whenever the
        # schemas are unchanged, which is nearly always.
        _existing = None
        try:
            with open(_sp, encoding="utf-8") as _f:
                _existing = json.load(_f)
        except Exception:
            # torn-read-ok: this read decides only whether the write can be SKIPPED. An
            # unreadable file compares unequal, so the answer is "write it", which is exactly
            # what should happen to a file that will not parse. Nothing is preserved from the
            # old contents and nothing is lost by replacing them.
            _existing = None
        if _existing == _MODEL_SCHEMAS:
            print(f"  {len(_MODEL_SCHEMAS)} schemas unchanged — model_schemas.json left alone")
        else:
            # ATOMIC when it does write. A plain truncating write leaves it half-finished if the
            # process is interrupted mid-dump, and the offline tooling that reads it would then
            # be working from a broken snapshot. Temp-then-replace means the file on disk is
            # either the old one or the new one, never neither.
            _env_cfg.atomic_write_json(_sp, _MODEL_SCHEMAS)
            print(f"  Dumped {len(_MODEL_SCHEMAS)} schemas -> model_schemas.json")
    except Exception:
        pass


def _start_schema_prefetch(page):
    """Kick off the cheat-sheet fetch in the BACKGROUND at run start, so it's
    already in hand (or nearly so) by the time the first model needs it — instead
    of stalling that model's Create click on a cold ~15s API call. Idempotent."""
    global _SCHEMA_LOAD_TASK
    if _SCHEMA_LOAD_TASK is None and _MODEL_SCHEMAS is None:
        try:
            _SCHEMA_LOAD_TASK = asyncio.create_task(_fetch_model_schemas_raw(page))
        except Exception:
            _SCHEMA_LOAD_TASK = None


async def _load_model_schemas(page):
    """Return the cached cheat-sheet map ({name: inputSchema}).

    If a background prefetch (_start_schema_prefetch) is in flight, AWAIT it rather
    than starting a duplicate fetch; if it already finished, return the cache
    immediately. A FAILED/empty fetch is NOT cached — it's retried on the next
    call, so one slow first fetch can no longer silently disable the cheat sheet
    for the whole run (the old bug: an empty {} got cached and never retried)."""
    global _SCHEMA_LOAD_TASK
    if _MODEL_SCHEMAS:                        # non-empty cache → done
        return _MODEL_SCHEMAS
    # Await an in-flight background prefetch instead of racing it.
    if _SCHEMA_LOAD_TASK is not None:
        try:
            result = await _SCHEMA_LOAD_TASK
        except Exception:
            result = {}
        _SCHEMA_LOAD_TASK = None
        if result:
            _apply_loaded_schemas(result)
            return _MODEL_SCHEMAS
        # Prefetch came back empty — fall through to an inline retry below.
    # No prefetch (or it failed): fetch inline now.
    result = await _fetch_model_schemas_raw(page)
    if result:
        _apply_loaded_schemas(result)
        return _MODEL_SCHEMAS
    # THE COPY ON DISK, for the same reason schema_for reads it. Returning {} here is not
    # neutral: every caller reads it as "this model publishes no rules", and the prerequisite
    # pass is one of them — Meshy v7 submitted enable_pbr with should_texture off and was
    # refused with "To use advanced rendering, please enable texturing", which is the exact
    # rule its schema states and this function had just answered {} about.
    #
    # Not cached into _MODEL_SCHEMAS, deliberately: the live fetch must still be retried on the
    # next call and must still win when it lands. This only stops a slow network being read as
    # a model with no rules.
    return _schemas_from_disk()


# model name → [{declared: (min, max), min, max, title}] for every numeric schema field.
# Lets an unlabeled on-page slider be matched to the schema field it belongs to by its
# RANGE, which is the only reliable handle when the scanned label is "Slider thumb 1".
_SCHEMA_RANGES_BY_BOUNDS = {}


def _merge_schema_numeric_constraints():
    """Fold the cheat sheet's EXACT numeric bounds (minimum/maximum per field)
    into _MODEL_CONSTRAINTS, which the proactive clamp + slider/number fill
    already consult. This makes numbers land random-but-VALID from an
    authoritative per-model source instead of values parsed out of help text —
    killing "value out of range" false failures. Schema wins on conflict (it's
    the source of truth). Keyed by the field title lowercased, matching the
    on-page label the clamp matches against."""
    global _MODEL_CONSTRAINTS
    if not _MODEL_SCHEMAS:
        return
    if _MODEL_CONSTRAINTS is None:
        _build_constraint_sets()
    added = 0
    for name, schema in _MODEL_SCHEMAS.items():
        props = (schema or {}).get("properties") or {}
        for key, spec in props.items():
            if not isinstance(spec, dict):
                continue
            # An OPTIONAL numeric is anyOf-wrapped ({"anyOf": [{number, min, max}, {null}]})
            # and used to be skipped outright — Sonilo v1.1's start_offset (0–600) is shaped
            # exactly like that, so its slider matched nothing and was randomised to 120s+
            # offsets into ten-second videos (2026-08-24). The numeric member carries the
            # bounds; the wrapper carries the title and description.
            _numspec = spec
            if spec.get("type") not in ("number", "integer"):
                _numspec = next((m for m in (spec.get("anyOf") or [])
                                 if isinstance(m, dict) and m.get("type") in ("number", "integer")),
                                None)
                if _numspec is None:
                    continue
            mn, mx = _numspec.get("minimum"), _numspec.get("maximum")
            # The DESCRIPTION sometimes states a narrower range than the declared bounds,
            # and it is the range the server actually enforces. AI Avatar's num_frames
            # declares 41–251 and defaults to 136, while its description says "Must be
            # between 81 to 129 (inclusive)" — so the control offers, and the default
            # itself is, a value the server will reject. Reading the prose the site wrote
            # about its own field is not guesswork, and it stops us sending numbers that
            # were never going to be accepted.
            _declared = (mn, mx)
            _desc = spec.get("description") or ""
            _rng = re.search(r'between\s+(\d+)\s*(?:to|and|-|–|—)\s*(\d+)', _desc, re.I)
            if _rng:
                _lo, _hi = int(_rng.group(1)), int(_rng.group(2))
                # Only ever NARROWS, and only if it sits inside the declared bounds — prose
                # that disagrees wildly with the schema is more likely misparsed than true.
                if _lo < _hi and (mn is None or _lo >= mn) and (mx is None or _hi <= mx):
                    mn, mx = _lo, _hi
            # Remember the DECLARED bounds alongside the usable ones, so an on-page slider
            # can be matched to this field by its range when its label is useless. AI Avatar's
            # frames slider is scanned only as "Slider thumb 1", so nothing that matches on
            # wording can find it — but its 41–251 range matches this field exactly, and no
            # other slider on that form shares it.
            if _declared[0] is not None and _declared[1] is not None:
                # A value TIED TO THE INPUT VIDEO'S LENGTH ("Start scoring from this offset
                # (seconds) into the video. Requires Start Offset + Duration <= Video
                # Duration.") has no safe random value — we rarely know the picked video's
                # exact length at slider time. The bottom of its range is valid for EVERY
                # video, which is also what a human leaves it at. Consumed by
                # _usable_slider_range. Deliberately narrow phrases: "duration of the
                # generated video" (an OUTPUT length) must not match.
                _ties = bool(re.search(
                    r"into the video|video duration|of the video segment|rest of the video",
                    _desc, re.I))
                _SCHEMA_RANGES_BY_BOUNDS.setdefault(name, []).append(
                    {"declared": _declared, "min": mn, "max": mx,
                     "title": (spec.get("title") or key).strip(),
                     "ties_to_input": _ties})
            if mn is None and mx is None:
                continue
            title = (spec.get("title") or key.replace("_", " ")).strip().lower()
            fields = _MODEL_CONSTRAINTS.setdefault(name, {})
            cur = dict(fields.get(title, {}))
            if mn is not None:
                cur['min'] = mn
            if mx is not None:
                cur['max'] = mx
            fields[title] = cur
            added += 1
    if added:
        print(f"  schema numeric bounds merged into constraints: {added} field(s)")


# The two constraint caches and their reader, moved here with the functions that WRITE
# them. Left in the engine they were a genuine split — writers in this file, definition in
# that one — which is the failure the binding gate exists to catch, and did not until its
# own first check was fixed.
_LEARNED_CONSTRAINTS: dict = None   # {model_name: {field_label_lower: {min,max}}}
_LEARNED_CONSTRAINTS_SAFE = True    # see _MODEL_COSTS_SAFE


_MODEL_CONSTRAINTS: dict = None   # {model_name: {field_label_lower: {min,max}}}


def _constraints_for_model(model_name: str, platform_name: str = None) -> dict:
    if _MODEL_CONSTRAINTS is None:
        _build_constraint_sets()
    # Constraints arrive under TWO different keys: help-tooltip limits are
    # stored under the catalog `name`, schema numeric bounds under the API
    # `platform_name`. For a [TYPE]-suffixed model those differ, so consulting
    # only one key silently dropped half the limits (schema bounds for the
    # whole suffixed-model class). Merge both, with the model-name entry
    # winning on any key collision (tooltip text is the more specific source).
    merged = dict(_MODEL_CONSTRAINTS.get(platform_name, {})) if platform_name else {}
    merged.update(_MODEL_CONSTRAINTS.get(model_name, {}))
    return merged


# ── model_requirements.json smart-list loaded at startup ──────────────────────
# Provides per-model: file_slots (count + type + required), sidebar_buttons,
# sliders (min/max), toggles.  Used by profile_generic and _click_req_buttons.
_MODEL_REQUIREMENTS: dict = {}


def _load_model_requirements():
    global _MODEL_REQUIREMENTS
    req_path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                              "model_requirements.json")
    if _os.path.exists(req_path):
        try:
            with open(req_path, "r", encoding="utf-8") as _f:
                _MODEL_REQUIREMENTS = json.load(_f)
            print(f"  Loaded model_requirements.json: {len(_MODEL_REQUIREMENTS)} models")
        except Exception as _e:
            print(f"  WARNING: could not load model_requirements.json: {_e}")


# ── Accessors, so nothing outside this file ever holds a cache by NAME ───────────────────────
#
# `from oa_model_knowledge import _MODEL_SCHEMAS` binds the dict that existed at import time.
# The loader REPLACES that dict when the fetch lands, so the importer keeps its empty snapshot
# forever and every schema lookup silently misses — the exact failure this whole exercise is
# about, wearing a new hat. The binding gate refuses that import for precisely this reason.
#
# A function call reads the current value every time, so these are safe to import anywhere.

def requirements_for(model_name):
    """The cheat-sheet entry for one model, or {} — read live, never snapshotted.

    _MODEL_REQUIREMENTS is REPLACED wholesale by its loader, so importing the name binds the
    empty dict that existed at import time and every lookup silently misses. Same trap as the
    schema cache beside it; same answer.
    """
    if not _MODEL_REQUIREMENTS:
        _load_model_requirements()
    return (_MODEL_REQUIREMENTS or {}).get(model_name) or {}


def have_schemas():
    """True once the site's model schemas have actually been fetched."""
    return bool(_MODEL_SCHEMAS)


def _schemas_from_disk():
    """The last successful schema fetch, or {} — never raises.

    torn-read-ok: this is a CACHE with a live source. An unreadable or half-written file gives
    {}, which puts the app exactly where it was a moment earlier — knowing nothing until the API
    answers — rather than losing anything: the file is only ever rewritten from a complete fetch
    (see _apply_loaded_schemas, which writes it atomically through environment_config), and the
    live copy replaces whatever this returns as soon as it lands. Nothing is saved back through
    this path, so an empty read cannot propagate into the file.
    """
    try:
        p = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "model_schemas.json")
        if not _os.path.exists(p):
            return {}
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and d else {}
    except Exception:
        return {}


def schema_for(model_name):
    """The site's published schema for one model, or {} — read live, never snapshotted.

    Keyed by the model's PLATFORM name (the one the site shows), not our internal catalog name
    with its [T2V]/[I2I] suffix. Callers that pass the wrong one get {} and no error, which is
    the project's most repeated silent bug — so pass RUN.platform_name unless you know better.
    """
    global _MODEL_SCHEMAS
    # THE COPY ON DISK, WHEN THE LIVE FETCH HAS NOT LANDED YET.
    #
    # Every schema-driven rule in the app goes through here, and this returned {} for the whole
    # window between a run starting and the API answering — which is not a small window: the
    # prefetch's own comment calls it "a cold ~15s API call", and a probe measured it still
    # empty after 25 seconds. During it, exclusivity pairs, conditional requirements, invented
    # references, published limits and the style-picker guard ALL quietly decide there is
    # nothing to do, and the model runs as though the site had published nothing.
    #
    # That is exactly the shape of the inconsistency this hunted for a day: Luma Agent - Ray
    # v3.2 [V2V] passed one verification run and failed the next with the same rule, the same
    # build, and no change in between. It was a race with the network.
    #
    # The last successful fetch is already written to model_schemas.json for this purpose. It
    # is a snapshot, so the live copy still replaces it the moment it arrives — this only fills
    # the gap where the alternative is knowing nothing at all.
    if not _MODEL_SCHEMAS:
        _disk = _schemas_from_disk()
        if _disk:
            _MODEL_SCHEMAS = _disk
            print(f"  schemas: the live fetch has not answered yet — using the {len(_disk)} on "
                  f"disk so the site's published rules still apply")
    return (_MODEL_SCHEMAS or {}).get(model_name) or {}


# ── WHAT THE SCHEMA SAYS ABOUT FIELDS THAT DEPEND ON OTHER FIELDS ────────────────────────
#
# FORTY-SEVEN MODELS PUBLISH A CONDITIONAL REQUIREMENT and nothing read one. The site writes
# them in its own field descriptions, in six shapes, all of them plain English:
#
#     "Required when multi_prompt is provided."                    Kling Video v3 [Pro]
#     "Required if image_url is not provided."                     LTX v2
#     "Required when alpha_mode is \"custom\" or \"select\"."      Beeble SwitchX
#     "Target camera pose ... (required when camera='target')."    Lightx Recamera
#     "Required when is_instrumental is false."                    Minimax Music v2.5
#     "Required when audio_url is not provided."                   HeyGen Avatar 5
#
# Lightx Recamera failed all three attempts of two separate runs on the fourth of those, with
# the answer sitting in its own schema: "To use the 'target' camera, please also provide a
# 'target_pose'." The site said it twice — once in the schema before we submitted, once in
# the rejection afterwards — and neither was read.
_NAME_RE = r"[`'\"‘“]?([A-Za-z_][A-Za-z0-9_]{1,39})[`'\"’”]?"
_VAL_RE = r"[`'\"‘“]([^`'\"’”]{1,40})[`'\"’”]|([A-Za-z0-9_.]+)"
_COND_PROVIDED = re.compile(rf"required\s+(?:when|if)\s+{_NAME_RE}\s+is\s+(not\s+)?provided",
                             re.I)
_COND_EQUALS = re.compile(rf"required\s+(?:when|if)\s+{_NAME_RE}\s*(?:is|=|==)\s*(?:{_VAL_RE})",
                           re.I)


def _conditions_in(description):
    """[(trigger_field, kind, values)] for one description. kind: provided|absent|equals."""
    d = (description or "").replace("``", "'").replace("`", "'")
    out = [(m.group(1), "absent" if m.group(2) else "provided", [])
           for m in _COND_PROVIDED.finditer(d)]
    if out:
        return out
    m = _COND_EQUALS.search(d)
    if not m:
        return []
    vals = [v for v in (m.group(2), m.group(3)) if v]
    # "...is "custom" or "select"" — the alternation continues past the first match.
    tail = d[m.end():m.end() + 90]
    vals += re.findall(r"or\s+[`'\"‘“]([^`'\"’”]{1,30})[`'\"’”]",
                        tail, re.I)
    vals += re.findall(r"\bor\s+(true|false|[a-z0-9_.]+)\b", tail, re.I)
    return [(m.group(1), "equals", [v for v in vals[:6] if v.lower() not in ("and", "the")])]


_COND_FOR_VALUES = re.compile(
    r"required\s+for\s+((?:[a-z0-9_.]+)(?:\s*[/,]\s*|\s+or\s+)(?:[a-z0-9_.]+)"
    r"(?:\s*[/,]\s*[a-z0-9_.]+)*)", re.I)


def _conditions_naming_only_values(description):
    """[(None, 'equals', values)] for "required for ref/hdr" — the trigger is left open.

    A THIRD WORDING, and the one that names no field at all. Lightx Relight publishes

        relit_cond_img_url: "URL of conditioning image (required for ref/hdr)"

    and failed on exactly it: "relight_condition_image_url is required when
    relight_condition_type is 'ref', 'hdr', or 'bg'". The values are enough to find the
    field they belong to — only one property on the model has them in its enum — so the
    trigger is resolved from the schema rather than from the sentence, in
    conditional_requirements_for below."""
    d = (description or "").replace("``", "'").replace("`", "'")
    m = _COND_FOR_VALUES.search(d)
    if not m:
        return []
    vals = [v.strip() for v in re.split(r"\s*[/,]\s*|\s+or\s+", m.group(1)) if v.strip()]
    vals = [v for v in vals if v.lower() not in ("the", "a", "an", "and")]
    return [(None, "equals", vals[:6])] if len(vals) >= 2 else []


# ── TWO FIELDS THAT CANNOT BOTH BE FILLED ────────────────────────────────────────────────────
#
# The other half of the rule already read out of these descriptions. `conditional_requirements_for`
# learned "this field becomes required when that one says X"; this is the same sentence, in the
# same place, saying the opposite — and it was never read, so the app filled both and the site
# refused the whole submission:
#
#   Bytedance - Seed Audio v1.0   image_url:     "…Cannot be combined with audio references."
#   Luma Agent - Ray v3.2 [V2V]   auto_controls: "…Cannot be combined with edit_strength."
#   Auto caption                  font_name_h1:  "Cannot be used with font_file_h1_url."
#
# Each of those was a run failure blamed on something else — Auto caption's read "We couldn't load
# your font. Please verify the font file path", which sends you looking at the file.
#
# WHAT IS DELIBERATELY NOT MATCHED. "Either audio_url or video_url must be provided." is an
# at-least-one rule, not an exclusion — ElevenLabs Dubbing goes on to say "If both are provided,
# video_url takes priority", so filling both is legal there. Only wording that actually forbids
# the pair counts: "not both", "cannot be combined", "cannot be used with", "mutually exclusive".
_EXCLUSIVE_NAMED = re.compile(
    r"(?:cannot|can't|cannot ever|must not)\s+be\s+(?:combined|used)\s+(?:together\s+)?with\s+"
    r"[`'\"]?([a-z0-9_]{3,40})[`'\"]?"
    r"|mutually\s+exclusive\s+with\s+[`'\"]?([a-z0-9_]{3,40})[`'\"]?", re.I)
# "Either prompt or multi_prompt must be provided, but not both." — the pair is named up front and
# the prohibition arrives at the end of the sentence, so both halves have to be seen together.
_EXCLUSIVE_INSTEAD = re.compile(
    r"\b(?:used\s+)?instead\s+of\s+(?:an?\s+|the\s+)?([a-z][a-z ,]{2,50}?)"
    r"(?:\s+reference|\s+input|\.|,|$)", re.I)
_EXCLUSIVE_PAIR = re.compile(
    r"\b(?:either\s+)?[`'\"]?([a-z0-9_]{3,40})[`'\"]?\s+or\s+[`'\"]?([a-z0-9_]{3,40})[`'\"]?"
    r"[^.]{0,80}?\bnot\s+both\b", re.I)


def _the_field_this_names(word, props):
    """Which property a description means by `word` — or None when it cannot be pinned down.

    Exact first. The fuzzy pass exists for prose like "Cannot be combined with audio references",
    where the field is `audio_urls` and no identifier is written at all — and it is deliberately
    only allowed when exactly ONE property matches, because a rule applied to the wrong field
    would clear something the model needed. "…with smart topology or lowpoly" matches nothing and
    is dropped, which is the right outcome for a sentence naming enum values rather than fields.
    """
    word = (word or "").strip().lower().strip("`'\"")
    if not word:
        return None
    for name in props:
        if name.lower() == word:
            return name
    # A SPACE AND AN UNDERSCORE ARE THE SAME SEPARATOR, and treating them as different is why
    # SAM 2 (Seg) could not be repaired: the site writes "bounding box prompt" and the field is
    # `box_prompts`, so every match below failed on the punctuation alone. The site writes prose
    # and the schema writes identifiers; nothing else about them differs here.
    flat = lambda s: re.sub(r'[^a-z0-9]', '', str(s or '').lower())      # noqa: E731
    want = flat(word)
    if want:
        # THREE TIERS, TRIED IN ORDER AND NEVER MERGED. Folded into one list they defeat each
        # other: "box prompt" ends with "prompt", so a single pass matches `prompt`, `prompts`
        # AND `box_prompts`, three candidates where the first tier already had exactly one.
        # Ambiguity is the correct answer only when the MOST precise reading is ambiguous.
        for tier in (
            lambda n: flat(n) == want,                                  # box_prompts
            lambda n: flat(n).rstrip('s') == want.rstrip('s'),          # "one prompt" of prompts
            lambda n: want.rstrip('s').endswith(flat(n).rstrip('s')),   # "bounding box prompt"
        ):
            hit = [n for n in props if tier(n)]
            if len(hit) == 1:
                return hit[0]
            if len(hit) > 1:
                # THE LONGEST NAME IS THE MOST SPECIFIC ONE, and only in the suffix tier does
                # that need saying: "bounding box prompt" ends with `box_prompts` AND with
                # `prompt` and `prompts`, and the site plainly meant the first. Answering
                # "ambiguous" here would leave SAM 2 (Seg) unrepairable over the word "box".
                hit.sort(key=lambda n: len(flat(n)), reverse=True)
                if len(flat(hit[0])) > len(flat(hit[1])):
                    return hit[0]
                break     # a genuine tie; a looser tier cannot resolve what this could not
    stem = word.rstrip("s")
    if len(stem) < 4:
        return None
    hits = [n for n in props if stem in n.lower()]
    return hits[0] if len(hits) == 1 else None


def fields_that_cannot_be_combined(model_name):
    """[(keep, clear)] pairs for one model, from its own schema. Empty for most models.

    ORDERED, and the order is the rule: the field whose description states the prohibition is
    kept, and the field it names is the one cleared. Either choice satisfies the site, so this
    picks the deterministic one — a coin toss would make the same model behave differently on
    two runs and turn a reproducible failure into an intermittent one.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    pairs, seen = [], set()

    def _add(keep, clear):
        if not keep or not clear or keep == clear:
            return
        key = tuple(sorted((keep, clear)))
        if key in seen:
            return
        seen.add(key)
        pairs.append((keep, clear))

    for name, spec in props.items():
        if not isinstance(spec, dict):
            continue
        desc = (spec.get('description') or '').replace('``', '`')
        if not desc:
            continue
        # "INSTEAD OF" REVERSES WHICH SIDE GOES. Mirage - Avatar X (Reference) says it on
        # `avatar`: "Stock visual that can be used instead of an image or video reference." That
        # is not "these two conflict" — it is "I am the alternative to those", so when a
        # reference IS supplied the avatar is the redundant one, and we sent all three:
        #     avatar: "Jasmine" + image_reference_url + video_reference_url + audio_url
        #     -> "Please check that you're only entering the necessary information in each field"
        # Every other wording here keeps the field that carries the sentence; this one drops it.
        for m in _EXCLUSIVE_INSTEAD.finditer(desc):
            for word in re.split(r",|\bor\b|\band\b", m.group(1)):
                other = _the_field_this_names(word, props)
                if other and other != name:
                    _add(other, name)
        for m in _EXCLUSIVE_NAMED.finditer(desc):
            _add(name, _the_field_this_names(m.group(1) or m.group(2), props))
        for m in _EXCLUSIVE_PAIR.finditer(desc):
            a = _the_field_this_names(m.group(1), props)
            b = _the_field_this_names(m.group(2), props)
            # The field whose own description carries the sentence is the one kept, whichever
            # side of the "or" it happens to sit on.
            if a == name or b == name:
                _add(name, b if a == name else a)
            else:
                _add(a, b)
    # AND THE PAIRS A REJECTION TAUGHT US, for the models whose schema never states the rule.
    # Same shape, same consumer: the pre-Create pass that empties one side does not need to
    # know which source a pair came from. See remember_fields_that_conflict.
    try:
        for _label, _c in (_load_learned_constraints().get(model_name) or {}).items():
            if not isinstance(_c, dict) or not _c.get('conflicts_with'):
                continue
            # FALLING BACK TO THE STORED NAME, for the reason the pair was accepted in the
            # first place: on Wan v2.7 [I2V] neither `image_url` nor `video_url` is in the
            # schema we hold, and resolving them to None here would throw the lesson away at
            # the last step. The consumer finds its control by label, so an unresolvable name
            # costs a no-op.
            _keep = _the_field_this_names(_label, props) or _label
            for _other in _c['conflicts_with']:
                _add(_keep, _the_field_this_names(_other, props) or _other)
    except Exception:
        pass
    # A CHOICE CANNOT BE EMPTIED; A BOX CAN. Whichever side the sentence puts first, the pair
    # is only useful if the side we are told to CLEAR is one that can actually be cleared —
    # and a dropdown of twenty-five stock avatars has no blank member to select.
    #
    # Mirage - Avatar X (Reference) is where this showed. Its `avatar` says it "can be used
    # instead of an image or video reference", so the reference is kept and the avatar cleared
    # — and the avatar is an enum, so nothing could clear it, and the model went on sending an
    # avatar AND two references: "please check that you're only entering information in the
    # designated fields". Either side satisfies the site; only one of them is reachable.
    # AND ONLY WHEN THE SIDE WE WOULD KEEP IS A FILE OR A LINK, which is the narrow case this
    # is known to be true of. Luma Agent - Ray v3.2 pairs `auto_controls` with `edit_strength`,
    # and edit_strength is an enum too — but auto_controls is a switch, which turns off
    # perfectly well, so there is nothing unreachable about that pair and flipping it would
    # change a model that works. A media slot and a URL box are the two shapes that always
    # empty, so they are the two this trusts.
    _flipped = []
    for _keep, _clear in pairs:
        _cs = props.get(_clear) if isinstance(props, dict) else None
        _clear_is_choice = isinstance(_cs, dict) and bool(the_enum_a_field_publishes(_cs))
        _keep_is_clearable = (str(_keep).lower().endswith(('_url', '_urls'))
                              or bool(the_kind_of_media_a_field_takes(model_name, _keep)))
        if _clear_is_choice and _keep_is_clearable:
            _flipped.append((_clear, _keep))
        else:
            _flipped.append((_keep, _clear))
    return _flipped


_MEANS_ALREADY_EXISTS = re.compile(
    r"\bID of an existing\b|\bexisting\s+\w+\s+(?:style|model|dataset|job|preset)\b"
    # OR A FILE ANOTHER ENDPOINT HAS TO MAKE FIRST, which is the same situation wearing a
    # different noun. Qwen 3 TTS (Speech) publishes:
    #
    #   speaker_voice_embedding_file_url — "URL to a speaker embedding file in safetensors
    #   format, from `otoy-studio/qwen-3-tts/clone-voice/0.6b` endpoint"
    #
    # It is optional and the model runs perfectly well on its text plus one of nine named
    # voices. But the field's name carries the word "voice", so the file-type reader called it
    # an AUDIO slot and the app uploaded a recording into it — and the site answered exactly
    # that: "Failed to load the speaker embedding. Please ensure the file is in safetensors
    # format." Four Qwen models, every attempt of every run.
    #
    # There is no audio clip, and no file of ours at all, that could be right: the value has to
    # be the OUTPUT of a different model. Blank is the only honest answer, same as a style ID.
    r"|\bfrom\s+`?[\w/.-]+`?\s+endpoint\b|\boutput (?:of|from) the\b[^.]{0,40}\bendpoint\b",
    re.I)


def fields_that_must_reference_something_real(model_name):
    """Optional fields holding an ID of something that must already exist. Leave them empty.

    Four Recraft v4 models failed three attempts each on "The style ID provided is incorrect.
    Please use a valid 36-character..." because the app wrote a word into `style_id`. Its schema
    says `"format": "uuid4"` and its description says "The ID of an existing V4 custom style" —
    so there is no value the app could invent that would be right. A random UUID is the correct
    SHAPE and still names nothing, which buys a different rejection rather than a success.

    Blank is the honest answer: the field is optional and nullable, and empty means "use the
    default style", which is exactly what a person without a saved custom style would send.

    REQUIRED fields are never returned. If a model genuinely cannot run without an ID we do not
    have, that has to fail visibly and be reported — quietly blanking it would turn a real
    finding into a silent skip.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return []
    required = set((schema_for(model_name) or {}).get('required') or [])
    out = []
    for name, spec in props.items():
        if not isinstance(spec, dict) or name in required:
            continue
        members = [spec] + [m for m in (spec.get('anyOf') or []) + (spec.get('oneOf') or [])
                            if isinstance(m, dict)]
        by_format = any(str(m.get('format') or '').lower().startswith('uuid') for m in members)
        by_words = bool(_MEANS_ALREADY_EXISTS.search(spec.get('description') or ''))
        if by_format or by_words:
            out.append(name)
    return out


_VALUES_IN_PROSE = re.compile(
    # "Choose one in 'Arial','Standard'…" — the field says which words it takes.
    #
    # A FEW WORDS MAY SIT BETWEEN THE INVITATION AND THE LIST, which is how the site actually
    # writes it when it is REFUSING something rather than describing a field:
    #     "Please choose from the available options, like "warm", "cool", or "monochrome"."
    # Ten of those went unread across the run logs because this demanded the quotes come
    # straight after "choose from". The gap is capped and may not contain a quote, so the
    # trigger still has to belong to the list it introduces.
    r"(?:choose one in|choose from|must be one of|one of|options are|such as|like)"
    r"[^'\"]{0,40}?\s*:?\s*"
    r"((?:['\"][^'\"]{1,30}['\"]\s*,?\s*(?:or\s*)?){2,})"
    # "Can be a string ('top', 'center', 'bottom') or a float" — the same information in
    # parentheses, which is how Auto caption writes top_align and left_align. The app wrote a
    # speech phrase into both and the model refused the whole submission.
    r"|(?:can be|either|accepts?|valid values?(?:\s+are)?)\b[^.]{0,40}?"
    r"\(\s*((?:['\"][^'\"]{1,30}['\"]\s*,?\s*(?:or\s*)?){2,})\)", re.I)


# "e.g., 'chair', 'lamp'" — a field showing what a GOOD value looks like, which is not the same
# thing as listing every allowed one. Kept apart from _VALUES_IN_PROSE for exactly that reason:
# 22 fields in the catalogue publish one of these, and treating examples as the permitted set
# would quietly narrow every one of them, including bitrates and voice instructions that work.
_EXAMPLES_IN_PROSE = re.compile(
    r"e\.?g\.?[,:]?\s*\(?\s*((?:['\"][^'\"]{1,40}['\"]\s*,?\s*(?:or\s*)?){1,})\)?", re.I)


# "Format like so: {'x':100, 'y':100, 'type':'positive/negative'}" — a field stating the SHAPE
# of each entry rather than a value. Two models in the catalogue do this (Bria's two keypoint
# erasers) and both were refused every attempt with "The key points you provided are not in a
# valid JSON format", because the app wrote a sentence of prose into a field that publishes its
# own answer.
_SHAPE_IN_PROSE = re.compile(r"format\s+like\s+so\s*:?\s*(\{[^{}]{3,120}\})", re.I)


def _schema_file_media_type(key, spec):
    """Media type of a REQUIRED schema file-input property ('image'|'video'|
    'audio'), or None if it isn't a file input. File inputs are URL/file-named
    string props: image_url, audio_url, video_url, reference_image, mask_url…
    A plain 'prompt'/'text' required field returns None (not a file)."""
    name = (key or '').lower()
    if not any(w in name for w in ('url', 'file', 'image', 'audio', 'video', 'mask', 'img')):
        return None
    # A FIELD THAT SAYS IT IS WORDS IS NEVER A FILE. The name test above passes on any field
    # carrying one of those words anywhere in it, and Void Video (Inpainting) has `mask_prompt`
    # — "Text description of what should be masked in the input video" — which came back as an
    # IMAGE slot. Same shape as the num_images trap the type guard below was written for, but
    # a step earlier: prompt/text/description/caption/label name a thing that is typed.
    if any(w in name for w in ('prompt', 'text', 'description', 'caption', 'label')):
        return None
    # NOR IS A FIELD THAT NAMES A FORMAT NO MEDIA POOL HOLDS.
    #
    # Qwen 3 TTS (Speech) has `speaker_voice_embedding_file_url` — "a speaker embedding file in
    # safetensors format, from the clone-voice endpoint". The name carries "voice", so this
    # answered 'audio' and the app UPLOADED A RECORDING into it, every attempt of every run:
    # "Failed to load the speaker embedding. Please ensure the file is in safetensors format."
    #
    # Blanking it was tried first and could not work, and the app said so itself once the
    # exclusivity pass learned to report a failure: "nothing here could clear 'Speaker Voice
    # Embedding File Url'". It is a SLOT, and a text-clear cannot empty a slot. The cure has to
    # be earlier — not calling it media at all, so nothing ever puts a file there.
    #
    # NARROW ON PURPOSE. Only these two words, not every unusual format: Krea v2 Trainer's
    # `images_data_url` is "a .zip archive of training images" and is correctly handled as an
    # image dataset, with a pool of its own. Matching .zip here would break that.
    if _describes_a_format_no_pool_holds(spec):
        return None
    # TYPE GUARD: a file input is always an untyped/string URL prop. A field
    # whose NAME merely contains "image"/"mask"/etc. but whose schema TYPE is
    # numeric/boolean/enum — num_images, image_strength, image_guidance_scale,
    # mask_threshold — is NOT a file (confirmed via schema audit 2026-07-14).
    # Without this, "image" being a substring of "num_images" made a plain
    # integer get treated as an image upload: the number default never got
    # set (skipped as "file handled elsewhere"), a spurious upload could fire,
    # and _describe_unfilled_required looked for a nonexistent <input type=file>
    # so it silently omitted the real missing field. Reject typed props here.
    if isinstance(spec, dict):
        # Gather declared types from `type` AND any anyOf/oneOf branches (a
        # nullable number is often `anyOf: [{type:integer},{type:null}]`).
        types = []
        t = spec.get('type')
        types += t if isinstance(t, list) else ([t] if t else [])
        for branch in (spec.get('anyOf') or []) + (spec.get('oneOf') or []):
            if isinstance(branch, dict) and branch.get('type'):
                bt = branch['type']
                types += bt if isinstance(bt, list) else [bt]
        non_null = [tt for tt in types if tt and tt != 'null']
        # Reject when it's an enum, or every non-null branch is a scalar
        # (number/integer/boolean) — those are values, never file uploads.
        if the_enum_a_field_publishes(spec) or (non_null and all(tt in ('number', 'integer', 'boolean') for tt in non_null)):
            return None
    if any(w in name for w in ('audio', 'voice', 'speech', 'sound')):
        return 'audio'
    if any(w in name for w in ('video', 'footage', 'clip')):
        return 'video'
    if any(w in name for w in ('image', 'img', 'mask', 'photo', 'picture')):
        return 'image'
    return None


def the_shape_a_field_publishes(model_name):
    """{field: the literal entry shape its own description shows}."""
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return {}
    out = {}
    for name, spec in props.items():
        if not isinstance(spec, dict):
            continue
        m = _SHAPE_IN_PROSE.search(spec.get('description') or '')
        if m:
            out[name] = m.group(1).strip()
    return out


def _declares_an_array(spec):
    """Is this property an array, INCLUDING when it says so from inside anyOf/oneOf?

    A NULLABLE ARRAY DOES NOT SAY `type: array` AT THE TOP LEVEL. Bria - Fibo Edit v1.5's
    `image_urls` is published as

        anyOf: [{items: {type: string}, type: array}, {type: null}]

    so a plain `spec.get('type') != 'array'` skipped it, the row filler never ran for it, and
    the site went on answering "A reference image is required: pass image_url, or image_urls
    with 1-4 images" for four runs. _schema_file_media_type learned this exact lesson about
    nullable NUMBERS and wrote it down twenty lines from here; nothing carried it across."""
    if not isinstance(spec, dict):
        return False
    t = spec.get('type')
    if t == 'array' or (isinstance(t, list) and 'array' in t):
        return True
    for branch in (spec.get('anyOf') or []) + (spec.get('oneOf') or []):
        if isinstance(branch, dict):
            bt = branch.get('type')
            if bt == 'array' or (isinstance(bt, list) and 'array' in bt):
                return True
    return False


def the_entries_a_field_publishes(model_name):
    """{field: [its own example entries, verbatim]} — the site's answer, not ours.

    THE PROSE IS A SKETCH; `examples` IS THE ANSWER. The keypoint field says "Format like so:
    {'x':100, 'y':100, 'type':'positive/negative'}" and, in a key nothing read, carries a
    working pair beside it:

        ["{'x': 765, 'y': 344, 'type': 'positive'}", "{'x': 200, 'y': 200, 'type': 'negative'}"]

    Six live runs were spent re-deriving that pair from the sentence and arguing with the
    refusal about quote style — while the field had been publishing the exact strings the whole
    time. Where a field states its own examples they are used as given, because a value the
    site wrote is not a value we can improve on."""
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return {}
    out = {}
    for name, spec in props.items():
        if not isinstance(spec, dict) or not _declares_an_array(spec):
            continue
        for ex in (spec.get('examples') or []):
            # `examples` is a list OF examples, and one example of an array field is a list.
            rows = [str(e) for e in ex] if isinstance(ex, (list, tuple)) else [str(ex)]
            rows = [r for r in rows if r.strip()]
            if rows:
                out[name] = rows
                break
    return out


def examples_the_description_offers(model_name):
    """{field: [values the field's own description holds up as examples]}.

    WHAT THIS IS FOR. Sam 3 (3d Objects) was refused with "We couldn't detect any objects.
    Please try a different prompt, provide mask images, or lower the detection threshold" — and
    its schema says the prompt is for auto-segmentation, "e.g., 'chair', 'lamp'". Two words
    naming a thing to find. The app sends a paragraph of scene description, which names nothing
    to segment, so the model looks for the whole sentence and finds none of it.

    An example is a KNOWN-GOOD value, not a permitted set, so nothing consults this while a
    field is working — it is what the repair reaches for after the site says it found nothing.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return {}
    out = {}
    for name, spec in props.items():
        if not isinstance(spec, dict):
            continue
        m = _EXAMPLES_IN_PROSE.search(spec.get('description') or '')
        if not m:
            continue
        vals = [v.strip() for v in re.findall(r"['\"]([^'\"]{1,40})['\"]", m.group(1) or "")]
        vals = [v for v in vals if v]
        if vals:
            out[name] = vals
    return out


def values_the_description_lists(model_name):
    """{field: [allowed values]} for fields that name their options in prose, with no enum.

    Auto caption failed all three attempts on "We couldn't load your font. Please verify the
    font file path and ensure the font is accessible" — which sends you looking at a file. The
    field is `txt_font`, it has no enum, and its description says:

        "Font for generated captions. Choose one in 'Arial','Standard','Garamond',
         'Times New Roman','Georgia', or pass a url to a .ttf file"

    The app wrote something else into it. An enum would have been honoured by the existing
    selection pass; the same information written as a sentence was invisible.

    Only ONE field in the whole 1,170-model catalogue does this today, which is exactly why it
    was never noticed and exactly why it is worth reading rather than special-casing the model:
    the next one costs nothing.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return {}
    out = {}
    for name, spec in props.items():
        if not isinstance(spec, dict) or the_enum_a_field_publishes(spec):
            continue                                    # a published enum needs no prose (E13)
        m = _VALUES_IN_PROSE.search(spec.get('description') or '')
        if not m:
            continue
        # Either branch of the pattern can be the one that matched.
        vals = re.findall(r"['\"]([^'\"]{1,30})['\"]", m.group(1) or m.group(2) or "")
        if len(vals) >= 2:
            out[name] = vals
    return out


# "…choose webm_vp9, mov_proresks, or mkv_vp9 as your output format…" — the values first, then
# the field they belong to. Both halves are in the sentence, and neither was being read.
_OFFERS_THEN_FIELD = re.compile(
    r"\b(?:choose|use|select|pick|set(?:\s+it)?\s+to)\s+"
    r"((?:[`'\"]?[\w .-]{1,28}[`'\"]?\s*,\s*)+(?:or\s+)?[`'\"]?[\w .-]{1,28}[`'\"]?)"
    r"\s+as\s+(?:your|the)\s+([a-z][a-z ._-]{2,30})", re.I)
# "…use simple text like \"blue\" or \"warm colors,\"…" — quoted examples, no field named here
# (field_the_message_names finds it separately from "The color scheme you entered…").
_OFFERS_EXAMPLES = re.compile(
    # The separator between two quoted values can be a comma, "or", "and", or a comma AND one
    # of those — "'silence', or 'remap'". Allowing only one of them dropped the last value of
    # every list the site writes that way.
    r"\b(?:like|such as|for example|e\.g\.?|options are|choose from)\s*:?\s*"
    r"((?:[`'\"][^`'\"]{1,28}[`'\"]\s*,?\s*(?:or|and)?\s*){2,})", re.I)

# "…please select a valid image size: 512, 1024, 1536, 1536pro, 1536fast, or 1536profast." —
# the field, a colon, then the values UNQUOTED. Both branches above want quotes somewhere, so
# this message returned nothing at all: no values to choose from and no field to set, which is
# why Hi3D and Hi3D (Multi-view) spent all three attempts resending the same refused value while
# the site was listing the acceptable ones in the very sentence that refused it.
_OFFERS_AFTER_COLON = re.compile(
    r"\b(?:select|choose|use|pick|specify)\s+(?:one of\s+)?(?:a|an|the)?\s*"
    r"(?:valid|supported|available|allowed)?\s*"
    r"([a-z][a-z ._-]{2,30}?)\s*:\s*"
    r"((?:[\w.:%-]{1,28}\s*,\s*)+(?:or\s+)?[\w.:%-]{1,28})", re.I)

# "…resolution '1536fast' is not supported by model 'scene-portraitv2.1'; supported values:
# 1536profast, 1536pro" — a bare list behind a label, with no verb anywhere near it. Every
# pattern above wants a "choose"/"select"/"use" first, so Hi3D (Multi-view) offered its answer
# in full and nothing could read it. The site writes this form constantly.
#
# The FIELD comes from the front of the same sentence, which names it before quoting the value
# it refused, so both halves of the cure are in one line.
_OFFERS_BARE_LIST = re.compile(
    r"\b(?:supported|valid|allowed|accepted|permitted|possible)\s+(?:values?|options?)\s*"
    r"(?:are\s*)?[:=]\s*((?:[\w.:%-]{1,28}\s*,\s*)+(?:or\s+)?[\w.:%-]{1,28})", re.I)
# "resolution '1536fast' is not supported" — the field, then the value it turned down.
_FIELD_BEFORE_REFUSED_VALUE = re.compile(
    r"\b([a-z][a-z0-9 _-]{2,28}?)\s+[`'\"]([^`'\"]{1,28})[`'\"]\s+is\s+(?:not\s+)?"
    r"(?:supported|valid|allowed|accepted|recognised|recognized)", re.I)

# Where a field name runs on into the rest of the sentence — "…as your output format to enable
# transparency" — the name ends at the first of these. Without it the field is never matched
# against anything on the page.
_FIELD_RUNS_ON = re.compile(r"\s+(?:to|so|in order|for|which|that|when|and)\b.*$", re.I)


def the_values_the_message_offers(error_text):
    """(field_name_or_None, [values]) the site named as acceptable — or (None, []).

    THE REFUSAL OFTEN CARRIES ITS OWN CURE and the app was reading straight past it. Two from
    one run, both after three identical attempts:

        "We can't create transparent backgrounds with your current settings. Please choose
         webm_vp9, mov_proresks, or mkv_vp9 as your output format to enable transparency."
        "The color scheme you entered isn't valid. Please use simple text like "blue" or
         "warm colors," not complex codes or formats."

    Each names the field AND the values that would have worked. There is an existing healer for
    a quoted value, but it only fires on "must be"/"matches exactly" and finds the field by
    matching the value against a schema enum — neither of these is shaped that way. So they
    classified as UNKNOWN, nothing healed, and all three attempts sent the same wrong thing.

    Returned rather than applied, so the caller decides how to set it — an enum is a button to
    press and a free-text box is something to type, and this cannot know which.
    """
    e = (error_text or "").replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    m = _OFFERS_THEN_FIELD.search(e)
    if m:
        vals = [v.strip().strip("`'\"").strip(" .,;") for v in re.split(r",|\bor\b", m.group(1))]
        vals = [v for v in dict.fromkeys(vals) if v]
        if len(vals) >= 2:
            field = _FIELD_RUNS_ON.sub('', m.group(2).strip()).strip().rstrip('.').strip()
            return (field or None), vals
    m = _OFFERS_AFTER_COLON.search(e)
    if m:
        vals = [v.strip().strip("`'\"").strip(" .,;") for v in re.split(r",|\bor\b", m.group(2))]
        vals = [v for v in dict.fromkeys(vals) if v]
        if len(vals) >= 2:
            field = _FIELD_RUNS_ON.sub('', m.group(1).strip()).strip().rstrip('.').strip()
            return (field or None), vals
    m = _OFFERS_BARE_LIST.search(e)
    if m:
        vals = [v.strip().strip("`'\"").strip(" .,;")
                for v in re.split(r",|\bor\b", m.group(1))]
        vals = [v for v in dict.fromkeys(vals) if v]
        if len(vals) >= 2:
            # The field is named at the FRONT of the same sentence, before the value it refused.
            fm = _FIELD_BEFORE_REFUSED_VALUE.search(e)
            return ((fm.group(1).strip() if fm else None) or None), vals
    m = _OFFERS_EXAMPLES.search(e)
    if m:
        vals = [v.strip(" .,;") for v in re.findall(r"[`'\"]([^`'\"]{1,28})[`'\"]", m.group(1))]
        vals = [v for v in dict.fromkeys(vals) if v]
        if len(vals) >= 2:
            return None, vals          # the field, if any, comes from field_the_message_names
    return None, []


def the_kind_of_media_a_field_takes(model_name, field_name):
    """'image' | 'video' | 'audio' for a field that holds a file — else None.

    The schema marks it: `"_fal_ui_field": "audio"` on the field or on an array's items. Needed
    because a file slot is emptied by pressing its own × with a real mouse, not by writing to
    the input, so the caller has to be told WHICH slot to press."""
    props = (schema_for(model_name) or {}).get('properties') or {}
    spec = props.get(field_name) if isinstance(props, dict) else None
    if not isinstance(spec, dict):
        return None
    places = [spec, spec.get('items') or {}]
    places += [m for m in (spec.get('anyOf') or []) if isinstance(m, dict)]
    for p in places:
        if not isinstance(p, dict):
            continue
        kind = str(p.get('_fal_ui_field') or (p.get('ui') or {}).get('field') or '').lower()
        if kind in ('image', 'video', 'audio'):
            return kind
    low = field_name.lower()
    for kind in ('image', 'video', 'audio'):
        if kind in low:
            return kind
    return None


# "Requires HDR access on the account and a resolution of 720p or 1080p."
# The thing required, then the values it must be one of.
_REQUIRES_A_VALUE = re.compile(
    r"requires?\b[^.]{0,60}?\ba\s+([a-z][a-z _-]{2,24}?)\s+of\s+"
    r"([`'\"]?[\w.:]{1,18}[`'\"]?(?:\s*(?:,|or|and)\s*[`'\"]?[\w.:]{1,18}[`'\"]?)+)", re.I)


def values_a_switch_requires(model_name):
    """[(switch, target_field, [values])] — turning `switch` on forces `target_field` to one.

    The boolean half of this is already read ("Requires enable_rigging to be true"). Luma Agent
    - Ray v3.2 states the other half on `hdr`:

        "Generate an HDR-encoded MP4. Requires HDR access on the account and a resolution of
         720p or 1080p."

    resolution is an enum defaulting to 540p, so switching HDR on and leaving the default is a
    combination the model rejects — "To use HDR, please ensure your video resolution is either
    720p or 1080p", three attempts running, after the app had already turned HDR on at random.

    The target is matched by the noun the sentence uses ("resolution") against the model's own
    fields, and only returned when its enum actually contains the values named — which is what
    stops "requires HDR access on the account" being read as a field.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return []
    out = []
    for name, spec in props.items():
        if not isinstance(spec, dict):
            continue
        m = _REQUIRES_A_VALUE.search(spec.get('description') or '')
        if not m:
            continue
        noun = m.group(1).strip().lower().replace(' ', '_')
        # STRIP THE SENTENCE'S OWN PUNCTUATION. "720p or 1080p." splits to a final "1080p."
        # which matches no enum, so the rule silently lost half its answer — the same full-stop
        # -inside-the-value trap the quoted-value healer already carries a note about.
        vals = [v.strip().strip("`'\"").strip(" .,;:") for v in
                re.split(r",|\bor\b|\band\b", m.group(2))]
        vals = [v for v in dict.fromkeys(vals) if v]
        target = next((n for n in props if noun in n.lower() or n.lower() in noun), None)
        if not target or not vals:
            continue
        enum = the_enum_a_field_publishes(props[target])      # nullable enums included (E13)
        allowed = [v for v in vals if v in enum]
        if allowed:
            out.append((name, target, allowed))
    return out


_FORMAT_TOKEN = re.compile(
    r"\.?\b(jpe?g|png|gif|webp|avif|heic|heif|bmp|tiff?|mp4|mov|webm|mkv|avi|"
    r"mp3|wav|flac|ogg|opus|m4a|aac|glb|gltf|obj|fbx|stl|ply)\b", re.I)
_SAYS_ACCEPTED = re.compile(
    r"\b(support(?:s|ed)?|accept(?:s|ed)?|only|must be|allowed|formats?)\b", re.I)


def formats_the_schema_publishes(model_name):
    """{'image'|'video'|'audio': [ext, ...]} the model states in its own field descriptions.

    The app already learns accepted formats — from a REJECTION, after spending an attempt on
    the wrong file. Twenty-nine models say it up front and nothing read it:

        Kling Video    video_url: "Only .mp4/.mov formats are supported."
        Meshy v7       image_urls: "Supports .jpg, .jpeg, .png formats, and AVIF/HEIF."

    Sam 3 (3d Objects) and Bria - Product Dimensions each failed three attempts on "Please use
    a common image or video format like JPEG, PNG, GIF" while our pool happily offered a .webp.
    The lesson was available before the first attempt; it was simply written in prose.

    Only descriptions that actually talk about formats count — a sentence mentioning ".mp4"
    while describing something else is not a format rule — and a field is only credited to a
    media kind the schema itself marks, so a prompt mentioning "png" cannot narrow the image
    pool.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return {}
    out = {}
    for name, spec in props.items():
        if not isinstance(spec, dict):
            continue
        desc = spec.get('description') or ''
        if not desc or not _SAYS_ACCEPTED.search(desc):
            continue
        kind = the_kind_of_media_a_field_takes(model_name, name)
        if kind not in ('image', 'video', 'audio'):
            continue
        exts = [m.group(1).lower() for m in _FORMAT_TOKEN.finditer(desc)]
        exts = [e for e in dict.fromkeys(exts) if e]
        if exts:
            out.setdefault(kind, [])
            out[kind] += [e for e in exts if e not in out[kind]]
    return out


def the_values_published_for_label(label, model_name=None):
    """The allowed values for the field the site shows as `label` — [] when it publishes none.

    A LOOKUP BY WHAT IS ON SCREEN, because that is all a filler knows. _smart_text_value is
    handed a label, a tooltip and a placeholder and classifies from the words; it has no way to
    ask "does this field have a published set of answers", which outranks any classification.

    Auto caption is what it cost. `txt_font` is described as "Font for generated CAPTIONS.
    Choose one in 'Arial','Standard','Garamond'..." — the classifier's caption rule matched the
    first word and wrote a random prompt into a font field, three runs in a row, and the model
    was refused with "We couldn't use the font you selected."
    """
    name = model_name or RUN.platform_name or RUN.model_name
    want = re.sub(r'[^a-z0-9]', '', str(label or '').lower())
    if not want:
        return []
    props = (schema_for(name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return []
    for field, spec in props.items():
        if not isinstance(spec, dict):
            continue
        shown = the_label_the_site_shows_for(name, field) or field.replace('_', ' ')
        if re.sub(r'[^a-z0-9]', '', shown.lower()) != want:
            continue
        vals = the_enum_a_field_publishes(spec)
        if vals:
            return [str(v) for v in vals if v is not None]
        prose = values_the_description_lists(name).get(field)
        if prose:
            return [str(v) for v in prose]
    return []


def the_enum_a_field_publishes(spec):
    """The allowed values for one schema field, wherever the schema puts them. [] if none.

    A NULLABLE ENUM DOES NOT LOOK LIKE AN ENUM. The site writes an optional choice as

        "avatar": {"default": "Jasmine",
                   "anyOf": [{"enum": ["None", "Ayesha", "Farhan", "Jasmine", ...]},
                             {"type": "null"}]}

    and every reader in the app asked for spec['enum'], which is absent. 287 fields across 273
    models are written that way, and for all of them the app believed the field had no published
    values at all — so the sweep wrote a random word in and the site refused it. Mirage - Avatar
    X is the one that surfaced it: "The avatar you selected could not be processed. Please choose
    an avatar from the provided options", with the options sitting in its own schema.

    One reader, so the next place that needs an enum cannot get this wrong again.
    """
    if not isinstance(spec, dict):
        return []
    direct = spec.get('enum')
    if isinstance(direct, list) and direct:
        return list(direct)
    for member in (spec.get('anyOf') or []) + (spec.get('oneOf') or []):
        if isinstance(member, dict) and isinstance(member.get('enum'), list) and member['enum']:
            return list(member['enum'])
    return []




# {catalogue name: {normalised help text: label the page actually shows}} — built once from the
# tooltips discovery captured off the real pages. None until first use.
_PAGE_LABELS = None
# Below this, a description is too generic to identify a field by ("Random seed for
# reproducibility." appears verbatim on hundreds of models). Matching on one would attach the
# wrong control to the wrong field, which is worse than not matching at all.
_ENOUGH_TO_IDENTIFY = 24


def _build_page_labels():
    """Map each field's published description to the heading the page puts above it.

    THE SCHEMA TITLE IS NOT ALWAYS WHAT THE PAGE SAYS. Bria - Fibo Edit v1.5 publishes
    `image_urls` with the title "Image Urls"; the page heads that control "Image Files", because
    it is an upload slot. So when the site refused the model with "A reference image is required:
    pass image_url, or image_urls with 1-4 images", the repair found the right field, found the
    right example values, and then reported "no control named 'image urls' is on this form" —
    four times, on a form that had the control all along under another name.

    The two halves are already joinable and nobody was joining them: discovery captures each
    tooltip as {label, help} off the live page, and the help text IS the schema's description for
    that field. So the description is the key that turns a schema field into a page heading, for
    every model, without a list of special cases.
    """
    global _PAGE_LABELS
    _PAGE_LABELS = {}
    try:
        data = _env_cfg.read_catalog(_env_cfg.models_file_path())
        for m in (data.get("models", []) if isinstance(data, dict) else data):
            name = m.get("name")
            if not name:
                continue
            by_help = {}
            for tip in (m.get("help_tooltips") or []):
                label = (tip.get("label") or "").strip()
                help_txt = _re_norm(tip.get("help") or "")
                if label and len(help_txt) >= _ENOUGH_TO_IDENTIFY:
                    by_help.setdefault(help_txt, label)
            if by_help:
                _PAGE_LABELS[name] = by_help
    except Exception as _e:
        print(f"  page labels: could not build ({_e})")
    if _PAGE_LABELS:
        print(f"  page labels captured for {len(_PAGE_LABELS)} model(s)")


_PAGE_LABEL_BY_FIELD = {}          # {model name: {field: label}} — resolved once per model


def _page_labels_for_model(model_name):
    """{field: the heading the page shows} for one model, with every ambiguity dropped.

    A WRONG LABEL IS WORSE THAN NO LABEL, and prefix matching alone produces them. Discovery
    stores what the tooltip bubble showed, which is TRUNCATED — so Hunyuan3d v2 (Multi-view)'s
    four view images all captured as "URL of the … view image (PNG/JPEG/W…", and matching each
    description against the first tooltip that shares its prefix mapped `back_image_url` to
    "Front Image File". That does not merely fail: it uploads the back view into the front slot
    and the model generates something wrong from inputs that all look filled.

    So the whole model is resolved together and a pair survives only if it is unambiguous in BOTH
    directions — one tooltip for this field, and this field the only one claiming that tooltip.
    Everything else falls back to the published title, which is what it did before any of this.
    """
    if model_name in _PAGE_LABEL_BY_FIELD:
        return _PAGE_LABEL_BY_FIELD[model_name]
    if _PAGE_LABELS is None:
        _build_page_labels()
    tips = {}
    for key in _name_variants(model_name or ""):
        tips = (_PAGE_LABELS or {}).get(key) or {}
        if tips:
            break
    out = {}
    if tips:
        props = (schema_for(model_name) or {}).get('properties') or {}
        hits = {}
        for field, spec in (props.items() if isinstance(props, dict) else []):
            if not isinstance(spec, dict):
                continue
            want = _re_norm(spec.get('description') or "")
            if len(want) < _ENOUGH_TO_IDENTIFY:
                continue
            # Either may be the prefix of the other — the tooltip is truncated, the description
            # is not. Requiring equality would match almost nothing.
            matched = {label for help_txt, label in tips.items()
                       if want.startswith(help_txt) or help_txt.startswith(want)}
            if len(matched) == 1:
                hits[field] = matched.pop()
        claimed = {}
        for field, label in hits.items():
            claimed.setdefault(label, []).append(field)
        out = {f: lbl for f, lbl in hits.items() if len(claimed[lbl]) == 1}
    _PAGE_LABEL_BY_FIELD[model_name] = out
    return out


def _catalogue_row_for(internal_name):
    """This model's own row in the active environment's catalogue, or {}.

    Keyed by the INTERNAL name — the one carrying the [V2V]/[I2V] suffix — because that is
    the only thing that tells two variants of a shared display name apart. schema_for is keyed
    the other way round on purpose; asked together, they catch a sibling's rule."""
    try:
        data = _env_cfg.read_catalog(_env_cfg.models_file_path())
    except Exception:
        return {}
    for m in data.get("models", []) or []:
        if m.get("name") == internal_name:
            return m
    return {}


def input_flags_from_slots(file_inputs):
    """has_image/video/audio_input, derived from the slots discovery recorded on the form.

    THE TRAINER'S OWN DETECTION WAS WRONG THE SAME WAY 315 TIMES (dev rows, 2026-10-02; 1,066
    across the four catalogues): it set has_image_input from "is there a button saying Browse
    Uploaded", which every picker has whatever kind of file it takes, so video and audio
    models read as image models — Sonilo v1.1 (V2V Music) and Pixelcut - Background Removal
    carried image=True, video=False over a form whose only slot is a required Video File.
    The per-slot list is the reliable source; this is the one derivation, both writers and
    the one reader that steers on a flag use it. An EMPTY list yields all-False, and the
    caller decides whether that means unknown (it usually does: discovery saw no slots, or a
    shape it cannot see)."""
    kinds = {a for fi in (file_inputs or []) for a in ((fi or {}).get("accepts") or [])}
    return {"has_image_input": "image" in kinds,
            "has_video_input": "video" in kinds,
            "has_audio_input": "audio" in kinds}


def file_kinds_the_catalogue_gives(internal_name):
    """{'image', 'video', ...}: the kinds of file slot discovery saw on THIS variant's form.

    Empty when discovery recorded no slots — which is also what a form whose inputs live
    behind an "Add another" button looks like (0 of 1,147 such groups were recorded,
    2026-08-21). So an empty answer means UNKNOWN, never "none", and callers treat it so."""
    row = _catalogue_row_for(internal_name)
    return {a for fi in (row.get("file_inputs") or []) for a in (fi.get("accepts") or [])}


def the_schema_may_belong_to_a_sibling(internal_name):
    """Does a catalogue row of a DIFFERENT type share this model's display name?

    The site publishes one input schema per display name, and 143 display names cover 310
    rows across two or more categories (measured 2026-10-02). For each of those the schema
    describes ONE variant, so a [V2V] row inherits its [I2I] sibling's "image_url is
    required" — which is how XAI - Grok Imagine (Edit) [V2V] was handed an image for its
    only slot, a video one, three attempts running on 2026-09-28. Seventy-five live rows
    carry such a rule for a kind of file their own form has no slot for."""
    row = _catalogue_row_for(internal_name)
    if not row:
        return False
    shown = row.get("platform_name") or row.get("name")
    try:
        data = _env_cfg.read_catalog(_env_cfg.models_file_path())
    except Exception:
        return False
    return any(m.get("name") != internal_name
               and (m.get("platform_name") or m.get("name")) == shown
               and m.get("type") != row.get("type")
               for m in data.get("models", []) or [])


def the_required_files_that_are_a_siblings(internal_name, wanted):
    """Of the (kind, key) files a schema requires, the ones that belong to a SIBLING variant.

    The schema is published per display name (see the_schema_may_belong_to_a_sibling), so a
    required file of a kind this form has no slot for is the sibling's rule, not this form's.
    Empty unless the display name is shared AND discovery saw this form's own slots — an
    empty slot list means UNKNOWN, and unknown drops nothing. XAI - Grok Imagine (Edit)
    [V2V], 2026-09-28: the [I2I] schema's "image_url" sent an image hunting for a slot that
    was never on this form, and it found the video URL box."""
    if not wanted or not the_schema_may_belong_to_a_sibling(internal_name):
        return []
    kinds_here = file_kinds_the_catalogue_gives(internal_name)
    if not kinds_here:
        return []
    return [(t, k) for (t, k) in wanted if t not in kinds_here]


def the_label_the_site_shows_for(model_name, field_name):
    """The heading a schema field appears under on the page, or '' when nothing says.

    The schema carries a title: `image_url` publishes `"title": "Image URL"`. Deriving one
    instead — underscores to spaces, title case — gets `Image Url`, and the site writes
    `Image URL`, so the published title beats anything computed here.

    BUT WHAT THE PAGE ACTUALLY SHOWS BEATS THE TITLE, because that is the string every control
    lookup matches against and the two do disagree — see _build_page_labels. Only ever a real
    heading captured off the real page, so where discovery has nothing to say this falls back to
    exactly the previous behaviour.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    spec = props.get(field_name) if isinstance(props, dict) else None
    if not isinstance(spec, dict):
        return ''
    return _page_labels_for_model(model_name).get(field_name) or spec.get('title') or ''


def conditional_requirements_for(model_name):
    """{field_name: [(trigger, kind, values)]} for one model, from its own schema.

    Empty for a model that publishes none, which is most of them. Read fresh from the live
    schema cache rather than snapshotted, for the same reason schema_for is."""
    props = (schema_for(model_name) or {}).get('properties') or {}
    out = {}
    if not isinstance(props, dict):
        return out
    # WHICH FIELD OWNS A SET OF VALUES, for the wording that names values and no field.
    # Only a property whose own enum holds them can be the one being talked about, and an
    # enum that holds ALL of them is a better answer than one holding some.
    def _owner_of(values):
        want = {str(v).lower() for v in values}
        best, best_n = None, 0
        for _n, _s in props.items():
            if not isinstance(_s, dict):
                continue
            _enum = the_enum_a_field_publishes(_s)      # the one reader, not a third walk (E13)
            hits = len(want & {str(e).lower() for e in _enum})
            if hits > best_n:
                best, best_n = _n, hits
        return best if best_n >= 2 else None

    for name, spec in props.items():
        if not isinstance(spec, dict):
            continue
        desc = spec.get('description') or ''
        conds = _conditions_in(desc)
        if not conds:
            for _t, _k, _v in _conditions_naming_only_values(desc):
                _owner = _owner_of(_v)
                if _owner and _owner != name:
                    conds = [(_owner, _k, _v)]
        if conds:
            out[name] = conds
    return out


def _as_real_json(value):
    """Turn a published example's Python-style pieces into ones a JSON parser accepts.

    Bria - Eraser (Keypoints) requires `keypoints` and publishes it as

        [["{'x': 765, 'y': 344, 'type': 'positive'}", "{'x': 200, 'y': 400, …}"]]

    — a list of STRINGS, each a dict written with single quotes, which is Python and is not
    JSON. Pasting the site's own example in verbatim earns "The key points you provided are not
    in a valid JSON format. Please ensure they are structured correctly with proper syntax like
    {\"key\": \"value\"}", which is the site asking for double quotes and handing out single
    ones. Two models publish keypoints that way and both failed every attempt on it.

    Only a string that really parses as a Python literal AND is a dict or list is converted;
    anything else is returned untouched, so a value that merely contains an apostrophe is safe.
    """
    if isinstance(value, list):
        return [_as_real_json(v) for v in value]
    if isinstance(value, dict):
        return {k: _as_real_json(v) for k, v in value.items()}
    if isinstance(value, str) and value.strip()[:1] in "{[":
        try:
            parsed = _ast.literal_eval(value)
        except (ValueError, SyntaxError):
            return value
        if isinstance(parsed, (dict, list)):
            return _as_real_json(parsed)
    return value


def the_value_the_schema_publishes_for(model_name, field_name):
    """A value this field would accept, taken from its own schema, or None.

    IN THE ORDER THE SITE VOUCHES FOR THEM. An `examples` entry is media or a value the
    author shipped to demonstrate the field, so it is the strongest; a `default` is what the
    site itself uses when we say nothing; an `enum` member is at least guaranteed legal.

    An array or object comes back as JSON text, because that is what the box on the page
    holds — Lightx Recamera's target_pose is published as [10, -15, 0.2, 0, 0] and its
    control is a text field."""
    props = (schema_for(model_name) or {}).get('properties') or {}
    spec = props.get(field_name) if isinstance(props, dict) else None
    if not isinstance(spec, dict):
        return None
    for key in ('examples', 'default', 'enum'):
        v = spec.get(key)
        if v is None:
            continue
        if key in ('examples', 'enum'):
            if not isinstance(v, list) or not v:
                continue
            v = v[0]
        # A LIST OF LINKS IS NOT ONE VALUE, and JSON is the wrong shape for a box that holds a
        # link. Bria - Fibo Edit v1.5 publishes `image_urls` with the example
        #
        #     [["https://…126_1.jpg", "https://…126_2.jpg"]]
        #
        # and once the repair could finally find that control (it is headed "Image Files", not
        # "Image Urls"), it pasted the array in verbatim, brackets and quotes and all, into a box
        # that wanted one URL. The site went on saying a reference image was required.
        #
        # The distinction is what the elements ARE, not that it is a list: Lightx Recamera's
        # `target_pose` is published as [10, -15, 0.2, 0, 0] and its control really is one text
        # box holding that whole array, which is why the JSON below exists and stays.
        if isinstance(v, list) and v and all(
                isinstance(x, str) and x.strip().lower().startswith(('http://', 'https://'))
                for x in v):
            return v[0]
        if isinstance(v, (dict, list)):
            return json.dumps(_as_real_json(v))
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float, str)) and str(v).strip():
            return v
    return None

# ─────────────────────────────────────────────────────────────────────────────────────────────
# WHAT THE SITE TAUGHT US BY REJECTING A GENERATION
#
# THIS CODE MOVED HERE TO BREAK A CYCLE, and the cycle is worth describing because the shape
# recurs. It lived in oa_form_prefill, and oa_learning reached UP to it with a deferred import
# buried 500 lines into a function — the tell-tale of a circular import worked around rather
# than resolved. That single back-edge, with two more like it in oa_media_pools, welded seven
# modules into one strongly-connected component: form_prefill, learning, media_pools, profiles,
# randomize, upload and widgets could not be loaded, read, tested or reasoned about in any
# order, because every one of them transitively depended on all the others.
#
# The split that fixes it is the one the code was already making by accident. Prerequisite
# handling has two halves: reading a rejection and remembering what it said, which is pure
# knowledge and touches nothing; and flipping the switch on a live form, which needs the page.
# The knowledge half is here, next to the store it reads and writes — the lazy
# `from oa_model_knowledge import _save_learned_constraint` these functions used to carry is a
# plain call now. The page half stayed in oa_form_prefill and imports these by name.
#
# _name_variants and _clean_setting_name came with them rather than being left behind: a helper
# stranded in the module its callers just left is this project's most repeated refactoring bug,
# and it fails as a NameError at runtime, in a browser, halfway through a real run.
# ─────────────────────────────────────────────────────────────────────────────────────────────


def parse_prerequisite_from_error(error_text):
    """Read a rejection that names a switch we should have turned on. → (trigger, needs).

    THREE MODELS HAVE NOW SAID THIS, in three different sentences:

        "To use advanced lighting (PBR), please ensure texturing is also enabled."
        "To use animation, you must also enable rigging. Please turn on both the animation
         and rigging options in your settings."
        "Requires should_texture to be true."   (this one in a field description, not an error)

    Hardcoding the pairs means fixing the third one after it fails, then the fourth. The site
    states the rule plainly every time it rejects us, so the rejection is the lesson: read the
    pair out of it, apply it now, and remember it so the next run gets it right first time.

    Returns (trigger, needs) — the setting we had on, and the one it depends on — or None.
    Deliberately conservative: an unrecognised sentence yields nothing rather than a guess,
    because turning on the wrong switch changes what the run is testing."""
    if not error_text:
        return None
    t = " ".join(str(error_text).split())
    PATTERNS = (
        # "To use animation, you must also enable rigging"
        r"to use (?P<trigger>[^,.]{2,40}?)[,.]?\s*(?:you must|please)\s*(?:also\s*)?"
        r"(?:enable|turn on|ensure)\s+(?P<needs>[a-z][a-z0-9 _-]{1,30})",
        # "To use X, please ensure texturing is also enabled"
        r"to use (?P<trigger>[^,.]{2,40}?)[,.]?\s*please ensure\s+(?P<needs>[a-z][a-z0-9 _-]{1,30})"
        r"\s+is\s+(?:also\s+)?enabled",
        # "Animation requires rigging to be enabled/true"
        r"(?P<trigger>[a-z][a-z0-9 _-]{1,30})\s+requires\s+(?P<needs>[a-z][a-z0-9 _-]{1,30})"
        r"\s+to be (?:enabled|true|on)",
        # "Rigging must be enabled to use animation"  (stated the other way round)
        r"(?P<needs>[a-z][a-z0-9 _-]{1,30})\s+must be (?:enabled|true|on)\s+to use\s+"
        r"(?P<trigger>[a-z][a-z0-9 _-]{1,30})",
    )
    for pat in PATTERNS:
        m = re.search(pat, t, re.I)
        if not m:
            continue
        trigger = _clean_setting_name(m.group("trigger"))
        needs = _clean_setting_name(m.group("needs"))
        if needs and trigger and needs != trigger:
            return (trigger, needs)
    return None


def _clean_setting_name(s):
    """A setting's name as the site writes it in prose, reduced to something matchable.

    The site's prose and its switch labels do not agree: it says "texturing" for a switch
    called "Should Texture", and "advanced lighting (PBR)" for one called "Enable Pbr". So the
    word is stripped of decoration and cut back to its root — 'texturing' → 'textur',
    'animation' → 'animat', 'rigging' → 'rigg' — which then matches the label as a substring
    whichever way round the site chose to word it."""
    if not s:
        return ""
    s = str(s).strip().lower()
    # A name in prose runs on into the rest of the sentence — "ensure texturing is also
    # enabled" hands back "texturing is also enabled". Cut at the first word that cannot be
    # part of a setting's name.
    s = re.split(r"\b(?:is|are|was|be|to|and|or|in|for|when|which|that|also|must|should)\b",
                  s, maxsplit=1)[0]
    # AND THE WORD AFTER THE NAME, which the split above cannot reach because it is not a
    # joining word. The live wording changed under us: the sentence this was written for was
    #
    #     "To use advanced lighting (PBR), please ensure texturing is also enabled."
    #
    # which stops dead at 'is'. What the site says now is
    #
    #     "To use Physically Based Rendering (PBR), please enable texturing first."
    #
    # and 'first' is not a joining word, so the setting's name came back as 'texturing first'
    # and then, with the spaces stripped, as 'texturingfirst'. That is a switch label that
    # exists on no form ever made, so the pair was learned, written down, and could never be
    # matched against anything - Meshy v5 (Multi) failed the same way three times in one run
    # and never recovered, with the mechanism that exists to prevent it working exactly as
    # designed on a sentence one word longer than the one it was tested on.
    #
    # These are adverbs a site adds to be helpful, not parts of a name. Cutting them is the
    # general repair: any of them arriving in a future wording is already handled.
    s = re.split(r"\b(?:first|now|too|as well|instead|before|beforehand|again|"
                  r"initially|manually|properly|correctly)\b", s, maxsplit=1)[0]
    # A parenthesised abbreviation is the more precise name: "advanced lighting (PBR)" → pbr.
    m = re.search(r"\(([a-z0-9 _-]{2,20})\)", s)
    if m:
        s = m.group(1)
    s = re.sub(r"\b(the|your|an?|option|options|setting|settings|feature|mode)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    for suffix in ("ings", "ing", "ion", "ed", "es", "s"):
        if len(s) > len(suffix) + 3 and s.endswith(suffix):
            return s[: -len(suffix)]
    return s


def _name_variants(name):
    """Both names this model can be filed under.

    A rejection is recorded against the CATALOGUE name, which carries a type suffix the
    website never shows — "Meshy v6 (Multi Image) [I23D]" — while the form pass looks a model
    up by its PLATFORM name, which does not. Storing under one and reading by the other means
    the lesson is written down and never found again, which is the exact shape of a bug this
    project has already been bitten by more than once. So both are written and both are read."""
    n = str(name or "").strip()
    if not n:
        return []
    bare = re.sub(r"\s*\[[A-Za-z0-9]{2,5}\]\s*$", "", n).strip()
    return [n] if bare == n else [n, bare]


def _learned_prerequisites(platform_name):
    """Pairs this model has already taught us by rejecting a generation. [] on any problem."""
    try:
        data = _load_learned_constraints() or {}
        out, seen = [], set()
        for key in _name_variants(platform_name):
            for label, facts in (data.get(key) or {}).items():
                if (isinstance(facts, dict) and facts.get("must_be_on_with")
                        and label not in seen):
                    seen.add(label)
                    out.append({"field": label, "concept": label,
                                "partners": [facts["must_be_on_with"]]})
        return out
    except Exception:
        return []


def remember_prerequisite(platform_name, trigger, needs):
    """Persist a pair the site taught us, so the next run never learns it twice.

    A CONTROL CANNOT BE ITS OWN PREREQUISITE, and seven models had learned exactly that:
    "useurl must_be_on_with useurl". As a rule it says nothing; ACTED ON it is worse than
    nothing, because the cure for an unmet prerequisite is to switch the thing on — so a slot we
    had just uploaded a file into gets flipped to URL mode, and the file stops being what is
    submitted. Sam 3 (3d Objects) and Lightx Relight both carried it and both failed.

    The pair comes from matching a refusal against the form, and when the sentence names one
    control twice the match is the same control on both sides. That is the sentence not stating
    a prerequisite at all, so nothing is written.
    """
    try:
        if _re_norm(trigger) == _re_norm(needs):
            print(f"  not remembering '{needs}' as its own prerequisite — a control cannot "
                  f"require itself, and turning it on would undo whatever set it")
            return False
        for key in _name_variants(platform_name):
            _save_learned_constraint(key, needs, {"must_be_on_with": trigger})
        return True
    except Exception as e:
        print(f"  could not remember the prerequisite ({e})")
        return False
