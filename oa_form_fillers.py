"""Model-shape fillers: the slots only certain form shapes carry.

Frame pairs (first/last), mask slots, reference-name boxes, avatar presets, the FFmpeg
compose form, the optional LoRA group, and visible URL-mode image fields. Split out of
oa_form_prefill (E7): that module held three unrelated jobs — enforcing the site's
stated rules, these shape-specific fillers, and smart text — with almost no calls
between them. The RULES stay in oa_form_prefill; the SHAPES live here; smart text went
to oa_text_fields, whose only import was already it.

Everything below moved VERBATIM — same functions, same JS, same comments.
"""
import os as _os
import random

from oa_slot_boundary import ACCEPTS_IMAGE_JS, with_slot_stop
import json as _json_mod
import re as _re_btn
from oa_current_model import RUN, note_heal_gap   # noqa: F401  (note_heal_gap: parity with prefill's error notes)
from oa_learning import note_landing as _note_landing
from oa_media_pools import (    the_repo_and_file_a_lora_url_names,
_DATASET_URL_POOL, _our_hosted_assets, a_frame_pair,   # noqa: F401
                            url_pool_for,
                            _IMG_EXTS, _MEDIA_DIR, _image_pool_for_model, _pick_local_media)
from oa_model_knowledge import (_load_model_schemas, schema_for,   # noqa: F401
                               headings_a_list_field_may_carry,
                               the_entries_a_field_publishes,
                               the_shape_a_field_publishes)
from oa_randomize import _lora_url_for_current_model
from oa_upload import _schema_file_media_type, _upload_image_smart
from oa_platform_picks import a_hosted_url_that_works


_FRAME_FILE_FIRST = _os.path.join(_MEDIA_DIR, "frame_pairs", "first_frame.png")


_FRAME_FILE_LAST  = _os.path.join(_MEDIA_DIR, "frame_pairs", "last_frame.png")


async def _fill_paired_frame_images(page):
    """General (not model-specific) fallback for ANY model with a "First
    Frame"/"Last Frame" (or Start/End Frame) pair of file-upload slots —
    confirmed live on Veo 3.1 (First-Last-Frame): these are real file inputs,
    not textareas, so the URL-paste _FRAME_URL_POOL fallback in pickBank()
    below can never reach them. Matches each file input by its own nearby
    label text (not by model name), so it applies automatically to any future
    model shaped the same way. Returns True if it filled at least one slot.
    """
    try:
        idxs = await page.evaluate(with_slot_stop("""() => {
            const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
            // Stop the walk the instant an ancestor spans MORE THAN ONE file
            // input — past that point we're reading a SIBLING slot's own
            // label, not this slot's (confirmed live 2026-07-10: this exact
            // bleed made an "AI Avatar (multi)" audio upload silently target
            // the already-filled image slot instead of its own).
            const ctxFor = inp => {
                let el = inp.parentElement, text = '';
                for (let d = 0; d < 8 && el; d++) {
                    if (SLOT_STOP(el)) break;
                    text += ' ' + (el.textContent || '');
                    el = el.parentElement;
                }
                return text.toLowerCase();
            };
            // Only ever treat an IMAGE-accepting slot as a frame-image slot. On
            // a single-file-input model ctxFor climbs to whole-form text, so a
            // stray "frame"/"first"/"last" elsewhere on the page could otherwise
            // match a lone AUDIO/VIDEO slot (the Wan v2.6 [T2V] bug: a frame
            // image shoved into its MP3/WAV-only slot).
""" + ACCEPTS_IMAGE_JS + """
            let firstIdx = -1, lastIdx = -1;
            inputs.forEach((inp, idx) => {
                if (!acceptsImage(inp)) return;
                const ctx = ctxFor(inp);
                // A PAIR IS A PAIR WHETHER OR NOT IT SAYS "FRAME". Rife's two slots are
                // labelled "Start Image File" and "End Image File", so this gate — which
                // demanded the word frame — refused to see them, both slots were filled
                // independently, and the site answered "The start and end images must have
                // the same width and height" (2026-08-25). The curated pair that would have
                // satisfied it is 2048x2048 on both halves and was sitting unused. Widened
                // to accept an IMAGE slot that names a start or an end, which is what the
                // pairing is actually about; the frame wording still matches as before.
                if (!/\\bframe\\b/.test(ctx) && !/\\bimage\\b/.test(ctx)) return;
                if (firstIdx < 0 && /\\bfirst\\b|\\bstart\\b/.test(ctx)) firstIdx = idx;
                else if (lastIdx < 0 && /\\blast\\b|\\bend\\b/.test(ctx)) lastIdx = idx;
            });
            return {firstIdx, lastIdx};
        }"""))
        # A FRAME PAIR IS TWO SLOTS, and requiring both is the whole fix (2026-08-24).
        # This ran unconditionally for EVERY model, pre-roll, and a single-image I2V form
        # whose text says "start frame" (many do) matched firstIdx alone — first_frame.png
        # went silently into an ordinary model's only slot, occupying it before the split
        # could roll and hiding its Browse button from the picker. One matched slot is not
        # a pair; the model is ordinary and the split door owns its image.
        _fi, _li = idxs.get('firstIdx', -1), idxs.get('lastIdx', -1)
        if not (_fi is not None and _li is not None and _fi >= 0 and _li >= 0 and _fi != _li):
            return False
        filled = False
        # A DIFFERENT PAIR PER MODEL, built from the pool at one shared size — see
        # a_frame_pair. Fifty-three models take this path and every one of them was handed the
        # same curated apple, every run, which the owner spotted from the board: "why do you
        # keep using these same damn apple pictures soo much?! there is an obvious lack of
        # randomness". Seeded on the model name, so its retries get the same pair and a retry
        # is a retry of the same thing. Falls back to the curated pair when it cannot build one.
        _first, _last = a_frame_pair(RUN.platform_name or RUN.model_name)
        for idx, path in ((_fi, _first), (_li, _last)):
            # Frame slots are images → universal chooser+crop-OK path so a
            # crop-widget frame field actually stores the file.
            await _upload_image_smart(page, idx, path)
            print(f"  frame-fill: slot#{idx} <- {_os.path.basename(path)}")
            _note_landing('image', 'curated', 'frame pair')
            filled = True
        # A URL left in either slot's own box would be read INSTEAD of the pair we just
        # matched — the same way it silently unpaired Ideogram v2 (Edit)'s image and mask.
        _cleared = await _blank_url_boxes_for_slots(page, [_fi, _li])
        if _cleared:
            print(f"  frame-fill: cleared {_cleared} URL box(es) that would have overridden "
                  f"the matched pair")
        return filled
    except Exception as e:
        print(f"  _fill_paired_frame_images error: {e}")
        return False


async def _blank_url_boxes_for_slots(page, slot_indexes):
    """Empty the "Use URL" box belonging to each of these file slots. Count cleared.

    A pairing pass guarantees two slots hold the same picture; a URL left in one of their
    boxes silently un-guarantees it, because the site prefers the URL. Scoped to the slots
    named — every other URL box on the form is somebody else's business and is untouched.
    Never raises.
    """
    try:
        return await page.evaluate(with_slot_stop(r"""(idxs) => {
            VIS_DECL
            const inputs = Array.from(document.querySelectorAll('input[type=file]'));
            let n = 0;
            for (const i of idxs) {
                const inp = inputs[i];
                if (!inp) continue;
                // The box belongs to THIS slot: climb only as far as the slot's own
                // boundary, the same rule every other per-slot question here uses.
                let el = inp.parentElement, scope = inp.parentElement;
                for (let d = 0; d < 8 && el; d++) {
                    if (SLOT_STOP(el)) break;
                    scope = el; el = el.parentElement;
                }
                if (!scope) continue;
                for (const box of scope.querySelectorAll('textarea, input[type=text], input[type=url]')) {
                    if (!vis(box) || !(box.value || '').trim()) continue;
                    if (!/^https?:/i.test((box.value || '').trim())) continue;
                    const proto = box.tagName === 'TEXTAREA'
                        ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                    Object.getOwnPropertyDescriptor(proto, 'value').set.call(box, '');
                    box.dispatchEvent(new Event('input', {bubbles: true}));
                    box.dispatchEvent(new Event('change', {bubbles: true}));
                    n++;
                }
            }
            return n;
        }"""), list(slot_indexes))
    except Exception:
        return 0


async def _fill_mask_slots(page):
    """ADDITIVE: models with a "Mask" file slot (Sam 3 (3d Objects)'s `mask_urls`,
    Sam 3 (3d Body)'s `mask_url`, etc.) segment/align using it — but the site does
    NOT mark it required, so our fill leaves it empty and the backend fails
    ("couldn't find any recognizable objects"). User-confirmed 2026-07-21 fix: use
    the SAME image for the mask as for the main image (a subject that contrasts
    with its background), then it works. So: pick ONE image and load it into BOTH
    the primary image slot and every empty image-accepting "mask" slot, guaranteeing
    they match. No-op unless a mask slot exists. Never raises."""
    try:
        slots = await page.evaluate(with_slot_stop(r"""() => {
            VIS_DECL
            const ctxOf = inp => {
                let el = inp.parentElement, t = '';
                for (let d = 0; d < 8 && el; d++) {
                    if (SLOT_STOP(el)) break;
                    t += ' ' + (el.textContent || ''); el = el.parentElement;
                }
                return t.toLowerCase();
            };
""" + ACCEPTS_IMAGE_JS + r"""
            let primary = -1; const masks = [], everyImage = [];
            Array.from(document.querySelectorAll('input[type=file]')).forEach((inp, idx) => {
                if (!acceptsImage(inp)) return;
                const ctx = ctxOf(inp);
                everyImage.push(idx);
                if (/\bmask\b/.test(ctx)) masks.push(idx);
                else if (primary < 0) primary = idx;
            });
            return { primary, masks, everyImage };
        }"""))
        masks = (slots or {}).get('masks') or []
        if not masks:
            return
        primary = (slots or {}).get('primary', -1)
        local = _pick_local_media(_image_pool_for_model(RUN.model_name), _IMG_EXTS, media_type='image')
        if not local:
            return
        # same file into the primary image slot (so image == mask) + every mask slot
        targets = ([primary] if primary is not None and primary >= 0 else []) + masks
        # A MASK WITH NO IMAGE BESIDE IT IS NOT A PAIR.
        #
        # Ideogram v2 (Edit), live on 2026-08-26: this reported "set image+mask slot(s) [0]"
        # — one slot — because slot 0 read as the mask and NO primary was identified, so the
        # real image slot kept whatever the split door had already put in it. The site then
        # said "The image and mask you provided must have matching dimensions", correctly,
        # about two pictures this pass exists to make identical.
        #
        # Why the primary went unrecognised was not established, and does not need to be:
        # this function's whole purpose is that the mask and the image are the SAME picture,
        # and the surest way to guarantee that is to put it in every image slot when the
        # pairing is otherwise ambiguous. Only reached when a mask WAS found, so an ordinary
        # model never comes near it.
        if len(targets) < 2:
            _every = [i for i in ((slots or {}).get('everyImage') or []) if i not in targets]
            if _every:
                print(f"  mask-fill: a mask was found but no image beside it — claiming "
                      f"every image slot {sorted(targets + _every)} so the pair matches")
                targets = targets + _every
        for idx in targets:
            try:
                await _upload_image_smart(page, idx, local)
            except Exception as e:
                print(f"  mask-fill: slot#{idx} failed: {e}")
        # AND NOTHING MAY OVERRIDE THEM. A slot can be supplied two ways — a file, or a URL
        # typed into its "Use URL" box — and the site reads the URL when both are present.
        # Ideogram v2 (Edit), 2026-08-25: slot #0 had already been filled through URL mode
        # by the platform pick, so this pass put a matching FILE into a slot the site was
        # never going to read, and the run was told "The mask and image you provided must
        # have the same height and width" about two pictures we had just deliberately made
        # identical. Pairing means owning BOTH ways of supplying the pair.
        _cleared = await _blank_url_boxes_for_slots(page, targets)
        print(f"  mask-fill: set image+mask slot(s) {targets} to the same image "
              f"({_os.path.basename(local)})"
              + (f", and cleared {_cleared} URL box(es) that would have overridden them"
                 if _cleared else ""))
    except Exception as e:
        print(f"  _fill_mask_slots error (non-fatal): {e}")


async def _fill_reference_names(page):
    """ADDITIVE failsafe for reference-to-video / reference-image models
    (Pixverse c1 (Reference to Video) and family): each uploaded reference
    image has a "Ref Name" field (placeholder "character") whose value must be
    UNIQUE across references, and the prompt refers to them via @ref_name.

    The generic sweep leaves this wrong: the secondary-textarea filler copies
    the literal placeholder "character" into EVERY ref-name field (identical →
    the server rejects "make sure each image has a unique name, e.g. image1/
    image2"); the text-input path leaves it a random word or empty. This helper
    assigns a guaranteed-unique 'ref1'/'ref2'/… per field, in DOM order, over
    BOTH <input> and <textarea> (discovery captures the element type
    inconsistently). The values are short/spaceless/digit-bearing so the
    generic structured-value guard won't re-overwrite them.

    Runs AFTER _randomize_remaining_elements so it wins over the bad generic
    fill, and BEFORE Create. No-op for any model without a Ref-Name field, so it
    cannot regress other models. Never raises."""
    try:
        n = await page.evaluate(with_slot_stop(r"""() => {
            VIS_DECL
            const setVal = (el, val) => {
                const proto = el.tagName === 'TEXTAREA'
                    ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                el.focus(); setter.call(el, val);
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
                el.blur();
            };
            // Nearest own/ancestor label text (bounded) to identify the field.
            const labelOf = el => {
                let p = el, out = '';
                for (let d = 0; d < 5 && p; d++) {
                    const h = p.querySelector && p.querySelector('label,h3,h4,[class*="label" i]');
                    if (h && h.textContent && h.textContent.trim().length < 40) { out = h.textContent.trim(); break; }
                    p = p.parentElement;
                }
                return out;
            };
            const isRefName = el => {
                const ph = (el.getAttribute('placeholder') || '').trim().toLowerCase();
                const al = (el.getAttribute('aria-label') || '').toLowerCase();
                const lb = labelOf(el).toLowerCase();
                // placeholder exactly "character" (Pixverse), or a "ref name" label/aria
                return ph === 'character' || /\bref\s*name\b|reference\s*name/.test(al + ' ' + lb);
            };
            const fields = Array.from(document.querySelectorAll(
                'input[type=text],input:not([type]),textarea')).filter(el => vis(el) && isRefName(el));
            fields.forEach((el, i) => setVal(el, 'ref' + (i + 1)));
            return fields.length;
        }"""))
        if n:
            print(f"  ref-name: assigned unique name(s) to {n} reference field(s)")
    except Exception as e:
        print(f"  _fill_reference_names error (non-fatal): {e}")


async def _fill_avatar_preset(page):
    """ADDITIVE: an "Avatar" field (HeyGen Avatar 5 (Digital Twin)) must be an
    EXACT avatar-preset name, not free text — the generic secondary-textarea
    filler stuffs a speech phrase in, which the site silently rejects (job "never
    started"). The field's own placeholder IS a valid preset ("Abigail Office
    Front"), so set the value to the placeholder. Runs after the generic sweep so
    it overwrites the bad phrase. No-op unless an Avatar field with a proper-noun
    placeholder exists. Never raises."""
    try:
        n = await page.evaluate(with_slot_stop(r"""() => {
            VIS_DECL
            const labelOf = el => {
                let p = el;
                for (let i = 0; i < 5 && p; i++) {
                    const h = p.querySelector && p.querySelector('label,h3,h4,[class*="label" i]');
                    if (h && h.textContent && h.textContent.trim().length < 40) return h.textContent.trim().toLowerCase();
                    p = p.parentElement;
                }
                return (el.getAttribute('aria-label') || '').toLowerCase();
            };
            let k = 0;
            Array.from(document.querySelectorAll('textarea,input[type=text],input:not([type])'))
                .filter(vis)
                .forEach(el => {
                    if (labelOf(el) !== 'avatar') return;
                    const ph = (el.placeholder || '').trim();
                    // Only when the placeholder looks like a real preset name
                    // (a capitalized multi-word proper noun), not an example URL.
                    if (!/^[A-Z][A-Za-z0-9]*(\s+[A-Z0-9][A-Za-z0-9]*){1,4}$/.test(ph)) return;
                    const proto = el.tagName === 'TEXTAREA'
                        ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                    el.focus();
                    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, ph);
                    el.dispatchEvent(new Event('input', {bubbles: true}));
                    el.dispatchEvent(new Event('change', {bubbles: true}));
                    el.blur();
                    k++;
                });
            return k;
        }"""))
        if n:
            print(f"  avatar-preset: set {n} Avatar field(s) to their preset placeholder")
    except Exception as e:
        print(f"  _fill_avatar_preset error (non-fatal): {e}")


_FILL_FFMPEG_FORM_JS = r"""() => {
            VIS_DECL
            const setVal = (el, val) => {
                const proto = el.tagName === 'TEXTAREA'
                    ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                el.focus(); setter.call(el, String(val));
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
                el.blur();
            };
            const labelOf = el => {
                let p = el;
                for (let i = 0; i < 4 && p; i++) {
                    const h = p.querySelector && p.querySelector('label,[class*="label" i]');
                    if (h && (h.textContent || '').trim().length < 30) return (h.textContent || '').trim().toLowerCase();
                    p = p.parentElement;
                }
                return (el.getAttribute('aria-label') || '').toLowerCase();
            };
            let ids = 0, types = 0, durs = 0, frames = 0, toggles = 0;
            // Track Id (unique) + Type. The FIRST track is 'video', every
            // subsequent track is 'audio' — the server allows only ONE video
            // track in the composed output, so multiple 'video' tracks are
            // rejected. (Both are textareas here.)
            let idN = 0, typeN = 0, stamps = 0;
            Array.from(document.querySelectorAll('textarea')).filter(vis).forEach(t => {
                const lb = labelOf(t);
                if (lb === 'id' || /\btrack id\b/.test(lb)) { setVal(t, 'track' + (++idN)); ids++; }
                else if (lb === 'type' || /\btrack type\b/.test(lb)) {
                    setVal(t, (typeN++ === 0) ? 'video' : 'audio'); types++;
                }
            });
            // Keyframe Duration/Timestamp (aria-label carries the nested path,
            // e.g. "tracks[0].keyframes[0].duration input …") + Frames/Fps.
            Array.from(document.querySelectorAll('input[type=number]')).filter(vis).forEach(inp => {
                const a = ((inp.getAttribute('aria-label') || '') + ' ' + labelOf(inp)).toLowerCase();
                if (/duration/.test(a)) { setVal(inp, 3000); durs++; }        // ms, must be > 0
                else if (/timestamp/.test(a)) { setVal(inp, 0); stamps++; }
                else if (/\bframes?\b|\bfps\b/.test(a) && (!inp.value || inp.value === '0')) { setVal(inp, 24); frames++; }
            });
            // TIMESTAMP AGAIN, over the inputs that are NOT type=number.
            //
            // The loop above only walks input[type=number], and on 19 August a run came back
            // with "Create stayed disabled — the form still wants: Timestamp" — the first time
            // this model said anything specific at all, after months of "every required field
            // is filled". So at least one Timestamp box on this form is not a number input, and
            // the branch above has never touched it.
            //
            // Only EMPTY ones, so nothing already set is overwritten, and '0' rather than a
            // made-up offset: the first keyframe of a track genuinely starts at zero, and a
            // wrong offset would compose a video that is silently not what was asked for.
            Array.from(document.querySelectorAll(
                    'input[type=text], input:not([type]), textarea')).filter(vis).forEach(inp => {
                const a = ((inp.getAttribute('aria-label') || '') + ' ' + labelOf(inp)).toLowerCase();
                if (!/timestamp/.test(a)) return;
                if ((inp.value || '').trim()) return;
                setVal(inp, '0');
                stamps++;
            });
            // Flip every File "Use URL" toggle ON (reveals the URL textarea). Find
            // each "Use URL" text node and click the switch in its own scope.
            const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT,
                { acceptNode: nn => /use\s*url/i.test(nn.nodeValue) ? 1 : 2 });
            let node;
            while ((node = walker.nextNode())) {
                let p = node.parentElement;
                for (let i = 0; i < 6 && p; i++) {
                    const sw = p.querySelector('input[type=checkbox],[role=switch]');
                    if (sw) {
                        const on = sw.getAttribute('aria-checked') === 'true' || sw.checked === true;
                        if (!on) { sw.click(); toggles++; }
                        break;
                    }
                    p = p.parentElement;
                }
            }
            return {ids, types, durs, stamps, frames, toggles};
        }"""


async def _fill_ffmpeg_form(page):
    """Custom fill for the FFMpeg timeline models (a nested repeatable-array form
    the generic flat-field filler can't satisfy).

    • FFMpeg API (Compose): Tracks[]→Keyframes[]. Each Track needs a UNIQUE Id +
      a Type ('video'/'audio'); each Keyframe needs a non-zero Duration (ms) + a
      Timestamp + a media File. The generic filler stuffs prose into the Id/Type
      textareas and leaves Duration at its invalid 0 default → "Invalid form
      configuration, Tracks item No.1". This sets valid values on EVERY track/
      keyframe present (any count), then the existing aggressive image-fill
      populates the per-keyframe File slots (they accept images).
    • FFMpeg API (Images) & other variants: just ensure any 'Frames'/'Fps' number
      field is non-zero (the image slots + group-open are handled elsewhere).

    File fields: confirmed live 2026-07-21 (user pointed this out) these models
    take their media as a URL, not a local upload — each File slot has a "Use URL"
    toggle that reveals a textarea (placeholder "https://example.com/image.jpg").
    A LOCAL upload does not satisfy them. So here we flip every File "Use URL"
    toggle ON and paste a GitHub-hosted image URL (raw.githubusercontent.com,
    which the dev backend CAN fetch — unlike the googleapis/aliyun examples). JS
    .click() works on these toggles (verified), and value-set + input/change
    events fill the revealed textarea.

    Gated to the FFMpeg family by model name. Runs after the generic sweep so it
    OVERWRITES the sweep's bad Id/Type. Never raises."""
    try:
        low = (RUN.model_name or '').lower()
        if 'ffmpeg' not in low:
            return
        # ── Step 1: Id/Type/Duration/Frames + flip every File "Use URL" toggle ──
        # NB (Compose): the form ships with 2 tracks and has NO "Remove" control,
        # and the server rejects an output with 2 VIDEO tracks ("only one video
        # track"). The intended shape is 1 video + 1 audio track, so we type the
        # FIRST track "video" and the rest "audio" (see the Type branch below).
        n = await page.evaluate(with_slot_stop(_FILL_FFMPEG_FORM_JS))
        # ── Step 2: after the toggles reveal the URL textareas, fill each empty
        # https-placeholder field with a fetchable GitHub image URL. ─────────────
        # NOT GATED ON HAVING JUST FLIPPED SOMETHING. This used to run only when step 1
        # reported at least one toggle newly turned on — and the site REMEMBERS this form,
        # so on every run after the first the toggles are already on, step 1 reports zero,
        # and the whole URL pass was skipped. Measured on 19 August: a probe found both
        # "Use URL" switches already true and both boxes still holding the file a much
        # earlier run had put there. Nothing said so, because a pass that does not run
        # prints nothing.
        if n:
            await page.wait_for_timeout(700)
            # A URL THAT MATCHES ITS TRACK'S TYPE, which is the whole of the second bug here.
            #
            # This picked one image URL and put it in every File box on the form. Track 2 is
            # typed 'audio' — this fill types it that way itself, a few lines up — and it was
            # being handed a PNG. The site's answer was 'Invalid form configuration.
            # Validation failed for field "Tracks", item No.: 1', which is exactly right and
            # was read for months as an opaque FFMpeg mystery.
            #
            # url_pool_for is the project's single point of choice for this, and its own
            # docstring says it exists "so a new URL-mode caller cannot repeat the original
            # mistake by reaching for whichever pool is imported at the top of its file".
            # That is precisely what this caller was doing.
            # A DRAW THAT ANSWERS. The pools now lead with the site's own published
            # examples — hundreds of them, gathered from schemas written over years — and
            # 39 of the first 439 were already dead, so an unverified draw produces exactly
            # the failure this fill exists to avoid: "We couldn't access the image link you
            # provided" (FFMpeg Compose, 2026-08-26, with the type mapping already correct).
            # Each candidate is probed once and the verdict cached for the process.
            pools = {}
            for k in ('image', 'audio', 'video'):
                _u = await a_hosted_url_that_works(page, k)
                pools[k] = _u or random.choice(url_pool_for(k))
            filled = await page.evaluate(with_slot_stop(r"""({pools, ours}) => {
                VIS_DECL
                // WHICH TRACK A BOX BELONGS TO, BY DOCUMENT ORDER. Every control of track 1
                // appears before every control of track 2, so the nearest PRECEDING 'Type'
                // textarea is this box's track type. Climbing the DOM for a track container
                // is the fragile version of this: the nesting is React's and has changed
                // before, while the order on screen is what a person reads.
                let kind = 'image', k = 0;
                const all = Array.from(document.querySelectorAll(
                    'textarea,input[type=text],input[type=url],input:not([type])'));
                for (const el of all) {
                    if (!vis(el)) continue;
                    const v = (el.value || '').trim();
                    // A TRACK'S TYPE IS ITS OUTPUT STREAM, NOT ITS INPUT FILE. A 'video'
                    // track is COMPOSED from still images — the site says so itself, in
                    // the plainest terms it has managed on this model: "Invalid content
                    // type: application/octet-stream. Expected: image/", returned for a
                    // track typed video that had been handed an .mp4. An 'audio' track
                    // takes audio. Both halves are needed: all-images was rejected on the
                    // AUDIO track ('Validation failed for field "Tracks", item No.: 1'),
                    // and matching the file to the track name was rejected on the VIDEO
                    // one. Two measurements, two different rejections, one mapping.
                    // A VIDEO TRACK TAKES A VIDEO. This mapped video→image for a year on a
                    // real measurement — "Invalid content type: application/octet-stream.
                    // Expected: image/", returned for a video track handed an .mp4 — and
                    // the site's answer has since changed. Measured twice on 2026-08-26,
                    // on Compose and on Extract frame, both with the mapping above in
                    // force: "Invalid content type: image/png. Expected: video/", then
                    // "Invalid content type: application/octet-stream. Expected: video/"
                    // once the guard had swapped in an image from a host that serves
                    // binaries untyped. Two rejections naming video/ outrank one naming
                    // image/, and an IMAGE track (Compose's other shape) still takes an
                    // image because it says so itself.
                    if (v === 'image') { kind = 'image'; continue; }
                    if (v === 'video') { kind = 'video'; continue; }
                    if (v === 'audio') { kind = 'audio'; continue; }
                    // AN EMPTY BOX, OR ONE HOLDING A FILE OF OURS OF THE WRONG KIND.
                    //
                    // Leaving a non-empty box alone is the right instinct everywhere else,
                    // and here it preserved the bug: the site remembers the form, so an
                    // audio track kept the PNG an earlier run had put in it and the site
                    // answered 'Validation failed for field "Tracks", item No.: 1' every
                    // time. Only OUR OWN hosted files are replaced — a value from anywhere
                    // else is somebody's deliberate choice and is never touched.
                    if (v && !(ours.includes(v) && v !== pools[kind])) continue;
                    if (!v && !/^https?:\/\//i.test((el.placeholder || '').trim())) continue;
                    // AND NEVER A MODEL-WEIGHTS BOX. This loop reads every visible box on the
                    // page rather than only the ones inside the tracks list, and a LoRA path
                    // box advertises itself with exactly the https placeholder the line above
                    // is looking for. The sibling sweep further down already refuses one (its
                    // BAD_RE names lora and safetensors); this one had no such rule, which is
                    // the shape of defect that cost Inpaint LoRA three attempts on 2026-09-08.
                    if (HOLDS_WEIGHTS(el)) continue;
                    const proto = el.tagName === 'TEXTAREA'
                        ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                    el.focus();
                    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, pools[kind]);
                    el.dispatchEvent(new Event('input', {bubbles: true}));
                    el.dispatchEvent(new Event('change', {bubbles: true}));
                    el.blur();
                    k++;
                }
                return k;
            }"""), {"pools": pools, "ours": sorted(_our_hosted_assets())})
            print(f"  ffmpeg: flipped {n['toggles']} File toggle(s) to URL mode, "
                  f"filled {filled} URL field(s), each matched to its track's type")
        if n and (n.get('ids') or n.get('types') or n.get('durs') or n.get('frames')):
            print(f"  ffmpeg: set {n.get('ids')} Id, {n.get('types')} Type, "
                  f"{n.get('durs')} Duration, {n.get('stamps')} Timestamp, "
                  f"{n.get('frames')} Frames field(s)")
    except Exception as e:
        print(f"  _fill_ffmpeg_form error (non-fatal): {e}")


# THE LORA PATH FILL, as a named program rather than seventy lines inside a function.
#
# Three ways to identify the box, ordered by how specific the evidence is, plus an
# "already correct" check that must come before all of them — see the comments inside.
_LORA_PATH_FILL_JS = r"""(url) => {
            VIS_DECL
            // EMPTY, OR HOLDING SOMETHING THAT IS PLAINLY NOT A LINK.
            //
            // This took only empty boxes, which is right when nothing else writes here — and
            // several passes do. Whichever of them got there first, a LoRA path holding an
            // English sentence is wrong by construction, and this function is the one place
            // that knows the correct value: an architecture-matched adapter, chosen by
            // _lora_url_for_current_model and verified to fetch.
            //
            // So it reports "no fillable URL field" and left prose in place — the site then
            // quoted our own sentence back: The LoRA path "Transform the footage into…" is
            // invalid. Overwriting only a non-link means a real link, from any source, is
            // still never disturbed.
            const looksLikeALink = v => /^\s*https?:\/\/|^\s*[\w-]+\/[\w.-]+\s*$/i.test(v);
            const cands = Array.from(document.querySelectorAll(
                'textarea,input[type=text],input[type=url],input:not([type])'))
                .filter(el => vis(el) && !looksLikeALink(el.value || ''));
            // MARKED, NOT SET, when the caller can type instead — see below.
            const markV = el => { el.setAttribute('data-otoy-lora-path', '1'); };
            const setV = el => {
                markV(el);
                const proto = el.tagName === 'TEXTAREA'
                    ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                el.focus(); Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, url);
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
                el.blur();
            };
            // ALREADY DONE IS NOT A FAILURE. The candidate list deliberately excludes a box
            // that already holds a link, so a second call — the re-assert added after the
            // page rehydrates — found nothing left to fill, reported 'no-field', and took
            // the branch that REMOVES the LoRA row, undoing the first call's work.
            //
            // Checked before the three rules rather than after them: the question "is this
            // already right" is not the same question as "which box should I write to".
            for (const el of document.querySelectorAll(
                    'textarea,input[type=text],input[type=url],input:not([type])')) {
                if (!vis(el) || !looksLikeALink(el.value || '')) continue;
                let p2 = el.parentElement, h2 = '';
                for (let d = 0; d < 5 && p2; d++) {
                    const t = (p2.innerText || '').replace(/\s+/g, ' ').trim();
                    if (t && t.length < 70) h2 = t;
                    p2 = p2.parentElement;
                }
                if (/^path\b/i.test(h2.trim())) {
                    el.setAttribute('data-otoy-lora-path', '1');
                    return 'already';
                }
            }
            // ORDERED BY HOW SPECIFIC THE EVIDENCE IS, and that ordering is load-bearing.
            //
            // 1) THE HEADING THE PAGE SHOWS ABOVE IT — the strongest signal, and for some of
            //    these boxes the only one. LTX 2.3 : 22B (LoRA) renders "PATH Required" as a
            //    heading with no placeholder and no aria-label on the control, so the other
            //    two rules both declined and this reported "no fillable URL field" about a
            //    required box sitting empty in front of it.
            //
            //    It also has to come FIRST rather than last. Minimax H3 (Reference : LoRA)
            //    has a reference-image URL box as well, whose placeholder is also a link —
            //    so the placeholder rule claimed THAT one, filled it with a LoRA, and left
            //    the real Loras field empty: "Create stayed disabled — required field(s) not
            //    filled: Loras", with our URL sitting in the wrong box the whole time.
            //
            //    Same climb every other reader in this project uses: the nearest ancestor
            //    whose whole text is short enough to be one field rather than a panel.
            for (const el of cands) {
                let p = el.parentElement, head = '';
                for (let d = 0; d < 5 && p; d++) {
                    const t = (p.innerText || '').replace(/\s+/g, ' ').trim();
                    if (t && t.length < 70) head = t;
                    p = p.parentElement;
                }
                if (/^path\b/i.test(head.trim())) { setV(el); return 'path-heading'; }
            }
            // 2) a field labelled exactly "path" within a lora context
            for (const el of cands) {
                const al = (el.getAttribute('aria-label') || '').toLowerCase();
                if (/\bpath\b/.test(al)) { setV(el); return 'path-label'; }
            }
            // 3) an https-example placeholder — WEAKEST, because any URL field has one.
            for (const el of cands) {
                if (/^https?:\/\//i.test((el.placeholder || '').trim())) { setV(el); return 'placeholder'; }
            }
            return 'no-field';
}"""


# WEIGHT NAME BELONGS TO A REPO-ID PATH, NOT TO A URL — see the caller for the owner's own
# side-by-side of the two forms that work.
# WRITING THE WEIGHT NAME — the other half of the pair the site accepts. Same heading climb and
# same real-input handling as everything else that touches this group.
_SET_WEIGHT_NAME_JS = r"""(weight) => {
    VIS_DECL
    const head = el => {
        let p = el.parentElement, best = '';
        for (let d = 0; d < 5 && p; d++) {
            const t = (p.innerText || '').replace(/\s+/g, ' ').trim();
            if (t && t.length < 70) best = t;
            p = p.parentElement;
        }
        return best;
    };
    let n = 0;
    for (const el of document.querySelectorAll('textarea,input[type=text],input:not([type])')) {
        if (!vis(el)) continue;
        if (!/^weight\s*name/i.test(head(el).trim())) continue;
        if ((el.value || '').trim() === weight) { n++; continue; }
        const proto = el.tagName === 'TEXTAREA'
            ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
        el.focus();
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, weight);
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        el.blur();
        n++;
    }
    return n;
}"""


_BLANK_WEIGHT_NAME_JS = r"""() => {
    VIS_DECL
    const head = el => {
        let p = el.parentElement, best = '';
        for (let d = 0; d < 5 && p; d++) {
            const t = (p.innerText || '').replace(/\s+/g, ' ').trim();
            if (t && t.length < 70) best = t;
            p = p.parentElement;
        }
        return best;
    };
    const boxes = Array.from(document.querySelectorAll('textarea,input[type=text],input:not([type])'))
        .filter(vis);
    const pathIsUrl = boxes.some(b => /^path\b/i.test(head(b).trim())
                                      && /^\s*https?:\/\//i.test(b.value || ''));
    if (!pathIsUrl) return 0;
    let n = 0;
    for (const el of boxes) {
        if (!/^weight\s*name\b/i.test(head(el).trim())) continue;
        if (!(el.value || '').trim()) continue;
        const proto = el.tagName === 'TEXTAREA'
            ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
        el.focus();
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, '');
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        el.blur();
        n++;
    }
    return n;
}"""


async def _open_optional_lora_group(page):
    """ADDITIVE: FLUX.2 [klein] (LoRA)'s "Loras" group is OPTIONAL (the site does
    NOT mark it Required), so fill_missing_required_groups leaves it closed and the
    model submits prompt-only — never exercising a LoRA, which defeats the whole
    "(LoRA)" variant. When we have a verified architecture-matched LoRA for the
    current model (klein-9B), click "Add another Loras" once so its URL field
    renders and the randomize sweep can fill it.

    Scoped to klein ONLY — the single FLUX.2 architecture we have a real, verified
    LoRA for — so no LTX/FLUX.1 lora model's behavior changes (those either mark
    the group Required, handled elsewhere, or must not receive a klein/LTX URL).
    Idempotent (skips when an item already exists). Never raises.

    NB: uses a REAL mouse-coordinate click, not JS .click() — confirmed live
    2026-07-21 that React swallows a synthetic .click() on this "Add another"
    button (nothing rendered), the same reason click_create clicks by coordinate.
    Then fills the revealed LoRA path field (https-placeholder textarea) with the
    klein LoRA URL directly, rather than relying on the generic sweep's "path"-
    only matcher."""
    try:
        low = (RUN.model_name or '').lower()
        if 'lora' not in low:
            return
        # THE ARCHITECTURE GUARD IS THE URL ITSELF, not the model's name. This read
        # `or 'klein' not in low` and returned for everything else — on the reasoning that
        # other LoRA models "either mark the group Required, handled elsewhere". LTX v2 : 19B
        # (Extend Video : LoRA) marks `loras` required and was still refused "Some required
        # information is missing" every attempt: a required repeating group has no row until
        # its Add button is pressed, so there was no control for anything to fill.
        #
        # _lora_url_for_current_model already refuses to answer for an architecture we have no
        # verified file for — that is the check that keeps a klein adapter out of an LTX model,
        # and it is a better gate than a name test because it is the same one the fill uses.
        # Asked BEFORE the group is opened, so a model we cannot supply is left closed and
        # empty rather than opened to an empty row, which submits worse than not opening at all.
        url = _lora_url_for_current_model()
        if not url:
            return
        # THE REPO-ID PAIR, NOT THE BARE URL — see the_repo_and_file_a_lora_url_names for the
        # owner's two hand-filled forms and which one fixed the harder case. The path becomes
        # the repository and the weight name becomes the file inside it; a non-Hugging-Face
        # link keeps the URL form, which is right because there is no repository to name.
        _repo, _weight = the_repo_and_file_a_lora_url_names(url)
        url = _repo
        coords = await page.evaluate(with_slot_stop(r"""() => {
            // A ROW IS A ROW WHETHER OR NOT IT HAS A REMOVE BUTTON.
            //
            // This asked only for a control labelled "Remove Loras 1", and LTX v2.3 -
            // [Quality] Inpaint LoRA does not have one: its group renders as
            //
            //     LORAS Required  LoRAInput #1  PATH Required  SCALE 0 1.00 2  TRANSFORMER
            //
            // — the row is headed "LoRAInput #1" and its only Remove is an unlabelled icon.
            // So this saw no item on a form that already had one, pressed Add, and produced a
            // SECOND empty row. The randomiser then filled that row's empty Path box with a
            // descriptive sentence, and the site answered, correctly, "The provided LoRA URL
            // must point to a valid safetensors file" — about a prompt.
            //
            // Caught by the census this run: two boxes headed PATH, one holding the LoRA link
            // and one holding "Apply slow motion to the most dynamic moment…".
            const ROW_HEADING = /lora\w*\s*(input)?\s*#\s*\d/i;
            const hasItem = Array.from(document.querySelectorAll('*')).some(e => {
                if (e.children.length) return false;
                const t = (e.textContent || '').trim();
                return /^Remove Loras? \d/i.test(t) || ROW_HEADING.test(t);
            });
            if (hasItem) return null;   // already has an item
            // THE SHARED RULE, SCOPED TO THIS GROUP — see ADD_BUTTON. This demanded the
            // aria-label be exactly "Add another Loras", which is one wording away from
            // finding nothing: LTX v2.3 - [Quality] Inpaint LoRA marks `loras` REQUIRED and
            // was refused every attempt on "The provided LoRA URL must point to a valid
            // safetensors file" — the URL is real and fetches with a 200, but it never
            // reached a box, because no row was ever opened for it.
            //
            // Third hand-written copy of "is this an add button" found in one afternoon; the
            // other two disagreed with each other and cost four Recraft models four runs.
            // Scoped by asking whether the button's own surroundings mention a LoRA, so a
            // stray Add elsewhere on the form cannot be pressed.
            const mentionsLora = b => {
                let el = b.parentElement;
                for (let i = 0; i < 6 && el; i++) {
                    if (SLOT_STOP(el)) break;
                    if (/lora/i.test(el.innerText || '')) return true;
                    el = el.parentElement;
                }
                return /lora/i.test((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || ''));
            };
            const btn = Array.from(document.querySelectorAll('button'))
                .find(b => ADD_BUTTON(b) && mentionsLora(b));
            if (!btn) return null;
            const r = btn.getBoundingClientRect();
            return {x: r.left + r.width / 2, y: r.top + r.height / 2};
        }"""))
        # A ROW THAT ALREADY EXISTS STILL NEEDS ITS PATH FILLED.
        #
        # `coords` is None for two different reasons — there is no Add button to press, and
        # there is already a row — and returning on both conflated them. Recognising LTX's
        # existing "LoRAInput #1" (the fix directly above) therefore turned "adds a second,
        # wrong row" into "adds nothing and fills nothing", and Create stayed disabled with
        # `loras` required and empty. This function's job is that a LoRA row EXISTS and HOLDS
        # our URL; pressing Add is only ever the first half of it.
        if coords:
            await page.mouse.click(coords['x'], coords['y'])   # REAL click (React needs it)
            await page.wait_for_timeout(800)
        # Fill the revealed LoRA PATH field. It's the textarea/input carrying an
        # https example placeholder (…/lora.safetensors), or one labelled "path".
        # Deliberately NOT a "Weight Name"/"Scale" sibling.
        filled = await page.evaluate(with_slot_stop(_LORA_PATH_FILL_JS), url)
        # TYPED, NOT SET — the rule this project already follows for a React-controlled box.
        #
        # The setter above writes the value and announces it, and Minimax H3 (Reference : LoRA)
        # reverted it every single time: the opener reported "URL fill: path-heading" three
        # times a run while the census, taken at Create, still read 'it'. React had restored
        # its own state over a value it did not believe it set.
        #
        # locator.fill() is a real input sequence rather than a scripted assignment, and the
        # element was marked above so it can be found again without repeating the three
        # identification rules out here.
        if filled and filled not in ('no-field', 'already'):
            try:
                _box = page.locator('[data-otoy-lora-path]').first
                await _box.fill(url, timeout=4000)
                _stuck = (await _box.input_value(timeout=2000) or '').strip()
                if _stuck != url:
                    print(f"  lora-group: typed the path and the page kept {_stuck[:40]!r} "
                          f"instead — the box is not accepting what we put in it")
            except Exception as _e:
                print(f"  lora-group: could not type the path ({str(_e)[:60]}) — the value set "
                      f"by script stands, which React may discard")
        # AND WEIGHT NAME IS EMPTIED WHENEVER PATH IS A FULL URL.
        #
        # Confirmed by the owner filling this model's form by hand, both ways, and both work:
        #
        #     PATH  https://huggingface.co/joyfox/…/ltx2.3-transition.safetensors
        #     WEIGHT NAME  (blank)
        #
        #     PATH  joyfox/LTX-2.3-Transition-LORA
        #     WEIGHT NAME  ltx2.3-transition.safetensors
        #
        # They are a PAIR — the weight name exists to say which file inside a repo, and it has
        # nothing to name when the path already points at the file. The app was sending a full
        # URL AND a weight name, which is neither form; on Minimax H3 (Reference : LoRA) that
        # weight name was a prompt sentence. Same shape as every other pair this project has
        # been caught by: two fields that must agree, filled by passes that never spoke.
        try:
            if _weight:
                _set = await page.evaluate(with_slot_stop(_SET_WEIGHT_NAME_JS), _weight)
                if _set:
                    print(f"  lora-group: 'Weight Name' <- {_weight!r} — it names the file "
                          f"inside {_repo!r}, which is the pair the site accepts")
            else:
                _cleared = await page.evaluate(with_slot_stop(_BLANK_WEIGHT_NAME_JS))
                if _cleared:
                    print("  lora-group: emptied 'Weight Name' — the path is a full URL, which "
                          "already names the file, and the two must agree")
        except Exception:
            pass
        if filled == 'no-field':
            # Could not fill a LoRA URL → an EMPTY LoRA item would poison the
            # submission ("job never started"). Undo it: click "Remove Loras 1"
            # so the model falls back to a clean prompt-only submit.
            undone = await page.evaluate(with_slot_stop(r"""() => {
                const b = Array.from(document.querySelectorAll('button')).find(x =>
                    VISIBLE(x) &&
                    /^Remove Loras?\s*\d+/i.test((x.getAttribute('aria-label') || '').trim()));
                if (b) { b.click(); return true; }
                return false;
            }"""))
            print(f"  lora-group: no fillable URL field — removed empty LoRA item: {undone} "
                  "(falling back to prompt-only)")
        else:
            print(f"  lora-group: opened klein Loras group (real click); URL fill: {filled}")
    except Exception as e:
        print(f"  _open_optional_lora_group error (non-fatal): {e}")


async def _fill_visible_urlmode_image_fields(page, platform_name):
    """Never submit a form with an empty URL box already on screen — of ANY kind.

    EVERY KIND, as of 21 August, and the reason is a failure this only half covered. Wan v2.7
    [I2V] has four file slots — two images, a video and an audio — and each has its own "Use
    URL" switch. The site asked for those switches on, the heal turned them on, and this filled
    the two IMAGE boxes and skipped the other two for not being image-ish. The form went to the
    site with a revealed, empty audio box, and the site said: "The audio URL you provided is
    invalid. Please use a secure HTTPS URL or a Data URI."
    It was right. There was no URL there at all.

    So the rule is now per-type, not image-only: each visible empty URL box is filled with a URL
    of ITS OWN kind, chosen from the pool for that kind. What has not changed is that a box whose
    kind cannot be worked out is still left alone, and neither is the exclusion list — a picture
    in a control-map box is worse than an empty one, because the run then looks like it worked.

    RESTORED 19 August, on evidence, having been deleted on 15 August. Two reasons were given
    for removing it and each was half true: it was called by nothing (correct — that is why it
    was found in a sweep for disconnected safeguards), and "the dev backend cannot fetch any
    external URL" (wrong, and measurably so: dev has fetched pexels, shutterstock, unsplash,
    googleapis, HuggingFace and raw.githubusercontent).

    THE EVIDENCE THAT BROUGHT IT BACK is better than the reason it first existed. Reading the
    site's own record of the FFMpeg runs from 21 July: the submissions that carried a URL were
    fetched and inspected — one came back "Your video has multiple video tracks", which the site
    could only know by reading our file — while the submissions with NO url in the payload came
    back "We couldn't access the provided URL". That is not a fetching problem. That is a form
    submitted with a URL box revealed and empty, and the site being asked to fetch nothing.

    So this is a pre-Create guard rather than an alternative to uploading: a URL box that is
    visible and empty will fail the submission whatever else is right, and filling it costs
    nothing when it is already correctly filled — it only ever writes into an EMPTY one.

    Precisely targeted, and the targeting is what keeps it safe:
      - only inputs whose placeholder is an https example URL AND that are empty
      - only when the field's OWN nearby text names a kind of media — a video word, an audio
        word, or an image word — and is NOT pointmap/lora/safetensors/mask/depth/controlnet
      - the model's SCHEMA example URL for a field of THAT kind is preferred over the pool,
        because the author's own example is the one the backend is most certain to reach
    """
    try:
        schemas = await _load_model_schemas(page)
        props = ((schemas or {}).get(platform_name) or {}).get('properties', {}) or {}

        def _example_for(kind):
            """The site's own example URL for a field of this kind, if its schema offers one."""
            for k, v in props.items():
                if not isinstance(v, dict):
                    continue
                if _schema_file_media_type(k, v) != kind:
                    continue
                for e in (v.get('examples') or []):
                    if isinstance(e, str) and e.startswith('http'):
                        return e
                    if isinstance(e, list):
                        for x in e:
                            if isinstance(x, str) and x.startswith('http'):
                                return x
            return None

        # ONE URL PER KIND, decided here where the schema and the pools both are. The browser is
        # handed the three of them and picks per box: a URL's type has to match its field's, and
        # the pool that is imported at the top of a file is not a way to decide that.
        urls = {kind: (_example_for(kind) or random.choice(url_pool_for(kind)))
                for kind in ('image', 'video', 'audio')}
        result = await page.evaluate(with_slot_stop("""(urls) => {
            VIS_DECL
            const IMG_RE = /image|photo|frame|reference|portrait|subject|\\bimg\\b|picture/i;
            // Video and audio words, kept beside the image ones they are checked against. The
            // formats are here too, because a box's only clue is often its own placeholder:
            // "https://example.com/video.mp4" says what it wants and says it in the URL.
            const VID_RE = /video|\\bclip\\b|footage|\\bmp4\\b|\\bmov\\b|\\bwebm\\b/i;
            const AUD_RE = /audio|speech|voice|\\bmusic\\b|\\bmp3\\b|\\bwav\\b|\\bogg\\b|\\bm4a\\b/i;
            const BAD_RE = /point\\s*map|lora|safetensors|\\bmask\\b|\\bdepth\\b|control\\s*net/i;
            const cands = Array.from(document.querySelectorAll('input[type=text],input[type=url],input:not([type]),textarea'))
                .filter(el => vis(el) && !((el.value || '').trim()) &&
                              /^https?:\\/\\//i.test((el.placeholder || '').trim()));
            const seen = [], filled = [];
            let n = 0;
            for (const el of cands) {
                // Gather this field's own nearby context (bounded, shallow).
                let ctx = ((el.placeholder||'') + ' ' + (el.getAttribute('aria-label')||'')).toLowerCase();
                // NEVER AS FAR AS <body>. This climbed four ancestors with only a length
                // guard to stop it, and on a form short enough for the body's own text to fit
                // under that limit EVERY field inherited every other field's words — so an
                // image box sitting near a LoRA box read as a LoRA box and nothing was filled
                // at all. Third time this exact climb has been the bug: the same fix as the
                // settings sweep's label lookup and the enum field matcher.
                let p = el.parentElement;
                for (let i = 0; i < 4 && p && p !== document.body; i++) {
                    const t = (p.textContent || '');
                    if (t.length < 200) ctx += ' ' + t.toLowerCase();
                    p = p.parentElement;
                }
                // WHICH KIND THIS BOX IS, and the order matters for the same reason it does
                // everywhere else: a generic word like "reference" or "image" must not win a
                // box whose own placeholder says .mp4. Video and audio are asked first.
                let kind = null;
                if (VID_RE.test(ctx)) kind = 'video';
                else if (AUD_RE.test(ctx)) kind = 'audio';
                else if (IMG_RE.test(ctx)) kind = 'image';
                let why = kind ? 'fill:' + kind : 'skip:nokind';
                if (BAD_RE.test(ctx)) why = 'skip:bad';
                seen.push({ctx: ctx.slice(0,70), why});
                if (!why.startsWith('fill')) continue;
                const proto = el.tagName === 'TEXTAREA'
                    ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                el.focus();
                Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, urls[kind]);
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                el.blur();
                n++;
                filled.push(kind);
            }
            return { n, candidates: seen, filled };
        }"""), urls)
        _cands = result.get('candidates', [])
        if result.get('n'):
            _kinds = result.get('filled') or []
            print("  url-mode field(s) filled: %d (%s)" % (result['n'], ", ".join(
                "%s -> %s" % (k, (urls.get(k) or '')[:46]) for k in sorted(set(_kinds)))))
        elif _cands:
            print(f"  [URLMODE DEBUG] {platform_name}: empty-URL inputs seen but none filled: {_cands}")
    except Exception as e:
        print(f"  url-mode image fill error: {e}")


# ── A FIELD THAT PUBLISHES ITS OWN ENTRY SHAPE ──────────────────────────────────────────────
#
# Bria's two keypoint erasers were refused every attempt of every run with
#
#     "The key points you provided are not in a valid JSON format."
#
# and their own schema says exactly what they want: an array whose entries look like
# {'x':100, 'y':100, 'type':'positive/negative'}. fal's playground for the same model shows two
# of them — {'x': 765, 'y': 344, 'type': 'positive'} and a negative one — which is the shape
# confirmed working. The app was writing a sentence of prose into the field.
#
# A POINT HAS TO BE INSIDE THE PICTURE, so the frame's own size decides the numbers rather than
# the template's placeholder 100s. The site prints that size on the form beside the file it is
# holding ("1280 x 720 - 3.00s"), which is the one place it is knowable without the file.
_POINT_ROWS = 2


def _entries_for_shape(shape, width, height):
    """`n` entries in the shape the field published, as REAL JSON, inside `width`x`height`.

    DOUBLE QUOTES, NOT THE TEMPLATE'S. The schema writes its example the Python way —
    {'x':100, 'y':100, 'type':'positive/negative'} — and reproducing that verbatim is what the
    site refuses: "Please ensure 'keypoints' is a valid JSON string." Single quotes are not
    JSON. The owner's working row is {"x": 765, "y": 344, "type": "positive"}. So the template
    is READ for its keys and the value written out as JSON.

    A POINT HAS TO BE INSIDE THE PICTURE, so the frame's own size decides the numbers rather
    than the template's placeholder 100s.
    """
    keys = _re_btn.findall(r"['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]\s*:", shape or "")
    if not keys:
        return []
    # what each key was shown holding, so a 'positive/negative' can be recognised as a choice
    shown = dict(_re_btn.findall(
        r"['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]\s*:\s*['\"]?([^,'\"}]+)['\"]?", shape or ""))
    out = []
    for i in range(_POINT_ROWS):
        entry = {}
        for k in keys:
            low = k.lower()
            raw = str(shown.get(k, "")).strip()
            if low in ("x", "left", "cx"):
                entry[k] = int((width or 1280) * (0.35 + 0.30 * i))
            elif low in ("y", "top", "cy"):
                entry[k] = int((height or 720) * (0.35 + 0.30 * i))
            elif "/" in raw:
                opts = [o.strip() for o in raw.split("/") if o.strip()]
                entry[k] = opts[i % len(opts)]
            elif raw and _re_btn.fullmatch(r"-?\d+", raw):
                entry[k] = int(raw)
            else:
                entry[k] = raw
        out.append(_json_mod.dumps(entry))
    return out


def _as_real_json(entry):
    """The same entry, written as strict JSON — its values untouched.

    THE SITE PUBLISHES ITS EXAMPLE THE PYTHON WAY and validates it the JSON way. Its own
    `examples` key holds

        {'x': 765, 'y': 344, 'type': 'positive'}

    and its own refusal says "must be a valid JSON string", which single quotes are not. Both
    halves are the site's: the values come from its example, the syntax from its validator. So
    the example is read for what it MEANS and written back out properly, rather than either
    being copied verbatim or invented from the sentence beside it.

    Anything that will not parse either way is passed through unchanged — a shape nobody
    anticipated is better sent as published than mangled.
    """
    text = str(entry or "")
    for candidate in (text, _re_btn.sub(r"'([^']*)'", r'"\1"', text)):
        try:
            return _json_mod.dumps(_json_mod.loads(candidate))
        except (ValueError, TypeError):
            continue
    return text


def _points_inside(entries, width, height):
    """The published entries, with any coordinate that falls outside this frame brought in.

    A point off the edge of the picture is not a point. The example was written against the
    field author's own clip, so 765,344 fits a 1280x720 and hangs off a 640x360 — the number is
    rescaled in place, and every other character of the entry is left exactly as published."""
    out = []
    for e in entries:
        def _fit(m):
            k, val = m.group(1), int(m.group(2))
            lim = (width or 1280) if k.lower() in ('x', 'left', 'cx') else (height or 720)
            return '%s%d' % (m.group(0)[:-len(m.group(2))], val if val < lim else int(lim * 0.5))
        out.append(_re_btn.sub(r"['\"]([A-Za-z_]+)['\"]\s*:\s*(\d+)", _fit, str(e)))
    return out


async def _fill_a_published_entry_shape(page):
    """Fill any repeating field whose description publishes the shape of one entry.

    Best-effort and silent when there is nothing to do — only two models in the catalogue
    publish a shape today, and this asks the schema rather than naming them, so the next one is
    covered without being listed. Never raises."""
    try:
        shapes = the_shape_a_field_publishes(RUN.platform_name or RUN.model_name)
    except Exception:
        return
    # NO EARLY RETURN HERE. A model can have a list to fill without publishing an entry SHAPE:
    # Bria - Fibo Edit v1.5's `image_urls` is simply an array of image links, and this returned
    # before the pass below ever looked at it — so the list stayed empty and the site answered
    # "A reference image is required: pass image_url, or image_urls with 1-4 images." on every
    # attempt. The shapes dict is filled in below as well as above it; deciding there is
    # nothing to do before that has run is deciding it too early.
    try:
        frame = await page.evaluate(_FRAME_SIZE_JS)
    except Exception:
        frame = None
    w = int((frame or {}).get("w") or 0) or 1280
    h = int((frame or {}).get("h") or 0) or 720
    # SAY WHERE THE SIZE CAME FROM. When nothing on the page answers, the numbers below are
    # placed inside a 1280x720 that may not exist — and a point outside the frame is not a
    # point. Worth one line, because it is the difference between "we measured it" and "we
    # assumed it" and the two are indistinguishable in the output otherwise.
    print("  the frame this form is holding: %dx%d (%s)"
          % (w, h, (frame or {}).get("from") or "nothing on the page said — assumed"))
    try:
        published = the_entries_a_field_publishes(RUN.platform_name or RUN.model_name)
    except Exception:
        published = {}
    # A LIST OF URLs IS A LIST TOO. Bria - Fibo Edit v1.5 publishes no entry SHAPE — its
    # `image_urls` is simply an array of image links, with real ones in `examples` — so the
    # shape-driven pass above never looked at it, the list stayed empty, and the site answered
    # "A reference image is required: pass image_url, or image_urls with 1-4 images."
    #
    # OUR OWN LINK, NOT THE SITE'S EXAMPLE. The example would work and would be the same
    # picture every run for every model that publishes one; the hosted pool is what every other
    # URL field on this form already draws from, and it is probed before use.
    # schema_for, NOT _load_model_schemas — that one is async and takes the page, so calling
    # it here built a coroutine nobody ran and the whole pass raised on the next line. It would
    # have taken the keypoint fill down with it, silently, since this loop runs before it.
    for field, spec in ((schema_for(RUN.platform_name or RUN.model_name) or {}).get(
            "properties") or {}).items():
        if field in shapes or not isinstance(spec, dict):
            continue
        if _schema_file_media_type(field, spec) != "image":
            continue
        members = [spec] + [m for m in (spec.get("anyOf") or []) if isinstance(m, dict)]
        if not any(m.get("type") == "array" for m in members):
            continue
        try:
            url = await a_hosted_url_that_works(page, "image")
        except Exception:
            url = None
        if url:
            shapes[field] = None          # marked as "fill me", with no shape to reproduce
            published.setdefault(field, [url])

    for field, shape in shapes.items():
        # THE FIELD'S OWN EXAMPLE WINS. Only its coordinates are ours to move, and only when the
        # example's point would land outside this particular frame.
        entries = [_as_real_json(e) for e in _points_inside(published[field], w, h)] \
            if field in published else _entries_for_shape(shape, w, h)
        try:
            done = await page.evaluate(_FILL_ROWS_JS, {
                "field": field, "entries": entries,
                "headings": headings_a_list_field_may_carry(field)})
        except Exception:
            continue
        filled = 0
        for i in range(int((done or {}).get("tagged") or 0)):
            try:
                box = page.locator('[data-otoy-shape-row="%d"]' % i).first
                await box.click(timeout=4000)
                await box.press("Control+a")
                await box.type(entries[i % len(entries)], delay=1)
                # AND COMMIT IT, which is the half a person does without thinking. A repeating
                # group's row hands its value to the array when it is left, not while it is
                # being typed into — so the last row typed was still "being edited" when Create
                # was pressed, and what went out was the array without it. Tab leaves the box
                # the way a keyboard does; the blur is the belt to that braces, for a row that
                # listens for the event rather than for focus.
                await box.press("Tab")
                await box.evaluate("el => el.dispatchEvent(new Event('change', {bubbles: true}))")
                filled += 1
            except Exception:
                pass
        if filled:
            # READ BACK WHAT STUCK. "typed 2 of 2" only ever meant "two keystroke sequences were
            # sent" — it says nothing about what the boxes hold afterwards, and this field was
            # refused for six runs while that line printed happily. What is IN them is the only
            # thing the site will see.
            # AND WHOSE BOXES THEY ARE. A row is found by APPEARING when Add is pressed, which
            # is markup-independent and therefore also unverified — the group this belongs to
            # holds no inputs of its own, so "a new box turned up somewhere" is an inference.
            # Printing each row's own surroundings is what makes it checkable.
            try:
                held = await page.eval_on_selector_all(
                    '[data-otoy-shape-row]',
                    """els => els.map(e => {
                        let a = e, label = '';
                        for (let i = 0; i < 6 && a; i++) {
                            const t = (a.innerText || '').replace(/\\s+/g, ' ').trim();
                            if (t && t.length < 90) label = t;
                            a = a.parentElement;
                        }
                        return {value: (e.value !== undefined ? e.value : e.textContent),
                                tag: e.tagName + (e.type ? '[' + e.type + ']' : ''),
                                near: label.slice(0, 70)};
                    })""")
                print("  %s: the rows we filled are %s" % (field, held))
                held = [r.get("value") for r in (held or [])]
            except Exception:
                held = None
            print("  %s: typed %d of %d row(s) in the published shape (%s)"
                  % (field, filled, (done or {}).get("rows", 0), entries[0]))
            if held is not None and [str(h) for h in held] != list(entries[:len(held)]):
                print("  %s: WHAT THE BOXES ACTUALLY HOLD IS DIFFERENT — %r" % (field, held))
        else:
            # SAID OUT LOUD. A field that publishes its own format and still goes unfilled is a
            # guaranteed refusal, and silence here cost two live runs to notice.
            print("  %s: could not fill it — %s" % (field, done))


# The frame the form says it is holding — the same caption the mask path reads.
_FRAME_SIZE_JS = r"""() => {
    // ASK THE PICTURE ITSELF FIRST. A caption is a thing the site may or may not print, and
    // when it prints nothing the caller falls back to 1280x720 \u2014 a guess, and the wrong one for
    // any smaller clip, which puts a "keypoint" outside the frame it is supposed to point into.
    // The media element knows its own true size and is already on the page. It matters most for
    // exactly the case that has no other answer: a clip picked from the site's own library, which
    // we never held and cannot measure on disk.
    for (const v of document.querySelectorAll('video')) {
        if (v.videoWidth > 1 && v.videoHeight > 1) return {w: v.videoWidth, h: v.videoHeight,
                                                           from: 'the video itself'};
    }
    for (const i of document.querySelectorAll('img')) {
        // Skip icons and avatars \u2014 a 24px logo is not the frame being edited.
        if (i.naturalWidth > 200 && i.naturalHeight > 200) return {w: i.naturalWidth,
                                                                   h: i.naturalHeight,
                                                                   from: 'the image itself'};
    }
    const re = /(\d{2,5})\s*[x\u00d7]\s*(\d{2,5})/;
    for (const el of document.querySelectorAll('div,span,p')) {
        if (el.children.length) continue;
        const m = re.exec((el.textContent || '').trim());
        if (m) return {w: +m[1], h: +m[2], from: 'the caption'};
    }
    return null;
}"""

# Open as many rows as we have entries, then write one into each. A repeating group has NO
# input until its Add button is pressed — the LoRA group taught this the same way, with a
# required field that could never be filled because no control existed yet.
_FILL_ROWS_JS = with_slot_stop(r"""async (args) => {
    VIS_DECL
    const want = args.entries.length;
    // FIND THE GROUP BY ITS OWN HEADING, then work inside it. Matching rows by placeholder was
    // a guess and a wrong one: the site's rows carry no placeholder at all, so the fill found
    // nothing, pressed Add four times looking for one, and left four empty rows behind — worse
    // than not touching it. The field's name is known (the schema gave it), and the heading is
    // that name in words.
    // WHAT THIS FIELD MIGHT BE HEADED ON THE PAGE is decided in Python — see
    // headings_a_list_field_may_carry, which carries the reasoning. It is a naming rule, not
    // a DOM one, and while it lived here it could not be tested: a mutation that reduced this
    // loop to the schema's own wording passed the suite that exists to guard it.
    const tries = args.headings && args.headings.length
        ? args.headings : [args.field.replace(/[_-]+/g, ' ').toLowerCase()];
    let group = null;
    for (const head of tries) {
        for (const el of document.querySelectorAll('div,section,fieldset,label')) {
            const own = (el.innerText || '').trim().toLowerCase();
            if (!own.startsWith(head)) continue;
            if (own.length > 400) continue;             // a whole panel, not this field
            if (!group || (el.innerText || '').length < (group.innerText || '').length) group = el;
        }
        if (group) { args._heading = head; break; }
    }
    if (!group) return {added: 0, filled: 0, why: 'no group headed any of ' + tries.join(' / ')};
    // WHATEVER THE ROW ACTUALLY IS. This accepted only a text box, and the live result was
    // {added: 4, rows: 0, tagged: 0} — the group was found, Add was pressed four times, and
    // not one row was recognised, so the field went out empty every attempt of every run while
    // the log claimed the format was the problem. A repeating row can be a number pair, a
    // search box, or a contenteditable div just as easily as a text input; every one of those
    // takes typing the same way.
    const rowsOf = el => Array.from(el.querySelectorAll(
        'textarea,input[type=text],input[type=number],input[type=search],'
        + 'input:not([type]),[contenteditable=""],[contenteditable=true]')).filter(vis);
    // ONE RULE — see ADD_BUTTON. The scan needs the same answer for a different reason (it
    // only NOTES that the button is there), and a rule written twice is a rule that drifts.
    const addOf = el => Array.from(el.querySelectorAll('button')).find(b => ADD_BUTTON(b));
    // THE HEADING IS NOT THE GROUP. The smallest element whose text starts with the field's name
    // is usually the LABEL, and the Add button and the rows are its siblings — so the first
    // attempt found the right words and an empty box: {added: 0, filled: 0, rows: 0}. Climb
    // until the container actually holds one of them, and stop before it swallows the form.
    for (let up = 0; up < 6 && group.parentElement; up++) {
        if (addOf(group) || rowsOf(group).length) break;
        if (group.parentElement.querySelectorAll('input[type=file]').length > 1) break;
        group = group.parentElement;
    }
    // A ROW IS WHAT APPEARS WHEN ADD IS PRESSED — and the page must be allowed to draw it.
    //
    // Two faults, one symptom, and the live census settled both: this group holds two buttons
    // and NOTHING else ({'button[button]': 2}, text "KEYPOINTS"), yet Add was pressed four
    // times and the result was rows: 0 every attempt of every run. So the field went out EMPTY
    // while six runs were spent arguing with the site about quote marks.
    //
    //   1. The whole loop ran inside ONE javascript task. Nothing this page draws can appear
    //      between two synchronous statements, so re-counting straight after a click could
    //      only ever see what was there before it. Pressing Add four times in a row and
    //      finding nothing is the guaranteed outcome, whatever the markup. This is async now
    //      and waits for the page after each press.
    //   2. It counted rows INSIDE the container holding the Add button. The climb stops at the
    //      first ancestor with an Add button, and here that ancestor holds the button and not
    //      the rows. What actually identifies a row is that it was not there a moment ago, so
    //      the whole document is compared before and after — which needs no guess about markup.
    const before = new Set(rowsOf(document));
    const fresh = () => rowsOf(document).filter(el => !before.has(el));
    let added = 0;
    // ADD ONLY WHAT IS MISSING, and never more than asked: an empty row left behind is a
    // required field with nothing in it.
    for (let guard = 0; guard < want + 2 && fresh().length < want; guard++) {
        const b = addOf(group) || addOf(document);
        if (!b) break;
        b.click();
        added++;
        await new Promise(r => setTimeout(r, 250));
    }
    // A ROW CAN START OUT AS A FILE DROP RATHER THAN A BOX.
    //
    // Bria - Fibo Edit v1.5, live: the group was finally found (it is headed "IMAGE FILES",
    // not "Image Urls") and Add was pressed four times — and still {added: 4, rows: 0}, with
    // the census reporting 14 buttons and no inputs at all. Its own text says why:
    //
    //     "Item #1  USE URL  Currently using file upload for item. Toggle to switch to URL
    //      input.  Click to upload or drag & drop the file here."
    //
    // Each row is an upload widget until its switch is flipped, and only then does a box
    // exist to type a link into. Flipped only when rows are still missing, so a group that
    // already gives us boxes is left exactly as it is.
    if (fresh().length < want) {
        const walker = document.createTreeWalker(group, NodeFilter.SHOW_TEXT,
            { acceptNode: nn => /use\s*url/i.test(nn.nodeValue) ? 1 : 2 });
        let node, flipped = 0;
        while ((node = walker.nextNode()) && flipped < want) {
            let p = node.parentElement;
            for (let i = 0; i < 6 && p; i++) {
                const sw = p.querySelector('input[type=checkbox],[role=switch]');
                if (sw) {
                    const on = sw.getAttribute('aria-checked') === 'true' || sw.checked === true;
                    if (!on) { sw.click(); flipped++; }
                    break;
                }
                p = p.parentElement;
            }
        }
        if (flipped) await new Promise(r => setTimeout(r, 350));
        args._flipped = flipped;
    }
    // THE ROWS THAT WERE ALREADY THERE COUNT TOO.
    //
    // "Fresh" found the rows we made and, by construction, excluded every row the form started
    // with — so on a group the site opens with two blank rows we filled the two we added and
    // left the original two empty. The read-back showed exactly that: two good entries sitting
    // beside "Item #1 Item #2 Item #3 Item #4", and the site refused the lot, because
    // ["{...}", "{...}", "", ""] is not a valid set of JSON strings.
    //
    // A fresh row is still the thing that tells us WHERE the rows live — the group heading's
    // own element holds none. So climb from one of them until the container holds more of them,
    // and take the lot. Bounded, and never past a container that holds a file slot, which is
    // the form rather than the group.
    const allRows = () => {
        const made = fresh();
        if (!made.length) return rowsOf(group);
        let best = made, holder = made[0].parentElement;
        for (let up = 0; up < 6 && holder; up++) {
            if (holder.querySelectorAll('input[type=file]').length) break;
            const here = rowsOf(holder);
            if (here.length > best.length) best = here;
            holder = holder.parentElement;
        }
        return best;
    };
    const boxesIn = allRows;
    // TAGGED, NOT WRITTEN. Setting .value through the native setter and firing input/change is
    // enough for most of this site's fields and was NOT enough here: the two rows held exactly
    // the right JSON — ['{\"x\": 672, ...}', '{\"x\": 1247, ...}'] — and the site still
    // refused them, because a repeating group's rows are controlled by React state that a
    // synthetic event on the element never reached. So the rows are marked here and Playwright
    // types into them, which is a real keyboard and cannot be ignored.
    // EVERY ROW THAT EXISTS GETS FILLED, not just the ones we meant to make.
    //
    // This tagged `want` of them and left the rest alone, and the rest were not nothing: the
    // live read-back found the two we filled sitting beside "Item #1 Item #2 Item #3 Item #4".
    // Four rows, two filled, and the site was sent ["{...}", "{...}", "", ""] — which is
    // precisely what "your keypoints are not in a valid JSON format" means, because an empty
    // string is not JSON. Six runs of arguing about quote marks, and the answer was two blank
    // rows nobody was counting.
    //
    // Capped, because a runaway group should not turn into forty keystroke sequences.
    const boxes = boxesIn().slice(0, 8);
    boxes.forEach((el, i) => el.setAttribute('data-otoy-shape-row', String(i)));
    // WHEN THERE ARE STILL NO ROWS, SAY WHAT IS IN THERE INSTEAD. "{added: 4, rows: 0}" is a
    // dead end — it says the group was found and nothing was recognised, and leaves the next
    // person to guess at the shape from outside the browser. A census of the controls actually
    // present turns the next run into the answer.
    if (!boxes.length) {
        const census = {};
        for (const el of group.querySelectorAll('input,textarea,select,button,[contenteditable]')) {
            if (!vis(el)) continue;
            const key = el.tagName.toLowerCase()
                + (el.getAttribute('type') ? '[' + el.getAttribute('type') + ']' : '')
                + (el.isContentEditable ? '(editable)' : '');
            census[key] = (census[key] || 0) + 1;
        }
        return {added, rows: 0, tagged: 0, flipped: args._flipped || 0, holds: census,
                text: (group.innerText || '').replace(/\s+/g, ' ').slice(0, 160)};
    }
    return {added, rows: boxes.length, tagged: boxes.length, flipped: args._flipped || 0};
}""")
