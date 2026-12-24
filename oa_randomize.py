"""The catch-all sweep: set everything the model still has unfilled.

After the specific work is done — prompt, files, known limits — a model may still have
controls nobody named: an extra dropdown, a toggle, a second slider. This walks whatever is
left on the form and gives each one a plausible value, so Create is enabled and the generation
exercises more of the model than the bare minimum.

WHY IT IS A SWEEP AND NOT A LIST. There are ~1,100 models and the site adds more weekly. A
hand-maintained list of every control on every form would be stale within a day; walking what
is actually on the page is the only version that keeps working. The cost is that it must be
careful — it deliberately skips anything that looks like a seed, a URL, or an already-filled
field, because a sweep that overwrites deliberate work is worse than no sweep.
"""
import os as _os
import random
import re

from oa_slot_boundary import with_slot_stop
from oa_current_model import RUN
from oa_media_pools import _DATASET_URL_POOL, _MESH_URL_POOL, _LORA_URL_POOL
from oa_learning import _LAST_CLICKED_OPTIONS
from oa_field_pairs import a_pair_that_agrees
from oa_model_knowledge import (_model_speaks_its_text,
    examples_the_description_offers,
    fields_that_must_reference_something_real, schema_for,
    the_enum_a_field_publishes, the_label_the_site_shows_for,
    values_the_description_lists)
from oa_profiles import MEDIA_IN_TYPES, _speech_fill_text
from oa_text_banks import (
    NEGATIVE_PROMPTS, _DESCRIPTIVE_WORDS, _INSTRUCTION_PHRASES, _LABELS_PHRASES,
    _LYRICS_PHRASES, _SINGABLE_PHRASES, _SPEECH_PHRASES, _TAGS_PHRASES,
)
from oa_widgets import _step


def _speech_bank():
    """The list of speech values handed to the in-page filler.

    THE FIX GOES IN THE BANK, not in each consumer. There turned out to be three separate routes
    that can write a spoken text box — the main Python fill, the Python end-of-form sweep, and a
    browser-side filler that picks a value from this bank entirely inside the page and never calls
    back into Python. Padding each caller in turn is how this bug got declared fixed twice and came
    back twice, from a different route each time. If every value in the bank is already long
    enough, it cannot matter which route does the writing or which one gets added later.

    Singing models keep their singable lines: those generate music, not talking-head video, and
    the audio-length rule does not apply to them.
    """
    if RUN.model_type in ('T2A', 'A2A'):
        return _SINGABLE_PHRASES
    if not _model_speaks_its_text():
        return _SPEECH_PHRASES
    return [_speech_fill_text() for _ in range(len(_SPEECH_PHRASES))]




# Which pool entry each model's mesh/model/input-file URL field needs.
_MESH_URL_FOR_MODEL = {
    'Trellis v2 (Retexture)':            'object',
    'Meshy v5 (Re-mesh)':                'object',
    'Meshy v5 (Re-texture)':             'object',
    'Meshy (Rigging)':                   'humanoid_glb',
    'Meshy - Rigging (Multi Animation)': 'humanoid_glb',
    'Hunyuan-3d v3.1 (Part)':            'humanoid_fbx',
}


def _mesh_url_for_current_model():
    """None for every model except the handful above — _randomize_remaining_
    elements only fills the mesh/model URL field when this resolves to a
    real value, so it never touches (or guesses at) this field for any
    other model."""
    key = _MESH_URL_FOR_MODEL.get(RUN.model_name)
    return _MESH_URL_POOL.get(key) if key else None


# Same idea as _MESH_URL_POOL, for the Veo 3.1 (First-Last-Frame) family's
# paired image fields — verified real PNGs (2048x2048, matching dimensions),
# user-hosted (2026-07-10). No per-model list needed here: any field whose
# context says "frame" + "first"/"last" gets matched generically in
# _randomize_remaining_elements, the same general-fallback approach as mesh
# URLs, since every model needing this shares the identical field shape.
_FRAME_URL_POOL = {
    'first': 'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/first_frame.png',
    'last':  'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/last_frame.png',
}


# Real, user-hosted face-photo URLs for models with a genuine plain-text
# "Source Face Url"-style field (verified live: Half Moon AI (Face Swap :
# Multi)'s field is a real <textarea> with a Pexels photo URL as its
# placeholder example — a URL-paste field, unlike its own "Target Image"
# field which IS a proper upload widget). Two distinct real portraits
# (2048x2048, verified real PNGs), user-hosted 2026-07-10. General fallback
# only — no per-model list, since any field whose context says "face" + "url"
# gets matched the same way in pickBank(), covering any future model shaped
# like this.
_FACE_URL_POOL = {
    '1': 'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/face_1.png',
    '2': 'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/face_2.png',
}


# Real, user-hosted URLs for Virtual Try-on models whose "Model Image"/
# "Garment Image" fields are genuine plain-text URL-paste <textarea>s
# (verified live: Fashn Tryon v1.5 has NO upload widget at all for either
# field — both show a real example URL, e.g. utfs.io-hosted, as placeholder
# text). General fallback only, matched by field context in pickBank() —
# any future try-on model shaped the same way is covered, not just this one.
_GARMENT_URL_POOL = {
    'garment': 'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/garment.png',   # white t-shirt
    'person':  'https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main/person.png',   # full-body model photo
}




def _labels_never_to_fill():
    """On-page labels this sweep must not write into, for the model being filled.

    Today that is the fields naming something that must ALREADY exist on the account — see
    fields_that_must_reference_something_real. Recraft v4's `style_id` is the case that taught
    it: the sweep wrote a word in, a later pass cleared the box, and the site refused it anyway,
    because a control React has seen holds "" and "" is no more a valid uuid4 than a word is.
    Never writing to it is the difference between sending an empty string and sending nothing.

    Read through platform_name first: the schema is keyed by the name the SITE shows, and our
    catalogue name carries a [V2V]/[I2V] suffix the site never displays.
    """
    try:
        name = RUN.platform_name or RUN.model_name
        out = [the_label_the_site_shows_for(name, f)
               for f in fields_that_must_reference_something_real(name)
               if the_label_the_site_shows_for(name, f)]

        return out
    except Exception:
        return []


def _loras_by_field_for_current_model():
    """[{match, url}] where a model has SEVERAL LoRA fields wanting different adapters.

    _lora_url_for_current_model answers one URL for the whole model, which is right for every
    model that has one LoRA box. Trellis v2 (LoRA) has three — sparse structure, geometry and
    texture — and refused every attempt with "To proceed, please provide at least one TRELLIS.2
    LoRA URL for sparse structure, geometry, or texture". One URL cannot answer that: a texture
    adapter in the geometry field is the same mistake as an LTX adapter in a Minimax model, one
    level down.

    Sparse structure is deliberately absent. No adapter trained for it was found, and "at least
    one" is satisfied by the two that were — inventing a third would put a geometry file in a
    field that is not geometry.
    """
    # TRELLIS.2 HAS NO USABLE ADAPTER IN THE POOL, and both candidates were tried on dev:
    #   the geometry field  -> "The geometry LoRA URL is invalid. Please upload a TRELLIS.2
    #                           geometry LoRA"
    #   the texture field   -> "The LoRA file you uploaded isn't compatible. Please ensure it's
    #                           a safetensors ..."
    # Both are TRELLIS2-trained files published on HuggingFace and both are refused, so what we
    # have is not the shape this model wants. Sending one anyway buys a failure that reads like
    # the site's; sending none leaves "please provide at least one TRELLIS.2 LoRA URL", which is
    # visibly OUR missing asset and the honest thing for the report to say.
    return []


def _values_the_model_publishes_by_label():
    """{on-page label: [allowed values]} for every field whose value set the model publishes.

    THE SWEEP WRITES PROSE, and a field with a known value set has no use for it. Auto caption
    arrives holding the site's own correct defaults — Txt Font "Standard", Top Align "center",
    Left Align "center" — and the sweep wrote over all three with speech phrases:

        txt_font:   "Restyle the cooking video into a clean 2D anime look..."
        top_align:  "Hello there, how are you doing today?"

    The existing guard spares a value that "looks structured" — short, spaceless, with a digit —
    which protects "192k" and "16:9" and does nothing for a plain word like "center".

    HANDED THE VALUES RATHER THAN TOLD TO SKIP, which is the difference between a form that
    still gets exercised and one frozen at its defaults: the sweep picks one of the model's own
    options, so the value varies between runs and is never invalid. Covers the 273 models whose
    enum is nested under anyOf as well as the ones that spell their options out in prose.
    """
    try:
        name = RUN.platform_name or RUN.model_name
        out = {}
        for field, spec in ((schema_for(name) or {}).get('properties') or {}).items():
            if not isinstance(spec, dict):
                continue
            vals = the_enum_a_field_publishes(spec)
            label = the_label_the_site_shows_for(name, field)
            if vals and label:
                out[label] = [str(v) for v in vals if v is not None]
        for field, vals in values_the_description_lists(name).items():
            label = the_label_the_site_shows_for(name, field)
            if label and vals:
                out.setdefault(label, [str(v) for v in vals])
        # AND A FIELD WHOSE EXAMPLES ARE ALL ONE WORD IS NOT A PROSE FIELD.
        #
        # "e.g., 'chair', 'lamp'" is a HINT rather than a closed set, which is why the offered
        # examples are deliberately kept out of the enum path above — restricting a free field
        # to two words would be wrong. But writing a SENTENCE into it is wrong too, and that is
        # what happened: Sam 3 (3d Objects) has `prompt` = "Text prompt for auto-segmentation
        # when no masks provided (e.g., 'chair', 'lamp')", the sweep wrote a scene description
        # into it, and the site answered "We couldn't detect any distinct objects based on your
        # prompt." It was looking for a noun.
        #
        # So the examples are used for their SHAPE, not as a rule: when every one of them is a
        # word or two, the field wants a word or two. setdefault, so anything the model really
        # publishes still wins.
        #
        # THREE GUARDS, each earned from the twenty-seven fields this matches:
        #   a string field only   — 'photo.jpg' was on offer for a BOOLEAN (FLUX LoRA training)
        #   no bare conjunctions  — 'or' is a scrape of a sentence, not a value (Half Moon AI)
        #   short values only     — Gemini TTS offers a whole spoken line, which IS prose
        for field, vals in (examples_the_description_offers(name) or {}).items():
            spec = ((schema_for(name) or {}).get('properties') or {}).get(field) or {}
            types = [spec.get('type')] + [m.get('type') for m in (spec.get('anyOf') or [])
                                          if isinstance(m, dict)]
            if not any(t == 'string' for t in types if t):
                continue
            good = [str(v) for v in vals
                    if v and len(str(v)) <= 24 and len(str(v).split()) <= 3
                    and str(v).lower() not in ('or', 'and', 'e.g', 'eg', 'etc')]
            label = the_label_the_site_shows_for(name, field)
            if label and good:
                out.setdefault(label, good)
        # LAST, because it OVERRIDES the published list above rather than adding to it: a field
        # whose legal values another field decides has already been handed its full enum, and
        # most of that enum is refused for whichever partner value ends up on the form. Pinning
        # the partner to a single value and this field to the values that go with it is the only
        # arrangement that survives a sweep filling the two controls independently.
        for field in ((schema_for(name) or {}).get('properties') or {}):
            pair = a_pair_that_agrees(name, field)
            if not pair:
                continue
            partner, value, allowed = pair
            mine = the_label_the_site_shows_for(name, field)
            theirs = the_label_the_site_shows_for(name, partner)
            if mine and allowed:
                out[mine] = [str(v) for v in allowed]
            if theirs:
                out[theirs] = [str(value)]
        return out
    except Exception:
        return {}


def _lora_url_for_current_model():
    """Real LoRA file for the current model's own architecture (FLUX.2 klein-9B,
    LTX 19B, or the LTX 2.3/22B family), or None for every other model —
    _randomize_remaining_elements only fills a lora/safetensors-shaped field when
    this resolves to a real value, so any OTHER lora-shaped field (e.g. Creative
    Upscaler's optional additional_lora_url) keeps the existing __skip__ (leave
    empty) behavior instead of being force-filled with an unrelated extra LoRA."""
    name = (RUN.model_name or '')
    low = name.lower()
    if 'lora' not in low:
        return None
    # Architecture-specific. FLUX.2 [klein] needs a klein-trained FLUX.2 LoRA,
    # never an LTX one; all other flux/LTX lora models keep the LTX pool exactly
    # as before (no behavior change for them).
    if 'flux' in low and 'klein' in low:
        # BY SIZE, because a LoRA is trained against one transformer. The 9B file was being
        # handed to the 4B models too — the comment beside the pool always said that could not
        # work, and the run proved it: 9B (LoRA) and 9B Base (LoRA) succeeded, 4B (LoRA) and 4B
        # Base (LoRA) failed with the site naming the reason exactly.
        #
        # Anything that is neither keeps the 9B file, which is the behaviour every klein model
        # had before this line existed.
        return _LORA_URL_POOL['flux2_klein_4b' if re.search(r'(?<![0-9a-z])4b(?![0-9a-z])', low) else
                              'flux2_klein_9b']
    # ONLY AN ARCHITECTURE WE ACTUALLY HAVE A FILE FOR.
    #
    # This line used to end `else _LORA_URL_POOL['22b']` — a catch-all, so ANY model with "lora"
    # in its name got an LTX-2 adapter. The comment above already explains why that cannot work
    # ("a LoRA is trained against one transformer") and the catch-all quietly did it anyway.
    # Three models in one run paid for it, each failing all three attempts with the site saying
    # precisely what was wrong:
    #
    #   Minimax H3 (LoRA) · (Reference : LoRA) · (LoRA) [I2V]
    #     "The LoRA you selected isn't compatible with this model. Please choose a LoRA designed
    #      for this model or ensure its target names are valid."
    #
    # An incompatible LoRA is worse than none: it produces a confident-looking failure that
    # reads as a site problem, when the app chose the wrong file. Where no matching adapter
    # exists, None is the honest answer — the field is left empty, and a model that genuinely
    # cannot run without one fails saying so, which is a true finding rather than a manufactured
    # one. Adding an architecture here means adding a real, verified file to _LORA_URL_POOL.
    if re.search(r'\bltx\b|lightricks', low):
        return _LORA_URL_POOL['19b'] if re.search(r'19b', name, re.I) else _LORA_URL_POOL['22b']
    if re.search(r'minimax|hailuo', low):
        return _LORA_URL_POOL['minimax_h3']
    # Silent when the per-field route covers this model — Trellis has no single answer by
    # design, and saying "no LoRA in the pool" beside three fields that just got one is a log
    # line that would send the next reader after a problem that does not exist.
    if not _loras_by_field_for_current_model():
        print(f"  no LoRA in the pool is trained for '{name}' — leaving the LoRA field empty "
              f"rather than sending one built for a different model")
    return None


# ---------------------------------------------------------------------------------------------
# THE RANDOMISER ITSELF — a JavaScript program, not Python.
#
# WHAT IT IS. Nearly six hundred lines of it, and holding it inside the Python function that
# calls it made that function the second-longest in the project while telling you nothing: the
# Python part is a dozen lines of "run this and remember what it clicked". The length was never
# Python complexity, and no amount of splitting the Python would have touched it.
#
# WHY IT IS ONE PROGRAM RATHER THAN MANY CALLS. It runs as a single pass over the form, in the
# browser, because the alternative is a round trip per field — and these forms have dozens.
# Every section below is a different KIND of control (radios, toggles, mesh-URL fields, text,
# numbers, native selects, textareas, comboboxes), each with its own hard-won exceptions; they
# share the helpers at the top and the one clickedOptions list at the bottom.
#
# WHAT IT RETURNS. The option texts this sweep actually clicked, so that a later plan-gated
# rejection can name the likely culprits in the failure log. Diagnostic only — see
# _LAST_CLICKED_OPTIONS.
#
# Its arguments are supplied by _randomize_args() below, which is where the media pools and
# phrase banks are gathered.
# ---------------------------------------------------------------------------------------------
_RANDOMIZE_REMAINING_JS = """({words, banks, meshUrl, meshPool, framePool, facePool, garmentUrlPool, loraUrl, datasetPool, takesMediaIn, neverFill, loraByField, publishedValues}) => {
            VIS_DECL
            const rand = arr => arr[Math.floor(Math.random() * arr.length)];
            // THE LABEL-FLATTENER THIS PROGRAM CALLED AND NOBODY HAD WRITTEN. Two sites below
            // compare a field's published-value label against the box's own name by
            // lower-casing and stripping punctuation — one called it _f, the other _flat, and
            // neither existed. So the first model with any published value set threw a
            // ReferenceError out of the filter, out of page.evaluate, and into an except that
            // reads as "nothing to randomise": radio groups, toggles, URL fields, number boxes,
            // selects and every secondary textarea were left untouched, for most models with a
            // schema, for as long as those lines have existed. Found 2026-09-10 by handing every
            // in-page program to the TypeScript parser (tests/test_every_in_page_program_is_defined).
            const _flat = s => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
            // Option texts this sweep actually clicks — returned to Python so a
            // later plan-gated-feature error names the likely culprits in the
            // failure log (DIAGNOSTIC only; see _LAST_CLICKED_OPTIONS).
            const clickedOptions = [];
            const SKIP_SCOPE = 'nav, header, [class*="navbar"], aside, ' +
                '[class*="drawer"], [class*="sidebar"]';

            // The right-hand results/history panel must NEVER be randomized — it holds
            // the gallery/list view toggle and per-card action buttons. Randomizing it
            // flips the view to list (we always train in gallery view). Identify the
            // panel via its results search box ("Search prompts, models, ...") and
            // exclude all of its descendants from every randomization pass below.
            let resultsPanel = null;
            const _rs = document.querySelector('input[placeholder*="Search prompts"]');
            if (_rs) {
                let p = _rs.parentElement;
                for (let i = 0; i < 10 && p && p !== document.body; i++) {
                    if (p.getBoundingClientRect().height > 400) { resultsPanel = p; break; }
                    p = p.parentElement;
                }
            }
            // ADD-ON fields (e.g. Hyper3D - Rodin's "Addons": default [], only
            // value "HighPack" = 4K/high-poly at TRIPLE cost) are optional cost
            // upgrades that default to off. Setting them does nothing useful and
            // here caused "Validation failed for field Addons" — so leave any
            // control near "Addons"/"HighPack" text at its default, never
            // randomize it. Bounded + length-capped walk so a page-wide
            // container's text can't over-match.
            const ADDON_RE = /\\baddons?\\b|\\bhigh[\\s-]?pack\\b/i;
            const nearAddon = el => {
                let p = el;
                for (let i = 0; i < 6 && p && p !== document.body; i++) {
                    const t = p.textContent || '';
                    if (t.length < 300 && ADDON_RE.test(t)) return true;
                    p = p.parentElement;
                }
                return false;
            };
            const inSkip = el => !!(el.closest(SKIP_SCOPE) ||
                (resultsPanel && resultsPanel.contains(el)) || nearAddon(el));
            const setVal = (el, val, proto) => {
                const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                setter.call(el, val);
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
            };

            // ── Radio groups ──────────────────────────────────────────────────
            const radios = Array.from(document.querySelectorAll('[role="radio"]'))
                .filter(r => vis(r) && !inSkip(r));
            const groups = new Map();
            for (const r of radios) {
                const key = r.closest('[role="radiogroup"]') || r.parentElement;
                if (!groups.has(key)) groups.set(key, []);
                groups.get(key).push(r);
            }
            // "Customize" is a mode-switch that opens extra required fields —
            // clicking it randomly will disable the Create button.  Always prefer
            // the safe non-Customize option within each group.
            const SAFE_RADIO_SKIP = new Set(['customize']);
            for (const [, g] of groups) {
                if (g.length >= 2) {
                    const safe = g.filter(r => !SAFE_RADIO_SKIP.has(r.textContent.trim().toLowerCase()));
                    const pick = rand(safe.length ? safe : g);
                    (pick.tagName === 'BUTTON' && pick.type === 'submit' && (pick.type = 'button'), pick.click());
                    const t = pick.textContent.trim();
                    if (t) clickedOptions.push(t);
                }
            }

            // ── Toggles / checkboxes ──────────────────────────────────────────
            // Never flip "USE URL" — it replaces the file picker with a URL field.
            // There is one USE URL toggle per media field (image/video/audio).
            //
            // Detection strategy: TreeWalker finds the exact "use url" text nodes
            // (not element.textContent which pollutes from descendants). From each
            // text node, walk up and check DIRECT CHILDREN of each ancestor for a
            // toggle — avoids picking up unrelated toggles deep in the page tree.
            const USE_URL_RE = /use\\s+url/i;
            const TOGGLE_SEL = 'input[type="checkbox"],[role="switch"]';
            const protectedToggles = new Set();

            const walker = document.createTreeWalker(
                document.body,
                NodeFilter.SHOW_TEXT,
                { acceptNode: n => USE_URL_RE.test(n.nodeValue)
                    ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT }
            );
            // MESH-FIELD EXCEPTION (2026-07-10): "Meshy (Rigging)" and similar
            // models need a real 3D mesh (.glb/.fbx) as their actual input —
            // there is no local mesh file, only the verified Drive URLs in
            // meshPool. That file can ONLY reach the site via this same "Use
            // URL" toggle, so for a toggle whose OWN nearby context is
            // mesh-shaped (mentions glb/gltf/obj/fbx/stl/ply/mesh), turn it ON
            // instead of protecting it — confirmed live this was the actual
            // reason Meshy (Rigging) failed "not a .glb file" on every single
            // attempt: meshUrl was already correct, but the toggle that
            // reveals its URL textarea was always being kept off, so the URL
            // had nowhere to go.
            const MESH_CTX_RE = /\\b(glb|gltf|obj|fbx|stl|ply)\\b|\\bmesh\\b/i;
            const meshToggles = new Set();
            let tNode;
            while ((tNode = walker.nextNode())) {
                let p = tNode.parentElement;
                for (let i = 0; i < 8 && p && p !== document.body; i++) {
                    let found = false;
                    for (const child of Array.from(p.children)) {
                        let toggle = null;
                        if (child.matches(TOGGLE_SEL)) toggle = child;
                        else if (child.querySelector) toggle = child.querySelector(TOGGLE_SEL);
                        if (toggle) {
                            protectedToggles.add(toggle);
                            if (meshPool && MESH_CTX_RE.test(p.textContent || '')) {
                                meshToggles.add(toggle);
                            }
                            found = true;
                            break;
                        }
                    }
                    if (found) break;
                    p = p.parentElement;
                }
            }

            // A SWITCH ABOUT THE INPUT PICTURE IS MEANINGLESS WITHOUT ONE.
            //
            // HiDream o1 [Dev] is text-to-image and we turned on "keep original aspect", so the
            // site refused the job with "To preserve the image's original shape, please provide
            // only one reference image" — while we had provided none, and could not have: a
            // text-to-image model has no input picture. Four attempts, read back off the site's
            // own record.
            //
            // Same reasoning as the media groups we no longer open on a T2* model: the first
            // letter of a model's type is what it eats, and a switch that speaks about the
            // original, the reference or the input has nothing to speak about here. Left in
            // whatever state the form chose for itself rather than flipped on a coin.
            const ABOUT_THE_INPUT = /(?:^|[^a-z])(original|reference|input|source)(?:[^a-z]|$)/i;
            // ITS OWN LABEL, NOT THE WHOLE FORM'S TEXT. The first version accumulated the
            // textContent of four ancestors, which reaches <body> on a short form — so every
            // switch inherited the words of every other one, "Keep Original Aspect" matched for
            // all of them, and nothing was flipped at all. This project has been bitten by a
            // matcher climbing whole-form text before; it stops at the nearest heading, and
            // never at the body.
            const labelNear = el => {
                let p = el.parentElement, t = '';
                for (let i = 0; i < 3 && p && p !== document.body; i++) {
                    const h = p.querySelector('.generation-field-label, label, h1, h2, h3, h4');
                    if (h) { t = h.textContent || ''; break; }
                    p = p.parentElement;
                }
                return t + ' ' + (el.getAttribute('aria-label') || '');
            };
            Array.from(document.querySelectorAll(TOGGLE_SEL))
                .filter(el => vis(el) && !inSkip(el) && !protectedToggles.has(el))
                .filter(el => takesMediaIn || !ABOUT_THE_INPUT.test(labelNear(el)))
                .forEach(el => { if (Math.random() < 0.5) (el.tagName === 'BUTTON' && el.type === 'submit' && (el.type = 'button'), el.click()); });

            // Turn ON the mesh-field toggles now (after the random pass above,
            // so a stray random click on some OTHER toggle can't interfere),
            // THEN type the mesh URL into the input box each toggle reveals.
            // The revealed field is a plain <input> (confirmed live — the
            // existing cleanup step right below already targets
            // 'input[type="text"],input[type="url"],input:not([type])' for
            // this exact kind of field), NOT a <textarea>, so the generic
            // mesh-URL filler further down (which only scans <textarea>s)
            // can never reach it — this was the remaining reason Meshy
            // (Rigging) kept failing even after the toggle itself got fixed:
            // the box opened up but nothing ever typed into it.
            meshToggles.forEach(el => {
                const isOn = el.getAttribute('aria-checked') === 'true' || el.checked === true;
                if (!isOn) (el.tagName === 'BUTTON' && el.type === 'submit' && (el.type = 'button'), el.click());
                let p = el.parentElement;
                for (let i = 0; i < 10 && p && p !== document.body; i++) {
                    const inp = p.querySelector('input[type="text"],input[type="url"],input:not([type])');
                    if (inp && VISIBLE(inp)) {
                        setVal(inp, meshUrl, window.HTMLInputElement.prototype);
                        break;
                    }
                    p = p.parentElement;
                }
            });

            // ── Cleanup: turn off any USE URL that got flipped on ─────────────
            // When USE URL is ON, a URL input (placeholder starts with "https")
            // becomes visible. Find it and turn the toggle off — UNLESS it's
            // one of the mesh toggles we just deliberately turned on above.
            Array.from(document.querySelectorAll('input[type="text"],input[type="url"],input:not([type])'))
                .filter(el => VISIBLE(el) &&
                    /^https?:/i.test((el.placeholder || '').trim()))
                .forEach(urlInput => {
                    let p = urlInput.parentElement;
                    for (let i = 0; i < 10 && p && p !== document.body; i++) {
                        const sw = p.querySelector(
                            '[role="switch"][aria-checked="true"],input[type="checkbox"]:checked');
                        if (sw && !meshToggles.has(sw)) { (sw.tagName === 'BUTTON' && sw.type === 'submit' && (sw.type = 'button'), sw.click()); break; }
                        if (sw) break;
                        p = p.parentElement;
                    }
                });

            // ── Mesh/model-file URL fields (plain, ALWAYS-VISIBLE text input —
            // NOT behind a toggle) ─────────────────────────────────────────────
            // "Meshy (Rigging)" confirmed live 2026-07-10 has NO image input and
            // NO "Use URL" toggle at all (that whole toggle theory above was
            // solving a problem this model doesn't have) — its mesh field is
            // just a permanently-visible <input type="text"> labeled "Model
            // Url" with an https://...glb placeholder. The generic text-input
            // filler right below deliberately SKIPS any https-placeholder
            // field (correct for every OTHER URL field, where we have no real
            // file to offer) — so this one needs to be filled here, BEFORE
            // that skip, using the same verified meshPool URLs.
            if (meshUrl) {
                const MESH_INPUT_CTX_RE = /\\b(glb|gltf|obj|fbx|stl|ply)\\b|\\bmesh\\b|\\bmodel\\s*url\\b/i;
                Array.from(document.querySelectorAll('input[type="text"],input[type="url"],input:not([type])'))
                    .filter(el => vis(el) && !inSkip(el) && el.type !== 'file' && !el.value
                                  // A MESH BOX IS NOT A WEIGHTS BOX. The context test below
                                  // is already narrow — it wants glb/gltf/obj/fbx/mesh in the
                                  // box's own words — so this changes nothing today. It is
                                  // here because the same shared rule now guards every other
                                  // sweep of this shape, and one exception is how a rule
                                  // starts drifting back apart.
                                  && !HOLDS_WEIGHTS(el))
                    .forEach(el => {
                        const label = el.id ? (document.querySelector('label[for="' + el.id + '"]') || {}).textContent : '';
                        const info = ((el.placeholder || '') + ' ' + (el.getAttribute('aria-label') || '') + ' ' + (label || '')).toLowerCase();
                        if (MESH_INPUT_CTX_RE.test(info)) {
                            setVal(el, meshUrl, window.HTMLInputElement.prototype);
                        }
                    });
            }

            // "Point Map" fields (Sam 3 (3d Objects) et al.): confirmed live
            // 2026-07-11 this input's OWN placeholder/aria-label say nothing
            // ("point map" isn't in either) — its identifying text is a
            // nearby ancestor label instead, same shape as the mesh-URL
            // fields above but INVERTED: there we have no real DOM sample to
            // confirm, so unlike meshUrl/model-url this is a skip-only guard,
            // not a fill. Without it the field falls through to the generic
            // word-filler below and gets a random descriptive word, which the
            // site then rejects with "must start with http:// or https://" —
            // worse than leaving an optional field empty.
            const pointMapInputs = new Set();
            Array.from(document.querySelectorAll('input[type="text"],input:not([type])')).filter(vis).forEach(el => {
                let p = el.parentElement;
                for (let i = 0; i < 6 && p; i++) {
                    if (/point\\s*map/i.test(p.textContent || '')) { pointMapInputs.add(el); break; }
                    p = p.parentElement;
                }
            });

            // ── Text inputs (secondary fields — NOT prompt, NOT seed, NOT search) ─
            // Skip inputs with url-like placeholders (USE URL fields start with https://).
            const SKIP_TERMS = ['search','seed','url','email','username','password','query',
                                'lang','language','locale','country'];
            // "Bitrate" fields (Stable Audio 3, etc.) are type="text", not
            // type="number", so they used to fall into the generic word-filler
            // below and get stuffed with a random descriptive word — the site
            // then rejects it with "must be a number, optionally followed by
            // 'k'/'m'". Route them to a real valid literal instead.
            const BITRATE_VALUES = ['96k', '128k', '192k', '256k', '320k'];
            // HEX-COLOR fields (e.g. HeyGen Avatar 5's required background "Value",
            // placeholder "#FFFFFF"): a required hex box left empty (or filled with
            // a random word by the generic path below) keeps Create disabled /
            // fails validation. Detect a '#'-prefixed hex placeholder or a
            // color/hex label and fill a VALID random 6-digit hex instead. Tight
            // test (must start with '#', or say color/hex) so it can't misfire on
            // other short fields.
            const isHexColorField = el => {
                const ph = (el.placeholder || '').trim();
                const info = (ph + ' ' + (el.getAttribute('aria-label') || '')).toLowerCase();
                return /^#[0-9a-fA-F]{3,8}$/.test(ph) || /\\bcolou?r\\b|\\bhex\\b/.test(info);
            };
            const randHex = () => '#' + Math.floor(Math.random() * 0x1000000).toString(16).padStart(6, '0');
            Array.from(document.querySelectorAll('input[type="text"],input:not([type])'))
                .filter(el => {
                    if (!vis(el) || inSkip(el) || el.type === 'file' || pointMapInputs.has(el)) return false;
                    // THE SAME GUARD THE TEXTAREA PATH HAS. There are two fill paths through
                    // this sweep and putting the rule on only one of them is worth nothing:
                    // Recraft v4's "Style ID" is an <input>, so a never-fill list applied only
                    // to <textarea> left it being written to exactly as before, and the
                    // verification run failed on the identical message.
                    {
                        // ONE MATCHER, shared with the pass that clears these — see
                        // NAMES_FIELD. Demanding an exact heading is what let the box be
                        // written to while the clear could still find it.
                        if (neverFill && neverFill.some(n => NAMES_FIELD(el, n)))
                            return false;
                        // A field whose options the model publishes is handled below by
                        // value, not by prose — same rule as the textarea path.
                        if (publishedValues && Object.keys(publishedValues).some(
                                lab => _flat(lab) === _flat(FIELD_NAME(el)))) return false;
                    }
                    const ph = (el.placeholder || '').trim();
                    if (/^https?:\\/\\//i.test(ph)) return false;  // USE URL placeholder
                    if (isHexColorField(el)) return true;  // always (re)fill a color field with a valid hex
                    // Leave a STRUCTURED site default in place — a short,
                    // spaceless, digit-bearing value ("192k", "16:9", "0.75",
                    // "1024x1024", an org/repo id) is a real value, not prose,
                    // and overwriting it with a random word breaks the model
                    // (the textarea path already protects these via
                    // looksStructured; the text-INPUT path had no equivalent —
                    // field-fill audit 2026-07-14). Same test, inlined because
                    // looksStructured is declared further down.
                    const cur = (el.value || '').trim();
                    if (cur.length > 0 && cur.length <= 12 && !/\\s/.test(cur) && /\\d/.test(cur)) return false;
                    const info = (ph + ' ' + (el.getAttribute('aria-label') || '')).toLowerCase();
                    return !SKIP_TERMS.some(t => info.includes(t));
                })
                .forEach(el => {
                    const info = ((el.placeholder || '') + ' ' +
                        (el.getAttribute('aria-label') || '')).toLowerCase();
                    const val = isHexColorField(el) ? randHex()
                        : (info.includes('bitrate') ? rand(BITRATE_VALUES) : rand(words));
                    setVal(el, val, window.HTMLInputElement.prototype);
                });

            // ── Number inputs (skip seed) ─────────────────────────────────────
            // Helper: get the human-visible label for an input by checking
            // aria-label, a <label for="..."> element, or nearby ancestor text.
            const getInputLabel = el => {
                if (el.getAttribute('aria-label')) return el.getAttribute('aria-label').toLowerCase();
                if (el.id) {
                    const lbl = document.querySelector('label[for="' + el.id + '"]');
                    if (lbl) return lbl.textContent.toLowerCase();
                }
                let p = el.parentElement;
                for (let i = 0; i < 6 && p; i++) {
                    const t = p.textContent.toLowerCase();
                    if (t.includes('speaker')) return t;
                    p = p.parentElement;
                }
                return (el.placeholder || '').toLowerCase();
            };
            Array.from(document.querySelectorAll('input[type="number"]'))
                .filter(el => {
                    if (!vis(el) || inSkip(el)) return false;
                    const info = ((el.placeholder || '') + ' ' +
                        (el.getAttribute('aria-label') || '')).toLowerCase();
                    return !info.includes('seed');
                })
                .forEach(el => {
                    const label = getInputLabel(el);
                    // Speaker ID: always 1–6, never use element min/max
                    if (label.includes('speaker')) {
                        setVal(el, String(Math.floor(Math.random() * 6) + 1),
                            window.HTMLInputElement.prototype);
                        return;
                    }
                    const mn = parseFloat(el.min != null && el.min !== '' ? el.min : '0');
                    let mx = parseFloat(el.max != null && el.max !== '' ? el.max : '100');
                    // Image dimension fields must stay ≤ 4096 — servers reject larger values.
                    // "Custom Size" toggles reveal width/height inputs with max up to 8192;
                    // the API silently rejects > 4096 with a validation error.
                    const dimWords = ['width','height','size','dimension','resolution'];
                    if (dimWords.some(k => label.includes(k))) mx = Math.min(mx, 4096);
                    const st = parseFloat(el.step != null && el.step !== '' ? el.step : '1');
                    const raw = mn + Math.random() * (mx - mn);
                    const val = st >= 1 ? Math.round(raw) : parseFloat(raw.toFixed(2));
                    setVal(el, String(Math.max(mn, Math.min(mx, val))),
                        window.HTMLInputElement.prototype);
                });

            // ── Native <select> ───────────────────────────────────────────────
            Array.from(document.querySelectorAll('select'))
                .filter(el => vis(el) && !inSkip(el))
                .forEach(el => {
                    // AN EMPTY-VALUED OPTION IS A PLACEHOLDER, not a choice. "Choose…" with
                    // value="" is the universal way to spell "nothing selected", so picking it
                    // leaves the field exactly as unset as before — and this sweep exists to
                    // make sure every control HAS a value before Create. A required field left
                    // empty is refused by the site and reported as the model failing.
                    // Only skipped when something else is available: if every option is empty
                    // the list stands as it is, since there is then nothing better to pick.
                    const all = Array.from(el.options).filter(o => !o.disabled);
                    const real = all.filter(o => o.value !== '');
                    const opts = real.length ? real : all;
                    if (opts.length < 2) return;
                    el.value = rand(opts).value;
                    el.dispatchEvent(new Event('change', {bubbles: true}));
                });

            // ── Secondary textareas (index ≥ 1 — first is main prompt, left alone) ─
            // Each secondary field is CLASSIFIED by its own context text (placeholder
            // + aria-label + nearest heading/label) and filled from the matching bank,
            // instead of blindly reusing one speech phrase for every field. This is
            // why lyrics fields now get lyrics, tag fields get comma tags, edit-
            // instruction fields get an imperative, detection fields get class labels,
            // and size fields get a size value. Unmatched fields fall back to speech/
            // singable phrases (the previous universal default), which stays safe for
            // scene TEXT, dialogue, negative prompt, and context boxes.
            const contextFor = (ta) => {
                let ctx = ((ta.getAttribute('placeholder') || '') + ' ' +
                           (ta.getAttribute('aria-label') || '')).toLowerCase();
                // Walk ancestors and pull any heading/label text nearby. 8
                // levels (not the original 4) — confirmed live 2026-07-10 on
                // "LTX v2 : 19B (LORA)": its LoRA path field's OWN immediate
                // label is just generic "Path", with the actual "LoRAInput
                // #1"/"LoRAs" group heading sitting 5-7 ancestors up, past
                // the old 4-level cap — so the lora/safetensors detector
                // below could never see it. 8 levels matches the depth
                // already used by the file-input context scans elsewhere in
                // this same function.
                //
                // The immediate (level-0) label is captured SEPARATELY and
                // placed before a '@@@' delimiter — confirmed live the SAME
                // "LoRAInput" group has 3 sibling fields (Path, Weight Name,
                // Scale) that all end up sharing "lora"/"loras" in their
                // wide-walk text once depth reaches the shared group
                // container, making "path" alone ambiguous between siblings
                // once mixed into one flat string. Checks that need to know
                // THIS FIELD'S OWN label specifically (not a sibling's)
                // should match before '@@@'; checks that just need "is this
                // anywhere in a lora-ish group" can match anywhere.
                const level0 = ta.parentElement ? ta.parentElement.querySelector('h1,h2,h3,h4,label,[class*="label"]') : null;
                ctx = (level0 && level0.textContent ? level0.textContent.toLowerCase() : '') + ' @@@ ' + ctx;
                let p = ta.parentElement;
                for (let k = 0; k < 8 && p; k++) {
                    const h = p.querySelector('h1,h2,h3,h4,label,[class*="label"]');
                    if (h && h.textContent) ctx += ' ' + h.textContent.toLowerCase();
                    p = p.parentElement;
                }
                // AND THE NAME OF THE FIELD A REPEATING ROW BELONGS TO. A row's own label is
                // "Item #2" and its field's name is a heading OUTSIDE the row, so none of the
                // walking above can reach it: the ancestor querySelector returns the first
                // label in each subtree, which for a group container is the row heading again.
                // Without this a Target Sizes row matched no rule and took the speech bank —
                // see FIELD_NAME's note in oa_slot_boundary for what that cost.
                const owner = FIELD_NAME(ta);
                if (owner) ctx += ' ' + owner.toLowerCase();
                return ctx;
            };
            const pickBank = (ctx) => {
                // ADD-ON / cost-upgrade fields (Hyper3D Rodin's "Addons") are
                // TEXTAREAS on this site, and the server expects an ARRAY (default
                // []) — NOT text. Confirmed 2026-07-21 from the captured
                // /api/generate payload: this sentence-filler was submitting
                // e.g. "addons":"The weather outside looks…" → "Validation failed
                // for field Addons". Leave it EMPTY (its default) — never fill it.
                // Checked FIRST so no later bank can reach it.
                if (/\\baddons?\\b|\\bhigh[\\s-]?pack\\b/.test(ctx)) return '__skip__';
                // Known-model override: an explicit, hand-verified file for
                // the specific models we've already confirmed live (see
                // _mesh_url_for_current_model). Takes priority when present,
                // so these stay exactly as tested.
                if (meshUrl && /url/.test(ctx)) return [meshUrl];
                // GENERAL fallback (2026-07-10, user request: make this apply
                // to any model with a field shaped like this, not just the
                // ones we've explicitly listed): detect a "wants a 3D mesh
                // file" field by its OWN context — a file-extension mention
                // (.glb/.gltf/.obj/.fbx/.stl/.ply) or the word "mesh" — and
                // supply one of our verified files even for models we've
                // never seen before. FBX is picked only when the field
                // itself calls for FBX specifically (e.g. "ONLY FBX format
                // supported"); a character/rig/body/pose/animation mention
                // prefers the humanoid mesh; everything else gets the
                // generic object mesh. Not perfectly tailored to every
                // model's semantics, but always a REAL, valid mesh file
                // instead of a random word guaranteed to fail.
                // A DATASET FIELD WANTS A ZIP OF MESHES, NOT A MESH. Checked before the
                // mesh branch below, because a dataset field's own help text names the
                // same extensions that branch matches on — and a single .glb in a "Data
                // Url" field is how Trellis v2 (LoRA Trainer) failed three times in one
                // run (data_url went out empty, then wrong).
                // ONE LEVEL OF ESCAPING, like every rule around it. This line carried two, so
                // the browser received /\\\\bzip\\\\b|\\\\bdataset\\\\b|3d assets/ — a regex asking for a
                // literal backslash followed by "zip". It could never match a label, and only
                // the bare "3d assets" alternative beside it had ever fired. Found by sweeping
                // the neighbours after the Target Sizes plural, not by anything failing.
                if (datasetPool && (/\\bzips?\\b|\\bdatasets?\\b|3d assets/.test(ctx))) {
                    return [datasetPool['3d_assets_zip']];
                }
                if (meshPool && (/\\b(glb|gltf|obj|fbx|stl|ply)\\b/.test(ctx) || /\\bmesh(es)?\\b/.test(ctx))) {
                    if (/\\bfbx\\b/.test(ctx)) return [meshPool.humanoid_fbx];
                    if (/\\b(rig|character|humanoid|body|pose|animat)/.test(ctx)) return [meshPool.humanoid_glb];
                    return [meshPool.object];
                }
                // Same general approach for the Veo (First-Last-Frame)
                // family's paired image fields ("First Frame URL"/"Last
                // Frame URL") — no per-model list needed, any field whose
                // context says "frame" + "first"/"last" gets matched, so it
                // also covers any future model shaped the same way.
                if (framePool && /\\bframes?\\b/.test(ctx)) {
                    if (/\\bfirst\\b/.test(ctx)) return [framePool.first];
                    if (/\\blast\\b/.test(ctx)) return [framePool.last];
                }
                // Same general approach for "Source Face Url"-style fields
                // (Half Moon AI (Face Swap : Multi) confirmed live 2026-07-10:
                // a genuine <textarea> with a Pexels photo URL as its
                // placeholder — a URL-paste field, distinct from that same
                // model's separate "Target Image" upload widget). Any field
                // whose context mentions "face" gets a real verified
                // portrait URL — matched by "1"/"2" for numbered multi-source
                // fields, defaulting to the first photo otherwise. Checked
                // before the generic https?:// skip below, since the site's
                // own placeholder text (a real example URL) would otherwise
                // trip that guard first.
                if (facePool && /\\bfaces?\\b/.test(ctx)) {
                    if (/\\b2\\b/.test(ctx)) return [facePool['2']];
                    return [facePool['1']];
                }
                // Same general approach for Virtual Try-on's "Garment Image"/
                // "Model Image" URL-paste fields (Fashn Tryon v1.5 confirmed
                // live 2026-07-10: genuine <textarea>s, no upload widget at
                // all for this model) — matched by field context, covering
                // any future try-on model shaped the same way. Garment
                // checked first since "model image" alone is a more generic
                // phrase that could otherwise be reached first.
                if (garmentUrlPool && /\\bgarments?\\b/.test(ctx)) return [garmentUrlPool.garment];
                if (garmentUrlPool && /\\bmodel\\s*image\\b/.test(ctx)) return [garmentUrlPool.person];
                // Base-model / HuggingFace-ID fields (SDXL & SD (Inpaint)'s
                // "Model Name" confirmed live 2026-07-10: placeholder is a
                // real HF-style "org/repo" path, e.g.
                // "diffusers/stable-diffusion-xl-1.0-inpainting-0.1" — a
                // random descriptive word here fails with "model not found."
                // Matched generically by the field's own "model name"/"base
                // model" label plus an org/repo-shaped placeholder, not
                // hardcoded to this one model.
                if (/\\bmodel\\s*name\\b|\\bbase\\s*model\\b/.test(ctx) && /\\w+\\/[\\w.-]+/.test(ctx)) {
                    return ['stabilityai/stable-diffusion-xl-base-1.0'];
                }
                // Real HuggingFace-hosted LoRA .safetensors URL for the LTX
                // "LoRA"-family models (loraUrl resolves via
                // _lora_url_for_current_model — only non-null for models
                // whose OWN name says "lora", so this never fires for an
                // unrelated field on some other model). Requires "path" too
                // — confirmed live 2026-07-10 the "LoRAInput" group has 3
                // sibling fields (Path, Weight Name, Scale) all sharing the
                // same "lora"-mentioning group heading once the ancestor
                // walk is deep enough to see it; without the "path"
                // requirement this also matched "Weight Name" (wrong — that
                // one is just a short display name, not a file path).
                // Checked before the generic skip below, which stays as the
                // fallback for any OTHER lora-shaped field we don't have a
                // matching file for (e.g. Creative Upscaler's optional
                // additional_lora_url).
                if (loraUrl && /lora|safetensors/.test(ctx) && /^[^@]*\\bpath\\b/.test(ctx)) return [loraUrl];
                // URL-shaped fields (LoRA file links, etc. — placeholder
                // literally reads "https://example.com/path/to/lora.safetensors")
                // need a REAL, hosted file we don't have. A random descriptive
                // phrase there is WORSE than leaving it empty: the phrase is
                // guaranteed to fail ("couldn't access your LoRA file"), while
                // an empty optional field may just mean the model runs fine
                // without it. Checked first, same reasoning as the other
                // guards below. Also catches ANY OTHER field whose own label
                // says "URL" that none of the specific real-file handlers
                // above matched — confirmed live 2026-07-10 on "Sam 3 (3d
                // Objects)"'s "Pointmap URL" field, which got filled with a
                // random sentence ("The quick brown fox...") and failed with
                // "The URL you provided... is invalid." This is a STANDING
                // catch-all, not a per-model patch: model_schemas.json only
                // contains schemas for models already visited at least once,
                // so a manual sweep for "URL" fields can only be as complete
                // as what's been scanned so far — this makes any future
                // not-yet-discovered URL-shaped field safe by default
                // (skipped, not guessed) the first time it's ever seen,
                // without needing a prior sweep to have found it.
                // "Point Map"/"Pointmap" (Sam 3 (3d Objects) et al.): confirmed
                // live 2026-07-11 the site's VISIBLE label is just "Point Map"
                // — no literal word "url" anywhere in the on-page text (only
                // in the API schema's internal title/help tooltip, which this
                // context string never sees) — so the \burl\b guard above
                // never fired and this kept getting a random phrase. Named
                // explicitly since it's a recurring, identifiable field shape
                // (optional external NPY/NPZ depth data we don't have a real
                // file for), same treatment as the other named exceptions.
                if (/point\\s*map/.test(ctx)) return '__skip__';
                // A MODEL WITH SEVERAL LORA FIELDS gets the adapter built for THIS one. Checked
                // before the skip below, which is there because most lora-shaped fields have no
                // file we could put in them — Trellis v2 (LoRA)'s three do, and it refused every
                // attempt with "please provide at least one TRELLIS.2 LoRA URL for sparse
                // structure, geometry, or texture" while all three sat empty.
                if (loraByField && /lora|safetensors/.test(ctx)) {
                    const hit = loraByField.find(f => ctx.includes(f.match));
                    if (hit) return [hit.url];
                }
                // …AND A BOX CALLED "PATH", which is the same rule oa_text_fields applies in
                // Python, for the same reason: every LoRA row on this site labels its box
                // plainly "Path", and no field of that name wants an English sentence.
                //
                // BOTH WRITERS HAVE TO KNOW IT. Blanking it in the smart-fill alone simply
                // handed the empty box to THIS pass, which filled it with a descriptive
                // phrase — ten LoRA models failing, with the site quoting our own sentence
                // back as an invalid path. Two spellings of one rule, because one side is
                // Python and the other runs inside the page; a third writer would be the
                // moment to make it one shared thing.
                if (/lora|safetensors|https?:\\/\\/|\\burls?\\b|\\bpath\\b/.test(ctx)) return '__skip__';
                // Bitrate is a TEXTAREA on this site (Stable Audio 3's "Bitrate"
                // field), not an <input> — it was falling into this generic
                // secondary-textarea filler and getting overwritten with a random
                // descriptive word (e.g. "shimmer"), even though the field already
                // ships with a valid default like "192k". The site then rejects the
                // word with "must be a number, optionally followed by 'k'/'m'".
                // Checked first so it can't be shadowed by any other keyword match.
                if (/bitrate/.test(ctx)) return ['96k', '128k', '192k', '256k', '320k'];
                // Hex-COLOR fields are TEXTAREAS on this site (HeyGen Avatar 5's
                // background "Value", placeholder "#FFFFFF") — the generic phrase
                // fallback below stuffed a sentence in, an invalid color. Detect a
                // hex placeholder token or a color/hex label and return valid hexes.
                // A HEX CODE ONLY WHERE ONE IS WANTED. This used to fire on the bare word
                // "colour" too, which is most colour fields and not the ones that take a code.
                // Bria - Fibo Gen v1.5 has a "Color Scheme" box and refused all three attempts:
                //   "The color scheme you entered isn't valid. Please use simple text like
                //    'blue' or 'warm colors,' not complex codes or formats."
                // It says outright that a code is the wrong shape. So a hex now needs evidence
                // — a hex example or placeholder in the field's own text, or the word "hex" —
                // and a field that merely talks about colour gets colour WORDS, which is what
                // HeyGen's "#FFFFFF"-placeholder box never had and this one always wanted.
                if (/(^|\\s|@)#[0-9a-f]{3,8}(\\s|$)/i.test(ctx) || /\\bhex\\b/.test(ctx))
                    return ['#ffffff', '#1e90ff', '#ff5733', '#22aa66', '#9b59b6', '#111111'];
                // SINGLE WORDS, because that is the vocabulary these fields actually take.
                // Bria - Fibo Gen v1.5 refused "warm colors" and named what it wanted:
                //   "Please choose from the available options, like "warm", "cool", or
                //    "monochromatic"."
                // A two-word phrase reads naturally and is not what the field accepts; every
                // entry here is a word a colour-scheme field plausibly enumerates on its own.
                if (/\\bcolou?rs?\\b|\\bpalette\\b|\\bcolou?r\\s*scheme\\b/.test(ctx))
                    return ['warm', 'cool', 'monochromatic', 'vibrant', 'muted', 'pastel'];
                // A lone "Width"/"Height" field wants a SINGLE integer, not a
                // "WxH" pair — only size/resolution/dimension get the pair.
                // PLURALS, and this is the second time the same trap has been paid for here —
                // see the 'labels?' note below, written when \\blabel\\b failed to match
                // "Labels Fg1". \\bsize\\b does not match "Target Sizes" either: the boundary
                // after "size" is a letter. The field name only started reaching this rule at
                // all once a row learned its group's name, and it was refused anyway.
                if (/\\b(widths?|heights?)\\b/.test(ctx) && !/\\b(sizes?|resolutions?|dimensions?)\\b/.test(ctx)) return '__dim1__';
                if (/\\b(sizes?|resolutions?|dimensions?)\\b/.test(ctx)) return SIZES;
                // Language / locale fields need a VALID ISO 639-1 code, NEVER a
                // phrase — a spoken phrase here is what caused "The language code
                // you entered isn't valid" on dubbing/translate models. Source vs
                // target get DIFFERENT codes so a translate model never gets
                // source == target. This runs for every model type, so it fixes
                // both audio (ElevenLabs Dubbing) and video (Kling o3 Edit).
                if (/\\b(langs?|languages?|locales?)\\b/.test(ctx)) {
                    if (/target|output|\\bto\\b|dub|destination/.test(ctx)) return '__lang_target__';
                    return '__lang_source__';
                }
                if (/negative/.test(ctx)) return banks.negative;
                if (/\\b(lyrics?|verses?|chorus|choruses|songs?)\\b/.test(ctx)) return banks.lyrics;
                if (/\\b(tags?|keywords?|booru|danbooru)\\b/.test(ctx)) return banks.tags;
                if (/instruction|command|edit prompt|how.*(edit|change)|describe.*(change|edit)|modif/.test(ctx)) return banks.instruction;
                // NOTE: 'labels?' (not just 'label') — confirmed live 2026-07-10
                // Hunyuan World's "Labels Fg1"/"Labels Fg2" fields are plural,
                // and \blabel\b alone doesn't match "labels" (no word boundary
                // before the trailing 's'), so they fell through to the
                // generic speech bank instead of real object-class names.
                if (/\\b(labels?|class|classes|categor|objects? to|segment|detect)\\b/.test(ctx)) return banks.labels;
                return banks.speech;   // dialogue / scene text / context / default
            };
            // A LIST, so two rows of the same repeating group do not get the same value. Target
            // Sizes takes as many rows as you add, and a person adding a second one is asking
            // for a second SIZE — filling both with 1024x1024 exercises nothing the first row
            // did not. Every entry sits inside the 1K preset on purpose: a model offering
            // 1K/2K/4K would rightly refuse 1920x1080 against 1K, and that refusal would look
            // like a site bug in the report when it was ours.
            const SIZES = ['1024x1024', '768x1024', '1024x576', '640x640', '512x512'];
            const SPECIAL = { '__dim1__': '1024', '__lang_source__': 'en', '__lang_target__': 'es' };
            // GENERAL guard (not bitrate-specific): a short, spaceless, digit-
            // containing default — "192k", "44100", "16:9", "1024x1024" — is a
            // structured VALUE, not prose. Prose defaults (lyrics placeholders,
            // scene descriptions) are always longer and contain spaces. Any
            // secondary textarea that already holds something structured-looking
            // is left alone instead of being blindly overwritten with a random
            // word — this is what protects every model shaped like this (not
            // just Stable Audio 3's bitrate field), without needing to name the
            // field. Genuinely EMPTY fields, or ones holding ordinary prose,
            // still get classified/filled as before.
            const looksStructured = (val) => {
                val = (val || '').trim();
                return val.length > 0 && val.length <= 12 && !/\\s/.test(val) && /\\d/.test(val);
            };
            const tas = Array.from(document.querySelectorAll('textarea')).filter(vis);
            // "Point Map" fields (Sam 3 (3d Objects) et al.): confirmed live
            // 2026-07-11 the label "Pointmap Url" sits as PLAIN TEXT in an
            // ancestor div — not inside an h1-h4/label/[class*="label"]
            // element — so contextFor()'s tag-scoped ancestor walk never
            // sees it, ctx comes back generic, and pickBank's \burl\b guard
            // never gets a chance to fire. A full textContent scan (not
            // restricted to labeled tags) is the only way to actually catch
            // this shape, same fix already applied to plain <input> fields.
            const pointMapTextareas = new Set();
            tas.forEach(ta => {
                let p = ta.parentElement;
                for (let i = 0; i < 6 && p; i++) {
                    if (/point\\s*map/i.test(p.textContent || '')) { pointMapTextareas.add(ta); break; }
                    p = p.parentElement;
                }
            });
            // A textarea whose PLACEHOLDER is a single short word (e.g. "aaron")
            // is an ENUM / NAME field (a voice name, a speaker id), NOT a prose
            // field — its placeholder is a valid EXAMPLE value, not an
            // instruction like "Enter your prompt…". Stuffing a singable phrase
            // here is what produced "\"Somewhere over the rainbow\" is not an
            // available voice" on Chatterbox/F5 TTS. Keep the site's valid
            // default when one is present; if empty, use the placeholder's own
            // example value (guaranteed valid) rather than a random phrase.
            const isExampleValuePlaceholder = ta => {
                const ph = (ta.placeholder || '').trim();
                return ph.length > 0 && ph.length <= 15 && !/\\s/.test(ph)
                       && /^[A-Za-z][A-Za-z0-9._-]*$/.test(ph);
            };
            for (let i = 1; i < tas.length; i++) {
                if (pointMapTextareas.has(tas[i])) continue;
                if (looksStructured(tas[i].value)) continue;
                if (isExampleValuePlaceholder(tas[i])) {
                    if (!(tas[i].value || '').trim()) {
                        setVal(tas[i], (tas[i].placeholder || '').trim(), window.HTMLTextAreaElement.prototype);
                    }
                    continue;   // leave a present default untouched
                }
                // NEVER TOUCHED IS NOT THE SAME AS EMPTIED. Recraft v4's style_id was being
                // written to and then cleared before Create; React keeps "" for a control it
                // has seen, and "" is not a valid uuid4 either, so the site refused it again.
                // A box this sweep never writes to is left out of the submission entirely,
                // which is what 'no custom style' actually means.
                if (neverFill && neverFill.some(n => NAMES_FIELD(tas[i], n))) continue;
                // THE MODEL'S OWN OPTIONS, where it publishes them — prose has no place in a
                // field with a known value set, and picking from the set keeps the form varied
                // between runs instead of frozen at its defaults.
                {
                    const _pub = publishedValues && Object.entries(publishedValues).find(
                        ([lab]) => _flat(lab) === _flat(FIELD_NAME(tas[i])));
                    if (_pub && _pub[1] && _pub[1].length) {
                        setVal(tas[i], rand(_pub[1]), window.HTMLTextAreaElement.prototype);
                        continue;
                    }
                }
                const bank = pickBank(contextFor(tas[i]));
                if (bank === '__skip__') continue;
                const val = (typeof bank === 'string') ? SPECIAL[bank] : rand(bank);
                if (val != null) setVal(tas[i], val, window.HTMLTextAreaElement.prototype);
            }
            return clickedOptions;
        }"""


async def _randomize_remaining_elements(page):
    """Catch-all called after every profile: randomizes any interactive elements
    not already set by the specific profile handler.

    JS pass (synchronous, fast):
      - [role="radio"] groups → click one random option per group
      - input[type=checkbox] / [role="switch"] → 50% chance to flip each
      - input[type=text] (non-search, non-seed) → fill with a random descriptive word
      - input[type=number] (non-seed) → set to a random value within min/max
      - native <select> → pick a random option
      - Secondary textareas (index ≥ 1) → fill with a random descriptive word
        (index 0 is the main prompt — already filled by fill_prompt, left alone)

    Python async pass:
      - Custom [role="combobox"] dropdowns → open, click random option, close

    Note: "First Frame"/"Last Frame" file-upload pairs are filled earlier, in
    run_profile() right after clear_all_file_fields — see _fill_paired_frame_images.
    """
    _step("randomize_settings")
    try:
        _clicked_options = await page.evaluate(
            with_slot_stop(_RANDOMIZE_REMAINING_JS), {'words': _DESCRIPTIVE_WORDS, 'meshUrl': _mesh_url_for_current_model(), 'meshPool': _MESH_URL_POOL, 'framePool': _FRAME_URL_POOL, 'facePool': _FACE_URL_POOL, 'garmentUrlPool': _GARMENT_URL_POOL, 'loraUrl': _lora_url_for_current_model(), 'datasetPool': _DATASET_URL_POOL, 'takesMediaIn': RUN.model_type in MEDIA_IN_TYPES, 'neverFill': _labels_never_to_fill(), 'loraByField': _loras_by_field_for_current_model(),
            'publishedValues': _values_the_model_publishes_by_label(),
            'banks': {
            'speech': _speech_bank(),
            'lyrics': _LYRICS_PHRASES,
            'tags': _TAGS_PHRASES,
            'instruction': _INSTRUCTION_PHRASES,
            'labels': _LABELS_PHRASES,
            'negative': NEGATIVE_PROMPTS,
        }})
        # Remember this attempt's clicks so a plan-gated-feature rejection can
        # be attributed to them (record_failure reads this via
        # _LAST_CLICKED_OPTIONS when the error matches _PLAN_ERROR_RE).
        if RUN.model_name:
            _LAST_CLICKED_OPTIONS[RUN.model_name] = list(_clicked_options or [])
        if _os.environ.get("OTOY_TRACE_RANDOMIZE"):
            print(f"    [trace] randomize_settings clicked: {_clicked_options}")
        await page.wait_for_timeout(150)
    except Exception:
        pass

    # ── Custom comboboxes: need async click-wait-click ────────────────────────
    # Collect visible comboboxes that aren't the model selector or filter dropdowns.
    # CRITICAL: target each by its INDEX among all comboboxes, NOT by aria-label.
    # Some dropdowns (e.g. the unlabeled "Quality" picker) have an EMPTY aria-label;
    # the old code fell back to the selector '[role="combobox"]' + .first for those,
    # which is the MODEL SELECTOR (always the first combobox) — so it opened the
    # model picker and clicked a random model, silently switching the model
    # (Object removal → DWPose/Recraft/…). This "drift" hit every page with an
    # unlabeled dropdown. Index targeting can never resolve to index 0 because the
    # model selector is filtered out by the SKIP list below.
    try:
        cb_indices = await page.evaluate(with_slot_stop("""() => {
            VIS_DECL
            const SKIP = ['selected model', 'filter:', 'search'];
            // ADD-ON / cost-upgrade dropdowns (Hyper3D - Rodin's "Addons": default
            // [], only value "HighPack" = 4K/high-poly at TRIPLE cost) must be left
            // at default — picking a value here caused "Validation failed for field
            // Addons". The nearAddon skip in the first JS pass only guards radios/
            // toggles/selects/text; Addons on some Rodin variants is a COMBOBOX,
            // which this pass reached unguarded (confirmed live 2026-07-21). Skip
            // any combobox whose own label OR nearby text is add-on-shaped.
            const ADDON_RE = /\\baddons?\\b|\\bhigh[\\s-]?pack\\b/i;
            const nearAddon = el => {
                let p = el;
                for (let i = 0; i < 6 && p && p !== document.body; i++) {
                    const t = p.textContent || '';
                    if (t.length < 300 && ADDON_RE.test(t)) return true;
                    p = p.parentElement;
                }
                return false;
            };
            const all = Array.from(document.querySelectorAll('[role="combobox"]'));
            const out = [];
            all.forEach((el, i) => {
                if (!vis(el)) return;
                const lbl = (el.getAttribute('aria-label') || '').toLowerCase();
                if (SKIP.some(s => lbl.includes(s))) return;
                if (ADDON_RE.test(lbl) || nearAddon(el)) return;   // never randomize add-on dropdowns
                out.push(i);
            });
            return out.slice(0, 6);
        }"""))
    except Exception:
        cb_indices = []

    for idx in cb_indices:
        try:
            trigger = page.locator('[role="combobox"]').nth(idx)
            if not await trigger.is_visible(timeout=400):
                continue
            # Safety net: never operate on the model selector even if indices shift.
            _lbl = (await trigger.get_attribute('aria-label') or '').lower()
            if 'selected model' in _lbl:
                continue
            await trigger.click(timeout=1000)
            opts = page.locator('[role="option"]:visible, [role="listbox"] button:visible')
            # SPEED: wait for the dropdown's options to actually render — returns
            # the instant they appear — instead of a blind 300ms pause. Short cap
            # as the safety-net fallback if this dropdown opens some other way.
            try:
                await opts.first.wait_for(state='visible', timeout=1500)
            except Exception:
                pass
            count = await opts.count()
            if count >= 2:
                _pick = random.randint(0, count - 1)
                _picked_txt = ''
                try:
                    _picked_txt = (await opts.nth(_pick).text_content(timeout=300) or '').strip()
                except Exception:
                    pass
                await opts.nth(_pick).click(timeout=1000)
                # Record for the plan-error diagnostic print, same as radio
                # picks (see _LAST_CLICKED_OPTIONS — never used for avoidance).
                if _picked_txt and RUN.model_name:
                    _LAST_CLICKED_OPTIONS.setdefault(RUN.model_name, []).append(_picked_txt)
                await page.wait_for_timeout(120)
            else:
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(100)
        except Exception:
            try:
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(100)
            except Exception:
                pass
