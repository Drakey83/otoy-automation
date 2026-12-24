"""Every way a file slot gets filled from the PLATFORM's own library — policy, not plumbing.

This module is the E5 cut of the structure campaign (2026-08-24): oa_upload.py had grown to
4,389 code lines because two different jobs lived in one file. The physical mechanics of
getting a file into a slot — the chooser, the crop-OK, the in-flight upload tracker, the
type-safety chokepoint, the slot-clearing and form-state reading — STAYED in oa_upload.
What moved here is the POLICY layer that sits on those mechanics and decides where a pick
comes from:

  * THE ROLL — the_models_media_roll / set_local_roll_quota: one 25/75 local-vs-platform
    roll per model, with a per-run quota so a whole queue cannot land local by chance.
  * THE DOORS — fill_image/video/audio_slot_with_the_split and the select_*_from_platform
    odds functions: the single place the split is allowed to be decided, per slot.
  * THE PICKER DRIVING — _pick_image_from_platform, _click_random_item and the descent:
    clicking a file in the site's own picker window the way a customer would.
  * THE URL ROUTE — _random_platform_url and friends: the power-user Use-URL path that
    reaches the whole library, with every local-path constraint carried along.
  * THE NETS — _ensure_schema_file_inputs (schema safety net), _populate_all_empty_file_slots
    (the Create-fallback sweep) and _replace_ghost_prefill (site-remembered files).

The import direction is one-way BY DESIGN and the DAG suite holds it: this module imports
the mechanics from oa_upload; oa_upload knows nothing about this module. Everything above
(oa_profiles, oa_form_fillers, otoy_automation, oa_create, oa_selfheal) imports the doors
from HERE — their true home — not through a re-export.

Vocabulary, for grepping: "the door" = the one function allowed to decide a slot's source;
"the split" = the 25/75 rule; "the descent" = scrolling the picker's lazy grid to a random
real depth; "a leak report" = the loud line printed whenever platform-rolled media falls
back to a local file anyway.
"""

import os as _os
import random
import re as _re_btn
from collections import deque as _deque
import time as _time

import environment_config as _env_cfg
from oa_masks import the_model_wants_a_mask
from oa_slot_boundary import (with_slot_stop, BROWSE_BUTTON_FIELD_NAMES_JS,
                              REACT_SET_VALUE_JS)
from oa_current_model import RUN, _records_a_failed_upload
from oa_learning import (_FORCE_LOCAL_MODELS, model_url_field_wants_data_uri,
                         note_landing, note_upload_source)
from oa_media_pools import (
    _AUDIO_EXTS, _IMG_EXTS, _LOCAL_AUDIO, _LOCAL_AUDIO_SPEECH, _LOCAL_IMAGES,
    _LOCAL_IMAGES_FACE, _LOCAL_MEDIA_ODDS, _LOCAL_VIDEOS, _LOCAL_VIDEOS_SPEECH,
    _AVOID_LAST, _VIDEO_EXTS, _audio_pool_for_model, _image_pool_for_model,
    _model_needs_body_image, _model_needs_speech_video, _pick_local_media,
    _video_pool_for_model, a_content_type_fits, local_pool_stems, remember_content_type,
    the_content_type_seen, the_longest_a_pick_may_be, the_order_to_try_urls_in,
    the_rules_a_pick_must_satisfy, url_pool_for,
)
from oa_model_knowledge import (
    _AVATAR_AUDIO_NAME_RE, _input_fps_for, _load_model_schemas,
    the_image_and_prompt_must_be_one_pair,
    a_slot_no_file_of_ours_belongs_in,
    a_file_of_this_kind_is_dropped_by,
    _model_needs_face_image,
    _model_needs_speech_audio,
    the_required_files_that_are_a_siblings,
)
from oa_cancel import _sleep_unless_stopped, _stop_requested as _cancel_stop_requested
from oa_retired_pictures import _PICK_LOOKS_RETIRED_JS, _retired_image_hashes   # the retired pool's content gate
# The mechanics this policy layer drives. One direction only: oa_upload never imports back.
# _UPLOAD_TRACKER / _SLOT_LOADED / _SLOT_FOLDERS are the SHARED mutable objects themselves —
# this module mutates them and must never rebind them, or the two modules would silently
# hold two copies (the exact disease test_binding_cohesion exists to catch).
from oa_upload import (
    _IS_DEV_ENV, _SLOT_FOLDERS, _SLOT_LOADED, _UPLOAD_TRACKER, _clear_media_slot,
    _detect_slot_media_type, _dismiss_file_preview_modal, _handle_image_bounds_dialog,
    _has_unfilled_required_media_slot, _resolve_ref_image_path, _schema_file_media_type,
    _settle_until, _upload_image_smart, _upload_local_file, _upload_local_file_by_label,
    _uploads_in_flight, place_file_in_slot, record_slot_upload,
)


# Within the platform picker, weight "Uploaded Files" 3:1 over "Generated
# Media" — usage-history analysis tied a cluster of "couldn't access the file
# from the URL" failures to stale/expired Generated Media assets.
# Order: [Generated Media, Uploaded Files]. GENERATED FIRST AND FAVOURED, 7:3 — the
# owner's explicit ask (2026-08-22): "I would really like you to choose 'Generated
# media' more then you use 'Uploaded files' so that we get much more variety."
# Uploaded Files is our own pool re-shown by the site, so picks from it look exactly
# like local uploads; Generated Media is where visible variety lives. This REVERSES
# the old 1:3 uploaded-heavy stance (which existed because generated assets can go
# stale and fail with "couldn't access the file") — the owner prefers the variety
# and a stale pick fails visibly, which is what this app is for.
# [Generated Media, Uploaded Files]. GENERATED IS WHERE THE VARIETY IS — ~15,855 generations
# against an Uploaded-files library that is roughly a quarter our own fifty numbered pool
# images by weeks of past runs. At 7:3 nearly a third of every platform pick came from the half
# that repeats: "why are there so many apple images... I should not see this much repetition".
# 19:1 rather than 20:0 on purpose — Uploaded Files is still a real customer path, and a model
# the Generated grid cannot fill still has somewhere to go. A trickle now, not a third.
_PLATFORM_SOURCE_WEIGHTS = [19, 1]


# HOW a platform pick is DELIVERED — [picker-window clicks, Use-URL pastes]. The
# owner's option 3 (2026-08-23): mostly the customer path, a minority through the
# URL switch. This briefly flipped to URL-majority the same night on the claim that
# clicks could not reach deep files — the owner rejected that ("if I can do it
# manually as a human it is something you can automate in code") and was right: the
# grid is an infinite loader, so the DESCENT in _click_random_item now scrolls to
# the bottom a random number of times, waiting for each new page to mount, exactly
# like a human browsing deep. Clicks are the majority again, as chosen.
_PLATFORM_DELIVERY_WEIGHTS = [7, 3]

# HOW DEEP a click browses before it picks. See the descent in _click_random_item.
_DESCENT_MAX_STEPS = 40     # page-loads; sqrt-weighted, so most browses go most of the way
_DESCENT_BUDGET_S = 12      # ...but never more than this on one pick, whatever the grid does


# BOUNDED QUEUES, not lists that three separate places remembered to trim. The same
# append-then-pop-if-too-long was written out three times; a deque with a maxlen IS that,
# and it cannot be the one place somebody forgets.
_recent_platform = {k: _deque(maxlen=_AVOID_LAST) for k in ('image', 'video', 'audio')}


# WHAT WAS PICKED ACROSS RUNS, not just within one. "I am seeing local files over and
# over again" (2026-08-23) was partly repetition itself: the in-run recent-list reset
# with every process, so back-to-back runs re-picked the same narrow set night after
# night. The last few hundred picked names persist to disk and both pick routes skip
# them; a name ages out after the list fills, so nothing is banned forever.
_RECENT_PICKS_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                   'recent_platform_picks.json')
_RECENT_PICKS_KEEP = 300
_RECENT_PICKS_CACHE = None


# ONE SHAPE, BECAUSE TWO ROUTES SHARE THIS LIST AND WROTE IT TWO WAYS.
# The dialog route stores what the card's button says — "Select 18_1024x1024.png" — and the
# API route stores the bare file name — "18_1024x1024.png". Both then filtered against the
# SAME list using their own shape, so every pick either route made was invisible to the other
# and could be picked again immediately. The owner saw the result as seven identical apples in
# one page of history; the store itself shows "select 18_1024x1024.png" eight times and
# "select 44_1024x1024.png" seven. The comment two routes above already says "which is how one
# card got clicked 7 times" — that was the in-run half of exactly this, fixed on its own.
_PICK_CHROME = _re_btn.compile(r'^\s*(?:select|choose|use|view)\b[\s:-]*', _re_btn.I)
_PICK_KEY_MAX = 50          # the dialog route reads a label; long prompts are cut to this


def the_key_for_a_pick(text):
    """What a picked item is called, in the one form both routes compare on.

    Strips the button chrome a label carries and the path/query a URL carries, so a card
    reading "Select 18_1024x1024.png" and an API row named "18_1024x1024.png" are recognised
    as the same thing. A label with no file name in it (generated rows are often labelled with
    their prompt) keeps its wording, which is still stable enough to match itself.
    """
    s = ' '.join(str(text or '').split()).lower()
    s = _PICK_CHROME.sub('', s)
    s = s.split('?')[0].replace('\\', '/').rstrip('/')
    if '/' in s and '.' in s.rsplit('/', 1)[-1]:
        s = s.rsplit('/', 1)[-1]          # a URL, or a path — the file name is the identity
    return s[:_PICK_KEY_MAX].strip()


def _recent_picks():
    """The persisted list of recently picked platform items (newest last), one shape.

    NORMALISED ON THE WAY IN, so the three hundred already on disk in the old two shapes start
    matching each other today rather than after they age out."""
    global _RECENT_PICKS_CACHE
    if _RECENT_PICKS_CACHE is None:
        try:
            import json as _json
            with open(_RECENT_PICKS_FILE, encoding='utf-8') as _f:
                _raw = [str(x) for x in _json.load(_f)][-_RECENT_PICKS_KEEP:]
            _RECENT_PICKS_CACHE = [k for k in (the_key_for_a_pick(x) for x in _raw) if k]
        except Exception:
            _RECENT_PICKS_CACHE = []
    return _RECENT_PICKS_CACHE


def _remember_pick(name):
    """Persist a picked name so the NEXT run avoids it too. Never raises."""
    key = the_key_for_a_pick(name)
    if not key:
        return
    try:
        cache = _recent_picks()
        cache.append(key)
        del cache[:-_RECENT_PICKS_KEEP]
        _env_cfg.atomic_write_json(_RECENT_PICKS_FILE, cache, attempts=2, delay=0.1)
    except Exception:
        pass


def _model_forces_local(name):
    """True if this model previously failed with a file-format error and should
    now always upload a local (safe-format) file instead of a platform pick."""
    return bool(name) and name in _FORCE_LOCAL_MODELS


def _wants_a_data_uri(spec):
    """Does this field ask for base64 image DATA rather than a file or a link?

    The site says so in its own words, and we were not listening. Two models failed six
    times between them with a message that reads like a broken page and is not:
    "We couldn't find the page or feature you requested."

      FLUX.2 [klein] Realtime        'Base64-encoded image data URI for editing. CDN URLs
                                      are not supported for realtime.'
      Decart - Lucy 2.5 (Realtime)   'Reference image (data URI, JPEG/PNG/WebP, min
                                      512x512) for character swap'

    We uploaded a file. A realtime endpoint takes the image inline, as text, so an upload
    reference means nothing to it. The sibling Decart models that DO work take a Video File
    described as 'URL of the video to edit' — an ordinary upload — which is why four of them
    passed in the same run and these two did not.
    """
    blob = ' '.join(str(spec.get(k) or '') for k in ('description', 'title')).lower()
    return 'data uri' in blob or 'data:image' in blob or 'base64' in blob


def _as_data_uri(path):
    """Read a local image and return it as a data: URI, or None if that is not possible."""
    import base64 as _b64
    import mimetypes as _mt
    try:
        mime = _mt.guess_type(path)[0] or 'image/png'
        with open(path, 'rb') as f:
            raw = f.read()
        # A data URI carries the whole file inline. Past a few megabytes it stops being
        # something a form field will accept, so refuse rather than paste a value that will
        # be truncated or rejected for length. A smaller file is a better answer than a
        # broken one.
        if len(raw) > 4 * 1024 * 1024:
            print(f'  data-uri: {_os.path.basename(path)} is {len(raw)//1024}KB — too big to '
                  f'inline; leaving the field for another path')
            return None
        return f'data:{mime};base64,' + _b64.b64encode(raw).decode('ascii')
    except Exception as e:
        print(f'  data-uri: could not encode {path}: {e}')
        return None


# FINDING THE URL BOX AND FILLING IT — written out twice, word for word bar one word.
#
# Both Use-URL fills did the same thing once their toggle was clicked: gather every visible box
# whose placeholder shows an https example, refuse the ones that are really prompts or weights
# paths, then climb from each until the surrounding block carries the field's own words. The
# ONLY difference between the two copies was `every` against `some` — must the block contain
# ALL of the field's words, or just one — so that is the argument.
#
# Two copies is how a rule drifts apart. Both the prompt guard and the weights guard had to be
# written twice here, and the second copy is the one a later fix forgets.
_FILL_THE_URL_BOX_JS = with_slot_stop("""(args) => {
    const {words, url, matchAll} = args;
    VIS_DECL
    // URL boxes on this site show an https example as placeholder.
    const cands = Array.from(document.querySelectorAll(
        'input[type="text"],input[type="url"],input:not([type]),textarea'
    )).filter(el => vis(el) && /^https?:/i.test((el.placeholder || '').trim())
        // NEVER a prompt-like box: on Pixverse v5 (Effects) the matched field submitted as
        // the PROMPT — the owner found an R2 URL sitting in a generation's prompt text with
        // image_url empty, 2026-08-22. A real URL box's words never mention prompt.
        && !/prompt/i.test(el.placeholder || '')
        && !/prompt/i.test(el.getAttribute('aria-label') || '')
        // NOR A MODEL-WEIGHTS BOX: the same mistake one field along. A LoRA path box shows an
        // https example too, and what lands in it here is a picture or a video from the pools
        // — which is exactly what the census caught in Inpaint LoRA's PATH box on 2026-09-08.
        && !HOLDS_WEIGHTS(el));
    let target = null;
    for (const el of cands) {
        let p = el.parentElement;
        for (let i = 0; i < 6 && p; i++) {
            const txt = (p.textContent || '').toLowerCase();
            const hit = matchAll ? words.every(w => txt.includes(w))
                                 : words.some(w => txt.includes(w));
            if (hit) { target = el; break; }
            p = p.parentElement;
        }
        if (target) break;
    }
    if (!target && cands.length === 1) target = cands[0];
    if (!target) return null;
""" + REACT_SET_VALUE_JS + """
}""")


async def _fill_media_url_via_toggle(page, schema_key, url):
    """Fill a media field by flipping its own 'Use URL' toggle and pasting a
    hosted https URL — bypassing the file-upload path entirely.

    WHY: confirmed live on "Sam 3 (3d Objects)" that a locally-attached file
    can render its blob: preview instantly while the site's BACKGROUND upload
    (the thing that produces the real https:// URL the API submits) silently
    loses the race against Create — the server then rejects with "Missing
    value for field Image Url" or "URL must start with https://" (a blob: ref)
    no matter how correct the local attach looked. Three separate fixes to
    the upload path (always-upload gate, real-mouse picker clicks, blob-
    settle polling) all failed to close that race. URL mode has NO race: the
    value is just a string the site fetches server-side at generation time.

    Matches the toggle by the schema key's own words appearing in the
    toggle's nearby text (the site's own helper reads e.g. "Currently using
    file upload for image url. Toggle to..."), so a page with several
    Use-URL toggles (image + mask) flips only the right one. Real
    mouse-coordinate click — plain .click() is swallowed by this React app.
    Returns True only when the revealed URL box's value is CONFIRMED set."""
    # STEMMED, because the site writes the field's helper text in the SINGULAR while the
    # schema names it in the plural: "image_urls" looked for the word "urls" inside
    # "Currently using file upload for image url", found nothing, and the whole toggle
    # went unfound — two platform picks lost to it in one 25-model run (2026-08-22,
    # image_urls and reference_image_urls). Dropping a trailing 's' shortens the needle,
    # so it matches both forms; every check downstream is a substring test.
    words = [w[:-1] if len(w) > 3 and w.endswith('s') else w
             for w in schema_key.replace('_', ' ').split() if w]
    try:
        coords = await page.evaluate(with_slot_stop("""(words) => {
            VIS_DECL
            const switches = Array.from(document.querySelectorAll('[role="switch"],input[type="checkbox"]')).filter(vis);
            for (const sw of switches) {
                let p = sw.parentElement, txt = '';
                for (let i = 0; i < 6 && p; i++) {
                    txt = (p.textContent || '').toLowerCase();
                    if (/use\\s+url/.test(txt)) break;
                    p = p.parentElement;
                }
                if (!/use\\s+url/.test(txt)) continue;
                // THE WORDS LIVE ONE BLOCK UP. The walk stops at the tiny "Use URL"
                // header row, and demanding the field's name inside that strip made this
                // paste fail on nearly every form — the run-log's endless "label-aimed
                // URL fill did not take", found OFFLINE by the fixture suite
                // (tests/test_the_url_fill_lands_in_the_right_box.py, 2026-08-23). Read
                // the words from the enclosing field block instead: keep walking until
                // the block that carries the field's own label, bounded at three levels.
                let scope = p, stxt = txt;
                for (let j2 = 0; j2 < 3 && scope; j2++) {
                    stxt = (scope.textContent || '').toLowerCase();
                    if (words.every(w => stxt.includes(w))) break;
                    if (scope.querySelector && scope.querySelector('.generation-field-label')) break;
                    scope = scope.parentElement;
                }
                if (!words.every(w => stxt.includes(w))) continue;
                const on = sw.getAttribute('aria-checked') === 'true' || sw.checked === true;
                const r = sw.getBoundingClientRect();
                return { x: r.left + r.width / 2, y: r.top + r.height / 2, alreadyOn: on };
            }
            return null;
        }"""), words)
        if not coords:
            return False
        if not coords.get('alreadyOn'):
            await page.mouse.click(coords['x'], coords['y'])
            await page.wait_for_timeout(400)
        # EVERY word, because this fill is aimed at ONE named schema field and a block that
        # carries only part of its name is as likely to be a neighbour's.
        set_val = await page.evaluate(_FILL_THE_URL_BOX_JS,
                                      {"words": words, "url": url, "matchAll": True})
        return set_val == url
    except Exception as e:
        print(f"  [schema] Use-URL toggle fill failed for '{schema_key}': {e}")
        return False


async def _form_offers_url_field(page, schema_key):
    """Does this form have a Use-URL toggle whose nearby text matches the key's words?

    Asked BEFORE rolling the dice for a slot the counter cannot see. When the answer is
    no AND the counter saw no slot either, the field is a PHANTOM — the schema names an
    input the form does not render (LTX's video_url, Kling's audio; both in
    OPEN_DEFECTS). Rolling for a phantom printed "the roll says PLATFORM … local
    fallback below" seven times in one nine-model run: pure noise that reads exactly
    like the split leaking, wrapped around a fill that lands nothing."""
    words = [w[:-1] if len(w) > 3 and w.endswith('s') else w
             for w in schema_key.replace('_', ' ').split() if w]
    try:
        return bool(await page.evaluate(with_slot_stop(r"""(words) => {
            VIS_DECL
            for (const sw of document.querySelectorAll('[role="switch"],input[type="checkbox"]')) {
                if (!vis(sw)) continue;
                let p = sw.parentElement, txt = '';
                for (let i = 0; i < 6 && p; i++) {
                    txt = (p.textContent || '').toLowerCase();
                    if (/use\s+url/.test(txt)) break;
                    p = p.parentElement;
                }
                if (!/use\s+url/.test(txt)) continue;
                let scope = p, stxt = txt;
                for (let j2 = 0; j2 < 3 && scope; j2++) {
                    stxt = (scope.textContent || '').toLowerCase();
                    if (words.every(w => stxt.includes(w))) break;
                    if (scope.querySelector && scope.querySelector('.generation-field-label')) break;
                    scope = scope.parentElement;
                }
                // Same field-block scope as the paste itself (the tiny "Use URL" strip
                // rarely names the field) — detector and paste must agree, or a fillable
                // field gets skipped as a phantom.
                if (words.every(w => stxt.includes(w))) return true;
            }
            return false;
        }"""), words))
    except Exception:
        return False


async def _fill_any_media_url_field(page, media_type, url):
    """Put `url` into THIS form's URL field for `media_type`, without a schema key.

    _fill_media_url_via_toggle needs the schema's own words to tell two URL fields apart.
    The picker-will-not-open rescue has no key to work from — it only knows the media
    type — so this matches the toggle by the type's own vocabulary ("video"/"clip",
    "audio"/"sound", "image"/"picture") and accepts the ONLY toggle on the form when
    there is exactly one AND it names no OTHER type. Refuses when several match and none
    names the type, and refuses a lone toggle that plainly belongs to another kind: XAI -
    Grok Imagine (Edit) [V2V]'s one toggle says "video url", and taking it for an IMAGE
    pasted an image link there — "Invalid content type: image/png. Expected: video/"
    (2026-09-28). Filling the wrong field is worse than falling through to the local pool.

    Returns True only when the revealed box's value is CONFIRMED set."""
    _vocab = {'video': ['video', 'clip', 'footage'],
              'audio': ['audio', 'sound', 'voice', 'speech'],
              'image': ['image', 'picture', 'photo']}
    words = _vocab.get(media_type, [media_type])
    others = [w for t, ws in _vocab.items() if t != media_type for w in ws]
    # NOT FOR THE SIDE THIS MODEL DROPS. This rescue only knows a kind, and it is the path
    # that put Seed Audio's image back after the door had refused the slot (2026-10-02).
    if a_file_of_this_kind_is_dropped_by(RUN.platform_name or RUN.model_name, media_type):
        RUN.slots_left_empty_on_purpose.add(media_type)
        print(f"  {media_type}: URL-mode rescue not used — this model drops its {media_type} "
              f"from a pair it cannot send together")
        return False
    try:
        # THE ARGUMENT IS AN OBJECT, and this script was reading it as an array.
        #
        # `{"words": [...], "mediaType": "image"}` goes in; the script said `(words) =>` and
        # then called `words.some(...)`, which on an object is not a function. Every call
        # threw, the `except Exception: return False` at the bottom swallowed it, and the
        # function reported "no URL field for this media type" — indistinguishable from a
        # form that genuinely has none. This is the picker-will-not-open RESCUE, so it only
        # ever runs when something has already gone wrong; a rescue that has never once
        # worked leaves no trace of its own.
        #
        # Found while covering the by-kind path with a check of its own — it had none, which
        # is why merging its twin's code was safe to do and unsafe to leave unproven.
        coords = await page.evaluate(with_slot_stop(r"""({words, others}) => {
            VIS_DECL
            const sws = Array.from(document.querySelectorAll(
                '[role="switch"],input[type="checkbox"]')).filter(vis);
            const useUrl = [];
            for (const sw of sws) {
                let p = sw.parentElement, txt = '';
                for (let i = 0; i < 6 && p; i++) {
                    txt = (p.textContent || '').toLowerCase();
                    if (/use\s+url/.test(txt)) break;
                    p = p.parentElement;
                }
                if (/use\s+url/.test(txt)) useUrl.push([sw, txt]);
            }
            if (!useUrl.length) return null;
            let hit = useUrl.find(([, t]) => words.some(w => t.includes(w)));
            if (!hit && useUrl.length === 1
                    && !others.some(w => useUrl[0][1].includes(w))) hit = useUrl[0];
            if (!hit) return null;
            const sw = hit[0];
            const on = sw.getAttribute('aria-checked') === 'true' || sw.checked === true;
            const r = sw.getBoundingClientRect();
            return {x: r.left + r.width / 2, y: r.top + r.height / 2, alreadyOn: on};
        }"""), {"words": words, "others": others, "mediaType": media_type})
        if not coords:
            return False
        if not coords.get('alreadyOn'):
            await page.mouse.click(coords['x'], coords['y'])
            await page.wait_for_timeout(400)
        # ANY word, because this fill is aimed at a KIND of media rather than a named field:
        # its words are 'image'/'picture'/'reference' and a form rarely uses more than one.
        set_val = await page.evaluate(_FILL_THE_URL_BOX_JS,
                                      {"words": words, "url": url, "matchAll": False})
        return set_val == url
    except Exception:
        return False


async def _the_slot_actually_took_it(page, idx):
    """Did slot #idx (its position among ALL file inputs) really end up holding a file?

    The picker's own confirmation is GLOBAL — "a preview appeared somewhere on the form" —
    and that is the exact blind spot behind the FLF-family 'Could not click Create' failures
    (2026-08-24 diagnosis run): on a two-image form, an aimed dialog pick reported ✓ while
    its slot stayed empty, the Create-fallback sweep papered over it with a pool file most
    of the time, and when it didn't the run failed with 'the site gave no reason'. This asks
    the per-slot emptiness signal (the same one the schema net trusts) about THAT slot.

    One free retry after a short settle, because a just-attached file's preview can mount a
    beat after the picker closes. False = provably still empty after both looks; on any
    doubt (evaluate failed, no list) the answer is True — a wrong False would demote a good
    pick, while a wrong True just leaves things exactly as they were before this check.
    """
    for attempt in range(2):
        try:
            counts = await _empty_slots_by_type(page)
            empties = (counts or {}).get('emptyIndices')
            if not isinstance(empties, list):
                return True
            if idx not in empties:
                return True
        except Exception:
            return True
        if attempt == 0:
            await _sleep_unless_stopped(0.8)
    return False


async def _empty_slots_by_type(page):
    """Count how many file-input slots are still EMPTY, grouped by the media
    type each slot accepts, using the SAME per-slot type detection + placeholder
    emptiness signal as _fill_slots_by_accept.

    This exists to stop the schema safety-net pass (below) from RE-uploading a
    media type whose slot is ALREADY filled. Root cause of the recurring
    "audio into an image slot" (OmniHuman) and "image into a video slot" (Kling
    Motion Control) failures: those models' image slots use a crop widget that
    leaves a 'blob:' preview, which made a higher-level "is a required slot
    still empty?" check misfire — so the safety net ran and re-uploaded EVERY
    required type, landing the wrong file in an already-filled slot. Keying off
    the per-type empty count (a filled slot's 'Click to upload' placeholder is
    gone) instead lets the safety net skip types that are already done.

    Returns {'image': n, 'video': n, 'audio': n, 'unknownEmpty': n} or None on
    failure. 'unknownEmpty' = empty slots whose type couldn't be classified —
    those still get the benefit of the safety net (that's exactly what it's for,
    e.g. Nemotron ASR whose audio need isn't detectable from the DOM)."""
    try:
        return await page.evaluate(with_slot_stop(r"""() => {
            const kw = MEDIA_KW_WORDS;
            const detect = (accept, text) => {
                const fmt = (text||'').match(/supported formats?:\s*([^.]*)/i);
                const primary = fmt ? fmt[1] : '';
                const blob = ((accept||'')+' '+primary).toLowerCase();
                for (const t of ['video','audio','image']) if (kw[t].some(k=>blob.includes(k))) return t;
                if (!fmt) { const full=((accept||'')+' '+(text||'')).toLowerCase();
                    for (const t of ['video','audio','image']) if (kw[t].some(k=>full.includes(k))) return t; }
                return null;
            };
            const ownScopeLimit = el => SLOT_STOP(el);
            const isEmpty = i => {
                let el=i.parentElement, scope=el;
                for (let d=0; d<8 && el; d++){ if(ownScopeLimit(el)) break; scope=el; el=el.parentElement; }
                if(!scope) return true;   // HAS_FILE first: the input knows, text can bleed
                return !HAS_FILE(i) && /click to upload|drag & drop/i.test(scope.textContent||'');
            };
            const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
            // `indices` names the FIRST empty slot of each type (position among ALL file
            // inputs), so a caller can hand the slot to the split door instead of only
            // knowing "one exists somewhere" — added 2026-08-22 when the schema net was
            // rewired to ring the door rather than keep its own local-first copy.
            const out = {image:0, video:0, audio:0, unknownEmpty:0,
                         indices: {image:null, video:null, audio:null},
                         emptyIndices: []};
            for (let i = 0; i < inputs.length; i++){
                const inp = inputs[i];
                if(!isEmpty(inp)) continue;              // slot already holds a file → doesn't count
                out.emptyIndices.push(i);                // every empty slot's position, for per-slot verification
                let el=inp.parentElement, text='';
                for(let d=0; d<6 && el; d++){ if(ownScopeLimit(el)) break;
                    const t=el.textContent||'';
                    if(/supported format|\.(jpg|png|mp4|mov|mp3|wav)|(image|video|audio)\s*file/i.test(t)){text=t;break;}
                    el=el.parentElement; }
                const type = detect(inp.getAttribute('accept')||'', text);
                if(type){ out[type]++; if(out.indices[type]===null) out.indices[type]=i; }
                else out.unknownEmpty++;
            }
            return out;
        }"""))
    except Exception:
        return None


def _required_media_we_have_not_filled(wanted):
    """(how many of each type this model requires, which of those we have not filled).

    WHAT WE PUT THERE, NOT WHAT THE PAGE SHOWS — and this is the whole reason the required-file
    net had a hole in it.

    _has_unfilled_required_media_slot counts visible "Browse" buttons, and an uploaded
    thumbnail REPLACES that button. A thumbnail the PREVIOUS model left behind replaces it in
    exactly the same way: these models share one route and the site does not reset its React
    state on a model switch. So the check reported "nothing left to fill" over a slot whose
    real value was empty, the net returned without doing anything, and Create was pressed on a
    form the site then rejected with 'Missing value for field "Image Url"' — or that simply
    refused to submit, giving no reason at all.

    That is six of the eleven failures in the run of 20 August: Framepack, Bytedance - Lynx,
    Kling Video v1 - AI Avatar [Pro], v2.1 [Pro], v2.5 [Pro] Turbo and v2.5 [Standard] Turbo.
    Every one requires image_url, and every one passed when run on its own — because on its own
    there is no previous model's picture to inherit.

    The principle is already written down beside _SLOT_LOADED: "we KNOW what we uploaded — so
    we ask ourselves instead of asking the page". This is that question, asked of our own
    record. The DOM's answer is still trusted to say "yes, filled" once this agrees the
    required types are covered; it is no longer trusted to say so on its own.
    """
    need = {}
    for (_t, _k) in wanted:
        need[_t] = need.get(_t, 0) + 1
    ours = {}
    for _mt in _SLOT_LOADED.values():
        ours[_mt] = ours.get(_mt, 0) + 1
    return need, [t for t, n in need.items() if ours.get(t, 0) < n]


async def _replace_ghost_prefill(page):
    """A filled image slot WE never filled is the site's memory, not our pick — replace it.

    FLUX 3 and FLUX 3 [Draft], 2026-08-23: fill took ~3s with zero media prints, both
    generations carried a file uploaded minutes earlier by a DIFFERENT model's local
    roll, and the owner counted two more "local" cards the 25% roll never produced.
    The site remembers a form family's last file and re-populates it after our reset's
    verify has already passed; nothing downstream looked because the schema listed no
    required file. Scoped tightly on purpose: images only (the observed class), general
    un-latched models only (curated routing is deliberate), and only when our own
    record says we put no image anywhere on this form — every legitimate fill path
    writes that record, so a slot we filled is never touched."""
    try:
        if any(v == 'image' for v in _SLOT_LOADED.values()):
            return False
        if _image_pool_for_model(RUN.model_name) != _LOCAL_IMAGES \
                or _model_forces_local(RUN.model_name):
            return False
        # THE GHOST SIGNATURE, read from the form itself: a visible file preview while our
        # own record says we put nothing there. Detected directly rather than inferred from
        # a successful clear, because the site's rehydrated file SURVIVES the x click
        # ("clear_slot: clicked but thumbnail persists", 2026-08-24) — requiring the clear
        # to succeed is how three ghosts sailed past this net in one run.
        _preview = await page.evaluate(with_slot_stop("""() => {
            const vis = e => VISIBLE(e);
            const SKIP = 'nav,header,[class*="navbar"],[role="dialog"],[role="combobox"]';
            // Only a slot that ACCEPTS IMAGES can host an image ghost. A video slot shows
            // an <img> poster and a "View Uploaded File" button for OUR OWN video — Sonilo
            // v1.1, 2026-08-24: this net read that poster as a ghost, filled an image URL
            // over the video, and the site answered "Invalid content type: image/png.
            // Expected: video/". The View-Uploaded button is likewise judged per-slot now,
            // not document-wide. An input with no accept attribute is UNKNOWN — stay out.
            const IMG_ACC = /jpg|jpeg|png|webp|gif|image\\//;
            return Array.from(document.querySelectorAll('input[type="file"]')).some(inp => {
                const acc = (inp.getAttribute('accept') || '').toLowerCase();
                if (!IMG_ACC.test(acc)) return false;
                let p = inp.parentElement;
                for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
                    if (p.closest && p.closest(SKIP)) return false;
                    if (Array.from(p.querySelectorAll('button')).some(b =>
                            vis(b) && /view uploaded file/i.test(b.textContent || ''))) return true;
                    for (const im of p.querySelectorAll('img')) {
                        const r = im.getBoundingClientRect();
                        if (vis(im) && r.width >= 40 && r.height >= 40) return true;
                    }
                }
                return false;
            });
        }"""))
        if not _preview:
            return False
        for _ in range(3):
            if not await _clear_media_slot(page, 'image'):
                break
            await page.wait_for_timeout(250)
        if a_file_of_this_kind_is_dropped_by(RUN.platform_name or RUN.model_name, 'image'):
            print("  ghost prefill: the form holds an image we never chose, and this model drops "
                  "its image — the x could not remove it, and filling our own over it would send "
                  "the very pairing the site refuses; left as it is, for the site to name")
            return False
        print("  ghost prefill: the form holds an image WE never chose for this model — "
              "the site remembered a previous model's file. Filling our own pick over it "
              "(the upload replaces what the x could not remove)")
        return bool(await fill_image_slot_with_the_split(page, 0, image_slots_on_form=1))
    except Exception:
        return False


async def _ensure_schema_file_inputs(page, platform_name):
    """API-guided safety net for REQUIRED file inputs the profile logic missed —
    the fix for MIS-TYPED models like Nemotron ASR (typed T2A 'text-only', but its
    schema requires an audio_url → nothing got uploaded → Create stayed disabled).
    Only acts when a required media slot is STILL unfilled after the normal fill,
    so it never double-uploads for models already handled. Uploads the type the
    schema names, reusing the standard media pickers (so 25/75 + force_local still
    apply)."""
    schemas = await _load_model_schemas(page)
    schema = (schemas or {}).get(platform_name)
    if not schema:
        await _replace_ghost_prefill(page)
        return
    required = schema.get("required") or []
    props = schema.get("properties") or {}
    wanted = [(_schema_file_media_type(k, props.get(k)), k) for k in required]
    wanted = [(t, k) for (t, k) in wanted if t]
    # A SIBLING'S RULE IS NOT THIS FORM'S. The schema is published per DISPLAY name, and 310
    # catalogue rows share theirs with a row of another type; the knowledge module says which
    # required files are the sibling's (the_required_files_that_are_a_siblings). Dropped HERE,
    # before the net says "this model requires 1x image", so nothing downstream goes hunting
    # for a slot that was never on this form — XAI - Grok Imagine (Edit) [V2V], 2026-09-28,
    # found the video URL box instead and was told "Expected: video/".
    _siblings = the_required_files_that_are_a_siblings(RUN.model_name, wanted)
    if _siblings:
        print("  [schema] %s: required by a schema this model shares with a sibling of"
              " another type, but this form has no %s slot — a sibling's rule, dropped"
              % (", ".join("'%s'" % k for _, k in _siblings),
                 "/".join(sorted({t for t, _ in _siblings}))))
        wanted = [p for p in wanted if p not in _siblings]
    if not wanted:
        # NO REQUIRED FILE INPUTS IN THE SCHEMA is not the same as no file on the form:
        # FLUX 3 and FLUX 3 [Draft] generated with another model's picture (2026-08-23)
        # because the site remembers the form family's last file, the schema never made
        # this net look, and reset_form's verify ran before the site re-populated. The
        # ghost check below is schema-independent for exactly that reason.
        await _replace_ghost_prefill(page)
        return
    need, _unmet = _required_media_we_have_not_filled(wanted)
    if _unmet:
        print("  [schema] this model requires %s and we have not filled %s ourselves — "
              "not trusting the preview on screen"
              % (", ".join("%dx %s" % (n, t) for t, n in sorted(need.items())),
                 "/".join(sorted(_unmet))))
    else:
        try:
            if not await _has_unfilled_required_media_slot(page):
                return   # everything required is already filled — nothing to do
        except Exception:
            pass
    # Tracks how many of EACH media type this loop has already uploaded —
    # a model can require multiple slots of the SAME type (Wan Vace 14B
    # (Inpainting): two required video slots). The platform-picker fallbacks
    # (select_video_from_platform etc.) clear ALL existing slots of their type
    # by default, so calling one a second time would silently wipe out the
    # first upload this same loop just did. clear_existing=False (passed from
    # the second occurrence of a type onward) prevents that self-inflicted
    # wipe — this is the generic, model-agnostic fix: it protects ANY model
    # with 2+ required slots of one media type, not just Wan Vace.
    seen_counts = {}
    for mtype, key in wanted:
        is_repeat = seen_counts.get(mtype, 0) > 0
        # HARD GUARD (the fix for wrong-type uploads): only (re)upload this type
        # if a slot that ACCEPTS it is actually still empty. Recomputed each
        # iteration because a prior upload changes the picture. If every slot of
        # this type is already filled, skip — this is what stops the safety net
        # from dumping audio into OmniHuman's already-filled image slot (or an
        # image into Kling Motion Control's video slot) when a crop-widget blob
        # preview made the higher-level "still required?" check misfire.
        # 'unknownEmpty' slots still allow the upload (undetectable-type slots
        # are exactly why this safety net exists — e.g. Nemotron ASR).
        empties = await _empty_slots_by_type(page)
        if empties is not None:
            already = seen_counts.get(mtype, 0)
            # A repeat of the same type needs MORE empty slots than we've already
            # filled this pass; a first occurrence just needs one.
            # ...but "no empty slot of this type" only means SATISFIED if the file in it is
            # one WE put there for THIS model. A slot still showing the previous model's
            # picture has no Browse button and no emptiness either, so this guard skipped the
            # upload and left the form's real value empty — the same hole as the early return
            # above, and it has to be closed in both places or the net simply fails one step
            # later. When our own record says we filled nothing of this type, the upload
            # proceeds: the media pickers clear existing slots of their own type by default,
            # so it overwrites the leftover, which is exactly the intent.
            # Recomputed from the record rather than read off `ours`, which was taken before
            # this loop ran: an upload made one iteration ago is in _SLOT_LOADED but not in
            # that snapshot, so a stale zero here would keep this guard switched off for the
            # rest of the pass and let a second required slot of the same type double-upload.
            _we_filled_this_type = any(v == mtype for v in _SLOT_LOADED.values())
            if (_we_filled_this_type
                    and empties.get(mtype, 0) <= (already if is_repeat else 0)
                    and empties.get('unknownEmpty', 0) == 0):
                print(f"  [schema] '{key}' ({mtype}) already satisfied — no empty {mtype} slot, skipping (won't mis-fill another slot)")
                seen_counts[mtype] = seen_counts.get(mtype, 0) + 1
                continue
        seen_counts[mtype] = seen_counts.get(mtype, 0) + 1
        print(f"  [schema] required file input '{key}' still empty → uploading {mtype}"
              + (" (additional slot — not clearing prior upload)" if is_repeat else ""))
        try:
            # THE SPLIT APPLIES ON THIS PATH TOO. This net was LOCAL-FIRST by construction
            # (label-targeted local, then generic local, platform only when both fail), and
            # in the 2026-08-22 run it is the path Gemini Omni Flash (both variants), Kling
            # v3 [Pro] Turbo and Pixverse v5 took — four more models at 100% local-pool
            # files while the split door sat in a layer their forms never reached. When the
            # form is unambiguous (exactly one empty slot of this type, nothing
            # unclassifiable — the same conditions the mis-fill guards above establish) and
            # the model is general, the site's own picker gets its 75% first. Everything
            # below stays exactly as it was, as the fallback: curated-pool models (faces,
            # speech, learned needs), latched models, multi-slot and unknown-slot forms all
            # skip straight to the local logic.
            uploaded = False
            # GENERAL = this model is not routed to a curated pool for this media type and
            # has not been latched. Curated pools (faces, bodies, speech audio, speech
            # video, garments, products, sketches, multi-view 3D) are deliberately 100%
            # local and must never roll — a random pick cannot guarantee a usable face or
            # audible speech, which is the whole reason those pools exist.
            _general = (not _model_forces_local(RUN.model_name)) and (
                (mtype == 'image'
                 and _image_pool_for_model(RUN.model_name) == _LOCAL_IMAGES
                 and not _AVATAR_AUDIO_NAME_RE.search(platform_name or ''))
                or (mtype == 'video'
                    and _video_pool_for_model(platform_name) == _LOCAL_VIDEOS)
                or (mtype == 'audio'
                    and _audio_pool_for_model(platform_name) == _LOCAL_AUDIO))
            if _general and not is_repeat:
                # EVERY GENERAL SLOT ROLLS, WHATEVER ITS TYPE. This block was image-only,
                # and a 25-model run measured 52%% platform / 47%% local against a 75/25
                # rule: the dice were fine (20 platform rolls to 4 local) and every single
                # loss was a VIDEO or AUDIO slot that never rolled at all — nine video
                # gates, one audio gate, eight video pickers that would not open. Fixing
                # only images fixed only images, so the two aimed paths below are now
                # type-generic:
                #   - the counter names the empty slot's index, so that TYPE's door takes
                #     it (aimed at the slot's own widget / its own Browse button);
                #   - the counter cannot see the slot, or the door refuses it (the picker
                #     aims by type and cannot choose between two slots of one type) — the
                #     roll still happens and a platform win lands through the field's own
                #     Use-URL toggle, matched by the SCHEMA KEY'S words. No counting, no
                #     dialog, nothing to fail to open.
                # Local stays the 25%% outcome and the last-resort fallback, nothing more.
                _idx = ((empties or {}).get('indices') or {}).get(mtype)                     if isinstance(empties, dict) else None
                _n = max(1, (empties or {}).get(mtype, 1)
                         + (1 if (empties or {}).get('unknownEmpty', 0) else 0))
                if _idx is not None:
                    _door = {'image': fill_image_slot_with_the_split,
                             'video': fill_video_slot_with_the_split,
                             'audio': fill_audio_slot_with_the_split}.get(mtype)
                    _kw = {'image': 'image_slots_on_form', 'video': 'video_slots_on_form',
                           'audio': 'audio_slots_on_form'}[mtype]
                    if _door:
                        uploaded = bool(await _door(page, _idx, **{_kw: _n}))
                if not uploaded and _idx is None                         and not await _form_offers_url_field(page, key):
                    # A PHANTOM: no slot the counter can see AND no Use-URL field for the
                    # key's words — the schema names an input the form does not render.
                    # Say so instead of rolling dice against nothing (the seven noisy
                    # "local fallback below" lines of the 2026-08-22 retest).
                    #
                    # AND STILL REACH FOR THE PICKER, because two forms look exactly like
                    # this to the counter. One has no slot of this kind at all — the
                    # schema is a sibling variant's, and that case never gets here now:
                    # the_required_files_that_are_a_siblings drops it before anything is
                    # counted. The other HAS the slot, holding a previous model's picture
                    # with no Browse button, and the pick is what replaces the leftover
                    # (test_a_leftover_picture_is_not_a_filled_slot). A `continue` here
                    # was tried on 2026-10-02 and failed that suite inside the hour. What
                    # made this path dangerous — the rescue pasting an image link into the
                    # only URL box on the form, the video one — is closed at the URL door
                    # itself, which refuses a lone toggle that names another kind.
                    print(f"  [schema] '{key}': the form shows no slot and no Use-URL"
                          " field for it — the schema disagrees with the form"
                          " (see OPEN_DEFECTS); trying the picker dialog before anything"
                          " local")
                    if mtype == 'image' and the_models_media_roll() == 'platform':
                        uploaded = bool(await _pick_image_from_platform(page))
                elif not uploaded:
                    # Either the slot state is unreadable or that type's door refused it.
                    # Neither is a reason to skip the dice.
                    if the_models_media_roll() == 'platform':
                        # THE HUMAN DOOR FIRST — the owner's standing decision (restated
                        # 2026-08-24): "manually picking files like a human would, and not
                        # using URLs except for special circumstances." The picker dialog
                        # is the customer path and needs nothing from the counter; the two
                        # URL fills are the special circumstances, tried only after the
                        # click has genuinely failed, and local only after all three.
                        if mtype == 'image':
                            print(f"  [schema] the roll says PLATFORM (75%) — opening the"
                                  f" picker dialog for {key!r} like a customer would")
                            uploaded = bool(await _pick_image_from_platform(page))
                        _got = _u = None
                        if not uploaded:
                            print(f"  [schema] aiming the Use-URL toggle by the field's"
                                  f" own words ({key!r})")
                            _got = await _random_platform_url(page, mtype)
                            _u = _got['url'] if isinstance(_got, dict) else _got
                            _u = await _as_deliverable_url(page, _u) if _u else None
                        if not uploaded and _u and await _fill_media_url_via_toggle(page, key, _u):
                            if isinstance(_got, dict) and _got.get('name'):
                                print(f"    URL-mode pick: '{str(_got['name'])[:60]}'")
                            note_landing(mtype, 'platform', 'label-aimed url')
                            uploaded = True
                        if not uploaded and _u and await _fill_any_media_url_field(page, mtype, _u):
                            if isinstance(_got, dict) and _got.get('name'):
                                print(f"    URL-mode pick (keyless): '{str(_got['name'])[:60]}'")
                            note_landing(mtype, 'platform', 'keyless url')
                            uploaded = True
                        if not uploaded:
                            # SAY WHICH HALF FAILED — "did not take" hid two different
                            # bugs (no pick returned vs. paste refused) behind one line.
                            print("  [schema] platform delivery failed"
                                  " (the picker dialog and both URL fills all refused)"
                                  " — local fallback below; the census will report this as a LEAK")
                    else:
                        print("  [schema] the roll says LOCAL (25%) — media_upload pool")
            elif not is_repeat:
                # SAY WHY THE ROLL DID NOT HAPPEN. Only curated-pool models and latched
                # models reach this line now — both are deliberate local routing, not a
                # gate. If anything else ever prints here, the _general test above is
                # wrong and the split is leaking again; that is exactly how a 47%-local
                # run looked from the inside while every roll line read correctly.
                print(f"  [schema] no roll for this {mtype} slot (deliberate): "
                      f"curated pool or learned latch — forced_local="
                      f"{_model_forces_local(RUN.model_name)}, empties={empties}")
            # Content-specific pool for avatar/lipsync models: a real face
            # photo + real speech audio, not a random general-pool pick.
            if mtype == 'image':
                folder = _LOCAL_IMAGES_FACE if _AVATAR_AUDIO_NAME_RE.search(platform_name or '') else _image_pool_for_model(platform_name)
            elif mtype == 'audio':
                folder = _audio_pool_for_model(platform_name)
            elif mtype == 'video':
                # Person/speech video pool for body/motion/lipsync models — the
                # general pool is scenery with no person (same reasoning as the
                # image/audio pools above); previously this used the general pool,
                # so a body/speech video slot could get a scenery clip and fail the
                # site content check. Non-speech models still get the general pool.
                folder = _video_pool_for_model(platform_name)
            else:
                folder = _SLOT_FOLDERS.get(mtype, _SLOT_FOLDERS['image'])[0]
            exts = _SLOT_FOLDERS.get(mtype, _SLOT_FOLDERS['image'])[1]
            local = _pick_local_media(folder, exts, media_type=mtype)
            # Try label-based targeting FIRST (uses the schema's own words for
            # this key — "first"/"second"/etc. — to disambiguate same-type
            # siblings), falling back to the generic type-based matcher.
            label_words = [w for w in key.replace('_url', '').replace('_', ' ').split() if w not in ('url',)]
            _was_uploaded = uploaded
            if not uploaded:
                uploaded = bool(local) and await _upload_local_file_by_label(page, local, label_words, mtype)
            if not uploaded:
                uploaded = bool(local) and await _upload_local_file(page, local, mtype)
            if uploaded and not _was_uploaded:
                # THE CENSUS SEES THIS PATH NOW. Its local landings were invisible —
                # which is exactly how three platform rolls leaked to the local pool on
                # 2026-08-23 with a clean-looking census. A curated/latched model's
                # landing is 'curated' (it never rolls); a general model's is 'local',
                # and if its roll said platform the census prints the LEAK line.
                note_landing(mtype, 'local' if _general else 'curated',
                             'schema-net local' if _general else 'schema-net pool routing')
            # THE FIELD ASKS FOR THE IMAGE INLINE, not for a file. Checked before every
            # upload path below, because for these models an upload is not a worse answer —
            # it is a meaningless one, and the site reports it as a missing page or feature.
            _spec_now = props.get(key) if isinstance(props.get(key), dict) else {}
            if not uploaded and mtype == 'image' and _wants_a_data_uri(_spec_now):
                _src = _pick_local_media(_image_pool_for_model(RUN.model_name), _IMG_EXTS,
                                         media_type='image')
                _uri = _as_data_uri(_src) if _src else None
                if _uri and await _fill_media_url_via_toggle(page, key, _uri):
                    print(f'  [schema] {key!r} filled as a data URI '
                          f'({_os.path.basename(_src)}, {len(_uri)//1024}KB of base64) — the '
                          f"field's own description asks for one and says CDN URLs are not "
                          f'supported')
                    note_landing(mtype, 'local' if _general else 'curated',
                                 'data-uri field (local bytes)')
                    uploaded = True
            if not uploaded:
                if mtype == 'audio':
                    await select_audio_from_platform(page, clear_existing=not is_repeat)
                elif mtype == 'video':
                    await select_video_from_platform(page, clear_existing=not is_repeat)
                else:
                    await upload_image_from_platform(page, clear_existing=not is_repeat)
            # LAST RESORT for images only, when every real upload path above
            # left the required slot STILL empty: the field's own "Use URL"
            # mode with the schema's documented example URL. Deliberately
            # last, not first: the [NET] diagnostic (2026-07-13) proved the
            # real upload pipeline (POST /api/account/files → PUT to R2 →
            # finalize) works reliably, while server-side fetching of
            # external URLs is what's flaky ("We couldn't access the file
            # from the provided link" on both GitHub-raw AND fal-hosted
            # URLs) — so URL mode is a fallback of last resort, never the
            # default.
            # URL-mode is a TRUE last resort, and only valid when BOTH:
            #  • no local upload succeeded this iteration — otherwise it would
            #    OVERRIDE a good upload: a crop-OK upload leaves a blob: preview
            #    that _has_unfilled_required_media_slot misreads as "still empty",
            #    which is exactly what sabotaged Hunyuan I2V (local image stored,
            #    then this fired and swapped in an unfetchable Google URL), and
            #  • not on dev — the dev backend can't fetch external URLs at all, so
            #    a URL is a guaranteed dead-end there (proven live).
            # AND THE SAME LAST RESORT FOR VIDEO AND AUDIO, which it never covered.
            #
            # The condition above read `mtype == 'image'`, so a video or audio slot whose upload
            # did not finalize had nothing left to try. That is not a hypothetical gap: LTX v2.3
            # (Retake Video) failed a live run with "We couldn't access the file from the URL you
            # provided", which is the exact symptom of a blob: preview being submitted - the
            # failure _force_url_mode was written for, and which nothing had ever called.
            #
            # THE FIELD'S OWN EXAMPLE FIRST, always. It lives on the generation backend's own
            # storage, so "can the server fetch this" is already answered - which is also why
            # this is allowed on dev where our own hosted URLs are not: the dev backend's
            # inability to fetch OUR links says nothing about its own sample media.
            if not uploaded and mtype in ('image', 'video', 'audio'):
                try:
                    _still_empty = await _has_unfilled_required_media_slot(page)
                except Exception:
                    _still_empty = False
                _spec = props.get(key) if isinstance(props.get(key), dict) else {}
                _ex_urls = [e for e in (_spec.get('examples') or [])
                            if isinstance(e, str) and e.startswith('http')]
                # Our OWN hosted pool stays off dev - that is the proven limitation. The site's
                # own example does not, so a dev run is no longer left with nothing to try.
                _hosted = (_ex_urls[0] if _ex_urls
                           else (None if _IS_DEV_ENV else random.choice(url_pool_for(mtype))))
                if _still_empty and _hosted:
                    if await _fill_media_url_via_toggle(page, key, _hosted):
                        print(f"  [schema] '{key}' ({mtype}) filled via Use-URL toggle "
                              f"(last resort) -> {_hosted[:70]}")
                elif _still_empty:
                    print(f"  [schema] '{key}' ({mtype}) is still empty and there is no URL "
                          f"this backend can fetch - leaving it for the populate pass")
        except Exception as e:
            print(f"  [schema] file-input upload failed: {e}")
        try:
            if not await _has_unfilled_required_media_slot(page):
                break
        except Exception:
            break


_MEDIA_ACCEPT_HINTS = {
    'video': ('.mp4', '.mov', '.webm', '.avi', 'video/'),
    'image': ('.jpg', '.jpeg', '.png', '.gif', '.webp', 'image/'),
    'audio': ('.mp3', '.wav', '.ogg', '.m4a', '.flac', 'audio/'),
}


async def _local_file_because_the_picker_will_not_open(page, media_type, already_tried=False):
    """The picker would not open, so upload a local file instead. True if one landed.

    PRIVATE ON PURPOSE, and the leading underscore is load-bearing: this is a route INSIDE the
    three public uploaders, and their own False is already recorded by the decorator that reports
    an upload asked for and not made. A public name here would earn a second recorder and report
    one empty slot twice.

    THE ROUTE THAT WAS MISSING. Each of the three pickers gave up outright when the site's
    "Browse Uploaded Files" panel could not be opened:

        open_file_browser: found 0 Browse button(s)
        open_file_browser: no visible Browse button found
        !! an image was asked for and the slot is still empty — this model is about to be
           submitted without it

    That is Moonvalley - Marey [I2V] in the run of 20 August, and the site's answer was "We
    couldn't create your video at this time. Please try again later, or try with different
    content." It was submitted with no picture at all, which is not the site's fault and is not
    a fair test of the model either.

    The other direction already existed — a failed local upload falls through to the picker —
    and this is its mirror. Nothing here is model-specific: whichever pool this model draws from
    is the one used, and the 25/75 split is unaffected because this only runs when the chosen
    route has already failed.

    already_tried says the local route was spent earlier in the same call, so retrying it would
    repeat a failure rather than recover from one.
    """
    # already_tried spends only the LOCAL half — the URL door below is a DIFFERENT route
    # and must still get its turn. Nano Banana Lite (Edit), 2026-08-24: that form has no
    # file input at all (its images ride the Use-URL toggle), so the local try fails by
    # construction, and an early return here was the whole reason the model was submitted
    # imageless three times while the site answered "Please provide at least one image URL."
    # THE URL DOOR BEFORE THE POOL. A dialog that will not open is a broken DIALOG, not a
    # reason to abandon the platform half — and this one route accounted for eight of a
    # 25-model run's local video fills (2026-08-22, measured 52%% platform against a 75/25
    # rule). The site's own library is reachable without any dialog at all: pick a random
    # asset through the API and hand it to the field's Use-URL toggle. Type-generic on
    # purpose — this is the shared chokepoint all three pickers fall through, so fixing it
    # here fixes the class rather than the video instance that exposed it. Curated pools
    # and latched models never reach this function with a platform intent, so their local
    # routing is untouched. Local remains the fallback below, exactly as before.
    if not _model_forces_local(RUN.model_name):
        try:
            _got = await _random_platform_url(page, media_type)
            _u = _got['url'] if isinstance(_got, dict) else _got
            _u = await _as_deliverable_url(page, _u) if _u else None
            # AND ONLY A LINK THE SITE COULD ACTUALLY FETCH — see the note on
            # _a_url_box_can_use_this_link. A private object with no signature is readable by
            # nobody, and pasting one spends a whole attempt to be told so.
            if _u and not _a_url_box_can_use_this_link(_u):
                print("  %s: the library's link is a private object with no signature — "
                      "the site could not fetch it either, so not pasting it" % media_type)
                _u = None
            if _u and await _fill_any_media_url_field(page, media_type, _u):
                print("  %s: the picker would not open — took a random file from the site's"
                      " own library through the field's URL mode instead%s"
                      % (media_type,
                         (" (%s)" % str(_got['name'])[:50]) if isinstance(_got, dict)
                         and _got.get('name') else ""))
                note_landing(media_type, 'platform', 'url rescue')
                return True
            # SAY THE QUIET FAILURE OUT LOUD. The refusal path (a pick came back but the
            # keyless filler could not place it, usually multi-URL-field ambiguity) used to
            # fall to the pool with no line at all — three of the 2026-08-24 run's thirteen
            # local-image cards came through exactly this silence.
            print("  %s: URL-mode rescue could not place a pick (%s) — local pool next"
                  % (media_type,
                     "no library pick returned" if not _u else "the URL filler refused"))
        except Exception as _e:
            print("  %s: URL-mode rescue failed (%s) — local pool next"
                  % (media_type, str(_e)[:60]))
    if already_tried:
        print("  %s: the picker would not open, URL mode could not place a pick, and a "
              "local file was already tried — the slot stays empty" % media_type)
        return False
    if media_type == 'image':
        folder, exts = _image_pool_for_model(RUN.model_name), _IMG_EXTS
    elif media_type == 'video':
        folder, exts = _video_pool_for_model(RUN.model_name), _VIDEO_EXTS
    elif media_type == 'audio':
        folder, exts = _audio_pool_for_model(RUN.model_name), _AUDIO_EXTS
    else:
        return False
    local = _pick_local_media(folder, exts, media_type=media_type)
    if not local and folder != _SLOT_FOLDERS.get(media_type, (None, None))[0]:
        # A content-specific pool with nothing in it: the general pool is still local, which is
        # what these models are routed away from the site's library for.
        local = _pick_local_media(_SLOT_FOLDERS[media_type][0], exts, media_type=media_type)
    if not local:
        print("  %s: the picker would not open and the local pool is empty" % media_type)
        return False
    print("  %s: the site's picker would not open — uploading %s from the pool instead"
          % (media_type, _os.path.basename(local)))
    if await _upload_local_file(page, local, media_type):
        # THE CENSUS SEES THE RESCUE'S LOCAL HALF — it was one of the invisible landings
        # behind "13 of the 25 generations were obviously using the local images"
        # (2026-08-24). A platform roll that dies here now prints the LEAK line.
        needs_specific = {
            'image': _image_pool_for_model(RUN.model_name) != _LOCAL_IMAGES,
            'video': _video_pool_for_model(RUN.model_name) != _LOCAL_VIDEOS,
            'audio': _audio_pool_for_model(RUN.model_name) != _LOCAL_AUDIO,
        }.get(media_type, False)
        note_landing(media_type,
                     'curated' if (needs_specific or _model_forces_local(RUN.model_name))
                     else 'local',
                     'picker would not open — pool rescue')
        return True
    return False


# CLOSING WHATEVER IS OPEN, written out four times with its own try/except each time. Escape
# failing is never interesting — the panel is already gone, or the page took the key — so the
# swallow is the whole body and duplicating it four ways only spreads the noise.
async def _press_escape(page):
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass


async def _open_file_browser(page, media_type=None):
    """Click a visible Browse Uploaded Files button and wait for the picker panel.
    The panel is a slide-in sidebar, NOT a [role='dialog'] — it opens as regular page DOM.
    Detected by: a 'Close' button + 'Uploaded Files' or 'Generated Media' tab becoming visible.

    media_type ('video'/'image'/'audio'): picks the Browse button whose nearby
    file input's `accept` matches that type, instead of blindly clicking
    whichever Browse button is first. Models with MULTIPLE Browse buttons of
    DIFFERENT types (e.g. Wan Vace 14B (Inpainting): 2 video slots + 1 image
    slot) were silently broken by the old "always click #0" behavior — an
    image upload attempt would click a VIDEO slot's Browse button (since it
    happened to be first/visible), open the wrong picker, find no matching
    items, and leave the real required video slot empty. Falls back to
    "first visible" when media_type is None or no type-matching button is
    found, so single-slot models are unaffected.
    Returns True if panel opened, False otherwise."""
    btns = page.get_by_text("Browse Uploaded Files")
    count = await btns.count()
    print(f"    open_file_browser: found {count} Browse button(s)")

    # A BROWSE BUTTON BELONGING TO A SLOT THE SCHEMA SAYS IS NOT MEDIA IS NOT OURS TO PRESS.
    #
    # THE SECOND CALLER, and the reason this comment is long. The split door was taught to ask
    # the schema before filling a slot, Qwen 3 TTS was re-run, and it failed with the identical
    # sentence — because when the roll says PLATFORM the file does not go through that door at
    # all. It comes through here, and here only knows about `accept`. One rule, two ways in,
    # and fixing one of them looks exactly like fixing the defect.
    #
    # Refusing to open beats picking a different file: there is no audio file anywhere that is
    # a safetensors speaker embedding, so every pick is wrong and the honest outcome is an
    # empty optional slot.
    _skip = await page.evaluate(with_slot_stop(BROWSE_BUTTON_FIELD_NAMES_JS))
    _model = RUN.platform_name or RUN.model_name
    _forbidden = {i for i, nm in enumerate(_skip or [])
                  if a_slot_no_file_of_ours_belongs_in(_model, nm or '')}
    if a_slot_no_file_of_ours_belongs_in(_model) or (
            _forbidden and len(_forbidden) >= count):
        if media_type:
            RUN.slots_left_empty_on_purpose.add(media_type)
        print(f"    open_file_browser: not opening — this form's only file slot(s) "
              f"{sorted(_forbidden)} are {[(_skip or [''])[i] for i in sorted(_forbidden)]}, "
              f"which the schema says no file of ours belongs in")
        return False

    target_idx = None
    if media_type and count > 1:
        hints = _MEDIA_ACCEPT_HINTS.get(media_type, ())
        target_idx = await page.evaluate(with_slot_stop("""(hints) => {
            VIS_DECL
            const btns = Array.from(document.querySelectorAll('button'))
                .filter(b => vis(b) && b.textContent.includes('Browse Uploaded Files'));
            for (let i = 0; i < btns.length; i++) {
                let box = btns[i].parentElement;
                for (let k = 0; k < 8 && box; k++) {
                    const fis = box.querySelectorAll('input[type="file"]');
                    // Only trust a SINGLE file input as "this button's own" —
                    // once box grows to contain 2+, querySelector's first
                    // match could belong to a SIBLING Browse button instead
                    // of button i (confirmed live 2026-07-10 as the exact
                    // bleed pattern breaking multi-slot models).
                    if (fis.length > 1) break;
                    if (fis.length === 1) {
                        const accept = (fis[0].getAttribute('accept') || '').toLowerCase();
                        if (hints.some(h => accept.includes(h))) return i;
                        break;
                    }
                    box = box.parentElement;
                }
            }
            return null;
        }"""), hints)
        if target_idx is not None:
            print(f"    open_file_browser: {media_type} accept-match -> button #{target_idx}")

    order = ([target_idx] if target_idx is not None else []) + list(range(count))
    seen = set()
    clicked = False
    for i in order:
        if i in seen:
            continue
        seen.add(i)
        try:
            btn = btns.nth(i)
            if await btn.is_visible(timeout=800):
                await btn.click(timeout=3000)
                print(f"    open_file_browser: clicked Browse button #{i}")
                clicked = True
                break
        except Exception:
            continue
    if not clicked:
        print("    open_file_browser: no visible Browse button found")
    # Poll for panel open — first check at 200ms (panel usually animates in fast),
    # then 500ms intervals. Max wait ~3 s. Accepts [role="dialog"] OR slide-in sidebar
    # (detected by visible Close button + file-browser tab text).
    for i in range(6):
        await page.wait_for_timeout(200 if i == 0 else 500)
        opened = await page.evaluate(with_slot_stop("""() => {
            VIS_DECL
            if (vis(document.querySelector('[role="dialog"]'))) return true;
            const els = Array.from(document.querySelectorAll('button,[role="tab"]')).filter(vis);
            const hasClose = els.some(e => e.textContent.trim() === 'Close');
            const hasTabs  = els.some(e =>
                ['Uploaded Files','Generated Media'].includes(e.textContent.trim()));
            return hasClose && hasTabs;
        }"""))
        if opened:
            return True
    await _press_escape(page)
    return False


async def _try_tab(page, tab_name):
    """Click a tab in the open dialog; wait for loading spinner to clear, with one retry."""
    try:
        await page.get_by_role("tab", name=tab_name).click(timeout=1500)
        await page.wait_for_timeout(300)
    except Exception:
        pass

    # Wait up to 15s for "Loading generated media..." to finish; retry click once if stuck.
    # FIX: scope the text check to the open dialog/panel, not document.body — a
    # background skeleton or hidden React node with the same text would cause a
    # false-positive and block the tab forever.
    _LOADING_JS = with_slot_stop("""() => {
        // Find the active file-picker panel (dialog or slide-in sidebar)
        let panel = document.querySelector('[role="dialog"]');
        if (!VISIBLE(panel)) {
            const close = Array.from(document.querySelectorAll('button'))
                .find(b => VISIBLE(b) && b.textContent.trim() === 'Close');
            if (close) {
                let p = close.parentElement;
                for (let i = 0; i < 12; i++) {
                    if (p && p.scrollHeight > 200) { panel = p; break; }
                    p = p && p.parentElement;
                }
            }
        }
        const root = VISIBLE(panel) ? panel : null;
        if (!root) return false;  // panel not open — nothing to wait for
        const t = (root.innerText || '').toLowerCase();
        return t.includes('loading generated media') || t.includes('loading uploaded');
    }""")
    for attempt in range(2):
        for _ in range(30):  # 30 × 500ms = 15s per attempt
            try:
                still_loading = await page.evaluate(_LOADING_JS)
            except Exception:
                still_loading = False  # page navigated away — stop waiting
            if not still_loading:
                return
            if await _sleep_unless_stopped(0.5):
                return
        if attempt == 0:
            print(f"    _try_tab: '{tab_name}' still loading after 15s, clicking tab again...")
            try:
                await page.get_by_role("tab", name=tab_name).click(timeout=1500)
                await page.wait_for_timeout(500)
            except Exception:
                pass
    print(f"    _try_tab: '{tab_name}' still loading after retry — continuing anyway")


# ---------------------------------------------------------------------------------------------
# PICKING AN ITEM OUT OF THE SITE'S OWN MEDIA PICKER — a JavaScript program, not Python.
#
# Held inline, it made its caller a 254-line function of which only 67 lines were Python; the
# rest was this. Length in a case like that says nothing about how tangled the Python is, and
# splitting the Python would not have touched it.
#
# It runs as ONE pass in the browser because the picker is a grid that redraws as it loads:
# finding a candidate, checking it is really visible, and clicking it have to happen without a
# round trip in between, or the element found in the first step is gone by the third.
# ---------------------------------------------------------------------------------------------
# THE DESCENT's two steps, shared shape with the scroll-to-fraction JS below: find the
# picker panel, find its tallest scroller. The first sends it to its CURRENT bottom (which
# is what makes an infinite loader fetch the next page) and reports the height it had; the
# second answers "has the list grown past that height" so the wait can end the moment the
# new page mounts instead of guessing at a delay.
# THE PICKER PANEL, FOUND THE ONE WAY. These thirteen lines — the dialog, or else the
# thing the Close button lives inside — were written out three times, which is three
# places the next fix to panel-finding can land in two of.
_FIND_THE_PANEL_JS = """
    let panel = document.querySelector('[role="dialog"]');
    if (!VISIBLE(panel)) {
        const close = Array.from(document.querySelectorAll('button'))
            .find(b => VISIBLE(b) && b.textContent.trim() === 'Close');
        if (close) {
            let p = close.parentElement;
            for (let i = 0; i < 12; i++) {
                if (!p) break;
                if (p.querySelectorAll('[role="tab"]').length >= 1) { panel = p; break; }
                p = p.parentElement;
            }
        }
    }
"""


# THE TALLEST SCROLLER UNDER THE PANEL, written once. Three programs walked every descendant of
# the panel for it — the descent's step, the poll that waits for the list to grow after the step,
# and the random jump — and they were three copies of the same eleven lines. One fragment now,
# spliced in the way _FIND_THE_PANEL_JS is; it leaves `root` and `tallestScroller` defined.
#
# The overflow test comes before the style read on purpose (B18): getComputedStyle on every
# descendant forces the browser to resolve style for every element under the panel, and only an
# element that overflows its own box can be a scroller — that is a cheap layout read, and it
# skips the majority of nodes without ever asking for their style.
#
# AND THE POLLS DO NOT WALK AT ALL (B45). A step of the descent walked once and then its polls
# walked again up to eight times waiting for the same list to grow — 4.2 walks a step measured on
# a fast stand-in loader, more on the site's slower grid, forty steps a browse. The step still
# walks and decides, because the list it wants may not overflow until a page has loaded; it
# STAMPS the scroller it chose, and the polls and the jump read the stamp back. No stamp means
# the step found no scroller, and the reader walks as before. Every look is rooted at the panel,
# so a stamp left on an element the panel no longer holds is never seen — a rebuilt list walks
# once more and is stamped again. The poll also asks the element the step actually scrolled,
# where it used to take the tallest scrollHeight of ANY scroller under the panel.
_TALLEST_SCROLLER_JS = """
    const root = VISIBLE(panel) ? panel : document.body;
    const tallestScroller = () => {
        let best = null, bestH = 0;
        for (const el of root.querySelectorAll('*')) {
            if (el.scrollHeight <= el.clientHeight + 40) continue;
            const s = getComputedStyle(el);
            if ((s.overflowY === 'auto' || s.overflowY === 'scroll') &&
                (el.scrollHeight - el.clientHeight) > bestH) {
                best = el; bestH = el.scrollHeight - el.clientHeight;
            }
        }
        return best;
    };
"""


_DIALOG_SCROLL_TO_BOTTOM_JS = with_slot_stop("""() => {
""" + _FIND_THE_PANEL_JS + _TALLEST_SCROLLER_JS + """
    const best = tallestScroller();
    root.querySelectorAll('[data-otoy-scroller]').forEach(e => e.removeAttribute('data-otoy-scroller'));
    if (best) best.setAttribute('data-otoy-scroller', '1');
    const t = best || root;
    t.scrollTop = t.scrollHeight;
    return t.scrollHeight;
}""")


_DIALOG_LIST_GREW_JS = with_slot_stop("""(h) => {
""" + _FIND_THE_PANEL_JS + _TALLEST_SCROLLER_JS + """
    const best = root.querySelector('[data-otoy-scroller]') || tallestScroller();
    return !!best && best.scrollHeight > h + 40;
}""")


# Jump to a RANDOM absolute position spanning the WHOLE loaded list — top, middle, or bottom — so
# picks sample the entire library instead of clustering near the top. (Starting at the top and
# doing a small up/down wheel walk tended to hover near the top — a random walk from a boundary
# rarely wanders far — so the same top files kept getting picked. Absolute jumps genuinely scroll
# up and down the full list.) Sets the tallest scroller's position to a fraction of its height.
# Lived inside the picking function until B45, rebuilt from its parts on every browse.
_DIALOG_SCROLL_TO_FRAC_JS = with_slot_stop("""(frac) => {
""" + _FIND_THE_PANEL_JS + _TALLEST_SCROLLER_JS + """
    const best = root.querySelector('[data-otoy-scroller]') || tallestScroller();
    const target = best || root;
    const max = Math.max(0, target.scrollHeight - target.clientHeight);
    target.scrollTop = Math.round(max * frac);
    return {scrolled: !!best, max};
}""")


_PICK_MEDIA_ITEM_JS = with_slot_stop("""(args) => {
        const recentKeys = args.recentKeys, mediaType = args.mediaType,
              maxSec = args.maxSec, poolNames = args.poolNames || [];
        // Locate the panel — try dialog first, then find via Close button ancestry
""" + _FIND_THE_PANEL_JS + """
        // NO DIALOG, NO PICK. When the picker never opened, this used to scan the whole
        // page as if it were the panel — and on Kling v3 [Standard] Turbo (2026-08-22,
        // 16:30) it clicked the form's own "View Uploaded File" preview button, reported
        // the slot filled (the previous model's remembered image supplied the thumbnail),
        // and left a preview modal over Create: a model that had been passing for days
        // failed with "no matching job ever appeared". A pick is only ever valid inside
        // the picker.
        if (!VISIBLE(panel)) return null;
        const root = panel;
        const SKIP = new Set([
            'Close','Browse Uploaded Files','Uploaded Files','Generated Media',
            'Use selected file','Upload','Cancel','Load more',
        ]);
        const vis = el => el && VISIBLE(el);
        // A card's words live in its aria-labels at least as often as in its text:
        // the site moved item names from button text ("10.pngToday") to
        // aria-label="Select 10.png" with EMPTY text, and every text-only reading
        // below went blind at once. Read both, always.
        const textOf = el => {
            let t = (el.textContent || '');
            if (el.getAttribute) t += ' ' + (el.getAttribute('aria-label') || '');
            if (el.querySelectorAll) {
                for (const d of Array.from(el.querySelectorAll('[aria-label]')).slice(0, 4))
                    t += ' ' + (d.getAttribute('aria-label') || '');
            }
            return t;
        };
        // THE SAME SHAPE the API route stores — see the_key_for_a_pick(). This route used to
        // key on the card's whole label ("Select 18_1024x1024.png") while the other stored the
        // bare name, so neither could see the other's picks in the list they share.
        const keyOf = el => textOf(el).replace(/\\s+/g, ' ').trim().toLowerCase()
            .replace(/^(?:select|choose|use|view)\\b[\\s:-]*/, '').slice(0, 50).trim();
        const skipRecent = new Set(recentKeys || []);

        // WHICH TYPE THIS DIALOG SERVES, from its own heading ("Select Image" /
        // "Select Video" / "Select Audio"). An audio request that lands in an image
        // dialog (a multi-Browse form where the by-type open picked wrong) must return
        // null fast so the caller falls back type-safe — before this guard it burned
        // every strategy against items that could never match (panel dump, 2026-08-22).
        if (mediaType && VISIBLE(panel)) {
            const m = (panel.textContent || '').slice(0, 300).match(/Select\\s+(Image|Video|Audio)/i);
            if (m && m[1].toLowerCase() !== mediaType) return null;
        }

        // Strategy 1: explicit [role="radio"] items
        let items = Array.from(root.querySelectorAll('[role="radio"]')).filter(vis);

        // Strategy 1.5: the site's own card affordance — a button whose aria-label is
        // "Select <name>". Present on BOTH tabs; on Generated Media it is the ONLY
        // signal (prompt-named items, empty textContent, no extension) — the 2026-08-22
        // panel dump showed 20 such cards while every strategy here found nothing,
        // which is the single biggest reason picks skewed to Uploaded Files. Scoped to
        // a REAL dialog: on document.body this pattern would match the form's own
        // "Select style" control.
        if (!items.length && VISIBLE(panel)) {
            items = Array.from(root.querySelectorAll('button[aria-label]'))
                .filter(b => vis(b) && /^select /i.test(b.getAttribute('aria-label') || ''));
        }

        // Strategy 2: buttons with a file extension in their words.
        // (The type-strict filter below drops any wrong-type items — the
        // platform library is mixed-type, so we can't assume it's pre-filtered.)
        if (!items.length) {
            items = Array.from(root.querySelectorAll('button'))
                .filter(b => vis(b) && !SKIP.has(b.textContent.trim()) &&
                    /\\.(png|jpg|jpeg|webp|gif|mp4|mov|webm|avi|mp3|wav|flac|m4a|ogg)\\b/i.test(textOf(b)));
        }

        // Strategy 3: containers of img / video / audio thumbnails
        if (!items.length) {
            const media = Array.from(root.querySelectorAll('img,video,audio')).filter(vis);
            items = media.map(el => {
                let p = el;
                for (let i = 0; i < 4; i++) {
                    if (!p.parentElement) break;
                    p = p.parentElement;
                    if (p.tagName === 'BUTTON' || p.getAttribute('role') === 'radio') return p;
                }
                p = el;
                for (let i = 0; i < 3; i++) { if (p.parentElement) p = p.parentElement; }
                return p;
            }).filter((el, i, a) => el && a.indexOf(el) === i);
        }

        // Strategy 4: any non-control button (catches audio items without extensions,
        // and image/video items whose filenames have no extension in the button text)
        if (!items.length) {
            items = Array.from(root.querySelectorAll('button'))
                .filter(b => vis(b) && !SKIP.has(b.textContent.trim()) &&
                    b.getAttribute('role') !== 'tab' && textOf(b).trim().length > 5);
        }

        // TYPE-STRICT FILTER: the platform "Uploaded Files"/"Generated Media"
        // library is MIXED-type. Without this an image-only slot could be handed
        // a random .mov from the library (confirmed live: BiRefNet got a
        // video/quicktime → "Unsupported file type" → the required Image slot
        // stayed empty → Create was disabled → the model failed). Keep only
        // items of the requested type; NEVER pick a clearly-wrong-type one. If
        // none strictly match, keep type-UNKNOWN items but still drop the wrong
        // types — and if that leaves nothing, return null so the caller falls
        // back to a type-safe LOCAL upload.
        if (mediaType) {
            const itemType = el => {
                if (el.querySelector && el.querySelector('video')) return 'video';
                if (el.querySelector && el.querySelector('audio')) return 'audio';
                const t = textOf(el);
                if (/\\.(mp4|mov|webm|avi|mkv)\\b/i.test(t)) return 'video';
                if (/\\.(mp3|wav|flac|m4a|ogg)\\b/i.test(t)) return 'audio';
                if (/\\b\\d{1,2}:\\d{2}\\b/.test(t) || /\\b\\d+(?:\\.\\d+)?\\s*s\\b/i.test(t)) return 'video';  // duration badge
                if (el.querySelector && el.querySelector('img')) return 'image';
                if (/\\.(png|jpe?g|webp|gif)\\b/i.test(t)) return 'image';
                // THE SITE'S SELECT BUTTONS ARE TRANSPARENT OVERLAYS ("absolute inset-0")
                // and the card's thumbnail is their SIBLING, never their child — so every
                // check above answers 'unknown' for exactly the items the aria strategy
                // finds, and the strict filter then discards the lot. Caught in writing by
                // the panel dump (Kling solo, 2026-08-22): dialog full, 20 imgs, zero
                // picked. Classify by the CARD: walk up a bounded three levels; video and
                // audio win at any level before an image does (a video card's poster is an
                // <img> too).
                let seenImg = false, card = el.parentElement;
                for (let k = 0; k < 3 && card; k++) {
                    if (card.querySelector('video')) return 'video';
                    if (card.querySelector('audio')) return 'audio';
                    if (card.querySelector('img')) seenImg = true;
                    card = card.parentElement;
                }
                if (seenImg) return 'image';
                return 'unknown';
            };
            // STRICT type match for EVERY slot type — the single chokepoint
            // that makes a wrong-type upload impossible at selection time, so
            // the site's "Unsupported file type" error can never be produced in
            // the first place (image→image, audio→audio, video→video only).
            //
            // We keep ONLY cards whose type is POSITIVELY confirmed to match.
            // A type-UNKNOWN card (extension-less, no <img>/<video>/<audio>, no
            // duration badge) can't be proven to be the right type, so we refuse
            // it too — the old code kept unknowns, which is exactly how an
            // extension-less .m4a ("My Voice Memo") slipped into Kling Video
            // v2.5's image-only slot (→ audio/x-m4a "Unsupported file type" →
            // required Image slot left empty → Create disabled). When nothing
            // strictly matches we return null and the caller falls back to a
            // type-safe LOCAL file of the correct type — always correct, never
            // crossed. (Real platform cards self-identify: images carry an <img>
            // thumbnail, videos a <video>/duration badge, audio an <audio> tag
            // or .mp3/.m4a name — so this only refuses genuinely ambiguous cards
            // in favour of a guaranteed-correct local file.)
            items = items.filter(el => itemType(el) === mediaType);
            // DURATION-STRICT for timed media when the model has a stated cap: a card
            // whose badge reads over the limit is a guaranteed rejection (Minimax's
            // "audio clips are 15 seconds or less", 2026-08-23), and for audio a card
            // with NO readable duration cannot be proven safe — refuse it and let the
            // local pool (which trims to the limit) carry the slot.
            if (maxSec && (mediaType === 'audio' || mediaType === 'video')) {
                const durOf = el => {
                    const t = textOf(el);
                    let m = t.match(/(\\d+):(\\d\\d)\\b/);
                    if (m) return parseInt(m[1]) * 60 + parseInt(m[2]);
                    m = t.match(/(\\d+(?:\\.\\d+)?)\\s*s\\b/i);
                    return m ? parseFloat(m[1]) : null;
                };
                items = items.filter(el => {
                    const d = durOf(el);
                    return d !== null && d <= maxSec;
                });
            }
        }

        // NEVER ONE OF OUR OWN FILES: 24% of the site's Uploaded library is copies of
        // the local pool from past runs, and mid-run the NEWEST files are exactly what
        // a local-rolled model uploaded minutes earlier (Kling picked "8.jpg" five
        // minutes after another model uploaded it, 2026-08-23). A platform pick that
        // lands one of our own files is a local image on the owner's screen whatever
        // the census calls it. Name-boundary match so "14.png" never trips on "4.png".
        // poolNames ARE STEMS — see local_pool_stems(); boundary on both sides is why.
        if (poolNames.length) {
            const isOurs = el => {
                const t = ' ' + textOf(el).toLowerCase();
                return poolNames.some(p => {
                    for (let i = t.indexOf(p); i !== -1; i = t.indexOf(p, i + 1)) {
                        if (!/[a-z0-9._-]/.test(t[i-1]) && !/[a-z0-9]/.test(t[i+p.length]||' ')) return true;
                    }
                    return false;
                });
            };
            items = items.filter(el => !isOurs(el));
        }
        // ...NOR A SECOND PICK FROM THE SAME BATCH THIS RUN. A card's label is its
        // prompt text; the same stem twice means the same batch of near-identical
        // frames ("all from the same batch of images", 2026-08-24). Soft filter, same
        // reason as skipRecent: an all-one-batch window must still yield a pick.
        const usedStems = args.usedStems || [];
        if (usedStems.length) {
            const stemOf = el => {
                let t = textOf(el).toLowerCase().replace(/^\\s*select\\s+/, '');
                t = t.replace(/[_\\-]+/g, ' ').replace(/\\s+/g, ' ').trim().slice(0, 32).trim();
                return t.length >= 12 ? t : null;
            };
            const freshBatch = items.filter(el => {
                const s = stemOf(el);
                return !s || !usedStems.includes(s);
            });
            if (freshBatch.length) items = freshBatch;
        }

        if (!items.length) return null;

        // Pick uniformly from ALL items across every row and column —
        // then scroll the chosen card into view so the click coordinates are valid.
        // This gives every card an equal chance regardless of current scroll position.
        const fresh = items.filter(el => !skipRecent.has(keyOf(el)));
        const pool  = fresh.length ? fresh : items;
        const chosen = pool[Math.floor(Math.random() * pool.length)];

        // Scroll chosen card into view so getBoundingClientRect() returns valid coords.
        chosen.scrollIntoView({block: 'nearest', inline: 'nearest'});

        // For [role="radio"] cards (audio/video/image pickers): clicking at the
        // card center lands in the media player area which intercepts the click
        // without selecting. Click the label area (bottom 12%, left 35%) instead.
        if (chosen.getAttribute('role') === 'radio') {
            const r = chosen.getBoundingClientRect();
            return {key: keyOf(chosen), x: Math.round(r.left + r.width * 0.35), y: Math.round(r.top + r.height * 0.88)};
        }
        // FIX (2026-07-11): chosen.click() is a raw JS click — this exact site
        // is already confirmed (model-selector button, Create button, model-
        // picker options) to silently SWALLOW plain .click() calls on React
        // elements while mid-render, leaving the click looking like it
        // "worked" (a stray thumbnail can still render) without the
        // selection actually registering in React state. That's the likely
        // reason some platform-picker image selections produced an empty or
        // stale image_url at submit time even though a thumbnail appeared to
        // confirm. Return real coordinates here too so the caller does an
        // actual page.mouse.click(), consistent with every other click in
        // this file that targets a React control.
        const r = chosen.getBoundingClientRect();
        return {key: keyOf(chosen), x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2)};
    }""")


async def _click_random_item(page, media_type=None, max_seconds=None):
    """Click a random file item in the open file picker panel, avoiding recent picks.
    media_type: 'image', 'video', or 'audio' — used for recent-pick tracking.
    Handles slide-in panel (not [role='dialog']):
      - Strategy 1: [role="radio"] items
      - Strategy 2: buttons with filename.ext text ("10.pngToday")
      - Strategy 3: img/video/audio thumbnail containers
      - Strategy 4: any non-control button (audio items have no extension)
    Returns True if something was clicked."""
    recent = list(_recent_platform.get(media_type) or []) if media_type else []
    # THE CROSS-RUN MEMORY TOO: the in-run list dies with the process, and back-to-back
    # runs re-clicked the same narrow window night after night (the same card 7 times
    # across two runs, 2026-08-23). Card keys and file names live in one list — a card
    # key that matches nothing is harmless, a name that matches a card key is a repeat.
    recent = list(recent) + _recent_picks()

    # A COLD DIALOG FETCHES ITS LIST OVER THE NETWORK, and every settle below was tuned for
    # the lazy-load case (list already fetched, tiles re-rendering on scroll) with ceilings
    # under half a second. Measured live 2026-08-22: a freshly opened picker shows its first
    # tile ~0.3-0.6s after the dialog appears, but two picks in that morning's 20-model run
    # fired before their tiles existed, read "no items found in panel", and silently fell
    # back to a local file — which is one of the four ways the owner's queue ended up 100%
    # local-pool images. A grid that is already populated costs one ~100ms poll; only a
    # panel with nothing in it yet pays more, and 3.5s is well past the measured worst case.
    await _settle_until(page, lambda: page.evaluate(_MEDIA_TILES_VISIBLE_JS),
                        3500, step_ms=100)

    # Randomly scroll the panel with real mouse-wheel events so React's lazy
    # loader fires and loads different items into the DOM each time.
    # scrollTop= doesn't trigger React scroll handlers — wheel events do.
    panel_center = await page.evaluate(with_slot_stop("""() => {
""" + _FIND_THE_PANEL_JS + """
        if (!VISIBLE(panel)) return null;
        const r = panel.getBoundingClientRect();
        return { x: Math.round(r.left + r.width * 0.5), y: Math.round(r.top + r.height * 0.5), w: Math.round(r.width), h: Math.round(r.height) };
    }"""))
    if panel_center:
        # Wander the mouse around the panel randomly before settling on an item —
        # moves both horizontally and vertically so every card in the grid has a
        # chance of being hovered/selected, not just the top-left cluster.
        panel_w = panel_center.get('w', 400)
        panel_h = panel_center.get('h', 500)
        px, py = panel_center['x'], panel_center['y']
        wander_steps = random.randint(0, 5)
        for _ in range(wander_steps):
            nx = px + random.randint(-panel_w // 3, panel_w // 3)
            ny = py + random.randint(-panel_h // 3, panel_h // 3)
            await page.mouse.move(nx, ny)
            await page.wait_for_timeout(40)
        await page.mouse.move(px, py)

        # 3-6 jumps (was 2-4) and a deeper settle below: the owner watched a run's picks
        # and every one was a LATEST file — the list only mounts what has been scrolled
        # through, and page-two of the library takes longer to arrive than the old 480ms
        # ceiling allowed, so the deep jumps landed on nothing and the pick fell back to
        # whatever was mounted at the top (2026-08-22: "you arent scrolling down randomly
        # and far enough").
        # THE DESCENT — scroll the way a human does, and the way the owner literally
        # instructed twice: "have the picker scroll randomly down and randomly choose".
        # The grid is an infinite loader: it only adds files when the bottom is reached,
        # so random jumps WITHIN the loaded portion (the old code) could never leave the
        # first window — the run's own click log showed the same card picked 7 times.
        # Each step here scrolls to the CURRENT bottom and waits for the list to GROW;
        # a random number of steps means every pick browses to a different depth, and
        # the final random jump then lands anywhere in everything loaded so far. A step
        # whose growth never comes means the library's end (or a stall) — pick from here.
        # TEN PAGE-LOADS IS NOT DEEP against fifteen thousand generations, and the comment
        # above claimed it was. The owner kept meeting the same picture: a run's newest items
        # ARE that run's own output, so model A's result sat near the top of the grid for
        # models B through H. Measured on the pick log, 95 of 300 picks were repeats.
        #
        # WEIGHTED TOWARDS DEEP, not uniform. A shallow descent can only ever sample the top,
        # so with a uniform depth the top stays over-represented however high the ceiling
        # goes; sqrt pushes most descents near the ceiling and flattens where picks land.
        # Bounded by BOTH a step count and a wall clock, because the cost lands on every
        # browse and a slow grid must not turn one pick into a minute. The owner chose this
        # trade deliberately (2026-08-31) — deeper picks, slower run.
        depth = int(_DESCENT_MAX_STEPS * (random.random() ** 0.5))
        _until = _time.monotonic() + _DESCENT_BUDGET_S
        for _step in range(depth):
            if _cancel_stop_requested() or _time.monotonic() > _until:
                break          # Stop outranks browsing depth, and so does the budget
            try:
                _h = await page.evaluate(_DIALOG_SCROLL_TO_BOTTOM_JS)
            except Exception:
                break
            if not await _settle_until(
                    page, lambda _h=_h: page.evaluate(_DIALOG_LIST_GREW_JS, _h),
                    900, step_ms=120):
                break          # the list stopped growing — this is the end of the library
        # And the random landing spot inside everything now loaded (kept from before —
        # the descent decides how MUCH is loaded, this decides WHERE in it we look).
        for _j in range(random.randint(1, 2)):
            frac = random.random()
            try:
                await page.evaluate(_DIALOG_SCROLL_TO_FRAC_JS, frac)
            except Exception:
                pass
            await _settle_until(page, lambda: page.evaluate(_MEDIA_TILES_VISIBLE_JS),
                                950, step_ms=60)

        # A little extra wheel jitter at the final spot to nudge lazy loading and
        # vary the exact visible window (kept from the original behavior).
        ticks = random.randint(0, 6)
        for _ in range(ticks):
            dy = random.choice([1, -1]) * random.randint(80, 400)
            dx = random.choice([1, -1, 0, 0]) * random.randint(0, 200)
            await page.mouse.wheel(dx, dy)
        # ONE settle after the jitter rather than 60ms after every tick and 450ms at the end.
        # The ticks vary the visible window; they are not each worth waiting on. What matters
        # is that the window has settled before anything is picked.
        await _settle_until(page, lambda: page.evaluate(_MEDIA_TILES_VISIBLE_JS),
                            450, step_ms=60)

    key = await page.evaluate(_PICK_MEDIA_ITEM_JS,
                              {"recentKeys": recent, "mediaType": media_type,
                               "maxSec": max_seconds,
                               "poolNames": sorted(local_pool_stems()),
                               "usedStems": sorted(_PICK_STEMS_THIS_RUN)})

    if key:
        key_str = key['key'] if isinstance(key, dict) else key
        click_x  = key['x']  if isinstance(key, dict) else None
        click_y  = key['y']  if isinstance(key, dict) else None
        if click_x is not None:
            await page.mouse.click(click_x, click_y)
        print(f"    click_random_item({media_type}): clicked '{key_str[:40]}'")
        # PROVENANCE, for the force-local latch. A file-format rejection may only latch
        # a model "always local from now on" if a PLATFORM pick was actually involved —
        # this is the one chokepoint every platform pick of every media type passes
        # through. Without it, a format error caused by one of OUR OWN pool files
        # latched the model against a picker it had never used (9 of the 16 latches
        # found standing on 2026-08-22 carried errors like "Stop requested" and
        # "something went wrong on our end" — nothing a local-only diet could fix).
        note_upload_source(media_type or 'image', 'platform')
        if media_type and media_type in _recent_platform:
            _recent_platform[media_type].append(key_str)
        # The card's key is stable between runs (same label, same aria), so persisting
        # it is what stops tomorrow's run re-clicking tonight's card — the in-run list
        # above dies with the process, which is how one card got clicked 7 times.
        _remember_pick(key_str)
        note_pick_stem(key_str)   # one pick per BATCH per run, both routes
    else:
        print(f"    click_random_item({media_type}): no items found in panel")
        # SAY WHAT THE PANEL HELD, because "no items" has now been diagnosed blind twice.
        # 2026-08-22, same hour: a hands-on probe of the same dialog showed items in 0.3s
        # while the run's picker read empty through a 3.5s wait — so the difference lives
        # in the RUN's browser (off-screen window, lazy-loaded grid), and only the panel's
        # actual contents at the moment of failure can name it. One line, failure path only.
        try:
            import json as _json
            state = await page.evaluate(with_slot_stop(r"""() => {
                const dlg = document.querySelector('[role="dialog"]');
                const root = (dlg && VISIBLE(dlg)) ? dlg : document.body;
                const tabs = Array.from(root.querySelectorAll('[role="tab"],button'))
                    .filter(b => /uploaded files|generated media/i.test(b.textContent || ''))
                    .map(b => (b.textContent || '').trim().slice(0, 16) + '='
                        + (b.getAttribute('data-state') || b.getAttribute('aria-selected') || '?'));
                const vbtns = Array.from(root.querySelectorAll('button')).filter(b => VISIBLE(b));
                return {dialogVisible: !!(dlg && VISIBLE(dlg)),
                        tabs,
                        visibleButtons: vbtns.length,
                        imgs: root.querySelectorAll('img').length,
                        arias: vbtns.map(b => b.getAttribute('aria-label') || '')
                                    .filter(a => a).slice(0, 4),
                        text: (root.textContent || '').replace(/\s+/g, ' ').slice(0, 140)};
            }"""))
            print(f"    click_random_item({media_type}): panel at failure: "
                  + _json.dumps(state, ensure_ascii=False)[:400])
        except Exception as _e:
            print(f"    click_random_item({media_type}): panel dump failed ({str(_e)[:60]})")

    return bool(key)


async def _require_button(locator, ceiling_ms):
    """Wait for this button, but never wait for one that is not there. Raises if it never shows.

    THE SAME LESSON AS THE PREVIEW MODAL, SWEPT THIS TIME. `wait_for(state="visible", ms)` pays
    the FULL ceiling whenever the element is absent, and absent is routine here — the site only
    raises a "Use selected file" confirmation for some fields. Six call sites each burned 1.5-3s
    proving a button was not on screen, roughly 667 platform picks a run.
    The fix already existed a couple of thousand lines above, on the preview-modal wait, and was
    never carried across to its siblings. One helper now, so there is one place to be wrong.
    """
    if await locator.count() == 0:
        raise Exception("that button is not on the page at all")
    await locator.wait_for(state="visible", timeout=ceiling_ms)


# Is there anything under the cursor to pick yet? The picker's grid lazy-loads as it scrolls, so
# this is the question the fixed sleeps in click_random_item were standing in for.
_MEDIA_TILES_VISIBLE_JS = """() => {
    const dlg = document.querySelector('[role="dialog"]') || document.body;
    for (const el of dlg.querySelectorAll('img, video')) {
        const r = el.getBoundingClientRect();
        if (r.width > 24 && r.height > 24 && r.bottom > 0 && r.top < innerHeight) return true;
    }
    return false;
}"""


async def _populate_all_empty_file_slots(page, aggressive=False):
    """Populate EMPTY file slots with a file matching THAT slot's own accepted
    type (image→image, video→video, audio→audio). Per-slot type detection +
    sibling-bleed scoping mirror _fill_slots_by_accept, so a wrong-type file is
    never dumped into a typed slot. Returns the count filled.

    Two modes:
      • aggressive=False (default — the pre-Create FAILSAFE, runs AFTER the
        in-depth per-model fill): CONSERVATIVE. Always fills an empty AUDIO slot
        (independent, safe — e.g. Wan v2.6 [T2V]'s optional audio-driven input),
        but will NOT add a second VISUAL (image/video) input when a visual slot
        is already filled — that respects the main logic's deliberate "pick ONE
        visual slot" choice for multi-visual models, so this never regresses a
        model the in-depth fill already handled.
      • aggressive=True (the stuck-'Could not click Create' fallback): fills
        EVERY empty slot to get an under-filled required form unstuck.

    NB: file <input>s are usually 0-size/hidden, so emptiness is judged by the
    slot container's "Click to upload / drag & drop" placeholder (present =
    empty), NOT by input visibility."""
    try:
        info = await page.evaluate(with_slot_stop(r"""() => {
            const KW = MEDIA_KW_WORDS;
            const ownScopeLimit = el => (SLOT_STOP(el));
            const isEmpty = i => {
                let el = i.parentElement, scope = el;
                for (let d = 0; d < 8 && el; d++) { if (ownScopeLimit(el)) break; scope = el; el = el.parentElement; }
                if (!scope) return true;   // HAS_FILE first: the input knows, text can bleed
                return !HAS_FILE(i) && /click to upload|drag & drop/i.test(scope.textContent || '');
            };
            const typeOf = i => {
                const acc = (i.getAttribute('accept') || '').toLowerCase();
                for (const t of ['image','video','audio']) if (KW[t].some(k => acc.includes(k))) return t;
                let el = i.parentElement, text = '';
                for (let d = 0; d < 6 && el; d++) {
                    if (ownScopeLimit(el)) break;
                    const tt = (el.textContent || '').toLowerCase();
                    if (/supported format|(image|video|audio)\s*file/i.test(tt)) { text = tt; break; }
                    el = el.parentElement;
                }
                for (const t of ['image','video','audio']) if (KW[t].some(k => text.includes(k))) return t;
                return null;
            };
            const empties = [];
            let visualFilled = false;   // a non-empty image/video slot already present
            Array.from(document.querySelectorAll('input[type=file]')).forEach((i, idx) => {
                const held = (i.files && i.files.length) || !isEmpty(i);
                const t = typeOf(i);
                if (held) { if (t === 'image' || t === 'video') visualFilled = true; return; }
                empties.push({ idx, mtype: t });
            });
            return { empties, visualFilled };
        }"""))
    except Exception:
        return 0
    empties = (info or {}).get('empties') or []
    bool((info or {}).get('visualFilled'))
    if not empties:
        return 0
    filled = 0
    for slot in empties:
        idx = slot['idx']
        _mt = slot.get('mtype')
        # A SLOT EMPTIED ON PURPOSE IS NOT AN OVERSIGHT. This pass fills every empty slot, so it
        # walked in behind the exclusivity rule and put the file back: Seed Audio dropped its
        # image because the model cannot take image and audio together, then sent one anyway.
        if _mt and _mt in getattr(RUN, 'slots_left_empty_on_purpose', ()):
            print(f"  leaving the {_mt} slot empty — the schema forbids it here")
            continue
        # CONSERVATIVE mode (pre-Create failsafe, runs for every model): touch
        # ONLY empty AUDIO slots — they're independent and safe, and this is the
        # specific gap seen live (Wan v2.6 [T2V]'s optional audio-driven input
        # left blank). Deliberately NEVER add an image/video input the in-depth
        # per-model logic chose to leave empty — that logic is well-tested and
        # must not be second-guessed here. Aggressive mode (only after Create
        # actually stayed disabled) still fills everything to get unstuck.
        if not aggressive and _mt != 'audio':
            continue
        # Unknown type → default to image (most common); the pre-Create
        # _verify_and_fix_file_types backstop corrects any wrong-type guess.
        mtype = slot.get('mtype') or 'image'
        # Pool-aware folder selection so a learned needs-body/needs-speech model
        # still gets the right curated clip even on this last-resort path.
        if mtype == 'image':
            folder, exts = _image_pool_for_model(RUN.model_name), _IMG_EXTS
        elif mtype == 'video':
            folder, exts = _video_pool_for_model(RUN.model_name), _VIDEO_EXTS
        elif mtype == 'audio':
            folder, exts = _audio_pool_for_model(RUN.model_name), _AUDIO_EXTS
        else:
            folder, exts = _SLOT_FOLDERS['image']
        # THE PLATFORM DOOR FIRST, even on the last-resort sweep. This filler handed
        # FLUX 3 [Draft] a pool image with no roll and no census entry (one of the
        # 2026-08-24 thirteen): a general slot with a platform roll gets its pick
        # through the slot's own Use-URL toggle before the pool is touched. Curated
        # pools and latched models keep their deliberate local routing.
        _general_here = (not _model_forces_local(RUN.model_name)) and (
            folder == _SLOT_FOLDERS.get(mtype, (None,))[0])
        if _general_here and the_models_media_roll() == 'platform':
            try:
                if await _fill_slot_from_platform_via_url(page, idx, media_type=mtype):
                    filled += 1
                    print(f"  file-fill: slot#{idx} ({mtype}) took a platform pick via its "
                          "URL mode")
                    note_landing(mtype, 'platform', 'populate url')
                    continue
            except Exception:
                pass
        # _pick_local_media applies any LEARNED per-model format constraint
        # (from a prior "use .wav or .mp3"-type rejection). Until a model has
        # rejected a format, ALL advertised formats stay in play on purpose —
        # exercising .m4a/.flac/etc. is how we surface real site bugs.
        local = _pick_local_media(folder, exts, media_type=mtype)
        if not local:
            print(f"  file-fill: slot#{idx} needs {mtype} but no local {mtype} available")
            continue
        try:
            if mtype == 'image':
                ok = await _upload_image_smart(page, idx, local)
            else:
                await place_file_in_slot(page, idx, local)
                # Stop as soon as the upload request appears; same 800ms ceiling.
                _w0 = _UPLOAD_TRACKER['writes']
                # `w=_w0` binds the value NOW. Two of these sit inside a loop, where a bare closure
                # would read whatever _w0 held by the time it ran — harmless here only because the
                # wait is awaited immediately, which is the kind of 'only works by accident' the
                # checker is for.
                await _settle_until(page, lambda w=_w0: _UPLOAD_TRACKER['writes'] > w
                                    or _uploads_in_flight() > 0, 800)
                ok = True
            if ok:
                filled += 1
                print(f"  file-fill: filled empty slot#{idx} ({mtype}) with {_os.path.basename(local)}")
        except Exception as e:
            print(f"  file-fill: slot#{idx} fill failed: {e}")
    return filled


@_records_a_failed_upload("an image")
async def upload_image_from_platform(page, field_type="image", clear_existing=True):
    """Upload an image — tries local media_upload/images/ folder first,
    falls back to the platform's Browse Uploaded Files dialog.

    clear_existing=False skips wiping already-loaded image slots — needed to
    fill a SECOND required image slot (e.g. Image Apps v2 (Virtual Try-on)'s
    Person Image + Clothing Image) without erasing the first one an earlier
    call already filled. Mirrors select_video_from_platform's same flag."""
    if clear_existing:
        # Clear all loaded image slots — models can have multiple (e.g. Virtual Try-on)
        for _ in range(6):
            if not await _clear_media_slot(page, 'image'):
                break
            await page.wait_for_timeout(300)

    # ── Local file ─────────────────────────────────────────────────
    # Face/avatar/character models need a detectable face — draw from the
    # curated face pool much more often (80%), since a random platform pick
    # (or a general local image) has no guarantee of a usable face, which
    # triggers "couldn't detect a face". Everything else keeps the usual 25%.
    prefer_body = _model_needs_body_image(RUN.model_name)
    prefer_face = (not prefer_body) and _model_needs_face_image(RUN.model_name)
    local_pool = _image_pool_for_model(RUN.model_name)
    # UNIVERSAL RULE (2026-07-22, user request): any model routed to a SPECIFIC
    # content pool — body, face, product, sketch, garment, OR a need LEARNED at
    # runtime (e.g. from a "couldn't detect your complete upper body / face"
    # error, which adds the model to _NEEDS_BODY_MODELS/needs-face) — uses 100%
    # LOCAL from that pool and never reaches for the website's uploaded files.
    # The website library can't guarantee the RIGHT KIND of image (a clear
    # upper body, a usable face, an isolated product…), so a platform pick
    # reliably trips the model's own content check. Detected generically as
    # "the model's pool isn't the general pool", so future learned needs are
    # covered automatically. Ordinary/general-pool models keep the 25/75 split.
    needs_specific_pool = (local_pool != _LOCAL_IMAGES)
    go_local = _this_media_comes_from_our_own_folder(needs_specific_pool)
    _tried_local = False
    if go_local:
        _tried_local = True
        local = _pick_local_media(local_pool, _IMG_EXTS, media_type='image')
        # Specific pool empty → fall back to the GENERAL LOCAL pool (still local,
        # never the website) so we honor "always local" for these models.
        if not local and needs_specific_pool:
            local = _pick_local_media(_LOCAL_IMAGES, _IMG_EXTS, media_type='image')
        if local:
            _pool_note = "  (body pool)" if prefer_body else ("  (face pool)" if prefer_face else "")
            print(f"  upload_image: local path -> {_os.path.basename(local)}{_pool_note}")
            if await _upload_local_file(page, local, 'image'):
                print("  upload_image: local upload OK")
                # The census gap this closed: FLUX 3's whole landing path was invisible
                # to the end-of-run statistic (memory'd as a known gap, proven live
                # 2026-08-23 — four models absent from a 25-model census).
                note_landing('image', 'curated' if needs_specific_pool else 'local',
                             'pool routing' if needs_specific_pool else '25% roll')
                return True
            print("  upload_image: local upload FAILED, falling back to platform")
            # Local upload failed — fall through to platform browser

    return await _pick_image_from_platform(page, _tried_local=_tried_local)


# ONE ROLL PER MODEL PER RUN. The dice used to roll per SLOT per PASS, and the owner
# measures per MODEL: with Edit Verification's two passes, a mathematically perfect
# per-slot 75/25 still shows a pool image on ~44% of MODEL CARDS — which is exactly
# what they counted (12 of 25) and exactly what they rejected ("I do not accept your
# explanation"). So the roll is now decided once per model for the whole run — every
# general slot, every retry, every edit pass of that model follows its one roll —
# and "25% of models use local files" becomes the thing the code literally enforces,
# in the unit the owner counts. Curated pools and learned latches are unaffected
# (they never roll).
_MODEL_MEDIA_ROLL = {}


# THE LOCAL QUOTA — the per-run ceiling on how many models may roll local. Fair dice at
# 25% still deal 6 or 7 local models to a 25-model run every third night, and the owner
# counts PER RUN, not in expectation ("still seeing 9 or 10 local images on this latest
# run", 2026-08-24, on a run whose dice were mathematically fine). So the dice keep the
# WHICH random, and the quota makes the HOW MANY exact: once a run has spent its 25% of
# the queue, every remaining model goes platform. Set by the engine when the queue is
# known; None (tests, ad-hoc imports) means pure dice, unchanged.
_LOCAL_ROLL_QUOTA = None


def set_local_roll_quota(models_in_queue):
    """Cap this run's local rolls at 25% of the queue (always at least 1)."""
    global _LOCAL_ROLL_QUOTA
    try:
        n = int(models_in_queue)
        _LOCAL_ROLL_QUOTA = max(1, round(n * _LOCAL_MEDIA_ODDS)) if n > 0 else None
        if _LOCAL_ROLL_QUOTA:
            print(f"  media roll quota: at most {_LOCAL_ROLL_QUOTA} of {n} models may roll "
                  "local this run — the split is exact per run now, not just on average")
    except Exception:
        _LOCAL_ROLL_QUOTA = None


# WRITTEN THREE TIMES, WORD FOR WORD, in the image, video and audio pickers. One predicate
# with three copies is the shape this project keeps paying for: a rule changed in one of them
# is a rule that silently disagrees with itself in the other two. Collapsed here so the media
# roll has exactly one reader, and so the roll's own branches (below) can be reasoned about
# without checking which of three call sites is being asked.
def _this_media_comes_from_our_own_folder(needs_specific_pool):
    """Should this slot be filled from media_upload rather than from the site?"""
    return bool(needs_specific_pool
                or _model_forces_local(RUN.model_name)
                or the_models_media_roll() == 'local')


def the_models_media_roll():
    """'platform' or 'local' — this model's one roll for the whole run."""
    name = RUN.model_name or "?"
    if name not in _MODEL_MEDIA_ROLL:
        # A MASK MODEL HAS NO ROLL TO MAKE. Its two inputs have to belong together — a mask
        # means nothing except beside the exact file it was made from — and we can only supply
        # one for a file we hold. Sent to the site's library instead, the source is a clip we
        # never had, so there is nothing to build a mask from and nothing to look one up by,
        # and the mask slot falls back to whatever the pool offers. Photographed by the owner
        # on Bria - Eraser (Mask): a city aerial in one slot, an unrelated snow-and-chimney
        # clip in the other. Neither the 25/75 split nor its quota applies here, because this
        # is not a preference about variety — the alternative simply cannot work.
        # AND THE OTHER PAIR THAT HAS TO BELONG TOGETHER IS THE IMAGE AND THE PROMPT.
        #
        # Same rule as the mask above, one field over. A segmenter is given a picture and a
        # word and has to find the word in the picture, so a photograph from our pool with an
        # object name from their example is the same broken pairing a mask model gets from the
        # library — and it failed the same way three runs running. Checked BEFORE the mask
        # branch because Sam 3 (3d Objects) is in both: its `mask_urls` is optional, while its
        # prompt is not optional in practice at all.
        # Recorded as PLATFORM rather than as a third value on purpose: three call sites read
        # this by comparing to 'local' or to 'platform', and a value neither of them knows
        # falls between the two paths instead of taking one. Which hosted URL it then gets is
        # decided in a_hosted_url_that_works, where the model's own example outranks the pool.
        if the_image_and_prompt_must_be_one_pair(RUN.platform_name or name):
            _MODEL_MEDIA_ROLL[name] = 'local'
            print("  media roll for this model: LOCAL, from THE SITE'S OWN EXAMPLE — its "
                  "prompt has to name something that is in its image, so their published "
                  "picture is fetched and uploaded as a file rather than picked at random")
            return _MODEL_MEDIA_ROLL[name]
        if the_model_wants_a_mask(RUN.platform_name or name) or _input_fps_for(name):
            _MODEL_MEDIA_ROLL[name] = 'local'
            print("  media roll for this model: LOCAL (forced) — it needs a file whose own "
                  "properties we can measure (a matching mask, or a stated frame rate)")
            return _MODEL_MEDIA_ROLL[name]
        if _LOCAL_ROLL_QUOTA is not None and sum(
                1 for v in _MODEL_MEDIA_ROLL.values() if v == 'local') >= _LOCAL_ROLL_QUOTA:
            _MODEL_MEDIA_ROLL[name] = 'platform'
            print(f"  media roll for this model: PLATFORM (the run's local quota of "
                  f"{_LOCAL_ROLL_QUOTA} is spent) — one roll per model")
            return _MODEL_MEDIA_ROLL[name]
        _MODEL_MEDIA_ROLL[name] = 'local' if random.random() < _LOCAL_MEDIA_ODDS else 'platform'
        print(f"  media roll for this model: {_MODEL_MEDIA_ROLL[name].upper()} "
              f"({'25%' if _MODEL_MEDIA_ROLL[name] == 'local' else '75%'}) — one roll per"
              " model; all its general slots, retries and edit passes follow it")
    return _MODEL_MEDIA_ROLL[name]


# A LIBRARY LINK IS A SIGNED LINK, AND A SIGNATURE HAS A CLOCK ON IT.
#
# Measured 2026-08-25 from this app's own records: every download_url the site's library
# hands out is an R2 presigned URL carrying X-Amz-Expires=259200 — exactly 72 hours — and
# X-Amz-Date is the moment the ASSET WAS CREATED, not the moment we asked for it. The
# library spans months, we draw from it uniformly, and so most of what we draw is already
# dead: of the fourteen dated generated picks in the last run's own pick log, ELEVEN were
# past the window when we handed them over, the oldest by 2,813 hours. R2 answers the
# site's backend with 403 ExpiredRequest, and the site paraphrases that as the family of
# messages this run collected nine of — "Can not access file.", "We couldn't access your
# file", "not publicly accessible", "URL returned 404".
#
# Every one of those was ours. The cure costs nothing: the expiry is written in the URL
# itself, so a row can be judged without a single network call, right beside the duration
# and size guards that already live in these filters. Only the URL-mode half is affected —
# a pick made by clicking in the site's own picker window is served by the page and never
# goes near a signature — so the variety the owner asked for is untouched.
#
# A URL with no signature at all (our own hosted pools, a schema example) is NOT judged
# here: unknown passes, exactly like the duration rule above it.
def _a_url_box_can_use_this_link(url):
    """Is this link one the SITE's own fetcher could read? Unknown counts as yes.

    A PRIVATE OBJECT WITH NO SIGNATURE IS READABLE BY NOBODY. The library API hands back
    links like

        https://ddd3ad329df048bc58dd2a3d168f30cd.r2.cloudflarestorage.com/
            otoy-ai-private-staging/8e8fed…

    and the bucket says what it is in its own name. Inside the picker DIALOG that does not
    matter — the site resolves its own asset. Pasted into a URL BOX it becomes a plain
    fetch, and the site answers "We couldn't access the file from the provided link" about
    an object it owns. Rife and Rife [V2V] each spent an attempt on exactly that on
    2026-08-26 before the refusal store rotated them onto something public.

    The freshness gate cannot catch this: it reads X-Amz-Date and X-Amz-Expires and says
    "not a signed link — nothing to judge", which is right for a PUBLIC link and wrong for
    this one. So the two questions are asked together — a private-looking host must also
    carry a signature.

    Deliberately narrow. Anything that is not visibly a private store is allowed through,
    because a false refusal here empties the platform half of the split for no reason."""
    u = (url or '').strip()
    if not u.lower().startswith(('http://', 'https://')):
        return False
    looks_private = _re_btn.search(r'private|staging|internal', u, _re_btn.I) is not None
    if not looks_private:
        return True
    return 'X-Amz-Signature' in u or 'X-Amz-Credential' in u or 'Signature=' in u


_STILL_SIGNED_JS = r"""
    const STILL_SIGNED = (u) => {
        if (!u) return false;
        const m = /[?&]X-Amz-Date=(\d{8}T\d{6}Z)/.exec(u);
        const e = /[?&]X-Amz-Expires=(\d+)/.exec(u);
        if (!m || !e) return true;              // not a signed link — nothing to judge
        const d = m[1];
        const signed = Date.UTC(+d.slice(0,4), +d.slice(4,6) - 1, +d.slice(6,8),
                                +d.slice(9,11), +d.slice(11,13), +d.slice(13,15));
        // A margin, because the pick is pasted and submitted some seconds later and the
        // site fetches it later still: a link with two minutes left is not worth having.
        return (signed + (+e[1]) * 1000) - Date.now() > 120000;
    };
"""


# ONE BODY, TWO LIBRARIES. These were two ~50-line copies that differed in three places: the
# endpoint, the key the row's metadata hides under, and the last line of the predicate. Every
# other rule — our own files, recently picked, duration, extension, 4000px, a live signature —
# was written out twice, and each copy was the place a rule could be fixed in one and not the
# other. That is not hypothetical here: the recently-picked rule compared against a list the
# OTHER route wrote in a different shape, so neither could see the other's picks, and the owner
# watched the same picture come back seven times in one page of history.
_RANDOM_LIBRARY_ROW_JS = """async (args) => {""" + _STILL_SIGNED_JS + """
    const {mt, rules, pool, rec, endpoint, metaKey, finishedOnly} = args;
    const [minSec, maxSec, exts] = rules || [null, null, null];
    const one = await fetch(endpoint + '?page=1&record_limit=1', {credentials: 'same-origin'});
    if (!one.ok) return null;
    const total = parseInt(((await one.json()).meta || {}).total_record_count) || 0;
    if (!total) return null;
    const LIMIT = 24;
    const pages = Math.max(1, Math.ceil(total / LIMIT));
    // THE SAME KEY the Python side stores — see the_key_for_a_pick().
    const keyOf = s => String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase()
        .replace(/^(?:select|choose|use|view)\\b[\\s:-]*/, '').split('?')[0]
        .replace(/^.*\\//, '').slice(0, 50).trim();
    const skip = new Set((rec || []).map(keyOf));
    for (let tries = 0; tries < 6; tries++) {
        const pg = 1 + Math.floor(Math.random() * pages);
        const r = await fetch(endpoint + '?page=' + pg + '&record_limit=' + LIMIT,
                              {credentials: 'same-origin'});
        if (!r.ok) continue;
        const rows = ((await r.json()).data || []).filter(row => {
            const a = row.attributes || {};
            const m = a[metaKey] || {};
            const u = (row.meta || {}).download_url;
            // NEVER ONE OF OUR OWN FILES: 24% of the uploads library is copies of the local
            // pool from past runs — picking one defeats the pick's purpose. poolNames are
            // STEMS (see local_pool_stems), because the site hands our uploads back renamed.
            const nm = String(m.file_name || a.name || '').toLowerCase();
            const stem = nm.replace(/\\.[a-z0-9]+$/, '');
            if (pool && pool.some(p => stem === p ||
                    (stem.startsWith(p) && !/[a-z0-9]/.test(stem[p.length] || ' ')))) return false;
            // ...nor anything picked in the last few hundred picks, this run or prior.
            if (skip.size && skip.has(keyOf(nm))) return false;
            // DURATION-GUARDED like every local file (Minimax's 15s audio limit). KNOWN-BAD
            // rejects; UNKNOWN passes — a row with no duration metadata must not be filtered
            // out, or one model's min-duration rule silently empties the whole library and
            // everything falls back local.
            if (maxSec && (m.duration || 0) > maxSec) return false;
            if (minSec && m.duration && m.duration < minSec) return false;
            if (exts && exts.length) {
                const e = String(m.file_extension ||
                                 (m.file_name || '').split('.').pop() || '').toLowerCase();
                if (e && e.length < 6 && !exts.includes(e)) return false;
            }
            // SIZE-GUARDED: the pool's files are pre-sized to pass every model, a random
            // library file is not — Pixverse v5 failed a passing streak on "no more than
            // 4000x4000" from a URL-mode pick (2026-08-22). The strictest site limit seen is
            // 4000; oversized picks stay in the library for the models that take them via
            // the dialog's crop.
            if (mt === 'image' && ((m.width || 0) > 3999 || (m.height || 0) > 3999)) return false;
            // AND THE SIGNATURE MUST NOT HAVE EXPIRED — see STILL_SIGNED.
            if (!STILL_SIGNED(u)) return false;
            if (!u || !/^https:/i.test(u)) return false;
            // THE ONE REAL DIFFERENCE. A generation is typed by its content_type and must have
            // finished; an uploaded file carries its kind in either of two fields.
            const ct = (m.content_type || '').toLowerCase();
            if (finishedOnly) return !a.failureMessage && ct.startsWith(mt + '/');
            return (ct + ' ' + (a.fileType || '')).toLowerCase().includes(mt);
        });
        if (rows.length) {
            const row = rows[Math.floor(Math.random() * rows.length)];
            return {url: row.meta.download_url,
                    name: (row.attributes || {})[metaKey] &&
                          (row.attributes || {})[metaKey].file_name || row.id};
        }
    }
    return null;
}"""


async def _a_random_row_from(page, endpoint, meta_key, media_type, finished_only):
    """One random row out of a whole account library, or None. Never raises."""
    try:
        return await page.evaluate(_RANDOM_LIBRARY_ROW_JS, {
            "mt": media_type, "rules": the_rules_a_pick_must_satisfy(media_type),
            "pool": sorted(local_pool_stems()), "rec": _recent_picks(),
            "endpoint": endpoint, "metaKey": meta_key, "finishedOnly": finished_only})
    except Exception:
        return None


async def _random_account_file_url(page, media_type='image'):
    """A random file URL from the account's uploaded-files storage — uniformly random
    over the WHOLE library, not the newest page.

    THE LIBRARY IS 24,164 FILES and the picker dialog mounts about twenty of them; the
    owner watched a run and every pick was a latest-upload ("you arent scrolling down
    randomly and far enough"). Scroll depth is the wrong tool against a lazy list —
    the site's own API takes a page number, so a random offset over the REAL total is
    both cheaper and actually uniform. Type-filtered client-side with a handful of
    retries (the API has no documented type filter)."""
    return await _a_random_row_from(page, '/api/account/files', 'metadata', media_type, False)


async def _random_generated_asset_url(page, media_type='image'):
    """A random GENERATED asset's URL — uniformly random over all ~15,855 generations.
    This is where the visible variety the owner asked for lives: Uploaded Files is our
    own pool re-shown by the site, so only Generated Media picks look different on the
    queue cards. Filtered to finished generations of the right media type."""
    return await _a_random_row_from(page, '/api/account/generations', 'fileMetadata',
                                    media_type, True)


async def _as_deliverable_url(page, url):
    """The picked URL in the form THIS model's URL field accepts.

    Kling v3 [Pro] Turbo rejected an R2 link that FLUX, Gemini and Hunyuan accepted
    the same hour ("valid HTTPS URL or a Data URI") — so when a model has taught us
    that (model_url_field_wants_data_uri), the pick's BYTES are fetched through the
    page's own session and delivered inline as base64. The pick stays platform-
    sourced either way; only the envelope changes. Returns None when the file is too
    big to inline (~4MB of bytes, ~5.5MB of text) — the caller then falls back to the
    dialog picker, not to local."""
    if not model_url_field_wants_data_uri(RUN.model_name):
        return url
    try:
        uri = await page.evaluate("""async (u) => {
            const r = await fetch(u, {credentials: 'same-origin'});
            if (!r.ok) return null;
            const b = await r.blob();
            if (b.size > 4 * 1024 * 1024) return null;
            return await new Promise(res => {
                const fr = new FileReader();
                fr.onload = () => res(fr.result);
                fr.onerror = () => res(null);
                fr.readAsDataURL(b);
            });
        }""", url)
        if uri and str(uri).startswith('data:'):
            print("    URL-mode pick converted to a Data URI"
                  " (this model rejected plain links before)")
            return uri
        return None
    except Exception:
        return None


# Every asset already delivered through URL mode this RUN (names/ids) — a fresh
# engine process per run, so no reset needed. The library is heavily seeded with
# this automation's own past outputs (months of pool-only generation), so even a
# fair uniform draw repeats LOOK-ALIKES; the least we owe the owner is never
# repeating the SAME file twice in one run ("statistically there should be no
# reason this picture is being used this much").
_URL_PICKED_THIS_RUN = set()


# NO TWO PICKS FROM THE SAME BATCH IN ONE RUN. The generated library holds huge
# same-prompt batches (hundreds of near-identical frames from one overnight prompt), and
# a uniformly random pick hits a big batch proportionally often — four models in one run
# wore the same golden portrait ("these images should not all be using images that are
# all from the same batch", 2026-08-24, with the four circled). A generated file's name
# embeds its prompt, so the batch is identifiable: the prompt-stem. One pick per stem
# per run, across BOTH pick routes.
_PICK_STEMS_THIS_RUN = set()


def _pick_stem(name_or_label):
    """The prompt-stem of a generated file's name or a picker card's label, or None."""
    try:
        t = str(name_or_label or '').lower().strip()
        t = _re_btn.sub(r'^select\s+', '', t)
        t = _re_btn.sub(r'^otoy_studio_(image|video|audio)_', '', t)
        t = _re_btn.sub(r'_?\d{4}-\d{2}-\d{2}t[\d\-:]*.*$', '', t)   # trailing timestamp + ext
        t = _re_btn.sub(r'\.[a-z0-9]{2,4}$', '', t)
        t = _re_btn.sub(r'[_\-]+', ' ', t).strip()
        t = _re_btn.sub(r'\s+', ' ', t)[:32].strip()
        return t if len(t) >= 12 else None
    except Exception:
        return None


def note_pick_stem(name_or_label):
    s = _pick_stem(name_or_label)
    if s:
        _PICK_STEMS_THIS_RUN.add(s)


async def _the_file_is_really_there(page, url):
    """Can this URL actually be fetched right now? True when it can, or when we cannot tell.

    A presigned link inside its window can still point at a deleted object, and the site
    reports that as "URL returned 404: Not Found" — a failure that reads as ours, because it
    is. One ranged GET of the first bytes answers it, made from the page's own session so
    cookies and CORS behave exactly as they do for every other request this app makes.

    UNKNOWN PASSES, deliberately. A probe that times out, or that a network hiccup refuses,
    must not empty the library — the cost of a wrong reject is a lost pick every time, while
    the cost of a wrong accept is one honest failure the site will name.
    """
    try:
        resp = await page.request.get(url, timeout=8000,
                                      headers={"Range": "bytes=0-2047"})
        # THE VERDICT IS DECIDED BEFORE THE BOOKKEEPING, and the order is the whole point.
        # Reading the headers first put an attribute access in front of the status check, and
        # this function answers UNKNOWN-PASSES to any exception — so anything that upset the
        # header read turned a genuine 404 into a healthy link. The suite caught it with a
        # response object that carries a status and nothing else, which is exactly the shape a
        # sparse or partial response has.
        alive = resp.status in (200, 206)
        remember_content_type(url, getattr(resp, 'headers', None))   # the pool acts on it
        return alive
    except Exception:
        return True


_URL_PROBE_VERDICTS = {}


async def a_hosted_url_that_works(page, media_type, tries=4):
    """A URL from the hosted pool that ANSWERS, or None if none of the draws did.

    The pools now lead with the site's own published examples — 439 of them, harvested from
    the schemas — and a list that big, drawn from third parties over years, has dead entries
    in it: the pool suite probes every one and found 39 gone on 2026-08-26. That is not a
    reason to go back to four hand-picked links; it is a reason to check before pasting,
    which is the same rule the platform picks already follow.

    Verdicts are cached for the life of the process, so a pool URL costs at most one small
    ranged request however many models use it. Unknown counts as working, exactly as in
    _the_file_is_really_there: a flaky probe must not empty the pool.
    """
    # WHAT TO TRY AND IN WHAT ORDER is the pool's own business — see the_order_to_try_urls_in
    # and a_content_type_fits, which carry the reasoning. This function decides only how hard
    # to probe and what to do with the answer.
    pool = the_order_to_try_urls_in(url_pool_for(media_type), media_type, RUN.model_name)
    if not pool:
        return None
    answered = None
    for url in pool[:max(1, tries)]:
        verdict = _URL_PROBE_VERDICTS.get(url)
        if verdict is None:
            verdict = _URL_PROBE_VERDICTS[url] = await _the_file_is_really_there(page, url)
        if not verdict:
            continue
        if a_content_type_fits(the_content_type_seen(url), media_type):
            return url
        answered = answered or url    # usable; let a properly-typed one win first
    return answered


async def _random_platform_url(page, media_type='image'):
    """One random platform-sourced asset URL, honouring the tab weights: Generated
    Media favoured 7:3 over Uploaded Files (the owner's variety ask, 2026-08-22),
    with each half falling through to the other when its library has nothing of
    this type."""
    prefer_generated = random.choices([True, False], weights=_PLATFORM_SOURCE_WEIGHTS)[0]
    first = _random_generated_asset_url if prefer_generated else _random_account_file_url
    second = _random_account_file_url if prefer_generated else _random_generated_asset_url
    got = None
    for _try in range(4):
        if _cancel_stop_requested():
            return None       # a stopping run draws no more picks
        got = await first(page, media_type) or await second(page, media_type)
        if not got:
            break
        _key = (got or {}).get('name') if isinstance(got, dict) else got
        if _key in _URL_PICKED_THIS_RUN:
            continue    # already used this run — redraw
        # SAME BATCH, DIFFERENT FILE — still a repeat to the eye. One pick per
        # prompt-stem per run (see _PICK_STEMS_THIS_RUN).
        _stem = _pick_stem(_key)
        if _stem and _stem in _PICK_STEMS_THIS_RUN:
            continue
        # AND NEVER THE RETIRED IMAGES BY CONTENT, whatever the copy is named —
        # the name-stripped library copies are invisible to every other screen.
        if media_type == 'image' and isinstance(got, dict) and got.get('url'):
            try:
                if await page.evaluate(_PICK_LOOKS_RETIRED_JS,
                                       {"url": got['url'],
                                        "hashes": _retired_image_hashes()}):
                    print(f"    URL pick rejected: '{str(_key)[:48]}' is a retired pool "
                          "image by CONTENT (a name-stripped library copy) — redrawing")
                    continue
            except Exception:
                pass
        # AND IS THE FILE STILL THERE? A signature can be well within its window and the
        # object behind it gone — the site answers "URL returned 404: Not Found" to that,
        # which is exactly what Pixverse v5 (Effects) got on 2026-08-26 with the freshness
        # gate already in force. The date check cannot see a deletion; only asking can.
        # One ranged request, on the page's own session, of the first 64KB — the same probe
        # the results reader has used against these links for months.
        if isinstance(got, dict) and got.get('url'):
            if not await _the_file_is_really_there(page, got['url']):
                print(f"    URL pick rejected: '{str(got.get('name'))[:48]}' is signed but "
                      f"the file behind it is gone — redrawing")
                got = None
                continue
        break
    if isinstance(got, dict) and got.get('name'):
        _URL_PICKED_THIS_RUN.add(got['name'])
        _remember_pick(got['name'])   # and across runs, so tomorrow avoids it too
        note_pick_stem(got['name'])
    return got


async def _fill_slot_from_platform_via_url(page, idx, media_type='image'):
    """The PLATFORM half for a slot whose widget has no Browse button of its own.

    The owner's rule is 25/75 with local as a FALLBACK, not 25/75-where-convenient —
    so a slot the picker dialog cannot be aimed at still gets its platform pick,
    delivered through the slot's own 'Use URL' toggle with a URL from the account's
    uploaded-files storage. Scoped to slot #idx's widget by the same bounded walk-up
    (and the same second-file-input stop) as _browse_button_for_slot. The URL box is
    found inside the widget's own pre-toggle rectangle, because flipping the toggle
    can unmount the file input that anchored the walk. Returns True only when the
    box's value is CONFIRMED set."""
    got = await _random_platform_url(page, media_type)
    if not got:
        return False
    url = got['url'] if isinstance(got, dict) else got
    url = await _as_deliverable_url(page, url)
    if not url:
        return False
    picked_name = (got.get('name') or '')[:60] if isinstance(got, dict) else ''
    try:
        sw = await page.evaluate(with_slot_stop(r"""(idx) => {
            const inputs = Array.from(document.querySelectorAll('input[type=file]'));
            // THE INDEX SHIFTS UNDER US: converting slot #0 to URL mode REMOVES its
            // file input from the page, so by slot #1's turn the list is one shorter
            // and inputs[1] is nothing — which made every platform-rolled model's
            // SECOND image fall local ("seems like the second image is always a
            // locally chosen image" — the owner, watching live, 2026-08-22). The
            // still-listed inputs are exactly the UNCONVERTED, unfilled slots, so
            // when the numbered slot is gone, the last remaining input IS the one
            // still waiting.
            const inp = inputs[idx] || (inputs.length ? inputs[inputs.length - 1] : null);
            if (!inp) {
                // Every file input is converted or filled. If exactly ONE Use-URL
                // toggle is still switched off, it can only belong to the slot this
                // call is about — take it, unless its text names another media type.
                const off = [];
                for (const t of document.querySelectorAll('[role="switch"],input[type="checkbox"]')) {
                    if (!VISIBLE(t)) continue;
                    if (t.getAttribute('aria-checked') === 'true' || t.checked === true) continue;
                    let p2 = t.parentElement, txt2 = '';
                    for (let i = 0; i < 6 && p2; i++) {
                        txt2 = (p2.textContent || '').toLowerCase();
                        if (/use\s+url/.test(txt2)) break;
                        p2 = p2.parentElement;
                    }
                    if (/use\s+url/.test(txt2)) off.push([t, txt2]);
                }
                if (off.length === 1
                        && !/(video|clip|footage|audio|sound|voice|speech)/.test(off[0][1])) {
                    const el = off[0][0];
                    const r = el.getBoundingClientRect();
                    const w = el.closest('div').getBoundingClientRect();
                    return {x: Math.round(r.x + r.width / 2),
                            y: Math.round(r.y + r.height / 2), alreadyOn: false,
                            box: {t: 0, b: innerHeight, l: 0, r: innerWidth}};
                }
                return null;
            }
            let p = inp.parentElement;
            for (let k = 0; k < 8 && p; k++) {
                if (Array.from(p.querySelectorAll('input[type=file]'))
                        .some(o => o !== inp)) return null;
                if (/use\s+url/i.test(p.textContent || '')) {
                    const cands = Array.from(
                        p.querySelectorAll('[role="switch"],input[type="checkbox"]'))
                        .filter(el => VISIBLE(el));
                    if (cands.length) {
                        const el = cands[0];
                        const on = el.getAttribute('aria-checked') === 'true'
                                   || el.checked === true;
                        const r = el.getBoundingClientRect();
                        const w = p.getBoundingClientRect();
                        return {x: Math.round(r.x + r.width / 2),
                                y: Math.round(r.y + r.height / 2), alreadyOn: on,
                                box: {t: w.top - 8, b: w.bottom + 8,
                                      l: w.left - 8, r: w.right + 8}};
                    }
                }
                p = p.parentElement;
            }
            return null;
        }"""), idx)
        if not sw:
            return False
        if not sw.get('alreadyOn'):
            # Real mouse click — this React app swallows synthetic .click()s.
            await page.mouse.click(sw['x'], sw['y'])
            await page.wait_for_timeout(400)
        set_val = await page.evaluate(with_slot_stop(r"""(args) => {
            const {box, url} = args;
            const cands = Array.from(document.querySelectorAll(
                'input[type="text"],input[type="url"],input:not([type]),textarea'
            )).filter(el => {
                if (!VISIBLE(el)) return false;
                if (/prompt/i.test(el.placeholder || '')) return false;
                if (!/^https?:/i.test((el.placeholder || '').trim())) return false;
                // A LoRA path box is inside a rectangle like any other box — see the two
                // sweeps above. Being scoped to one slot's bounds narrows the risk; it does
                // not remove it, and the rule costs nothing to ask.
                if (HOLDS_WEIGHTS(el)) return false;
                const r = el.getBoundingClientRect();
                return r.top >= box.t && r.bottom <= box.b
                    && r.left >= box.l && r.right <= box.r;
            });
            const target = cands[0];
            if (!target) return null;
""" + REACT_SET_VALUE_JS + r"""
        }"""), {"box": sw['box'], "url": url})
        ok = set_val == url
        if ok and picked_name:
            print(f"    URL-mode pick: '{picked_name}'")
        return ok
    except Exception as e:
        print(f"  image slot: URL-mode platform fill failed ({str(e)[:60]})")
        return False


async def _browse_button_for_slot(page, idx):
    """Center of the site-picker Browse button that lives INSIDE slot #idx's own widget.

    This is what lets a MULTI-image form take a platform pick for one of its slots: the
    picker dialog attaches its pick to the Browse button that opened it, so aiming at a
    slot means clicking the Browse button inside that slot's widget and no other. Bounded
    walk-up from the slot's own file input; the walk STOPS the moment an ancestor contains
    a second file input — that container spans more than one slot, and a Browse found
    there could belong to a sibling (the sibling-bleed lesson, learned at cost).

    Returns {'x','y'} or None when this slot's widget offers no Browse of its own — then
    the slot stays local, measured rather than assumed: LTX 2.3's optional end-frame
    widget genuinely has no Browse button (probed live 2026-08-22)."""
    try:
        return await page.evaluate(with_slot_stop(r"""(idx) => {
            const inputs = Array.from(document.querySelectorAll('input[type=file]'));
            // Same index-shift clamp as the URL filler: a converted slot's input is
            // gone from the page, so the numbered lookup must fall back to the last
            // remaining (still unfilled) input rather than to nothing.
            const inp = inputs[idx] || (inputs.length ? inputs[inputs.length - 1] : null);
            if (!inp) return null;
            let p = inp.parentElement;
            for (let k = 0; k < 8 && p; k++) {
                if (Array.from(p.querySelectorAll('input[type=file]'))
                        .some(o => o !== inp)) return null;
                // "browser" is stripped before matching: a <video> fallback string
                // ("Your browser does not support...") matched /browse/i and sent a
                // probe clicking the style selector.
                const btn = Array.from(p.querySelectorAll('button')).find(b =>
                    VISIBLE(b) &&
                    /browse/i.test((b.textContent || '').replace(/browser/ig, '')));
                if (btn) {
                    // BELOW THE FOLD IS A MISSED CLICK: coordinates outside the viewport
                    // aim the mouse at nothing (Gemini's slot #1 Browse, 2026-08-22 —
                    // "the site's picker would not open"). Scroll first, measure after.
                    btn.scrollIntoView({block: 'center', behavior: 'instant'});
                    const r = btn.getBoundingClientRect();
                    return {x: Math.round(r.x + r.width / 2),
                            y: Math.round(r.y + r.height / 2)};
                }
                p = p.parentElement;
            }
            return null;
        }"""), idx)
    except Exception:
        return None


@_records_a_failed_upload("an image")
async def fill_image_slot_with_the_split(page, idx, image_slots_on_form=1):
    """THE door for filling an image slot — the 25/75 rule lives here and only here.

    THE RULE: a GENERAL model's image input comes from the site's own picker (Uploaded Files /
    Generated Media) 75% of the time and from media_upload/images 25%. Models routed to a
    SPECIFIC pool (face, body, garment, product, sketch — or a need learned from a rejection)
    stay 100% local, as do models that have rejected a platform format before. That has been
    the stated rule since July; what happened to it is the lesson this function exists to hold:
    the odds sat in upload_image_from_platform, which only a handful of hand-written profiles
    call — the DEFAULT slot filler picked a local file directly, no roll, so the split simply
    did not apply to the path most models take, while the blueprint described it as universal.
    Found by the owner from the queue thumbnails, twice.

    THE MULTI-SLOT AIM, measured not cautious: the picker attaches its pick to the slot that
    owns the Browse button it opened. On a one-image form the by-type open is already aimed.
    On a form with SEVERAL image slots this used to refuse outright — and that refusal, not
    the odds, is what kept most of a 2026-08-22 I2V queue 100% local: nearly every modern
    I2V form carries an optional end-frame slot, so `image_slots_on_form` was 2 and the roll
    never happened. Now the slot's OWN widget is asked for its Browse button
    (_browse_button_for_slot) and the picker is opened from exactly there; a slot whose
    widget has no Browse of its own stays local, which is still measured per-slot rather
    than assumed per-form. `image_slots_on_form` is the caller's count.

    Returns True when the slot ended up filled, by either half.
    """
    pool = _image_pool_for_model(RUN.model_name)
    general = (pool == _LOCAL_IMAGES) and not _model_forces_local(RUN.model_name)
    # BOTH outcomes of the roll say so. The local outcome used to print nothing, so a
    # 6-model run showing 2 platform picks could not be told apart from 4 silent gates —
    # the owner counted the thumbnails and rightly refused to accept "probably fair"
    # (2026-08-22: "That is NOT 25%"). One line makes the split auditable per run.
    rolled_platform = general and the_models_media_roll() == 'platform'
    if general and not rolled_platform:
        print("  image slot: the roll says LOCAL (25%) — media_upload pool")
    if rolled_platform:
        # THE DELIVERY SPLIT — the owner's option 3 (2026-08-23), chosen by them after
        # the URL-only switch was made without asking and rightly called out: "a regular
        # customer would click on the website file they wanted." So the pick is DELIVERED
        # the way customers deliver it, most of the time: the picker window, clicked like
        # a human (randomised as deep as the lazy grid genuinely mounts). A minority goes
        # through the form's own Use-URL switch — a real power-user path that reaches the
        # whole 24k library and keeps that pipe exercised too. Whichever way is drawn
        # first, the other is its fallback; local remains the last resort, loudly.
        prefer_dialog = random.choices([True, False], weights=_PLATFORM_DELIVERY_WEIGHTS)[0]
        aim = None if image_slots_on_form == 1 else await _browse_button_for_slot(page, idx)
        can_dialog = (image_slots_on_form == 1 or bool(aim))
        order = (['dialog', 'url'] if (prefer_dialog and can_dialog)
                 else ['url', 'dialog'] if can_dialog else ['url'])
        for _how in order:
            if _how == 'dialog':
                print("  image slot: the roll says PLATFORM (75%) — clicking a file in the"
                      " site's own picker window (the customer path)"
                      + (f", aimed at slot #{idx}'s own Browse button" if aim else ""))
                try:
                    if await _pick_image_from_platform(page, aim=aim):
                        if await _the_slot_actually_took_it(page, idx):
                            record_slot_upload(idx, 'image')
                            return True
                        print(f"  image slot: the picker window SAID it delivered, but slot"
                              f" #{idx} is still empty — not counting it, trying the next route")
                except Exception as e:
                    print(f"  image slot: picker window failed ({str(e)[:60]})")
            else:
                if await _fill_slot_from_platform_via_url(page, idx):
                    print("  image slot: the roll says PLATFORM (75%) — picked from the"
                          f" site's whole library via slot #{idx}'s URL mode")
                    record_slot_upload(idx, 'image')
                    note_landing('image', 'platform', 'url-mode')
                    return True
        print("  image slot: rolled platform but neither the picker window nor URL mode"
              " delivered — local fallback for this slot (this line is a leak report)")
    local = _pick_local_media(pool, _IMG_EXTS, media_type='image')
    if not local and pool != _LOCAL_IMAGES:
        local = _pick_local_media(_LOCAL_IMAGES, _IMG_EXTS, media_type='image')
    if not local:
        return False
    ok = await _upload_image_smart(page, idx, local)
    if ok:
        record_slot_upload(idx, 'image')
        note_landing('image', 'local' if general else 'curated',
                     '25% roll' if general else 'pool routing')
    return ok


# Does the open picker's ACTIVE tab actually show files yet? Shared by both tab loops
# (the main image picker and the multi-slot Nth-Browse path) so they answer it the same
# way; polled via _settle_until rather than glanced at once — see the comment at its use.
_TAB_HAS_CONTENT_JS = with_slot_stop("""() => {
    // Locate the actual file-browser panel — avoid false positives from
    // page-level thumbnails in the header/nav when falling back to document.body.
""" + _FIND_THE_PANEL_JS + """
    if (!VISIBLE(panel)) return false;
    // The platform already filters the panel to the correct media type,
    // so any visible media element or file-extension button counts.
    if (panel.querySelectorAll('img, video, audio').length > 0) return true;
    return Array.from(panel.querySelectorAll('button')).some(b =>
        VISIBLE(b) &&
        /\\.(png|jpg|jpeg|webp|gif|mp4|mov|webm|avi|mp3|wav|flac|m4a|ogg)\\b/i.test(b.textContent));
}""")


async def _empty_picker_last_resorts(page):
    """The picker showed nothing (or never opened): platform-by-URL first, local last.

    ONE shared door for the two picker paths that used to hold identical fall-straight-
    to-local blocks — one of the two fallbacks behind "still seeing 9 or 10 local images
    ... we need to fix why it keeps falling back" (2026-08-24). A platform pick delivered
    through the form's own Use-URL switch needs no dialog at all, so an empty dialog is
    no reason to abandon the platform intent. Local stays the last resort, and loud."""
    _got = await _random_platform_url(page, 'image')
    _u = _got['url'] if isinstance(_got, dict) else _got
    _u = await _as_deliverable_url(page, _u) if _u else None
    if _u and await _fill_any_media_url_field(page, 'image', _u):
        if isinstance(_got, dict) and _got.get('name'):
            print(f"    URL-mode pick: '{str(_got['name'])[:60]}'")
        print("  upload_image: picker had nothing → platform pick delivered by URL ✓")
        note_landing('image', 'platform', 'url after empty picker')
        record_slot_upload(0, 'image')
        return True
    # Nothing type-appropriate was visible in the library window (e.g.
    # only audio/video cards, or images that hadn't lazy-loaded) — never
    # leave the required image slot empty (that's what disables Create).
    # Fall back to a type-safe LOCAL image so the slot always fills.
    local_fb = _pick_local_media(_LOCAL_IMAGES, _IMG_EXTS, media_type='image')
    if local_fb and await _upload_local_file(page, local_fb, 'image'):
        print("  upload_image: no image in picker → local fallback OK ✓")
        note_landing('image', 'local', 'picker empty — fallback')
        return True
    return False


async def _pick_image_from_platform(page, _tried_local=False, aim=None):
    """The site's own picker — Uploaded Files / Generated Media — for THE image slot.

    EXTRACTED VERBATIM from upload_image_from_platform so two paths can share it: that function
    holds the odds and a handful of hand-written profiles still call it, but the DEFAULT slot
    filler — the path most models take — picked a local file directly with no roll, so a
    seventeen-model run's image inputs were 100% media_upload/images. Reported twice; the second
    time with the folder and the queue side by side: "there is no mistake that you are getting
    100% of your uploaded image files from media_upload/images". The default path's odds now
    live in fill_image_slot_with_the_split, and this is its platform half.

    Keeps its own internal local fallbacks on purpose — a required slot must never be left
    empty just because the picker had nothing in it. Every fallback says so on the log line.
    """
    try:
        if aim is not None:
            # AIMED OPEN, for one slot among several: click the Browse button inside the
            # target slot's own widget (found by _browse_button_for_slot) — the dialog
            # that opens belongs to that slot, so the pick lands where it was aimed.
            await page.mouse.click(aim['x'], aim['y'])
            _dialog_open_js = with_slot_stop(
                "() => VISIBLE(document.querySelector('[role=\"dialog\"]'))")
            if not await _settle_until(page, lambda: page.evaluate(_dialog_open_js),
                                       2500, step_ms=100):
                return await _local_file_because_the_picker_will_not_open(
                    page, 'image', already_tried=_tried_local)
        elif not await _open_file_browser(page, media_type='image'):
            return await _local_file_because_the_picker_will_not_open(
                page, 'image', already_tried=_tried_local)

        # FIX: was a strict 50/50 split. Usage-history analysis (319 failed
        # generations) showed a real cluster of "couldn't access/download
        # the file from the provided URL" errors specifically tied to
        # Generated Media picks — past generations whose underlying asset
        # can go stale/expire. Uploaded Files are things actually sitting in
        # the account's own storage and don't have that failure mode, so
        # they're weighted 3:1 over Generated Media rather than dropped
        # entirely (still exercises both paths across a full run).
        primary   = random.choices(["Generated Media", "Uploaded Files"], weights=_PLATFORM_SOURCE_WEIGHTS)[0]
        secondary = "Uploaded Files" if primary == "Generated Media" else "Generated Media"
        tabs = [primary, secondary]

        for tab in tabs:
            await _try_tab(page, tab)
            # WAIT for the tab's grid, don't glance at it. This check used to run the
            # instant the tab was clicked: a still-loading Generated Media tab (no
            # spinner yet, no cards yet) read as "no content" and the flow fell
            # through to Uploaded Files — which is how the tab weighted 70% Generated
            # kept picking from the tab full of our own old uploads (2026-08-23, the
            # owner: "if you were using generated media for the majority of it ...
            # you wouldn't be running into these problems"). The primary tab gets a
            # real chance to load; the fallback tab a shorter one.
            has_content = await _settle_until(
                page, lambda: page.evaluate(_TAB_HAS_CONTENT_JS),
                3500 if tab == tabs[0] else 1500, step_ms=150)
            if has_content:
                break

        await page.wait_for_timeout(300)

        clicked = await _click_random_item(page, media_type='image')
        if not clicked:
            # ONE TAB-BOUNCE BEFORE GIVING UP. The grid is lazy-loaded and, in the run's
            # own browser, has been seen to stay empty through the cold-open wait while
            # the same dialog showed items instantly in a hands-on probe (2026-08-22).
            # Clicking away to the other tab and back REMOUNTS the grid and refires its
            # fetch — the same remount trick the model selector's page-bounce retry uses.
            try:
                await _try_tab(page, tabs[1])
                await page.wait_for_timeout(400)
                await _try_tab(page, tabs[0])
                await page.wait_for_timeout(700)
                clicked = await _click_random_item(page, media_type='image')
                if clicked:
                    print("  upload_image: picker items appeared after a tab bounce")
            except Exception:
                pass
        if not clicked:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(300)
            return await _empty_picker_last_resorts(page)

        await page.wait_for_timeout(400)

        # Dismiss "View Uploaded File" preview modal if it opened.
        # Clicking a file item sometimes opens a full-screen preview instead of
        # selecting it. The preview must be closed before "Use selected file" is
        # reachable in the browser panel behind it.
        # check_edit=False: Edit modal can't appear yet (before Use selected file).
        await _dismiss_file_preview_modal(page, check_edit=False)

        # If a video fullscreen accidentally opened, close it
        fullscreen = await page.evaluate("""() => {
            return !!document.querySelector('video') && !document.querySelector('[role="dialog"]');
        }""")
        if fullscreen:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(300)

        # Some fields need explicit confirmation via "Use selected file"
        try:
            use_btn = page.get_by_text("Use selected file").first
            await _require_button(use_btn, 2000)
            await use_btn.click(timeout=3000)
            await page.wait_for_timeout(500)
        except Exception:
            try:
                use_btn2 = page.get_by_role("button", name="Use selected file")
                await _require_button(use_btn2, 1000)
                await use_btn2.click(timeout=2000)
                await page.wait_for_timeout(500)
            except Exception:
                pass

        # 'Edit Uploaded File' crop dialog opens AFTER 'Use selected file' is clicked.
        # Must click OK to actually attach the file — clicking Cancel discards it.
        await _dismiss_file_preview_modal(page)

        # ── Universal post-upload verification ──────────────────────────────
        # If the slot wasn't filled, try local fallback so any model with an
        # image slot gets something — regardless of what the model is.
        # Checked TWICE (see select_video_from_platform's identical fix,
        # 2026-07-10): a single immediate check can catch a TRANSIENT state
        # while the site is still processing the selection, which can still
        # revert to empty — a second check after a longer settle confirms
        # the fill actually stuck.
        _upload_confirmed_js = with_slot_stop("""() => {
            const vis = el => el && VISIBLE(el);
            const browseGone = !Array.from(document.querySelectorAll('button'))
                .some(b => vis(b) && b.textContent.trim() === 'Browse Uploaded Files');
            const SKIP = 'nav,header,[class*="navbar"],[role="dialog"],[role="combobox"]';
            const hasThumb = ['img','video'].flatMap(s =>
                Array.from(document.querySelectorAll(s))).some(el => {
                if (!vis(el) || el.closest(SKIP)) return false;
                const r = el.getBoundingClientRect();
                return r.width >= 24 && r.height >= 24;
            });
            return browseGone || hasThumb;
        }""")
        # Ask rather than sleep — see _settle_until. Same ceiling, stops on the first yes.
        upload_confirmed = await _settle_until(
            page, lambda: page.evaluate(_upload_confirmed_js), 400)
        if upload_confirmed:
            # THE 1200 STAYS: this one asks "did it stay happened", and the absence of a future
            # event cannot be polled for. The site can show a thumbnail and drop it when the
            # blob settles. Shortening it would be a guess.
            await page.wait_for_timeout(1200)
            upload_confirmed = await page.evaluate(_upload_confirmed_js)
        if upload_confirmed:
            print("  upload_image: slot filled ✓")
            note_landing('image', 'platform', 'dialog pick')
            # THE RECORD, not just the census: every consumer of "did WE fill an image"
            # reads _SLOT_LOADED by type, and a platform pick through this shared path
            # never wrote it — so the leftover-picture net could distrust a slot this
            # very pass had just filled. Index 0 is a type-level marker, same as the
            # doors' usage; nothing reads the index back per-slot.
            record_slot_upload(0, 'image')
            return True

        print("  upload_image: platform picker did not fill slot (or reverted after settling) — trying local fallback")
        local_fb = _pick_local_media(_LOCAL_IMAGES, _IMG_EXTS, media_type='image')
        if local_fb and await _upload_local_file(page, local_fb, 'image'):
            print("  upload_image: local fallback OK ✓")
            return True
        print("  upload_image: all methods failed — slot remains empty")
        return False

    except Exception as e:
        print(f"  File upload error: {e}")
        # Last-ditch local fallback
        try:
            local_fb = _pick_local_media(_LOCAL_IMAGES, _IMG_EXTS, media_type='image')
            if local_fb and await _upload_local_file(page, local_fb, 'image'):
                return True
        except Exception:
            pass
        return False


# EMPTY EVERY VIDEO SLOT BEFORE FILLING ONE.
#
# A loop, because multi-slot models hold more than one and clearing returns after each. Six is
# a ceiling rather than a count — it stops as soon as there is nothing left to clear.
async def _clear_all_video_slots(page):
    # Clear all loaded video slots (loop handles multi-slot models)
    for _ in range(6):
        if not await _clear_media_slot(page, 'video'):
            break
        await page.wait_for_timeout(300)


def _wants_a_person_in_the_video():
    """Whether this model wants a clip with a person in it.

    NOT JUST SPEECH MODELS. Motion, pose and animate-named ones want one too, and that was a
    real gap rather than a theoretical one: profiles that call the picker directly (Wan Vace
    14B (Pose), Wan Motion) never went through the slot-filler's own body-aware routing, so a
    name carrying "(Pose)" got no person-video preference at all. The speech pool doubles as
    the person pool for exactly this reason, so asking both questions here makes this agree
    with the routing that already existed instead of inventing a second rule beside it.
    """
    return (_model_needs_speech_video(RUN.model_name)
            or _model_needs_body_image(RUN.model_name))


# CHOOSE ONE CLIP FROM THE GRID.
#
# Returns what it picked, or nothing when the grid holds none that fit. Two constraints decide
# it: a clip must be short enough for whatever limit the page states, and one recently used is
# skipped so a run does not submit the same video to twenty models in a row.
#
# One pass in the browser: the grid re-renders as thumbnails arrive, so a clip located in one
# round trip can be gone by the next.
async def _pick_a_video_from_the_grid(page, vid_recent, max_seconds):
    selected = await page.evaluate(with_slot_stop(f"""(recentKeys) => {{
        const maxSec = {max_seconds};
        const getDur = el => {{
            const txt = (el.getAttribute('aria-label') || '') + ' ' + (el.textContent || '');
            const m = txt.match(/\\b(\\d+(?:\\.\\d+)?)\\s*s\\b/);
            return m ? parseFloat(m[1]) : Infinity;
        }};
        const keyOf = el => el.textContent.trim().slice(0, 50);
        const skipRecent = new Set(recentKeys || []);
        // Find panel
        let panel = document.querySelector('[role="dialog"]');
        if (!VISIBLE(panel)) {{
            const close = Array.from(document.querySelectorAll('button'))
                .find(b => VISIBLE(b) && b.textContent.trim() === 'Close');
            if (close) {{
                let p = close.parentElement;
                for (let i = 0; i < 12; i++) {{
                    if (!p) break;
                    if (p.querySelectorAll('[role="tab"]').length >= 1) {{ panel = p; break; }}
                    p = p.parentElement;
                }}
            }}
        }}
        const root = VISIBLE(panel) ? panel : document.body;
        // Collect items: radio, dimension×duration buttons, then video containers
        let items = Array.from(root.querySelectorAll('[role="radio"]'))
            .filter(el => VISIBLE(el));
        if (!items.length) {{
            items = Array.from(root.querySelectorAll('button'))
                .filter(b => VISIBLE(b) &&
                    /\\d+\\s*[×x×]\\s*\\d+/.test(b.textContent) &&
                    /\\d+\\.?\\d*\\s*s\\b/i.test(b.textContent));
        }}
        if (!items.length) {{
            items = Array.from(root.querySelectorAll('video'))
                .filter(el => VISIBLE(el))
                .map(el => {{
                    let p = el;
                    for (let i = 0; i < 4; i++) {{
                        if (!p.parentElement) break;
                        p = p.parentElement;
                        if (p.tagName === 'BUTTON' || p.getAttribute('role') === 'radio') return p;
                    }}
                    p = el;
                    for (let i = 0; i < 3; i++) {{ if (p.parentElement) p = p.parentElement; }}
                    return p;
                }}).filter((el, i, a) => el && a.indexOf(el) === i);
        }}
        if (!items.length) return null;
        const fits = items.filter(el => getDur(el) <= maxSec);
        const durPool = fits.length ? fits : items;
        // Prefer items not seen recently; fall back to all if everything is recent
        const fresh = durPool.filter(el => !skipRecent.has(keyOf(el)));
        const pool  = fresh.length ? fresh : durPool;
        const chosen = pool[Math.floor(Math.random() * pool.length)];
        const r = chosen.getBoundingClientRect();
        // Return label-area coords (bottom 12%, left 35%) — JS .click() hits the
        // thumbnail zone which shows hover UI but doesn't trigger card selection.
        return {{key: keyOf(chosen), x: Math.round(r.left + r.width * 0.35), y: Math.round(r.top + r.height * 0.88)}};
    }}"""), vid_recent)
    return selected


# FIND THE TAB THAT ACTUALLY HAS VIDEOS ON IT.
#
# The picker's tabs are not the same on every model, and the one holding videos is not always
# the one that opens first. Each candidate is tried in turn and the search stops at the first
# that shows any — returning whether one was found at all, so the caller can fall back rather
# than pick from an empty grid.
async def _find_the_tab_with_videos(page):
    # Try Generated Media first (generated videos there), then Uploaded Files
    for tab in ("Generated Media", "Uploaded Files"):
        await _try_tab(page, tab)
        has_video = await page.evaluate(with_slot_stop("""() => {
            // Panel is a slide-in: find it via Close button ancestor or [role="dialog"]
""" + _FIND_THE_PANEL_JS + """
            const root = VISIBLE(panel) ? panel : document.body;
            // Has video if: <video> elements, OR dimension×duration buttons, OR duration text
            if (root.querySelectorAll('video').length > 0) return true;
            if (Array.from(root.querySelectorAll('button')).some(b =>
                VISIBLE(b) &&
                /\\d+\\s*[×x×]\\s*\\d+/.test(b.textContent) &&
                /\\d+\\.?\\d*\\s*s\\b/i.test(b.textContent))) return true;
            return /\\b\\d+\\s*s\\b/.test(root.innerText || '');
        }"""))
        if has_video:
            break
    return has_video


# THE INLINE PICKER (Style A): Image/Video tabs sitting directly on the model's own page.
#
# Returns True when a clip was chosen, False when this style could not do it — the caller then
# tries the slide-in panel instead. Two picker layouts exist on this site and which one a model
# shows is not predictable from anything about the model, so both are attempted in turn rather
# than chosen.
#
# THE PICK IS VERIFIED, NOT ASSUMED. Clicking a thumbnail and the form actually holding that
# clip are different things, and when the pick does not stick a local file is uploaded instead
# — better a clip we control than an empty required slot and a rejected generation.
async def _pick_from_the_inline_picker(page, max_seconds):
    # Click the Video tab to show only video thumbnails (exclude results panel)
    await page.evaluate(with_slot_stop("""() => {
        const rsInput = document.querySelector('input[placeholder*="Search prompts"]');
        let resultsPanel = null;
        if (rsInput) {
            let p = rsInput.parentElement;
            for (let i = 0; i < 12 && p && p !== document.body; i++) {
                const r = p.getBoundingClientRect();
                if (r.height > 400 && r.width < window.innerWidth * 0.75) { resultsPanel = p; break; }
                p = p.parentElement;
            }
        }
        const els = Array.from(document.querySelectorAll('button,[role="tab"]'))
            .filter(e => VISIBLE(e) &&
                         !(resultsPanel && resultsPanel.contains(e)) &&
                         e.textContent.trim() === 'Video');
        if (els.length) els[0].click();
    }"""))
    await page.wait_for_timeout(400)

    # Click a random video thumbnail (format: "W × H . Xs"), avoiding recent picks.
    # Exclude results panel to avoid clicking gallery resolution badges.
    inline_recent = list(_recent_platform.get('video') or [])
    chosen_key = await page.evaluate(with_slot_stop(f"""(recentKeys) => {{
        const maxSec = {max_seconds};
        // Words live in aria-labels as often as in text on this site — same lesson as
        // _PICK_MEDIA_ITEM_JS's textOf, restated here because this block is an f-string.
        const textOf = b => {{
            let t = (b.textContent || '');
            if (b.getAttribute) t += ' ' + (b.getAttribute('aria-label') || '');
            if (b.querySelectorAll) {{
                for (const d of Array.from(b.querySelectorAll('[aria-label]')).slice(0, 4))
                    t += ' ' + (d.getAttribute('aria-label') || '');
            }}
            return t;
        }};
        const getDur = b => {{
            const m = textOf(b).match(/(\\d+(?:\\.\\d+)?)\\s*s\\b/i);
            return m ? parseFloat(m[1]) : Infinity;
        }};
        const keyOf = b => textOf(b).trim().slice(0, 50);
        const skipRecent = new Set(recentKeys || []);
        const rsInput = document.querySelector('input[placeholder*="Search prompts"]');
        let resultsPanel = null;
        if (rsInput) {{
            let p = rsInput.parentElement;
            for (let i = 0; i < 12 && p && p !== document.body; i++) {{
                const r = p.getBoundingClientRect();
                if (r.height > 400 && r.width < window.innerWidth * 0.75) {{ resultsPanel = p; break; }}
                p = p.parentElement;
            }}
        }}
        const btns = Array.from(document.querySelectorAll('button'))
            .filter(b => VISIBLE(b) && !(resultsPanel && resultsPanel.contains(b)));
        // Videos show dimension × dimension . duration
        let pool = btns.filter(b =>
            /\\d+\\s*[×x×]\\s*\\d+/.test(textOf(b)) && getDur(b) < Infinity
        );
        if (!pool.length) {{
            pool = btns.filter(b => /\\d+\\s*[×x×]\\s*\\d+/.test(textOf(b)));
        }}
        if (!pool.length) return null;
        const fits = pool.filter(b => getDur(b) <= maxSec);
        const durPool = fits.length ? fits : pool;
        const fresh = durPool.filter(b => !skipRecent.has(keyOf(b)));
        const candidates = fresh.length ? fresh : durPool;
        const chosen = candidates[Math.floor(Math.random() * candidates.length)];
        const r = chosen.getBoundingClientRect();
        return {{key: keyOf(chosen), x: Math.round(r.left + r.width * 0.35), y: Math.round(r.top + r.height * 0.88)}};
    }}"""), inline_recent)

    if chosen_key:
        await page.mouse.click(chosen_key['x'], chosen_key['y'])
        _recent_platform['video'].append(chosen_key['key'])
        await page.wait_for_timeout(300)
        try:
            use_btn = page.get_by_role("button", name="Use selected file")
            await _require_button(use_btn, 1500)
            await use_btn.click(timeout=3000)
            await page.wait_for_timeout(200)
        except Exception as _e:
            # SAID, not swallowed. A failed "Use selected file" means the picked file was
            # never confirmed. The return value is deliberately unchanged — some widgets
            # have no such button and this step does not apply to them, so demanding it
            # would break those — but following _wait_blob_resolved's convention in this
            # same file, an unverified step is printed rather than hidden, so an empty
            # slot afterwards is explainable instead of mysterious.
            print(f"    ⚠️  'Use selected file' did not complete "
                  f"({type(_e).__name__}) — if this slot ends up empty, this is why.")
        # VERIFY the pick actually stuck before claiming success — the
        # inline (Style A) path used to `return True` unconditionally,
        # so a swallowed/stale-coord click left the slot empty while we
        # reported it filled. Double-check (transient states can revert)
        # and fall back to a local upload if it didn't take, mirroring
        # the Style B path below.
        _vfilled_js = with_slot_stop("""() => {
            const vis = el => el && VISIBLE(el);
            const SKIP = 'nav,header,[class*="navbar"],[role="dialog"],[role="combobox"]';
            return ['img','video'].flatMap(s => Array.from(document.querySelectorAll(s)))
                .some(el => { if (!vis(el) || el.closest(SKIP)) return false;
                    const r = el.getBoundingClientRect(); return r.width >= 24 && r.height >= 24; });
        }""")
        await page.wait_for_timeout(400)
        _ok = await page.evaluate(_vfilled_js)
        if _ok:
            await page.wait_for_timeout(1000)
            _ok = await page.evaluate(_vfilled_js)
        if _ok:
            return True
        print("  select_video (inline): pick didn't stick — trying local fallback")
        _lfb = _pick_local_media(_LOCAL_VIDEOS, _VIDEO_EXTS, media_type='video')
        if _lfb and await _upload_local_file(page, _lfb, 'video'):
            return True
        return False
    # NO PICK FROM THIS LAYOUT — the grid rendered nothing usable. Returning None rather
    # than False is the whole contract: False means "tried and failed, stop", None means
    # "this layout had nothing, try the other one". The caller relies on the difference.
    return None


async def _open_the_picker_on_the_videos_tab(page):
    """Get the site's file browser open and showing videos.

    THREE OUTCOMES, and the third is why this returns None rather than a bool:
      True   an emergency local upload already filled the slot — the caller is DONE
      False  give up; the caller returns False
      None   the picker is open on the videos tab — the caller CARRIES ON

    Collapsing that to a bool is the mistake worth naming: `if not await ...: return False`
    would treat the success-by-fallback case as a failure and throw away a slot that is
    already correctly filled.
    """
    browse_btns = page.get_by_role("button", name="Browse Uploaded Files")
    if await browse_btns.count() == 0:
        print("  No Browse Uploaded Files button and no inline picker found")
        return await _local_file_because_the_picker_will_not_open(page, 'video')

    if not await _open_file_browser(page, media_type='video'):
        print("  Could not open file browser panel")
        return await _local_file_because_the_picker_will_not_open(page, 'video')

    has_video = await _find_the_tab_with_videos(page)

    if not has_video:
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(150)
        # TYPE-SAFE fallback (fix 2026-07-21, user-reported + confirmed in the
        # run log): this video selector can be invoked for a slot that actually
        # needs an IMAGE (I2V models — Seedance v1 [Pro] [I2V], Bytedance
        # OmniHuman). Uploading a hardcoded VIDEO there put video/audio into an
        # image slot → server "Unsupported file type. Supported formats: JPG…".
        # So detect the slot's OWN accepted type and upload THAT — never a
        # wrong-type file.
        slot_type = await _detect_slot_media_type(page) or 'video'
        folder, exts = _SLOT_FOLDERS.get(slot_type, (_LOCAL_VIDEOS, _VIDEO_EXTS))
        print(f"  No video content in browser — emergency local fallback "
              f"(slot actually needs {slot_type})")
        local_fb = _pick_local_media(folder, exts, media_type=slot_type)
        if local_fb and await _upload_local_file(page, local_fb, slot_type):
            return True
        return False
    return None      # picker open, videos showing — the caller continues from here


async def _confirm_the_slot_took_the_video(page):
    """Did the slot really end up with the video — and if not, put a local one in.

    Split out because "we clicked a card" and "the slot is filled" are different claims. The
    site can accept the click, show a preview, and then revert; the double check below (settle,
    look, settle longer, look again) exists for that, and reading it next to the picker
    navigation made both harder to follow.
    """
    await page.wait_for_timeout(400)
    await _dismiss_file_preview_modal(page, check_edit=False)
    try:
        use_btn = page.get_by_role("button", name="Use selected file")
        await _require_button(use_btn, 2000)
        await use_btn.click(timeout=3000)
        await page.wait_for_timeout(500)
    except Exception:
        # Try text fallback
        try:
            use_btn2 = page.get_by_text("Use selected file").first
            await _require_button(use_btn2, 1000)
            await use_btn2.click(timeout=2000)
            await page.wait_for_timeout(500)
        except Exception:
            pass

    # 'Edit Uploaded File' dialog can open after 'Use selected file' — click OK.
    await _dismiss_file_preview_modal(page)

    # ── Verify the slot was actually filled ──────────────────────────────
    # Checked TWICE, not once: confirmed live 2026-07-10 that a single
    # check right after the click can catch a TRANSIENT state — the site
    # is still fetching/processing the selected video (generating a
    # thumbnail, reading its duration) and briefly hides the Browse
    # button while doing so, which reads as "filled" even though the
    # slot can still revert to empty if that processing doesn't finish
    # successfully. A second check after a longer settle confirms the
    # fill actually STUCK before trusting it — same class of "site
    # processing intermittently outlasts a short wait" issue already
    # documented on click_create's own poll.
    _slot_filled_js = with_slot_stop("""() => {
        const vis = el => el && VISIBLE(el);
        // Browse button gone = slot replaced with media preview
        const browseGone = !Array.from(document.querySelectorAll('button'))
            .some(b => vis(b) && b.textContent.trim() === 'Browse Uploaded Files');
        // OR a video/image thumbnail appeared outside nav/dialog
        const SKIP = 'nav,header,[class*="navbar"],[role="dialog"],[role="combobox"]';
        const hasThumb = ['img','video'].flatMap(s =>
            Array.from(document.querySelectorAll(s))).some(el => {
            if (!vis(el) || el.closest(SKIP)) return false;
            const r = el.getBoundingClientRect();
            return r.width >= 24 && r.height >= 24;
        });
        return browseGone || hasThumb;
    }""")
    await page.wait_for_timeout(400)
    slot_filled = await page.evaluate(_slot_filled_js)
    if slot_filled:
        await page.wait_for_timeout(1200)   # let any in-flight processing settle
        slot_filled = await page.evaluate(_slot_filled_js)
    if slot_filled:
        print("  select_video: slot filled ✓")
        note_landing('video', 'platform', 'dialog pick')
        record_slot_upload(0, 'video')   # type-level record, same reason as the image picker's
        return True

    print("  select_video: platform picker did not fill slot (or reverted after settling) — trying local fallback")
    local_fb = _pick_local_media(_LOCAL_VIDEOS, _VIDEO_EXTS, media_type='video')
    if local_fb and await _upload_local_file(page, local_fb, 'video'):
        print("  select_video: local fallback OK ✓")
        return True
    print("  select_video: all methods failed — slot remains empty")
    return False


@_records_a_failed_upload("a video")
async def fill_video_slot_with_the_split(page, idx, video_slots_on_form=1):
    """THE door for a video slot — the image door's mirror, found the same day.

    The image half of this disease shipped first (see fill_image_slot_with_the_split); this is
    the video half, filed in OPEN_DEFECTS §F2 that night and closed with a live run available:
    the default slot filler picked media_upload/videos directly, while select_video_from_platform
    — which holds the 25/75 roll, the speech-pool routing, the learned forced-local flag and
    every fallback — sat unused on that path. Unlike images nothing needed extracting: the odds
    function IS the door, so a single-video-slot form simply delegates to it whole.

    Multi-video-slot forms return False and keep the caller's index-targeted local path: the
    platform picker aims by TYPE and cannot hit slot #idx among several of the same type.
    """
    if video_slots_on_form != 1:
        return False
    ok = await select_video_from_platform(page, clear_existing=False)
    if ok:
        record_slot_upload(idx, 'video')
    return bool(ok)


@_records_a_failed_upload("an audio clip")
async def fill_audio_slot_with_the_split(page, idx, audio_slots_on_form=1):
    """THE door for an audio slot — same story, same day, same shape as the video one."""
    if audio_slots_on_form != 1:
        return False
    ok = await select_audio_from_platform(page, clear_existing=False)
    if ok:
        record_slot_upload(idx, 'audio')
    return bool(ok)


@_records_a_failed_upload("a video")
async def select_video_from_platform(page, prefer_speech=None, clear_existing=True):
    """Select a video for V2V models — local media_upload/videos/ first (25%),
    then platform picker (75%).  Two picker styles are handled:
      • Inline picker  — Image/Video tabs embedded directly on the model page
                         (no Browse button; training captured this on Kling V2.6)
      • Dialog picker  — Browse Uploaded Files → modal → Generated Media / Uploaded Files tabs

    prefer_speech=True (lipsync/translate/dub-family models, see
    _model_needs_speech_video) draws from _LOCAL_VIDEOS_SPEECH instead, and
    much more often (80% vs the usual 25%) — the platform picker's Generated
    Media/Uploaded Files are a lottery for whether they contain audible
    speech at all, which is exactly what these models require.

    Leaving prefer_speech=None (the default) auto-detects from the model
    currently running (RUN.model_name) — this is what every DEDICATED
    profile function gets automatically, since none of them accept/pass this
    parameter at all. profile_generic still passes it explicitly since it
    already has the model name in hand; both paths land on the same answer.

    clear_existing=False skips wiping already-loaded video slots — needed to
    fill a SECOND required video slot (e.g. Wan Vace 14B (Inpainting)'s two
    video inputs) without erasing the first one this same function just
    filled on an earlier call. Default True preserves the original
    single-slot behavior (start from a clean slate) for every other caller.
    """
    if prefer_speech is None:
        prefer_speech = _wants_a_person_in_the_video()

    if clear_existing:
        await _clear_all_video_slots(page)

    # Same universal rule as images: a model needing a PERSON video (motion/
    # body models, speech/lipsync models — by name OR learned) uses the person-
    # video pool 100% LOCAL, never the website (a random web clip has no
    # guaranteed person/speech, tripping "couldn't detect your complete upper
    # body / speech"). General-pool video models keep the 25/75 split.
    needs_specific_pool = prefer_speech or (_video_pool_for_model(RUN.model_name) != _LOCAL_VIDEOS)
    local_pool = _LOCAL_VIDEOS_SPEECH if needs_specific_pool else _LOCAL_VIDEOS
    go_local = _this_media_comes_from_our_own_folder(needs_specific_pool)

    # ── Local file ───────────────────────────────────────────────────
    if go_local:
        local = _pick_local_media(local_pool, _VIDEO_EXTS, media_type='video')
        if not local and needs_specific_pool:
            local = _pick_local_media(_LOCAL_VIDEOS, _VIDEO_EXTS, media_type='video')
        if local:
            print(f"  select_video: local path -> {_os.path.basename(local)}")
            if await _upload_local_file(page, local, 'video'):
                print("  select_video: local upload OK")
                note_landing('video', 'local' if not needs_specific_pool else 'curated',
                             '25% roll' if not needs_specific_pool else 'pool routing')
                return True
            print("  select_video: local upload FAILED, falling back to platform")
            # Local upload failed — fall through to platform browser

    # ── Platform picker (fallback the rest of the time) ─────────────
    try:
        # Read duration limit from page text ("Max 5s", "up to 10 seconds", etc.)
        max_seconds = await page.evaluate("""() => {
            const m = (document.body.innerText || '').match(
                /(?:max(?:imum)?|up to)\\s*(\\d+)\\s*s(?:ec(?:ond)?s?)?\\b/i);
            return m ? parseInt(m[1]) : null;
        }""")
        if not max_seconds:
            max_seconds = 5

        # ── Style A: Inline picker (Image / Video tabs already on the page) ──
        # Detected when both "Image" and "Video" tab/button elements are visible
        # without needing to click a Browse button first.
        # IMPORTANT: exclude the results panel — gallery filter buttons ("Image",
        # "Video") and resolution badges ("1248 x 720  6s") look identical to
        # picker elements and caused gallery cards to open Generation Details.
        has_inline = await page.evaluate(with_slot_stop("""() => {
            const rsInput = document.querySelector('input[placeholder*="Search prompts"]');
            let resultsPanel = null;
            if (rsInput) {
                let p = rsInput.parentElement;
                for (let i = 0; i < 12 && p && p !== document.body; i++) {
                    const r = p.getBoundingClientRect();
                    if (r.height > 400 && r.width < window.innerWidth * 0.75) { resultsPanel = p; break; }
                    p = p.parentElement;
                }
            }
            const els = Array.from(document.querySelectorAll('button,[role="tab"]'))
                .filter(e => VISIBLE(e) && !(resultsPanel && resultsPanel.contains(e)));
            return els.some(e => e.textContent.trim() === 'Image') &&
                   els.some(e => e.textContent.trim() === 'Video');
        }"""))

        if has_inline:
            # None means "this layout was there but had nothing usable" — CARRY ON to Style B.
            #
            # This was `return await ...` and that was a regression: the original block fell
            # through to Style B whenever the inline grid produced no pick, and returning the
            # helper's value unconditionally turned that fall-through into "give up". The
            # inline grid comes back empty for real reasons — an empty Generated Media tab, a
            # grid still lazy-loading after the 400ms settle — and the whole Browse-Uploaded-
            # Files path, including the emergency correct-type local upload, became
            # unreachable. Nobody checks this function's return value, so the visible symptom
            # was an empty required slot: Create stays disabled and the model burns its
            # attempts on "Could not click Create".
            _inline = await _pick_from_the_inline_picker(page, max_seconds)
            if _inline is not None:
                return _inline

        # ── Style B: Browse Uploaded Files → slide-in panel → tabs ──
        # Uses _open_file_browser (handles [role="dialog"] OR slide-in panel detection)
        _early = await _open_the_picker_on_the_videos_tab(page)
        if _early is not None:
            return _early     # gave up, or an emergency local upload already filled it

        # Pick a random video that fits the duration limit, avoiding recent picks
        vid_recent = list(_recent_platform.get('video') or [])
        selected = await _pick_a_video_from_the_grid(page, vid_recent, max_seconds)

        if selected:
            # Real mouse click in the label area to actually select the card
            await page.mouse.click(selected['x'], selected['y'])
            _recent_platform['video'].append(selected['key'])
        else:
            await page.keyboard.press("Escape")
            return False

        return await _confirm_the_slot_took_the_video(page)

    except Exception as e:
        print(f"  Video selection failed: {e}")
        await _press_escape(page)
        # Last-ditch local fallback
        try:
            local_fb = _pick_local_media(_LOCAL_VIDEOS, _VIDEO_EXTS, media_type='video')
            if local_fb and await _upload_local_file(page, local_fb, 'video'):
                return True
        except Exception:
            pass
        return False


@_records_a_failed_upload("an audio clip")
async def select_audio_from_platform(page, clear_existing=True):
    """Upload audio for A2A models — local media_upload/audio/ first,
    then platform Browse dialog.

    clear_existing=False skips wiping already-loaded audio slots — needed to
    fill a SECOND required audio slot without erasing the first one an
    earlier call already filled. Mirrors select_video_from_platform's flag."""
    if clear_existing:
        # Clear all loaded audio slots (loop handles multi-slot models)
        for _ in range(6):
            if not await _clear_media_slot(page, 'audio'):
                break
            await page.wait_for_timeout(300)

    # ── Local file. Voice-clone / reference-audio TTS models need clean
    # single-voice SPEECH — draw from the curated speech pool much more often
    # (80%), since a random audio clip (or platform Generated Media) has no
    # guarantee of usable speech, which these models require. Everything else
    # keeps the usual 25% (platform Generated Media audio can also be >30s,
    # which some models reject).
    prefer_speech = _model_needs_speech_audio(RUN.model_name)
    # Same universal rule: a model needing real SPEECH audio (voice-clone / ASR
    # / talking-avatar — by name or learned) uses the speech pool 100% LOCAL,
    # never the website (a random web clip has no guaranteed speech). Other
    # audio models keep the 25/75 split.
    audio_pool = _audio_pool_for_model(RUN.model_name)
    needs_specific_pool = (audio_pool != _LOCAL_AUDIO)
    go_local = _this_media_comes_from_our_own_folder(needs_specific_pool)
    local = _pick_local_media(audio_pool, _AUDIO_EXTS, media_type='audio') if go_local else None
    if not local and needs_specific_pool:
        local = _pick_local_media(_LOCAL_AUDIO, _AUDIO_EXTS, media_type='audio')
    if local:
        print(f"  select_audio: local path -> {_os.path.basename(local)}"
              + ("  (speech pool)" if prefer_speech else ""))
        if await _upload_local_file(page, local, 'audio'):
            await page.wait_for_timeout(400)
            # Verify React actually accepted the file — some models use custom
            # upload widgets that don't respond to set_input_files's synthetic event
            slot_filled = await page.evaluate(with_slot_stop("""() => {
                const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
                if (inputs.some(i => i.files && i.files.length > 0)) return true;
                if (document.querySelector('audio[src]:not([src=""])')) return true;
                return Array.from(document.querySelectorAll('button, [role="button"]')).some(b => {
                    const t = b.textContent.trim().toLowerCase();
                    return VISIBLE(b) && (t === 'remove' || t === 'clear');
                });
            }"""))
            if slot_filled:
                print("  select_audio: local upload verified")
                note_landing('audio', 'local' if not needs_specific_pool else 'curated',
                             '25% roll' if not needs_specific_pool else 'pool routing')
                return True
            print("  select_audio: local upload not accepted by React, trying platform")
        else:
            print("  select_audio: local upload FAILED, falling back to platform")
        # Fall through to platform browser

    # ── Platform browser (75% of the time, or if local folder is empty) ──
    try:
        if not await _open_file_browser(page, media_type='audio'):
            return await _local_file_because_the_picker_will_not_open(
                page, 'audio', already_tried=bool(local))

        # Generated Media first — training showed audio items live there
        for tab in ("Generated Media", "Uploaded Files"):
            await _try_tab(page, tab)
            has_items = await page.evaluate(with_slot_stop("""() => {
                // Locate the actual panel to avoid matching page-level controls
""" + _FIND_THE_PANEL_JS + """
                const root = VISIBLE(panel) ? panel : null;
                if (!root) return false;
                // The platform already shows only audio files in an audio-field browser.
                // Any visible non-control item counts.
                const SKIP = new Set([
                    'Close','Browse Uploaded Files','Uploaded Files','Generated Media',
                    'Use selected file','Upload','Cancel','Load more',
                ]);
                return Array.from(root.querySelectorAll('button,[role="radio"]'))
                    .some(b => VISIBLE(b) && !SKIP.has(b.textContent.trim()) &&
                          b.getAttribute('role') !== 'tab' && b.textContent.trim().length > 3);
            }"""))
            if has_items:
                break

        clicked = await _click_random_item(page, media_type='audio',
                                           max_seconds=the_longest_a_pick_may_be('audio'))
        if not clicked:
            await page.keyboard.press("Escape")
            # Nothing positively-audio was pickable (mixed/ambiguous library) —
            # never leave the audio slot empty or gamble on a wrong-type card.
            # Fall back to a type-safe LOCAL audio (the model's speech pool if it
            # has one, else the general audio pool) so the slot always fills.
            _afolder = _audio_pool_for_model(RUN.model_name)
            local_fb = _pick_local_media(_afolder, _AUDIO_EXTS, media_type='audio')
            if not local_fb and _afolder != _LOCAL_AUDIO:
                local_fb = _pick_local_media(_LOCAL_AUDIO, _AUDIO_EXTS, media_type='audio')
            if local_fb and await _upload_local_file(page, local_fb, 'audio'):
                print("  select_audio: no audio in picker → local fallback OK ✓")
                return True
            return False

        await page.wait_for_timeout(300)
        await _dismiss_file_preview_modal(page, check_edit=False)
        try:
            use_btn = page.get_by_role("button", name="Use selected file")
            await _require_button(use_btn, 2000)
            await use_btn.click(timeout=3000)
            await page.wait_for_timeout(500)
        except Exception as _e:
            # SAID, not swallowed. A failed "Use selected file" means the picked file was
            # never confirmed. The return value is deliberately unchanged — some widgets
            # have no such button and this step does not apply to them, so demanding it
            # would break those — but following _wait_blob_resolved's convention in this
            # same file, an unverified step is printed rather than hidden, so an empty
            # slot afterwards is explainable instead of mysterious.
            print(f"    ⚠️  'Use selected file' did not complete "
                  f"({type(_e).__name__}) — if this slot ends up empty, this is why.")

        # 'Edit Uploaded File' dialog can open after 'Use selected file' — click OK.
        await _dismiss_file_preview_modal(page)

        # ── Verify the slot was actually filled ──────────────────────────────
        # This path previously returned True unconditionally with no check at
        # all — the weakest of the three platform-picker paths (video/image
        # both verify). Same double-check pattern as those (2026-07-10): a
        # single immediate check can catch a TRANSIENT state while the site
        # is still processing the selection, so confirm it again after a
        # longer settle before trusting it.
        _audio_filled_js = with_slot_stop("""() => {
            const vis = el => el && VISIBLE(el);
            const browseGone = !Array.from(document.querySelectorAll('button'))
                .some(b => vis(b) && b.textContent.trim() === 'Browse Uploaded Files');
            const hasAudioEl = !!document.querySelector('audio[src]:not([src=""])');
            const hasRemove = Array.from(document.querySelectorAll('button,[role="button"]')).some(b => {
                const t = (b.textContent || '').trim().toLowerCase();
                return vis(b) && (t === 'remove' || t === 'clear');
            });
            return browseGone || hasAudioEl || hasRemove;
        }""")
        await page.wait_for_timeout(400)
        audio_filled = await page.evaluate(_audio_filled_js)
        if audio_filled:
            await page.wait_for_timeout(1200)
            audio_filled = await page.evaluate(_audio_filled_js)
        if audio_filled:
            print("  select_audio: slot filled ✓")
            note_landing('audio', 'platform', 'dialog pick')
            record_slot_upload(0, 'audio')   # type-level record, same reason as the image picker's
            return True

        print("  select_audio: platform picker did not fill slot (or reverted after settling) — trying local fallback")
        local_fb = _pick_local_media(_LOCAL_AUDIO_SPEECH if prefer_speech else _LOCAL_AUDIO, _AUDIO_EXTS, media_type='audio')
        if local_fb and await _upload_local_file(page, local_fb, 'audio'):
            print("  select_audio: local fallback OK ✓")
            return True
        print("  select_audio: all methods failed — slot remains empty")
        return False

    except Exception as e:
        print(f"  Audio selection failed: {e}")
        await _press_escape(page)
        return False


async def _upload_ref_image_by_idx(page, image_name: str, ref_dir: str, slot_idx: int, is_required: bool) -> bool:
    """Upload a specific reference image to the slot at position slot_idx.

    Primary: set_input_files on the Nth file input (fast, no dialog).
    Fallback: _upload_to_browse_button_nth (only if is_required and file missing).
    """
    image_path = _resolve_ref_image_path(ref_dir, image_name)
    if image_path:
        try:
            await place_file_in_slot(page, slot_idx, image_path)
            await page.wait_for_timeout(500)  # blind settle — see revert note in _upload_local_file
            # Dismiss any "Image resolution is out of bounds" dialog (e.g. tiles < 512×512)
            await _handle_image_bounds_dialog(page)
            # Apply the "Edit Uploaded File" crop editor (click OK) — the platform
            # auto-opens it for 3D image slots; OK attaches the image, Cancel discards it.
            await _dismiss_file_preview_modal(page)
            return True
        except Exception as e:
            print(f"      → set_input_files failed: {e}")
    else:
        print(f"      → {image_name} not found in {ref_dir} (tried .jpg/.png/.webp)")

    if is_required:
        print("      → using platform browser (required slot, file missing)")
        return await _upload_to_browse_button_nth(page, slot_idx)
    return False


async def _upload_to_browse_button_nth(page, browse_index: int) -> bool:
    """Open the Nth 'Browse Uploaded Files' button, pick a file, close the browser.

    Used by multi-slot profiles to populate each image slot individually.
    Returns True if a file was successfully selected."""
    try:
        btns = page.get_by_text("Browse Uploaded Files")
        count = await btns.count()
        if browse_index >= count:
            return False
        btn = btns.nth(browse_index)
        if not await btn.is_visible(timeout=800):
            return False
        await btn.click(timeout=3000)

        # Wait for browser panel to open
        opened = False
        for i in range(6):
            await page.wait_for_timeout(200 if i == 0 else 500)
            opened = await page.evaluate(with_slot_stop("""() => {
                VIS_DECL
                if (vis(document.querySelector('[role="dialog"]'))) return true;
                const els = Array.from(document.querySelectorAll('button,[role="tab"]')).filter(vis);
                return els.some(e => e.textContent.trim() === 'Close') &&
                       els.some(e => ['Uploaded Files','Generated Media'].includes(e.textContent.trim()));
            }"""))
            if opened:
                break

        if not opened:
            await page.keyboard.press("Escape")
            return False

        # SAME TAB RULE AS THE MAIN PICKER — this loop was hardcoded Uploaded-first, so
        # every multi-slot model's picks came from the tab full of our own old uploads
        # no matter what the weighting said elsewhere. Weighted draw, and the primary
        # tab gets a real chance to load before the flow falls to the other one.
        _primary = random.choices(["Generated Media", "Uploaded Files"],
                                  weights=_PLATFORM_SOURCE_WEIGHTS)[0]
        _secondary = "Uploaded Files" if _primary == "Generated Media" else "Generated Media"
        for tab in (_primary, _secondary):
            await _try_tab(page, tab)
            has_content = await _settle_until(
                page, lambda: page.evaluate(_TAB_HAS_CONTENT_JS),
                3500 if tab == _primary else 1500, step_ms=150)
            if has_content:
                break

        await page.wait_for_timeout(300)
        clicked = await _click_random_item(page, media_type='image')
        if not clicked:
            # ONE TAB-BOUNCE BEFORE GIVING UP. The grid is lazy-loaded and, in the run's
            # own browser, has been seen to stay empty through the cold-open wait while
            # the same dialog showed items instantly in a hands-on probe (2026-08-22).
            # Clicking away to the other tab and back REMOUNTS the grid and refires its
            # fetch — the same remount trick the model selector's page-bounce retry uses.
            try:
                await _try_tab(page, "Generated Media")
                await page.wait_for_timeout(400)
                await _try_tab(page, "Uploaded Files")
                await page.wait_for_timeout(700)
                clicked = await _click_random_item(page, media_type='image')
                if clicked:
                    print("  upload_image: picker items appeared after a tab bounce")
            except Exception:
                pass
        if not clicked:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(300)
            return await _empty_picker_last_resorts(page)

        await page.wait_for_timeout(400)
        await _dismiss_file_preview_modal(page, check_edit=False)

        try:
            use_btn = page.get_by_text("Use selected file").first
            await _require_button(use_btn, 1500)
            await use_btn.click(timeout=3000)
            await page.wait_for_timeout(200)
        except Exception as _e:
            # SAID, not swallowed. A failed "Use selected file" means the picked file was
            # never confirmed. The return value is deliberately unchanged — some widgets
            # have no such button and this step does not apply to them, so demanding it
            # would break those — but following _wait_blob_resolved's convention in this
            # same file, an unverified step is printed rather than hidden, so an empty
            # slot afterwards is explainable instead of mysterious.
            print(f"    ⚠️  'Use selected file' did not complete "
                  f"({type(_e).__name__}) — if this slot ends up empty, this is why.")

        # 'Edit Uploaded File' dialog opens after 'Use selected file' — click OK to confirm.
        await _dismiss_file_preview_modal(page)

        return True

    except Exception as e:
        print(f"  Slot {browse_index} upload failed: {e}")
        await _press_escape(page)
        return False
