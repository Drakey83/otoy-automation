"""Getting a file into a slot on the form.

The largest single job in the automation, and the one with the most ways to go wrong: finding
which slots a model has, working out what each one accepts, choosing between a local file and
the site's own picker, driving the file chooser, getting past the crop dialog, waiting for the
upload to actually resolve rather than merely appear to, and checking afterwards that the file
sitting in the slot is of the type that slot wanted.

WHY SO MUCH OF THIS IS DEFENSIVE. Nearly every guard here exists because of a specific failure
that took days to find:

  * Multi-slot models bleed into each other. A helper that climbed the whole form to work out
    what a slot wanted would read a SIBLING slot's label and upload an image into an audio
    box. The type check before Create is the backstop for that, and it must stay.
  * "Empty" is not obvious. A slot showing a Clear button was read as empty, so the run
    uploaded again and again and then reported that it could not press Create — the
    weeks-long bug that was eventually traced to one truthy test.
  * An upload that has appeared is not an upload that has finished. The blob has to resolve
    before Create, or the site receives a form referring to nothing.

The dependency arrow points one way: this needs oa_media_pools to choose a file, and nothing
from the engine at all.
"""
import asyncio as _asyncio_mod
import inspect as _inspect
import os as _os
import re as _re_btn
import time as _time_mod

import environment_config as _env_cfg
import oa_masks as _masks
from oa_slot_boundary import ACCEPTS_IMAGE_JS, with_slot_stop, SLOT_SCOPE_JS
from oa_current_model import RUN, _records_a_failed_upload, record_uploaded_image
from oa_learning import note_landing, reset_upload_sources
from oa_media_pools import (
    _AUDIO_EXTS, _IMG_EXTS, _LOCAL_AUDIO, _LOCAL_IMAGES,
    _LOCAL_IMAGES_BODY, _LOCAL_IMAGES_GARMENT, _LOCAL_IMAGES_PRODUCT,
    _LOCAL_VIDEOS, _VIDEO_EXTS, _audio_pool_for_model, _image_pool_for_model,
    _pick_local_media, _video_pool_for_model,
)
from oa_model_knowledge import (_load_model_schemas, _schema_file_media_type,  # noqa: F401
                               a_file_of_this_kind_is_dropped_by,
                               a_slot_no_file_of_ours_belongs_in)


# Resolved ONCE per process launch from environment_config (which reads
# ui_prefs.json's "activeEnvironment" + environments.json). Each run is its
# own subprocess (see server.py), so there's no need to re-read mid-process —
# switching environments takes effect on the NEXT launched run, which is
# exactly when the dashboard's own confirm-and-reconcile flow expects it to.
BASE_URL = _env_cfg.base_url()


# The DEV backend cannot fetch ANY external URL (proven live — even the site's
# own documented example URLs fail). So URL-mode media fallbacks are dead ends
# on dev and must never fire there; they turn a working local upload into a
# misleading "couldn't load the image from the URL" failure. betaprod/prod may
# be able to fetch, so this is env-gated, not a hard removal.
_IS_DEV_ENV = 'dev.otoy' in (BASE_URL or '').lower()













def _media_type_from_hints(accepts, hint_texts):
    """Infer 'image' | 'video' | 'audio' from a file input's `accept` attribute(s)
    and any visible 'Supported formats: …' helper text on the page. Returns None
    when the signals are ambiguous/absent.

    This is the ground-truth the SLOT itself advertises — used so we never feed a
    video into an image slot again (the BiRefNet 'Background removal : Seg' bug:
    a .mp4 went into a JPG/PNG-only slot → 'Unsupported file type' → Create
    disabled → model failed). MIME families are the strongest signal; explicit
    format/extension mentions are the fallback."""
    blob = ' '.join((accepts or []) + (hint_texts or [])).lower()
    if 'video/' in blob: return 'video'
    if 'audio/' in blob: return 'audio'
    if 'image/' in blob: return 'image'
    import re as _re
    if _re.search(r'\b(mp4|mov|webm|avi|mkv)\b', blob):        return 'video'
    if _re.search(r'\b(mp3|wav|flac|m4a|ogg|aac)\b', blob):    return 'audio'
    if _re.search(r'\b(jpe?g|png|gif|webp|bmp|tiff?|heic)\b', blob): return 'image'
    return None




# Multi-view 3D slot label → reference image filename mapping.
# Exact uppercase labels (fast path). Falls back to _match_slot_to_image() for fuzzy.
_SLOT_TO_IMAGE = {
    "INPUT IMAGE FILE":        "front.jpg",
    "INPUT IMAGE":             "front.jpg",
    "FRONT IMAGE FILE":        "front.jpg",
    "FRONT IMAGE":             "front.jpg",
    "FRONT VIEW":              "front.jpg",
    "FRONT VIEW FILE":         "front.jpg",
    "BACK IMAGE FILE":         "back.jpg",
    "BACK IMAGE":              "back.jpg",
    "BACK VIEW":               "back.jpg",
    "REAR IMAGE FILE":         "back.jpg",
    "LEFT IMAGE FILE":         "left.jpg",
    "LEFT IMAGE":              "left.jpg",
    "LEFT VIEW":               "left.jpg",
    "RIGHT IMAGE FILE":        "right.jpg",
    "RIGHT IMAGE":             "right.jpg",
    "RIGHT VIEW":              "right.jpg",
    "TOP IMAGE FILE":          "top.jpg",
    "TOP IMAGE":               "top.jpg",
    "TOP VIEW":                "top.jpg",
    "BOTTOM IMAGE FILE":       "bottom.jpg",
    "BOTTOM IMAGE":            "bottom.jpg",
    "LEFT FRONT IMAGE FILE":   "front_left.jpg",
    "RIGHT FRONT IMAGE FILE":  "front_right.jpg",
    "FRONT LEFT IMAGE FILE":   "front_left.jpg",
    "FRONT LEFT IMAGE":        "front_left.jpg",
    "FRONT LEFT VIEW":         "front_left.jpg",
    "FRONT RIGHT IMAGE FILE":  "front_right.jpg",
    "FRONT RIGHT IMAGE":       "front_right.jpg",
    "FRONT RIGHT VIEW":        "front_right.jpg",
    "SIDE IMAGE FILE":         "left.jpg",
    "SIDE IMAGE":              "left.jpg",
    "SIDE VIEW":               "left.jpg",
    "REFERENCE IMAGE":         "front.jpg",
    "REFERENCE IMAGE FILE":    "front.jpg",
    "SUBJECT IMAGE":           "front.jpg",
    "MAIN IMAGE":              "front.jpg",
    "PRIMARY IMAGE":           "front.jpg",
}


def _match_slot_to_image(label: str):
    """Fuzzy keyword match: slot label text → reference image filename.

    Compound matches (front+left) checked before single-word matches so
    "FRONT LEFT VIEW" → front_left.jpg, not front.jpg.
    Returns None if label contains a direction with no reference image (bottom),
    or None if the label carries no direction signal at all.
    """
    n = label.lower()
    # Compound directional — checked first (more specific)
    if ('front' in n or 'forward' in n) and 'left' in n:  return 'front_left.jpg'
    if ('front' in n or 'forward' in n) and 'right' in n: return 'front_right.jpg'
    if ('front' in n or 'forward' in n) and 'top' in n:   return 'front_top.jpg'
    # Single directional
    if 'front' in n or 'forward' in n: return 'front.jpg'
    if 'back' in n or 'rear' in n:     return 'back.jpg'
    if 'left' in n:                    return 'left.jpg'
    if 'right' in n:                   return 'right.jpg'
    if 'top' in n or 'overhead' in n:  return 'top.jpg'
    if 'bottom' in n or 'below' in n:  return 'bottom.jpg'
    if 'side' in n:                    return 'left.jpg'
    # Generic "input", "main", "reference", "primary", "subject" → main front view
    if any(k in n for k in ('input', 'main', 'reference', 'primary', 'subject', 'source')):
        return 'front.jpg'
    return None


# ── IS THIS SLOT MARKED "Required"? — one rule, written once ─────────────────────────────────
#
# A JavaScript fragment rather than a function, because it runs inside page.evaluate and each
# caller needs it in a different surrounding program. Interpolated with an f-string, so the
# climb ceiling can differ per caller — see below, that difference is real.
#
# WHAT IT DOES. From a Browse button, climb toward the ancestors looking for a small childless
# element whose text is "Required". Stop the moment a container holds more than one Browse
# button: past that point a marker could belong to a SIBLING slot, and mis-reading a
# neighbour's Required label is the long-running "Could not click Create" failure class.
#
# THE CEILING IS A PARAMETER, NOT A NUMBER TO UNIFY. The two live callers pass 12 and 14, and
# that looked like drift worth flattening — it is not. 12 is a REQUIRED-search budget: the
# climb exists to find the marker. 14 is a LABEL-search budget in the multi-view 3D profile,
# whose loop exits on `if (label) break` and finds Required only as a by-product; the
# all-caps section header it is really after ("FRONT LEFT IMAGE") sits higher up than the
# Required chip. Unifying downward would cut two levels off that label search, and the label
# is not cosmetic — it decides which reference image goes in which slot. Unifying upward
# would widen a search whose scope was chosen for a different job. The numbers have separate
# origins in the history and answer separate questions; only the RULE was duplicated.
_REQUIRED_MARKER_JS = """
    const browseCountIn = el => Array.from(el.querySelectorAll('button'))
        .filter(b => VISIBLE(b) && /browse/i.test(b.textContent)).length;
    const hasRequiredIn = el => Array.from(el.querySelectorAll('*')).some(
        e => VISIBLE(e) &&
             e.children.length === 0 &&
             /(^|\\s)required\\b/i.test((e.textContent || '').trim()) &&
             (e.textContent || '').trim().length <= 20
    );
"""


# _media_slot_is_required LIVED HERE AND WAS DEAD.
#
# 40 lines carrying the third copy of the Required-marker rule, imported by the engine and
# called by nothing in the repo. Its gate was deliberately removed for Sam 3 (see the note in
# oa_profiles' generic media fill), and the function was left behind.
#
# Deleted rather than kept "in case", because it was not merely unused — it disagreed with the
# live one. Its own docstring says "if no Browse button exists at all, return True (assume
# required)", while _has_unfilled_required_media_slot below deliberately returns FALSE in that
# case. Anyone reviving it would have got the opposite answer to the code beside it.



async def _has_unfilled_required_media_slot(page) -> bool:
    """Like _media_slot_is_required, but returns False (not True) once zero
    'Browse Uploaded Files' buttons remain — i.e. this is a real "is there still
    a required slot to fill" check, safe to use as a loop condition.

    _media_slot_is_required's "no Browse button = assume required" fallback
    exists for the single-shot call site (a model with no upload UI at all
    yet, before its first slot renders); reusing it as a loop condition after
    slots start getting filled would loop forever once every slot's Browse
    button has already been replaced by an uploaded-file thumbnail. Live-
    confirmed via Image Apps v2 (Virtual Try-on): "Person Image File" and
    "Clothing Image File" are two SEPARATE Required slots, but the type-based
    fallback (used when this model has no model_requirements.json entry) only
    ever called upload_image_from_platform() once, leaving the second slot
    empty and the Create button permanently disabled.
    """
    try:
        # 12 is this caller's REQUIRED-search budget — see the note on _REQUIRED_MARKER_JS
        # for why it is not the same number as the multi-view profile's, and must not be
        # made the same number.
        return await page.evaluate(with_slot_stop("""() => {
            %s
            const browseBtns = Array.from(document.querySelectorAll('button'))
                .filter(b => VISIBLE(b) && /browse/i.test(b.textContent));
            return browseBtns.some(btn => {
                let el = btn.parentElement;
                for (let i = 0; i < 12; i++) {
                    if (!el) break;
                    // Stop before a container shared by 2+ Browse buttons — a "Required"
                    // marker found past that point could belong to a SIBLING slot rather
                    // than this one. This function is an aggregate OR across all slots so a
                    // bleed rarely changes its true/false answer, but scope it anyway for
                    // consistency with the per-slot fixes elsewhere.
                    if (browseCountIn(el) > 1) break;
                    if (hasRequiredIn(el)) return true;
                    el = el.parentElement;
                }
                return false;
            });
        }""" % _REQUIRED_MARKER_JS))
    except Exception as _e:
        # NOT FLIPPED TO True, DELIBERATELY, and the docstring above says why: this is a LOOP
        # CONDITION, and answering "yes, a required slot is still unfilled" when the page cannot be
        # read loops forever. That hang is a worse failure than the one below.
        #
        # But a silent False is indistinguishable from a genuine "everything required is filled",
        # so it is said out loud. _ensure_prompt_and_required_filled re-checks every required field
        # by read-back immediately before Create, so an actually-empty slot is still caught — this
        # warning is what makes it possible to tell WHY afterwards instead of guessing.
        print(f"    ⚠️  could not check for unfilled required slots ({type(_e).__name__}) — "
              f"treating it as none remaining, the only answer that cannot hang. The pre-Create "
              f"failsafe is the real guard.")
        return False




async def _fill_tryon_upload_images(page):
    """General (not model-specific) fallback for models with a CONTENT-
    SPECIFIC image-upload slot identifiable by its own nearby label text —
    "Garment Image"/"Human Image" (Cat-VTON, Image Apps v2 (Virtual Try-on)),
    "Product Image"/"Person Image" (Image Apps v2 (Product Holding)) —
    confirmed live 2026-07-10 as real file-upload widgets, as opposed to
    Fashn Tryon v1.5's URL-paste textareas (_GARMENT_URL_POOL/pickBank()
    handles those separately). A random general-pool image has no guarantee
    of showing an isolated garment/product or a full person, the same
    problem images_face/images_body solve for their own fields. Models whose
    slot is only GENERICALLY labeled ("Image File", no "product"/"garment"
    in its own text) are instead routed by model name via
    _image_pool_for_model (_PRODUCT_MODEL_RE/_SKETCH_MODEL_RE) — this
    function only catches slots identifiable from their OWN label, which is
    what's needed when 2+ DIFFERENT-content slots share one page. Matched by
    each input's own nearby label text, so any future model shaped the same
    way is covered too. Returns True if it filled at least one slot.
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
            // Only ever treat an IMAGE-accepting slot as a garment/person/
            // product image slot — same whole-form-text risk as the frame pair.
""" + ACCEPTS_IMAGE_JS + """
            let garmentIdx = -1, personIdx = -1, productIdx = -1;
            inputs.forEach((inp, idx) => {
                if (!acceptsImage(inp)) return;
                const ctx = ctxFor(inp);
                if (garmentIdx < 0 && /\\bgarment\\b|\\bclothing\\b/.test(ctx)) garmentIdx = idx;
                else if (productIdx < 0 && /\\bproduct\\b/.test(ctx)) productIdx = idx;
                else if (personIdx < 0 && /\\bhuman\\b|\\bperson\\b/.test(ctx)) personIdx = idx;
            });
            return {garmentIdx, personIdx, productIdx};
        }"""))
        # A TRY-ON FORM IS A PAIR, and requiring the pair is the whole fix (2026-08-24).
        # This ran unconditionally for EVERY model, pre-roll, and a lone "person"/"human"
        # anywhere in a single-slot form's text (ubiquitous in tooltips and examples) made
        # an ordinary I2V model silently swallow a body-pool image — the slot then hid its
        # Browse button, the picker "would not open", and the rescue piled a second pool
        # file on top: the owner's marked cards, mechanised. Cat-VTON and Product Holding
        # (this function's actual reason to exist) always show TWO matched slots; a form
        # with fewer is not a try-on and is left to the split door. Single-slot garment
        # models are already routed by model name in _image_pool_for_model.
        matched = {k: v for k, v in (idxs or {}).items()
                   if isinstance(v, (int, float)) and v >= 0}
        if len(matched) < 2:
            return False
        filled = False
        for key, folder in (('garmentIdx', _LOCAL_IMAGES_GARMENT),
                            ('productIdx', _LOCAL_IMAGES_PRODUCT),
                            ('personIdx', _LOCAL_IMAGES_BODY)):
            idx = idxs.get(key, -1)
            if idx is not None and idx >= 0:
                local = _pick_local_media(folder, _IMG_EXTS, media_type='image')
                if local:
                    # Garment/person/product slots are images → universal path.
                    await _upload_image_smart(page, idx, local)
                    print(f"  tryon-fill: slot#{idx} ({key[:-3]}) <- {_os.path.basename(local)}")
                    note_landing('image', 'curated', 'tryon pool routing')
                    filled = True
        return filled
    except Exception as e:
        print(f"  _fill_tryon_upload_images error: {e}")
        return False


async def _upload_local_file_by_label(page, file_path, label_words, accept_hint):
    """Upload straight into the file input whose OWN nearest label contains
    ALL of label_words (e.g. ['first','audio'] to hit "First Audio File", not
    its "Second Audio File" sibling) — checked BEFORE the generic type/isEmpty
    matching in _upload_local_file, which is vulnerable to a "sibling bleed"
    on any multi-slot-of-one-type page (confirmed live 2026-07-10 on "AI
    Avatar (multi)": walking up enough ancestors to see a "Supported Formats"
    line or a Remove button eventually reaches a container shared by ALL file
    slots, so a filled sibling's Remove button or label text gets mistaken
    for THIS slot's own state). A schema field's own title/key words (first/
    second/last/etc.) are a distinguishing signal no amount of ancestor-
    walking can substitute for. Returns True on success, False if no
    confidently-matching label was found (caller then falls back to
    _upload_local_file's generic matching)."""
    try:
        idx = await page.evaluate(with_slot_stop("""({words, hint}) => {
            const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
            let best = -1;
            inputs.forEach((inp, i) => {
                if (best >= 0) return;
                // Nearest label is usually 1-3 ancestors up — stop as soon as
                // we cross into a container holding more than one file input
                // (that's a sibling's territory, not this slot's own label).
                let el = inp.parentElement, label = '';
                for (let d = 0; d < 4 && el; d++) {
                    if (SLOT_STOP(el)) break;
                    const t = (el.textContent || '').toLowerCase();
                    if (t && t.length < 60) label = t;   // short text = a real label, not a huge wrapper
                    el = el.parentElement;
                }
                if (!words.every(w => label.includes(w))) return;
                // TYPE-SAFETY (2026-07-21, user: no model should EVER upload the
                // wrong file type): a label word like "url" matches BOTH "image
                // url" and "audio url" slots, so a label match alone put audio
                // into the IMAGE slot (OmniHuman). Before accepting this slot,
                // confirm it doesn't explicitly require a DIFFERENT media type.
                //
                // The same one rule as everywhere else — its own accept attribute first, then
                // its own words. This asked the question by hand and got a different answer
                // from the floor the file lands on; see SLOT_TYPE in oa_slot_boundary.
                const slotType = SLOT_TYPE(inp);
                if (slotType && slotType !== hint) return;   // wrong-type slot → skip this match
                best = i;
            });
            return best;
        }"""), {"words": label_words, "hint": accept_hint})
        if idx < 0:
            return False
        # Images → universal chooser+crop-OK path (stores the file for
        # reference/crop widgets); video/audio → plain input change.
        if accept_hint == 'image':
            return await _upload_image_smart(page, idx, file_path)
        await place_file_in_slot(page, idx, file_path)
        await _wait_for_the_upload_to_start(page)
        return True
    except Exception as e:
        print(f"  _upload_local_file_by_label error: {e}")
        return False













async def _slot_media_types_present(page):
    """Return the SET of media types ('image'/'video'/'audio') this form has a
    file slot for, regardless of whether each slot is currently filled. Used by
    the edit-verification pass to decide which media pickers to re-run when it
    chooses to CHANGE the uploaded files (a real user editing a generation often
    swaps the inputs, not just the prompt)."""
    try:
        types = await page.evaluate(with_slot_stop(r"""() => {
            const kw = MEDIA_KW_WORDS;
            const detect = (accept, text) => {
                const fmt=(text||'').match(/supported formats?:\s*([^.]*)/i);
                const blob=((accept||'')+' '+(fmt?fmt[1]:'')).toLowerCase();
                for (const t of ['video','audio','image']) if (kw[t].some(k=>blob.includes(k))) return t;
                const full=((accept||'')+' '+(text||'')).toLowerCase();
                for (const t of ['video','audio','image']) if (kw[t].some(k=>full.includes(k))) return t;
                return null;
            };
            const ownScopeLimit = el => (SLOT_STOP(el));
            const inputs=Array.from(document.querySelectorAll('input[type="file"]'));
            const out=new Set();
            for (const inp of inputs){
                let el=inp.parentElement, text='';
                for(let d=0;d<6&&el;d++){ if(ownScopeLimit(el))break; const t=el.textContent||'';
                    if(/supported format|\.(jpg|png|mp4|mov|mp3|wav)|(image|video|audio)\s*file/i.test(t)){text=t;break;} el=el.parentElement;}
                const ty=detect(inp.getAttribute('accept')||'', text);
                if(ty) out.add(ty);
            }
            return Array.from(out);
        }"""))
        return set(types or [])
    except Exception:
        return set()




async def _describe_required_media_we_never_filled(page, platform_name):
    """Name the required picture/audio/video slots that nothing of ours ever went into.

    THE MISSING LINK IN THE 'WHY WOULD CREATE NOT PRESS' CHAIN, and the reason six failures
    in one run all reported the same false sentence. That chain asks the schema about text and
    URL boxes, then asks the form which controls IT marks Required, then asks the page for an
    error message — and nothing in it asks about a FILE slot. So a model whose only unmet
    requirement was a picture fell all the way through to "every required field is filled",
    which was flatly untrue and sent the next person hunting the wrong thing. It cost most of
    an afternoon.

    Asked of our own record rather than the page, for exactly the reason the fill now is: a
    slot showing the previous model's leftover picture looks filled from the DOM and is empty
    to the site. Conservative in the same way as its neighbours — it names a field only when
    the schema says that field is required AND we recorded no upload of its type at all, so
    a slot the site filled from a default is never reported as missing.
    """
    try:
        schemas = await _load_model_schemas(page)
        schema = (schemas or {}).get(platform_name) or {}
        required = schema.get("required") or []
        props = schema.get("properties") or {}
        if not required:
            return ""
        have = set(_SLOT_LOADED.values())
        missing = []
        for key in required:
            spec = props.get(key)
            mtype = _schema_file_media_type(key, spec)
            if not mtype or mtype in have:
                continue
            title = ((spec or {}).get("title") or key).strip()
            missing.append("%s (%s)" % (title, mtype))
        return ", ".join(missing)
    except Exception:
        return ""






async def _dismiss_file_preview_modal(page, check_edit=True):
    """Handle the file modal that opens after selecting/uploading an image.

    Two variants — and they need OPPOSITE actions:
      • "Edit Uploaded File"  — image editor (crop/filter/resize). Must click **OK**
        to APPLY the edit and actually attach the image to the slot. Clicking
        Cancel/Close/× here DISCARDS the image — the slot stays empty and Create
        stays disabled. (This was the bug breaking 3D / image-input models.)
      • "View Uploaded File"  — read-only preview. Click Close/× to dismiss.

    check_edit=False skips the Edit modal check entirely (use before "Use selected
    file" is clicked, when the Edit modal cannot possibly appear yet — avoids a
    4-second wasted wait that was delaying every image upload).
    """
    async def _click_modal_button(button_labels):
        coords = await page.evaluate(with_slot_stop("""(labels) => {
            const dialog = document.querySelector('[role="dialog"]');
            const root = VISIBLE(dialog) ? dialog : document.body;
            const btns = Array.from(root.querySelectorAll('button'))
                .filter(b => VISIBLE(b));
            for (const want of labels) {
                const el = btns.find(b => {
                    const t = (b.textContent || '').trim();
                    const lbl = (b.getAttribute('aria-label') || '').trim();
                    return t === want || lbl === want;
                });
                if (el) {
                    const r = el.getBoundingClientRect();
                    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                }
            }
            return null;
        }"""), button_labels)
        if coords:
            await page.mouse.click(coords['x'], coords['y'])
            await page.wait_for_timeout(400)
            return True
        return False

    # ── Edit modal → OK (apply the image) ─────────────────────────────────
    # The "Edit Uploaded File" modal does NOT always use role="dialog".
    # Find it by its title text, then click OK via real mouse coordinates.
    # Skip entirely when called before "Use selected file" (check_edit=False).
    if check_edit:
        # Poll (in JS) for the OK button to appear, but return its COORDINATES
        # rather than clicking it in JS — then click with page.mouse below.
        # FIX (2026-07-14 audit): the old code did `ok.click()` inside the poll,
        # a raw JS click; this exact React app is documented throughout this
        # file to SWALLOW .click() mid-render (model selector, Create, picker
        # options all use mouse coords for this reason). A swallowed OK here
        # discards the crop edit → the image never attaches → "Missing Image
        # Url" — the precise failure this handler exists to prevent. Now it
        # returns coords and we do a real pointer click, consistent with the
        # View-close path just below.
        ok_coords = await page.evaluate("""() => new Promise(resolve => {
            let tries = 0;
            const attempt = () => {
                // Fast-fail on first try if no dialog is open — avoids 5s wait per call.
                if (tries === 0 && !document.querySelector('[role="dialog"]')) {
                    resolve(null); return;
                }
                const ok = Array.from(document.querySelectorAll('button')).find(
                    b => b.textContent.trim() === 'OK' || b.textContent.trim() === 'Ok');
                if (ok) {
                    ok.scrollIntoView({block: 'center'});
                    const r = ok.getBoundingClientRect();
                    resolve({ x: r.left + r.width / 2, y: r.top + r.height / 2 });
                } else if (tries++ < 25) {
                    setTimeout(attempt, 200);
                } else {
                    resolve(null);
                }
            };
            attempt();
        })""")
        if ok_coords:
            await page.mouse.click(ok_coords['x'], ok_coords['y'])
            print("    handle_file_modal: Edit OK clicked (mouse)")
            await page.wait_for_timeout(600)
            return
        # No OK button appeared in 5s — not an Edit modal, fall through to View handler

    # ── View modal → Close (dismiss preview) ──────────────────────────────
    # ASK BEFORE WAITING. `wait_for(visible, 1500)` pays the FULL 1500 ms whenever the thing is
    # absent, and absent is the normal case: most uploads raise no preview modal at all. Thirteen
    # call sites, roughly three and a half fires per media-bearing model, is around fifty minutes
    # of a full run spent proving a modal is not on screen.
    #
    # The Edit branch above already learned this and grew a fast-fail; the `check_edit=False`
    # opt-out was added for the same reason and does not reach here, so six callers believe they
    # have opted out of a wait they are still paying.
    #
    # A count() is immediate and answers the common case exactly. The wait is kept for the case
    # where the element EXISTS but has not painted yet — that is the one a count cannot answer,
    # and it is short because we already know the node is there.
    try:
        if await page.get_by_text("View Uploaded File").count() == 0:
            return
        await page.get_by_text("View Uploaded File").wait_for(state="visible", timeout=1500)
        # The close button is often an icon-only SVG (no text) — find it by position:
        # top-right area of the modal, small button, near the modal's header.
        close_coords = await page.evaluate(with_slot_stop("""() => {
            // Try text/aria match first
            const btns = Array.from(document.querySelectorAll('button'))
                .filter(b => VISIBLE(b));
            for (const want of ['Close', '×', '✕', '✖']) {
                const el = btns.find(b =>
                    b.textContent.trim() === want ||
                    (b.getAttribute('aria-label') || '').trim() === want);
                if (el) {
                    const r = el.getBoundingClientRect();
                    return { x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) };
                }
            }
            // Fallback: find the modal, look for a small button in its top-right corner
            const titleEl = Array.from(document.querySelectorAll('*')).find(el =>
                VISIBLE(el) && el.textContent.trim() === 'View Uploaded File' &&
                el.children.length === 0);
            if (titleEl) {
                let modal = titleEl.parentElement;
                for (let i = 0; i < 8 && modal; i++) {
                    const r = modal.getBoundingClientRect();
                    if (r.width > 200 && r.height > 200) break;
                    modal = modal.parentElement;
                }
                if (modal) {
                    const mr = modal.getBoundingClientRect();
                    // Small button in the top-right quadrant
                    const closeBtn = Array.from(modal.querySelectorAll('button')).find(b => {
                        const br = b.getBoundingClientRect();
                        return br.right > mr.right - 80 && br.top < mr.top + 80 &&
                               br.width < 60 && br.height < 60 && VISIBLE(b);
                    });
                    if (closeBtn) {
                        const r = closeBtn.getBoundingClientRect();
                        return { x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) };
                    }
                }
            }
            return null;
        }"""))
        closed = False
        if close_coords:
            await page.mouse.click(close_coords['x'], close_coords['y'])
            closed = True
        if not closed:
            await page.keyboard.press("Escape")
        await page.wait_for_timeout(300)
        print(f"    handle_file_modal: closed 'View Uploaded File' (coords={close_coords})")
        return
    except Exception:
        pass

















# Requests the site makes while uploading a chosen file to its own storage.
# Confirmed live via [NET] logging (2026-07-13): a local upload fires
# POST /api/account/files → PUT to a Cloudflare R2 bucket → PUT
# /api/account/files/{id} (finalize). The form's URL field only becomes a
# REAL, backend-fetchable link once that finalize lands — and the on-screen
# blob:→https swap can happen BEFORE it does, which is why models kept
# failing "We couldn't access the file from the URL you provided" AFTER the
# job started: the generation backend fetched a not-yet-finalized upload URL.
_UPLOAD_REQ_RE = _re_btn.compile(r'/api/account/files|cloudflarestorage\.com|/upload', _re_btn.I)


# Session-level upload tracker: ONE set of network listeners covers every
# upload path (there are 8+ set_input_files call sites), so the "wait for the
# server-side upload to finish" logic lives in exactly one place — a single
# drain wait right before Create (see _wait_uploads_idle) — instead of being
# wired, and inevitably missed, per site. Keyed by page identity so a fresh
# page (relaunch) re-attaches cleanly.
# `pending` maps each in-flight upload request to the moment it started, rather than keeping a
# bare count. Two things need that: a request the browser abandons on navigation fires no
# completion event at all, so a counter can only ever drift upward — and with start times, one
# that outlives any plausible upload can be aged out instead of blocking the drain forever.
_UPLOAD_TRACKER = {'page_id': None, 'pending': {}, 'writes': 0}

# Longer than any real upload finalize observed on this site, and shorter than the drain ceiling
# in _wait_uploads_idle — so a request that somehow never reports back ages out DURING the drain
# rather than making every model pay the full twenty seconds.
_UPLOAD_STALE_S = 12.0


def _uploads_in_flight():
    """How many uploads are genuinely still going, ignoring any the browser abandoned."""
    if not _UPLOAD_TRACKER['pending']:
        return 0
    cutoff = _time_mod.time() - _UPLOAD_STALE_S
    for key, started in list(_UPLOAD_TRACKER['pending'].items()):
        if started < cutoff:
            del _UPLOAD_TRACKER['pending'][key]
    return len(_UPLOAD_TRACKER['pending'])

# What WE last loaded into each file slot, by input index: {0: 'video', 1: 'image'}.
#
# Ground truth, and the reason it exists. _verify_and_fix_file_types used to work out what
# was in a slot by looking at the page, and a video slot renders its POSTER STILL before it
# renders a <video> — sometimes before the <video> element exists at all. In that window the
# only thing in the slot is an <img>, so the check concluded 'this video slot contains an
# image', deleted a correct file, uploaded another, and hit the same window again. Measured:
# 44 rounds across 20 models, ~23s each, about eight minutes of one run.
#
# No amount of DOM cleverness settles that reliably, because the page genuinely does show an
# image at that instant. But we KNOW what we uploaded — so we ask ourselves instead of
# asking the page. The DOM check stays for slots we did not fill (something the site or an
# earlier model left behind), which is the case it was written for.
#
# Mutated in place and cleared per model by reset_slot_record(); never rebound, so importing
# it by name across modules is safe.
_SLOT_LOADED = {}

def reset_slot_record():
    """Forget what was in the slots. Called when the form is reset for a new model — a stale
    record would vouch for a file that is no longer there."""
    _SLOT_LOADED.clear()
    _masks.forget_every_slot_file()
    # AND THE UPLOAD-SOURCE RECORD (who supplied each media type: our pools or the site's
    # picker) — it feeds the force-local latch, and a record left over from the previous
    # model would let one model's platform pick justify latching the next.
    reset_upload_sources()
    # AND FORGET WHAT WAS IN FLIGHT, for the same reason and a much more expensive one.
    #
    # The in-flight upload counter only ever went DOWN on `requestfinished` or `requestfailed`.
    # A request cancelled by a navigation fires NEITHER, and this run navigates between every
    # model — so each model could leave requests counted as in flight forever, on a counter that
    # was never reset because the page object stays the same all run.
    #
    # What that cost, measured from a live run's own timings: `_wait_uploads_idle` slept 1,011
    # seconds across 2,962 polls over 63 models — seventeen minutes, 71% of all the time the run
    # spent waiting, from one line. Every model paid the full 20-second drain ceiling waiting
    # for uploads that had finished long ago, and it got worse as the run went on because the
    # phantom count only ever grew. From outside that is a run that starts fine and progressively
    # stalls, which is exactly how it was reported.
    _UPLOAD_TRACKER['pending'].clear()


def record_slot_upload(idx, media_type, file_path=None):
    """Remember that WE put `media_type` in slot `idx`, and which file it was — the path goes
    to oa_masks, the only thing that needs it: a mask must match the file in the sibling slot."""
    try:
        _SLOT_LOADED[int(idx)] = media_type
        if file_path:
            _masks.remember_slot_file(idx, file_path)
    except Exception:
        pass


def we_uploaded_media_of_type(media_type):
    """Did WE put a file of this kind into this model's form? Read from the same record.

    WHY THE HEALER NEEDS TO ASK. A rejection can name a file that does not exist. AI Avatar
    (multi-text) has one image slot and two text boxes — the speech is TYPED, and the site makes
    the audio from it — and its rejection was:

        Your audio is too short. Please upload an audio file that is at least 5 seconds long,
        or reduce the number of frames you are requesting.

    Reading only the words, "please upload an audio file" is plainly about an upload, so the cure
    chosen was "remember that this model needs audio of at least 5.2 seconds and pick a longer
    clip next time". There is no clip. The cure could not apply, it reported success, and the two
    cures that WOULD have worked — type more words, ask for fewer frames — never ran. Nine
    consecutive failures on one model, each one identical.

    The words are the site's; the record is ours. When they disagree about whether a file was
    uploaded at all, the record is the one that knows."""
    return any(v == media_type for v in _SLOT_LOADED.values())


def forget_slot_upload(idx):
    """Forget slot `idx` — call whenever a slot is CLEARED.

    The mirror of record_slot_upload, and it was missing. Two places empty a slot with
    set_input_files([]) — the reference-widget path that must clear a stale blob preview before
    re-uploading, and the create-time fill's cleanup — and neither told this record. A record
    that outlives the file it describes is worse than no record: the pre-Create fill loop treats
    that slot as already taken and skips it, so a slot that is genuinely empty never gets filled
    and Create stays disabled. Found by sweeping for the other half of the same problem rather
    than by anything failing."""
    try:
        _SLOT_LOADED.pop(int(idx), None)
        _masks.forget_slot_file(idx)
    except (TypeError, ValueError):
        pass


def _pool_for(media_type):
    """The folder and extensions THIS model draws a `media_type` file from.

    ONE COPY. Two if/elif chains resolved this independently, and one of them had no 'image'
    case at all — a chain that gains a case in one place and not the other is how a model ends
    up with the general pool where it needed its own (a speech model's voices, a body-shot
    model's pictures)."""
    per_model = {'video': (_video_pool_for_model, _VIDEO_EXTS),
                 'audio': (_audio_pool_for_model, _AUDIO_EXTS),
                 'image': (_image_pool_for_model, _IMG_EXTS)}.get(media_type)
    return ((per_model[0](RUN.model_name), per_model[1]) if per_model
            else _SLOT_FOLDERS.get(media_type, (None, None)))


def _media_type_of(file_path):
    """image / video / audio, from the file's own extension.

    The extension is the honest source here. Asking the page is exactly what does not work —
    see the note above this section: a video slot legitimately shows an <img> poster frame for
    a moment, and reading THAT is what deleted correct files 44 times in one run.

    A LIST is accepted because one real caller passes one: the multi-view 3D profile drops four
    to eight angles into a single dropzone. Its first entry decides the type — they are all the
    same kind by construction. Without this, str(list) would be parsed as a filename and every
    multi-view upload would record no type at all."""
    if isinstance(file_path, (list, tuple)):
        file_path = file_path[0] if file_path else ""
    ext = str(file_path or "").rsplit(".", 1)[-1].lower()
    if ext in _IMG_EXTS:
        return "image"
    if ext in _VIDEO_EXTS or ext in ("webm", "mkv", "avi", "m4v"):
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    return None


# IT CAN NOW GIVE UP, so it has to say so. The type check inside returns False when a slot
# wants a media type there is no local file for - leaving it empty rather than submitting a
# file the site will reject. That is a real 'tried and the slot is still empty', which is
# exactly what this decorator exists to put on the run. Before the check this function could
# only succeed or raise, which is why it never needed one.
@_records_a_failed_upload("a file")
# WAITING FOR THE UPLOAD REQUEST TO APPEAR, written out five times with the same explanation
# attached to each. The `w=...` default-argument binding is the load-bearing part: a bare
# closure would read whatever the counter held by the time it ran, and some of these sit inside
# a loop, where that is the difference between waiting for THIS upload and waiting for
# whichever one happened to finish last.
async def _wait_for_the_upload_to_start(page):
    _w0 = _UPLOAD_TRACKER['writes']
    await _settle_until(page, lambda w=_w0: _UPLOAD_TRACKER['writes'] > w
                        or _uploads_in_flight() > 0, 800)
    # Handed back because one caller checks it AFTERWARDS, to say whether the site ever
    # actually fetched the file — folding that variable away silently broke that check.
    return _w0


async def place_file_in_slot(page, idx, file_path, *, settle_ms=0):
    """Put a file into file-input `idx` AND record that we did.

    THE ONE PLACE THAT DOES BOTH, because doing them separately is what broke this.
    record_slot_upload was called from exactly ONE caller in the whole app — one branch of one
    profile handler — while files reach a slot through several other paths. So for most models
    _SLOT_LOADED was EMPTY, and it is described two modules away as "the ground truth — every
    slot WE filled for this model". Both things that read it were therefore inert:

      * the pre-Create fill loop passes its keys as `taken` and skips those slots. With no
        keys it skips nothing — and a slot filled through the site's own chooser+crop dialog
        reads as EMPTY in the DOM (the <input> stays empty, the placeholder text stays), which
        is the entire reason this record exists. So the loop could choose a slot it had
        already filled and stack a second file on it, which the code's own comment records as
        having "produced an image the site could not process".
      * the wrong-type failsafe compares each slot against what we put there. With nothing
        recorded it has nothing to compare, so it never fired.

    Nothing here changes how a file is placed — this only adds the record, at the moment the
    file lands, where it cannot be forgotten by a new caller."""
    # THE TYPE CHECK LIVES HERE NOW, and this is why. It used to live one level up, in
    # _upload_image_smart, which guarded exactly one direction: an IMAGE heading for a
    # video-or-audio slot. The opposite direction had no guard at all, and it is what shipped -
    # three Kling models failed a live run with 'Unsupported file type. Supported formats: JPG,
    # JPEG, PNG, GIF, WEBP' and the site naming the file it got: audio/x-m4a, audio/mpeg,
    # audio/flac. An audio file in an image slot, three times in one run, each one a wasted
    # Create press.
    #
    # A guard one level up can only cover the callers that go through it. There are eleven
    # callers of this function and only some pass through _upload_image_smart, so the ones that
    # do not had no protection in either direction. This is the floor every file lands on -
    # putting the check here is the difference between covering a path and covering the class.
    #
    # UNKNOWN IS NOT A MISMATCH. If the slot gives no usable signal, or the file's own type
    # cannot be read, the file goes in exactly as before: refusing on a guess would leave a
    # required slot empty, which fails a submit just as surely and for a reason nobody can see.
    # AND SOME SLOTS TAKE NO MEDIA AT ALL, whatever their `accept` says.
    #
    # The same floor argument as the type check below, one question earlier: that check asks
    # "is this the right KIND of file", and for Qwen 3 TTS's speaker-embedding slot every kind
    # is wrong — it wants a .safetensors tensor file, which no pool here holds and no run will
    # ever produce. The slot advertises audio, so `accept` says yes, the split door said yes,
    # and the platform picker said yes; three callers, one wrong answer each. This is where
    # they all land.
    # ASKED WITHOUT THE PAGE. The split door and the platform picker both hold a slot's own
    # heading already and ask the fuller question with it; this floor asks only the half that
    # needs nothing from the DOM, so it costs no round-trip and still catches the model this
    # was built for — Qwen 3 TTS, whose slot the page gives no heading to reason about.
    if a_slot_no_file_of_ours_belongs_in(RUN.platform_name or RUN.model_name):
        _kind = await _slot_media_type_at(page, idx)
        if _kind:
            RUN.slots_left_empty_on_purpose.add(_kind)
        print(f"  place_file_in_slot: slot#{idx} belongs to a model whose every file field "
              f"takes a format no media pool of ours holds — leaving it empty")
        return False

    mt = _media_type_of(file_path)
    want = await _slot_media_type_at(page, idx)
    # THE KIND-BASED HALF, asked with the slot's own kind now that it has been read anyway.
    # Seed Audio's image went in here three times after the door had refused the slot by
    # its heading — this landing knew the kind and never asked (2026-10-02).
    if want and a_file_of_this_kind_is_dropped_by(RUN.platform_name or RUN.model_name, want):
        RUN.slots_left_empty_on_purpose.add(want)
        print(f"  place_file_in_slot: slot#{idx} takes {want}, the side this model drops from "
              f"a pair it cannot send together — leaving it empty")
        return False
    if mt and want and mt != want:
        _folder, _exts = _pool_for(want)
        # NOT ONTO A SLOT WE ALREADY FILLED CORRECTLY. Substituting here is meant to rescue a
        # caller that aimed a file at the wrong slot — but if this slot already holds the right
        # KIND of file and we are the ones who put it there, a substitution stacks a second
        # file on top of a good one and still leaves the caller's own requirement unmet. The
        # honest answer is no: the caller learns its aim was wrong, and the pass that fills
        # empty slots gets its turn. (The site's own words for the stacked version, on Kling's
        # AI Avatar models: "We're unable to process this audio. Please upload as an MP3 or WAV
        # file" — about a picture.)
        if _SLOT_LOADED.get(idx) == want:
            print(f"  place_file_in_slot: slot#{idx} accepts {want} and already holds the "
                  f"{want} we put there — not stacking a second file on it")
            return False
        _right = _pick_local_media(_folder, _exts, media_type=want) if _folder else None
        if _right:
            print(f"  place_file_in_slot: slot#{idx} accepts {want} but was handed a {mt} "
                  f"({_os.path.basename(file_path)}) - substituting "
                  f"{_os.path.basename(_right)} instead")
            file_path, mt = _right, want
        else:
            # Leaving it empty is the better failure: the populate pass gets another go at it,
            # and an empty required slot is reported plainly instead of the site rejecting a
            # file we chose badly.
            print(f"  place_file_in_slot: slot#{idx} accepts {want} but was handed a {mt} "
                  f"and no local {want} is available - leaving it empty")
            return False
    # A SLOT THAT ISN'T THERE COSTS THIRTY SECONDS — set_input_files waits its whole timeout for an
    # element to appear. LTX v0.9.5 (Multi-cond.) has one image input and was asked for a second,
    # three times. A count answers it at once; a shorter timeout would still be a guess.
    if idx >= await page.locator('input[type="file"]').count():
        print(f"  place_file_in_slot: no slot#{idx} on this form")
        return False
    # AFTER the type correction above, so the mask matches a file of the kind this slot really
    # takes, and BEFORE the file lands, because the swap is the whole point.
    file_path = await _masks.the_file_this_slot_should_get(page, idx, file_path)
    await page.locator('input[type="file"]').nth(idx).set_input_files(file_path)
    if mt:
        record_slot_upload(idx, mt, file_path)
    if settle_ms:
        await page.wait_for_timeout(settle_ms)
    return True


def _ensure_upload_tracker(page):
    """Attach the in-flight-upload counter to `page` once. Idempotent per page.
    `writes` counts actual upload WRITES (POST/PUT to account/files or the R2
    bucket) — the definitive "a file was uploaded" signal (a GET on
    /api/account/files is just browsing and must not count). Used to confirm the
    chooser-upload path actually stored a file even when the on-screen preview
    stays a client-side blob:."""
    if _UPLOAD_TRACKER['page_id'] == id(page):
        return
    _UPLOAD_TRACKER['page_id'] = id(page)
    _UPLOAD_TRACKER['pending'].clear()
    _UPLOAD_TRACKER['writes'] = 0
    def _on_req(req):
        try:
            url = req.url or ''
            if _UPLOAD_REQ_RE.search(url):
                # KEYED ON THE REQUEST OBJECT ITSELF, so the completion below removes the right
                # one. A bare counter could not: it took any completion as cancelling any start,
                # so one request that never reported back left the count permanently high.
                #
                # And NOT keyed on id(req) — CPython reuses the id of a freed object, so a later
                # request could pop an earlier one's entry or inherit its age. Holding the object
                # is what makes the key stable; the per-model clear is what stops that being a
                # leak. (Written with id() first, and the test caught it immediately.)
                _UPLOAD_TRACKER['pending'][req] = _time_mod.time()
                if (req.method in ('POST', 'PUT')
                        and ('account/files' in url or 'cloudflarestorage' in url)):
                    _UPLOAD_TRACKER['writes'] += 1
        except Exception:
            pass
    def _on_done(req):
        try:
            _UPLOAD_TRACKER['pending'].pop(req, None)
        except Exception:
            pass
    try:
        page.on('request', _on_req)
        page.on('requestfinished', _on_done)
        page.on('requestfailed', _on_done)
    except Exception:
        pass







async def _settle_until(page, done, ceiling_ms, step_ms=120):
    """Wait for `done()` to become true, up to `ceiling_ms`. Returns True if it did.

    A fixed sleep pays its full price every time, whether or not the thing it waits for
    happened immediately. The wait tracer measured that on a live run: about 40% of every
    model was the app deliberately standing still, and the worst site here waited 900ms and
    only THEN looked to see whether the upload had already landed.

    SAME CEILING, same safety — it simply stops as soon as the answer is yes. That is why
    this is a poll rather than a shorter sleep: shortening a wait is a guess about how long
    something takes, and those guesses are what most of the apologetic comments in this file
    are about. Checking is not a guess.

    A predicate that raises counts as 'not yet', never as an error: a broken check must not
    break the wait it guards.

    THE PREDICATE MAY BE ASYNC, and until recently it could not be. Every caller polled a local
    counter, so `done()` was called bare — which silently made this useless for the thing most
    worth polling, the page itself: `page.evaluate(...)` returns a coroutine, a coroutine is
    truthy, and a DOM predicate would have returned True on the first tick without asking the
    browser anything. That is why blind sleeps survived in this file next to the tool for
    removing them.

    WHAT THIS CANNOT DO is wait for something NOT to happen. "Has it landed yet" is answerable
    early; "did it stay landed" is not, and the few remaining fixed sleeps here are all the
    second kind. They are not oversights.
    """
    waited = 0
    while True:
        try:
            _answer = done()
            # A PREDICATE MAY BE ASYNC. Every caller of this used to poll a local counter, so
            # `done()` was called bare — which silently made the helper useless for the thing
            # most worth polling, the page itself. `page.evaluate(...)` returns a coroutine, and
            # a coroutine is truthy, so a DOM predicate passed here would have returned True on
            # the first tick without ever asking the browser anything. That is why the six
            # remaining waits in this file were blind sleeps: the tool for fixing them could not
            # express them.
            if _inspect.isawaitable(_answer):
                _answer = await _answer
            if _answer:
                return True
        except Exception:
            pass
        if waited >= ceiling_ms:
            return False
        await page.wait_for_timeout(min(step_ms, ceiling_ms - waited))
        waited += step_ms

async def _wait_uploads_idle(page, drain_tries=80):
    """Right before Create: if any file-upload request is still in flight, wait
    for it to finish (+ a short settle) so the generation backend never fetches
    a not-yet-finalized upload URL. THE fix for "We couldn't access the file
    from the URL you provided" / "Missing value for field Image Url" appearing
    AFTER the job starts (Veo 3.1 Reference, OmniPart, Hunyuan I2V, etc.) — the
    on-screen preview can resolve before the server finalize lands, so waiting
    on the preview alone wasn't enough. Model-agnostic, covers all upload
    sites, bounded (~20s) so a hung upload can't stall the pipeline."""
    try:
        _ensure_upload_tracker(page)
        if _uploads_in_flight() <= 0:
            return
        _t0 = _time_mod.time()
        print(f"  waiting for {_uploads_in_flight()} in-flight upload(s) to finalize before Create…")
        for _ in range(drain_tries):
            if _uploads_in_flight() <= 0:
                break
            # asyncio.sleep, NOT page.wait_for_timeout, and this is the second half of the cost.
            # What is being polled is a Python dictionary this process owns; asking the BROWSER
            # to sleep spends a CDP round trip on every one of those polls and takes a turn on
            # the page's own message loop while an upload is trying to finish. Measured across a
            # live run: 2,962 of these, at ~340ms each for a 250ms sleep — about 90ms of pure
            # overhead per poll, four and a half minutes of it in one run, spent asking the
            # browser to do nothing.
            await _asyncio_mod.sleep(0.25)
        _drained = _uploads_in_flight() <= 0
        await _asyncio_mod.sleep(0.5)      # let the finalize propagate server-side
        if not _drained:
            # SAY SO. Falling out of the loop still in flight used to be silent, so a model that
            # waited the full ceiling and gave up looked exactly like one that waited nothing.
            print(f"  !! uploads did not finish within {drain_tries * 0.25:.0f}s "
                  f"({_uploads_in_flight()} still in flight after {_time_mod.time() - _t0:.0f}s) "
                  f"— submitting anyway; if this model fails on a missing file, this is why")
    except Exception:
        pass


async def _wait_blob_resolved(page, input_index, tries=30, interval_ms=200):
    """After a LOCAL image upload, wait until the just-filled slot's own preview
    resolves from a client-side `blob:` URL to the real server-hosted `https:`
    URL the API submits. SCOPED to the slot at `input_index` (walk from that
    file input up to its own bounded container, stopping before any container
    shared by 2+ file inputs — the same ownScopeLimit idiom used elsewhere) so
    a sibling slot's blob on a multi-image model can neither force this wait nor
    hide that THIS slot never resolved. Returns True once no blob: preview
    remains in this slot (or the slot has no img at all), False if it's still
    blob after the poll. Best-effort; never raises."""
    try:
        for _ in range(tries):
            state = await page.evaluate(with_slot_stop("""(idx) => {
                const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
                const inp = inputs[idx];
                if (!inp) return 'gone';
""" + SLOT_SCOPE_JS + """
                if (!scope) return 'ok';
                const imgs = Array.from(scope.querySelectorAll('img'))
                    .filter(i => VISIBLE(i));
                if (imgs.some(i => (i.src || '').startsWith('blob:'))) return 'blob';
                return 'ok';
            }"""), input_index)
            if state != 'blob':
                return True
            await page.wait_for_timeout(interval_ms)
        return False
    except Exception as e:
        # Carrying on is right — refusing to submit because a DIAGNOSTIC could not run would
        # fail models that are fine. Doing it SILENTLY is not: this returns the same True as a
        # genuinely settled upload, so a run that later fails on an unfetchable file looks
        # identical in the log to one that never had a problem. Say which happened.
        print(f"  ⚠️  slot#{input_index}: could not check whether the upload settled ({e}) — "
              f"continuing, but this was not verified")
        return True


async def _upload_image_via_label_chooser(page, input_index, file_path):
    """Canonical Playwright file-chooser upload: click the file input's own
    <label> with a TRUSTED Playwright click and set the file through the
    intercepted native chooser — exactly the manual-upload flow. This is the
    ONLY thing that triggers the real upload for "trusted-event" widgets (Veo
    3.1 (Fast:Reference), Alibaba Happy Horse), whose upload never fires from
    set_input_files' synthetic change event. MUST be attempted on a CLEAN slot
    (before any set_input_files drops a blob preview — a preview turns the label
    into an image with hover buttons that intercept the click and stop the
    chooser opening). Returns True only if the chooser opened and files were
    set; False (incl. timeout) means this widget uses a normal input and the
    caller should fall back to set_input_files."""
    try:
        inp = page.locator('input[type="file"]').nth(input_index)
        inp_id = await inp.get_attribute('id')
        label = None
        if inp_id:
            cand = page.locator(f'label[for="{inp_id}"]')
            if await cand.count() > 0:
                label = cand.first
        if label is None:
            anc = inp.locator('xpath=ancestor::label[1]')
            if await anc.count() > 0:
                label = anc.first
        if label is None:
            return False
        async with page.expect_file_chooser(timeout=4000) as fc_info:
            await label.click(timeout=3500)
        fc = await fc_info.value
        await fc.set_files(file_path)
        await _wait_for_the_upload_to_start(page)
        return True
    except Exception:
        return False


async def _slot_media_type_at(page, input_index):
    """The media type a file <input> ACTUALLY accepts ('image'|'video'|'audio'),
    read from its own `accept` attribute + its slot's own words.
    None when there's no usable signal. The authoritative per-slot type signal
    used to guarantee we always upload the RIGHT kind of file into each slot.

    The rule itself lives in oa_slot_boundary now — see SLOT_TYPE there. It was written out
    by hand here, and a SECOND, weaker copy of the same question decided which slot an upload
    was aimed at; the two disagreed, and the disagreement is what put audio into image slots
    twenty-nine times in one run."""
    try:
        return await page.evaluate(with_slot_stop("""(idx) => {
            return SLOT_TYPE(document.querySelectorAll('input[type=file]')[idx]);
        }"""), input_index)
    except Exception:
        return None


async def _upload_image_smart(page, input_index, file_path):
    """Universal image upload for a CLEAN slot at `input_index`. THE single place
    every image-upload path should go through, so the reference-widget fix is
    consistent everywhere (not just _fill_slots_by_accept).

    Strategy — proven live 2026-07-15:
      1. File CHOOSER + crop-dialog OK first (label→chooser→set_files, then OK
         the "Edit Uploaded File" editor). This is the ONLY thing that fires the
         real upload (POST /api/account/files → PUT R2 → finalize) for widgets
         that ignore a bare set_input_files (Veo 3.1 (Fast:Reference), Alibaba
         Happy Horse, and any other model with the same reference/crop widget).
         Success is confirmed by an actual upload WRITE, NOT the preview URL —
         the preview legitimately stays blob: even after a good upload.
      2. Fallback to set_input_files for widgets that DO upload on a plain input
         change (the path that already worked for the ~40 normal image models).

    Must be called on a clean slot (a leftover blob preview blocks the label
    from opening a chooser). Returns True if the image was placed by either
    method. Best-effort — never raises."""
    # TYPE-SAFETY (universal, 2026-07-20): every file slot gets a file matching
    # ITS OWN accepted type — always the RIGHT kind, never a mismatch. This is
    # THE single chokepoint every image upload routes through, so enforcing it
    # here covers EVERY model and EVERY caller (incl. the frame-pair / try-on
    # matchers, whose context walk can climb to whole-form text on a single-
    # file-input model and mis-target a lone audio/video slot — the live Wan
    # v2.6 [T2V] bug: a PNG shoved into its MP3/WAV-only slot).
    #
    # If this slot actually accepts VIDEO or AUDIO (not image), don't refuse and
    # leave it empty — upload the CORRECT type instead, so the slot is filled
    # properly. (User directive: "refuse the wrong type AND input the correct
    # type, or better yet just always input the correct type.")
    _slot_type = await _slot_media_type_at(page, input_index)
    # THE SIDE THIS MODEL DROPS, asked here because the chooser path below hands the file to the
    # browser's dialog and never reaches place_file_in_slot's floor. Run 4 of 2026-10-02: the
    # door, the picker and the URL rescue had all refused Seed Audio's image slot, and this put
    # the picture in through the crop dialog anyway.
    _kind_here = _slot_type or 'image'
    if a_file_of_this_kind_is_dropped_by(RUN.platform_name or RUN.model_name, _kind_here):
        RUN.slots_left_empty_on_purpose.add(_kind_here)
        print(f"  _upload_image_smart: slot#{input_index} takes {_kind_here}, the side this model "
              f"drops from a pair it cannot send together — leaving it empty")
        return False
    # THE OTHER DOOR. place_file_in_slot swaps a mask in too, but the chooser path below hands
    # the file straight to the browser's dialog and never reaches it — so on those widgets the
    # swap would silently never happen. Asking here as well covers both; the swap returns a
    # mask unchanged, so asking twice is the same as asking once.
    file_path = await _masks.the_file_this_slot_should_get(page, input_index, file_path)
    if _slot_type not in ('video', 'audio'):
        record_uploaded_image(file_path)   # the card's fallback picture, see that function
    if _slot_type in ('video', 'audio'):
        _folder, _exts = _pool_for(_slot_type)
        _correct = _pick_local_media(_folder, _exts, media_type=_slot_type)
        if _correct:
            try:
                await place_file_in_slot(page, input_index, _correct)
                await _wait_for_the_upload_to_start(page)
                print(f"  _upload_image_smart: slot#{input_index} is a {_slot_type} slot → "
                      f"uploaded correct-type {_os.path.basename(_correct)} (not an image)")
                return True
            except Exception as e:
                print(f"  _upload_image_smart: slot#{input_index} correct-type ({_slot_type}) upload failed: {e}")
                return False
        print(f"  _upload_image_smart: slot#{input_index} is a {_slot_type} slot and no local "
              f"{_slot_type} is available — leaving it empty rather than dumping an image")
        return False
    try:
        _ensure_upload_tracker(page)
        w0 = _UPLOAD_TRACKER['writes']
        if await _upload_image_via_label_chooser(page, input_index, file_path):
            for _ in range(4):
                await _handle_image_bounds_dialog(page)
                await _dismiss_file_preview_modal(page)   # crop-editor OK → fires the upload
                # Stop the instant the upload lands instead of always paying 900ms.
                await _settle_until(page, lambda: _UPLOAD_TRACKER['writes'] > w0, 900)
                if _UPLOAD_TRACKER['writes'] > w0:
                    break
            if _UPLOAD_TRACKER['writes'] > w0:
                # RECORD IT. This is the branch the DOM genuinely cannot see — the <input>
                # stays empty and the widget keeps its "click to upload" placeholder, which is
                # the whole reason _SLOT_LOADED exists. An unrecorded upload here reads as an
                # empty slot to the pre-Create fill loop, which then stacks a second file onto
                # it: "an image the site could not process".
                record_slot_upload(input_index, _media_type_of(file_path) or "image", file_path)
                print(f"  image upload (file chooser + crop-OK) -> slot#{input_index} ✓ stored")
                return True
        # Fallback: plain input change (proven for normal image widgets).
        await place_file_in_slot(page, input_index, file_path)
        _w0 = await _wait_for_the_upload_to_start(page)
        await _handle_image_bounds_dialog(page)
        await _dismiss_file_preview_modal(page)
        if not await _wait_blob_resolved(page, input_index):
            print(f"  ⚠️  slot#{input_index} preview still blob: after settle")
        # SAID SO, RATHER THAN CHANGED ON A THEORY. This path returns True whether or not the
        # site ever read the file — unlike the chooser path above, which requires a real upload
        # WRITE before it claims success. HeyGen Avatar 4's retry in the run of 20 August looks
        # exactly like that: the crop dialog was OK'd, nothing was stored, no further route was
        # tried, and the site answered 'Invalid form configuration: Missing value for field
        # "Image Url"'.
        #
        # Turning this into a False would send the caller on to the picker, and about forty
        # image models rely on this path working — some of them may legitimately attach a file
        # with no network write until Create. Guessing which, on a theory, is how a fix for one
        # model breaks forty. So the next run says whether it happened instead, and the change
        # follows the evidence.
        if _UPLOAD_TRACKER['writes'] <= _w0 and _uploads_in_flight() == 0:
            print(f"  ⚠️  slot#{input_index}: the file was attached but the site never fetched "
                  f"it — nothing was uploaded and this is being reported as success "
                  f"(HeyGen Avatar 4's 'Missing value for field Image Url' looks like this)")
        return True
    except Exception as e:
        print(f"  _upload_image_smart error (slot#{input_index}): {e}")
        return False


async def _upload_local_file(page, file_path, accept_hint):
    """Upload a local file into the file input that ACCEPTS its media type.

    accept_hint: 'image' | 'video' | 'audio'. THE UNIVERSAL RULE lives here so
    every caller inherits it: an image file only ever goes into an image slot, a
    video into a video slot, an audio into an audio slot. The target input is
    chosen by, in order: (1) the input's `accept` attribute names the type;
    else (2) the slot's own visible "Supported Formats: …" text / "<type> File"
    label names it (many slots have NO accept attribute — e.g. Kling Motion
    Control's Image File + Video File — so the visible format text is the only
    signal); else (3) if there is exactly ONE file input, use it (unambiguous).
    If none of those identify a matching slot and there are multiple inputs, we
    return -1 and DO NOT upload — refusing to dump a file into a wrong-typed slot
    (which is what put a video in an image slot before). Returns True on success."""
    try:
        input_index = await page.evaluate(with_slot_stop(f"""() => {{
            const hint = {repr(accept_hint)};
            const KW = MEDIA_KW_WORDS[hint] || [hint];
            const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
            if (!inputs.length) return -1;
            // A slot already holding a file shows a nearby Remove/Clear/× control
            // (same signal _clear_media_slot uses). Multi-slot-of-the-SAME-type
            // models (e.g. Wan Vace 14B (Inpainting): 2 video slots) need the
            // NEXT EMPTY matching slot on a second call, not the first match
            // again — otherwise a second upload would just re-target (and
            // silently replace) the slot the first call already filled.
            // Confirmed live 2026-07-10 on "AI Avatar (multi)" (3 file slots:
            // Image + First Audio + Second Audio): both isEmpty and the
            // strategy-2 text scan below used to walk up a FIXED number of
            // ancestor levels regardless of what they crossed, so once the
            // walk reached a container shared by ALL THREE slots (which
            // happens well within 6-8 levels on a real multi-slot form), a
            // Remove button OR label text belonging to a SIBLING slot bled
            // into the current slot's check — e.g. after the image slot got
            // filled, isEmpty(audioInput) found the IMAGE's own Remove button
            // once the walk reached their shared ancestor and reported the
            // AUDIO slot as "not empty" too, and separately the image slot's
            // scoped text search read as far as a container listing "First
            // Audio File"/"Second Audio File", making it match audio's own
            // keyword list. Net effect: the audio upload silently targeted
            // slot 0 (the already-filled image slot) instead of slot 1,
            // so Create stayed disabled with the required audio field never
            // touched. Fixed by stopping the walk the INSTANT an ancestor
            // contains more than one file input — that's the signal we've
            // walked OUT of this slot's own boundary into shared territory,
            // and anything found beyond that point isn't trustworthy for
            // THIS slot specifically.
            const ownScopeLimit = el => (SLOT_STOP(el));
            // Confirmed live 2026-07-10 on "Wan Vace 14B (Inpainting)" (2 video
            // slots): this site's video slots show an UNLABELED icon-only
            // remove control (empty textContent, no aria-label, no title) —
            // completely invisible to the Remove/Clear/×/✕ text match below,
            // so isEmpty always reported "empty" for an ALREADY-FILLED video
            // slot, and every upload attempt re-targeted slot 0 forever,
            // leaving a second required video/mask slot permanently untouched.
            // Fixed with a second, independent signal that doesn't depend on
            // any button having readable text at all: the empty-state
            // "Click to upload or drag & drop" placeholder is stable text
            // that disappears the instant a real file attaches (replaced by
            // a thumbnail/dimensions display) — so its ABSENCE means filled,
            // regardless of what the remove control looks like.
            const isEmpty = i => {{
                // Find this slot's own bounded container first: walk up until
                // one more step would cross into territory shared by 2+ file
                // inputs, keeping the LAST ancestor still exclusive to this slot.
                let el = i.parentElement, scope = el;
                for (let d = 0; d < 8 && el; d++) {{
                    if (ownScopeLimit(el)) break;
                    scope = el;
                    el = el.parentElement;
                }}
                if (!scope) return true;
                // DEFINITIVE empty signal FIRST: the "Click to upload / drag &
                // drop" placeholder shows only when the slot is empty. Check it
                // before any remove-button heuristic — with a single file input
                // the scope climbs to the whole form and a stray 'Clear' button
                // (the prompt's Enhance Clear/Sample pair) would otherwise be
                // misread as this slot's remove control, making an empty slot
                // look filled (the "Could not click Create" cluster, 2026-07-16).
                if (!HAS_FILE(i) && /click to upload|drag & drop/i.test(scope.textContent||'')) return true;
                // No placeholder → the slot holds a file (incl. video slots'
                // unlabeled icon-only remove control — the placeholder's
                // absence is the reliable signal regardless of button text).
                return false;
            }};
            // 1) WHAT THE SLOT ITSELF SAYS IT TAKES — one shared rule, the same one the floor
            //    every file lands on uses (SLOT_TYPE in oa_slot_boundary): its `accept`
            //    attribute first, then its own "Supported Formats" line or "<type> File"
            //    heading, bounded by the slot boundary.
            //
            //    This used to compare the accept attribute to the bare word `hint`. On this
            //    site an accept attribute is always an extension list — ".mp3,.wav,.ogg" —
            //    and never a media type, so that test could not match for ANY type, and the
            //    strongest signal available was dead. Every choice fell through to reading
            //    prose, and audio went into image slots twenty-nine times in one run.
            const typed = inputs.map((i, idx) => ({{i, idx, t: SLOT_TYPE(i)}}));
            let matches = typed.filter(x => x.t === hint);
            let empty = matches.filter(({{i}}) => isEmpty(i));
            if (empty.length) return empty[0].idx;
            if (matches.length) return matches[0].idx;
            // A SLOT WHOSE TYPE IS KNOWN AND DIFFERENT IS OUT, for good. Nothing below may
            // reconsider it: a machine-written accept attribute outranks any prose, and the
            // prose on these forms belongs to whichever slot is nearest, not necessarily this
            // one. Only slots with NO type signal of their own are still in play.
            const open = typed.filter(x => x.t === null);
            if (!open.length) return -1;
            // 2) an untyped slot's own description names the type in words — "reference voice",
            //    "source footage". Scoped to each input's nearest such ancestor so a
            //    neighbouring slot's text can't bleed in. Stops at the same shared-container
            //    boundary as isEmpty above, for the same reason.
            matches = open.filter(({{i}}) => {{
                let el = i.parentElement, text = '';
                for (let d = 0; d < 6 && el; d++) {{
                    if (ownScopeLimit(el)) break;   // left this slot's own scope — stop before a sibling's label bleeds in
                    const t = el.textContent || '';
                    if (/supported format|(image|video|audio)\\s*file/i.test(t)) {{ text = t.toLowerCase(); break; }}
                    el = el.parentElement;
                }}
                return KW.some(k => text.includes(k));
            }});
            empty = matches.filter(({{i}}) => isEmpty(i));
            if (empty.length) return empty[0].idx;
            if (matches.length) return matches[0].idx;
            // 3) A SLOT WITH NO TYPE SIGNAL AT ALL is unambiguous when it is the only one
            //    left in play, and taking it is what keeps a mis-typed model working —
            //    Nemotron ASR is typed text-only on the site and its schema requires an
            //    audio_url, so nothing but an untyped slot was ever going to hold it.
            //
            //    The refusal that used to live here — "the sole slot demands a DIFFERENT
            //    type, so return -1" (Seedance [I2V], OmniHuman: a video or audio in a lone
            //    image slot, "Unsupported file type") — is now made higher up, by `open`
            //    dropping every slot whose type is known and not ours. It covers any number
            //    of slots rather than only the one-slot case.
            if (open.length === 1) return open[0].idx;
            const openEmpty = open.filter(({{i}}) => isEmpty(i));
            if (openEmpty.length === 1) return openEmpty[0].idx;
            return -1;
        }}"""))
        if input_index < 0:
            print(f"  _upload_local_file: no slot accepts '{accept_hint}' — skipped (won't mis-target)")
            return False
        # IMAGES go through the universal chooser+crop-OK path so the
        # reference/crop widgets (Veo 3.1 (Fast:Reference), Alibaba Happy Horse,
        # and any other model whose upload only fires via the crop-editor OK)
        # actually STORE the file — a bare set_input_files leaves an un-fetchable
        # blob: for them. _upload_image_smart falls back to set_input_files for
        # normal image widgets, so this is safe for every image model.
        if accept_hint == 'image':
            return await _upload_image_smart(page, input_index, file_path)
        # Video / audio widgets upload on a plain input change — set_input_files.
        await place_file_in_slot(page, input_index, file_path)
        # Wait for the platform to acknowledge the upload (thumbnail appears, etc.)
        # Blind settle (see history: a wait-for-crop-dialog variant was reverted
        # because it advanced before the file registered). The SERVER-side
        # finalize is waited on centrally before Create (_wait_uploads_idle).
        await page.wait_for_timeout(800)
        return True
    except Exception as e:
        print(f"  Local file upload error: {e}")
        return False


_SLOT_FOLDERS = {
    'image': (_LOCAL_IMAGES, _IMG_EXTS),
    'video': (_LOCAL_VIDEOS, _VIDEO_EXTS),
    'audio': (_LOCAL_AUDIO,  _AUDIO_EXTS),
}


async def _which_file_inputs_hold(page):
    """Per file input, the KIND of media it currently holds — or None if it holds nothing.

    A list positional to `document.querySelectorAll('input[type=file]')`, so an index into it
    is the same index every other pass in this project uses to address a slot.

    Written because "clear the image" needed to know WHICH input the image is in, and the only
    existing answer was a remove button on the preview — which a file placed through the site's
    own picker does not have. See _clear_media_slot for what that cost.

    Uses the shared per-slot type rule (SLOT_TYPE) rather than a fresh guess, and HAS_FILE for
    whether anything is loaded, so this agrees with every other question asked about a slot.
    """
    try:
        return await page.evaluate(with_slot_stop("""() => {
            return Array.from(document.querySelectorAll('input[type=file]'))
                .map(inp => HAS_FILE(inp) ? (SLOT_TYPE(inp) || 'image') : null);
        }"""))
    except Exception:
        return []


async def _detect_slot_media_type(page):
    """Read the file slot's own advertised accepted type from the live DOM —
    the `accept` attribute of any file input plus any visible 'Supported
    formats: …' helper text — and infer image/video/audio. Returns None when
    the page gives no usable signal (caller falls back to a sensible default)."""
    try:
        signals = await page.evaluate(with_slot_stop("""() => {
            VIS_DECL
            const accepts = Array.from(document.querySelectorAll('input[type="file"]'))
                .map(i => i.getAttribute('accept') || '')
                .filter(a => a);
            const hints = [];
            for (const el of document.querySelectorAll('p,span,div,label,small')) {
                if (!vis(el)) continue;
                const t = (el.textContent || '').trim();
                // Only the explicit "Supported formats" line — NOT output-format
                // pickers (Jpeg/Png/Webp buttons) which would poison the signal.
                if (t && t.length < 200 && /supported format/i.test(t)) hints.push(t);
            }
            return {accepts, hints};
        }"""))
        return _media_type_from_hints(signals.get('accepts'), signals.get('hints'))
    except Exception:
        return None


async def _upload_local_matching_slot(page, fallback='image'):
    """Detect the required file slot's accepted media type and upload a matching
    LOCAL file (the user keeps type-separated media_upload/{images,videos,audio}
    folders). Never feeds a wrong-type file to a typed slot. Returns the
    media_type string on success, None on failure."""
    mtype = await _detect_slot_media_type(page) or fallback
    folder, exts = _SLOT_FOLDERS.get(mtype, _SLOT_FOLDERS[fallback])
    local = _pick_local_media(folder, exts, media_type=mtype)
    if local:
        print(f"  local upload ({mtype}) -> {_os.path.basename(local)}")
        if await _upload_local_file(page, local, mtype):
            return mtype
    return None


async def _verify_and_fix_file_types(page):
    """UNIVERSAL backstop, run right before Create for EVERY model: for each file
    slot, compare the type the field REQUIRES (its accept attr) against the type
    of what's ACTUALLY loaded, and if they mismatch, clear that slot and load a
    correct-type local file. This makes the server's "unsupported file type"
    rejection impossible regardless of which path put the wrong file there.

    Detection is by the slot's PREVIEW ELEMENT — a loaded image shows an <img>,
    a loaded audio an <audio> player, a loaded video a <video> — NOT by the
    browser's inp.files (which is cleared the instant an upload finalizes, so the
    old check was a near-no-op) and NOT by placeholder text (URL-toggle slots say
    "Currently using file upload for … url", never "click to upload", so text-
    based emptiness misjudges them — confirmed live 2026-07-21 on OmniHuman).
    Audio/video are checked before image because a video can carry a poster
    <img>. Re-scans after each fix since the layout shifts."""
    try:
        # Slots this pass has ALREADY cleared and reloaded once. A slot that still reads
        # wrong after being fixed is telling us the detection is wrong, not the file — and
        # doing it again cannot help. Six rounds of that was the cost above. One correction
        # per slot; after that, say so and let Create decide.
        _already_fixed = set()
        for _round in range(6):
            bad = await page.evaluate(with_slot_stop(r"""(known) => {
                const vis = el => el && VISIBLE(el);
                const KW = MEDIA_KW;
                const acceptType = inp => {
                    const acc = (inp.getAttribute('accept') || '').toLowerCase();
                    for (const t of ['image','video','audio']) if (KW[t].some(k => acc.includes(k))) return t;
                    return null;
                };
                const isRemoveBtn = b => {
                    if (!vis(b)) return false;
                    const al = (b.getAttribute('aria-label') || '').toLowerCase();
                    if (/cancel upload|help|info/.test(al)) return false;     // not remove
                    if (b.getAttribute('data-testid') === 'info-icon') return false;
                    if (/remove|delete|dismiss|clear/.test(al)) return true;
                    const t = (b.textContent || '').trim();
                    return (t === '' || ['×','✕','x','X'].includes(t) || t.length <= 2) && !!b.querySelector('svg');
                };
                const inputs = Array.from(document.querySelectorAll('input[type=file]'));
                for (let idx = 0; idx < inputs.length; idx++) {
                    const inp = inputs[idx];
                    const want = acceptType(inp);
                    if (!want) continue;                       // slot type unknown → leave it
                    // WE PUT THIS FILE HERE and we know what it was. Believe that over the
                    // preview, which shows a poster image for a video for a moment. Slots we
                    // did not fill fall through to the DOM check below, which is the case it
                    // was actually written for.
                    if (known[idx] && known[idx] === want) continue;
                    // Scope to this slot's own container (stop before a container
                    // shared by 2+ file inputs — beyond that a sibling's preview
                    // would bleed in).
""" + SLOT_SCOPE_JS + r"""
                    if (!scope) continue;
                    const sized = el2 => { const r = el2.getBoundingClientRect(); return r.width >= 40 && r.height >= 40; };
                    let got = null;
                    // A VIDEO SLOT SHOWS A POSTER IMAGE BEFORE IT SHOWS A VIDEO, and reading
                    // that poster as 'an image is loaded here' is what made this destroy its
                    // own work. Measured on a live run: upload a .mov, the site renders the
                    // still frame while the <video> element is not yet present or not yet laid
                    // out, this concluded 'requires video but has image', cleared the slot,
                    // uploaded another video, and hit the same window again — up to six rounds,
                    // every one of them a real file upload. Ninety seconds per model, on the
                    // multi-slot video models, for a slot that was correct the first time.
                    //
                    // So a <video> ANYWHERE in this slot's scope means video, regardless of
                    // whether it is visible or sized yet. The size test stays for the image
                    // branch, where it does its original job of ignoring icons.
                    const anyVideo = scope.querySelector('video');
                    const anyAudio = scope.querySelector('audio');
                    if (anyAudio) got = 'audio';
                    else if (anyVideo) got = 'video';
                    else if (Array.from(scope.querySelectorAll('img')).some(v => vis(v) && sized(v))) got = 'image';
                    if (!got || got === want) continue;        // empty or already correct
                    // Wrong type loaded → find this slot's Remove (×) button coords.
                    const rm = Array.from(scope.querySelectorAll('button')).filter(isRemoveBtn);
                    let coord = null;
                    if (rm.length) {
                        const b = rm[rm.length - 1];           // topmost/rightmost × in the slot
                        const r = b.getBoundingClientRect();
                        coord = { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                    }
                    return { idx, want, got, coord };
                }
                return null;
            }"""), {str(k): v for k, v in _SLOT_LOADED.items()})
            if not bad:
                return
            idx, want, got, coord = bad['idx'], bad['want'], bad['got'], bad.get('coord')
            # A wrong-type file is loaded in a typed slot → CORRECT IT before
            # Create instead of logging and giving up (which left Create disabled
            # and failed the model — the behaviour we don't want).
            #
            # This was made READ-ONLY on 2026-07-21 because an earlier corrective
            # version's URL-mode re-upload could false-positive into a "couldn't
            # download your file" regression. We re-enable the fix but keep it
            # SAFE two ways so that regression cannot recur: (1) re-upload is
            # LOCAL-ONLY — never URL mode; (2) we only act when this slot has its
            # OWN Remove (×) handle so the clear is clean and unambiguous (no
            # coord → we can't be sure which preview we'd be clearing, so we log
            # and stop rather than risk a double-loaded slot). With the platform
            # picker now type-strict upstream, a real mismatch here is rare — this
            # is the last-line self-heal for whatever else might slip through.
            if idx in _already_fixed:
                # Already corrected this slot once and it still reads wrong. That is the
                # DETECTOR disagreeing with itself, not the file being wrong twice — and
                # clearing a good file again cannot help. Measured before this guard existed:
                # 44 rounds across 20 models, about 23 extra seconds each, roughly eight
                # minutes of one run spent re-uploading files that were already correct.
                print(f"  ⚠️ FILE-TYPE MISMATCH before Create: slot#{idx} still reads {got} "
                      f"after one correction — leaving it alone rather than looping (the "
                      f"check is more likely wrong than the file)")
                return
            if not coord:
                print(f"  ⚠️ FILE-TYPE MISMATCH before Create: slot#{idx} requires "
                      f"{want} but has {got} loaded (no clear handle — logging only)")
                return
            _already_fixed.add(idx)
            print(f"  ⚠️ FILE-TYPE MISMATCH before Create: slot#{idx} requires {want} "
                  f"but has {got} loaded — clearing and reloading a correct-type local file")
            try:
                await page.mouse.click(coord['x'], coord['y'])   # remove the wrong file
                await page.wait_for_timeout(500)
            except Exception:
                pass
            folder, exts = _SLOT_FOLDERS.get(want, _SLOT_FOLDERS['image'])
            local = _pick_local_media(folder, exts, media_type=want)
            if local:
                try:
                    if want == 'image':
                        await _upload_image_smart(page, idx, local)
                    else:
                        await place_file_in_slot(page, idx, local)
                        await _wait_for_the_upload_to_start(page)
                    print(f"  file-type fix -> slot#{idx} now holds {want}: {_os.path.basename(local)}")
                except Exception as e:
                    print(f"  file-type fix upload error (slot#{idx}): {e}")
            # loop re-scans (up to 6 rounds) to confirm the slot is now correct
    except Exception:
        pass




# ---------------------------------------------------------------------------------------------
# EMPTYING ONE MEDIA SLOT — a JavaScript program, not Python.
#
# The single-slot counterpart of the sweep above. Kept separate because clearing ONE slot must
# leave its siblings untouched, and that distinction is the entire reason multi-slot models
# stopped bleeding files into each other.
# ---------------------------------------------------------------------------------------------
_CLEAR_ONE_MEDIA_SLOT_JS = """(mediaType) => {
            VIS_DECL
            // Expanded overlap: 40px margin catches × buttons at the very corner
            const overlaps = (a, b) =>
                a.left  < b.right  + 40 && a.right  > b.left   - 40 &&
                a.top   < b.bottom + 40 && a.bottom > b.top    - 40;

            // CRITICAL: exclude the right-hand results/history gallery. Its result
            // thumbnails were being treated as file-field thumbnails, so the nearby
            // icon buttons (the gallery/LIST-view toggle, card delete/×) got clicked —
            // flipping to list view and opening the sidebar during I2I setups.
            // ONE RULE — see IS_FURNITURE. This was written out three times here.
            const excluded = el => IS_FURNITURE(el);

            // ── Step 1: Find file-slot containers (anchored on input[type=file]
            //    or Browse Uploaded Files buttons) so we never mistake style
            //    images, logos, or other page art for upload thumbnails.
            const slotContainers = [];
            // Anchor on input[type=file]
            for (const inp of Array.from(document.querySelectorAll('input[type="file"]'))) {
                if (excluded(inp)) continue;
                let p = inp.parentElement;
                for (let i = 0; i < 12 && p && p !== document.body; i++) {
                    if (vis(p)) {
                        const r = p.getBoundingClientRect();
                        if (r.width > 40 && r.height > 40) { slotContainers.push(p); break; }
                    }
                    p = p.parentElement;
                }
            }
            // Fallback: Browse-only slots (no input[type=file]) — walk up from Browse button
            if (!slotContainers.length) {
                for (const btn of Array.from(document.querySelectorAll('button'))) {
                    if (!vis(btn) || btn.textContent.trim() !== 'Browse Uploaded Files') continue;
                    if (excluded(btn)) continue;
                    let p = btn.parentElement;
                    for (let i = 0; i < 8 && p && p !== document.body; i++) {
                        const r = p.getBoundingClientRect();
                        if (r.width > 40 && r.height > 100) { slotContainers.push(p); break; }
                        p = p.parentElement;
                    }
                }
            }

            // ── Step 2: Require a visible content thumbnail inside a slot ────
            const thumbSels = mediaType === 'audio' ? ['audio'] : ['img', 'video'];
            const searchRoots = slotContainers.length ? slotContainers : [document.body];
            const thumbs = searchRoots
                .flatMap(root => thumbSels.flatMap(sel => Array.from(root.querySelectorAll(sel))))
                .filter(el => {
                    if (!vis(el) || excluded(el)) return false;
                    const r = el.getBoundingClientRect();
                    if (r.width < 24 || r.height < 24) return false;
                    if (r.right > window.innerWidth * 0.65) return false;
                    return true;
                });

            if (!thumbs.length) return null;   // no file loaded — touch nothing

            const thumbRects = thumbs.map(t => t.getBoundingClientRect());

            // ── Step 2: Find × button candidates ──────────────────────────
            const isClearCandidate = b => {
                if (!vis(b) || excluded(b)) return false;
                const lbl = (b.getAttribute('aria-label') || '').toLowerCase();
                // Never treat help/info tooltip icons as clear buttons
                if (/\\b(help|info)\\b/.test(lbl)) return false;
                if (b.getAttribute('data-testid') === 'info-icon') return false;
                const cls = typeof b.className === 'string' ? b.className.toLowerCase() : '';
                if (/\\b(remove|clear|delete|dismiss)\\b/.test(lbl + ' ' + cls)) return true;
                const t = b.textContent.trim();
                return (t === '' || t === '×' || t === '✕' || t.length <= 2) &&
                       !!b.querySelector('svg');
            };

            const overlapping = Array.from(document.querySelectorAll('button'))
                .filter(isClearCandidate)
                .filter(btn => {
                    const br = btn.getBoundingClientRect();
                    // Safety: never click in the top-left corner — that's the hamburger/nav toggle.
                    if (br.left < 150 && br.top < 100) return false;
                    return thumbRects.some(tr => overlaps(br, tr));
                });

            if (!overlapping.length) return null;

            // Topmost-rightmost = the × in the top-right corner of the thumbnail
            const best = overlapping
                .map(b => ({ b, r: b.getBoundingClientRect() }))
                .sort((a, z) => (z.r.right - z.r.top) - (a.r.right - a.r.top))[0];

            // Return coordinates only — do NOT call .click() here.
            // JS click() is ignored by React; page.mouse.click() sends real pointer events.
            const r = best.r;
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }"""


async def _clear_media_slot(page, media_type='image'):
    """Click the × remove button to clear a currently loaded file from its media slot.

    CRITICAL FIX: The previous version used JS element.click() which React-based UIs
    silently ignore. This version uses page.mouse.click() (real pointer events) which
    React always responds to.

    Strategy:
      1. JS finds the × button and returns its screen coordinates (does NOT click).
      2. page.mouse.click() fires real pointerdown/pointerup/click events at those coords.
      3. Poll for thumbnail disappearance to confirm the clear worked.

    Returns True if a slot was cleared, False if no file was loaded (slot already empty)."""
    try:
        coords = await page.evaluate(with_slot_stop(_CLEAR_ONE_MEDIA_SLOT_JS), media_type)

        if not coords:
            # NO × DOES NOT MEAN NO FILE. This returned False for both "the slot is empty"
            # and "the slot is full but I cannot find the remove button", and the callers
            # cannot tell those apart — so the exclusivity resolver, which had correctly
            # decided to drop the image, silently did nothing and the site refused the model:
            #
            #   "you've tried to combine image and audio references, but they can't be used
            #    together. Please try using only image or only audio references."
            #
            # Bytedance - Seed Audio v1.0, every attempt of every run. Both slots were filled —
            # the log says so — and the decision to drop the image printed correctly. It was
            # the clearing that failed, quietly, because the image came from the site's own
            # PICKER and that preview carries no × of the kind this looks for.
            #
            # The file input is the slot itself and can always be emptied. Tried only when a
            # file is genuinely there, so "already empty" still answers False as before.
            kinds = await _which_file_inputs_hold(page)
            idx = next((i for i, k in enumerate(kinds) if k == media_type), None)
            if idx is None:
                return False   # slot is genuinely empty
            try:
                await page.locator('input[type="file"]').nth(idx).set_input_files([])
                await page.wait_for_timeout(400)
                forget_slot_upload(idx)
                print(f"    clear_slot({media_type}): no remove button on this preview, so the "
                      f"slot's own file input was emptied instead")
                return True
            except Exception as _e:
                print(f"    clear_slot({media_type}): a file is loaded and it could not be "
                      f"removed ({str(_e)[:60]}) — the site will refuse this pairing")
                return False

        print(f"    clear_slot({media_type}): clicking × at ({coords['x']:.0f},{coords['y']:.0f})")

        # Real pointer events — the only click React reliably responds to
        await page.mouse.click(coords['x'], coords['y'])

        # Poll for thumbnail disappearance (max ~1.5 s)
        for _ in range(6):
            await page.wait_for_timeout(250)
            still_there = await page.evaluate(with_slot_stop("""(mediaType) => {
                VIS_DECL
                const sels = mediaType === 'audio' ? ['audio'] : ['img', 'video'];
            // ONE RULE — see IS_FURNITURE. This was written out three times here.
            const excluded = el => IS_FURNITURE(el);
                return sels.flatMap(s => Array.from(document.querySelectorAll(s)))
                    .filter(el => {
                        if (!vis(el) || excluded(el)) return false;
                        const r = el.getBoundingClientRect();
                        return r.width >= 24 && r.height >= 24;
                    }).length > 0;
            }"""), media_type)
            if not still_there:
                print(f"    clear_slot({media_type}): OK cleared")
                return True

        # Thumbnail didn't disappear — click may have missed; caller should stop looping.
        print(f"    clear_slot({media_type}): clicked but thumbnail persists — returning False")
        return False

    except Exception as e:
        print(f"    clear_slot({media_type}): error — {e}")
        return False


# ---------------------------------------------------------------------------------------------
# EMPTYING EVERY FILE FIELD ON A FORM — a JavaScript program, not Python.
#
# Run before a retry, so nothing from the previous attempt is left attached. One pass, because
# removing one file can re-render the slot group around it — the remove buttons found first
# would otherwise be detached by the time the third one is pressed.
# ---------------------------------------------------------------------------------------------
_CLEAR_ALL_FILE_FIELDS_JS = """() => {
                VIS_DECL

                // ── Exclusion zones: results panel, nav, header, dialogs, pickers ──
                // ONE RULE — see IS_FURNITURE. The third of three copies that lived here.
                const excluded = el => IS_FURNITURE(el);

                const isClearBtn = b => {
                    if (!vis(b) || excluded(b)) return false;
                    const lbl = (b.getAttribute('aria-label') || '').toLowerCase();
                    // Never treat help/info tooltip icons as clear buttons
                    if (/\\b(help|info)\\b/.test(lbl)) return false;
                    if (b.getAttribute('data-testid') === 'info-icon') return false;
                    const cls = (typeof b.className === 'string' ? b.className : '').toLowerCase();
                    if (/\\b(remove|delete|dismiss)\\b/.test(lbl + ' ' + cls)) return true;
                    const t = (b.textContent || '').trim();
                    return (t === '' || t === '×' || t === '✕' || t === 'X' || t.length <= 2) &&
                           !!b.querySelector('svg');
                };

                const coordOf = el => {
                    const r = el.getBoundingClientRect();
                    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                };

                // ── Strategy A: anchor on input[type=file] field containers ──────
                // The most reliable signal: a real upload field owns a (usually hidden)
                // input[type=file]. Walk up to its visible container; if it shows a
                // content-sized preview it is filled — find the × inside it.
                const fileInputs = Array.from(document.querySelectorAll('input[type="file"]'));
                for (const inp of fileInputs) {
                    if (excluded(inp)) continue;
                    let container = inp.parentElement, best = null;
                    for (let i = 0; i < 12 && container; i++) {
                        if (vis(container)) {
                            const r = container.getBoundingClientRect();
                            if (r.width > 40 && r.height > 40) { best = container; break; }
                        }
                        container = container.parentElement;
                    }
                    if (!best || excluded(best)) continue;
                    const filled = ['img','video','audio'].flatMap(s =>
                        Array.from(best.querySelectorAll(s))).some(el => {
                            if (!vis(el)) return false;
                            const r = el.getBoundingClientRect();
                            return r.width >= 24 && r.height >= 24;
                        });
                    if (!filled) continue;
                    const btns = Array.from(best.querySelectorAll('button')).filter(isClearBtn);
                    if (!btns.length) continue;
                    const btn = btns.map(b => ({ b, r: b.getBoundingClientRect() }))
                        .sort((a, z) => (z.r.right - z.r.top) - (a.r.right - a.r.top))[0].b;
                    return coordOf(btn);
                }

                // ── Strategy B: Browse-only fields (no input[type=file]).
                //    Anchor on Browse Uploaded Files button containers so we
                //    never mistake style images or logos for upload thumbails.
                const overlaps = (a, b) =>
                    a.left < b.right + 40 && a.right > b.left - 40 &&
                    a.top < b.bottom + 40 && a.bottom > b.top - 40;
                // Find Browse-button slot containers
                const browseContainers = [];
                for (const btn of Array.from(document.querySelectorAll('button'))) {
                    if (!vis(btn) || btn.textContent.trim() !== 'Browse Uploaded Files') continue;
                    if (excluded(btn)) continue;
                    let p = btn.parentElement;
                    for (let i = 0; i < 8 && p && p !== document.body; i++) {
                        const r = p.getBoundingClientRect();
                        if (r.width > 40 && r.height > 100) { browseContainers.push(p); break; }
                        p = p.parentElement;
                    }
                }
                const bRoots = browseContainers.length ? browseContainers : [];
                const thumbs = bRoots.flatMap(root =>
                    ['img','video','audio'].flatMap(s => Array.from(root.querySelectorAll(s))))
                    .filter(el => {
                        if (!vis(el) || excluded(el)) return false;
                        const r = el.getBoundingClientRect();
                        if (r.width < 24 || r.height < 24) return false;
                        if (r.right > window.innerWidth * 0.65) return false;
                        return true;
                    });
                const thumbRects = thumbs.map(t => t.getBoundingClientRect());
                if (thumbRects.length) {
                    const candidates = Array.from(document.querySelectorAll('button'))
                        .filter(isClearBtn)
                        .filter(b => {
                            const br = b.getBoundingClientRect();
                            if (br.left < 150 && br.top < 100) return false;
                            return thumbRects.some(tr => overlaps(br, tr));
                        });
                    if (candidates.length) {
                        const best = candidates.map(b => ({ b, r: b.getBoundingClientRect() }))
                            .sort((a, z) => (z.r.right - z.r.top) - (a.r.right - a.r.top))[0].b;
                        return coordOf(best);
                    }
                }

                return null;
            }"""


async def clear_all_file_fields(page, max_rounds=8):
    """Universal pre-populate cleanup: remove ANY file already loaded in ANY upload
    field (image / video / audio), regardless of media type, BEFORE the profile
    populates the required fields.

    WHY THIS EXISTS — the stale-file bug the user reported:
      Many models share a route (every image-to-image model lives at /image-to-image,
      etc.). Switching models via the selector does NOT reset the React file-field
      state, so the previously-selected model's uploaded file stays in the slot. The
      per-type clear inside the upload helpers only runs for the model's *primary*
      media type and only when that helper is actually invoked — so secondary slots,
      non-required slots, and wrong-media-type slots kept their stale files. This
      clears EVERY filled slot up front, matching the intended flow:
        open model → clear all file fields → detect required → populate required.

    SAFETY — never touch the gallery:
      The right-hand results/history panel (generated outputs) and the nav/header are
      explicitly excluded so we never click a result card's delete/trash icon. A file
      is only cleared when its × sits inside an actual upload-field container.

    Uses page.mouse.click() with real coordinates — React ignores JS element.click().
    Clears one field per round then re-scans (layout shifts after each removal).
    Returns the total number of files cleared.
    """
    total = 0
    last_coord_key = None  # detect repeated same-button (won't clear, stop early)
    for round_i in range(max_rounds):
        try:
            coord = await page.evaluate(with_slot_stop(_CLEAR_ALL_FILE_FIELDS_JS))

            if not coord:
                break

            coord_key = (round(coord['x']), round(coord['y']))
            if coord_key == last_coord_key:
                # Same button found again — clicking it isn't clearing the field.
                # This is a false-positive (placeholder or non-clearable element). Stop.
                print(f"    clear_all_file_fields: same coord {coord_key} repeated — not a real file field, stopping")
                break
            last_coord_key = coord_key

            print(f"    clear_all_file_fields: round {round_i+1} clearing × at "
                  f"({coord['x']:.0f},{coord['y']:.0f})")
            await page.mouse.click(coord['x'], coord['y'])
            await page.wait_for_timeout(350)
            total += 1
        except Exception as e:
            print(f"    clear_all_file_fields: error — {e}")
            break

    if total:
        print(f"    clear_all_file_fields: cleared {total} stale file field(s)")
    return total












































































def _resolve_ref_image_path(ref_dir: str, image_name: str):
    """Return the actual path for a reference image, falling back across extensions (.jpg/.png/.webp)."""
    full = _os.path.join(ref_dir, image_name)
    if _os.path.exists(full):
        return full
    stem = _os.path.splitext(image_name)[0]
    for alt in ('.png', '.jpg', '.jpeg', '.webp'):
        p = _os.path.join(ref_dir, stem + alt)
        if _os.path.exists(p):
            return p
    return None


@_records_a_failed_upload("a reference image")
async def upload_reference_image_to_slot(page, slot_label_text, ref_images_dir):
    """Upload a local reference image to a named multi-view slot.

    Finds the file input that lives inside the section whose header matches
    slot_label_text (e.g. "BACK IMAGE FILE"), then uses set_input_files() to
    deliver the matching reference image directly without opening an OS dialog.
    Falls back to expect_file_chooser if no hidden input is found.
    """
    _key = slot_label_text.upper().strip()
    image_name = _SLOT_TO_IMAGE.get(_key)
    if image_name is None and _key not in _SLOT_TO_IMAGE:
        image_name = _match_slot_to_image(slot_label_text)
    if not image_name:
        return False

    image_path = _resolve_ref_image_path(ref_images_dir, image_name)
    if not image_path:
        print(f"  Missing reference image: {image_name} (tried .jpg/.png/.webp) in {ref_images_dir}")
        return False

    try:
        # Find the index of the file input that belongs to this slot.
        # Each slot section has exactly one file input; count them in DOM order.
        input_index = await page.evaluate(with_slot_stop(f"""() => {{
            const targetLabel = {repr(slot_label_text.upper())};
            const allInputs = Array.from(document.querySelectorAll('input[type="file"]'));
            for (let i = 0; i < allInputs.length; i++) {{
                const inp = allInputs[i];
                let el = inp.parentElement;
                for (let j = 0; j < 10; j++) {{
                    if (!el) break;
                    // Stop before a container shared by 2+ file inputs — past
                    // this point the text could belong to a SIBLING slot,
                    // which would make every subsequent lookup match the
                    // first input in DOM order regardless of its real label
                    // (confirmed live 2026-07-10 as the exact bleed pattern
                    // breaking multi-slot models like AI Avatar (multi)).
                    if (SLOT_STOP(el)) break;
                    const txt = el.textContent.replace(/\\s+/g, ' ').trim().toUpperCase();
                    if (txt.includes(targetLabel)) return i;
                    el = el.parentElement;
                }}
            }}
            return -1;
        }}"""))

        if input_index >= 0:
            await place_file_in_slot(page, input_index, image_path)
            await page.wait_for_timeout(300)
            await _handle_image_bounds_dialog(page)
            await _dismiss_file_preview_modal(page)  # click OK on the crop editor
            return True

        # Fallback: click the upload area and intercept the file chooser
        async with page.expect_file_chooser(timeout=5000) as fc_info:
            await page.evaluate(f"""() => {{
                const targetLabel = {repr(slot_label_text.upper())};
                const allEls = Array.from(document.querySelectorAll('*'));
                const header = allEls.find(el =>
                    el.textContent.trim().toUpperCase() === targetLabel &&
                    el.children.length <= 1
                );
                if (!header) return;
                let container = header.parentElement;
                for (let i = 0; i < 6; i++) {{
                    if (!container) break;
                    // Stop before a container holding more than one upload/drop
                    // area — past that point we could grab a SIBLING slot's
                    // area instead of this one's.
                    const areas = container.querySelectorAll('[class*="upload"], [class*="drop"]');
                    if (areas.length > 1) break;
                    if (areas.length === 1) {{ areas[0].click(); return; }}
                    container = container.parentElement;
                }}
            }}""")
        fc = await fc_info.value
        await fc.set_files(image_path)
        await page.wait_for_timeout(300)
        # NOTHING IS RECORDED HERE, and that is correct rather than an omission.
        #
        # This path runs only when input_index came back -1 — the slot has no
        # input[type=file] at all, which is why the upload had to go through a clicked area
        # and the browser's own chooser. _SLOT_LOADED is keyed by input index, so there is no
        # key to write. It is also nothing to be inconsistent with: both readers of the record
        # enumerate input[type=file] elements, so a slot without one is invisible to them too.
        #
        # Worth stating because a per-function check sees "this function records" from the
        # primary path above and cannot tell that this one does not.
        return True

    except Exception as e:
        print(f"  Slot upload failed ({slot_label_text}): {e}")
        return False


async def _handle_image_bounds_dialog(page):
    """Dismiss the 'Image resolution is out of bounds' modal by clicking 'Fit bounds'.

    This dialog appears when an uploaded image is too small (< 512×512) or too large.
    Clicking 'Fit bounds' lets the platform auto-resize it and proceed.
    Returns True if the dialog was found and dismissed, False if no dialog appeared."""
    try:
        coords = await page.evaluate(with_slot_stop("""() => {
            const dialog = document.querySelector('[role="dialog"]');
            if (!VISIBLE(dialog)) return null;
            // Look for a 'Fit bounds' button in the dialog
            const btns = Array.from(dialog.querySelectorAll('button'));
            const fit = btns.find(b => /fit\\s*bounds/i.test(b.textContent));
            if (!VISIBLE(fit)) return null;
            const r = fit.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }"""))
        if coords:
            print(f"    image_bounds_dialog: clicking 'Fit bounds' at ({coords['x']:.0f},{coords['y']:.0f})")
            await page.mouse.click(coords['x'], coords['y'])
            await page.wait_for_timeout(400)
            return True
    except Exception:
        pass
    return False





