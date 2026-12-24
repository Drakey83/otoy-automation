"""The per-model recipes.

Most models are handled by one generic routine. These are the exceptions — 34 models whose
form does something the generic path gets wrong, each with a handler that knows the specific
quirk: a picker that needs opening in a particular order, a field that must be set before
another one appears, a control that looks standard and is not.

A handler is only added when the generic path has been shown to fail on that model. They are
not a first resort, and the list not growing is a good sign rather than neglect.

Everything here drives controls through oa_widgets and files through oa_upload; nothing in it
reaches back into the engine.
"""
import random
import re

import oa_masks as _masks_mod
from oa_slot_boundary import with_slot_stop
from oa_cancel import _raise_if_cancelled
from oa_current_model import RUN, FIELD_WRITER
import os as _os
import time as _time
import re as _re_btn

from oa_media_pools import (
    _AUDIO_EXTS, _IMG_EXTS, _LOCAL_AUDIO, _LOCAL_IMAGES, _LOCAL_IMAGES_PRODUCT,
    _LOCAL_IMAGES_SKETCH, _LOCAL_VIDEOS, _PRODUCT_MODEL_RE, _SKETCH_MODEL_RE, _VIDEO_EXTS,
    _audio_pool_for_model, _image_pool_for_model, _model_needs_speech_video, _pick_local_media,
    _video_pool_for_model,
)
from oa_model_knowledge import (
    _constraints_for_model,
    _SCHEMA_RANGES_BY_BOUNDS, _model_speaks_its_text,
    requirements_for, schema_for, a_slot_no_file_of_ours_belongs_in,
)
from oa_text_banks import NEGATIVE_PROMPTS, STYLES, _SINGABLE_PHRASES, _SPEECH_PHRASES
from oa_upload import (
    _SLOT_LOADED, _UPLOAD_TRACKER, _wait_uploads_idle,
    record_slot_upload,
    place_file_in_slot,
    _REQUIRED_MARKER_JS,
    _SLOT_TO_IMAGE, _detect_slot_media_type, _dismiss_file_preview_modal,
    _handle_image_bounds_dialog, _has_unfilled_required_media_slot, _match_slot_to_image,
    _resolve_ref_image_path, _upload_image_smart, _upload_local_file,
    _upload_local_matching_slot,
    upload_reference_image_to_slot,
)
from oa_platform_picks import (
    _upload_ref_image_by_idx, _upload_to_browse_button_nth,
    fill_audio_slot_with_the_split, fill_image_slot_with_the_split,
    fill_video_slot_with_the_split,
    select_audio_from_platform, select_video_from_platform, upload_image_from_platform,
)
from oa_widgets import (
    _BTN_GROUPS, _is_account_ui, click_button_by_text, fill_prompt, rand_choice, rand_prompt,
    select_style, set_slider,
)


def rand_seed():
    return str(random.randint(1, 2147483647))


def rand_int(min_val, max_val):
    return random.randint(min_val, max_val)


def rand_float(min_val, max_val, decimals=2):
    return round(random.uniform(min_val, max_val), decimals)


# Priority order for reference images when a slot label is unrecognized or generic.
# Front first (most informative single view), then cardinals, then composites.
_MULTIVIEW_PRIORITY = [
    'front.jpg',
    'back.jpg',
    'left.jpg',
    'right.jpg',
    'top.jpg',
    'front_left.jpg',
    'front_right.jpg',
    'front_top.jpg',
    'bottom.jpg',
]




# How long the spoken line should be before we ever submit it.
#
# Generous on purpose, and the reason is a finding from the user testing this by hand: the
# site TRUNCATES a spoken line that is longer than it wants, so too many words costs nothing —
# only too few causes a failure. That makes the trade completely one-sided, and there is no
# reason to sail close to the wind.
#
# The generous figure stands on its own merits — the trade is one-sided, so there is no reason
# to cut it fine. It is NOT justified by the old claim that "a 210-character submission was
# refused", which was never true: the site had reset the field before that submission, so those
# characters were never sent. See _verify_spoken_text_before_create.
#
# The site's own declared limits still win — any model that publishes a maximum text length is
# clamped to it by the existing constraint pass, so this can't overflow a genuinely short field.
_SPOKEN_MIN_CHARS = 900   # generous on purpose: the field's counter caps at 1000, and the user


def _speech_fill_text():
    """The text to type into a speech-ish box — ONE phrase, or many if the model speaks it.

    Every other route to a spoken text field passes through _pad_if_spoken_aloud. The generic
    end-of-form filler did not: it wrote a single random phrase straight from _SPEECH_PHRASES,
    and because it runs LAST it overwrote text that had already been padded. On AI Avatar that
    turned a padded line into "Please repeat that last part one more time." — 42 characters of
    speech against a frame count asking for far more, which is precisely the "audio is too
    short" rejection, reintroduced from a completely different direction after the fix landed.

    So the length rule lives here too rather than only in the main fill path. A model that just
    READS text is unaffected — it still gets one natural phrase.
    """
    if not _model_speaks_its_text():
        return random.choice(_SPEECH_PHRASES)
    pool, out = [], ''
    while len(out) < _SPOKEN_MIN_CHARS:
        if not pool:
            pool = _SPEECH_PHRASES[:]
            random.shuffle(pool)
        out = (out + ' ' + pool.pop()).strip()
    return out


_BTN_SKIP = frozenset(["Enhance", "Sample", "Clear", "Reset", "DialogueBlock #1",
                        "Browse Uploaded Files", "Use selected file", "Add another",
                        "USE URL", "Show help"])


# THE STYLE NAMES, KEPT IN ONE PLACE. This was a second hand-written copy of the site's style
# vocabulary — its own list, maintained separately from oa_text_banks.STYLES — and the two had
# already drifted: this one still named Photorealism, Watercolor and Illustration, and had
# never heard of Classic Anime, Anime Figure, Ultra Realism V2 or Landscape, all of which the
# site offers. Its job is to keep style names OUT of the generic button pass, so a name it does
# not know is a style this pass may press at random.
#
# Derived now, so the two cannot disagree. The names the site actually offers are read live by
# oa_widgets.the_styles_this_site_offers — STYLES is the offline fallback for both, which is
# exactly one list to keep current instead of two.
#
# The extras below are names this list carried that STYLES does not: they are not on the site's
# current picker, and a style the site has retired is still worth not pressing if some older
# environment shows it. Beta-prod and prod are behind dev by design.
_BTN_STYLE = frozenset(STYLES) | frozenset([
    "Photorealism", "Watercolor", "Animation", "Cinematic", "Anime", "Illustration",
])


# ONLY PRESS WHAT IS ACTUALLY ON THE FORM.
#
# MEASURED, after the run was reported as taking forever: every model's fill spent three seconds
# pressing a button called '646k' and three more on one called '4'. Neither is on any form — they
# are the credits widget and the account button in the app's own header. Then the list for
# ElevenLabs - Voice Changer turned out to hold FORTY-ONE entries, of which thirty were "More
# actions" — the menus on the result cards in the history grid — plus a voice ID off one of those
# cards. Six real settings, thirty-five things that cannot be pressed, three seconds apiece.
#
# Six seconds a model at the very least, on every model of every category, which is why it read
# as "do I have to ask for this to be fixed for each category". It is one bug.
#
# WHY NOT FILTER THE NAMES. The first attempt matched their SHAPE — a bare number or a balance
# like 646k — and it would have broken real settings: 1, 2 and 3 are "Number of images to
# generate" on 240 models, 2K/4K are resolutions, 32000 is a sample rate. Names cannot separate a
# setting from furniture.
#
# WHAT CAN is where the button IS. A form is a bounded region; the header is above it and the
# result cards are beside it. So the page is asked once, per model, which button labels exist
# INSIDE the form, and only those are pressed. Nothing needs re-scanning, a catalogue full of
# junk costs one query instead of two minutes, and anything the site adds outside the form is
# excluded for free.
_FORM_BUTTONS_JS = with_slot_stop("""() => {
    // The form is the smallest region holding both the Create button and the field headings.
    const create = document.querySelector('[data-testid="submit-for-generation-button"]')
        || [...document.querySelectorAll('button')].find(
            b => /^(create|generate)$/i.test((b.textContent || '').trim()))
    if (!create) return null
    let form = create.parentElement
    for (let d = 0; d < 8 && form; d++) {
        if (form.querySelector('.generation-field-label')) break
        form = form.parentElement
    }
    if (!form) return null
    VIS_DECL
    const out = new Set()
    for (const b of form.querySelectorAll('button,[role="radio"],[role="tab"],label')) {
        if (!vis(b)) continue
        const t = (b.textContent || '').trim()
        if (t) out.add(t)
        const a = (b.getAttribute('aria-label') || '').trim()
        if (a) out.add(a)
    }
    return [...out]
}""")


async def _labels_on_the_form(page):
    """Every button label inside this model's own form, or None if it cannot be identified.

    None means "could not tell" and the caller presses what it was going to press — refusing on
    a failed query would silently stop filling forms, which is far worse than a slow one.
    """
    try:
        got = await page.evaluate(_FORM_BUTTONS_JS)
        return set(got) if got else None
    except Exception:
        return None


async def _click_req_buttons(page, sidebar_buttons):
    """Pick one button from each mutually-exclusive group found in sidebar_buttons,
    click it.  Ungrouped unknown buttons are clicked with 50% probability."""
    filtered = [b for b in sidebar_buttons
                if b and b not in _BTN_SKIP and b not in _BTN_STYLE]
    on_form = await _labels_on_the_form(page)
    if on_form is not None:
        _before = len(filtered)
        filtered = [b for b in filtered if b in on_form]
        if _before != len(filtered):
            print("  buttons: %d of %d are on this model's form — the rest are the header or the "
                  "result cards, and pressing them costs three seconds each"
                  % (len(filtered), _before))
    groups: dict[int, list] = {}
    ungrouped = []
    for btn in filtered:
        matched = False
        for i, pat in enumerate(_BTN_GROUPS):
            if pat.match(btn):
                groups.setdefault(i, []).append(btn)
                matched = True
                break
        if not matched:
            ungrouped.append(btn)
    # The 80ms after each click is gone: click_button_by_text already settles after a trusted
    # click, so this was a second sleep on top of the first. The wait tracer named this exact
    # line as the biggest source of deliberate waiting in a 76-second fill (22 waits, ~2s), and
    # it was buying nothing the click had not already paid for.
    # EACH PRESS TIMED, BY NAME. This step was measured at 5.4s of a 6.9s fill on its own, and
    # the fills in a run reach ninety — the profile presses about twenty buttons a model and each
    # press allows three seconds, so a handful waiting out their timeout is the whole difference.
    # Which buttons those are is the one thing the log could not say.
    for group_btns in groups.values():
        _pick = random.choice(group_btns)
        _t0 = _time.monotonic()
        await click_button_by_text(page, _pick)
        _dt = _time.monotonic() - _t0
        if _dt >= 1.0:
            print(f"    [slow] pressing {_pick!r}: {_dt:.1f}s")
    # UNKNOWN UNGROUPED BUTTONS ARE NOT PRESSED ANY MORE. The 50% gamble on every
    # unrecognised button is what fed the phantom generations: on Hunyuan, Luma, Gemini
    # and XAI (documented), SOME loose control on the form makes the site submit the
    # whole generation by itself — the recorder caught one mid-randomize, stamped
    # our_step=randomize_settings, a full /api/generate multipart, seconds before Create
    # (2026-08-22 19:54). Grouped options (aspect ratios, durations, resolutions) are the
    # real settings and are still exercised; a loose unknown button is exactly where a
    # self-submitting landmine lives, and pressing it costs a real generation and a real
    # charge. Skipped LOUDLY so coverage loss is a visible choice, not a silent one.
    for btn in ungrouped:
        print(f"    unknown loose button {btn!r} left unpressed — unknown buttons can"
              " self-submit a generation (the Hunyuan/Luma/Gemini phantom)")


# EVERY SETTING THE SCAN FOUND, given a sensible random value.
#
# Sliders are snapped to their own step and kept inside the range the page actually allows;
# dropdowns and button groups are chosen from what is really there; numbers respect the
# field's own limits. Anything belonging to the account UI is skipped — those controls open
# menus over the Create button.
#
# Cancel is checked between settings: a model with dozens of them takes a while, and a Stop
# should not have to wait for the whole form.
async def _apply_discovered_settings(page, settings):
    for s in (settings or []):
        _raise_if_cancelled()   # a model with many settings takes a while — bail fast on Cancel
        try:
            # NEVER touch account / credits / notifications / nav UI. The scan
            # sometimes mis-captures it as a settings "button group" (e.g. label
            # 'ImageVideo3DAudio' with aria 'Signed in as …' / '…credits
            # available. Click to purchase'); clicking it opens the account menu
            # that overlaps and blocks Create. Skip any setting whose
            # label/options/aria look like that account UI.
            if s.get('label') == 'ImageVideo3DAudio' or _is_account_ui(
                    s.get('label'), *(s.get('options') or []), *(s.get('aria_labels') or [])):
                continue
            stype = s.get('type', '')
            if stype == 'slider':
                mn, mx = s.get('min', 0), s.get('max', 1)
                # The control's own range is not always the range the SERVER accepts — see
                # _usable_slider_range. Narrow before picking, not after, so the random value
                # is valid by construction rather than clamped from an invalid one.
                mn, mx = _usable_slider_range(mn, mx, s.get('label'))
                raw = random.uniform(mn, mx)
                # Seed fields must be integers — float seeds fail server validation
                if 'seed' in s.get('label', '').lower():
                    val = int(raw)
                else:
                    val = _snap_to_step(raw, mn, mx, s.get('step'))
                await set_slider(page, s['label'], val, mn, mx)
            elif stype == 'number_input':
                lbl = s.get('label', '').lower()
                if 'seed' in lbl:
                    continue  # seed fields already get handled by set_seed()
                mn, mx = s.get('min', 0), s.get('max', 100)
                # Avoid landing on 0 for duration/timestamp-shaped fields — a
                # zero-length track/keyframe is exactly what the server rejected.
                lo = mn if mn > 0 else (0.1 if mx <= 10 else 1)
                val = round(random.uniform(lo, mx), 2) if mx <= 10 else random.randint(int(lo), int(mx))
                await set_number_input_by_label(page, s['label'], val)
            elif stype in ('button_group', 'radio_group'):
                opts = s.get('options', [])
                aria = s.get('aria_labels', [])
                if not opts and not aria:
                    continue
                # Skip "Sample"/"Clear" Enhance toggles — handled separately
                if set(opts) == {"Sample", "Clear"}:
                    continue
                # Count buttons: always pick 1 image to conserve credits
                if s.get('detected_as') == 'count':
                    target = next(
                        (a for a in aria if '1 image' in a.lower()),
                        aria[0] if aria else (opts[0] if opts else None)
                    )
                    if target:
                        await click_button_by_text(page, target)
                else:
                    # Use aria_labels when available (more reliable than text matching)
                    click_pool = aria if aria else opts
                    await click_button_by_text(page, random.choice(click_pool))
            elif stype == 'toggle':
                # Protected toggles that must never be flipped:
                # - "Use URL": hides the file picker and exposes a URL text field
                # - "Custom Size": reveals width/height inputs whose values can exceed
                #   the API's 4096-pixel hard limit, causing validation failures
                _toggle_label = s.get('label', '').lower()
                if 'url' in _toggle_label or 'custom size' in _toggle_label:
                    pass
                elif random.random() < 0.5:
                    lbl = s['label']
                    await page.evaluate(with_slot_stop(f"""() => {{
                        const label = {repr(lbl)}.toLowerCase();
                        if (/use\\s*url/i.test(label)) return;
                        const els = Array.from(document.querySelectorAll(
                            'input[type="checkbox"],[role="switch"]'
                        )).filter(e => VISIBLE(e));
                        const match = els.find(e => {{
                            let p = e;
                            for (let i = 0; i < 6; i++) {{
                                if (!p) break;
                                if ((p.textContent||'').toLowerCase().includes(label)) {{ e.click(); return true; }}
                                p = p.parentElement;
                            }}
                            return false;
                        }});
                    }}"""))
                    await page.wait_for_timeout(100)
            elif stype in ('select', 'combobox'):
                opts = s.get('options', [])
                if opts:
                    await select_dropdown_option(page, s['label'], random.choice(opts))
                # combobox with no options: nothing to do, current value stays
            # NOTE: 'number_input' is handled by the earlier branch above (seed-skip
            # + zero-avoidance via set_number_input_by_label). A second, generic
            # 'number_input' branch used to sit here but was unreachable (shadowed by
            # that earlier elif) and has been removed — the scan emits no other
            # numeric control type, so nothing else needs it.
        except Exception:
            pass



# WHAT GOES INTO THE FILE SLOTS, and the rules are not obvious.
#
#   1. Required slots are always filled.
#   2. For an upload-type model (I2I / I2V / I23D / V2V / A2A) EVERY slot counts as required —
#      that is what "image-to-video" means, and it does not depend on the site printing the
#      word "Required" anywhere near the control.
#   3. When several OPTIONAL visual slots exist, exactly one is chosen at random. Filling both
#      an image and a video slot makes the video clear-loop erase the image, because it
#      matches <img> elements for both.
#   4. Optional audio fills independently at 70% odds.
#
# THE TYPE COMES FROM THE LIVE FORM, not from the scan. Each slot's real accepted type is read
# off the page (its accept attribute, its "Supported Formats" text) and the matching local file
# injected by index. The scanned list can be stale, and that is exactly what put a .mov into
# Seedance v1 [Pro]'s JPG-only image slot. The scan is the fallback, not the source.
# THE TYPES THAT CONSUME INPUT MEDIA, in one place because three separate decisions turn on it.
#
# The first letter of a model's type is what it eats: T2V takes text and makes a video, I2V takes
# an image. So a T2* model has no input media by definition — there is nothing to hand it — and
# anything that offers one a file is offering it something it never asked for.
#
# This was written out twice already and has now grown a third reader; the third is the one that
# cost a real failure, so the tuple stops being copied here.
MEDIA_IN_TYPES = ('I2I', 'I2V', 'I23D', 'V2V', 'A2A')


async def _fill_media_slots(page, model_type, file_slots, prefer_speech):
    # ── File upload slots ──────────────────────────────────────────────────────
    if file_slots:
        # Requirements data available. Rules:
        # 1. Always fill required slots.
        # 2. Upload-type models (I2I/I2V/I23D/V2V/A2A) treat all slots as required.
        # 3. When multiple optional visual slots exist (image + video), pick exactly
        #    ONE randomly — uploading both causes the video clear-loop to erase the
        #    image (the clear logic matches <img> elements for both types).
        # 4. Optional audio slots fill independently at 70% odds, but only when
        #    at least one visual slot is also being filled.
        always_upload = model_type in MEDIA_IN_TYPES

        required_slots = [s for s in file_slots if s.get("required", False) or always_upload]
        optional_slots = [s for s in file_slots if not (s.get("required", False) or always_upload)]

        # Separate optional visual (image/video) from optional audio
        opt_visual = [s for s in optional_slots if "image" in s.get("accepts", []) or "video" in s.get("accepts", [])]
        opt_audio  = [s for s in optional_slots if "audio" in s.get("accepts", []) and "image" not in s.get("accepts", []) and "video" not in s.get("accepts", [])]

        # Build the list of slots to actually fill
        slots_to_fill = list(required_slots)

        if opt_visual:
            # Pick exactly one visual slot randomly to avoid clear-loop conflicts
            chosen = random.choice(opt_visual)
            slots_to_fill.append(chosen)

        # Optional audio: include at 70% odds
        for s in opt_audio:
            if random.random() < 0.7:
                slots_to_fill.append(s)

        # TYPE decision comes from each slot's REAL accepted type read from the
        # LIVE form (accept attr / "Supported Formats" text), NOT the scanned
        # `accepts` above — that scan can be stale/wrong and is exactly what put
        # a .mov into Seedance v1 [Pro] [I2V]'s JPG-only image slot. This reads
        # each slot and injects the matching local file into it BY INDEX, so
        # image→image slot / video→video slot / audio→audio slot, every time.
        if model_type == 'V2V' and random.random() < 0.5:
            await click_button_by_text(page, "Sample")
            await page.wait_for_timeout(150)
        filled = await _fill_slots_by_accept(page, prefer_speech=prefer_speech)
        if not filled:
            # Live form gave no per-slot type signal — only then fall back to the
            # scanned accepts (one upload per slot we planned to fill).
            for slot in slots_to_fill:
                accepts = slot.get("accepts", [])
                if "audio" in accepts and "image" not in accepts and "video" not in accepts:
                    await select_audio_from_platform(page)
                elif "video" in accepts and "image" not in accepts:
                    if random.random() < 0.5:
                        await click_button_by_text(page, "Sample")
                        await page.wait_for_timeout(150)
                    await select_video_from_platform(page, prefer_speech=prefer_speech)
                else:
                    await upload_image_from_platform(page)
    else:
        # No requirements data. FIRST try the media-type-SAFE path: fill each
        # file slot by its own `accept` attribute (image→image slot, video→video
        # slot). This is what fixes mixed-input models like "Kling ... Motion
        # Control" (Image File + Video File slots) that the old type-only
        # fallback below broke by shoving a video into the image slot.
        #
        # FIX (2026-07-11): these 5 types semantically ALWAYS need a media
        # input to function at all (that's what "image-to-3D"/"image-to-
        # image" etc. means) — the SAME reasoning the file_slots branch above
        # already applies via its own `always_upload` flag, unconditionally,
        # regardless of whatever _media_slot_is_required's text-based
        # "Required" label search finds. This branch used to ALSO gate on
        # that search succeeding, which is a much weaker signal — confirmed
        # live on "Sam 3 (3d Objects)" (no model_requirements.json entry, so
        # always on this branch): a Browse button was correctly found, but no
        # "Required" text was detected near it, so the upload never even
        # attempted and Create was submitted with a genuinely empty image
        # field. Matching the other branch's unconditional behavior for these
        # types fixes it without weakening detection for any OTHER type.
        if model_type in MEDIA_IN_TYPES:
            # A V2V's video slot sometimes prefers the platform "Sample" clip;
            # harmless for other types (button just won't exist).
            if model_type == 'V2V' and random.random() < 0.5:
                await click_button_by_text(page, "Sample")
                await page.wait_for_timeout(150)
            filled = await _fill_slots_by_accept(page, prefer_speech=prefer_speech)
            # LAST RESORT: the page exposed no usable `accept` attributes to key
            # off, so fall back to the original type-based upload. Loop (bounded)
            # because some models have 2+ required slots of the same type (e.g.
            # Virtual Try-on: Person Image + Clothing Image) and each call fills
            # only the next one — see _has_unfilled_required_media_slot.
            if not filled:
                # clear_existing only on the FIRST iteration — every model here is
                # a SINGLE media type repeated across slots (Virtual Try-on: 2
                # image slots), so the 2nd/3rd call must not wipe out what the
                # 1st call already uploaded (this loop's own docstring names
                # exactly that scenario, but never actually guarded against it
                # until now — the 2nd iteration would have always erased the 1st).
                for i in range(3):
                    if model_type == 'A2A':
                        await select_audio_from_platform(page, clear_existing=(i == 0))
                    elif model_type == 'V2V':
                        await select_video_from_platform(page, prefer_speech=prefer_speech, clear_existing=(i == 0))
                    else:
                        await upload_image_from_platform(page, clear_existing=(i == 0))
                    if not await _has_unfilled_required_media_slot(page):
                        break



# SAME QUESTION ONE LEVEL DOWN. The fill's timer pointed here — "profile_generic: 11.6s" — which
# is true and useless: profile_generic IS the fill for a generic model. Each step inside it says
# its own name when it takes real time, quiet under the threshold, so a slow run names the step
# instead of leaving it to be guessed at. See _timed in otoy_automation for what this cost.
_SLOW_STEP_S = 3.0


_TEXT_SNAPSHOT_JS = r"""() => {
    VIS_DECL
    const out = {};
    for (const el of document.querySelectorAll('textarea,input[type=text],input:not([type])')) {
        if (!vis(el)) continue;
        let p = el.parentElement, head = '';
        for (let d = 0; d < 5 && p; d++) {
            const t = (p.innerText || '').replace(/\s+/g, ' ').trim();
            if (t && t.length < 70) head = t;
            p = p.parentElement;
        }
        if (!head) continue;
        // KEYED BY A MARK ON THE ELEMENT, not by the words above it.
        //
        // The heading MOVES: a character counter ticks ("152 / 1000" → "167 / 1000"), a
        // "Required" marker appears once a box empties. So the same box was recorded under
        // two different keys across two passes, its change matched nothing, and the writer
        // was attributed to nobody — which is exactly what happened to the one field this
        // was built to chase. The heading is still reported, because it is what a reader
        // recognises; it is no longer what identifies the box.
        if (!el.dataset.otoyFieldId) {
            window.__otoyFieldN = (window.__otoyFieldN || 0) + 1;
            el.dataset.otoyFieldId = 'f' + window.__otoyFieldN;
        }
        out[el.dataset.otoyFieldId] = {head: head, value: String(el.value || '').slice(0, 60)};
    }
    return out;
}"""

_LAST_TEXT_SNAPSHOT = {}


async def _note_what_this_pass_wrote(label, args, seed_if_new=False):
    """Record which pass last changed each text box. Never raises, never fails a run.

    `seed_if_new` means "make sure there is something to compare against, and blame nobody".
    THE FIRST CALL ON A PAGE HAS NO SNAPSHOT, so every box already holding a value reads as
    a change and whichever pass looked first is credited with writing the entire form. Not a
    hypothetical: the heal wrapper did exactly that the day it was written, signing a prompt
    it had never touched — and a census that names the wrong pass is worse than one that says
    nothing, because it gets believed and sends the next diagnosis the wrong way.

    It seeds only when there is nothing yet, never overwriting a baseline someone else is
    about to read. That is what lets both callers use the same flag: the timer seeds before
    its first step, and the heal wrapper seeds before its repair, and neither erases what the
    other left behind."""
    page = next((a for a in args if hasattr(a, "evaluate")), None)
    if page is None:
        return
    try:
        now = await page.evaluate(with_slot_stop(_TEXT_SNAPSHOT_JS))
    except Exception:
        return
    if not isinstance(now, dict):
        return
    if id(page) not in _LAST_TEXT_SNAPSHOT:
        _LAST_TEXT_SNAPSHOT[id(page)] = now
        return
    if seed_if_new:
        return                    # a baseline already exists — leave it for the real reader
    before = _LAST_TEXT_SNAPSHOT.get(id(page), {})
    for fid, rec in now.items():
        if not isinstance(rec, dict):
            continue
        was = (before.get(fid) or {}).get("value", "")
        if was != rec.get("value", ""):
            # Recorded under the heading a reader will see, found by the id that does not move.
            FIELD_WRITER[rec.get("head") or fid] = label
    _LAST_TEXT_SNAPSHOT[id(page)] = now


async def _timed(label, fn, *args, **kwargs):
    """Run one step of a profile fill, and say so if it was slow. Changes nothing else.

    TAKES THE FUNCTION rather than a coroutine, for the reason the awaited-coroutine gate gives:
    a call whose result is a coroutine cannot be told apart from one that was thrown away.
    """
    _t0 = _time.monotonic()
    # A BASELINE BEFORE THE FIRST STEP RUNS, so the first pass is credited with what IT wrote
    # rather than with the whole form. Costs one page read per model — every later call finds
    # a baseline already there and returns at once.
    try:
        await _note_what_this_pass_wrote(label, args, seed_if_new=True)
    except Exception:
        pass
    try:
        return await fn(*args, **kwargs)
    finally:
        _dt = _time.monotonic() - _t0
        if _dt >= _SLOW_STEP_S:
            print(f"    [slow] {label}: {_dt:.1f}s")
        # AND WHO WROTE WHAT. This wrapper is the one place that knows a pass's NAME, so it is
        # the only place that can answer "which pass put that there" without tagging all 34
        # setters scattered across eleven modules.
        #
        # Earned the hard way: a LoRA path box kept arriving at Create holding a prompt
        # sentence, four passes were found writing into it one at a time, and after the fourth
        # a fifth was still doing it. The census could say WHAT the box held and never WHO put
        # it there, so each round cost a live run and a guess.
        #
        # One snapshot per pass, compared with the last — no before-and-after pair, so it is
        # one page read per step rather than two.
        await _note_what_this_pass_wrote(label, args)


async def profile_generic(page, model_type, settings=None, model_name=None):
    """Generic profile for any model without a custom handler.

    Uses model_requirements.json (smart-list from scan) for:
      - Exact file slot count, type, and required status per slot
      - Sidebar button options (one picked per mutually-exclusive group)
    Falls back to models_discovered.json settings and type-based logic when
    requirements data is not available.
    """
    req = requirements_for(model_name) if model_name else {}
    # A scan that recorded its OWN failure (scan_status: "error: ...") never
    # finished — its file_slots/sidebar_buttons list is a PARTIAL snapshot
    # from whatever it saw before the browser died, not a real picture of the
    # model's actual required fields. Confirmed live 2026-07-10 as the real
    # root cause of "AI Avatar (multi)" permanently failing to click Create:
    # its crashed-scan entry recorded only ONE generic "Audio File" slot, but
    # the live model actually has TWO ("First Audio File" required, "Second
    # Audio File" optional) — so the "smart-list" fill path below correctly
    # filled the single slot IT knew about (the image) and had no idea a
    # required audio slot even existed, silently leaving Create disabled
    # every single run. 98 OTHER models share this same crashed-scan marker
    # (checked via `grep scan_status.*error` across model_requirements.json)
    # — nearly the whole avatar/lipsync family among them — so this can't be
    # patched per-model; treating a failed scan as equivalent to NO scan data
    # at all forces every one of them onto the live, DOM/schema-driven
    # fallback path instead of trusting a known-broken snapshot.
    if str(req.get("scan_status", "")).startswith("error"):
        print(f"  ⚠️  model_requirements.json scan for '{model_name}' recorded a failure "
              f"({req.get('scan_status')}) — ignoring its cached file_slots/sidebar_buttons, "
              f"using the live-DOM fallback path instead")
        req = {}
    prefer_speech = _model_needs_speech_video(model_name)
    file_slots = req.get("file_slots", [])
    sidebar_buttons = req.get("sidebar_buttons", [])

    await _timed('fill_missing_required_groups', fill_missing_required_groups, page)
    await _timed('select_style', select_style, page)
    await _timed('fill_prompt', fill_prompt, page, 1000)
    await _timed('fill_secondary_textareas', fill_secondary_textareas, page, model_type)
    await _timed('_fill_media_slots', _fill_media_slots, page, model_type, file_slots, prefer_speech)
    # T2A is text-only — no media upload needed

    # ── Sidebar button groups from requirements ────────────────────────────────
    if sidebar_buttons:
        await _timed('_click_req_buttons', _click_req_buttons, page, sidebar_buttons)
    # Randomize any discovered settings
    await _timed('_apply_discovered_settings', _apply_discovered_settings, page, settings)
async def fill_missing_required_groups(page):
    """Click 'Add another X' once for any repeatable-item group marked
    Required that currently has zero items.

    Live-confirmed on FFMpeg API ("Images"/"Videos") and the LTX LoRA
    failures ("LoRAs"): these sections render with only an "Add another X"
    button and no item at all until it's clicked once — nothing else in
    profile_generic (upload logic, fill_secondary_textareas) ever sees the
    upload/text field inside because it doesn't exist in the DOM yet. Call
    this BEFORE those steps so whatever appears gets picked up by them.
    """
    try:
        buttons = page.locator('button[aria-label^="Add another "]')
        count = await buttons.count()
        for i in range(count):
            try:
                btn = buttons.nth(i)
                if not await btn.is_visible(timeout=300):
                    continue
                label = await btn.get_attribute('aria-label') or ''
                group = label[len('Add another '):].strip()
                if not group:
                    continue
                # ADD-ON / cost-upgrade groups (Hyper3D Rodin's "Addons": default
                # [], only value "HighPack" = 4K/high-poly at TRIPLE cost) must be
                # left at their default UNLESS the model's schema genuinely marks
                # them required. Auto-adding one caused "Validation failed for
                # field Addons". The generic 'required' text check below
                # false-positives here because the Addons section sits next to a
                # truly-required field (the input image) and inherits its marker
                # in the 3-ancestor scope. User rule: skip add-on fields unless
                # required.
                if _re_btn.search(r'add[\s-]?ons?|high[\s-]?pack', group, _re_btn.I):
                    try:
                        _sch = schema_for(RUN.platform_name) or schema_for(RUN.model_name) or {}
                        _req = [str(r).lower() for r in (_sch.get('required') or [])]
                    except Exception:
                        _req = []
                    if not any('addon' in r for r in _req):
                        print(f"  fill_missing_required_groups: skipping optional add-on group '{group}'")
                        continue
                already_has_item = await page.get_by_text(
                    _re_btn.compile(rf"^Remove {_re_btn.escape(group)} \d")
                ).count()
                if already_has_item:
                    continue
                # AND THE SAME QUESTION ASKED A WAY THAT DOES NOT DEPEND ON WORDING.
                #
                # The check above looks for a "Remove Tracks 1" label. FFMpeg API (Compose)
                # has no such label — its remove controls are icon-only and unnamed, which
                # is a shape this project has been bitten by before. So "Tracks" read as
                # EMPTY on a form that already had two of them, and every run added another
                # one: a probe on 19 August found the form at two tracks, and the run that
                # followed submitted three tracks and six keyframes. The site's answer was
                # about a content type, so the extra tracks never looked like the cause.
                #
                # The site names nested array controls by their path — an aria-label reads
                # "tracks[0].keyframes[0].timestamp input". That is exact, it is how the
                # form is actually built, and it cannot be reworded without the field
                # itself changing. If any control on the page belongs to this group, the
                # group has items.
                try:
                    _key = _re_btn.sub(r"[^a-z0-9]", "", group.lower())
                    if _key and await page.locator(
                            '[aria-label*="%s[" i]' % _key).count():
                        continue
                except Exception:
                    pass
                section = btn.locator('xpath=ancestor::*[position()<=3]').first
                text = await section.inner_text(timeout=300)
                if 'required' not in text.lower():
                    # NOT MARKED REQUIRED, BUT THERE IS NOWHERE ELSE TO PUT A FILE.
                    #
                    # Two failures in one run came from stopping here. Minimax H3
                    # (Reference) and Nano Banana Lite (Edit) keep their media section
                    # collapsed behind this button and do NOT mark it Required, so the
                    # upload area never came into existence. We chose a file, went
                    # looking for a slot, found none, and pressed Create with an empty
                    # request. The site said 'please upload at least one image' and
                    # 'please include at least one image URL'. Both were correct.
                    # Three attempts each, six wasted submissions.
                    #
                    # So: open a MEDIA group when the form currently has NO file input
                    # at all. Deliberately narrow on both sides —
                    #   * only media groups, by name. Opening an arbitrary optional
                    #     group is how the Addons rule above got written.
                    #   * only when there is nowhere else to put a file. If the model
                    #     already has a slot, the file goes there and adding a second
                    #     empty row can itself poison the submission.
                    if not _re_btn.search(r'image|video|audio|media|file|reference|frame', group, _re_btn.I):
                        continue
                    _slots = await page.locator('input[type=file]').count()
                    if _slots:
                        continue
                    # AND ONLY ON A MODEL THAT TAKES MEDIA IN AT ALL.
                    #
                    # Heygen v3 (Agent) is T2V — text in, video out — and carries an OPTIONAL
                    # "File Urls" group. This opened it, the sweep filled the revealed box with
                    # a pooled url, and the site failed the generation on a file it had never
                    # needed: "We couldn't access the file. Please check the URL for typos."
                    # Three attempts, every one lost to an input we volunteered.
                    #
                    # The two models this rule was written for are I2V and I2I: they consume an
                    # image, so a form with nowhere to put one really is incomplete. On a T2*
                    # model the same reasoning does not hold — there is no input media, so an
                    # empty media group is not a gap, and opening it can only add something
                    # that can go wrong. A group the site actually requires is unaffected: this
                    # whole branch only runs when it is NOT marked required.
                    if RUN.model_type not in MEDIA_IN_TYPES:
                        print(f"  fill_missing_required_groups: leaving optional media group"
                              f" '{group}' closed — {RUN.model_type} takes no input media, so"
                              f" nothing belongs in it")
                        continue
                    print(f"  fill_missing_required_groups: opening optional media group"
                          f" '{group}' — the form has no file slot at all, so there is"
                          f" nowhere to put anything")
                await btn.click(timeout=1500)
                await page.wait_for_timeout(400)
            except Exception:
                pass
    except Exception:
        pass


async def fill_secondary_textareas(page, model_type=None):
    """Fill any EMPTY textarea beyond the first with a short generic phrase.

    fill_prompt() only ever touches textarea.first (the main prompt box).
    Live-confirmed via Smart Resize and the 3 Florence 2 Large variants:
    each has a second, distinct required textarea (placeholder "Enter text
    here" — a caption/target-size/etc. field, not the main prompt) that was
    never being filled, so the Create button stayed disabled forever no
    matter how long click_create() waited. Only fills EMPTY ones — a
    pre-filled default (e.g. a Negative Prompt textarea that already has
    site-supplied text) is left alone.

    For non-audio models: if a secondary field is BLANK, fill it in; if it is
    ALREADY POPULATED, leave it alone (the skip-if-non-empty check below).

    AUDIO MODELS (T2A/A2A) ARE SKIPPED ENTIRELY — we never type into their
    secondary text fields. On these models those fields are meaningful language
    inputs (Target Lang / Source Lang) that the site's own Reset populates with
    the correct ISO codes ("es"/"en"). A settle-wait was tried and still lost
    the race: the boxes are BLANK at the instant we check, the site fills them a
    beat later, and our "skip if populated" never triggered — so we typed a
    prompt phrase into a language field and the dubbing backend rejected it
    ("The language code you entered isn't valid"). The site owns these fields;
    the ONLY audio field we touch is the MAIN prompt, via the Sample button in
    fill_prompt. Not touching them is the only reliable guarantee.
    """
    if model_type in ('T2A', 'A2A'):
        return
    try:
        count = await page.locator('textarea').count()
        for i in range(1, count):
            try:
                ta = page.locator('textarea').nth(i)
                if not await ta.is_visible(timeout=300):
                    continue
                if (await ta.input_value()).strip():
                    continue
                # Nearby label/heading text tells us what the field actually
                # wants. Gather it from placeholder + aria-label + the nearest
                # label/heading in the field's own container. The LABEL is
                # present even while the box is still blank, so it's a reliable
                # signal (unlike the value, which the site fills a beat later).
                context = ((await ta.get_attribute('placeholder') or '') + ' ' +
                           (await ta.get_attribute('aria-label') or '')).lower()
                try:
                    label_text = await ta.evaluate("""(el) => {
                        let node = el, out = '';
                        for (let d = 0; d < 5 && node; d++) {
                            node = node.parentElement;
                            if (!node) break;
                            const h = node.querySelector('label,h1,h2,h3,h4,h5,h6,[class*="label" i]');
                            const t = h && h.textContent ? h.textContent.trim() : '';
                            if (t && t.length < 60) { out = t; break; }
                        }
                        // Some fields' identifying text sits as PLAIN text in
                        // an ancestor div, not in any label/heading element —
                        // confirmed live 2026-07-12 on Sam 3 (3d Objects)'s
                        // "Pointmap Url" (the tag-scoped search above never
                        // sees it, so this function kept typing a prompt
                        // sentence into a URL field and the server rejected
                        // the whole generation). Scan the nearest few
                        // ancestors' raw text for a URL-ish field name,
                        // keeping the check shallow + length-bounded so a
                        // page-wide container (which contains "Use URL" text
                        // from every media field) can't bleed in.
                        let node2 = el;
                        for (let d = 0; d < 4 && node2; d++) {
                            node2 = node2.parentElement;
                            if (!node2) break;
                            const t = (node2.textContent || '').trim();
                            if (t.length < 250 && /point\\s*map|\\burls?\\b/i.test(t)) return out + ' url';
                        }
                        return out;
                    }""")
                    context += ' ' + (label_text or '').lower()
                except Exception:
                    pass
                # STRUCTURED fields expect a specific machine value (a language
                # code, locale, speaker id, seed, count) — NEVER a free-text
                # phrase. Typing prose here makes the server reject the whole
                # generation (e.g. "The language code you entered isn't valid.
                # Please use a standard ISO 639-1 code like 'en'"). This hit BOTH
                # audio (ElevenLabs Dubbing) AND video (Kling Video o3 [Pro]
                # Edit) — Target Lang / Source Lang. The site populates these
                # from its own Reset/defaults, so we LEAVE THEM ALONE. Matched by
                # label (works even before the value lands).
                if any(k in context for k in (
                        'lang', 'locale', 'iso 639', 'speaker', 'seed',
                        'country', 'voice id', ' id ', 'url',
                        # ADD-ON / cost-upgrade fields (Hyper3D Rodin "Addons")
                        # expect an ARRAY default [], NOT text — a sentence here
                        # → "Validation failed for field Addons" (payload-
                        # confirmed 2026-07-21). Leave empty.
                        'addon', 'highpack', 'high pack')):
                    continue
                # A field whose placeholder is itself an https example URL, or
                # whose context names a LoRA/safetensors path, is a URL-paste
                # field with no real file we can supply — a random sentence is
                # GUARANTEED to fail ("couldn't access your LoRA file") whereas
                # leaving an optional field empty may be fine. The word-'url'
                # skip above misses these (placeholder "https://…/lora.safetensors"
                # contains neither the bare word "url" nor "lora" as understood
                # there). Confirmed by the field-fill audit 2026-07-14.
                if re.search(r'https?://|lora|safetensors|point\s*map', context):
                    continue
                # A single-word EXAMPLE-VALUE placeholder ("aaron") marks an
                # enum/name field (a voice/speaker name) — never prose. Keep the
                # site default if present; use the placeholder's own value if
                # empty. Mirrors the guard in _randomize_remaining_elements; this
                # is what stops a singable phrase landing in Chatterbox/F5's Voice.
                _ph = (await ta.get_attribute('placeholder') or '').strip()
                if _ph and len(_ph) <= 15 and re.fullmatch(r'[A-Za-z][A-Za-z0-9._-]*', _ph):
                    if not (await ta.input_value()).strip():
                        await ta.click(timeout=1000)
                        await ta.fill(_ph, timeout=1500)
                    continue
                if any(k in context for k in ('size', 'resolution', 'dimension')):
                    value = "1024x1024"
                else:
                    value = rand_prompt(60)
                await ta.click(timeout=1000)
                await ta.fill(value, timeout=1500)
            except Exception:
                pass
    except Exception:
        pass


async def set_seed(page, seed=None):
    """Set seed to a random value."""
    try:
        seed = seed or rand_seed()
        field = page.locator('input[placeholder*="seed"], input[id*="seed"], [data-testid*="seed"]').first
        await field.fill(seed, timeout=3000)
    except Exception:
        pass


async def set_number_input_by_label(page, label_text, value):
    """Set a native number input to a specific value, matched by aria-label
    (substring, case-insensitive) either on the input itself or a nearby
    ancestor.

    profile_generic's settings loop only ever handled 'slider'/'button_group'/
    'radio_group' types — raw 'number_input' entries were silently skipped,
    left sitting at whatever default the page shipped with. Confirmed live on
    FFMpeg API (Compose): its per-track "duration"/"timestamp" number inputs
    default to 0, and the server rejects a zero-length track/keyframe with
    'Validation failed for field "Tracks"'.
    """
    try:
        found = await page.evaluate(with_slot_stop(f"""() => {{
            const target = {repr(label_text.lower())};
            const inputs = Array.from(document.querySelectorAll('input[type="number"]'))
                .filter(i => VISIBLE(i));
            const match = inputs.find(i => {{
                let p = i;
                for (let k = 0; k < 5; k++) {{
                    if (!p) break;
                    const t = (p.getAttribute('aria-label') || '').toLowerCase();
                    if (t.includes(target)) return true;
                    p = p.parentElement;
                }}
                return false;
            }});
            if (!match) return false;
            const setter = Object.getOwnPropertyDescriptor(
                window.HTMLInputElement.prototype, 'value').set;
            setter.call(match, String({value}));
            match.dispatchEvent(new Event('input', {{bubbles: true}}));
            match.dispatchEvent(new Event('change', {{bubbles: true}}));
            return true;
        }}"""))
        return bool(found)
    except Exception:
        return False


def _snap_to_step(raw, min_val, max_val, step):
    """A random slider value rounded onto the steps the control actually offers.

    A slider that advertises `step: 1` accepts whole numbers only, but we were handing
    it two-decimal values — "Number of Frames" was being asked for 133.47 frames. The
    site's own control snaps the thumb, so the visible value and the value we THINK we
    set drift apart, and a server that validates strictly rejects the request outright.

    Snapping is measured from the minimum, not from zero, because a slider's steps start
    at its minimum (41, 42, 43 … not 41, 42.0, …), and the result is clamped so rounding
    can never push it past either end.
    """
    try:
        mn, mx = float(min_val), float(max_val)
    except (TypeError, ValueError):
        return round(raw, 2)
    try:
        st = float(step) if step not in (None, '', 0) else 0.0
    except (TypeError, ValueError):
        st = 0.0
    if st <= 0:
        return round(raw, 2)
    val = mn + round((raw - mn) / st) * st
    val = max(mn, min(mx, val))
    # An integral step means an integral control — hand it an int so the value can't be
    # stringified as "133.0" into a field that only parses whole numbers.
    if float(st).is_integer() and float(mn).is_integer():
        return int(round(val))
    # Otherwise keep only as much precision as the step itself carries.
    decimals = max(0, min(6, len(f"{st:.6f}".rstrip('0').split('.')[1]) if '.' in f"{st:.6f}".rstrip('0') else 0))
    return round(val, decimals)


async def select_dropdown_option(page, label_text, option_text):
    """Open a dropdown by label and select an option using JS to avoid scrolling."""
    try:
        # TWO WHOLE-DOCUMENT SCANS PER DROPDOWN, and this is called in a loop over every
        # dropdown on the form, on every Create attempt. querySelectorAll('*') on this site's
        # pages walks thousands of nodes, and .textContent on each one concatenates the text of
        # its entire subtree — so the cost is closer to quadratic in page size than linear.
        #
        # Narrowed to the elements that can actually be what is being looked for. A label is a
        # leaf-ish node with text, and an option is a leaf; neither can be a <div> wrapping half
        # the form, and neither can be a <script>. Same matching rule, same result, a fraction
        # of the nodes.
        await page.evaluate(f"""() => {{
            // Find label — leaf-ish text nodes only, not every element on the page.
            const labels = Array.from(document.querySelectorAll(
                'label, span, p, h1, h2, h3, h4, h5, h6, div, td, th, li, button'));
            const label = labels.find(el => el.children.length <= 1
                                      && el.textContent.trim() === {repr(label_text)});
            if (!label) return;
            // Find nearby combobox/select
            const parent = label.closest('div') || label.parentElement;
            const trigger = parent ? parent.querySelector('[role="combobox"], select, button') : null;
            if (trigger) trigger.click();
        }}""")
        await page.wait_for_timeout(100)
        await page.evaluate(f"""() => {{
            // An option is a LEAF, so only leaves are worth looking at. Checking that first
            // also avoids reading textContent on containers, which is where the cost is.
            const els = Array.from(document.querySelectorAll(
                '[role="option"], option, li, span, div, button, td, p'));
            const match = els.find(el => el.children.length === 0
                                   && el.textContent.trim() === {repr(option_text)});
            if (match) match.click();
        }}""")
        await page.wait_for_timeout(100)
    except Exception:
        pass


def _usable_slider_range(slider_min, slider_max, label=None):
    """The range this slider should actually be driven within, per the model's own schema.

    Returns (min, max) — narrowed if the schema says so, otherwise exactly what was passed
    in. Matching is by the slider's declared bounds against the schema field's declared
    bounds, which is unambiguous in practice and needs no label at all.

    This is what makes the AI Avatar frames failure preventable: the site's own slider offers
    41–251 and defaults to 136, while the schema for that field says "Must be between 81 to
    129 (inclusive)". Every value above 129 was going to be refused, and asking for more
    frames than the audio covers is what produced "the audio is too short".

    A FRAME COUNT on a model that speaks its own text is narrowed further, to the bottom of
    that range. The rule comes from the user testing this by hand: plenty of spoken words and a
    modest number of frames, so the audio comfortably outlasts the video.

    (An earlier version of this note claimed our estimate of speech duration was "demonstrably
    wrong" because 210 characters had been refused as under 5.5 seconds. That was not evidence
    of anything — the site had reset the field to its own short default before submitting, so
    those 210 characters never reached it.)
    """
    try:
        smn, smx = float(slider_min), float(slider_max)
    except (TypeError, ValueError):
        return slider_min, slider_max
    # WHAT THE SITE HAS ALREADY TOLD US ABOUT THIS FIELD, first. A learned limit reaches a
    # number input through the pre-Create clamp, and reached a slider through nothing at
    # all: the clamp's JS selects input[type=number] and input[type=range], and these
    # sliders are Radix widgets that are neither. So Bria - Fibo (Edit) was told "The
    # guidance scale must be 5 or less" three times in a row on 2026-08-26 while the limit
    # sat learned and unusable on disk. Matching is by the slider's own scanned label
    # against the learned label, the way every other learned rule is matched.
    if label:
        try:
            _lab = str(label).strip().lower()
            for _k, _c in (_constraints_for_model(RUN.model_name, RUN.platform_name) or {}).items():
                if not isinstance(_c, dict) or (_c.get('min') is None and _c.get('max') is None
                                                and not _c.get('prefer_low')):
                    continue
                _k = str(_k).strip().lower()
                if len(_k) < 4 or not (_k in _lab or _lab in _k):
                    continue
                _lo = max(smn, float(_c['min'])) if _c.get('min') is not None else smn
                _hi = min(smx, float(_c['max'])) if _c.get('max') is not None else smx
                # THE SITE SAID "too large" AND NAMED NO CEILING. Then the only honest thing
                # to obey is the direction: stay in the bottom quarter of whatever range the
                # control offers. Clarity Ai - Crystal Upscaler [V2V] refused three attempts
                # with "The scale factor you've chosen is too large for this video's
                # resolution" while offering no number that applied to the factor.
                if _c.get('prefer_low'):
                    _hi = min(_hi, _lo + max((_hi - _lo) / 4.0, 0))
                if _lo <= _hi and (_lo, _hi) != (smn, smx):
                    print(f"    slider {label!r}: obeying what the site said about it "
                          f"({_lo:g}-{_hi:g}, not the control's {smn:g}-{smx:g})")
                    return _lo, _hi
        except Exception:
            pass
    for _key in (RUN.model_name, RUN.platform_name):
        for entry in (_SCHEMA_RANGES_BY_BOUNDS.get(_key) or []) if _key else []:
            dmn, dmx = entry["declared"]
            try:
                if abs(float(dmn) - smn) > 1e-6 or abs(float(dmx) - smx) > 1e-6:
                    continue
            except (TypeError, ValueError):
                continue
            lo = entry["min"] if entry["min"] is not None else smn
            hi = entry["max"] if entry["max"] is not None else smx
            title = (entry.get("title") or "").lower()
            why = "the schema's stated range"
            # AND WHAT THE SITE SAID ABOUT THIS FIELD BY NAME. The slider itself is often
            # unlabeled — the scan records "Slider thumb 1" — so a limit learned under the
            # site's own words ("guidance scale") could never be matched to it by label.
            # The schema entry that matched by BOUNDS carries the field's real title, which
            # is the missing link: Bria - Fibo (Edit) refused six attempts across two runs
            # with "The guidance scale must be 5 or less" while that limit sat learned and
            # unreachable (2026-08-26).
            try:
                for _lk, _lc in (_constraints_for_model(RUN.model_name, RUN.platform_name)
                                 or {}).items():
                    if not isinstance(_lc, dict):
                        continue
                    _lk = str(_lk).strip().lower()
                    if len(_lk) < 4 or not (_lk in title or title in _lk):
                        continue
                    if _lc.get("min") is not None:
                        lo = max(lo, float(_lc["min"]))
                    if _lc.get("max") is not None:
                        hi = min(hi, float(_lc["max"]))
                    if _lc.get("prefer_low"):
                        hi = min(hi, lo + max((hi - lo) / 4.0, 0))
                    if lo <= hi:
                        why = ("what the site said about this field, matched to it through "
                               "the schema's own title")
                    break
            except Exception:
                pass
            # Frames on a talking model: keep to the bottom of the range so the spoken audio
            # always outlasts the video. Bottom third rather than the floor itself, so runs
            # still vary and still exercise the control.
            if 'frame' in title and _model_speaks_its_text():
                hi = lo + max(1, (hi - lo) / 3.0)
                why = ("the bottom of the schema's range, since this model speaks its text "
                       "and the audio has to outlast the video")
            # A value TIED TO THE INPUT VIDEO'S LENGTH (Sonilo v1.1's start_offset:
            # "Requires Start Offset + Duration <= Video Duration") has no safe random
            # value — the picked video's length isn't known here, and 120s into a
            # ten-second clip is how that model failed three-for-three on 2026-08-24.
            # The bottom of the range is valid for EVERY video, and is what a human
            # leaves such a dial at.
            if entry.get("ties_to_input"):
                hi = lo
                why = ("its minimum, since the schema ties this value to the uploaded "
                       "video's own length")
            if (lo, hi) != (smn, smx):
                print(f"    slider '{entry['title']}': using {why} "
                      f"({lo:g}-{hi:g}, not the control's {smn:g}-{smx:g})")
            return lo, hi
    return slider_min, slider_max


# ---------------------------------------------------------------------------------------------
# MATCHING FILES TO SLOTS BY WHAT EACH SLOT ACCEPTS — a JavaScript program, not Python.
#
# Reads every file input's own accept list and its surrounding label in one pass, so a slot is
# filled with something it actually takes rather than with whatever came next in the list.
# ---------------------------------------------------------------------------------------------
_FILL_SLOTS_BY_ACCEPT_JS = with_slot_stop("""() => {
        VIS_DECL
        const kw = MEDIA_KW_WORDS;
        const detect = (accept, text) => {
            // Prefer the slot's OWN "Supported Formats: X, Y, Z" line when
            // present — it's the definitive signal for what THIS slot
            // accepts. Scanning the whole scoped ancestor text unconditionally
            // risks a false match from unrelated status text also in scope —
            // confirmed live on Cat-VTON (Virtual Try-on): an image slot's
            // container also showed a stale "Last provided file: Type:
            // audio/x-m4a" banner (leftover account-level history for a
            // differently-shaped field), and 'audio'/'m4a' being checked
            // before 'image' meant that stale text won over the slot's own
            // real "Supported Formats: JPG, JPEG, PNG..." line, clobbering an
            // already-correct image upload with an audio file.
            const fmtMatch = (text || '').match(/supported formats?:\\s*([^.]*)/i);
            const primary = fmtMatch ? fmtMatch[1] : '';
            const blob = ((accept || '') + ' ' + primary).toLowerCase();
            // video/audio checked before image so 'image' as a generic word
            // doesn't win a slot whose formats are clearly mp4/mp3.
            for (const t of ['video','audio','image'])
                if (kw[t].some(k => blob.includes(k))) return t;
            // No explicit "Supported Formats" line found — fall back to the
            // full scoped text (the pre-existing, riskier heuristic).
            if (!fmtMatch) {
                const full = ((accept || '') + ' ' + (text || '')).toLowerCase();
                for (const t of ['video','audio','image'])
                    if (kw[t].some(k => full.includes(k))) return t;
            }
            return null;
        };
        // A slot already holding a file shows a nearby Remove/Clear/×/✕
        // control — same signal _upload_local_file/_clear_media_slot use.
        // Without this check, a slot some EARLIER step already filled
        // correctly (e.g. a garment/human-image-specific upload) gets blindly
        // overwritten with a generic pick here, since this function has no
        // other way to know it shouldn't touch an already-filled slot.
        //
        // ownScopeLimit fix (2026-07-10, confirmed live on "AI Avatar
        // (multi)"): both isEmpty and the text-scan below used to walk a
        // FIXED number of ancestor levels regardless of what they crossed —
        // once the walk reached a container shared by ALL of this model's 3
        // file slots (well within 6-8 levels), a SIBLING slot's Remove button
        // or label text bled into the current slot's check. After the image
        // slot got filled, isEmpty(audioInput) found the IMAGE's own Remove
        // button at their shared ancestor and wrongly reported the AUDIO slot
        // as already-filled too — so this function silently skipped the
        // still-empty, still-REQUIRED audio slot, fell through to
        // profile_generic's last-resort loop, which (for an I2V model) only
        // ever re-uploads another image, and Create stayed disabled forever
        // with the audio field never touched. Stopping the walk the instant
        // an ancestor contains more than one file input means anything found
        // beyond that point belongs to a sibling, not this slot.
        const ownScopeLimit = el => (SLOT_STOP(el));
        // Confirmed live 2026-07-10 on "Wan Vace 14B (Inpainting)" (2 video
        // slots): this site's video slots use an UNLABELED icon-only remove
        // control (empty textContent, no aria-label) — invisible to the
        // Remove/Clear/×/✕ text match, so isEmpty always said "empty" for an
        // ALREADY-FILLED video slot and every upload kept re-targeting the
        // same slot, leaving a second required video/mask slot untouched.
        // Fixed with a second signal independent of any button having
        // readable text: the "Click to upload" placeholder disappears the
        // instant a real file attaches, so its ABSENCE means filled.
        const isEmpty = i => {
            let el = i.parentElement, scope = el;
            for (let d = 0; d < 8 && el; d++) {
                if (ownScopeLimit(el)) break;
                scope = el;
                el = el.parentElement;
            }
            if (!scope) return true;
            // DEFINITIVE empty signal: the "Click to upload / drag & drop"
            // placeholder is present ONLY when the slot is empty (it's replaced
            // by a thumbnail the instant a file attaches). Check it FIRST —
            // before any remove-button heuristic — because when there's a
            // single file input the scope walk climbs to the whole form, where
            // a stray 'Clear' button (the prompt's Enhance Clear/Sample pair!)
            // would otherwise be misread as this slot's remove control and make
            // an empty slot look filled. Confirmed live 2026-07-16 as the cause
            // of the whole "Could not click Create" cluster (Stable Audio A2A,
            // Pixverse/Wan I2V, LTX LoRA I2V): the upload was SKIPPED because
            // isEmpty wrongly returned false.
            if (!HAS_FILE(i) && /click to upload|drag & drop/i.test(scope.textContent||'')) return true;
            // No placeholder → the slot holds a file. (A visible remove control
            // — incl. the icon-only × some video slots use — confirms it, but
            // the placeholder's absence alone is the reliable signal.)
            return false;
        };
        const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
        return inputs.map((inp, idx) => {
            // Scope text to THIS slot: walk up to the nearest ancestor whose
            // text names supported formats / a file label — that's the slot box,
            // not the neighbouring slot. Same ownScopeLimit boundary as isEmpty.
            let el = inp.parentElement, text = '';
            for (let d = 0; d < 6 && el; d++) {
                if (ownScopeLimit(el)) break;
                const t = el.textContent || '';
                if (/supported format|\\.(jpg|png|mp4|mov|mp3|wav)|(image|video|audio)\\s*file/i.test(t)) { text = t; break; }
                el = el.parentElement;
            }
            // The slot's own heading travels with it, so the caller can ask the schema what
            // this field actually is. Without it the split door can only see `accept`, and
            // `accept` is what put a recording into Qwen's safetensors slot.
            return { idx, type: detect(inp.getAttribute('accept') || '', text), visible: vis(inp),
                     empty: isEmpty(inp), name: FIELD_NAME(inp) };
        });
    }""")


async def _fill_slots_by_accept(page, prefer_speech=False):
    """Fill EACH file slot with a local file matching THAT SPECIFIC slot's own
    required media type, and inject it into THAT slot's own <input> by index.

    Type is detected per slot from, in order: (1) the <input>'s `accept`
    attribute, else (2) the visible 'Supported Formats: …' text in the slot's
    container ('JPG, PNG…' → image, 'MP4, MOV' → video, 'MP3, WAV…' → audio),
    else (3) an 'image/video/audio file' label. This is what makes mixed-input
    models work whose inputs carry NO `accept` attribute — e.g. "Kling Video v3
    [Pro] Motion Control", which has an Image File slot ("JPG, JPEG, PNG, GIF,
    WEBP") AND a Video File slot ("MP4, MOV"). The old code keyed only on the
    accept attribute, found none, and piled BOTH uploads into the first input —
    so a video landed in the image slot and the video slot stayed empty (Create
    disabled). Matching by the slot's visible format text and targeting the
    input by index puts each file where it belongs. Returns True if it uploaded
    at least one file, False if no slot type could be determined (caller then
    does a last-resort type-based upload)."""
    slots = await page.evaluate(_FILL_SLOTS_BY_ACCEPT_JS)
    all_typed = [s for s in (slots or []) if s.get('type')]
    # A SLOT THE SCHEMA SAYS IS NOT MEDIA IS NOT THIS PASS'S BUSINESS — and it is dropped
    # before the per-type counts below, so a form whose only "audio" slot is really a
    # safetensors upload reads as having NO audio slot rather than exactly one.
    _mdl = RUN.platform_name or RUN.model_name
    # ASKED BOTH WAYS. The per-slot question needs a heading the page actually gives the slot,
    # and Qwen's it does not — three guards on that predicate alone, and the recording went in
    # anyway. The model-level question needs nothing from the page at all.
    _not_media = [s for s in all_typed
                  if a_slot_no_file_of_ours_belongs_in(_mdl, s.get('name') or '')]
    if _not_media:
        all_typed = [s for s in all_typed if s not in _not_media]
        for s in _not_media:
            # RECORDED, NOT JUST SKIPPED. A slot this pass declines is filled minutes later by
            # the pre-Create failsafe unless the decision is written down — the mechanism
            # already exists for exactly this (Seed Audio's image came back the same way), and
            # not using it is how Qwen kept receiving a recording through a FOURTH path after
            # three had been shut: "file-fill: slot#0 (audio) took a platform pick via its URL
            # mode".
            if s.get('type'):
                RUN.slots_left_empty_on_purpose.add(s['type'])
            print(f"  slot#{s['idx']} ({s['name']!r}) looks like {s['type']} to the form, but "
                  f"the schema says no file of ours belongs there (not media, or the side this "
                  f"model drops from a pair it cannot send) — left empty rather than uploaded")
    if not all_typed:
        # Genuinely couldn't classify any slot — caller falls back to the
        # last-resort type-based upload, as before.
        return False
    # AND WHAT WE ALREADY PUT THERE OURSELVES, which is not a question for the page.
    #
    # Rife failed every run for weeks with "The start and end images must be the same size",
    # and the reason is four lines of one live log (2026-08-26):
    #
    #     frame-fill: slot#0 <- first_frame.png      the matched 2048x2048 pair, placed
    #     frame-fill: slot#1 <- last_frame.png
    #     slot#1 [image] filled through the split door   ...and immediately overwritten
    #     slot#0 [image] filled through the split door   ...with two unrelated pictures
    #
    # The door fills only slots it believes are empty, and the page told it these were. Why
    # the page said so was not established, and it does not need to be: _SLOT_LOADED is the
    # ground truth for exactly this, described where it is defined as "every slot WE filled
    # for this model", and asking ourselves cannot be wrong about our own actions however
    # the DOM behaves. The principle is already written down beside it — "we KNOW what we
    # uploaded — so ask ourselves, not the page".
    #
    # A slot we recorded and the site then lost is still covered: _populate_all_empty_file_
    # slots runs as the last-resort failsafe at the Create boundary, after all of this.
    _ours = set(_SLOT_LOADED.keys())
    typed = [s for s in all_typed if s.get('empty') and s.get('idx') not in _ours]
    if _ours and len(typed) < len([s for s in all_typed if s.get('empty')]):
        print(f"  split door: leaving slot(s) {sorted(_ours)} alone — an earlier pass filled "
              f"them, and a matched pair must not be broken up")
    if not typed:
        # Every classifiable slot is ALREADY filled (e.g. an earlier general
        # fallback like _fill_tryon_upload_images already uploaded the right
        # content) — report success so the caller's own last-resort fallback
        # doesn't run and clear+overwrite what's already correct.
        return True
    filled_any = False
    # image slots first, so an image upload's crop/bounds dialog is handled
    # before a later video/audio upload in another slot.
    order = {'image': 0, 'video': 1, 'audio': 2}
    # HOW MANY SLOTS OF EACH TYPE THE FORM HAS — the split's picker can only aim by type, so
    # each door is only taken when there is exactly one slot of its type (see the doors).
    _img_slots_on_form = sum(1 for x in all_typed if x.get('type') == 'image')
    _vid_slots_on_form = sum(1 for x in all_typed if x.get('type') == 'video')
    _aud_slots_on_form = sum(1 for x in all_typed if x.get('type') == 'audio')
    for s in sorted(typed, key=lambda s: order.get(s['type'], 9)):
        mtype, idx = s['type'], s['idx']
        # THE DOORS, not hand-picked local files — one per media type, same disease, same
        # cure. Video and audio joined the day after images: their odds functions were whole
        # already, so a single-slot form delegates to them outright (OPEN_DEFECTS §F2, closed).
        if mtype == 'video' and _vid_slots_on_form == 1:
            try:
                if await fill_video_slot_with_the_split(page, idx,
                                                        video_slots_on_form=1):
                    print(f"  slot#{idx} [video] filled through the split door")
                    filled_any = True
                    continue
            except Exception as e:
                print(f"  video split door failed ({str(e)[:60]}) — local pick instead")
        if mtype == 'audio' and _aud_slots_on_form == 1:
            try:
                if await fill_audio_slot_with_the_split(page, idx,
                                                        audio_slots_on_form=1):
                    print(f"  slot#{idx} [audio] filled through the split door")
                    filled_any = True
                    continue
            except Exception as e:
                print(f"  audio split door failed ({str(e)[:60]}) — local pick instead")
        if mtype == 'image':
            # THE DOOR, not a hand-picked local file. This loop is the path every general
            # model's image actually travels, and it was picking from media_upload/images
            # unconditionally — which made the 25/75 split dead code and every queue card's
            # input one of ten local photos. "there is no mistake that you are getting 100%
            # of your uploaded image files from media_upload/images."
            try:
                if await fill_image_slot_with_the_split(page, idx,
                                                        image_slots_on_form=_img_slots_on_form):
                    print(f"  slot#{idx} [image] filled through the split door")
                    filled_any = True
                    continue
            except Exception as e:
                print(f"  split door failed ({str(e)[:60]}) — falling back to the local pick")
            # Route to the upper-body / face / general image pool by model.
            folder, exts = _image_pool_for_model(RUN.model_name), _IMG_EXTS
        elif mtype == 'video':
            # Route to the person-video pool (videos_speech) for body/motion and
            # speech models — the general pool is scenery with no person.
            folder, exts = _video_pool_for_model(RUN.model_name), _VIDEO_EXTS
        else:
            # Audio — route to the curated speech pool for voice-clone / lipsync /
            # ASR / talking-avatar models (they need a clip with real detectable
            # speech), not the general audio pool. Mirrors the image/video routing
            # above; previously this always used the general pool, so speech-slot
            # models got random music and failed "couldn't detect speech".
            folder, exts = _audio_pool_for_model(RUN.model_name), _AUDIO_EXTS
        local = _pick_local_media(folder, exts, media_type=mtype)
        # If a specialised pool (body images / person videos) is empty, fall
        # back to the general pool of that type so the slot still fills.
        if not local and mtype == 'image' and folder != _LOCAL_IMAGES:
            local = _pick_local_media(_LOCAL_IMAGES, exts, media_type=mtype)
        if not local and mtype == 'video' and folder != _LOCAL_VIDEOS:
            local = _pick_local_media(_LOCAL_VIDEOS, exts, media_type=mtype)
        if not local and mtype == 'audio' and folder != _LOCAL_AUDIO:
            local = _pick_local_media(_LOCAL_AUDIO, exts, media_type=mtype)
        if not local:
            continue
        try:
            # A MASK SLOT GETS A MASK, at this door too. Three other paths ask this question and
            # this one did not — and this is the door the video mask models actually come
            # through, which is why Bria - Eraser (Mask) kept being handed an unrelated clip.
            local = await _masks_mod.the_file_this_slot_should_get(page, idx, local)
            if mtype == 'image':
                # Universal image upload (chooser+crop-OK first, set_input_files
                # fallback) — see _upload_image_smart. Handles both the
                # reference/crop widgets and every normal image model.
                await _upload_image_smart(page, idx, local)
            else:
                # A VIDEO IS NOT AN IMAGE-SIZED WAIT. This attached the file, slept 800ms
                # and declared it done — no check that the site ever took it, while the
                # image path beside it waits for the upload to appear on the wire and says
                # "✓ stored" only when it has. A clip is tens of megabytes where a picture
                # is hundreds of kilobytes, so a fixed 800ms is the one duration certain to
                # be wrong, and the run then presses Create against a file the site is still
                # reading. Workflow Utilities (Blend Video) is refused with "We can't
                # process this video. Please upload a video in .mp4 or .mov format" while
                # being handed two genuine H.264 MP4s, which is what an unfinished upload
                # looks like from the far side.
                _w0 = _UPLOAD_TRACKER['writes']
                await page.locator('input[type="file"]').nth(idx).set_input_files(local)
                # Stop the moment the upload starts; wait far longer than a picture needs
                # before giving up on it.
                for _ in range(60):
                    if _UPLOAD_TRACKER['writes'] > _w0:
                        break
                    await page.wait_for_timeout(250)
                if _UPLOAD_TRACKER['writes'] > _w0:
                    await _wait_uploads_idle(page)
                else:
                    # SAID OUT LOUD rather than assumed. The slot may still be fine — some
                    # widgets keep the file locally — but a run that never saw the upload
                    # happen should not report it as though it did.
                    print(f"  local upload -> slot#{idx} [{mtype}]: the file was attached "
                          f"and no upload was seen — submitting anyway, which is worth "
                          f"knowing if the site says it cannot read it")
            # THE PATH TOO. Without it the finished-form mask check has no file to build
            # from and falls back to drawing from the size caption, which knows the
            # dimensions but not the frame RATE — 25fps against a 24fps source, refused as
            # "all array dimensions are consistent".
            record_slot_upload(idx, mtype, local)   # ground truth for the type check
            print(f"  local upload -> slot#{idx} [{mtype}] {_os.path.basename(local)}")
            filled_any = True
        except Exception as e:
            print(f"  typed-slot upload error (slot#{idx}, {mtype}): {e}")
    return filled_any


async def profile_csm_1b(page):
    """CSM 1b (Speech) — fill SPEAKER ID first, then TEXT last.

    Order matters: filling SPEAKER ID triggers a React re-render that resets
    any previously-filled TEXT value. By filling SPEAKER ID first and TEXT last,
    the TEXT value survives to form submission."""
    SKIP_TERMS = ('seed', 'search', 'url', 'email', 'user', 'pass', 'query')

    # Step 1: Fill SPEAKER ID number input first (1–6 are valid speaker IDs).
    # Must happen before TEXT so any React re-render from this field fires first.
    try:
        count = await page.locator('input[type="number"]').count()
        for i in range(count):
            try:
                inp = page.locator('input[type="number"]').nth(i)
                if not await inp.is_visible(timeout=300):
                    continue
                lbl = (await inp.get_attribute('aria-label') or '').lower()
                if 'seed' in lbl:
                    continue
                if 'speaker' in lbl:
                    await inp.click(timeout=1000)
                    await inp.fill(str(random.randint(1, 5)), timeout=1000)
                else:
                    try:
                        mn = int(float(await inp.get_attribute('min') or '0'))
                        mx = int(float(await inp.get_attribute('max') or '100'))
                        await inp.click(timeout=1000)
                        await inp.fill(str(random.randint(max(mn, 1), max(mn + 1, mx))), timeout=1000)
                    except Exception:
                        await inp.fill('1', timeout=1000)
            except Exception:
                pass
    except Exception:
        pass
    await page.wait_for_timeout(150)

    # Step 2: Fill contenteditable elements
    try:
        count = await page.locator('[contenteditable="true"]').count()
        for i in range(count):
            try:
                el = page.locator('[contenteditable="true"]').nth(i)
                if await el.is_visible(timeout=300):
                    await el.click(timeout=1000)
                    await el.fill(_speech_fill_text(), timeout=1000)
            except Exception:
                pass
    except Exception:
        pass

    # Step 3: Fill text inputs
    try:
        count = await page.locator('input[type="text"], input:not([type])').count()
        for i in range(count):
            try:
                inp = page.locator('input[type="text"], input:not([type])').nth(i)
                if not await inp.is_visible(timeout=300):
                    continue
                ph = (await inp.get_attribute('placeholder') or '').lower()
                lbl = (await inp.get_attribute('aria-label') or '').lower()
                info = ph + ' ' + lbl
                if any(t in info for t in SKIP_TERMS):
                    continue
                if info.strip().startswith('https'):
                    continue
                await inp.click(timeout=1000)
                await inp.fill(_speech_fill_text(), timeout=1000)
            except Exception:
                pass
    except Exception:
        pass

    # Step 4: Fill ALL textareas LAST — the scene TEXT field must survive any
    # prior re-renders. click() first to engage React's focus/onChange chain.
    # Use singable phrases: work as spoken word or song depending on the prompt.
    try:
        count = await page.locator('textarea').count()
        for i in range(count):
            try:
                ta = page.locator('textarea').nth(i)
                if await ta.is_visible(timeout=400):
                    await ta.click(timeout=1000)
                    await ta.fill(random.choice(_SINGABLE_PHRASES), timeout=2000)
            except Exception:
                pass
    except Exception:
        pass
    await page.wait_for_timeout(150)

    # FIX: verify each textarea's fill actually stuck — this docstring's own
    # premise (SPEAKER ID's re-render can wipe TEXT) means Step 4 landing
    # before the LAST re-render is still possible even with this ordering,
    # which matched "Validation failed for field 'Scene'" failures in the
    # overnight training run. Re-check and re-fill via a native input-value
    # setter + dispatched input/change events (bypasses React batching
    # issues that a second .fill() could hit the same race on).
    try:
        count = await page.locator('textarea').count()
        for i in range(count):
            try:
                ta = page.locator('textarea').nth(i)
                if not await ta.is_visible(timeout=300):
                    continue
                if (await ta.input_value()).strip():
                    continue
                await ta.evaluate("""(el, val) => {
                    const setter = Object.getOwnPropertyDescriptor(
                        window.HTMLTextAreaElement.prototype, 'value').set;
                    setter.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }""", random.choice(_SINGABLE_PHRASES))
            except Exception:
                pass
    except Exception:
        pass
    await page.wait_for_timeout(150)


async def profile_nano_banana_2(page):
    await select_style(page)
    await fill_prompt(page, 50000)
    await set_seed(page)
    # Number of images: random 1-4
    await click_button_by_text(page, str(rand_int(1, 4)))
    # Aspect ratio: random
    ratios = ["Auto", "Landscape 21:9", "Landscape 16:9", "Landscape 3:2",
              "Landscape 4:3", "Landscape 5:4", "Square 1:1", "Portrait 4:5",
              "Portrait 3:4", "Portrait 2:3", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(ratios))
    # Output format
    await click_button_by_text(page, rand_choice(["Jpeg", "Png", "Webp"]))
    # Safety tolerance 1-6
    await click_button_by_text(page, str(rand_int(1, 6)))
    # Resolution
    await click_button_by_text(page, rand_choice(["0.5K", "1K", "2K", "4K"]))


async def profile_nano_banana_pro_2_edit(page):
    await select_style(page)
    await fill_prompt(page, 50000)
    await set_seed(page)
    await upload_image_from_platform(page)
    await click_button_by_text(page, str(rand_int(1, 4)))
    ratios = ["Auto", "Landscape 21:9", "Landscape 16:9", "Landscape 3:2",
              "Landscape 4:3", "Landscape 5:4", "Square 1:1", "Portrait 4:5",
              "Portrait 3:4", "Portrait 2:3", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(ratios))
    await click_button_by_text(page, rand_choice(["Jpeg", "Png", "Webp"]))
    await click_button_by_text(page, str(rand_int(1, 6)))
    await click_button_by_text(page, rand_choice(["0.5K", "1K", "2K", "4K"]))


async def profile_gpt_image_2(page):
    await select_style(page)
    await fill_prompt(page, 32000)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await click_button_by_text(page, rand_choice(["Low", "Medium", "High"]))
    # Count radios have aria-label "Generate N images" (confirmed via playwright codegen)
    await click_button_by_text(page, rand_choice(
        ["Generate 1 image", "Generate 2 images", "Generate 3 images", "Generate 4 images"]))
    await click_button_by_text(page, rand_choice(["Jpeg", "Png", "Webp"]))


async def profile_gpt_image_2_edit(page):
    await select_style(page)
    await upload_image_from_platform(page)
    await fill_prompt(page, 32000)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await click_button_by_text(page, rand_choice(["Low", "Medium", "High"]))
    await click_button_by_text(page, rand_choice(["Jpeg", "Png", "Webp"]))


async def profile_nano_banana_pro(page):
    await select_style(page)
    await fill_prompt(page, 5000)
    ratios = ["Auto", "Landscape 21:9", "Landscape 16:9", "Landscape 3:2",
              "Landscape 4:3", "Landscape 5:4", "Square 1:1", "Portrait 4:5",
              "Portrait 3:4", "Portrait 2:3", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(ratios))
    await click_button_by_text(page, rand_choice(["Jpeg", "Png", "Webp"]))
    await click_button_by_text(page, rand_choice(["1K", "2K", "4K"]))
    await click_button_by_text(page, str(rand_int(1, 4)))


async def profile_flux_schnell(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await set_slider(page, "Num Inference Steps", rand_int(1, 12), 1, 12)
    await set_seed(page)
    await click_button_by_text(page, str(rand_int(1, 4)))


async def profile_flux_dev(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await set_slider(page, "Num Inference Steps", rand_int(1, 50), 1, 50)
    await set_seed(page)
    await set_slider(page, "Guidance Scale", rand_float(1, 20), 1, 20)
    await click_button_by_text(page, str(rand_int(1, 4)))
    await click_button_by_text(page, rand_choice(["Jpeg", "Png"]))
    await click_button_by_text(page, rand_choice(["None", "Regular", "High"]))


async def profile_kling_v3(page):
    # Verified from live scan: buttons are Enhance, Auto, Landscape16:9, Square1:1,
    # Portrait9:16 (no Duration dropdown, no Intelligent button on this model).
    await fill_prompt(page, 2500)
    ratios = ["Auto", "Landscape16:9", "Square1:1", "Portrait9:16"]
    await click_button_by_text(page, rand_choice(ratios))
    await set_slider(page, "CFG Scale", rand_float(0, 1), 0, 1)


async def profile_nano_banana(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    await click_button_by_text(page, str(rand_int(1, 4)))


async def profile_seedance_2(page):
    # Seedance 2.0 Reference To Video: image + video + audio slots (all optional).
    # Rule: always upload exactly one visual reference — randomly image or video.
    # Audio is excluded (model is reference-to-video, not audio-driven).
    # Never upload both at once — the video clear-slot loop would erase the image.
    await select_style(page)
    await fill_prompt(page, 1000)
    if random.random() < 0.5:
        await upload_image_from_platform(page)
    else:
        await select_video_from_platform(page)
    await click_button_by_text(page, rand_choice(["480p", "720p"]))
    ratios = ["Auto", "Landscape21:9", "Landscape16:9", "Landscape4:3",
              "Square1:1", "Portrait3:4", "Portrait9:16"]
    await click_button_by_text(page, rand_choice(ratios))
    await set_seed(page)


async def profile_seedream_v45_edit(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    await upload_image_from_platform(page)
    # Scan-verified button text (no spaces between number and colon/ratio)
    sizes = ["Auto", "Landscape16:9", "Landscape4:3", "Square1:1", "Portrait3:4", "Portrait9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await set_seed(page)


async def profile_flux_2_pro(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await set_seed(page)
    await click_button_by_text(page, rand_choice(["Jpeg", "Png"]))


async def profile_flux_pro_v11(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await set_seed(page)
    await click_button_by_text(page, str(rand_int(1, 4)))
    await click_button_by_text(page, str(rand_int(1, 5)))  # Safety tolerance
    await click_button_by_text(page, rand_choice(["Jpeg", "Png"]))


async def profile_flux_pro_kontext(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    await upload_image_from_platform(page)
    await set_seed(page)
    await set_slider(page, "Guidance Scale", rand_float(1, 20), 1, 20)
    await click_button_by_text(page, str(rand_int(1, 4)))
    await click_button_by_text(page, str(rand_int(1, 6)))  # Safety tolerance
    await click_button_by_text(page, rand_choice(["Jpeg", "Png"]))
    ratios = ["Auto", "Landscape 21:9", "Landscape 16:9", "Landscape 3:2",
              "Landscape 4:3", "Square 1:1", "Portrait 3:4", "Portrait 2:3",
              "Portrait 9:16", "Portrait 9:21"]
    await click_button_by_text(page, rand_choice(ratios))


async def profile_kling_v25_turbo(page):
    await select_style(page)
    await fill_prompt(page, 2500)
    await upload_image_from_platform(page)
    # FIX: the "AI Avatar" variants under this same profile need a SECOND
    # required upload — an audio track to drive the animation — that this
    # profile never touched. Confirmed via cached model_requirements.json
    # scan data for 'Kling Video v1 - AI Avatar [Standard]': file_slots =
    # [Image File (required), Audio File (required)]. Every other model on
    # this profile only has the image slot, so this is a no-op for them —
    # _has_unfilled_required_media_slot only fires when the page itself
    # still shows a required, unfilled Browse button after the image upload.
    if await _has_unfilled_required_media_slot(page):
        await select_audio_from_platform(page)
    await click_button_by_text(page, rand_choice(["5s", "10s"]))
    await set_slider(page, "CFG Scale", rand_float(0, 1), 0, 1)


async def profile_seedvr_upscale(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    await upload_image_from_platform(page)
    await click_button_by_text(page, rand_choice(["Target", "Factor"]))
    await set_slider(page, "Upscale Factor", rand_float(1, 3), 1, 3)
    await click_button_by_text(page, rand_choice(["720p", "1080p", "1440p", "2160p"]))
    await set_seed(page)
    await set_slider(page, "Noise Scale", rand_float(0, 1), 0, 1)
    await click_button_by_text(page, rand_choice(["Png", "Jpg", "Webp"]))


async def profile_flux_lora_t2i(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await set_slider(page, "Guidance Scale", rand_float(0, 20), 0, 20)
    await set_slider(page, "Num Inference Steps", rand_int(1, 50), 1, 50)
    await click_button_by_text(page, rand_choice(["None", "Regular"]))
    await set_seed(page)
    await click_button_by_text(page, rand_choice(["Png", "Jpeg", "Webp"]))
    await click_button_by_text(page, str(rand_int(1, 4)))
    await set_slider(page, "LoRA Scale", rand_float(0, 2), 0, 2)


async def profile_flux_lora_edit(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    await upload_image_from_platform(page)
    await set_slider(page, "Guidance Scale", rand_float(0, 20), 0, 20)
    await set_seed(page)
    await set_slider(page, "Number of Inference Steps", rand_int(4, 50), 4, 50)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await click_button_by_text(page, str(rand_int(1, 4)))
    await click_button_by_text(page, rand_choice(["None", "Regular", "High"]))
    await click_button_by_text(page, rand_choice(["Png", "Jpeg", "Webp"]))


async def profile_flux_lora_i2i(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    await upload_image_from_platform(page)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await set_slider(page, "Guidance Scale", rand_float(0, 20), 0, 20)
    await set_slider(page, "Num Inference Steps", rand_int(1, 50), 1, 50)
    await click_button_by_text(page, rand_choice(["None", "Regular"]))
    await set_seed(page)
    await click_button_by_text(page, rand_choice(["Png", "Jpeg", "Webp"]))
    await click_button_by_text(page, str(rand_int(1, 4)))
    await set_slider(page, "LoRA Scale", rand_float(0, 2), 0, 2)


async def profile_flux_lora_multiple_angles(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    await upload_image_from_platform(page)
    await click_button_by_text(page, '1')  # always 1 output — multiple outputs multiply generation time
    await set_slider(page, "Horizontal Angle", rand_float(0, 360), 0, 360)
    await set_slider(page, "Vertical Angle", rand_float(0, 60), 0, 60)
    await set_slider(page, "Zoom", rand_float(0, 10), 0, 10)
    sizes = ["Auto", "Landscape 16:9", "Landscape 4:3", "Square HD 1:1",
             "Square 1:1", "Portrait 3:4", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(sizes))
    await set_slider(page, "Guidance Scale", rand_float(0, 20), 0, 20)
    await set_slider(page, "Num Inference Steps", rand_int(1, 50), 1, 50)
    await click_button_by_text(page, rand_choice(["None", "Regular"]))
    await set_seed(page)
    await click_button_by_text(page, rand_choice(["Png", "Jpeg", "Webp"]))
    await set_slider(page, "LoRA Scale", rand_float(0, 2), 0, 2)


async def profile_flux_pro_v11_ultra(page):
    await select_style(page)
    await fill_prompt(page, 1000)
    await set_seed(page)
    await click_button_by_text(page, str(rand_int(1, 4)))
    await click_button_by_text(page, str(rand_int(1, 5)))  # Safety tolerance
    await click_button_by_text(page, rand_choice(["Jpeg", "Png"]))
    ratios = ["Auto", "Landscape 21:9", "Landscape 16:9", "Landscape 3:2",
              "Landscape 4:3", "Square 1:1", "Portrait 3:4", "Portrait 2:3",
              "Portrait 9:16", "Portrait 9:21"]
    await click_button_by_text(page, rand_choice(ratios))


async def profile_birefnet_v2(page):
    # BiRefNet requires a direct LOCAL file upload — the platform picker doesn't
    # satisfy its required input and Create stays disabled.
    #
    # DO NOT hardcode the media type: this family ships BOTH an IMAGE
    # background-remover ("Background removal : Seg" — accepts JPG/PNG/GIF/WEBP)
    # and a VIDEO matte model under near-identical names. The old code always
    # uploaded a video, so the image variant got a .mp4 → "Unsupported file
    # type. Supported formats: JPG, JPEG, PNG, GIF, WEBP." → Create disabled →
    # 3 wasted retries → fail. Detect the slot's advertised type and upload the
    # matching kind instead.
    mtype = await _upload_local_matching_slot(page, fallback='image')
    if not mtype:
        print("  birefnet_v2: local upload failed, falling back to platform")
        # Fall back to the platform picker of the detected type (typed picker
        # won't hand a wrong-type file to the slot — see _click_random_item).
        detected = await _detect_slot_media_type(page) or 'image'
        if detected == 'video':
            await select_video_from_platform(page)
        else:
            await upload_image_from_platform(page)


async def profile_xai_grok(page):
    await select_style(page, style="Auto")  # force no-style to avoid user image style references
    await fill_prompt(page, 2000)
    await click_button_by_text(page, str(rand_int(1, 4)))
    ratios = ["Auto", "Landscape 20:9", "Landscape 16:9", "Landscape 3:2",
              "Landscape 4:3", "Square 1:1", "Portrait 3:4", "Portrait 2:3",
              "Portrait 9:16", "Portrait 5:9", "Portrait 9:19", "Portrait 9:20"]
    await click_button_by_text(page, rand_choice(ratios))
    await click_button_by_text(page, rand_choice(["Jpeg", "Png", "Webp"]))


async def profile_bria_bg_remove(page):
    """Shared by Bria (Background removal) — genuinely one image slot —,
    Bria - Genfill v2, which actually has TWO required image slots (base
    image + mask), verified live: the same class of bug as Wan Vace 14B
    (Inpainting)'s two video slots, and Bria (Product shot). Rather than a
    name-based special case (which wouldn't generalize to any other Bria
    variant shaped the same way), this counts the REAL number of empty
    image-accepting file inputs on the page and fills all of them.

    Bria (Product shot) is the one variant where content SPECIFICITY
    matters (an isolated product photo, not just any image) — this always
    goes through the platform picker otherwise, which _image_pool_for_model's
    product-shot routing (_PRODUCT_MODEL_RE) can never reach since that's
    only consulted by the generic local/platform upload paths. Checked here
    directly instead."""
    await select_style(page)
    await fill_prompt(page, 1000)

    image_slot_count = await page.evaluate("""() => {
        return Array.from(document.querySelectorAll('input[type="file"]')).filter(i => {
            const accept = (i.getAttribute('accept') || '').toLowerCase();
            return accept.includes('.jpg') || accept.includes('.png') || accept.includes('image');
        }).length;
    }""")

    local_product = None
    if RUN.model_name and _PRODUCT_MODEL_RE.search(RUN.model_name):
        local_product = _pick_local_media(_LOCAL_IMAGES_PRODUCT, _IMG_EXTS, media_type='image')

    if local_product:
        await place_file_in_slot(page, 0, local_product)
        await page.wait_for_timeout(800)
        await _handle_image_bounds_dialog(page)
        await _dismiss_file_preview_modal(page)
    else:
        await upload_image_from_platform(page)
    for _ in range(max(0, image_slot_count - 1)):
        await upload_image_from_platform(page, clear_existing=False)


async def profile_kling_v26_pro(page):
    await select_style(page)
    await fill_prompt(page, 2500)
    await click_button_by_text(page, rand_choice(["5s", "10s"]))
    ratios = ["Auto", "Landscape 16:9", "Square 1:1", "Portrait 9:16"]
    await click_button_by_text(page, rand_choice(ratios))
    await set_slider(page, "CFG Scale", rand_float(0, 1), 0, 1)


async def profile_kling_image_v3(page):
    if random.random() < 0.5:
        await click_button_by_text(page, "Sample")
        await page.wait_for_timeout(150)
    else:
        await fill_prompt(page, 2500)
    await click_button_by_text(page, rand_choice(["1K", "2K"]))
    await click_button_by_text(page, rand_choice(["Jpeg", "Png", "Webp"]))


async def profile_z_image_turbo(page):
    if random.random() < 0.5:
        await click_button_by_text(page, "Sample")
        await page.wait_for_timeout(150)
    else:
        await fill_prompt(page, 1000)
    await click_button_by_text(page, "Auto")  # seed mode — keeps seed randomized each run
    await click_button_by_text(page, rand_choice(["Jpeg", "Png", "Webp"]))
    await click_button_by_text(page, rand_choice(["None", "Regular", "High"]))


async def _grow_repeating_image_group(page):
    """Press 'Add another Image Files' until the repeating group holds four views."""
    # A REPEATING IMAGE GROUP IS GROWN TO ITS VIEWS FIRST. Tripo3d h3.1 (Multi-view)'s real
    # form is not eight named slots — that was a probe mis-selecting Hunyuan-3d v3.1 [Pro]
    # Image (the phantom-selection trap this project has already documented twice). It is
    # "Image Files" with "Item #1" and an "Add another …" button: the repeating-group shape,
    # whose items do not exist in the DOM until added. The schema wants 2-4 views with front
    # required; one item means one view, and the site refuses with 'Validation failed for
    # field "Image Urls"' — which it did, three runs straight, while every fix aimed at slot
    # detection. Clicked BY COORDINATE, because React swallows a synthetic .click() on these
    # Add buttons (measured 2026-07-21; same reason click_create clicks by coordinate).
    try:
        for _press in range(3):                      # 1 item exists; 3 presses reach 4 views
            _add = await page.evaluate(with_slot_stop("""() => {
                VIS_DECL
                const b = [...document.querySelectorAll('button[aria-label^="Add another "]')]
                    .find(x => vis(x) && /image/i.test(x.getAttribute('aria-label') || ''));
                if (!b) return null;
                const r = b.getBoundingClientRect();
                return {x: r.left + r.width / 2, y: r.top + r.height / 2,
                        label: b.getAttribute('aria-label')};
            }"""))
            if not _add:
                break
            await page.mouse.click(_add['x'], _add['y'])
            await page.wait_for_timeout(600)
            print(f"  Hunyuan3d: pressed '{_add['label']}' — growing the view list "
                  f"({_press + 2} of 4)")
    except Exception as _e:
        print(f"  Hunyuan3d: could not grow the image group ({str(_e)[:60]})")



async def _wait_for_the_form_to_hold_still(page):
    """Two consecutive matching file-input counts, or six seconds — see the note."""
    # THE FORM IS COUNTED ONLY ONCE IT HOLDS STILL. The run's walk kept finding ONE slot on a
    # form that holds EIGHT — while a probe of the same page, which waits a few seconds before
    # looking, found all eight every time. The difference is the moment of looking: the profile
    # runs immediately after model selection, mid-remount, and everything downstream (the
    # Browse-button walk, the input-count authority, the reveal pass) inherited that one-input
    # snapshot. Three separate 'fixes' were aimed at downstream symptoms before the moment of
    # looking was the problem. Two consecutive matching counts, or six seconds, whichever first.
    try:
        _prev = -1
        for _ in range(12):
            _n = await page.evaluate(
                '() => document.querySelectorAll(\'input[type="file"]\').length')
            if _n > 0 and _n == _prev:
                break
            _prev = _n
            await page.wait_for_timeout(500)
    except Exception:
        pass



async def _feed_the_form_that_grows(page, ref_dir, used_images, _targeted_inputs):
    """The progressive-reveal tail — see the note inside for the measurement."""
    # THE FORM THAT GROWS AS IT IS FED. Tripo3d h3.1 (Multi-view) holds ONE file input when
    # the profile arrives and reveals the next view's input after each upload — measured on
    # the retry run of 22 August: the walk honestly said "found 1 Browse-button slots", one
    # front view went up, and the site refused with 'Validation failed for field "Image
    # Urls"' because its own schema wants 2-4 views. (An earlier probe saw all eight inputs
    # at once and mis-set the premise: the site had RESTORED a remembered form state into
    # that probe's session — the fresh form starts at one.)
    #
    # So after the slots that were visible are filled, the count is asked again, and any
    # newly revealed empty image input gets the next angle — up to the four views the schema
    # documents (front/left/back/right is full coverage), never more.
    try:
        _given = set(used_images)
        for _round in range(4):
            if len(_given) >= 4:
                break
            _empties = await page.evaluate(with_slot_stop("""() => {
                VIS_DECL
                const out = [];
                Array.from(document.querySelectorAll('input[type="file"]')).forEach((i, idx) => {
                    const acc = (i.getAttribute('accept') || '').toLowerCase();
                    const isImg = !acc || /image|png|jpe?g|webp/.test(acc);
                    const held = i.files && i.files.length;
                    if (isImg && !held) out.push(idx);
                });
                return out;
            }"""))
            _fresh = [img for img in _MULTIVIEW_PRIORITY if img not in _given]
            if not _empties or not _fresh:
                break
            _empties = [i for i in _empties if i not in _targeted_inputs]
            _newly = 0
            for _idx, _img in zip(_empties, _fresh):
                if len(_given) >= 4:
                    break
                print(f"    revealed slot [{_idx}] → {_img} [progressive]")
                if await _upload_ref_image_by_idx(page, _img, ref_dir, _idx, False):
                    _given.add(_img)
                    _targeted_inputs.add(_idx)
                    _newly += 1
            if not _newly:
                break
            await page.wait_for_timeout(700)
    except Exception as _e:
        print(f"  Hunyuan3d: progressive-reveal pass stopped ({str(_e)[:60]})")



async def _walk_the_browse_slots(page):
    """Each visible Browse button with its label and Required flag — the slot walk."""
    return await page.evaluate(with_slot_stop("""() => {
        const browseBtns = Array.from(document.querySelectorAll('button'))
            .filter(b => VISIBLE(b) && /browse/i.test(b.textContent));

        // Stop the climb the instant a container holds MORE THAN ONE Browse
        // button — this profile's slots are keyed on Browse buttons, not
        // file inputs, so that's the equivalent "left this slot's own
        // scope" signal (confirmed live 2026-07-10 the analogous file-input
        // version of this bug misattributed a sibling slot's label/required
        // state once the walk reached a shared multi-slot container).
        %s
        return browseBtns.map((btn, idx) => {
            let label = '';
            let required = false;
            let container = btn.parentElement;
            for (let i = 0; i < 14; i++) {
                if (!container) break;
                if (browseCountIn(container) > 1) break;
                // The SHARED rule — see _REQUIRED_MARKER_JS in oa_upload. 14 here is a
                // LABEL-search budget, not a Required-search one: this loop exits on
                // `if (label) break` and picks Required up as a by-product, and the
                // all-caps section header it is really after sits higher up than the
                // Required chip. That is why the two live callers pass different ceilings,
                // and why flattening them to one number would be a regression either way.
                if (!required) required = hasRequiredIn(container);
                if (!label) {
                    // Direct children first (fastest), then shallow descendants
                    const candidates = [
                        ...Array.from(container.children),
                        ...Array.from(container.querySelectorAll(':scope > * > *')),
                    ];
                    const lbl = candidates.find(el =>
                        /^[A-Z][A-Z0-9 ]{1,}(?:FILE|IMAGE|VIEW|PHOTO|PICTURE)$/.test(
                            el.textContent.trim()
                        )
                    );
                    if (lbl) label = lbl.textContent.trim();
                }
                if (label) break;
                container = container.parentElement;
            }
            return { idx, label, required };
        });
    }""" % _REQUIRED_MARKER_JS))



async def profile_hunyuan3d_multiview(page):
    """Hunyuan3d v2 (Multi-view) — uploads reference images to each labeled slot.

    Strategy:
      1. For each slot, fuzzy-match the label (exact dict → keyword fallback).
      2. Slots with no keyword match are queued and assigned from _MULTIVIEW_PRIORITY
         in order, so a model with 3 generic slots gets front/back/left.
      3. Each assigned image is tracked so no two slots get the same file.
      4. If a reference image file is missing and the slot is Required, fall back
         to the platform file browser. Optional slots with no file are skipped.
    """
    _base_ref = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "reference_images")
    if not _os.path.isdir(_base_ref):
        print("  Hunyuan3d: reference_images/ missing — falling back to platform browser")
        await upload_image_from_platform(page)
        return
    _sets = [d for d in _os.listdir(_base_ref) if _os.path.isdir(_os.path.join(_base_ref, d))]
    ref_dir = _os.path.join(_base_ref, random.choice(_sets)) if _sets else _base_ref

    await select_style(page)
    await fill_prompt(page, 1000)

    await _grow_repeating_image_group(page)

    await _wait_for_the_form_to_hold_still(page)

    # ── Multi-file dropzone fast path ─────────────────────────────────────────
    # Several multi-view models (Meshy v6 (Multi Image), Tripo3d (Multi-view),
    # ReconViaGen) expose ONE file input that accepts many images at once — the
    # "Image Files" (plural) dropzone — rather than one labeled slot per view.
    # For those, push a batch of DISTINCT angle images in a single
    # set_input_files() call so the model gets genuine multi-view coverage
    # (front/back/left/right) instead of a single front shot. If this input
    # weren't multi-file, the per-slot loop below handles it as one slot.
    inputs_info = await page.evaluate("""() =>
        Array.from(document.querySelectorAll('input[type="file"]'))
            .map(i => ({ multiple: !!i.multiple }))""")
    browse_count = await page.evaluate(with_slot_stop("""() =>
        Array.from(document.querySelectorAll('button'))
            .filter(b => VISIBLE(b) && /browse/i.test(b.textContent)).length"""))
    if len(inputs_info) == 1 and inputs_info[0].get('multiple') and browse_count <= 1:
        batch = []
        for _img in _MULTIVIEW_PRIORITY:
            _p = _resolve_ref_image_path(ref_dir, _img)
            if _p:
                batch.append(_p)
            if len(batch) >= 4:   # front/back/left/right is ample multi-view coverage
                break
        if batch:
            print(f"  Hunyuan3d: single multi-file dropzone → batch uploading {len(batch)} view(s)")
            try:
                # MULTI-FILE into ONE dropzone — recorded as slot 0, which is what
                # `.first` resolves to. Every angle lands in the same slot, so one record is
                # the right number: the point is that the slot is no longer empty.
                await place_file_in_slot(page, 0, batch)
                await page.wait_for_timeout(700)
                # A crop/bounds editor can pop once per image — clear a few rounds.
                for _ in range(len(batch) + 1):
                    await _handle_image_bounds_dialog(page)
                    await _dismiss_file_preview_modal(page)
                    await page.wait_for_timeout(150)
                return
            except Exception as _e:
                print(f"  Hunyuan3d: batch upload failed ({_e}) — falling back to per-slot logic")

    # Discover all Browse buttons: label (all-caps section header) + required status.
    # Regex extended to match FILE, IMAGE, VIEW, PHOTO, PICTURE so labels like
    # "FRONT VIEW" and "REFERENCE PHOTO" are captured in addition to the usual forms.
    slot_data = await _walk_the_browse_slots(page)

    print(f"  Hunyuan3d: found {len(slot_data)} Browse-button slots")

    # Fallback for models whose slots are plain file-input areas (no Browse button),
    # e.g. Meshy v5 (Multi) — AND for the form whose Browse detector goes half-blind.
    #
    # MEASURED ON THE VERIFICATION RUN OF 22 AUGUST: Tripo3d h3.1 (Multi-view)'s form holds
    # EIGHT single-image file inputs (front/back/left/right/top/bottom/left-front/right-front,
    # read off the live DOM), the model's own schema takes 2-4 images with front required —
    # and this profile's Browse-button walk saw ONE slot, uploaded one front view, and the
    # site refused the lot: 'Validation failed for field "Image Urls"'. Too FEW, not too many.
    # The Browse buttons for the later views are not visible where the walk looks, but the
    # file INPUTS are real and set_input_files works on them regardless of visibility.
    #
    # So the input count is the authority: when the Browse walk found fewer slots than the
    # form has inputs, the inputs are filled directly, in _MULTIVIEW_PRIORITY order, capped at
    # the four views the schema documents (front/left/back/right is full coverage).
    input_count = await page.evaluate("""() =>
        document.querySelectorAll('input[type="file"]').length""")
    if len(slot_data) < min(input_count, 4):
        print(f"  Hunyuan3d: Browse walk saw {len(slot_data)} slot(s) but the form has "
              f"{input_count} file input(s) — filling the inputs directly")
        slot_data = [{'idx': i, 'label': '', 'required': i == 0}
                     for i in range(min(input_count, 4))]

    used_images = set()
    _targeted_inputs = set()   # input indexes this run has already fed — the reveal pass must
                               # never re-stuff one (a chooser-widget upload leaves input.files
                               # empty, so 'empty' cannot be trusted for slots we already fed)
    unmatched_slots = []  # (idx, is_required) for slots with no keyword match

    # NO MORE THAN FOUR VIEWS, and it is the SITE'S number, not ours. Measured on Tripo3d h3.1
    # (Multi-view), 21 August: the form offers EIGHT single-image slots (front, back, left,
    # right, top, bottom, left front, right front — read off the live form), while the model's
    # own published rule says "2 to 4 image URLs of the same object from different angles.
    # Order: [front, left, back, right]. Front view is required." This loop filled everything
    # it saw, sent eight, and the site refused the lot: 'Validation failed for field "Image
    # Urls"'. So REQUIRED slots are always filled, and optional ones only while the total is
    # under four — the exact coverage the priority list prefers anyway. A model whose form
    # offers more optional views than its own validator accepts is the situation this guards.
    _MAX_VIEWS = 4
    _views_filled = 0

    for slot in slot_data:
        label = slot.get('label', '').strip()
        is_required = slot.get('required', False)
        idx = slot.get('idx', 0)

        # Exact dict lookup first, then fuzzy keyword fallback
        _key = label.upper()
        if _key in _SLOT_TO_IMAGE:
            image_name = _SLOT_TO_IMAGE[_key]
        else:
            image_name = _match_slot_to_image(label)

        if image_name and not is_required and _views_filled >= _MAX_VIEWS:
            print(f"    Slot [{idx}] '{label}' required=False → skipped (the model takes at "
                  f"most {_MAX_VIEWS} views, {_views_filled} already given)")
            continue
        if image_name and image_name not in used_images:
            print(f"    Slot [{idx}] '{label}' required={is_required} → {image_name}")
            used_images.add(image_name)
            ok = await _upload_ref_image_by_idx(page, image_name, ref_dir, idx, is_required)
            _targeted_inputs.add(idx)
            print(f"      → {'ok' if ok else 'failed'}")
            if ok:
                _views_filled += 1
        else:
            reason = 'already used' if (image_name and image_name in used_images) else 'no match'
            print(f"    Slot [{idx}] '{label}' required={is_required} → deferred ({reason})")
            unmatched_slots.append((idx, is_required))

    # Assign priority images to deferred/unmatched slots in order
    remaining_images = [img for img in _MULTIVIEW_PRIORITY if img not in used_images]
    _next_priority = 0
    for (idx, is_required) in unmatched_slots:
        if not is_required and _views_filled >= _MAX_VIEWS:
            print(f"    Slot [{idx}] (unmatched) required=False → skipped (the model takes at "
                  f"most {_MAX_VIEWS} views, {_views_filled} already given)")
            continue
        if _next_priority < len(remaining_images):
            image_name = remaining_images[_next_priority]
            _next_priority += 1
            used_images.add(image_name)
            print(f"    Slot [{idx}] (unmatched) required={is_required} → {image_name} [priority]")
            ok = await _upload_ref_image_by_idx(page, image_name, ref_dir, idx, is_required)
            _targeted_inputs.add(idx)
            print(f"      → {'ok' if ok else 'failed'}")
            if ok:
                _views_filled += 1
        elif is_required:
            # Ran out of reference images — use platform browser for required slots
            print(f"    Slot [{idx}] (no ref image left) required=True → platform browser")
            await _upload_to_browse_button_nth(page, idx)

    await _feed_the_form_that_grows(page, ref_dir, used_images, _targeted_inputs)

async def profile_hyper3d_rodin(page):
    """Hyper3d - Rodin v2 — single image input, no seed field.

    Shared with any other single-image I23D model the classifier routes here
    (Meshy, Tripo3d, Trellis, Hunyuan-3d, etc. — see profile_classifier.py's
    'hunyuan' in n / mt == 'I23D' rules), which is too broad for one variant:
    Hunyuan3d V3 (Sketch-to-3d) matches purely on name ('hunyuan' + '3d') but
    needs a SKETCH/line-art image, not the multi-view dragon photo reference
    set below — confirmed live 2026-07-10 this profile was uploading the
    dragon reference into its "Input Image File" slot, wrong content for a
    field whose own description literally says "sketch or line art image."
    Checked first so it can't be shadowed by the reference-image fallback."""
    await select_style(page)
    await fill_prompt(page, 1000)
    if RUN.model_name and _SKETCH_MODEL_RE.search(RUN.model_name):
        local_sketch = _pick_local_media(_LOCAL_IMAGES_SKETCH, _IMG_EXTS, media_type='image')
        if local_sketch:
            filled = await _upload_local_file(page, local_sketch, 'image')
            if filled:
                return
            print("  hyper3d_rodin: sketch model but local upload failed — falling back to platform browser")
        else:
            print("  hyper3d_rodin: sketch model but images_sketch/ is empty — falling back to platform browser")
        await upload_image_from_platform(page)
        return
    _base_ref = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "reference_images")
    if not _os.path.isdir(_base_ref):
        print("  Hyper3d: reference_images/ missing — falling back to platform browser")
        await upload_image_from_platform(page)
        return
    # Only consider sets that actually have a front.jpg on disk right now — reference
    # images may be mid-regeneration, so some sets can be temporarily incomplete.
    # Uploading from a complete local set (set_input_files) avoids the platform-URL
    # path that triggers "We couldn't access or download your file" server errors.
    _sets = [d for d in _os.listdir(_base_ref)
             if _os.path.isdir(_os.path.join(_base_ref, d))
             and _resolve_ref_image_path(_os.path.join(_base_ref, d), "front.jpg") is not None]
    random.shuffle(_sets)
    uploaded = False
    # Cap at 2 tries, not every set on disk: a failure here means the slot's
    # label/container couldn't be found or clicked at all — that's structural
    # (same DOM lookup every time), not image-specific, so cycling through
    # all N sets just repeats the same doomed ~5s timeout N times for nothing
    # (confirmed live 2026-07-10: 10 sets -> 10 identical failures -> ~50s
    # wasted before falling through to the platform-browser fallback anyway).
    for _name in _sets[:2]:
        ref_dir = _os.path.join(_base_ref, _name)
        if await upload_reference_image_to_slot(page, "INPUT IMAGE FILE", ref_dir):
            uploaded = True
            break
    if not uploaded:
        print("  hyper3d_rodin: no usable local reference set — falling back to platform browser")
        await upload_image_from_platform(page)


async def profile_qwen_image_v2(page):
    """Qwen Image v2 [Pro] — T2I with negative prompt, "Select X aspect ratio" buttons.

    Confirmed via codegen:
    - Prompt: textarea role="textbox" placeholder="Enter your prompt here..."
    - Negative prompt: separate textarea placeholder="low resolution, error, worst"
    - Aspect ratio: buttons with aria-label "Select X aspect ratio"
    - Count: radio "Generate N images" (same pattern as GPT Image v2)
    - Format: radio Webp / Jpeg / Png
    - Seed: "Randomize seed" button
    """
    await select_style(page)
    await fill_prompt(page, 50000)

    # Negative prompt — leave the model's default or use our standard set
    try:
        neg = page.get_by_role("textbox", name="low resolution, error, worst")
        if await neg.count() > 0:
            await neg.fill(rand_choice(NEGATIVE_PROMPTS), timeout=3000)
    except Exception:
        pass

    # Aspect ratio — full aria-label format confirmed via codegen
    ratios = [
        "Select Auto aspect ratio",
        "Select Square (HD) 1:1 aspect ratio",
        "Select Landscape 4:3 aspect ratio",
        "Select Landscape 16:9 aspect ratio",
        "Select Square 1:1 aspect ratio",
        "Select Portrait 3:4 aspect ratio",
        "Select Portrait 9:16 aspect ratio",
    ]
    await click_button_by_text(page, rand_choice(ratios))

    # Image count
    await click_button_by_text(page, rand_choice([
        "Generate 1 image", "Generate 2 images", "Generate 3 images", "Generate 4 images"
    ]))

    # Output format
    await click_button_by_text(page, rand_choice(["Webp", "Jpeg", "Png"]))

    # Seed: randomize each run
    try:
        rand_btn = page.get_by_role("button", name="Randomize seed")
        if await rand_btn.count() > 0:
            await rand_btn.click(timeout=2000)
    except Exception:
        pass


async def profile_wan_v2v(page):
    """Wan v2.2 V2V models (Animate:Replace, Vace Fun Pose) — video + reference image.
    Some variants (e.g. Wan Vace 14B (Inpainting)) actually need TWO video
    inputs instead of one video + a reference image — verified live: it has 2
    file inputs accepting .mp4/.mov plus 1 accepting images, and the image
    slot is optional while the second video slot is required. Rather than
    special-casing "(Inpainting)" by name (which wouldn't generalize to any
    other Wan variant shaped the same way), this counts the REAL number of
    empty video-accepting file inputs on the page and fills all of them.

    Prompt strategy: 50% use the platform Sample button (mimics real user behavior),
    50% use our own V2V prompt bank. Both produce valid prompts.

    Video selection: reads the model's max-duration hint from the UI and picks the
    shortest fitting video from the platform library.

    Reference image: uploaded from the platform Generated Media library (only
    when the model actually has a separate image slot).
    """
    # Prompt: 50% platform Sample, 50% our own prompt
    if random.random() < 0.5:
        await click_button_by_text(page, "Sample")
        await page.wait_for_timeout(400)
    else:
        await fill_prompt(page, 1000)

    await select_style(page)

    video_slot_count = await page.evaluate("""() => {
        return Array.from(document.querySelectorAll('input[type="file"]')).filter(i => {
            const accept = (i.getAttribute('accept') || '').toLowerCase();
            return accept.includes('.mp4') || accept.includes('.mov') || accept.includes('video');
        }).length;
    }""")

    # Video input(s) — auto-detects which Browse button opens the video browser.
    # First call clears+fills the first slot as usual; any additional real
    # video slots get filled WITHOUT clearing what's already there.
    await select_video_from_platform(page)
    for _ in range(max(0, video_slot_count - 1)):
        await select_video_from_platform(page, clear_existing=False)

    has_image_slot = await page.evaluate("""() => {
        return Array.from(document.querySelectorAll('input[type="file"]')).some(i => {
            const accept = (i.getAttribute('accept') || '').toLowerCase();
            return accept.includes('.jpg') || accept.includes('.png') || accept.includes('image');
        });
    }""")
    if has_image_slot:
        # Reference image (optional on most WAN models but improves quality)
        await upload_image_from_platform(page)

    # Resolution — 480p or 720p (580p skipped, as it's an unusual middle value)
    await click_button_by_text(page, rand_choice(["480p", "720p"]))

    # Quality level
    await click_button_by_text(page, rand_choice(["Low", "Medium", "High", "Maximum"]))

    # Inference steps slider (10–40 is a good quality/speed range)
    await set_slider(page, "num_inference_steps", rand_int(10, 40), 2, 50)

    # Shift slider (controls motion strength / temporal consistency)
    await set_slider(page, "shift", rand_float(3, 15), 1, 20)

    # Model size/quality mode dropdown (Fast / Balanced / Small) is now filled
    # by _ensure_schema_fields() from the API inputSchema — which correctly
    # EXCLUDES the model selector. The old code here did
    # `page.get_by_role("combobox").first.click()`, but `.first` is the MODEL
    # SELECTOR (always the first combobox on the page), so it opened the model
    # picker and drifted the model to whatever got clicked next (seen live:
    # "Kling Video v2.6 [Standard] Motion Control"). Removed — do NOT reintroduce
    # a `.first` combobox click; let the schema pass handle enum dropdowns.

    # Seed: let it stay on Auto (model handles randomization)
    await click_button_by_text(page, "Auto")


async def profile_elevenlabs_eleven_v3(page):
    """ElevenLabs Eleven v3 dialogue TTS.

    UI structure (confirmed via live inspection):
      - PROMPT field (top textarea) — optional context, we fill it
      - INPUTS section with DialogueBlock #1 already expanded on load
          TEXT textarea  (placeholder "Enter text here") — Required, must be filled
          VOICE textarea (placeholder "Aria")            — Required, defaults to "Aria"
    DO NOT click "DialogueBlock #1" — it collapses the block and hides the TEXT field.
    """
    await fill_prompt(page, 500)

    # Fill TEXT field (required) and VOICE field (required, defaults to "Aria").
    # Both must be non-empty for the Create button to enable.
    # Use press_sequentially (not fill) — fill() sets the DOM value but doesn't fire
    # React's onChange, so the server receives empty Inputs. Char-by-char typing does.
    prompt = rand_prompt(150)  # shorter prompt for speed (char-by-char typing)
    filled = False
    try:
        ta = page.locator('textarea[placeholder="Enter text here"]')
        if await ta.count() > 0:
            await ta.first.click()
            await ta.first.press_sequentially(prompt, delay=5)
            filled = True
            print("  elevenlabs_v3: filled DialogueBlock TEXT field OK")
        else:
            count = await page.locator('textarea:visible').count()
            if count > 1:
                fb = page.locator('textarea:visible').nth(1)
                await fb.click()
                await fb.press_sequentially(prompt, delay=5)
                filled = True
    except Exception as e:
        print(f"  elevenlabs_v3: TEXT fill error: {e}")

    if not filled:
        print("  elevenlabs_v3: WARNING — could not fill DialogueBlock TEXT")

    # VOICE field — placeholder "Aria" is the default; must be filled or Create stays disabled
    try:
        voice_ta = page.locator('textarea[placeholder="Aria"]')
        if await voice_ta.count() > 0:
            val = await voice_ta.first.input_value()
            if not val:
                await voice_ta.first.fill("Aria", timeout=3000)
                print("  elevenlabs_v3: filled VOICE field with 'Aria'")
    except Exception as e:
        print(f"  elevenlabs_v3: VOICE fill error: {e}")

    await set_seed(page)
