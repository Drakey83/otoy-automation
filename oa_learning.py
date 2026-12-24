"""What each model has taught us, and the file that remembers it between runs.

Every model on the site has its own quirks: one rejects an audio file we thought was fine,
another needs a photo with a visible upper body, a third refuses the format we normally send.
This file is where those lessons live — recorded the moment the site rejects something, saved
to model_hints.json, and read back at the start of the next run so the same mistake is not
made twice.

It also holds the ATTEMPT TALLY. A model gets three tries; without a shared count a genuinely
broken model would be resubmitted forever, which is real money.

WHAT IS DELIBERATELY NOT HERE
The half that ACTS on a lesson — clicking a different option, shortening a text box, swapping
an uploaded file — stays in the engine, because it needs a live page. This file only decides
and remembers; nothing in it opens a browser or touches a form. That split is what let it move
at all: every name it needs is either here or in the standard library, so it can be lifted out
without importing the engine back, which the binding gate refuses.

WHY THE CONTAINERS ARE SAFE TO SHARE
The dictionaries below are mutated IN PLACE and never reassigned, so every module that imports
one holds the same object and sees every update. That is the same property RUN and PHASE rely
on. If you ever find yourself writing `_model_fail_counts = {}` instead of `.clear()`, stop —
that is the stale-copy bug, and the confirmation watcher and the main loop both read this one.
"""
import os as _os
import re
import re as _re

import environment_config as _env_cfg
from oa_current_model import RUN as _RUN
# Mutated IN PLACE and never reassigned, so importing by name binds the one shared dict.
from oa_model_knowledge import (
    _NEEDS_SPEECH_MODELS,
    _save_learned_constraint,
    parse_prerequisite_from_error,
    remember_prerequisite,
    the_rule_the_site_stated,
)


# Per-environment (dev/betaprod/prod can have genuinely different reliability
# characteristics — see environment_config.py). learned_constraints.json
# stays SHARED across environments (a field's numeric limit is a property of
# the model's form, not which environment it's running on) — deliberately
# NOT resolved from environment_config here.
HINTS_FILE         = _env_cfg.hints_file_path()


# SUBMISSIONS already reported as double-submitted this process — the confirm loop polls the
# queue repeatedly and must not write the same finding on every poll.
#
# Keyed by (site name, submitted_at), NOT by model. It used to hold just the site name, and our
# catalog shares those across input-type variants — 128 site names covering 276 entries, because
# the "[I2V]" suffix we add never appears on the site. So one variant's report permanently
# silenced its siblings' genuine double submits, and a model's own later submissions (its retry,
# its edit-phase press) as well. The thing being suppressed is the DOUBLE_SUBMIT record in the
# permanent ledger: the evidence that a generation ran twice and will be charged twice.
_DOUBLE_REPORTED = set()


_NEEDS_BODY_MODELS = set()
# Models the SITE has told us need a real, detectable human face. Learned from a rejection
# rather than declared anywhere: neither Bytedance - Lynx nor FLUX - PuLID (Identity) says
# "face" in its help text or its schema, and both were handed scenery until the site
# answered "We couldn't detect a face in your image" (2026-08-25). Mutated in place, like
# its two siblings, so every importer sees the same set.
_NEEDS_FACE_MODELS = set()


# ── What a rejection MEANS, rather than the exact words it used ────────────────────────────
#
# WHY THIS EXISTS. The self-healing layer matched site messages by literal substring. It knew
# "too short"; the site said "too brief"; the message went unrecognised and three attempts
# uploaded a clip of the same rejected length. That is the second time a wording change has
# silently switched healing off — the AI Avatar case was the first — and it will keep happening,
# because these strings belong to someone else and change without warning.
#
# So intent is expressed once, here, as a set of phrasings per MEANING. A new synonym is a
# one-line addition in an obvious place, and tests/test_heal_understands_wording.py feeds a
# corpus of real and plausible phrasings through it so a gap shows up as a failing test rather
# than as a run that quietly retried the same mistake.
#
# Deliberately NOT clever: no stemming, no fuzzy distance, no model. Every entry is a phrase a
# person can read and check against the site. A false match here silently changes what we
# upload, so this errs towards missing a rare wording over misreading a common one.
_HEAL_MEANINGS = {
    # WE PUT SOMETHING IN A BOX THAT HAS TO NAME A THING THAT ALREADY EXISTS.
    #
    # The single biggest unrecognised group in the logs: 64 hits across four wordings of the
    # same complaint, and nothing in this vocabulary matched any of them, so the healer had no
    # idea what it was being told.
    #
    #   "The style ID you entered is incorrect. Please check that it is a valid
    #    32-character identifier."                                             37x
    #   "The style ID you entered isn't valid. Please check that it's a correct
    #    32-character identifier and try again."                               11x
    #   "The style ID provided is incorrect. Please use a valid 36-character
    #    code, such as a UUID."                                                 9x
    #   "The style ID you provided is invalid. Please ensure it is a valid ID."  7x
    #
    # There is no value the app can invent that would be right — the thing has to exist on the
    # account already — so the cure is always to EMPTY the box, and the schema rule that knows
    # which boxes those are already exists (fields_that_must_reference_something_real). What
    # was missing was any way to recognise the site SAYING so.
    'names_something_that_must_exist': (
        'style id', 'style identifier', 'is not a valid id', 'valid id',
        'character identifier', 'character code', 'valid uuid', 'uuid version',
        'reference id', 'must be a valid identifier',
    ),
    # TWO THINGS WE SENT CANNOT BE SENT TOGETHER.
    #
    # The schema declares this for some models and the app already obeys it there. This is for
    # the rest: the site refuses at submit time and the rule exists nowhere we can read it in
    # advance, so without learning it every run repeats the same pairing.
    #
    #   "It looks like you've tried to combine image and audio references, but they can't be
    #    used together. Please try using only image or only audio references."
    #   "I can only process either an image or audio at a time, not both together."
    #   "You can't use auto_controls and edit_strength at the same time."
    'cannot_be_combined': (
        "can't be used together", 'cannot be used together', 'not both together',
        'at the same time', 'but not both', 'only one of', 'either an image or',
        'combine image and audio', 'use only one', 'are mutually exclusive',
    ),
    # The thing we supplied is not long enough (a clip, or generated speech).
    'too_short': (
        'too short', 'too brief', 'too small', 'not long enough', 'longer than',
        'insufficient length', 'minimum length', 'must be at least', 'at least',
        'shorter than the minimum', 'exceeds the minimum',
    ),
    # The thing we supplied is longer/larger than allowed.
    'too_long': (
        'too long', 'too large', 'too big', 'exceeds the maximum', 'no more than',
        'must not exceed', 'shorter than', 'maximum length', 'at most',
    ),
    # It is an uploaded FILE being complained about, not a value we typed.
    'about_a_file': (
        'use a file', 'a file that', 'the file', 'provide a file', 'upload', 'uploaded',
        'your audio', 'your video', 'the audio you', 'the video you', 'this file',
        # THE POSSESSIVE, which the site writes constantly and this list could not see. Clarity
        # Ai - Crystal Upscaler [V2V] is refused "The video's resolution is too high ... the
        # maximum supported resolution is 5K (5120x2880 pixels)" — a complaint about the file we
        # uploaded, stating its own cure, that failed this test only because it says "the
        # video's" rather than "the video you".
        #
        # AND DELIBERATELY NOT THE BARE SUBJECT. "The video is too long" and "The audio is too
        # short" read like the same complaint and are usually not: AI Avatar's "The audio is too
        # short ... or reduce the number of frames requested" is about speech this run GENERATED
        # from typed text, where the cure is to lengthen the text. Adding those three forms made
        # the file-swap cure fire on it, which is a wrong repair rather than a missing one — the
        # possessive carries the "we supplied this" that the bare subject does not.
        'your image', "the video's", "the image's", "the audio's",
    ),
    # Which medium, so the right pool is re-picked.
    'audio': ('audio', 'sound', 'speech', 'voice track', 'soundtrack'),
    'video': ('video', 'clip', 'footage', 'movie'),
    # IMAGE HAD NO ENTRY AT ALL, so 'The image you uploaded is too large' could only reach the
    # image pool by falling through to it as the default. That worked, and it worked by luck —
    # the moment a branch orders its checks differently, or a fourth medium appears, a picture
    # complaint starts being answered with a video.
    'image': ('image', 'picture', 'photo', 'photograph', 'still'),
    # THE SITE COULD NOT REACH A LINK WE PASTED — see link_is_unreachable below, which is
    # what callers should ask. These two halves are kept as vocabulary rather than one phrase
    # list because the site writes this sentence a different way for every model, and every
    # wording it has ever used is the same two ideas: a link, and not being able to get it.
    # A FILE COUNTS AS THE THING THAT COULD NOT BE REACHED, not only a link. Three models
    # in the run of 25 August answered with four words and no noun for a link at all —
    # "Can not access file." from Decart - Lucy Edit (Pro), Lightx Recamera and Wan Vace
    # Apps (Long Reframe) — and a test for link-words alone let all three past. The cure is
    # identical either way: the thing we pointed at could not be got.
    'a_link': ('link', 'url', 'web address', 'file'),
    'could_not_be_reached': (
        "couldn't access", 'could not access', 'can not access', 'cannot access',
        "can't access", "couldn't open", 'could not open',
        "couldn't download", 'could not download', "couldn't fetch", 'could not fetch',
        "couldn't retrieve", 'could not retrieve', 'unable to access', 'unable to open',
        'unable to download', 'unable to fetch', 'failed to fetch', 'failed to download',
        'publicly accessible', 'not accessible', 'inaccessible', 'is a valid web address',
    ),
    # THE UPLOAD IS TOO BIG FOR THIS MODEL — dimensions or frame count, not duration.
    # LTX 2.3 [Quality] Water Simulation: 'The video you uploaded is too long or too high
    # resolution. Please try a shorter video, fewer frames, or a lower resolution (e.g.,
    # 480p).' None of the vocabulary above carries 'resolution', so the advice was discarded
    # and the retry sent a file of the same size.
    'too_big_for_model': (
        'too high resolution', 'lower resolution', 'fewer frames', 'reduce the resolution',
        'smaller resolution', 'downscale', 'too many frames', 'exceeds the maximum resolution',
        # AND THE PLAINEST WORDING OF ALL, which was missing: 'too large'. Verbatim, from
        # Luma Dream Machine - Ray 2 [I2V] and Ray 2 (Flash) [I2V] in the run of 20 August:
        #
        #     The image you uploaded is too large. Please resize it to be no more than
        #     1920x1920 pixels and try again.
        #
        # Six attempts across the two models, every one identical, and NOTHING was learned —
        # only a note that the heal could not be applied. The vocabulary above is all about
        # RESOLUTION and FRAMES because it was written from one video message, so the ordinary
        # way a site says an image is oversized matched none of it.
        #
        # 'resize' earns its place separately: a message can name the cure without naming the
        # complaint ('Please resize it to be no more than 1920x1920').
        # NARROWED after two false positives, both found by testing the neighbours rather
        # than only the case being fixed:
        #
        #   'please resize'  also matches 'Please resize your mask to have matching
        #                    dimensions' — a message about two files DISAGREEING, whose cure is
        #                    equality, not shrinking. This branch is checked first, so it would
        #                    have stolen it and applied the wrong fix.
        #   'no more than'   also matches 'Please use a video no more than 10 seconds long' — a
        #                    DURATION limit, and the length branch below can extract the number
        #                    and trim to it, which is a better cure than picking the smallest
        #                    file in the pool.
        #
        # Nothing is lost: 'Please resize it to be no more than 1920x1920' still matches on
        # 'too large' and on 'resize it'.
        'too large', 'is too big', 'resize it',
        'maximum dimensions', 'exceeds the maximum size',
    ),
    # TWO THINGS WE SUPPLIED MUST MATCH EACH OTHER. Ideogram (Object Removal): 'The image is
    # 2816x1536 pixels, but the mask is 1024x1024.' Both files are ours, so this is entirely
    # within our power to fix — and it is not a size limit, it is an equality.
    # AND THE SITE REWORDED IT. The phrases below were read off the run of 2026-08-26; by
    # 30 August the same four models were being refused in words none of them matched —
    #   "the first and last images must have identical dimensions"        Rife
    #   "please ensure your image and mask are the same size"             Ideogram v2 (Turbo : Edit)
    #   "has inconsistent dimensions ... matching sizes or shapes"        Bria - Eraser (Mask)
    # so a healer written for exactly these models never fired for any of them. A rejection
    # this app can repair is worth recognising in every shape the site says it.
    'must_match_each_other': (
        'must be the same size', 'must have matching dimensions', 'dimensions match',
        'same dimensions', 'resize your mask', 'must match',
        'identical dimensions', 'are the same size', 'inconsistent dimensions',
        'matching sizes', 'identical width and height', 'same width and height',
        # AND A THIRD WORDING, live on 2026-08-31 — Bria Video (Erase : Mask), which had already
        # been fixed twice for this and was refused again in words matching neither:
        #   "There was a mismatch in the data provided. The number of entries in one part of
        #    your input didn't match what was expected."
        # It never says size, dimension or pixel at all; it describes the disagreement in terms
        # of COUNT. Same cure — two things of ours that have to agree — so it belongs here
        # rather than in a bucket of its own.
        'mismatch in the data', 'number of entries',
        "didn't match what was expected", 'did not match what was expected',
    ),
    # THE SAME DEMAND, ABOUT TIME INSTEAD OF PIXELS, and it needs its own bucket because the
    # cure is completely different: nothing here can be resized, the two clips have to be
    # picked or trimmed to a common length. Heygen v3 (Lipsync : Precision), 2026-08-30:
    #
    #   "The audio and video you uploaded have different lengths. Please make sure they are
    #    similar in duration and try again."
    #
    # Both files are ours, so this is entirely within our power to fix — and it is intermittent,
    # which is what makes it worth catching rather than watching: it depends on which pair the
    # sweep happened to draw, so the same model passes one run and fails the next on unchanged
    # code. The whole lipsync family takes an audio and a video and can be refused this way.
    'must_match_in_length': (
        'different lengths', 'similar in duration', 'same duration', 'same length',
        'match in duration', 'matching durations', 'durations match',
        'audio and video must be the same', 'lengths do not match',
        # AND THE WAY HEYGEN ACTUALLY SAYS IT, which matched none of the above: "The audio and
        # video lengths are too different. Please ensure they are of similar duration."
        # 'different lengths' is the wrong word order and 'similar in duration' has one extra
        # word, so a rule that had covered this shape for months sat a preposition away from
        # firing — three attempts a run, the same mismatched pair each time.
        'lengths are too different', 'similar duration',
    ),
    # THE OUTPUT SHAPE HAS TO DIFFER FROM THE INPUT. LTX Outpaint: 'please choose an aspect
    # ratio that differs from your video's original'. Outpainting means extending the frame,
    # so asking for the same shape asks it to extend by nothing. We sent 16:9 into 16:9
    # three times, and nine of the ten videos in the pool are 16:9.
    # A URL WE SUPPLIED CANNOT BE FETCHED BY THE BACKEND. FLUX 3 (Draft Enhance): "We
    # couldn't access the file at that URL." We fill required *_url fields from the schema's
    # own example, which is the right default — the author shipped it — but the dev backend's
    # ability to fetch an external URL is HOST-SPECIFIC (HuggingFace works; others do not),
    # so the author's example can be unreachable from this environment.
    #
    # Recognised so the failure is classified honestly rather than landing in UNKNOWN, the
    # one bucket nothing can learn from. NOT self-healed: the cure is a different URL, and
    # what a valid one looks like for a given field is not something to invent.
    'url_not_fetchable': (
        "couldn't access the file at that url", 'could not access the file at that url',
        'ensure it is publicly accessible', "ensure it's publicly accessible",
        'check the link for typos',
    ),
    'needs_a_different_shape': (
        'differs from your', 'different aspect ratio', 'aspect ratio that differs',
        'new aspect ratio', 'custom target size',
    ),
}


def _heal_means(meaning: str, text: str) -> bool:
    """Does this rejection carry `meaning`? Matched against the vocabulary above, not by
    hunting for one hard-coded phrase."""
    t = (text or '').lower()
    return any(p in t for p in _HEAL_MEANINGS.get(meaning, ()))


def files_disagree_about_size(text) -> bool:
    """Is the site telling us two files of ours must be the same size, and are not?

    THE BUCKET'S OWN FOUNDING EXAMPLE DID NOT MATCH IT. `must_match_each_other` was written
    from this message, quoted in the comment above it —

        "The image is 2816x1536 pixels, but the mask is 1024x1024."

    — and every phrase in the list ('must be the same size', 'must match', 'resize your
    mask') is absent from it. The sentence states the disagreement instead of demanding the
    agreement, which is the one wording the phrase list could never hold.

    So the shape is asked for as well: TWO DIFFERENT sizes in one sentence, joined by a
    contrast. Two sizes that are equal are a site quoting itself, not a complaint, and one
    size is a limit rather than a disagreement — both are left to the branches that own
    them."""
    t = (text or '').lower()
    if _heal_means('must_match_each_other', t):
        return True
    sizes = _re.findall(r'(\d{2,5})\s*[x×]\s*(\d{2,5})', t)
    return (len(sizes) >= 2 and len(set(sizes)) >= 2
            and _re.search(r'\b(but|however|while|whereas|yet)\b', t) is not None)


def two_files_must_agree(text) -> bool:
    """Is the site telling us two files of ours must agree — in SIZE or in LENGTH?

    THE GATE MUST ASK THE CURE'S OWN QUESTION. The cure that answers this
    (oa_selfheal._heal_two_files_that_must_match) handles both demands and says so in its
    first line, but the dispatcher that decides whether to call it asked only
    files_disagree_about_size. So HeyGen's "The audio and video lengths are too different.
    Please ensure they are of similar duration." matched no named cure, fell through to the
    Claude escalation, and came back with nothing — while the length branch inside the cure
    sat reachable only from its own test. Found 2026-09-10 by driving that message through the
    whole heal entry point rather than the cure alone.

    One recogniser, two callers: the dispatcher and anyone else who needs to know whether a
    rejection is about two files disagreeing."""
    t = (text or '').lower()
    return files_disagree_about_size(t) or _heal_means('must_match_in_length', t)


def link_is_unreachable(text) -> bool:
    """Is the site telling us it could not GET a link we pasted?

    ASKED AS TWO IDEAS, NOT AS A PHRASE LIST, because the site words this differently for
    every model that has a URL box — five wordings in one run of twenty on 2026-08-26:

        "We couldn't access the image link you provided..."          FFMpeg Compose
        "We couldn't open the file from that link..."                FLUX 3 Draft Enhance
        "We couldn't access the file from the provided link..."      LTX v2 [I2V]
        "We couldn't access your audio file. Please check the URL"   FFMpeg Merge audio-video
        "...ensure the audio URL is a valid web address..."          Sync Lipsync React 1

    A list of the first four would have missed the fifth, which is how this class kept
    coming back. What every one of them has is a LINK and a failure to REACH it, so that
    is what gets asked. Both halves are required: "URL must use HTTP or HTTPS protocol"
    names a link and no reach-failure (it is a formatting complaint with its own cure),
    and "we couldn't access your account" names a reach-failure and no link.
    """
    return _heal_means('a_link', text) and _heal_means('could_not_be_reached', text)


# ── The two questions the self-healer asks about a "too short" rejection ──────────────────────
#
# EXTRACTED SO THEY CAN BE ASKED, which is the whole point. They lived as a compound `if` inside
# an async function that needs a live browser page, so the suite that checks them could not call
# them — it kept a hand-written copy instead, with a comment claiming "a change to either side
# shows up here". It would not have: only the copy was ever exercised, so the engine could have
# changed its mind about any of this and the suite would have gone on passing.
#
# Pure functions over a string. No page, no run state, no browser — so the real condition is one
# import away from any test, and the engine calls exactly what the test calls.

def rejection_is_about_length(text: str) -> bool:
    """Is the site complaining that a clip is too short?

    Two ways in: the vocabulary ("too brief", "too short"), or the site naming a minimum in
    seconds — some models only ever do the latter. Then it must also be about audio, video or
    frames, because "at least 3 characters" is a different complaint entirely.
    """
    e = (text or "").lower()
    if not (_heal_means("too_short", e) or _re.search(r"at least\s*[\d.]+\s*second", e)):
        return False
    return bool(_heal_means("audio", e) or _heal_means("video", e) or "frame" in e)


def rejection_wants_a_longer_file(text: str) -> bool:
    """...and is it about a FILE we uploaded, rather than speech we typed?

    This decides which cure applies, and getting it wrong is not harmless: the other two cures
    act on a text box and a frame count, so if the rejection is about an upload they change
    nothing and the retry repeats the mistake. It needs the site to have named a length, because
    the cure is to go and find a clip at least that long.
    """
    e = (text or "").lower()
    return bool(rejection_is_about_length(e)
                and _re.search(r"at least\s*([\d.]+)\s*second", e)
                and _heal_means("about_a_file", e))


# The two shapes a stated pixel ceiling comes in. Both were taken from real messages rather than
# imagined: "resize it to be no more than 1920x1920 pixels" (Luma Dream Machine - Ray 2, six
# times in one run) and the one-number form a size-limited model uses instead.
_SIDE_PAIR_RE = _re.compile(r"(\d{2,5})\s*[x×*]\s*(\d{2,5})")
_SIDE_ONE_RE = _re.compile(
    r"(?:no (?:more|larger|bigger) than|at most|maximum(?: of)?|max(?:imum)? "
    r"(?:dimension|size|width|height)s?(?: of)?|smaller than|under)\s*(\d{2,5})\s*"
    r"(?:pixels?|px)")


def max_pixels_the_site_asked_for(text: str):
    """The largest side this model will take, when the site states it. None otherwise.

    THE DIFFERENCE A NUMBER MAKES. The cure for "too big" without one is to send the smallest
    file in the pool, which is all that can be done — but three of the curated image pools are
    2048x2048 throughout, so on those the smallest file is also too big and the retry sends
    another one. With the number, a copy inside the limit is made instead.

    ONLY WHEN IT IS ABOUT PIXELS. A message can carry several numbers — seconds, megabytes, a
    frame count — and taking the wrong one would resize a picture to nothing. A bare pair like
    "1920x1920" is unambiguous; a single number has to be next to the word pixels.

    THE SMALLER SIDE OF A PAIR, because the copy has to fit inside BOTH bounds and it is made
    without cropping. A model that says 1280x720 gets a picture no bigger than 720 on a side:
    smaller than it had to be, and inside what was asked for, which is the half that matters.
    """
    e = (text or "").lower()
    m = _SIDE_PAIR_RE.search(e)
    if m:
        try:
            side = min(int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
        return side if 16 <= side <= 16384 else None
    m = _SIDE_ONE_RE.search(e)
    if m:
        try:
            side = int(m.group(1))
        except ValueError:
            return None
        return side if 16 <= side <= 16384 else None
    return None





_LAST_SUBMITTED_TEXT_VALUES = {}  # {norm(label): value} actually submitted for the


                                  # current model's secondary text fields — snapshotted
                                  # right before Create so record_success can LEARN them.
def remember_text_value(model_name, label, value):
    """Learn the value one text box should carry for this model, from now on.

    The ordinary route is record_success, which learns whatever a model was submitted with
    once it passes. This is the OTHER route: a rejection that names the answer outright. The
    site saying "the style ID you entered is incorrect… a valid 32-character identifier" is
    telling us there is nothing we could invent, and the right value is a blank — which the
    smart text pass already honours, since a learned "" is a learned value like any other.

    Writes to the same place record_success does, so the next attempt in THIS run reads it too
    rather than waiting for the next run.
    """
    try:
        key = re.sub(r'[^a-z0-9]+', '', str(label or '').lower())
        if not model_name or not key:
            return False
        _LEARNED_TEXT_VALUES.setdefault(model_name, {})[key] = value
        _LAST_SUBMITTED_TEXT_VALUES.setdefault(model_name, {})[key] = value
        return True
    except Exception:
        return False


_LEARNED_TEXT_VALUES = {}    # {model_name: {norm(label): value}} — values that were


# Models that have LEARNED (from a past file-format rejection) to skip the
# platform picker and upload a LOCAL file instead — the local media_upload/
# folders are curated to safe formats per type (mp4/mov for video, jpg/png for
# image, mp3/wav… for audio), so forcing local guarantees an accepted format.
# Populated from model_hints.json on load; added to live by record_failure().
_FORCE_LOCAL_MODELS = set()


# ── Upload provenance for the latch above ─────────────────────────────────────
#
# {'image': 'platform', ...} for the CURRENT model only — cleared per model via
# reset_upload_sources() (called from oa_upload.reset_slot_record, the same
# per-model reset the slot record uses). Only 'platform' is ever written: a
# local upload is the default assumption, so absence means local. The latch
# below consults this because a file-format rejection can only be the picker's
# fault if a platform pick actually happened — of the 16 latches standing on
# 2026-08-22, at least 9 were recorded against errors like "Stop requested",
# "Generation timed out" and "something went wrong on our end", permanently
# banning models from a picker that had nothing to do with the failure.
_UPLOAD_SOURCES = {}


def note_upload_source(mtype, source):
    """Remember that this model's `mtype` slot was fed from `source` ('platform')."""
    if source == 'platform':
        _UPLOAD_SOURCES[mtype] = 'platform'
        # AND ON THE CURRENT MODEL, so the submission can carry it (see RUN.upload_sources).
        try:
            _RUN.upload_sources[mtype] = 'platform'
        except Exception:
            pass


def reset_upload_sources():
    """Forget the previous model's provenance — its platform pick must not
    justify latching the next model."""
    _UPLOAD_SOURCES.clear()
    try:
        _RUN.upload_sources = {}
    except Exception:
        pass


# ── THE MEDIA SOURCE CENSUS ───────────────────────────────────────────────────
# The owner asked for the statistic itself: "verify what you are actually choosing
# statistically, after all of the passes are done, when the run is finally over."
# Every landing site reports here the moment a file (or platform URL) actually lands,
# and the end of the run prints the census — per model: the roll, each landing and its
# mechanism, and a LEAK line whenever a platform-rolled model landed a pool file
# through anything other than a declared curated path. One source of truth, written
# by the code that did the landing, not re-derived afterwards from records that
# cannot tell a pool file from an unnamed crop copy.
_MEDIA_LANDINGS = []          # (model, media_type, source, mechanism)


def note_landing(media_type, source, mechanism, model=None):
    """source: 'platform' | 'local' | 'curated'. mechanism: short human phrase."""
    try:
        _MEDIA_LANDINGS.append(((model or _RUN.model_name or '?'),
                                media_type, source, mechanism))
    except Exception:
        pass
    if source == 'platform':
        note_upload_source(media_type, 'platform')


def media_census_text(rolls=None):
    """The end-of-run statistic, from the landings themselves — as text, or None.

    One builder for the two places the census must appear: the console at queue end
    (print_media_census) and the run-log FILE at run end. It was console-only until
    2026-08-23 — the owner's standing ask is "verify what you are actually choosing
    statistically, after all of the passes are done", and a statistic that dies with
    the process cannot be checked after the run. Built fresh at each call so the
    file's copy includes edit-pass landings the earlier console print predates."""
    if not _MEDIA_LANDINGS:
        return None
    rolls = rolls or {}
    plat = sum(1 for _, _, s, _ in _MEDIA_LANDINGS if s == 'platform')
    loc = sum(1 for _, _, s, _ in _MEDIA_LANDINGS if s == 'local')
    cur = sum(1 for _, _, s, _ in _MEDIA_LANDINGS if s == 'curated')
    t = plat + loc
    lines = ["MEDIA SOURCE CENSUS — every landing, reported by the code that landed it",
             f"  platform: {plat}   local pool: {loc}   curated (never rolls): {cur}"]
    if t:
        lines.append(f"  split over rollable landings: {100 * plat // t}% platform / "
                     f"{100 * loc // t}% local  (rule: 75/25)")
    by_model = {}
    for m, mt, src, how in _MEDIA_LANDINGS:
        by_model.setdefault(m, []).append((mt, src, how))
    for m, items in by_model.items():
        r = rolls.get(m, '?')
        line = ", ".join(f"{mt}={src}({how})" for mt, src, how in items)
        lines.append(f"  {m}: rolled {r} -> {line}")
        if r == 'platform':
            for mt, src, how in items:
                if src == 'local':
                    lines.append(f"    LEAK: rolled platform but the {mt} landed from the "
                                 f"local pool via {how} — this line is the bug report")
    return "\n".join(lines)


def print_media_census(rolls=None):
    """Console copy of the census, at queue end."""
    text = media_census_text(rolls=rolls)
    if text:
        print("")
        print(text)


# Models whose URL fields reject a plain https link and ask for a Data URI in the
# site's own words ("Please ensure the link is a valid HTTPS URL or a Data URI" —
# Kling v3 [Pro] Turbo, live 2026-08-22). NOT a force-local: the model keeps its
# 25/75, the platform pick is simply DELIVERED as base64 instead of a link. This
# is the shape the owner asked failures to take — adapt the mechanism, never
# quietly retreat to local.
_URL_WANTS_DATA_URI_MODELS = set()


def model_url_field_wants_data_uri(name):
    """True when this model's URL fields have rejected a plain link before."""
    return bool(name) and name in _URL_WANTS_DATA_URI_MODELS


# How long a force-local latch stands before the model gets to RETEST the
# platform picker. Permanent latches are how 16 models ended up silently
# local forever: a transient (or one of our own since-fixed upload bugs)
# recorded the latch, and nothing could ever clear it. A real format problem
# re-latches within one run of the retest, so the cost of expiry is one
# platform attempt per week per genuinely-affected model.
_FORCE_LOCAL_TTL_S = 7 * 24 * 3600


def _force_local_still_stands(hint, now=None):
    """Does this hint's force_local latch still apply?

    A latch with NO timestamp predates 2026-08-22 — the poisoned era, when
    latches were recorded without provenance and several demonstrably came
    from stop-presses, site outages and our own upload bugs. Those expire on
    sight rather than by hand-editing three hints files; a model that truly
    rejects platform formats will re-latch (with a timestamp) within one run."""
    import time as _t
    at = hint.get('force_local_at')
    return bool(at) and ((now if now is not None else _t.time()) - at) < _FORCE_LOCAL_TTL_S


# ── WHAT WAS LEARNED WHILE RUNNING, so a reload cannot erase it ───────────────
#
# THE BUG. The three sets above are rebuilt by load_hints(): each is CLEARED and refilled from
# model_hints.json. load_hints() runs once per model, from _finalize_form_before_create, right
# before Create. So anything added to one of those sets at RUNTIME and not written to disk is
# discarded on the next model — and there is exactly such a caller.
#
# oa_widgets.fill_prompt reads the SITE's own schema for a segmentation model and, when the
# site says its image field wants humans ("URL of the image containing humans"), it uses the
# prompt "person" and registers the model as needing an upper-body photo so every later image
# pick draws from the person pool. That registration is memory-only. Its sibling path —
# record_failure, learning the same fact from a site error — writes needs_body to disk and so
# survives. Two paths, one fact, opposite lifetimes.
#
# Within one model the picture is chosen before the wipe, so the common case worked; what was
# lost was every pick AFTER Create (a retry, a self-heal re-fill, the edit round), and the fact
# had to be rediscovered from scratch on every run.
#
# NOTHING NEW IS WRITTEN TO DISK HERE, deliberately. Persisting it would be recording a model
# REQUIREMENT, and the standing rule on this project is to ask before assuming one. This only
# stops a reload from destroying what the session already knew and already acts on.
_SESSION_DISCOVERIES = {}     # which -> {model names}


def _rebuilt_sets():
    """The name each rebuilt set is known by. A function, not a dict literal, because
    _NEEDS_SPEECH_MODELS is imported from another module and the binding must be read at call
    time rather than captured at import."""
    return {
        'needs_body': _NEEDS_BODY_MODELS,
        'needs_face': _NEEDS_FACE_MODELS,
        'force_local': _FORCE_LOCAL_MODELS,
        'needs_speech': _NEEDS_SPEECH_MODELS,
    }


def remember_for_this_session(which, model_name):
    """Record something discovered WHILE RUNNING — it survives every later load_hints().

    Use this instead of `SOME_SET.add(name)` from another module. A bare add is silently undone
    by the next per-model reload, and nothing anywhere says so."""
    sets = _rebuilt_sets()
    if not model_name or which not in sets:
        return
    _SESSION_DISCOVERIES.setdefault(which, set()).add(model_name)
    sets[which].add(model_name)


def _reapply_session_discoveries():
    """Put the session's runtime discoveries back after a rebuild from disk."""
    sets = _rebuilt_sets()
    for which, names in _SESSION_DISCOVERIES.items():
        if which in sets:
            sets[which].update(names)


def forget_session_discoveries():
    """Between-runs reset. Only the tests need this; a real run is a fresh process."""
    _SESSION_DISCOVERIES.clear()


# ── LEARNED per-model file-FORMAT constraints ────────────────────────────────
# A model can advertise formats (e.g. "MP3, WAV, OGG, M4A, FLAC, AIFF") that its
# backend actually REJECTS at submit ("...use common formats like .wav or .mp3").
# We deliberately keep trying every advertised format until the site rejects one
# — that's how a "claims M4A, rejects M4A" SITE bug gets surfaced — then LEARN
# the accepted subset from the error and constrain THAT model's future picks to
# it, so the generation self-corrects on retry. Per-model (not global): another
# model still exercises M4A/FLAC. Applies to image, video, AND audio.
_LEARNED_FORMATS = {}   # model_name -> {'image'|'video'|'audio': [ext, ...]}


_FORMAT_EXT_TYPE = {
    'jpg': 'image', 'jpeg': 'image', 'png': 'image', 'gif': 'image', 'webp': 'image',
    'bmp': 'image', 'avif': 'image', 'heic': 'image', 'tiff': 'image',
    'mp4': 'video', 'mov': 'video', 'webm': 'video', 'm4v': 'video', 'avi': 'video', 'mkv': 'video',
    'mp3': 'audio', 'wav': 'audio', 'ogg': 'audio', 'm4a': 'audio', 'flac': 'audio', 'aiff': 'audio', 'aac': 'audio',
}


def formats_allowed_for(model_name, media_type, from_the_slot=True):
    """The file extensions this model accepts for one media kind — [] when nothing says.

    `from_the_slot` governs the THIRD source only, and exists because that source can do harm
    in exactly one caller. A file input's accept attribute is authoritative about a file we are
    about to upload into it, and says nothing about what a URL field will take — so where the
    answer is used to REFUSE a library pick rather than to prefer one, it must not speak.
    Measured live on 2026-08-31: Luma Agent - Ray v3.2 [V2V] had succeeded the run before and
    came back "requires Video Url (video) and nothing of ours ever went into it", because the
    rule went from empty to ['mov','mp4'] for 183 models at once and every candidate the
    library offered was refused for a restriction that was never about URLs.

    TWO SOURCES, IN THE RIGHT ORDER. What the site said in a REJECTION outranks everything: it
    is the server's answer about a file we actually sent. But that answer costs an attempt to
    obtain, and seventy-four models state their formats in the schema BEFORE anything is sent:

        Kling Video   video_url:  "Only .mp4/.mov formats are supported."
        Meshy v5      image_urls: "Supports .jpg, .jpeg, .png formats, and AVIF/HEIF."

    Sam 3 (3d Objects) and Bria - Product Dimensions each spent three attempts on "Please use a
    common image or video format like JPEG, PNG, GIF" while the pool offered a .webp — a lesson
    that was published before the run started and read by nobody.

    The learned answer is never overwritten, only fallen back from, so a model that has been
    refused once keeps the harder-won rule.
    """
    try:
        learned = (_LEARNED_FORMATS.get(model_name) or {}).get(media_type)
        if learned:
            return list(learned)
        from oa_model_knowledge import formats_the_schema_publishes
        from oa_current_model import RUN as _R
        published = formats_the_schema_publishes(_R.platform_name or model_name)
        if published and (published.get(media_type) or []):
            return list(published[media_type])
        # AND THE SLOT'S OWN accept ATTRIBUTE, which the page states in the DOM before anything
        # is sent and which nothing had ever read. Discovery has been capturing it for months:
        #
        #   Otoy Studio Ltx 2 Extend Video   file_inputs[0].accept_attr = ".mp4,.mov"
        #   Veed - Subtitles                 the same
        #   Workflow Utilities (Auto-subtitle)  the same, and refused ".mp4 or .mov" by the site
        #
        # Our video pools hold webm — three of twenty-five local files and one of ninety-seven
        # links — so roughly one pick in eight handed those slots a file the input itself does
        # not accept. That is also the likeliest reading of "no matching job ever appeared":
        # the file never attaches, the required slot stays empty, and Create is a no-op, so
        # there is no job to find rather than a job that failed.
        return _formats_the_slot_accepts(model_name, media_type) if from_the_slot else []
    except Exception:
        return []


def _formats_the_slot_accepts(model_name, media_type):
    """Extensions this model's file input for `media_type` declares in its accept attribute.

    [] when the model is unknown, when the slot names no extensions, or when two slots of the
    same kind disagree — a per-model answer cannot represent two different restrictions, and
    guessing between them would narrow one slot by the other's rule.
    """
    try:
        from oa_model_knowledge import requirements_for
        entry = requirements_for(model_name) or {}
    except Exception:
        return []
    seen = []
    for slot in (entry.get('file_slots') or []):
        if media_type not in (slot.get('accepts') or []):
            continue
        exts = sorted({e.strip().lstrip('.').lower()
                       for e in re.findall(r'\.([a-z0-9]{2,5})\b',
                                           str(slot.get('accept_attr') or '').lower())})
        if exts and exts not in seen:
            seen.append(exts)
    return list(seen[0]) if len(seen) == 1 else []


def _parse_allowed_formats(error_msg):
    """From a file-format rejection, extract the ACCEPTED formats the site named,
    grouped by media type: {'audio': ['wav','mp3'], …}. Prefers the 'use … like
    X or Y' / 'common formats' accepted-subset phrasing when present (that's the
    truly-accepted set), else falls back to every format token in the message.
    Returns {} when the message names no format tokens."""
    if not error_msg:
        return {}
    e = error_msg.lower()
    _tok = r'\.?\b(jpg|jpeg|png|gif|webp|bmp|avif|heic|tiff|mp4|mov|webm|m4v|avi|mkv|mp3|wav|ogg|m4a|flac|aiff|aac)\b'
    # 0) A REJECTION NAMED WITH ITS EXPECTATION is not an accepted-formats list. "Invalid
    # content type: image/png. Expected: video/" (Sonilo v1.1, 2026-08-24) fell through to
    # the whole-message fallback below and learned {'image': ['png']} — the REJECTED type —
    # as accepted, poisoning every later upload for that model. When the message carries an
    # expected/must-be clause, only THAT clause may be read; and when it names no concrete
    # format token (a bare family like "video/"), there is nothing to learn here — the
    # message is about the slot's TYPE, not its formats.
    # the clause runs to the end of ITS sentence — "." only ends it when followed by
    # whitespace/end, so ".mp4 or .mov" keeps its extension tokens
    expected = re.search(r'(?:expected|must be|should be|needs to be)\s*:?\s*(.*)', e)
    if expected:
        clause = re.split(r'\.(?:\s|$)', expected.group(1), maxsplit=1)[0]
        if not re.search(_tok, clause):
            return {}
        src = clause
    else:
        # 1) prefer the accepted-subset clause ("...like .wav or .mp3", "common formats: …")
        subset = re.search(r'(?:like|such as|common formats?|use(?:\s+(?:common|standard))?)\b([^.]*)', e)
        src = subset.group(1) if subset and re.search(_tok, subset.group(1)) else e
    out = {}
    for ext in re.findall(_tok, src):
        t = _FORMAT_EXT_TYPE.get(ext)
        if not t:
            continue
        out.setdefault(t, [])
        if ext not in out[t]:
            out[t].append(ext)
    return out




# What the randomize sweep clicked for the CURRENT attempt, keyed by model.
# DIAGNOSTIC ONLY (user decision 2026-07-14): plan-gated option errors
# ("This feature isn't included in your current plan..." — Hyper3d Rodin
# family) are bugs on the SITE'S side that the team wants to SEE, so the
# automation must never learn to avoid the options that trigger them — an
# earlier avoid-and-retry system was built and then deliberately removed for
# exactly this reason. When a plan error fires, record_failure prints this
# attempt's clicked options so the failure report names the likely culprits
# for the team's bug write-up, and that is ALL it does.
_LAST_CLICKED_OPTIONS = {}


_PLAN_ERROR_RE = re.compile(
    r"not (?:included|available) (?:in|with) your current plan"
    r"|isn't included in your current subscription"
    r"|requires a higher (?:subscription )?plan"
    r"|upgrade your (?:subscription|plan|account)", re.I)


# Parsed hints, with the timestamp of the file they came from.
#
# load_hints() is called PER MODEL — once in run_model and again in the main loop — and each
# call re-read the file, rebuilt five learned sets and printed five summary lines. That is why
# the log repeats "force-local … 10 model(s)" for every model, and it is dead time between
# models: the browser is sitting idle while this happens.
#
# Keyed on the file's modification time, so a hint learned mid-run (the file is rewritten by
# save_hints) is picked up on the very next call, exactly as before.
_HINTS_CACHE = {"stamp": None, "hints": None}
# Whether the last read of HINTS_FILE was SAFE TO WRITE OVER — see environment_config.read_json.
# False means the file exists and would not parse: the run continues on an empty default, and
# save_hints refuses until a later read succeeds, so months of learning are not replaced by
# one model's entry. The same shape as the model-costs and learned-constraints companion flags in
# oa_model_knowledge — named there, not here: a flag is read only where it is bound. (A19, 2026-09-10)
_HINTS_SAFE = True


def load_hints():
    global _HINTS_SAFE
    hints = {}
    if _os.path.exists(HINTS_FILE):
        try:
            _stamp = _os.path.getmtime(HINTS_FILE)
        except OSError:
            _stamp = None
        if _stamp is not None and _HINTS_CACHE["stamp"] == _stamp and _HINTS_CACHE["hints"] is not None:
            return _HINTS_CACHE["hints"]
        # THE SHARED READER, not a bare except: a torn file gives {} AND safe=False, and the
        # saver honours that. This was the one cache-and-save loader outside the contract.
        hints, _HINTS_SAFE = _env_cfg.read_json(HINTS_FILE, {}, label="model_hints.json")
        if not isinstance(hints, dict):
            hints, _HINTS_SAFE = {}, False
    # Rebuild the force-local set from any learned hints so the media pickers
    # honour it from the very first model of the run.
    _FORCE_LOCAL_MODELS.clear()
    _FORCE_LOCAL_MODELS.update(n for n, h in hints.items()
                               if isinstance(h, dict) and h.get('force_local')
                               and _force_local_still_stands(h))
    _summary = [f"  force-local (learned file-format fix): {len(_FORCE_LOCAL_MODELS)} model(s)"] if _FORCE_LOCAL_MODELS else []
    # Rebuild the needs-body set (learned upper-body routing) the same way, so
    # a model that hit "couldn't detect your complete upper body" last run draws
    # from media_upload/images_body/ from its very first pick this run.
    _URL_WANTS_DATA_URI_MODELS.clear()
    _URL_WANTS_DATA_URI_MODELS.update(n for n, h in hints.items()
                                      if isinstance(h, dict) and h.get('url_wants_data_uri'))
    if _URL_WANTS_DATA_URI_MODELS:
        _summary.append(f"  url-as-data-uri (learned URL-field fix): {len(_URL_WANTS_DATA_URI_MODELS)} model(s)")
    _NEEDS_BODY_MODELS.clear()
    _NEEDS_BODY_MODELS.update(n for n, h in hints.items()
                              if isinstance(h, dict) and h.get('needs_body'))
    if _NEEDS_BODY_MODELS:
        _summary.append(f"  needs-body (learned upper-body fix): {len(_NEEDS_BODY_MODELS)} model(s)")
    # Same for the learned needs-speech set (route to the speech video pool).
    _NEEDS_FACE_MODELS.clear()
    _NEEDS_FACE_MODELS.update(n for n, h in hints.items()
                              if isinstance(h, dict) and h.get('needs_face'))
    if _NEEDS_FACE_MODELS:
        _summary.append(f"  needs-face (learned face-image fix): {len(_NEEDS_FACE_MODELS)} model(s)")
    _NEEDS_SPEECH_MODELS.clear()
    _NEEDS_SPEECH_MODELS.update(n for n, h in hints.items()
                                if isinstance(h, dict) and h.get('needs_speech'))
    if _NEEDS_SPEECH_MODELS:
        _summary.append(f"  needs-speech (learned speech-video fix): {len(_NEEDS_SPEECH_MODELS)} model(s)")
    # Learned per-model accepted file FORMATS (from prior format-rejection errors)
    # so a model that rejected e.g. M4A only ever gets .wav/.mp3 from its first
    # pick this run — see _parse_allowed_formats / _pick_local_media.
    _LEARNED_FORMATS.clear()
    _LEARNED_FORMATS.update({n: h['allowed_formats'] for n, h in hints.items()
                             if isinstance(h, dict) and h.get('allowed_formats')})
    if _LEARNED_FORMATS:
        _summary.append(f"  learned-formats (accepted file types per model): {len(_LEARNED_FORMATS)} model(s)")
    # Learned per-model secondary-text-field values that were ACCEPTED on a prior
    # run (a genre string that worked, or "" where blank is what the field wants —
    # e.g. HeyGen's Style Id). The intelligent filler prefers these before falling
    # back to the tooltip heuristic, so each success makes the next run smarter.
    _LEARNED_TEXT_VALUES.clear()
    _LEARNED_TEXT_VALUES.update({n: h['text_field_values'] for n, h in hints.items()
                                 if isinstance(h, dict) and h.get('text_field_values')})
    if _LEARNED_TEXT_VALUES:
        _summary.append(f"  learned-text-values (accepted secondary-field text per model): {len(_LEARNED_TEXT_VALUES)} model(s)")
    # SAID WHEN IT CHANGES, NOT ON EVERY MISS (B43, 2026-09-10). Both learn_from_failure and
    # learn_from_success rewrite the hints file, so the cache above missed after essentially every
    # verdict and these seven lines were printed for nearly every model of a long run. The counts
    # are remembered in the cache the loader already keeps, so nothing new is bound at module level.
    if _summary != _HINTS_CACHE.get("said"):
        for _line in _summary:
            print(_line)
        _HINTS_CACHE["said"] = _summary
    # AND PUT BACK WHAT WAS LEARNED WHILE RUNNING. Every rebuild above clears its set and
    # refills it from the file, which silently discards anything discovered this session that
    # is not on disk. See _remember_for_this_session for the case that was actually losing
    # information.
    _reapply_session_discoveries()
    # Remembered with the timestamp of the file it was read from, so the next call — which the
    # main loop makes for every single model — is free until the file actually changes.
    try:
        _HINTS_CACHE["stamp"] = _os.path.getmtime(HINTS_FILE) if _os.path.exists(HINTS_FILE) else None
        _HINTS_CACHE["hints"] = hints
    except OSError:
        _HINTS_CACHE["stamp"] = None
    return hints


def save_hints(hints):
    """Everything the engine has learned about every model, written safely.

    A bare os.replace here meant a transient Windows lock — the virus scanner or the indexer
    holding the file for a fraction of a second — raised into whatever was learning at the time,
    and this file is where the accumulated per-model knowledge lives: accepted formats, timeout
    overrides, failure counts. Losing a write loses learning, silently.

    Uses the app's one atomic writer, which fsyncs, retries a locked rename ten times,
    and raises rather than losing a write quietly."""
    if not _HINTS_SAFE:
        print("  model hints: NOT saving — the file on disk could not be read, and writing what "
              "is in memory would replace every learned timeout, format and latch with one "
              "model's entry. The lesson stays in memory; a copy of the damaged file is beside it.")
        return
    _env_cfg.atomic_write_json(HINTS_FILE, hints)


def classify_error(error_msg):
    """Turn an error string into a category the hints system can act on."""
    if not error_msg:
        return "UNKNOWN"
    e = error_msg.lower()
    if "purchase credits" in e or "insufficient credits" in e or "credits required" in e:
        return "INSUFFICIENT_CREDITS"
    if "concurrent-generation cap" in e or "concurrency cap" in e:
        return "CONCURRENCY_CAP"
    # Transient SERVER-SIDE errors — the site is momentarily overloaded or erroring,
    # NOT a problem with this model or our inputs (e.g. the live "We're having
    # trouble processing your request right now… high demand. Please try again in a
    # few moments." failure). Distinct so the retry logic can treat it as "not the
    # model's fault": worth retrying, and must NOT count as a strike that would
    # eventually auto-skip a perfectly healthy model. Phrase-based only (no bare
    # "500"/"503" which could match dimensions/other text).
    # Only genuinely SERVER-STATE wording routes here. The bare "please try
    # again" / "try again later" were removed (2026-07-14 audit): lots of
    # DETERMINISTIC rejections (content-policy, validation) also end with a
    # polite "…please try again", and mislabeling those as transient made the
    # automation resubmit them the full 3× (wasted time/credits) AND never
    # learn/surface their real cause. The specific "try again in a few
    # [moments]" phrasing is kept — that one is characteristically transient.
    # "something went wrong" WAS REMOVED FROM THIS LIST, and it was the only entry here that is
    # not a description of anything. Every other phrase names a condition — high demand, service
    # unavailable, bad gateway, internal server error — and each is a genuine reason to try the
    # same model again in a minute. "Something went wrong" is the site declining to say, and it
    # comes back for deterministically broken models just as readily as for a blip.
    #
    # Being in this bucket meant it never consumed an attempt: the watcher re-queued it on every
    # pass, bounded only by the run's overall clock rather than by the three-attempt cap. A model
    # the site simply cannot run was resubmitted for as long as the run lasted, spending real
    # credits each time, and it was never reported as failed — so the one team who could fix it
    # never saw it.
    #
    # It now falls through to the normal buckets and is counted like any other failure: three
    # attempts, then red, then the report. Owner's call, 13 August.
    # A LINK THE SITE COULD NOT FETCH IS OURS, AND IT IS NOT TRANSIENT. Asked BEFORE the
    # transient test because "We had trouble processing your audio. Please ensure the audio
    # URL is a valid web address and try again" matches "trouble processing" and was filed
    # as the site being unwell. A transient costs no attempt, so Sync Lipsync - React 1 was
    # re-submitted with the SAME unreachable link up to six times, learned nothing, and its
    # real cause never reached the report. The site named our link; that is a verdict on
    # something we chose, and it belongs in a bucket that can act on it.
    if link_is_unreachable(e):
        return "LINK_UNREACHABLE"
    # THE MODEL'S OWN PAGE IS NOT THERE, which is neither a defect in the model nor anything we
    # filled. Three models answered "The page or resource you're looking for couldn't be found."
    # on all nine attempts across the three runs of 2026-08-30 — Decart - Lucy 2.5 (Realtime),
    # Decart - Lucy2 VTON (Realtime) and FLUX.2 [klein] Realtime, with a fourth Realtime model
    # already deactivated. Our catalogue lists them and the site does not.
    #
    # Filed as UNKNOWN it read like a mystery and cost three attempts each. It belongs in the
    # bucket that already exists for exactly this answer: MODEL_NOT_FOUND is owned by "ours"
    # and its diagnosis line already reads "Model name may have changed on the site — verify in
    # catalog", which is precisely the action. A stale catalogue entry IS our data problem, even
    # though the 404 comes from them.
    #
    # The existing rule needs the word "model" in the message and this wording has none, which
    # is the whole reason three models sat in the UNKNOWN pile for three runs. Nothing here
    # deactivates anything: that is the owner's call, never this code's guess.
    if "page or resource" in e and "couldn't be found" in e:
        return "MODEL_NOT_FOUND"
    if any(p in e for p in (
        "trouble processing", "high demand", "temporary issue", "try again in a few",
        "temporary technical", "temporary problem", "service unavailable",
        "temporarily unavailable", "internal server error", "bad gateway",
        "system-wide technical", "overloaded",
    )):
        return "TRANSIENT"
    if "timed out" in e or "timeout" in e:
        # WHOSE TIMEOUT IS IT. Both of these contain the word, and they mean opposite things:
        #
        #   the SITE's  — the generation ran past the time we allowed it. The model may well be
        #                 fine and merely slow, so raising its limit and trying again is right.
        #   OURS        — Playwright could not find something on the page and gave up waiting.
        #                 That is this app failing to drive the site, and it is the one kind of
        #                 failure this whole project exists to distinguish from the site's.
        #
        # Treating ours as the site's did three things wrong at once: it hid our own defect
        # behind a "the site was slow" verdict, it raised a limit that was never the problem so
        # the same failure took 50% longer to reach next time, and it re-queued the model, which
        # spends real credits on a submission that will fail the same way.
        #
        # They are told apart by the message, because Playwright names the call or the locator it
        # was waiting on — "locator.click: Timeout 30000ms exceeded", "waiting for locator(...)"
        # — and a site-side timeout never does.
        if any(p in e for p in (
            "waiting for locator", "waiting for selector", "locator.", "page.",
            "wait_for_selector", "wait_for_timeout", "ms exceeded", "playwright",
        )):
            return "AUTOMATION_TIMEOUT"
        return "TIMEOUT"
    if "generating" in e:
        return "NO_GENERATING"
    if "model" in e and any(w in e for w in ("select", "found", "search", "click")):
        return "MODEL_NOT_FOUND"
    # SOMETHING ONLY THE ACCOUNT HOLDER CAN SAVE. "The style ID you provided is not valid.
    # Please ensure it is a 32-character string" (Recraft v4, four variants), "Could not load
    # your custom model. Ensure the 'weight_name' field specifies a valid .safetensors file"
    # (Minimax H3 LoRA), "Provide at least one TRELLIS.2 LoRA checkpoint URL" (Trellis v2
    # LoRA) — all 2026-09-11. None is a value the app can invent or learn: each names an
    # asset that has to EXIST on the account or at a URL the owner controls, which is what
    # the schema says too (fields_that_must_reference_something_real). Filed with the
    # account's other limits so the report hands it to the one person who can act — not to
    # the web team as a site fault, and not to the app as a fill it keeps failing to make.
    # BEFORE the file-format arm below: "a valid .safetensors file" says "file", and that
    # arm latches local uploads for a week.
    if any(p in e for p in (
        "32-character string", "36-character", "style id", "valid .safetensors",
        "weight_name", "checkpoint url", "custom model", "existing v4 custom style",
    )):
        return "NEEDS_A_SAVED_ASSET"
    # File-format rejection (any media type): "Unsupported file type. Supported
    # formats: JPG, PNG…", "The video format you submitted isn't supported.
    # Please use .mp4 or .mov files.", etc. Checked BEFORE the generic
    # upload/image bucket so it isn't mis-classified as a plain UPLOAD_FAILED.
    # A FORMAT IS NOT ALWAYS A FILE'S FORMAT, and this arm could not tell the difference.
    # "The aspect ratio you entered is invalid. Please use 'auto' or a W:H format (e.g.,
    # 16:9)" contains both "format" and "please use", so a complaint about a value someone
    # TYPED was filed as a complaint about an uploaded FILE — and FILE_FORMAT is the bucket
    # that latches force_local for a WEEK. Vidu Q2 Pro (Reference) was pushed onto local
    # uploads for seven days by a bad aspect ratio, live on 2026-08-26:
    #
    #     ⚑ 'Vidu Q2 Pro (Reference)' hit a file-format error on a platform pick —
    #       forcing LOCAL uploads (safe formats) for the next week
    #
    # A wrong classification is expensive precisely because the buckets DO things. So the
    # loose arm now has to be about a file: either the message says so in words, or it names
    # an actual extension. The strict arms above it are unchanged — "unsupported file type"
    # and "supported format" are already unambiguous.
    # AND A VALUE SOMEONE ENTERED IS NEVER A FILE, whatever nouns surround it. "The image
    # size you ENTERED isn't valid. Please use the format 'WIDTHxHEIGHT'" (Smart Resize)
    # mentions an image and would otherwise pass the file test on that word alone — and be
    # answered by banning the picker for a week. The site reserves "entered", "typed" and
    # "you provided ... value" for things a person keys in; uploads are "uploaded".
    _a_typed_value = re.search(r'\byou (?:entered|typed|chose|selected)\b'
                               r'|\bvalue you\b|\byou entered\b', e) is not None
    _about_a_file = (not _a_typed_value) and (
        re.search(r'\b(file|upload|uploaded|image|video|audio|clip|photo|'
                  r'picture|media)\b', e) is not None
        or re.search(r'\.(mp4|mov|webm|mp3|wav|ogg|m4a|flac|jpe?g|png|gif|'
                     r'webp|avif|bmp|glb|obj|fbx|zip)\b', e) is not None)
    if ("unsupported file type" in e or "supported format" in e
            or (_about_a_file and "format" in e
                and ("isn't supported" in e or "not supported" in e
                     or "isnt supported" in e or "please use" in e))):
        return "FILE_FORMAT"
    # NO FACE IN THE PICTURE, which is a DIFFERENT cure from a missing body: the face pool
    # is portraits, the body pool is upper-body shots, and a model that wants a recognisable
    # identity is refused by a waist-up photo just as surely as by scenery. Checked BEFORE
    # the body rule because these messages say both words — "We couldn't detect a face in
    # your image. Please try another image with a clear, forward-facing view of a single
    # person" (Bytedance - Lynx and FLUX - PuLID (Identity), 2026-08-25, both handed general
    # scenery). Neither model's help text or schema mentions a face anywhere, so nothing
    # could have known this in advance — but the site said it plainly, once, and that is
    # exactly the kind of sentence this app is supposed to only need to be told once.
    if "face" in e and ("detect" in e or "couldn't find" in e or "could not find" in e
                        or "no face" in e or "clear" in e or "visible" in e):
        return "FACE_IMAGE"
    # The uploaded image doesn't show the person/body the model needs, e.g.
    # "We couldn't detect your complete upper body. Please ensure your upper
    # body is fully visible and clearly framed." Checked before the generic
    # image bucket so it routes to the upper-body pool, not a plain retry.
    if (("upper body" in e or "full body" in e or "complete body" in e)
            or ("body" in e and ("detect" in e or "visible" in e or "framed" in e or "isn't" in e or "not " in e))
            # "We can only process human subjects for this request" (Scail v2,
            # 2026-08-24, given a random landscape) — same cure as every body
            # complaint: draw from the person pool from now on.
            or ("human subject" in e and ("only" in e or "please" in e))):
        return "BODY_IMAGE"
    # The input VIDEO/audio has no detectable speech, e.g. "We couldn't detect
    # any speech in your video." The model needs a clip that actually contains
    # human speech — route to the curated speech pool (media_upload/
    # videos_speech or audio_speech). Checked before the generic bucket.
    if "speech" in e and ("detect" in e or "no speech" in e or "couldn't" in e
                           or "could not" in e or "didn't" in e or "no audible" in e):
        return "NO_SPEECH"
    if "upload" in e or "image" in e:
        return "UPLOAD_FAILED"
    return "UNKNOWN"


# ─────────────────────────────────────────────────────────────────────────────────────────────
# RECORD AND PERSIST, INSEPARABLY.
#
# record_failure and record_success change the hints dict; save_hints writes it. Fourteen call
# sites paired the two by hand, and the fifteenth did not — the one that runs on a model's FIRST
# failure, inside the submit loop, right before it is parked for the end-of-run retry. So the
# lesson from that failure sat in memory while the deferred retry's pre-emptive healer read
# load_hints() from DISK (its mtime cache makes that a different dict from the one the loop
# holds), replayed nothing, and burned the retry re-making the same mistake. The comment beside
# the site said the opposite, in good faith, because it looked exactly like its paired siblings
# seven lines below. Found 2026-09-10.
#
# One writer that does both means there is no such thing as recording without persisting. Both
# keep the return-the-dict contract callers rely on (`hints = learn_from_failure(...)`), and
# both keep the fact that record_* MUTATE the dict in place and return that same object — they
# do not rebind, whatever older comments said; see tests/test_a_parked_model_still_learns.
#
# A SAVE THAT FAILS IS LOUD, NOT FATAL. save_hints raises if the file stays locked after ten
# retries. That is right where a bare save_hints stood, but the first-failure site sits inside
# the submit loop, where a raise is caught as THE MODEL'S error and "could not write
# model_hints.json" would be recorded against a model that had done nothing wrong. So a failure
# to persist is printed in full and the lesson stays in memory for the next save to carry.
# ─────────────────────────────────────────────────────────────────────────────────────────────
def learn_from_failure(hints, model_name, error_msg, used_timeout, upload_sources=None):
    """record_failure + save_hints. Returns the (same, mutated) dict.

    upload_sources: the provenance THIS submission carried (the pending item's snapshot),
    when the failure is being recorded later than the model ran; None means "the model is
    current — judge by the live record"."""
    hints = record_failure(hints, model_name, error_msg, used_timeout,
                           upload_sources=upload_sources)
    _persist_or_say_so(hints, model_name)
    return hints


def learn_from_success(hints, model_name):
    """record_success + save_hints. Returns the (same, mutated) dict."""
    hints = record_success(hints, model_name)
    _persist_or_say_so(hints, model_name)
    return hints


def _persist_or_say_so(hints, model_name):
    try:
        save_hints(hints)
    except Exception as _e:
        print(f"  learning: could NOT write model_hints.json after recording {model_name!r} "
              f"({str(_e)[:100]}) — the lesson is in memory and the next save will carry it")


def record_failure(hints, model_name, error_msg, used_timeout, upload_sources=None):
    """Update hints after a model fails. Returns updated hints dict.

    WHOSE UPLOADS ARE JUDGED. The force-local latch asks "did a platform pick feed this
    model?". _UPLOAD_SOURCES is the LIVE answer — cleared per model by the main loop — but
    the confirmation watcher records failures minutes later, for models the loop finished
    with long ago, and until 2026-09-10 judged model A's rejection by model B's uploads
    (16 models latched wrongly, at least 9 against "Stop requested"). The watcher now hands
    in the snapshot the submission carried; the main loop, whose live record IS this
    model's, hands in nothing."""
    _sources = _UPLOAD_SOURCES if upload_sources is None else dict(upload_sources or {})
    hint = hints.get(model_name, {})
    error_type = classify_error(error_msg)
    hint['last_error'] = error_msg
    hint['last_error_type'] = error_type

    # THE RULE THE SITE JUST STATED, remembered here because this is the one function every
    # failure reaches — the inline rejection, the queue watcher's five terminal branches and
    # the edit round all end up here. The numeric half used to be learned only on the inline
    # path (beside the reactive heal), so a limit stated in a DELAYED refusal had no route to
    # disk at all; the character-cap half was never learned anywhere. Fifteen refusals in the
    # run of 2026-08-25 stated an obeyable rule and taught this app nothing.
    try:
        _stated = the_rule_the_site_stated(error_msg)
        if _stated:
            _label, _rule = _stated
            if _save_learned_constraint(model_name, _label, _rule):
                _what = (f"between {_rule['min']:g} and {_rule['max']:g}"
                         if _rule.get('min') is not None and _rule.get('max') is not None
                         else f"no more than {_rule['max']:g}" if _rule.get('max') is not None
                         else f"at least {_rule['min']:g}" if _rule.get('min') is not None
                         else f"{_rule.get('max_chars')} characters at most")
                print(f"  ⚑ '{model_name}' learned from the site's own words: "
                      f"{_label} must be {_what} — obeyed from the next attempt on")
    except Exception:
        pass

    # A REJECTION THAT NAMES A PREREQUISITE IS LEARNED HERE, wherever it arrived from.
    #
    # The in-the-moment healer only ever sees a rejection that comes back while we are still
    # standing on the form. Meshy v6 (Multi Image) was rejected for PBR-without-texturing
    # AFTER the job had been submitted — the site accepted it and failed it seven seconds
    # later — so the healer never ran, nothing was learned, and the same combination went out
    # on the next attempt and the next run.
    #
    # This is the one place EVERY failure passes through, whenever it arrives. Learning the
    # pair here means the very next attempt sets the switch before pressing Create, with no
    # form access needed at the moment of failure. Never raises: a lesson we cannot record
    # must not turn into a second failure.
    try:
        _pair = parse_prerequisite_from_error(error_msg)
        if _pair:
            _trigger, _needs = _pair
            remember_prerequisite(model_name, _trigger, _needs)
            print(f"  learned from the rejection: '{_trigger}' needs '{_needs}' — the next "
                  f"attempt will switch it on before pressing Create")
    except Exception as _e:
        print(f"  could not learn from that rejection ({str(_e)[:60]})")

    # TRANSIENT = a momentary site-side error (overload / "try again in a few
    # moments"), NOT a defect in this model or our inputs. Record it for
    # visibility but do NOT increment consecutive_failures and learn nothing —
    # otherwise a run of transient site hiccups would wrongly push a perfectly
    # healthy model past MAX_CONSECUTIVE_FAILURES and get it auto-skipped on
    # future runs. The per-run attempt cap (MAX_MODEL_ATTEMPTS) still bounds how
    # many times it's retried within a single run, so this can't loop forever.
    if error_type == "TRANSIENT":
        # A CONDITION THAT NEVER LIFTS IS NOT WEATHER. The reasoning above is right about a
        # genuine hiccup and had no memory of how often the hiccup struck, so a PERMANENT
        # failure wearing a transient message stayed invisible for as long as it liked.
        #
        # Measured across the three runs of 2026-08-30: fifteen models answered "We're
        # experiencing a temporary technical issue. Please try again in a few moments." on every
        # attempt of every run, and thirty of the thirty-two failures filed as site-side had
        # never once succeeded. LTX v2 sat at consecutive_failures: 0 the whole time — retried
        # six times a run, learning nothing, because this branch returns before every learner
        # below it.
        #
        # So the message is believed until the evidence says otherwise: once a model has hit it
        # a whole run's worth of times and has never produced a success, it falls through and is
        # diagnosed like any other failure. Nothing here decides it is OUR fault — it decides
        # only that "try again in a few moments" has stopped being a description of it.
        hint['transient_hits'] = int(hint.get('transient_hits') or 0) + 1
        if hint['transient_hits'] < _TRANSIENT_PATIENCE or hint.get('ever_succeeded'):
            print(f"  ⓘ '{model_name}' hit a transient site error (not counted against the "
                  f"model): {error_msg[:80]}")
            hints[model_name] = hint
            return hints
        print(f"  '{model_name}' has answered 'temporary' {hint['transient_hits']} times and "
              f"has never succeeded — that is not a hiccup, so it is being diagnosed like any "
              f"other failure from here on")

    hint['consecutive_failures'] = hint.get('consecutive_failures', 0) + 1

    # Accumulate DISTINCT recent errors so a model with MULTIPLE defaulted-wrong
    # fields gets ALL of them corrected on the next attempt, not just the latest.
    # F5 TTS is the motivating case: over-long text AND a deprecated model
    # variant (E2-TTS) — proactive self-heal applying only last_error fixes one
    # and the other returns, oscillating forever. Keep the last few; proactive
    # self-heal replays each. Cleared on success (see the recovery reset).
    _recent = hint.get('heal_errors', [])
    if error_msg and error_msg not in _recent:
        _recent.append(error_msg)
    hint['heal_errors'] = _recent[-4:]

    # If a previously-LEARNED secondary-text value is now being rejected (the
    # field's valid set changed, or we once learned a wrong one), FORGET it so the
    # next run re-derives from the tooltip / falls back to blank instead of
    # replaying the bad value forever. Only on a value-rejection phrasing (not a
    # file/credit/access error, which isn't about a text field's contents).
    _el = (error_msg or "").lower()
    if hint.get('text_field_values') and \
            any(p in _el for p in (
                "isn't an option", "is not an option", "not an option", "not a valid",
                "not valid", "invalid", "not available", "isn't recognized", "not recognized",
                "isn't supported", "not supported", "from the list", "from the provided",
                "please select", "must be one of", "pick a different", "choose a different",
                "unavailable", "doesn't exist", "does not exist")) and \
            not any(p in _el for p in ("url", "file", "credit", "download", "access", "upload")):
        hint.pop('text_field_values', None)
        _LEARNED_TEXT_VALUES.pop(model_name, None)
        print(f"  forgot learned secondary-text value(s) for '{model_name}' — server rejected one; will re-derive next run")

    # THE URL FIELD NAMED ITS OWN CURE. "We couldn't process your file. Please ensure
    # the link is a valid HTTPS URL or a Data URI" (Kling v3 [Pro] Turbo, 2026-08-22,
    # against an R2 link that three other models accepted the same hour). When a
    # platform pick was involved, remember that this model's URL fields want the bytes
    # inline — future picks stay platform-sourced, delivered as base64. Never a
    # force-local: the owner's rule is that a failure adapts the mechanism, it does
    # not retreat to the pools.
    _el2 = (error_msg or "").lower()
    # AND THE INVERSE UNLEARNS ITSELF. Kling v3 [Standard] Turbo, 2026-08-22: a mis-fill
    # bug produced a rejection that taught "this model wants Data URIs" — and its backend
    # answers Data URIs with "URL must use HTTP or HTTPS protocol". When the site says
    # that TO a model carrying the data-uri lesson, the lesson was wrong: drop it, so one
    # bad inference can never fail a model forever.
    if 'url must use http' in _el2 and hint.get('url_wants_data_uri'):
        hint.pop('url_wants_data_uri', None)
        _URL_WANTS_DATA_URI_MODELS.discard(model_name)
        print(f"  '{model_name}' rejected a Data URI ('URL must use HTTP or HTTPS') — "
              "unlearning url_wants_data_uri; plain links again from now on")
    if ('data uri' in _el2 and ('valid https url' in _el2 or "couldn't process your file"
                                in _el2 or 'could not process your file' in _el2))             and 'platform' in _sources.values():
        if not hint.get('url_wants_data_uri'):
            hint['url_wants_data_uri'] = True
            _URL_WANTS_DATA_URI_MODELS.add(model_name)
            print(f"  ⚑ '{model_name}' rejected a plain URL and asked for a Data URI — "
                  "future platform picks for it will be delivered as base64")

    # THREE COMPLAINTS, ONE CURE, and only one of them was reaching it. Forcing a LOCAL file is
    # the answer whenever the trouble is that we cannot SEE what we sent — and a format we can
    # read off the name is the least of those. From the run of 2026-08-30:
    #
    #   "Your video is too short. Please submit videos that are at least 3.3 seconds long."
    #   "The audio you provided is too short. Please use audio that is at least 10 seconds."
    #   "We couldn't access the file from the URL you provided."
    #
    # Every clip in our own pools clears those minimums — the audio is 12 to 24 seconds and the
    # video 5 to 11 — so a model refused for a clip that is too SHORT was not sent one of ours.
    # A hosted or library URL has no duration we can measure without downloading it, and no
    # guarantee the site's own fetcher can reach it. A local file has both: it is measured
    # before it is offered and trimmed to fit when it has to be.
    #
    # The format branch below already had this exact reasoning and this exact expiry. It was
    # simply gated on the one complaint that names a file EXTENSION.
    _force_because = None
    if error_type == "FILE_FORMAT":
        _force_because = "a file-format error"
    elif _heal_means('about_a_file', _el2) and (
            _heal_means('too_short', _el2) or _heal_means('must_match_in_length', _el2)):
        _force_because = "a clip whose length we could not vouch for"
    elif _heal_means('a_link', _el2) and _heal_means('could_not_be_reached', _el2):
        _force_because = "a link the site could not fetch"
    if _force_because:
        # Learn it: for the next week this model uploads a LOCAL (safe-format)
        # file instead of a platform pick — but ONLY when a platform pick was
        # actually involved this attempt (provenance, see _UPLOAD_SOURCES).
        # When every file came from our own curated pools, banning the picker
        # fixes nothing and silently costs the model its 75% forever — which is
        # exactly how 16 models ended up latched by 2026-08-22, several of them
        # against "Stop requested" and site-outage messages. Timestamped so the
        # latch EXPIRES (see _force_local_still_stands): a real format problem
        # re-latches within one run of the retest.
        if 'platform' in _sources.values():
            import time as _t
            hint['force_local'] = True
            hint['force_local_at'] = _t.time()
            hint['force_local_because'] = (error_msg or '')[:160]
            _FORCE_LOCAL_MODELS.add(model_name)
            print(f"  ⚑ '{model_name}' hit {_force_because} on a platform pick — forcing "
                  f"LOCAL uploads (measured, trimmable, ours) for the next week")
        else:
            print(f"  '{model_name}' hit {_force_because} but every file came from our own pools "
                  f"— not latching force-local (the picker wasn't involved)")

    # LEARN THE FORMATS WHENEVER THE MESSAGE NAMES THEM, whatever bucket it landed in.
    #
    # This used to sit inside the FILE_FORMAT branch above, and Bytedance - OmniHuman v1.5 is
    # what that cost: "The audio file you uploaded isn't supported. Please use a .wav or .mp3
    # file." classifies as UPLOAD_FAILED, so the learning never ran — and the model failed the
    # same way three times in a row while the parser could read the answer out of the sentence
    # perfectly well.
    #
    # The gate on the CLASSIFICATION was always the wrong one. A message that names the formats
    # it accepts has told us what to do regardless of which bucket it fits, and the parser
    # returns nothing when no formats are named, so this is self-limiting: it can only fire on a
    # message that actually lists them.
    #
    # force_local stays under FILE_FORMAT deliberately — that is the bigger hammer (it stops the
    # model exercising platform picks at all), and it should keep needing the stronger signal.
    _fmts = _parse_allowed_formats(error_msg)
    if _fmts:
        store = hint.get('allowed_formats') or {}
        for _mt, _exts in _fmts.items():
            # keep the intersection with any prior learning (tightening only)
            prior = store.get(_mt)
            store[_mt] = sorted(set(_exts) & set(prior)) if prior else sorted(set(_exts))
            if not store[_mt]:
                store[_mt] = sorted(set(_exts))
        hint['allowed_formats'] = store
        _LEARNED_FORMATS[model_name] = store
        print(f"  ⚑ '{model_name}' learned accepted formats {store} — future uploads will use these")

    if error_type == "FACE_IMAGE":
        # Learn it: this model needs a real, detectable human face. From now on its image
        # comes from media_upload/images_face/ instead of the general pool. Self-corrects
        # on the next run and on this run's own delayed retry, exactly like needs_body.
        hint['needs_face'] = True
        _NEEDS_FACE_MODELS.add(model_name)
        print(f"  ⚑ '{model_name}' needs a clear human face — will use the face image pool from now on")

    if error_type == "BODY_IMAGE":
        # Learn it: this model needs an upper-body person photo. From now on it
        # draws its image from media_upload/images_body/ instead of the general
        # pool (which had no guaranteed visible upper body). Self-corrects next run.
        hint['needs_body'] = True
        _NEEDS_BODY_MODELS.add(model_name)
        print(f"  ⚑ '{model_name}' needs a clear upper body — will use the upper-body image pool from now on")

    if error_type == "NO_SPEECH":
        # Learn it: this model needs an input clip that actually contains human
        # speech. From now on its video/audio upload draws from the curated
        # speech pool (media_upload/videos_speech, audio_speech) instead of the
        # general pool (usually silent b-roll). Self-corrects next run — and the
        # SAME run, since the delayed-failure retry reloads this flag.
        hint['needs_speech'] = True
        _NEEDS_SPEECH_MODELS.add(model_name)
        print(f"  ⚑ '{model_name}' needs audible speech in its input — will use the speech pool from now on")

    if _PLAN_ERROR_RE.search(error_msg or ''):
        # DIAGNOSTIC ONLY — never learn/avoid (user decision 2026-07-14):
        # plan-gated options are a SITE-side bug the team wants to keep seeing
        # in failure reports. Name the likely culprits for their bug write-up:
        # the exact feature when the error quotes one ("The 'Micro' feature
        # isn't included..."), else every option this attempt clicked.
        _quoted = re.search(r"['‘\"“]([^'’\"”]{2,40})['’\"”]\s+feature", error_msg or '')
        if _quoted:
            print(f"  ⓘ '{model_name}' plan-gated feature (SITE bug, not avoided): '{_quoted.group(1).strip()}'")
        else:
            clicked = sorted({c.strip() for c in (_LAST_CLICKED_OPTIONS.get(model_name) or []) if c and c.strip()})
            if clicked:
                print(f"  ⓘ '{model_name}' plan-gated option among this attempt's picks (SITE bug, not avoided): {clicked}")

    if error_type == "INSUFFICIENT_CREDITS":
        print(f"  !! '{model_name}' requires credits — will be skipped until credits are topped up")
    elif error_type == "AUTOMATION_TIMEOUT":
        # NOT ESCALATED, and deliberately so. The model's time limit had nothing to do with this
        # — we could not find something on the page. Raising it would only make the same failure
        # take longer to arrive, and would quietly turn our bug into a fact about the model.
        print(f"  ! '{model_name}' — OUR automation timed out driving the page, not the site: "
              f"{error_msg[:110]}")
    elif error_type == "TIMEOUT":
        # Escalate timeout by 50% so next run gives it more room
        current = hint.get('timeout_override', used_timeout)
        hint['timeout_override'] = int(current * 1.5)
        print(f"  ^ Timeout for '{model_name}' escalated to {hint['timeout_override']}s for next run")

    hints[model_name] = hint
    return hints


def record_success(hints, model_name):
    """Reset consecutive failure count on success. Keep any timeout override (it was needed)."""
    hint = hints.get(model_name, {})
    if hint.get('consecutive_failures', 0) > 0:
        print(f"  OK '{model_name}' recovered — resetting failure count")
    hint['consecutive_failures'] = 0
    # PROOF THIS MODEL CAN WORK, which is what buys it unlimited patience with a transient
    # message. Without it, one genuine site outage during a long run could push a healthy model
    # past _TRANSIENT_PATIENCE and start blaming it for the weather.
    hint['ever_succeeded'] = True
    hint.pop('transient_hits', None)
    # Clear accumulated self-heal errors — they've been resolved (or were never
    # the real cause); keeping them would replay stale corrections every future
    # run. last_error is left as a record but no longer drives proactive heal
    # once consecutive_failures is 0.
    hint.pop('heal_errors', None)
    # LEARN the secondary-text values that just SUCCEEDED for this model, so the
    # next run reuses them straight away (including a learned blank "" — e.g.
    # HeyGen's Style Id works empty). Merge so values learned for fields not seen
    # this run are kept. This is what makes the intelligent filler smarter over
    # time instead of re-deriving from the tooltip every run.
    _vals = _LAST_SUBMITTED_TEXT_VALUES.get(model_name)
    if _vals:
        store = hint.get('text_field_values') or {}
        store.update(_vals)
        hint['text_field_values'] = store
        _LEARNED_TEXT_VALUES[model_name] = dict(store)
    hints[model_name] = hint
    return hints


# Hard cap on total submit attempts per model in one run. A genuinely broken /
# flaky model (e.g. one that starts then fails server-side every time) must not
# be resubmitted forever — it wasted many credits before this cap. Counted in
# _model_fail_counts (shared between the main loop and the watcher task, which
# run in the same process). Reset only on a REAL completed success, never on a
# mere resubmit-that-started (started != succeeded under pipelining).
MAX_MODEL_ATTEMPTS = 3

# HOW LONG "TEMPORARY" IS BELIEVED. See the TRANSIENT branch in record_failure: a genuine site
# hiccup must not count against a healthy model, and a permanent failure wearing a transient
# message must not hide behind that forever. Six is two full runs' worth of attempts for one
# model — comfortably more than any real outage this app has seen inside a single run, and far
# less than the eighteen-plus that fifteen models racked up over three runs while nothing looked
# at them. A model that has ever succeeded is never subject to it at all.
_TRANSIENT_PATIENCE = 6


# ── The deferred-retry accounting ─────────────────────────────────────────────────────────────
#
# EXTRACTED SO A TEST CAN ASK RATHER THAN COPY. The loop that uses these is inside main(),
# interleaved with browser calls, and cannot be driven from a test — so the suite that checks this
# kept its own retry loop and described it as "the engine's own retry accounting, driven directly".
# It was not driven directly; it was rewritten, and only the rewrite was ever exercised.
#
# The LOOP genuinely belongs where it is. The RULES do not: they are arithmetic over a dictionary,
# and both the engine and the test can call them, so the two can no longer disagree.

# ── Claiming delayed failures ─────────────────────────────────────────────────────────────────
#
# WHAT A DRAIN DOES BEFORE IT RETRIES ANYTHING: take the entries that are its business out of the
# file, and put the rest back. Two rules live in that one sentence, and both matter.
#
#   The file must be rewritten BEFORE the retries run, not after. A crash halfway through a drain
#   that had not yet claimed leaves every entry sitting there for the next drain to pick up and
#   submit again — real credits, twice, for a model that may already have succeeded.
#
#   `.get("name")`, never `["name"]`. A malformed note with no name raised KeyError inside the
#   filter, nothing wrapped the call, and one bad record aborted the entire round.
#
# Extracted because the suites that check this had each re-enacted it — writing a file, splitting
# it by phase, rewriting it, and asserting against their own arrangement. The ORDER is the thing
# under test and the order was theirs, not the engine's.

def claim_delayed(entries, phase, known_names=None):
    """Split a delayed-failure list into (what this drain takes, what it leaves behind).

    `known_names` scopes it further: a drain only claims entries for models in the round it is
    actually running, so a leftover note from an earlier queue is left where it is rather than
    retried against a model nobody asked for.

    A RECORD WITH NO PHASE IS A MAIN-RUN RECORD, and that is history rather than a guess: the
    phase field was added when the edit round was, so everything written before it is main. The
    main drain has always read it that way and the edit drain has always not. Flattening the two
    would have quietly handed every pre-phase record to whichever drain ran first."""
    def mine(d):
        if d.get("phase", "main") != phase:
            return False
        return True if known_names is None else d.get("name") in known_names

    return [d for d in entries if mine(d)], [d for d in entries if not mine(d)]


def has_attempts_left(name, attempts_spent, max_attempts=MAX_MODEL_ATTEMPTS) -> bool:
    """Is this model still owed another attempt?

    The default of 1 is deliberate and is the reason this is a function rather than a comparison
    written out at the call site: a model reaching the deferred queue has ALREADY had its inline
    attempt. Treating an absent entry as zero would quietly hand out a fourth.
    """
    return attempts_spent.get(name, 1) < max_attempts


def retry_guard_limit(queue_length: int, max_attempts=MAX_MODEL_ATTEMPTS) -> int:
    """How many times round the deferred-retry loop is too many.

    A hard ceiling on top of the per-model tally. The tally already bounds this, and that is the
    point: if the accounting is ever wrong, the failure must be a stop and a message rather than a
    spin at the end of a run — which would look exactly like the stall this whole mechanism exists
    to remove.
    """
    return queue_length * max_attempts + 10


_model_fail_counts = {}   # name -> confirmed failures this run
