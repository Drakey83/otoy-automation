"""Text boxes that are not the prompt.

A model may have several places to type, and only one of them is the prompt. The rest — a
style id, a set of labels, a line to be spoken aloud, a negative prompt — each want something
different, and a value that suits one is wrong in another.

WHAT MADE THIS WORTH ITS OWN FILE. Spoken text is the awkward case. A model that reads a line
aloud needs ENOUGH words to cover the video it is generating; too few and the site rejects it
or the character stops moving halfway through. So the length is computed from the clip, not
picked, and a short canned phrase is never enough on its own. Getting that wrong is invisible
in a screenshot and obvious in the output.
"""
import json
import random
import re

from oa_slot_boundary import with_slot_stop
from oa_media_pools import _DATASET_URL_POOL, is_one_of_our_assets
from oa_current_model import RUN
# _smart_text_value LIVES HERE now (E7) — this module was its only heavy caller.
from oa_learning import _LAST_SUBMITTED_TEXT_VALUES, _LEARNED_TEXT_VALUES
from oa_model_knowledge import (
    accepted_options_for, the_enum_a_field_publishes, the_values_published_for_label,
    _field_must_name_something_that_exists,
    _SCHEMA_RANGES_BY_BOUNDS, _model_speaks_its_text, have_schemas, schema_for,
)
from oa_profiles import _SPOKEN_MIN_CHARS
from oa_text_banks import _SINGABLE_PHRASES, _SPEECH_PHRASES
from oa_widgets import _set_radix_slider, rand_prompt


def _norm_label(s):
    return (s or "").strip().lower()


def _promote_main_prompt(text_fields, model_name=''):
    """Make sure a model's PRIMARY text box is marked as its main prompt.

    THE BUG this fixes, reported live on Kling Video v1 - TTS: the site rejected the
    submission with "It looks like you haven't typed anything yet!" even though the
    box had been filled. The scan had recorded that model's single text box as
    `is_main_prompt: false, required: false` — the site's form doesn't mark it
    required — and _apply_smart_text_values, which runs as the AUTHORITATIVE pass
    immediately before Create and only handles non-main-prompt fields, decided a
    not-required box labelled "Text" should be blank. So the text was typed, then
    wiped a moment before submitting. It affected 12 models, all of them TTS or
    avatar models whose one box IS the thing the model consumes.

    The rule: if nothing is marked as the main prompt, the primary box becomes it —
    the only text field, or failing that the one whose label reads like the model's
    content ("text", "script", "message", "prompt", "dialogue"). A field marked as
    the main prompt is left to the prompt filler and never blanked.

    Applied at RUN time rather than in the scan, so it fixes the catalogues already
    on disk without needing a re-scan of every model.
    """
    fields = [f for f in (text_fields or []) if isinstance(f, dict)]
    if not fields:
        return text_fields

    mains = [f for f in fields if f.get('is_main_prompt')]
    if len(mains) > 1:
        # MORE THAN ONE box flagged as the main prompt — and _apply_smart_text_values
        # only fills NON-main-prompt boxes, so every extra one is skipped. When an
        # extra is REQUIRED the site never enables Create and the run reports "Could
        # not click Create button (a required field is likely missing or invalid)".
        # Reported live on Meshy v5 (Multi), whose 'Texture Prompt' is required; 217
        # models across the catalogues are affected, most of them a required
        # 'Negative Prompt' on Kling/FLUX/Cosmos variants.
        #
        # There can only be one. Keep the FIRST — forms put the real prompt first and
        # the scan records DOM order — and demote the rest so the secondary pass fills
        # them from their own label/tooltip. A demoted box that ISN'T required still
        # ends up blank, exactly as before, so this only ever adds text where the site
        # demands text.
        keep = mains[0]
        out = []
        for f in text_fields:
            if isinstance(f, dict) and f.get('is_main_prompt') and f is not keep:
                f = {**f, 'is_main_prompt': False, '_demoted_from_main_prompt': True}
            out.append(f)
        extras = [m.get('label') for m in mains[1:]]
        print(f"  [prompt] {model_name}: '{keep.get('label')}' is the main prompt; "
              f"also flagged {extras} — those will be filled as normal fields "
              f"(a required one left blank is why Create stays disabled)")
        return out

    if mains:
        return text_fields

    def looks_primary(f):
        blob = f"{f.get('label', '')} {f.get('placeholder', '')}".lower()
        return bool(re.search(r'\b(text|script|message|prompt|dialogue|narration|'
                              r'speech|content|sentence)\b', blob))

    pick = fields[0] if len(fields) == 1 else next((f for f in fields if looks_primary(f)), None)
    if pick is None:
        return text_fields
    out = []
    for f in text_fields:
        if f is pick:
            f = {**f, 'is_main_prompt': True, '_promoted_main_prompt': True}
            print(f"  [prompt] treating '{pick.get('label') or 'the only text box'}' as "
                  f"{model_name}'s main prompt (the site didn't mark it required, and "
                  f"blanking it is what the server rejects)")
        out.append(f)
    return out


async def _set_text_field_value(page, label, placeholder, value):
    """Locate ONE secondary text box by its scanned label/placeholder and set it
    to `value` ("" clears it). Returns True if a field was found and set. Matches
    on placeholder first (most specific), then on the field's label text."""
    try:
        found = await page.evaluate(with_slot_stop(r"""(cfg) => {
            const {label, placeholder} = cfg;
            const norm = s => (s||'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
            const nLabel = norm(label), nPh = norm(placeholder);
            const vis = el => el && VISIBLE(el) && !el.disabled && !el.readOnly;
            const els = [...document.querySelectorAll('textarea, input[type=text], input:not([type]), input[type=search], [contenteditable=""], [contenteditable=true], [role=textbox]')].filter(vis);
            const hayOf = f => {
                let s=(f.getAttribute('aria-label')||'')+' '+(f.getAttribute('placeholder')||'')+' '+(f.getAttribute('name')||'')+' '+(f.getAttribute('id')||'');
                const id=f.getAttribute('id'); if(id){try{const l=document.querySelector('label[for="'+CSS.escape(id)+'"]');if(l)s+=' '+(l.textContent||'');}catch(e){}}
                const w=f.closest('label'); if(w)s+=' '+(w.textContent||'');
                return norm(s);
            };
            document.querySelectorAll('[data-otoy-smart]').forEach(e=>e.removeAttribute('data-otoy-smart'));
            let match = null;
            // A PLACEHOLDER IS ONLY SPECIFIC IF IT IS UNIQUE, and this took it as specific
            // always. Auto caption has three required boxes — "Txt Font", "Left Align" and
            // "Top Align" — and every one of them says "Enter text here", so the FIRST of the
            // three swallowed whichever value was being written and the other two kept the
            // default. The request we actually sent carried txt_font="bottom": an alignment
            // word sitting in the font box, which the site then tried to download as a font
            // path. It failed every attempt of three runs on that.
            //
            // So the placeholder is used only when exactly one visible box carries it, and the
            // LABEL — which is per-field by construction — decides the rest.
            if (nPh) {
                const sharing = els.filter(f => norm(f.getAttribute('placeholder')||'') === nPh);
                if (sharing.length === 1) match = sharing[0];
            }
            if (!match && nLabel) for (const f of els) { if (hayOf(f).includes(nLabel)) { match = f; break; } }
            // AND THE SHARED PLACEHOLDER IS STILL BETTER THAN NOTHING, for a box whose label
            // this scan never captured: falling back to the first of them is exactly what the
            // old behaviour was, so nothing that worked before can stop working here.
            if (!match && nPh) for (const f of els) { if (norm(f.getAttribute('placeholder')||'') === nPh) { match = f; break; } }
            if (!match) return false;
            match.setAttribute('data-otoy-smart', '1');
            return {tag: match.tagName, value: String(match.value !== undefined ? match.value : (match.textContent || ''))};
        }"""), {"label": label or "", "placeholder": placeholder or ""})
        # THE TAG AND THE CURRENT VALUE COME BACK WITH THE MARK. Each was its own round trip to the
        # element this call had just found, on every secondary box of every attempt (B47).
        if not isinstance(found, dict):
            return False
        loc = page.locator('[data-otoy-smart="1"]').first

        # NEVER BLANK A BOX THAT ALREADY HOLDS ONE OF OUR OWN FILES.
        #
        # Guarded HERE, at the single point every write goes through, rather than in one
        # caller — this is a rule about the field, not about who is asking, and putting it at
        # the chokepoint means a future caller cannot reintroduce the bug by not knowing.
        #
        # What it cost: an earlier pass puts a real hosted asset in (LoRA weights, a rigged
        # mesh), then the authoritative last-word pass recalculates every secondary box from
        # scratch, decides it has nothing sensible for this one, and clears it. On the four
        # LTX LoRA models that blanked the working LoRA link, the site correctly greyed out
        # Create, and no job was ever submitted — while four sibling LoRA models that happen
        # not to show that box succeeded minutes apart on the identical file. On Meshy
        # (Rigging) it blanked our curated humanoid mesh and a fallback substituted a generic
        # shape, so the site said the mesh was not a valid humanoid. It was right.
        #
        # Only blanking is refused. Overwriting one of our assets with a DIFFERENT real value
        # is still allowed — that is a pass that has something better to say, not one that has
        # nothing to say.
        if value == "":
            _current = str(found.get("value") or "").strip()
            if _current and is_one_of_our_assets(_current):
                print(f"    keeping '{label or placeholder}' — already holds one of our own "
                      f"files ({_current[:52]}…); not blanking it")
                await page.evaluate("""() => document.querySelectorAll('[data-otoy-smart]')"""
                                    """.forEach(e=>e.removeAttribute('data-otoy-smart'))""")
                return False

        tag = str(found.get("tag") or "").upper()
        if tag in ("TEXTAREA", "INPUT"):
            await loc.fill(value)
        else:
            await loc.evaluate("(el, v) => { el.textContent = v; el.dispatchEvent(new Event('input', {bubbles:true})); }", value)
        await page.evaluate("""() => document.querySelectorAll('[data-otoy-smart]').forEach(e=>e.removeAttribute('data-otoy-smart'))""")
        return True
    except Exception:
        try:
            await page.evaluate("""() => document.querySelectorAll('[data-otoy-smart]').forEach(e=>e.removeAttribute('data-otoy-smart'))""")
        except Exception:
            pass
        return False


async def _dom_main_prompt_identity(page):
    """Which box the SITE ITSELF presents as the main prompt, read from the live page.

    The user's rule, and it holds across the catalogue: the main prompt is the only
    text box with **Clear** and **Sample** above it. That beats every heuristic we had
    been using, because it is the site telling us directly rather than us inferring
    from a scanned label — and the scanned labels are actively misleading here. Meshy
    v5 (Multi) records TWO boxes both flagged as the main prompt ('Enhance' and
    'Texture Prompt'), and the box the site calls PROMPT is scanned as 'Enhance'
    because of the Enhance control inside it.

    Returns {placeholder, ariaLabel, id} for that box, or None if the page doesn't show
    the pattern (in which case callers fall back to the scanned flags).

    The matching ancestor must contain exactly ONE text box: climbing far enough to
    find the words "Clear" and "Sample" will eventually reach a container holding the
    whole form, and that would name the wrong box.
    """
    try:
        return await page.evaluate(with_slot_stop(r"""() => {
            const norm = s => (s||'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim()
            const SEL = 'textarea, input[type=text], input:not([type]), [contenteditable=""], [contenteditable=true], [role=textbox]'
            const vis = el => el && VISIBLE(el) && !el.disabled && !el.readOnly
            const boxes = [...document.querySelectorAll(SEL)].filter(vis)
            for (const b of boxes) {
                let node = b.parentElement
                for (let i = 0; i < 5 && node; i++, node = node.parentElement) {
                    const txt = norm(node.innerText || '')
                    if (!(txt.includes('clear') && txt.includes('sample'))) continue
                    // Must scope to THIS box, not the whole form.
                    if ([...node.querySelectorAll(SEL)].filter(vis).length !== 1) break
                    return { placeholder: b.getAttribute('placeholder') || '',
                             ariaLabel: b.getAttribute('aria-label') || '',
                             id: b.getAttribute('id') || '',
                             tag: b.tagName }
                }
            }
            return null
        }"""))
    except Exception:
        return None


async def _apply_smart_text_values(page):
    """AUTHORITATIVE secondary-text pass — run right before Create on EVERY attempt.

    For each of the running model's SCANNED non-prompt text fields, set it to the
    value we should submit: the LEARNED value first (accepted on a prior run —
    including a learned blank), else a tooltip/label-derived human value, else
    blank. This OVERRIDES whatever the blind fillers typed, so a box like HeyGen's
    "Style Id" is correct from the first attempt instead of stuffed with a random
    sentence — and it's driven entirely by scanned data, so every new model is
    covered automatically. Records the value chosen per field in
    _LAST_SUBMITTED_TEXT_VALUES so record_success can LEARN it."""
    # WHICH box is the main prompt is decided by the PAGE (the one with Clear +
    # Sample), not by the scan's is_main_prompt flag. The flag is wrong in both
    # directions: Kling Video v1 - TTS's only box is flagged false (so this pass
    # blanked the text and the server rejected the submit), while Meshy v5 (Multi)
    # flags TWO boxes true (so its required 'Texture Prompt' was skipped and Create
    # never enabled). 217 model entries had a required box skipped that way.
    ident = await _dom_main_prompt_identity(page)
    all_fields = [f for f in (RUN.text_fields or []) if isinstance(f, dict)]
    if ident:
        main_ph = _norm_label(ident.get('placeholder') or '')
        main_aria = _norm_label(ident.get('ariaLabel') or '')

        def _is_the_main_prompt(f):
            ph = _norm_label(f.get('placeholder') or '')
            lab = _norm_label(f.get('label') or '')
            if main_ph and ph and ph == main_ph:
                return True
            if main_aria and lab and lab == main_aria:
                return True
            return False

        fields = [f for f in all_fields if not _is_the_main_prompt(f)]
    else:
        # No Clear/Sample pattern on this page — fall back to the scanned flags.
        fields = [f for f in all_fields if not f.get('is_main_prompt')]
    if not fields:
        return
    tips = {}
    for tp in (RUN.help_tooltips or []):
        if isinstance(tp, dict) and tp.get('label'):
            # FIRST wins, not last. Several models have the same label more than once —
            # Veed - Subtitles has THREE 'Font' fields, one per text tier, each with its own
            # description. Assigning meant the last one's description was used to choose a
            # value for all three, including the first field the filler actually reaches.
            # The scanner also attributes one tooltip to several consecutive labels, so the
            # first is the one that genuinely belongs to the first field in DOM order.
            tips.setdefault(_norm_label(tp['label']), tp.get('help', '') or '')
    learned = _LEARNED_TEXT_VALUES.get(RUN.model_name) or \
        _LEARNED_TEXT_VALUES.get(RUN.platform_name) or {}
    for f in fields:
        label = f.get('label', '') or ''
        placeholder = f.get('placeholder', '') or ''
        required = bool(f.get('required'))
        key = _norm_label(label)
        # Language/locale fields: the site pre-fills these with the correct source/
        # target ISO codes for dub/translate models. NEVER overwrite them — doing so
        # clobbered e.g. target "es" back to "en" AND, on a successful submit, LEARNED
        # the wrong "en" and replayed it every future run. Genuinely-required empty
        # language fields are handled correctly by the schema-default path
        # (_fill_required_from_schema_defaults). Mirrors fill_secondary_textareas.
        if re.search(r'\blang(uage)?\b|locale|iso[\s-]?639|country code', f"{label} {placeholder}".lower()):
            continue
        # A NAME OR AN ID IS NOT A PLACE FOR PROSE, and this pass was putting a sentence in
        # both. _fill_reference_names assigns 'ref1', 'ref2' — short, unique, exactly what
        # the site asks for — seven hundred lines before this one runs, and this then
        # overwrote them: "The image reference name is too long. Please shorten it to 30
        # characters or less" (Pixverse c1) and "The reference ID you entered is too long.
        # Please ensure it is 48 characters or less" (Lightx Relight), on 2026-08-26, three
        # attempts each. The character cap further down is a backstop, not the design: a
        # name field wants a name.
        if re.search(r'\bref(erence)?\s*(name|id)\b|\bidentifier\b',
                     f"{label} {placeholder}".lower()):
            print(f"  smart-fill: leaving {label!r} alone — a reference name/id is assigned "
                  f"as a short unique token elsewhere, and prose here is what the site "
                  f"rejects as too long")
            continue
        # A REPEATING ROW BORROWS ITS FIELD'S NAME. The site renders an array field as
        # numbered rows, so the box's own label is "Item #1" — which says nothing about what
        # belongs in it, and this filler correctly declined to guess and left it blank. Two
        # models failed every attempt of every run on exactly that, with the answer
        # published under the field's real name the whole time:
        #
        #   Smart Resize               target_sizes  example ['1024x1024', …]
        #   Bria - Eraser (Keypoints)  keypoints     example ["{'x': 765, 'y': 344, …}"]
        #
        # The real name is the heading above the row. Only the NAME is borrowed; the box is
        # still found and written by its own label, so nothing else about the fill changes.
        _name_for_lookup, _key_for_lookup = label, key
        if _ITEM_ROW_RE.match(label):
            _owner = await the_field_an_item_row_belongs_to(page, label)
            if _owner:
                _name_for_lookup, _key_for_lookup = _owner, _norm_label(_owner)
                print(f"  smart-fill: {label!r} is a row of {_owner!r} — filling it as that")
        # A BOX THAT MUST NAME SOMETHING ALREADY ON THE ACCOUNT STAYS EMPTY. BEFORE the
        # learned value, because a wrong value that once slipped through is exactly what gets
        # learned and replayed forever.
        #
        # THIS IS THE WRITER THAT WAS MISSING. `style_id` has been guarded for weeks — the
        # randomize sweep will not write to it, and a later pass clears it — and the four
        # Recraft v4 style models still failed four runs a day on "The style identifier you
        # provided is not valid". A census taken during the style step found the box EMPTY,
        # which made no sense at all until the order was checked: THIS pass is authoritative,
        # runs last, right before Create, and overrides everything. It had a guard for a
        # reference name and a reference id and none for this, so it derived something from
        # the label and typed it in after every other pass had correctly left the box alone.
        #
        # The owner settled it twice, and was right both times — "to get these to work you
        # just need to avoid filling in the Style ID field", then four successful generations
        # by hand with the box empty. The rule already existed and already answered True for
        # these models; nothing here had ever asked it.
        if _field_must_name_something_that_exists(RUN.platform_name or RUN.model_name, label):
            target = ""
            print(f"  smart-fill: leaving {label!r} EMPTY — it must name something already "
                  f"saved on the account, and there is no value we could invent that is real")
        elif key in learned:                     # a value we already know works (maybe "")
            target = learned[key]
        elif _key_for_lookup in learned:
            target = learned[_key_for_lookup]
        else:
            # THE SITE PUBLISHES THE ANSWER FOR SOME OF THESE, and we were inventing prose
            # instead. Measured over the run of 2026-08-25:
            #   Sync Lipsync v2 and v3 — sync_mode carries enum ['cut_off','loop','bounce',
            #     'silence','remap'] in the schema, but the control is a TEXT box, so the
            #     enum filler (which drives dropdowns) skipped it and this filler wrote a
            #     sentence. "The sync mode you entered isn't valid" — twice.
            #   SDXL & SD (Inpaint) — model_name's own example is
            #     'diffusers/stable-diffusion-xl-1.0-inpainting-0.1', which is exactly the
            #     identifier the refusal then asked for.
            #   Smart Resize — target_sizes' example is ['1024x1024', …] and its description
            #     spells the format out; we typed prose and were told to use 'WIDTHxHEIGHT'.
            # A published enum or example is the site describing its own field. It is used
            # before any wording heuristic, and the heuristic still owns everything else.
            # A TARGET SIZE IS ABOUT THIS IMAGE, not about the field in general. Asked
            # BEFORE the published example, because the example is a fixed 1024x1024 and
            # Smart Resize refuses any target its upload cannot cover — see
            # a_target_size_the_source_can_cover. Only for a field whose own name says it is
            # a target size; every other size field is unaffected.
            target = None
            if re.search(r'target.*\bsizes?\b|\bsizes?\b.*target',
                         f"{_name_for_lookup} {label}".lower()):
                target = await a_target_size_the_source_can_cover(page)
                if target:
                    print(f"  smart-fill: {_name_for_lookup!r} sized to {target} — what the "
                          f"uploaded image can cover without upscaling")
                    # TYPED, NOT SET — see type_into_the_box_under_the_label. This is the
                    # one field shown to need it, so the ordinary setter still owns the
                    # rest, and a failure here falls through to that setter unchanged.
                    if await type_into_the_box_under_the_label(page, label, target):
                        _LAST_SUBMITTED_TEXT_VALUES.setdefault(
                            RUN.model_name, {})[key] = target
                        print(f"  smart-fill [typed]: '{label}' → {target!r}")
                        continue
            if target is None:
                target = _schema_published_value(_name_for_lookup, _key_for_lookup)
            if target is None:
                # THE PLACEHOLDER, READ NOW, WHEN THE SCAN DID NOT HAVE ONE.
                #
                # A placeholder is the site showing an example of exactly what it wants, and
                # _smart_text_value already refuses to write prose into a box whose text
                # mentions .safetensors or a link. Measured directly: with the placeholder it
                # returns blank, without it, a prompt sentence.
                #
                # These fields come from RUN.text_fields — a scan taken earlier — and a LoRA
                # row does not exist until its group is opened, so the scan recorded "Path"
                # with no placeholder at all. Ten LoRA models were failing on it, each with a
                # different wording of the same complaint, and the census showed the box
                # holding "Apply a teal-and-orange cinema color grade…".
                #
                # Only when the scan has nothing, so a scanned placeholder still wins and the
                # page is asked once per otherwise-blind field.
                _ph = placeholder
                if not _ph:
                    _ph = await _placeholder_on_the_page_for(page, label)
                    if _ph:
                        print(f"  smart-fill: read {label!r}'s placeholder off the page "
                              f"({_ph[:44]!r}) — the scan predates this control")
                target = _smart_text_value(_name_for_lookup,
                                           tips.get(_key_for_lookup, '') or tips.get(key, ''),
                                           _ph, required)
        val = "" if target is None else str(target)
        val = _pad_if_spoken_aloud(label, placeholder, val)
        if await _set_text_field_value(page, label, placeholder, val):
            _LAST_SUBMITTED_TEXT_VALUES.setdefault(RUN.model_name, {})[key] = val
            _src = 'learned' if key in learned else ('tooltip' if tips.get(key) else 'label')
            print(f"  smart-fill [{_src}]: '{label}' → {'(blank)' if val == '' else repr(val[:40])}")


def _pad_if_spoken_aloud(label, placeholder, val):
    """Lengthen a value that is going to be READ ALOUD, before it is ever submitted.

    Talking-head models make a video as long as the frames asked for, and the audio comes
    from speaking this field. A 40-character motion instruction is about three seconds of
    speech, and a job wanting five seconds of video is refused outright — "The audio is too
    short. Please provide audio that is at least 5.32 seconds long."

    The self-healing layer can recover from that after the fact, but it costs a whole failed
    generation to learn something knowable in advance, which is not a good trade when a run
    takes eight minutes per model. So the length is right the first time.

    Leaves everything else alone: only fields the page presents as the spoken script, only
    on models whose schema says they generate speech, and only when what we have is too
    short.
    """
    if not val or len(val) >= _SPOKEN_MIN_CHARS:
        return val
    hay = f"{label} {placeholder}".lower()
    if not re.search(r'text input|spoken|speech|script|dialogue|narration|say this|'
                     r'what to say|voice ?over', hay):
        return val
    if not _model_speaks_its_text():
        return val
    out = val.rstrip()
    if out and out[-1] not in '.!?':
        out += '.'
    i = 0
    while len(out) < _SPOKEN_MIN_CHARS:
        out += ' ' + _SPOKEN_FILLER[i % len(_SPOKEN_FILLER)].strip()
        i += 1
    print(f"  spoken-text length: '{label}' padded to {len(out)} chars so the audio outlasts "
          f"the video (this model speaks its text)")
    return out


async def _verify_spoken_text_before_create(page):
    """Immediately before Create, check the spoken line is still LONG — and refill it if not.

    THE bug behind every AI Avatar failure, and it hid because the logs only ever proved we had
    TYPED the text. A screenshot of the live form at submit time showed the box holding
    "What would you like to do this afternoon?" — about forty characters — while our own records
    said 519 characters of speech had gone in. The site puts its own short default back into that
    field after we fill it, so everything we did upstream was being quietly undone.

    Writing a value is not the same as a value being there when Create is pressed. This checks at
    the last possible moment, refills if the field has been reset, and re-reads to confirm. If it
    still will not hold, it says so plainly rather than submitting something we know is wrong.

    Only touches models whose schema says they turn text into speech, and only the box the page
    presents as the spoken script — never the main prompt.
    """
    if not _model_speaks_its_text():
        return
    try:
        state = await page.evaluate(with_slot_stop(r"""(minChars) => {
            const SEL = 'textarea, input[type=text], input:not([type]), [role=textbox]'
            const vis = el => el && VISIBLE(el) && !el.disabled && !el.readOnly
            const SPOKEN = /(text input|spoken|speech|script|dialogue|narration|say this|what to say|voice ?over)/
            const near = el => {
                let t = ' ' + (el.getAttribute('aria-label') || '')
                      + ' ' + (el.getAttribute('placeholder') || '')
                      + ' ' + (el.getAttribute('name') || '') + ' ' + (el.getAttribute('id') || '')
                const id = el.getAttribute('id')
                if (id) { try { const l = document.querySelector('label[for="' + CSS.escape(id) + '"]')
                                if (l) t += ' ' + (l.textContent || '') } catch (e) {} }
                const w = el.closest('label'); if (w) t += ' ' + (w.textContent || '')
                let p = el.parentElement
                for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
                    if ([...p.querySelectorAll(SEL)].filter(vis).length !== 1) break
                    t += ' ' + (p.textContent || '')
                }
                return t.toLowerCase()
            }
            const mainish = el => {
                let p = el.parentElement
                for (let i = 0; i < 5 && p; i++, p = p.parentElement) {
                    if ([...p.querySelectorAll(SEL)].filter(vis).length !== 1) return false
                    const t = (p.innerText || '').toLowerCase()
                    if (t.includes('clear') && t.includes('sample')) return true
                }
                return false
            }
            document.querySelectorAll('[data-otoy-spoken]').forEach(e => e.removeAttribute('data-otoy-spoken'))
            for (const el of [...document.querySelectorAll(SEL)].filter(vis)) {
                if (mainish(el)) continue
                if (!SPOKEN.test(near(el))) continue
                el.setAttribute('data-otoy-spoken', '1')
                return {len: (el.value || '').length,
                        label: (el.getAttribute('aria-label') || 'the spoken text').slice(0, 40),
                        preview: (el.value || '').slice(0, 45)}
            }
            return null
        }"""), _SPOKEN_MIN_CHARS)
        # BACKSTOP that cannot miss, and it is here because the matcher above DID miss.
        #
        # The user photographed the live form at submit time with "I really enjoy listening to
        # music while I work." in the Text Input — 46 characters. The check above had already run
        # and found nothing to fix, so the box it looks for is not the box that got written.
        #
        # This needs no matcher at all: that string is one of OUR OWN canned phrases. Nothing on
        # the site would ever produce it. So any visible field holding one of them verbatim is a
        # field one of our fillers wrote a short line into, whatever route did it and whatever the
        # label says. Refill those directly. Exact whole-value comparison against our own list, so
        # it cannot touch the site's defaults, a voice name, or the main prompt.
        long_text = ''
        _i = 0
        while len(long_text) < _SPOKEN_MIN_CHARS:
            long_text += _SPOKEN_FILLER[_i % len(_SPOKEN_FILLER)]
            _i += 1
        long_text = long_text.strip()
        marked = await page.evaluate(with_slot_stop(r"""(phrases) => {
            const SEL = 'textarea, input[type=text], input:not([type]), [role=textbox]'
            const vis = el => el && VISIBLE(el) && !el.disabled && !el.readOnly
            const want = new Set(phrases.map(p => p.trim()))
            let n = 0
            document.querySelectorAll('[data-otoy-shortspeech]').forEach(
                e => e.removeAttribute('data-otoy-shortspeech'))
            for (const el of [...document.querySelectorAll(SEL)].filter(vis)) {
                if (want.has((el.value || '').trim())) {
                    el.setAttribute('data-otoy-shortspeech', String(n++))
                }
            }
            return n
        }"""), list(_SPEECH_PHRASES) + list(_SINGABLE_PHRASES))
        for _n in range(marked):
            try:
                short_loc = page.locator(f'[data-otoy-shortspeech="{_n}"]').first
                was = (await short_loc.input_value() or '')[:40]
                await short_loc.fill(long_text)
                await page.wait_for_timeout(120)
                now = len(await short_loc.input_value() or '')
                print(f"  spoken text: a field still held our own short phrase {was!r} at Create "
                      f"time — refilled to {now} chars")
            except Exception:
                pass
        if marked:
            await page.evaluate("""() => document.querySelectorAll('[data-otoy-shortspeech]')"""
                                """.forEach(e => e.removeAttribute('data-otoy-shortspeech'))""")

        if not state:
            return
        if state["len"] >= _SPOKEN_MIN_CHARS:
            return                                # survived — nothing to do
        text = ''
        i = 0
        while len(text) < _SPOKEN_MIN_CHARS:
            text += _SPOKEN_FILLER[i % len(_SPOKEN_FILLER)]
            i += 1
        loc = page.locator('[data-otoy-spoken="1"]').first
        await loc.fill(text.strip())
        await page.wait_for_timeout(150)          # give the site a chance to fight back
        landed = len(await loc.input_value() or '')
        await page.evaluate("""() => document.querySelectorAll('[data-otoy-spoken]')"""
                            """.forEach(e => e.removeAttribute('data-otoy-spoken'))""")
        if landed >= min(_SPOKEN_MIN_CHARS, 400):
            print(f"  spoken text had been reset to {state['len']} chars "
                  f"({state['preview']!r}) — refilled to {landed} just before Create")
        else:
            print(f"  ⚠️  the spoken line will not stay filled: {state['len']} chars before, "
                  f"{landed} after refilling. The site is overwriting it, so this generation "
                  f"will fail for short audio.")
    except Exception as _e:
        print(f"  could not re-check the spoken text: {str(_e)[:100]}")


# ---------------------------------------------------------------------------------------------
# EMPTYING THE SECONDARY TEXT BOXES — a JavaScript program, not Python.
#
# Everything except the main prompt, cleared before a retry so nothing from the last attempt is
# left in a field the site will read. One pass: these forms re-render as fields change, so a
# box located in one round trip can be detached by the next.
# ---------------------------------------------------------------------------------------------
_CLEAR_SECONDARY_TEXT_JS = r"""(cfg) => {
            const {textTitles, reqTitles, allTitles, haveSchema} = cfg;
            const norm = s => (s||'').toString().toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
            const nText = textTitles.map(norm).filter(s => s.length >= 2);
            const nReq  = reqTitles.map(norm).filter(s => s.length >= 2);
            const nAll  = allTitles.map(norm).filter(s => s.length >= 2);
            const matchesAny = (hay, list) => list.some(t => hay.includes(t) || (t.length >= 4 && t.includes(hay) && hay.length >= 4));
            const vis = el => el && VISIBLE(el) && !el.disabled && !el.readOnly;
            // EVERY editable text shape, not just <textarea>/<input> — some fields
            // render as contenteditable divs or role=textbox widgets.
            const tas = Array.from(document.querySelectorAll('textarea')).filter(vis);
            const inputs = Array.from(document.querySelectorAll(
                'input[type=text],input:not([type]),input[type=search]'
            )).filter(vis);
            const editables = Array.from(document.querySelectorAll(
                '[contenteditable=""],[contenteditable=true],[role=textbox]'
            )).filter(vis).filter(el => el.tagName !== 'TEXTAREA' && el.tagName !== 'INPUT');
            // The main prompt = the biggest textarea, or one explicitly named "prompt".
            let mainPrompt = tas.find(t => /prompt/i.test((t.getAttribute('placeholder')||'')+' '+(t.getAttribute('aria-label')||'')));
            if (!mainPrompt) mainPrompt = tas.slice().sort((a,b)=>(b.clientHeight*b.clientWidth)-(a.clientHeight*a.clientWidth))[0] || null;
            // REQUIRED detection, kept TIGHT so a *neighbouring* required field
            // can't make us skip this one (the old 4-ancestor / 400-char sweep
            // did exactly that, which is why only 1 field got cleared):
            //   1) the field's own required / aria-required attribute, or
            //   2) an asterisk / "required" in the LABEL bound to THIS field
            //      (label[for], aria-labelledby, or a wrapping <label>), or
            //   3) an asterisk / "required" in its immediate wrapper only,
            //      capped to a short text budget so siblings don't bleed in.
            const isRequired = (f) => {
                if (f.required || f.getAttribute('aria-required') === 'true') return true;
                let lbl = '';
                const id = f.getAttribute('id');
                if (id) { try { const l = document.querySelector('label[for="'+CSS.escape(id)+'"]'); if (l) lbl += ' ' + (l.textContent||''); } catch(e){} }
                const alb = f.getAttribute('aria-labelledby');
                if (alb) alb.split(/\s+/).forEach(x => { const el = document.getElementById(x); if (el) lbl += ' ' + (el.textContent||''); });
                const wrap = f.closest('label'); if (wrap) lbl += ' ' + (wrap.textContent||'');
                const own = f.parentElement && (f.parentElement.textContent||'');
                if (own && own.length < 90) lbl += ' ' + own;   // immediate wrapper only, short
                return /\*|\brequired\b/i.test(lbl);
            };
            const labelOf = (f) => (
                f.getAttribute('aria-label') || f.getAttribute('placeholder') ||
                f.getAttribute('name') || f.getAttribute('id') ||
                (f.closest('label') && f.closest('label').textContent) || 'text field'
            ).toString().trim().replace(/\s+/g,' ').slice(0,40);
            // All the label text bound to a field — used to match it to a schema
            // title (whose text IS the on-page label the site renders).
            const hayOf = (f) => {
                let s = (f.getAttribute('aria-label')||'')+' '+(f.getAttribute('placeholder')||'')+' '+(f.getAttribute('name')||'')+' '+(f.getAttribute('id')||'');
                const id = f.getAttribute('id');
                if (id) { try { const l = document.querySelector('label[for="'+CSS.escape(id)+'"]'); if (l) s += ' ' + (l.textContent||''); } catch(e){} }
                const alb = f.getAttribute('aria-labelledby');
                if (alb) alb.split(/\s+/).forEach(x => { const el = document.getElementById(x); if (el) s += ' ' + (el.textContent||''); });
                const wrap = f.closest('label'); if (wrap) s += ' ' + (wrap.textContent||'');
                return norm(s);
            };
            const hasVal = (f) => ((f.tagName === 'DIV' || f.isContentEditable) ? (f.textContent||'') : (f.value||'')).trim();
            const fields = [...tas, ...inputs, ...editables];
            const out = [];
            let idx = 0;
            for (const f of fields) {
                f.removeAttribute('data-otoy-clear');
                if (f === mainPrompt) continue;
                const key = ((f.getAttribute('aria-label')||'')+' '+(f.getAttribute('placeholder')||'')+' '+(f.getAttribute('name')||'')).toLowerCase();
                if (/seed|search|url|prompt/.test(key)) continue;   // never these
                // NOR A MODEL-WEIGHTS BOX. This pass exists to throw away values WE guessed
                // — random prose in a slug field — and a LoRA adapter is the opposite of a
                // guess: it is the thing the run is there to exercise. Blanking it on the
                // final attempt would turn a LoRA model's last try into a test of no LoRA
                // at all. The box is optional and unmarked, so nothing else here spares it,
                // and the "url" word above does not appear anywhere in its own text.
                //
                // Worth saying plainly: this line only matters because the script above it
                // was fixed in the same change. It had been throwing on its first use of
                // VISIBLE( since it was written, so this pass had never cleared anything.
                if (HOLDS_WEIGHTS(f)) continue;
                if (!hasVal(f)) continue;                            // already empty

                // SIMPLE + UNIVERSAL (what the user asked for all along): clear
                // EVERY text field except the main prompt and REQUIRED ones. The
                // API is used ONLY to know which fields are truly required (the
                // part DOM guessing got wrong); it is NOT used to gate "is this a
                // text field" — being an editable text box on the page is enough.
                // (My earlier version only cleared a field if it positively
                // matched the API's free-text list, which let HeyGen's "Style Id"
                // slip through and never get emptied — that gate is gone.)
                const hay = hayOf(f);
                const required = (haveSchema && matchesAny(hay, nReq)) || isRequired(f);
                if (required) continue;
                f.setAttribute('data-otoy-clear', String(++idx));
                out.push(labelOf(f));
            }
            return out;
        }"""


async def _clear_secondary_text_fields(page, subj=None):
    """FINAL-ATTEMPT FALLBACK (user directive): blank out EVERY non-required text
    field except the main prompt, then resubmit empty — a value we filled into
    one of them (e.g. random prose stuffed into HeyGen's "Style Id" slug field)
    is often exactly what the server keeps rejecting, and these fields usually
    work fine left empty. Applies to ANY text field regardless of its name; the
    `subj` argument is ignored (kept for signature compatibility).

    NEVER touches: the main prompt, REQUIRED fields (blanking one would just
    disable Create), or seed/search/URL fields. Clears with Playwright's real
    fill('') — focus + select-all + set via genuine events — so even stubborn
    React-controlled inputs actually end up empty at submit (the JS value-setter
    trick alone didn't reliably stick). Returns how many it cleared."""
    try:
        # ── API-AUTHORITATIVE field typing (user directive: "use the api access
        #    to know which fields are text input fields") ──────────────────────
        # The site's /api/models inputSchema says, per field, its exact type and
        # whether it's required — no DOM guessing needed. A FREE-TEXT field is
        # type "string" with NO `enum` (an enum is a dropdown, not a text box);
        # required fields are listed in the schema's top-level `required` array.
        # We hand the resulting label lists to the DOM step, which only has to
        # LOCATE and blank them. When the schema isn't loaded we fall back to the
        # DOM heuristic below.
        _text_titles, _req_titles, _all_titles = [], [], []
        try:
            _schema = None
            if have_schemas():
                _schema = schema_for(RUN.platform_name) or schema_for(RUN.model_name)
            if isinstance(_schema, dict):
                _props = _schema.get("properties") or {}
                _req = set(str(r).lower() for r in (_schema.get("required") or []))
                for _key, _spec in _props.items():
                    if not isinstance(_spec, dict):
                        continue
                    _title = str(_spec.get("title") or _key)
                    _all_titles.append(_title)
                    _kl, _tl = str(_key).lower(), _title.lower()
                    if str(_key).lower() in _req:
                        _req_titles.append(_title)
                        continue
                    # A FREE-TEXT box is anything that isn't a dropdown (enum),
                    # a number, a checkbox, or a list/object. Crucially it may
                    # have NO declared type at all — HeyGen's "style_id" comes
                    # through as type:None, and it IS a text field. Requiring
                    # type=="string" (my earlier bug) wrongly excluded it, so it
                    # never got cleared and kept failing.
                    if the_enum_a_field_publishes(_spec):
                        continue                                   # dropdown, not free text
                    if _spec.get("type") in ("number", "integer", "boolean", "array", "object"):
                        continue                                   # not a text box
                    if _spec.get("format") in ("uri", "url"):
                        continue
                    if any(x in _kl or x in _tl for x in ("prompt", "seed", "search", "url", "file")):
                        continue                                   # never these
                    _text_titles.append(_title)
        except Exception:
            _text_titles, _req_titles, _all_titles = [], [], []
        _have_schema = bool(_all_titles)

        # Mark the fields to clear, in-DOM, applying all the exclusions.
        # `marked` is a list of {label} so we can PRINT exactly what we cleared
        # (trust + debuggability — no more guessing whether Style Id was caught).
        # SPLICED, like every other script in this file. It was not, and the marker
        # `VISIBLE(` inside it is not JavaScript — it is text this project replaces before
        # the script is sent. Unreplaced it reaches the browser as an undefined function, so
        # every call threw "ReferenceError: VISIBLE is not defined" on the first line that
        # used it, was swallowed by the `except Exception: return 0` around this whole
        # function, and reported "cleared 0 fields". This pass has therefore never run: not
        # on a final attempt, and not for the HeyGen Style Id box it was written for.
        #
        # Found by the marker check in test_a_lora_path_is_not_a_picture_box, which asks of
        # every marker in every module whether anything hands its script to with_slot_stop.
        # Nothing else could have found it, because a failure that returns 0 looks exactly
        # like a form with nothing to clear.
        _MARK_JS = with_slot_stop(_CLEAR_SECONDARY_TEXT_JS)
        _cfg = {"textTitles": _text_titles, "reqTitles": _req_titles,
                "allTitles": _all_titles, "haveSchema": _have_schema}
        # CLEAR REPEATEDLY until it stays empty. On HeyGen the STYLE picture
        # control writes the style name ("steampunk") into the Style Id text box
        # a beat AFTER we blank it — so a single clear gets silently overwritten
        # before Create, and the invalid style keeps getting submitted. Re-scan +
        # re-clear with a short settle between passes until a pass finds nothing
        # left (stable). This runs as the last step before Create.
        cleared_labels = []
        for _pass in range(6):
            marked = await page.evaluate(_MARK_JS, _cfg)
            if not marked:
                break
            for loc in await page.locator('[data-otoy-clear]').all():
                try:
                    # contenteditable divs don't support fill(); clear text directly.
                    tag = (await loc.evaluate("el => el.tagName")).upper()
                    if tag in ("TEXTAREA", "INPUT"):
                        await loc.fill('')        # real focus+select+clear → React state updates
                    else:
                        await loc.evaluate("el => { el.textContent=''; el.dispatchEvent(new Event('input',{bubbles:true})); }")
                except Exception:
                    pass
            for _m in marked:
                if _m not in cleared_labels:
                    cleared_labels.append(_m)
            try:
                await page.evaluate("""() => document.querySelectorAll('[data-otoy-clear]').forEach(e=>e.removeAttribute('data-otoy-clear'))""")
            except Exception:
                pass
            await page.wait_for_timeout(350)      # let any delayed re-fill land, then re-check
        cleared = len(cleared_labels)
        if cleared:
            print(f"  self-heal: cleared {cleared} non-required text field(s) → {', '.join(cleared_labels)}")
        return cleared
    except Exception:
        return 0


# Neutral, plainly-worded sentences to pad a spoken-text box with. Deliberately dull and
# unremarkable: this text gets read aloud by a voice model, so it must be safe, ordinary
# prose that no content filter will object to.
_SPOKEN_FILLER = (
    "Thank you for taking the time to listen to this short recording today. ",
    "The weather has been unusually calm all week, which has been rather pleasant. ",
    "There is something quietly satisfying about finishing a job properly. ",
    "We spent the afternoon walking along the river and talking about nothing much. ",
    "Every so often it helps to slow down and pay attention to the small things. ",
    "The library on the corner keeps its windows open through the whole summer. ",
)


async def _reduce_frames_to_fit_audio(page, need_seconds):
    """Shorten the video so the audio we DO have is long enough for it.

    The site's second cure: "or reduce the number of frames requested". Identifying the
    frames control is the whole difficulty — on AI Avatar it has no usable label (the scan
    only saw "Slider thumb 1"), so guessing by name is unreliable and grabbing the wrong
    slider would corrupt an unrelated setting.

    Instead it identifies itself arithmetically: the site derived "at least N seconds"
    from the frames asked for divided by the model's frame rate, so for the RIGHT slider
    `current value / N` lands on a sensible frame rate (8–60) and a near-whole number.
    133 frames / 5.32s = exactly 25. A guidance slider at 7.5 would give 1.4, and a step
    count of 30 would give 5.6 — neither passes, so neither gets touched.

    Sets it to its minimum: we can't measure how long the audio actually is, so the
    shortest video the control allows is the one value certain to fit.
    """
    try:
        # FIRST, the reliable route: the schema knows this field's range, and an on-page
        # slider can be matched to it by that range without needing a label.
        #
        # The arithmetic route below could not do it. It tests the slider's CURRENT value
        # against the required seconds, and by the time a heal runs the form has been
        # re-randomised, so the value no longer corresponds to the seconds in the message —
        # 137 frames against a 5.32s requirement gives 25.75, which fails the whole-number
        # frame-rate test. That is why the log twice said "no frame-count control could be
        # identified to reduce" on a form that plainly had one.
        for _key in (RUN.model_name, RUN.platform_name):
            for entry in (_SCHEMA_RANGES_BY_BOUNDS.get(_key) or []) if _key else []:
                if 'frame' not in (entry.get('title') or '').lower():
                    continue
                dmn, dmx = entry["declared"]
                floor = entry["min"] if entry["min"] is not None else dmn
                got = await page.evaluate(with_slot_stop(r"""(args) => {
                    const {dmn, dmx, floor} = args
                    const vis = el => el && VISIBLE(el)
                    const near = (a, b) => Math.abs(a - b) < 1e-6
                    for (const s of [...document.querySelectorAll('input[type=range]')].filter(vis)) {
                        if (!near(parseFloat(s.min), dmn) || !near(parseFloat(s.max), dmx)) continue
                        const from = parseFloat(s.value)
                        const setter = Object.getOwnPropertyDescriptor(
                            window.HTMLInputElement.prototype, 'value').set
                        setter.call(s, String(floor))
                        s.dispatchEvent(new Event('input', {bubbles: true}))
                        s.dispatchEvent(new Event('change', {bubbles: true}))
                        return {from, to: floor, kind: 'slider'}
                    }
                    // A Radix slider cannot be moved from in here: dispatched key events all
                    // land in one JavaScript turn, React collapses them into a single step,
                    // and the frame count springs back to ~135 — which is precisely what the
                    // live log showed. Mark it and let _set_radix_slider use real input.
                    for (const r of [...document.querySelectorAll('[role=slider]')].filter(vis)) {
                        if (!near(parseFloat(r.getAttribute('aria-valuemin')), dmn)
                            || !near(parseFloat(r.getAttribute('aria-valuemax')), dmx)) continue
                        document.querySelectorAll('[data-otoy-slider]').forEach(
                            e => e.removeAttribute('data-otoy-slider'))
                        r.setAttribute('data-otoy-slider', '1')
                        return {from: parseFloat(r.getAttribute('aria-valuenow')),
                                to: floor, kind: 'radix-slider', needsRealInput: true}
                    }
                    return false
                }"""), {"dmn": dmn, "dmx": dmx, "floor": floor})
                if got and got.get('needsRealInput'):
                    landed = await _set_radix_slider(page, floor)
                    if landed is None or abs(landed - floor) > 1.5:
                        print(f"  self-heal: '{entry['title']}' would not move to {floor} "
                              f"(it reads {landed}) — the control is refusing input")
                        return False
                    got['to'] = landed
                if got:
                    print(f"  self-heal: audio too short → '{entry['title']}' reduced from "
                          f"{got['from']} to {got['to']} [{got['kind']}] "
                          f"(matched by its {dmn}-{dmx} range, not by label), retrying")
                    return True

        did = await page.evaluate(with_slot_stop(r"""(needSeconds) => {
            const vis = el => el && VISIBLE(el)
            const plausibleFps = (value) => {
                if (!(value > 0)) return false
                const fps = value / needSeconds
                return fps >= 8 && fps <= 60 && Math.abs(fps - Math.round(fps)) < 0.12
            }
            // Native range sliders first.
            for (const s of [...document.querySelectorAll('input[type=range]')].filter(vis)) {
                const cur = parseFloat(s.value), mn = parseFloat(s.min)
                if (isNaN(cur) || isNaN(mn) || !plausibleFps(cur)) continue
                const setter = Object.getOwnPropertyDescriptor(
                    window.HTMLInputElement.prototype, 'value').set
                setter.call(s, String(mn))
                s.dispatchEvent(new Event('input', {bubbles: true}))
                s.dispatchEvent(new Event('change', {bubbles: true}))
                return {from: cur, to: mn, kind: 'slider'}
            }
            // Radix sliders are driven by arrow keys, same as elsewhere in this file.
            for (const r of [...document.querySelectorAll('[role=slider]')].filter(vis)) {
                const cur = parseFloat(r.getAttribute('aria-valuenow'))
                const mn = parseFloat(r.getAttribute('aria-valuemin'))
                if (isNaN(cur) || isNaN(mn) || !plausibleFps(cur)) continue
                // Marked, not driven here: a burst of dispatched arrow keys in one JavaScript
                // turn is collapsed by React into a single step — the bug that stopped the
                // frame count ever moving. _set_radix_slider drives it with real input.
                document.querySelectorAll('[data-otoy-slider]').forEach(
                    e => e.removeAttribute('data-otoy-slider'))
                r.setAttribute('data-otoy-slider', '1')
                return {from: cur, to: mn, kind: 'radix-slider', needsRealInput: true}
            }
            return false
        }"""), need_seconds)
        # The fallback marks the slider rather than driving it — dispatched key bursts do not
        # move a Radix slider (the bug that stopped the frame count ever changing).
        if did and did.get('needsRealInput'):
            landed = await _set_radix_slider(page, did['to'])
            if landed is None or abs(landed - did['to']) > 1.5:
                print(f"  self-heal: the frame slider would not move to {did['to']}")
                return False
            did['to'] = landed
        if did:
            print(f"  self-heal: audio too short → reduced the frame count from "
                  f"{did['from']} to {did['to']} [{did['kind']}] so it fits the audio, retrying")
            return True
        print(f"  self-heal: audio needs to be {need_seconds}s but no frame-count "
              f"control could be identified to reduce")
    except Exception as _e:
        print(f"  self-heal: could not reduce the frame count ({_e})")
    return False


# ── SMART TEXT (moved verbatim from oa_form_prefill, E7) ────────────────────
def _looks_like_an_invitation(ph):
    """Is this placeholder asking us to WRITE something, rather than showing a valid value?

    The distinction the rule above depends on. 'Describe the scene you want' is an
    invitation; '20%' is an answer. Anything phrased as an instruction, or long enough to be
    a sentence, is an invitation — and when in doubt this returns True, which falls through
    to the existing behaviour rather than typing a placeholder somewhere it does not belong."""
    p = (ph or '').strip().lower()
    if not p:
        return True
    if len(p) > 24 or p.count(' ') >= 3:
        return True
    return bool(re.search('describe|enter|type|write|e.g|example|your|what|how|prompt|optional|separated|comma', p))


def _decode_jsonish(value):
    """A schema example that is JSON-in-a-string, decoded. Anything else, unchanged.

    THE SITE WRITES THESE AS PYTHON, not as JSON — "{'x': 765, 'y': 344}" with single
    quotes, which is what `print(dict)` produces and what no JSON parser accepts. Bria -
    Eraser (Keypoints) failed three attempts a run on "Please ensure they are in a valid
    JSON format" while its own schema carried the answer in that form.

    DECODED BY PARSING, never by swapping quote characters: an apostrophe inside a value
    ("it's") turns a search-and-replace into corrupt output that looks plausible."""
    if not isinstance(value, str) or value.strip()[:1] not in "{[":
        return value
    try:
        return json.loads(value)
    except ValueError:
        pass
    try:
        import ast as _ast
        return _ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return value


_ITEM_ROW_OWNER_JS = r"""(want) => {
    VIS_DECL
    const ITEM = /^\s*item\s*#?\s*\d+\s*$/i;
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const target = norm(want);
    const labs = Array.from(document.querySelectorAll(
        '.generation-field-label,h1,h2,h3,h4,label')).filter(vis);
    const boxes = Array.from(document.querySelectorAll(
        'textarea,input[type=text],input[type=url],input[type=number],input:not([type])'))
        .filter(vis);
    for (const el of boxes) {
        // every label above this box, nearest last
        const mine = [];
        for (const L of labs) {
            if (!(L.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
            if (L.contains(el)) continue;
            const t = (L.textContent || '').trim();
            if (t && t.length < 60) mine.push(t);
        }
        if (!mine.length || norm(mine[mine.length - 1]) !== target) continue;
        // ONLY A ROW HAS AN OWNER. Asked about an ordinary field this would walk up
        // and hand back whatever heading happened to precede it, which is a
        // confident answer to a question that was never asked.
        if (!ITEM.test(mine[mine.length - 1])) return '';
        // The walk back past the row headings to the field's own name is the shared rule —
        // the in-page filler needs the same answer, and two copies of it drifted apart the
        // moment one of them was fixed. See FIELD_NAME in oa_slot_boundary.
        return FIELD_NAME(el);
    }
    return '';
}"""


_ITEM_ROW_RE = re.compile(r'^\s*item\s*#?\s*\d+\s*$', re.I)


async def the_field_an_item_row_belongs_to(page, item_label):
    """For a box labelled "Item #1", the name of the field that row belongs to. '' if none.

    A REPEATING GROUP'S ROW IS NOT A FIELD NAME, and that is the whole of two failures.
    Smart Resize and Bria - Eraser (Keypoints) both publish an ARRAY field, and the site
    renders an array as a numbered row with an "Add" button. The run log says what that
    cost, identically for both:

        smart-fill [label]: 'Item #1' → (blank)

    Nothing can be inferred from "Item #1", so the filler correctly declined to guess and
    left the box empty — and the site then said "Please use the format 'WIDTHxHEIGHT'" and
    "Please ensure they are in a valid JSON format" about fields that had nothing in them.
    Both models publish exactly what those boxes want, under the field's real name, which is
    the heading sitting above the row.

    So: find the row, then keep walking up past any further "Item #N" headings until a real
    one is reached. Never raises; '' means the shape was not found and the caller should
    behave exactly as it did before."""
    try:
        return await page.evaluate(with_slot_stop(_ITEM_ROW_OWNER_JS), item_label)
    except Exception:
        return ''


_SOURCE_SIZE_JS = with_slot_stop(r"""() => {
    VIS_DECL
    // The site prints the uploaded image's dimensions under its thumbnail — "1024 × 1024".
    // That is the site's own measurement of the file it holds, which beats measuring the
    // file we think we sent.
    const texts = [];
    document.querySelectorAll('*').forEach(el => {
        if (!vis(el) || el.children.length) return;
        const t = (el.textContent || '').trim();
        if (/^\d{2,5}\s*[x×]\s*\d{2,5}$/i.test(t)) texts.push(t);
    });
    return texts;
}""")


_BOX_UNDER_LABEL_JS_CORE = r"""
    VIS_DECL
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const target = norm(want);
    const marks = Array.from(document.querySelectorAll(
        '.generation-field-label,h1,h2,h3,h4,label,button')).filter(vis);
    const boxes = Array.from(document.querySelectorAll(
        'textarea,input[type=text]')).filter(vis);
    let found = null;
    for (const el of boxes) {
        let mine = '';
        for (const m of marks) {
            if (!(m.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
            if (m.contains(el)) continue;
            const t = (m.textContent || '').trim();
            if (t && t.length < 60) mine = t;
        }
        if (norm(mine) === target) { found = el; break; }
    }
"""

_MARK_BOX_UNDER_LABEL_JS = "(want) => {" + _BOX_UNDER_LABEL_JS_CORE + r"""
    document.querySelectorAll('[data-otoy-typing]').forEach(
        e => e.removeAttribute('data-otoy-typing'));
    if (!found) return null;
    found.setAttribute('data-otoy-typing', '1');
    found.scrollIntoView({block: 'center'});

    // WHERE INSIDE THE BOX IS ACTUALLY THE BOX. The panel has a sticky bar along its
    // bottom holding Create, and a field low in the form sits UNDER it: the element at
    // the box's centre came back as "DIV.flex flex-shrink-0 gap-2…", not the textarea.
    // Every click therefore went to the footer and the keys went nowhere, while the run
    // reported the value as typed. click_create already asks this question of its own
    // button; a text box near the bottom of the form needs it just as much.
    //
    // Several points are tried rather than one, because which part of the box is clear
    // depends on how far the footer reaches. The first point the page agrees belongs to
    // this box is the one to click.
    const mine = (el) => el === found || found.contains(el);
    const clearSpot = () => {
        const r = found.getBoundingClientRect();
        const spots = [
            [r.width / 2, r.height / 2],  // the middle, when nothing is over it
            [r.width / 2, 8],             // the top edge, when a footer covers the rest
            [12, 8],                      // its top-left corner
            [r.width - 12, 8],
        ];
        for (const [dx, dy] of spots) {
            const at = document.elementFromPoint(r.left + dx, r.top + dy);
            if (at && mine(at)) return {dx: Math.round(dx), dy: Math.round(dy)};
        }
        return null;
    };

    // AND SCROLL IT OUT FROM UNDER THE FURNITURE IF IT IS BURIED. Centring the box in the
    // viewport is not enough on this form: the field sits inside a panel that scrolls on
    // its own, and the sticky Create bar along the panel's bottom covered the whole of it.
    // Nudging that panel and asking again is what a person does without noticing.
    let spot = clearSpot();
    if (!spot) {
        let box = found.parentElement;
        while (box && box.scrollHeight <= box.clientHeight) box = box.parentElement;
        // BOTH WAYS. A field buried under the bottom bar needs the panel scrolled DOWN so
        // the field rises; one hidden under a sticky header needs the opposite. Trying one
        // direction only pushed it further under (found the hard way).
        if (box) {
            const start = box.scrollTop;
            for (let i = 1; i <= 8 && !spot; i++) {
                box.scrollTop = start + i * 90;
                spot = clearSpot();
            }
            for (let i = 1; i <= 8 && !spot; i++) {
                box.scrollTop = start - i * 90;
                spot = clearSpot();
            }
            if (!spot) box.scrollTop = start;
        }
    }
    return spot || {covered: true};
}"""

_BOX_UNDER_LABEL_VALUE_JS = "(want) => {" + _BOX_UNDER_LABEL_JS_CORE + r"""
    return found ? (found.value || '') : null;
}"""


async def type_into_the_box_under_the_label(page, label_text, value):
    """Put `value` in that box by clicking it and pressing keys. True if it landed.

    WHY TYPING, WHEN SETTING THE VALUE ALREADY WORKS EVERYWHERE ELSE. Smart Resize refuses
    every size the app writes and accepted the one the owner typed by hand — and the sizes
    were near enough identical, 920x920 against their 900x900, so the number was never the
    difference. Its complaint is about the FORMAT of a value that is in the right format,
    which is what a field looks like when the page never registered a change to it.

    The value does reach the box and React's props do show it, so this is not a case of the
    write being lost. Something downstream of the props — the row's own commit into the
    array the form submits — evidently wants the events a keyboard produces.

    It is the same lesson as the pill buttons, one control further on: this site's React
    listens for what a person does, not for what a script sets. Slower than the setter, so
    it is used where it has been shown to be needed rather than everywhere."""
    # A COORDINATE CLICK CAN MISS, and a first version of this did not check. Uploading an
    # image makes the form taller, so coordinates read a moment earlier land somewhere else
    # and the keys go to whatever has focus — the box read back EMPTY immediately after
    # "typing" into it, and the run reported the value as set. Locate, type, then READ IT
    # BACK; on a miss, locate again and try once more before handing over to the setter.
    # THE BOX IS MARKED AND THEN ADDRESSED BY THAT MARK, rather than clicked at coordinates
    # read a moment earlier. Uploading an image makes this form taller, and a coordinate
    # click then lands somewhere else entirely: the box read back EMPTY immediately after
    # "typing" into it, and the run reported the value as set. A locator re-resolves the
    # element at click time and waits for it to be actionable, which is the whole problem.
    for _attempt in range(2):
        try:
            spot = await page.evaluate(with_slot_stop(_MARK_BOX_UNDER_LABEL_JS), label_text)
            if not spot:
                return False
            box = page.locator('[data-otoy-typing="1"]').first
            if spot.get("covered"):
                # NOTHING OF IT IS REACHABLE. Say so — a field the page keeps under its own
                # furniture is worth seeing rather than silently skipping.
                print(f"  {label_text!r} is completely covered by something else on the "
                      f"page — nothing can be typed into it")
                return False
            await box.click(position={"x": float(spot["dx"]), "y": float(spot["dy"])},
                            timeout=5000)
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await box.press_sequentially(str(value), delay=40, timeout=15000)
            await page.keyboard.press("Tab")      # commit on blur, the way a person leaves it
            await page.wait_for_timeout(350)
            landed = await page.evaluate(with_slot_stop(_BOX_UNDER_LABEL_VALUE_JS), label_text)
            if (landed or "").strip() == str(value).strip():
                return True
            print(f"  typing into {label_text!r} did not land (box holds "
                  f"{(landed or '')[:24]!r}) — trying once more")
        except Exception as _e:
            print(f"  could not type into {label_text!r} ({str(_e)[:60]})")
            return False
    return False


async def a_target_size_the_source_can_cover(page):
    """A "<width>x<height>" the uploaded image can be resized to WITHOUT upscaling, or None.

    THE OWNER FOUND THIS ONE BY HAND. Smart Resize accepted a 900x900 target for a 1024x1024
    upload and refused everything the run sent, and their reading was that the uploaded
    image's size must matter. The field's own description says exactly that:

        "The endpoint internally picks the smallest nano-banana-pro preset that fully covers
         each target so the final image is a pixel-perfect match with no upscaling."

    So a target is only valid if the source can cover it. We were sending the schema's first
    example — a fixed 1024x1024 — whatever had been uploaded, which asks for an upscale
    whenever the source is smaller or a different shape. A published example is the site
    describing its field in general; it is not an answer about THIS image.

    Read from the page rather than from the file, because the page is what the site has.
    Nine tenths of each side, rounded down to a multiple of eight: comfortably inside the
    source, still a real resize rather than a no-op, and on the pixel grid these models
    prefer. Returns None when no size is shown, and the caller falls back to the example."""
    try:
        found = await page.evaluate(_SOURCE_SIZE_JS)
    except Exception:
        return None
    best = None
    for t in (found or []):
        m = re.match(r'^(\d{2,5})\s*[x×]\s*(\d{2,5})$', t.strip(), re.I)
        if not m:
            continue
        w, h = int(m.group(1)), int(m.group(2))
        if w < 64 or h < 64:
            continue
        if best is None or w * h > best[0] * best[1]:
            best = (w, h)
    if not best:
        return None
    # AND INSIDE THE PRESET, WHICH IS THE HALF THAT WAS STILL MISSING. "The endpoint picks
    # the smallest preset that fully covers each target" — the preset comes from the
    # Resolution buttons, and 1K is the site's own default. A 2048x2048 upload made the
    # source-only rule ask for 1840x1840, which no 1K preset can cover, and it was refused
    # exactly as 1024x1024 had been. The owner's working run was 900 from a 1024 source with
    # Resolution on 1K — comfortably inside both.
    #
    # 1024 IS THE CAP WHATEVER THE BUTTONS SAY, because it is the only value safe under all
    # three: a 2K or 4K preset covers a 1K-sized target just as well, while the reverse is
    # what fails. Reading the selected pill would buy a larger output and another way to be
    # wrong about which pill is lit.
    # SCALED, NOT CLIPPED. Taking min() on each side independently turns a 1920x1080 upload
    # into a square and asks the model to change the shape as well as the size, which is a
    # different job from the one being tested. One factor for both sides keeps the picture's
    # proportions and brings the long side under the cap.
    _cap = 1024
    _fit = min(1.0, _cap / float(max(best)))
    w = max(64, (int(best[0] * _fit * 0.9) // 8) * 8)
    h = max(64, (int(best[1] * _fit * 0.9) // 8) * 8)
    # SPACED, BECAUSE THAT IS THE ONE FORM KNOWN TO BE ACCEPTED. The site's description and
    # its own rejection both spell it "1920x1080" with no spaces, and the unspaced form was
    # refused on every attempt. The owner's successful manual run typed "900 x 900" — the
    # only value this model has ever been seen to take. Where the documentation and a
    # working example disagree, the working example wins.
    # SPACED, which the site accepts and displays back. Its refusal names "the format
    # 'WIDTHxHEIGHT', such as '1920x1080'" and reads like a complaint about the spaces — it is
    # not. Every one of those refusals carried a SECOND target size holding filler prose; the
    # spaced size beside it was fine. Chasing the punctuation cost a day.
    return f"{w} x {h}"


# "Choose one in 'Arial','Standard','Garamond', 'Times New Roman','Georgia', or pass a url
# to a .ttf file" — a set of answers the site spells out in prose because the field carries no
# enum. Anchored on a CHOOSE phrase so ordinary description text that happens to quote a word
# is not mistaken for a menu, and it stops at the first sentence end so the alternative the
# sentence goes on to offer is not swept in as another name.
# ONE COPY, IN oa_model_knowledge — the pass that decides whether a box wants a FILE needs
# the same rule, and two copies of it is how Auto caption came to be handed a .ttf link while
# this module was correctly reading the five font names out of the very same sentence.
from oa_model_knowledge import _CHOICES_IN_PROSE   # noqa: E402


def _schema_published_value(label, key=None):
    """The value the SITE publishes for this field — an enum member or its own example.

    Returns a string to type, or None when the site publishes nothing for it (which is most
    fields, and then the wording heuristics own the answer exactly as before).

    WHY THIS COMES FIRST. Three failures in the run of 2026-08-25 were fields whose correct
    value was sitting in the model's own schema while we typed a sentence into them:

        sync_mode      enum ['cut_off','loop','bounce','silence','remap']   — Sync Lipsync v2/v3
        model_name     example 'diffusers/stable-diffusion-xl-1.0-inpainting-0.1'  — SDXL Inpaint
        target_sizes   example ['1024x1024', …], description "<width>x<height>"    — Smart Resize

    The enum filler only drives DROPDOWNS, so a published enum rendered as a text box was
    skipped by it and then filled with prose by the heuristics. A published example is the
    site describing its own field in the plainest way it can.

    A list example yields one of its members rather than the list, because the box takes one
    value; a dict/JSON example is passed through as compact JSON, which is what the fields
    carrying those (SAM 2's point prompts, Bria's keypoints) actually want.
    """
    try:
        # NOT gated on have_schemas(): that reports whether THIS process has fetched the
        # schemas from the site, while schema_for answers from the copy on disk as well —
        # and the copy on disk is what a fresh process, a scheduled child and every test
        # has. Gating on the cache made this return None everywhere but mid-run.
        schema = schema_for(RUN.platform_name) or schema_for(RUN.model_name)
        props = (schema or {}).get("properties") or {}
        if not props:
            return None
        want = _norm_label(label)
        spec = None
        if key and key in props and isinstance(props[key], dict):
            spec = props[key]
        if spec is None:
            for _k, _s in props.items():
                if not isinstance(_s, dict):
                    continue
                _title = _norm_label(str(_s.get("title") or _k.replace("_", " ")))
                if _title == want or _norm_label(_k.replace("_", " ")) == want:
                    spec = _s
                    break
        if not isinstance(spec, dict):
            return None
        # An enum the site declares is the whole set of right answers.
        enum = the_enum_a_field_publishes(spec)      # the one reader, not a fourth walk (E13)
        if enum:
            return str(random.choice([e for e in enum if e is not None] or [enum[0]]))
        # AN ENUM WRITTEN AS A SENTENCE IS STILL AN ENUM. Auto caption's `txt_font` publishes
        # no enum at all and says instead:
        #
        #     "Font for generated captions. Choose one in 'Arial','Standard','Garamond',
        #      'Times New Roman','Georgia', or pass a url to a .ttf file"
        #
        # Five safe answers and one risky one, and nothing read the five — so the filler fell
        # through to its own heuristic, saw the word "font", and pasted a URL from the font
        # pool. The site answered "We couldn't use the font you selected. Please check that the
        # font file exists at the specified path", every attempt.
        #
        # THE NAMES ARE PREFERRED OVER THE URL because they cannot fail on fetchability: a name
        # is resolved by the site itself, while any link we paste is one more thing that has to
        # be reachable from their backend. The description offers both and lists the names
        # first, which is the site's own ordering.
        _named = _CHOICES_IN_PROSE.search(spec.get("description") or "")
        if _named:
            _opts = [o.strip() for o in re.findall(r"'([^']{2,40})'", _named.group(1))]
            _opts = [o for o in dict.fromkeys(_opts) if o]
            if len(_opts) >= 2:
                return str(random.choice(_opts))
        ex = spec.get("examples")
        if isinstance(ex, list) and ex:
            pick = ex[0]
            # AN ARRAY FIELD WANTS THE ARRAY. Bria - Eraser (Keypoints) publishes
            #
            #     "keypoints": {"type": "array", "examples": [["{'x': 765, 'y': 344, ...}",
            #                                                  "{'x': 200, 'y': 200, ...}"]]}
            #
            # and taking one member of it sent a single object where a list was expected —
            # so the site went on saying "We couldn't process your keypoints. Please ensure
            # they are in a valid JSON format", which it did again in the live run of
            # 2026-08-26 after the members themselves had been fixed. The schema states the
            # type; there is nothing to infer.
            #
            # Each member is decoded first, because the site writes them as Python reprs
            # (single quotes) — a list of those strings re-encoded as-is is a JSON array OF
            # STRINGS, which is a different thing again and just as wrong.
            # ONLY WHEN THE MEMBERS ARE STRUCTURED, and Smart Resize is why the rule needs
            # that half. Its target_sizes is an array too, of plain strings —
            # ["1024x1024", "1920x1080", …] — and its box wants ONE of them: sending the
            # whole list earned "Please use the format 'WIDTHxHEIGHT', such as '1920x1080'"
            # in the live run of 2026-08-26, which is the site correcting a regression this
            # very fix had just introduced.
            #
            # The line between them is what a single member IS. A scalar member is itself a
            # valid value for the box, so one of them is the answer. An OBJECT member is
            # not — a box handed {"x": 765, …} where a list was expected has been given a
            # different type, which is precisely what Bria's keypoints complained about.
            # THE SCHEMA SAYS WHICH KIND OF ARRAY IT IS, and the two want opposite things:
            #
            #   SAM 2 (Seg)                prompts    items {"$ref": ".../PointPrompt"}
            #   Bria - Eraser (Keypoints)  keypoints  items {"type": "string"}
            #
            # An array of OBJECTS is one JSON value and the whole list belongs in the box.
            # An array of STRINGS is a repeating group whose item boxes each hold ONE
            # string — and Bria's own description spells out the format it wants, single
            # quotes and all: "Format like so: {'x':100, 'y':100, 'type':'positive/
            # negative'}". Handing that field a re-encoded JSON array of the whole list is
            # wrong twice over, and it went on being refused in the live run of 2026-08-26
            # while this code "fixed" it. A declared type beats inference about what the
            # members happen to look like — so a string member is returned VERBATIM, in the
            # site's own punctuation, rather than normalised into JSON.
            _items_are_strings = ((spec.get("items") or {}).get("type") == "string")
            if _items_are_strings and isinstance(pick, list) and pick:
                _one = pick[0]
                if isinstance(_one, str) and _one.strip():
                    # ONE MEMBER, RE-ENCODED IF IT IS JSON. Bria - Eraser (Keypoints)
                    # documents its format with single quotes — "Format like so: {'x':100,
                    # 'y':100, 'type':'positive/negative'}" — and its PARSER does not accept
                    # them. Sent verbatim, the site answered "Please ensure they are in a
                    # valid JSON format with correct syntax, like proper quotation marks and
                    # brackets", which is the site telling us its own documentation is
                    # written in Python. The site's parser is the authority, not its prose.
                    _dec = _decode_jsonish(_one.strip())
                    if isinstance(_dec, (dict, list)):
                        return json.dumps(_dec, separators=(", ", ": "))
                    return _one.strip()
            _structured = [_decode_jsonish(_m) for _m in pick] \
                if (spec.get("type") == "array" and isinstance(pick, list) and pick
                    and not _items_are_strings) else []
            if _structured and all(isinstance(_m, (dict, list)) for _m in _structured):
                return json.dumps(_structured, separators=(",", ":"))
            if isinstance(pick, list) and pick:
                pick = pick[0]
            if isinstance(pick, (dict, list)):
                return json.dumps(pick, separators=(",", ":"))
            if isinstance(pick, str) and pick.strip():
                # AN EXAMPLE THAT IS ITSELF JSON, which the two tests below would both throw
                # away. Bria - Eraser (Keypoints) publishes its keypoints as
                #
                #     "{'x': 765, 'y': 344, 'type': 'positive'}"
                #
                # — a string, longer than nothing and full of spaces, so the value-shaped
                # test refused it and the field was filled with prose instead. The site
                # answered "The keypoints you provided are not in a valid format. Please
                # ensure they are structured correctly as a JSON string", three times, with
                # its own answer sitting in its own schema.
                #
                # AND IT IS NOT VALID JSON AS PUBLISHED: those are single quotes, which is
                # Python's way of printing a dict and not something a JSON parser accepts.
                # Pasting it verbatim earns the same rejection. Re-encoding through a parser
                # is what turns the site's illustration into the thing it asked for, and it
                # is done by PARSING rather than by swapping quote characters, so an
                # apostrophe inside a value cannot corrupt the result.
                _p = pick.strip()
                if _p[:1] in "{[":
                    _decoded = _decode_jsonish(_p)
                    return (json.dumps(_decoded, separators=(",", ":"))
                            if isinstance(_decoded, (dict, list)) else None)
                # A prose example ("Using the uploaded photo of a …") is the site showing
                # what a PROMPT looks like, not a value to copy: those belong to the prompt
                # bank, which keeps a run's text varied. Anything short and value-shaped —
                # an id, a size, a format — is taken as published.
                if len(pick) <= 80 and " " not in _p:
                    return _p
            return None
        return None
    except Exception:
        return None


_PLACEHOLDER_NOW_JS = r"""(want) => {
    VIS_DECL
    const norm = s => String(s || '').replace(/\s+/g, ' ').trim().toLowerCase();
    const target = norm(want);
    if (!target) return '';
    for (const el of document.querySelectorAll('textarea,input[type=text],input:not([type])')) {
        if (!vis(el)) continue;
        const ph = el.getAttribute('placeholder') || '';
        if (!ph) continue;
        // ITS OWN HEADING, by the same climb every other reader here uses: the nearest
        // ancestor whose whole text is short enough to be one field rather than a panel.
        let p = el.parentElement, head = '';
        for (let d = 0; d < 5 && p; d++) {
            const t = (p.innerText || '').replace(/\s+/g, ' ').trim();
            if (t && t.length < 70) head = t;
            p = p.parentElement;
        }
        const h = norm(head);
        if (h === target || h.startsWith(target + ' ') || h.startsWith(target)) return ph;
    }
    return '';
}"""


async def _placeholder_on_the_page_for(page, label):
    """The placeholder the site is showing on this box right now, or ''.

    RUN.text_fields is a scan, and a control that appears later — a LoRA row, any repeating
    group — is not in it. Asking the page costs one evaluation and is the only way to see what
    the site is offering as an example for a box that did not exist when the scan ran."""
    try:
        return await page.evaluate(with_slot_stop(_PLACEHOLDER_NOW_JS), label or "") or ""
    except Exception:
        return ""


def _smart_text_value(label, tooltip, placeholder, required):
    """Pick a HUMAN-sensible value for a secondary text field from what the site
    ITSELF says the field wants — its tooltip + label + placeholder. Returns a
    string to type, or None meaning "leave it blank".

    Blank is the right, human answer when the field asks for something we can't
    supply (an ID from an internal endpoint, an API key/token, a file/URL), OR
    when it's optional and we can't tell what it wants — a person wouldn't invent
    a value there either. Blank is a FALLBACK, not the default: anything we can
    classify (a caption, a language code, a colour, tags, a size) gets a real
    value. Pure classification over the field's own description — no per-model
    hardcoding, so a newly-scanned model is handled automatically."""
    # THE MODEL'S OWN ANSWER FIRST. Everything below classifies from words, and a field that
    # publishes its allowed values has no need to be classified — nor any tolerance for it.
    # Auto caption's `txt_font` reads "Font for generated CAPTIONS. Choose one in 'Arial',
    # 'Standard', 'Garamond'...", the caption rule below matched, and a random PROMPT went into
    # a font field three runs running: "We couldn't use the font you selected."
    # BUT WHAT THE SITE ITSELF TOLD US BEATS EVEN THAT, because it is the only source that has
    # been tested against the server rather than merely published by it.
    #
    # Bria - Fibo Gen v1.5 failed three attempts on "The color scheme you entered isn't valid.
    # Please choose from the available options, like 'warm', 'cool', or 'monochromatic'". The
    # healer read that message correctly and wrote the three values down against the model —
    # and nothing ever read them back. accepted_options_for was consulted in exactly one place,
    # the enum pass, which narrows a PUBLISHED list; Fibo's colour scheme lives inside a
    # structured_prompt whose sub-fields the schema does not document at all, so it has no
    # published list to narrow and the lesson was filed where no one would look for it.
    #
    # Free text is precisely where a remembered answer matters most: with no enum, the fallback
    # is invention, and invention is what the site already refused.
    _learned = accepted_options_for(RUN.model_name, RUN.platform_name, label)
    if _learned:
        return random.choice([str(v) for v in _learned])

    _published = the_values_published_for_label(label)
    if _published:
        return random.choice(_published)

    t = " ".join(x for x in (label or "", tooltip or "", placeholder or "") if x).lower()
    if not t.strip():
        return "test" if required else None

    # THE SITE IS SHOWING US THE ANSWER. Checked FIRST, before any keyword rule and long
    # before the prose fallback, because a placeholder that is itself a valid value is the
    # most authoritative thing on the page — better than anything we can infer from wording.
    #
    # What it cost, from one run:
    #   Pixelcut - Product Photo — six margin boxes showing '20%' and '3%'. We typed
    #     'Add a dense Pacific fog rolling in' into them. The form stayed invalid, Create
    #     never lit up, three attempts in a row.
    #   HeyGen Avatar 5 — the avatar box showed a real preset name and the colour box a hex
    #     code. We typed video prompts into both.
    #
    # DELIBERATELY NARROW. A placeholder is usually an invitation to write prose ('Describe
    # the scene…'), and copying THAT back would be worse than what we do now. So this only
    # fires on placeholders that cannot be read as an invitation:
    #   * a short token with no spaces that contains a digit — 20%, 3%, 1024, 16:9, 5s
    #   * a hex colour — #1A1A1A
    # A proper-name preset ('Abigail Office Front') is deliberately NOT included: it needs a
    # judgement about whether the site accepts that exact name, and that question goes to the
    # user rather than being guessed at here.
    ph = (placeholder or '').strip()
    if ph and not _looks_like_an_invitation(ph):
        if re.fullmatch(r'#[0-9a-fA-F]{3,8}', ph):
            return ph
        if len(ph) <= 12 and ' ' not in ph and any(c.isdigit() for c in ph):
            return ph
        # A PROPER-NAME PRESET, e.g. 'Abigail Office Front'.
        #
        # Excluded when this rule was first written, on the grounds that whether the site
        # accepts that exact name back was a judgement for the user rather than a guess.
        # It is not a guess: the site's own schema for HeyGen Avatar 5 ships the avatar field
        # with examples ['Abigail Office Front', 'Abigail Office Side', 'Abigail Sofa Front',
        # ...] — the placeholder is one of a published list of valid values.
        #
        # That model failed three times with three DIFFERENT errors ('the avatar you selected
        # isn't supported', 'we couldn't process your avatar description', 'please choose an
        # avatar'), which is the signature of a value changing between attempts: a dedicated
        # pass set the preset, and this authoritative pass — having nothing better — replaced
        # it with a video prompt. Two passes disagreeing about one field. Computing the right
        # value here means they agree.
        #
        # Title Case with no digits and no trailing punctuation: 2-5 capitalised words. That
        # shape is a name, not a sentence and not an instruction. A single capitalised word is
        # excluded — too easy to be an ordinary hint like 'Optional'.
        _words = ph.split()
        if (2 <= len(_words) <= 5 and not any(c.isdigit() for c in ph)
                and ph[-1] not in '.?!:,'
                and all(w[:1].isupper() for w in _words if w[:1].isalpha())):
            return ph

    # THE TOOLTIP QUOTES THE VALUE FORMAT OUTRIGHT — e.g. Pixelcut's four margin sides:
    # "Left-side override of `all`. '%' (0-49%) or 'px' (>=0px)." Their placeholders say
    # 'Enter text here' (an invitation, so the placeholder rule above rightly stays out of
    # it), but the tooltip names a percent range, and a percent inside that range is the
    # value a human would type. Without this rule these fields fell through to the prose
    # bank and got scene prompts — the site validated the format and kept Create disabled
    # ("Could not click Create ... no reason on the page", three attempts, 2026-08-24).
    # General by construction: ANY field whose tooltip quotes a percent range gets a valid
    # percent, whatever the model.
    m = re.search(r"%[^\s(]{0,2}\s*\((\d+)\s*[^\d\s]{1,3}\s*(\d+)\s*%\)", t)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return f"{min(max(10, lo), hi)}%"

    # The LABEL alone. Short-code fields (a language code, a hex colour, a pixel
    # size, a title) are identifiable by what the field IS — i.e. its label —
    # whereas prose fields are identifiable by what the description ASKS FOR.
    # Matching short-code keywords against the whole blob instead misreads any
    # description that merely mentions the word: "The full natural LANGUAGE
    # command describing what to replace" (Bria - Fibo (Edit : Replace Object by
    # Text)'s required `instruction`) matched the language rule and got "en"
    # typed into it, so a field needing a full sentence received two letters and
    # the site kept Create disabled. Same trap awaited "the size of the object",
    # "the colour of the shirt", "the name of the person".
    lab = (label or "").lower()

    # THE SITE NAMES A CATALOGUE THE VALUE MUST COME FROM.
    #
    # Veed - Subtitles: 'Override the font used for this text tier. Must be a supported
    # Google Font'. We typed a random word, and the job never appeared in the account queue
    # at all — rejected before it was ever created, three attempts running.
    #
    # When the site tells us the value must come from a named set, guessing from the label
    # is worse than useless. Roboto is the safest possible answer here: it is the most widely
    # supported Google Font and the one any renderer will already have.
    if re.search(r'google font', t):
        return 'Roboto'

    # NEGATIVE prompts want things to AVOID, so a scene description is exactly the
    # wrong content — it would ask the model to avoid the picture we want. The
    # conventional answer is a short list of artefacts, which is also the least likely
    # thing for a server to reject.
    if re.search(r'negative\s*prompt', lab) or re.search(r'\b(avoid|exclude|do\s*not\s*want|don.t\s*want)\b', t):
        return "blurry, low quality, distorted, extra limbs, watermark, text"

    # A FIELD THAT ASKS FOR A URL MUST NEVER RECEIVE PROSE.
    #
    # REPORTED LIVE: "FLUX 3 (Draft Enhance) · We couldn't access the file at that URL. Please
    # check the link for typos, ensure it's publicly accessible, and try again." — three
    # identical attempts, and it read as the known dev URL-fetch limitation. It was not. The
    # model has a required field called "Draft Cache URL", and this function typed a sentence
    # from the prompt bank into it:
    #
    #     smart-fill [tooltip]: 'Draft Cache URL' -> 'Apply slow motion to the most dynamic mo'
    #
    # The site did exactly as asked and tried to fetch that sentence. The rule below already
    # intended to catch this — the docstring says blank is right for "a file/URL" — but it
    # matched only the exact phrase "file url" or a literal http:// in the text, so a field
    # plainly named "... URL" sailed past it.
    #
    # Matched on the LABEL, following this function's own established rule: what a field IS
    # comes from its label, what it WANTS comes from the surrounding prose. A description that
    # merely mentions a link is not a URL field; one CALLED "Draft Cache URL" is.
    #
    # Blank rather than a plausible-looking URL on purpose. This field wants an artifact from a
    # previous generation on the site, which we have no way to produce, and inventing one is how
    # a misleading error gets manufactured. If the field is required the model now fails saying
    # so, which is honest and is something the web team can act on — the old behaviour blamed a
    # URL nobody had typed. Fields we CAN satisfy with a real hosted file (meshes, frame pairs)
    # are filled by name earlier, by their own code, and never reach here.
    # …AND "PATH" IS A LOCATION, NOT PROSE, WHATEVER ELSE IS KNOWN ABOUT THE FIELD.
    #
    # The rule above matches url/uri/link/href in the LABEL, and every LoRA row on this site
    # labels its box plainly "Path". Ten LoRA models failed on that, each with a different
    # wording of one complaint, and the site quoted our own sentence back:
    #
    #     The LoRA path "Transform the footage into…" is invalid.
    #
    # The placeholder would have settled it — _smart_text_value already refuses prose for a box
    # whose text shows a .safetensors link — but these boxes come from a scan taken before
    # their group was opened, so nothing had one to offer. Reading it live was added for that
    # and does not fire here, so the label is what has to carry the rule: no field named "path"
    # wants an English sentence, on any model. Blank is the honest answer, and a required one
    # then fails saying so.
    if re.search(r'\b(url|uri|link|href|path)\b', lab):
        # …UNLESS IT IS A URL WE GENUINELY HOST. The doctrine two paragraphs up says fields we
        # can satisfy with a real hosted file are filled by their own code and never reach
        # here — and the 3D-dataset field proved the exception: "Data Url" on Trellis v2
        # (LoRA Trainer) IS owned by this pass (a required text field), so the blanket blank
        # sent data_url="" three runs running, while the wiring added to the randomizer never
        # saw the field at all — wrong owner. A dataset ask is recognisable from the words
        # around it (zip + dataset / 3D assets), and the answer is the team's own hosted zip —
        # verified live (HTTP 200, real PK bytes) before this branch was written.
        if re.search(r'\bzip\b', t) and re.search(r'dataset|3d assets|3d files|raw 3d', t):
            return _DATASET_URL_POOL['3d_assets_zip']
        return None

    # Things we genuinely can't supply → blank (endpoint/template IDs, keys,
    # tokens, webhooks, file/URL references, model-weight paths).
    if re.search(r'endpoint|template id|\buuid\b|api[\s-]?key|access[\s-]?token|\btoken\b|webhook|file url|\.safetensors|https?://', t):
        return None

    # STEP 1 — an unambiguous short-code LABEL wins outright. "Language",
    # "Hex Color", "Image Size" name the value's FORMAT, so there is nothing to
    # infer from the prose around them.
    if re.search(r'\blang(uage)?\b|\blocale\b', lab):
        return "en"
    # A HEX CODE NEEDS EVIDENCE THAT A HEX CODE IS WANTED. This returned one for any label
    # holding the word "colour", which is how Bria - Fibo Gen v1.5's "Color Scheme" box was
    # sent #3B82F6 and refused three attempts running: "The color scheme you entered isn't
    # valid. Please choose from the available options, like 'warm', 'cool', or 'monochromatic'."
    # A scheme names a look; only a swatch field wants a code.
    #
    # The randomizer already reasoned exactly this way and this path did not, so the same field
    # got a word or a code depending purely on which of the two filled it. The two now agree:
    # evidence is the word "hex", or a hex example anywhere in the field's own text — which is
    # what HeyGen's "#FFFFFF"-placeholder box has and a bare "Color Scheme" never does.
    if re.search(r'\bhex\b', t) or re.search(r'(^|\s|@)#[0-9a-f]{3,8}(\s|$)', t):
        return "#3B82F6"
    if re.search(r'colou?r', lab):
        return random.choice(['warm', 'cool', 'monochromatic', 'vibrant', 'muted', 'pastel'])
    # AN ASPECT IS A RATIO, NOT A SIZE, and lumping the two together is what typed a pixel
    # size into a ratio box. Vidu Q2 Pro (Reference), live on 2026-08-26: the field already
    # held the site's own default of "16:9" and this replaced it with "1024x1024", after
    # which the site said — correctly, and quoting the very value it had started with —
    # "The aspect ratio you entered is invalid. Please use 'auto' or a W:H format
    # (e.g., 16:9)." Asked first, because a label saying "Aspect Ratio" also contains no
    # size word and would otherwise fall past this to prose.
    if re.search(r'\baspect\b|\bratio\b', lab):
        return "16:9"
    # AND THE PLURAL. `\bsize\b` does not match "Sizes" — the boundary fails on the s — so
    # Smart Resize's "Target Sizes" fell all the way through to the prose rule and was
    # handed a sentence about an astronaut. Every one of these nouns is pluralised by the
    # site somewhere.
    if re.search(r'\bsizes?\b|resolutions?|dimensions?', lab):
        return "1024x1024"

    # STEP 2 — otherwise, does the field's own description ASK FOR PROSE? This
    # has to be decided BEFORE the remaining keyword rules, because a sentence
    # describing what to write will naturally mention things like a language, a
    # size or a colour, and those words must not hijack the field.
    #   Bria - Fibo (Edit : Replace Object by Text) is the case that exposed it:
    #   its REQUIRED `instruction` is described as "The full natural LANGUAGE
    #   command describing what to replace", which matched the language rule and
    #   got "en" typed into it — two letters where a full sentence was required,
    #   so the site kept Create disabled and the model failed every run. The same
    #   trap awaited "describe the SIZE of the object", "the COLOUR of the shirt",
    #   "the NAME of the place".
    if re.search(r'caption|describ|narrat|transcript|subtitle|dialog|scene'
                 r'|instruction|command|sentence|natural\s+lang'
                 r'|text to (speak|speech)|\bsay\b|\bprompt\b', t):
        return rand_prompt(80)

    # STEP 3 — remaining rules may read the whole blob: these are phrasings that
    # describe the FIELD rather than its content ("how many images", "ISO 639-1
    # code"), and anything genuinely prose-y has already been claimed above.
    if re.search(r'\blang(uage)?\b|locale|iso[\s-]?639|country code', t):
        return "en"
    if re.search(r'hex|#rrggbb|colou?r code|\bcolou?r\b', t):
        return "#3B82F6"
    # The same two corrections as STEP 1, for the case where the field's DESCRIPTION rather
    # than its label is what names the kind.
    if re.search(r'\baspect\b|\bratio\b', t):
        return "16:9"
    if re.search(r'\bsizes?\b|resolutions?|dimensions?', t):
        return "1024x1024"
    if re.search(r'\btags?\b|genre|\bmood\b', t):
        return "cinematic, ambient, atmospheric"
    if re.search(r'\btitle\b|\bname\b|heading', t):
        return "Untitled"
    if re.search(r'e-?mail', t):
        return "test@example.com"
    if re.search(r'\bnum(ber)?\b|\bcount\b|quantity|how many', t):
        return "1"
    # Unclassified: required fields MUST get something (else Create stays
    # disabled); optional ones are left blank — the failsafe the user asked for.
    return rand_prompt(60) if required else None


async def _sole_numeric_label(page):
    """The label of the ONLY number/range input on this form, or None unless there is exactly one.

    Used to attach a limit the site stated without naming a field. Returns None for zero or
    several on purpose: a limit clamped onto the wrong field quietly changes what the run is
    testing, which is worse than not learning it at all.
    """
    try:
        return await page.evaluate(with_slot_stop(r"""() => {
            const vis = el => el && VISIBLE(el) && !el.disabled && !el.readOnly;
            const nums = [...document.querySelectorAll('input[type=number],input[type=range]')]
                         .filter(vis);
            if (nums.length !== 1) return null;
            const el = nums[0];
            const own = (el.getAttribute('aria-label') || el.getAttribute('name') || '').trim();
            if (own) return own;
            let n = el.parentElement;
            for (let d = 0; d < 6 && n; d++) {
                const t = (n.textContent || '').trim();
                if (t && t.length <= 60) return t;
                n = n.parentElement;
            }
            return null;
        }"""))
    except Exception:
        return None

