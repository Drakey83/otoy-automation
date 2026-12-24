"""Putting right what the site just refused — the run's second chance at a model.

WHAT THIS IS. When Create is pressed and the site says no, most of the time it says WHY, in a
sentence meant for a person: a value out of range, a voice that is not on its list, spoken text
too short for the frames asked for, a file it will not take. Seven functions read that sentence,
work out which control it is about, put a legal value in, and let the run press Create again —
and record what they learned so the next attempt on that model starts from the right place.

WHY IT IS ITS OWN MODULE. It was 612 lines in the middle of otoy_automation.py, which is the
engine's own file — 4,874 lines before this cut, 4,210 after — and it is a single subject with
exactly two callers:
_finalize_form_before_create asks it to tidy the form before submitting, and
_try_to_heal_the_rejection asks it to answer a refusal. Everything it needs comes from leaves —
what a control is (oa_widgets), what the text fields hold (oa_text_fields), what this model has
already taught us (oa_learning, oa_model_knowledge) — so lifting it adds no dependency the
engine did not already have, and removes 612 lines from the file everything else lives in.

THE ONE TRAP, WRITTEN DOWN BECAUSE A TOOL WILL FIND IT AGAIN. An automated dependency scan says
this cluster needs `main`. It does not. `main` is a LOCAL VARIABLE here, shadowing the engine's
entry point, in two places:

    main = await _dom_main_prompt_identity(page)      (_lengthen_spoken_text)
    main = next(...)                                  (_ensure_main_prompt_not_blank)

Importing the engine's main() to satisfy that would be the exact circular import this project's
binding gate exists to refuse — and it would pass every test, because the cycle only bites when
the app is launched as a program rather than imported.
"""
import json
import os as _os
import random
import re

import claude_help as _claude
from oa_slot_boundary import ACCEPTS_IMAGE_JS, with_slot_stop
from oa_current_model import RUN
from oa_media_pools import (image_at_exact_size, image_within_max_side as _image_within_max_side,
                            images_at_one_size,
                            the_site_refused_this_link, url_pool_for, _host_of)
from oa_upload import we_uploaded_media_of_type as _we_uploaded_media_of_type
from oa_upload import _clear_media_slot
from oa_form_fillers import _blank_url_boxes_for_slots, _upload_image_smart
from oa_form_prefill import (
    heal_prerequisite_from_error, note_heal_gap,
    _URL_FIELDS_ON_FORM_JS, _SET_URL_FIELDS_JS,
    _family_a_field_is_asking_for, _family_of_url,
    add_a_group_row_and_fill_it, set_the_box_under_the_label)
from oa_learning import (
    MAX_MODEL_ATTEMPTS, _heal_means, _model_fail_counts, classify_error,
    link_is_unreachable, two_files_must_agree,
    max_pixels_the_site_asked_for as _max_side_the_site_asked_for,
    rejection_is_about_length, rejection_wants_a_longer_file,
    remember_text_value as _remember_text_value)
from oa_field_pairs import values_a_partner_allows as _values_a_partner_allows
from oa_model_knowledge import (
    conditional_requirements_for,
    examples_the_description_offers,
    field_the_message_names,
    names_a_file_or_a_location,
    remember_accepted_options,
    the_enum_a_field_publishes,
    the_image_and_prompt_must_be_one_pair,
    the_label_the_site_shows_for,
    the_names_a_field_offers,
    the_values_the_message_offers,
    the_value_the_schema_publishes_for,
    schema_for,
    _field_must_name_something_that_exists,
    _learn_image_max_side, _learn_input_media_fps, _learn_input_media_max,
    _learn_input_media_min, _parse_media_fps,
    _learn_both_inputs_at_one_length, _learn_prefer_smallest, _parse_media_duration,
    _parse_constraints_from_text,
    _as_real_json,
    _save_learned_constraint,
    remember_fields_that_conflict,
    the_pair_a_refusal_forbids,
    _the_field_this_names,
    remember_refused_option,
    the_rule_the_site_stated,
)
from oa_profiles import _SPOKEN_MIN_CHARS, _note_what_this_pass_wrote
from oa_text_fields import (
    _SPOKEN_FILLER, _clear_secondary_text_fields, _dom_main_prompt_identity,
    _reduce_frames_to_fit_audio, _set_text_field_value,
    type_into_the_box_under_the_label,
)
from oa_randomize import _lora_url_for_current_model
from oa_widgets import (NO_STYLE, _set_enum_field, _set_radix_slider,
                        click_button_by_text,
                       rand_prompt, select_style)


# THE TWO ANSWERS A REPAIR CAN GIVE, and they are not the same answer.
#
# True means "the page is different now" — a valid choice is set, a smaller picture is in the
# slot, the text is shorter — and the one caller that presses Create takes it as licence to
# press again. LEARNED means "I wrote something down for the NEXT attempt; the page is exactly
# as it was". Until 2026-09-10 both were spelled True, and ten branches said it after remembering
# a ceiling, a frame rate, a duration floor, a blank, a forbidden pair or a refused value: the
# caller pressed Create again on the very same inputs, the picker was not re-run, the identical
# file went back to the site, and where the first press had actually gone through that was a
# second charge for one queue card.
#
# LEARNED is truthy on purpose. Every dispatcher here asks "did any cure do anything?" and stops
# at the first one that did — that stays right for a lesson, since the cures below it would be
# repairing a form the site has already judged. Only the press tells the two apart, by `is
# True` and nothing looser; so a cure's answer must travel up unflattened (`_cure_said = await
# cure(...); if _cure_said: return _cure_said`, never `if await cure(...): return True`).
# tests/test_a_lesson_is_not_a_repair.py holds both halves.
class _Learned:
    __slots__ = ()

    def __bool__(self):
        return True

    def __repr__(self):
        return "LEARNED"


LEARNED = _Learned()


# Field-name fragments the reactive parser strips when pulling a label out of an
# error message ("Validation failed for field \"Tracks\"" → "tracks").
_ERROR_FIELD_RES = [
    re.compile(r'field\s+["“]([^"”]{2,60})["”]', re.I),
    re.compile(r'["“]([^"”]{2,60})["”]\s+(?:must|should|has to|needs?)', re.I),
    re.compile(r'\b([A-Za-z][\w ]{1,48}?)\s+must\s+be\b', re.I),
    re.compile(r'\b([A-Za-z][\w ]{1,48}?)\s+(?:should|has to|needs? to)\s+be\b', re.I),
]

def _learn_constraint_from_error(model_name: str, error_text: str,
                                 only_numeric_label: str = None) -> bool:
    """Parse a server validation error for a field + numeric limit and persist
    it. Returns True if a constraint was learned (so the caller may re-apply and
    retry). Best-effort: silently returns False when the error isn't a parseable
    numeric-range rejection (those still fall through to a human via the normal
    failure path)."""
    if not model_name or not error_text:
        return False
    constraint = _parse_constraints_from_text(error_text)
    if not constraint:
        return False
    label = None
    for rx in _ERROR_FIELD_RES:
        m = rx.search(error_text)
        if m:
            label = m.group(1).strip()
            # Drop leading filler — articles, possessives, and "selected/
            # chosen/current"-style adjectives. The clamp matcher requires
            # this label to appear VERBATIM inside the input's own label
            # text (ctx.includes(lbl)), so "your selected mesh quality"
            # (Hyper3d Rodin's real error phrasing, confirmed live
            # 2026-07-13) would be learned but never matched against an
            # input labeled just "mesh quality" — learned yet useless.
            label = re.sub(r'^(?:(?:the|a|an|your|my|our|this|that)\s+)*(?:(?:selected|chosen|current)\s+)*',
                           '', label, flags=re.I).strip()
            if label:
                break
    if not label and only_numeric_label:
        # THE SITE DID NOT NAME THE FIELD, AND IT DID NOT HAVE TO.
        #
        # HeyGen Avatar 3 and 4 (Digital Twin) failed three times each with
        #
        #     Invalid form configuration
        #     Validation error: must be <= 2
        #
        # and no field name anywhere in it. The bound parsed fine; there was simply nothing to
        # attach it to, so nothing was learned and the next attempt made the same mistake.
        #
        # But the form has exactly ONE number input - `voice.speed` - so there is nothing to
        # guess between. The site's own control advertises min 0 and max 9999 (its label reads
        # "From undefined to undefined"), while its API rejects anything above 2, which is why
        # neither the DOM bounds nor the tooltips could prevent this.
        #
        # BOUNDED BY BEING UNAMBIGUOUS, not by being clever: the caller only passes a label when
        # the form has exactly one numeric field. Two or more and this stays silent, because
        # attaching a limit to the wrong field would clamp something nobody asked about.
        label = only_numeric_label
        print(f"  learned limit: the error named no field, and '{label}' is the only numeric "
              f"input on this form - attaching {constraint} to it")
    if not label:
        return False
    _save_learned_constraint(model_name, label, constraint)
    return True

async def _ensure_main_prompt_not_blank(page):
    """Final guard: the model's main prompt box must not be empty when Create is
    pressed. Fills it if it is, and says so.

    Runs AFTER the secondary-text pass on purpose — that pass is what emptied it in
    the live failure this exists for. Only ever writes into a box that is genuinely
    blank, so it can't disturb a prompt the site or an earlier filler chose.
    """
    main = next((f for f in (RUN.text_fields or [])
                 if isinstance(f, dict) and f.get('is_main_prompt')), None)
    if not main:
        return
    label = main.get('label', '') or ''
    placeholder = main.get('placeholder', '') or ''
    try:
        current = await page.evaluate(with_slot_stop(r"""(cfg) => {
            const {label, placeholder} = cfg;
            const norm = s => (s||'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
            const nLabel = norm(label), nPh = norm(placeholder);
            const vis = el => el && VISIBLE(el) && !el.disabled && !el.readOnly;
            const els = [...document.querySelectorAll('textarea, input[type=text], input:not([type]), [contenteditable=""], [contenteditable=true], [role=textbox]')].filter(vis);
            const hayOf = f => {
                let s=(f.getAttribute('aria-label')||'')+' '+(f.getAttribute('placeholder')||'')+' '+(f.getAttribute('name')||'')+' '+(f.getAttribute('id')||'');
                const id=f.getAttribute('id'); if(id){try{const l=document.querySelector('label[for="'+CSS.escape(id)+'"]');if(l)s+=' '+(l.textContent||'');}catch(e){}}
                const w=f.closest('label'); if(w)s+=' '+(w.textContent||'');
                return norm(s);
            };
            let m = null;
            if (nPh) m = els.find(f => norm(f.getAttribute('placeholder')||'') === nPh) || null;
            if (!m && nLabel) m = els.find(f => hayOf(f).includes(nLabel)) || null;
            if (!m) m = els.find(f => f.tagName === 'TEXTAREA') || null;
            if (!m) return null;
            return (m.value !== undefined ? m.value : m.textContent) || '';
        }"""), {"label": label, "placeholder": placeholder})
    except Exception:
        return
    if current is None or str(current).strip():
        return                                  # not found, or already has text
    # Audio models are meant to use the site's own Sample text; try that first so the
    # prompt still matches what the model expects, then fall back to our own.
    if RUN.model_type in ('T2A', 'A2A'):
        try:
            await click_button_by_text(page, "Sample")
            await page.wait_for_timeout(300)
        except Exception:
            pass
    value = rand_prompt(220)
    if await _set_text_field_value(page, label, placeholder, value):
        print(f"  [prompt] main prompt was EMPTY before Create — filled "
              f"'{label or 'prompt'}' with {value[:48]!r}…")

# Roughly how many characters of text a text-to-speech voice gets through in a second
# (≈150 words a minute at ~5 characters a word). Only ever used to make text LONGER than
# a required duration, with the margin below on top, so an approximation is fine.
_TTS_CHARS_PER_SECOND = 13
_TTS_LENGTH_MARGIN = 1.8

async def _lengthen_spoken_text(page, need_seconds):
    """Make the box that gets READ ALOUD long enough to fill `need_seconds` of speech.

    This is the first cure the site offers for "the audio is too short": if the audio is
    generated from text we typed, more text means more audio, and the requested video
    length stays intact.

    Only boxes that are plainly the spoken script are touched — the surrounding label has
    to say so — and never the main prompt, which describes the picture rather than being
    spoken. Returns True only if a box was actually made longer.
    """
    try:
        # ALWAYS longer than what is already there — that is the whole job of this function,
        # and it was quietly failing to do it. The target was computed purely from the
        # required seconds, so once the up-front padding had put 210 characters in the box, a
        # heal asking for 5.4 seconds worked out a target of 126, decided the box was already
        # long enough, and changed nothing. Every retry submitted the identical text and got
        # the identical refusal.
        current = await page.evaluate(with_slot_stop(r"""() => {
            const SEL = 'textarea, input[type=text], input:not([type]), [role=textbox]'
            let longest = 0
            for (const el of document.querySelectorAll(SEL)) {
                if (!VISIBLE(el)) continue
                longest = Math.max(longest, (el.value || '').length)
            }
            return longest
        }"""))
        target_chars = int(max(
            _SPOKEN_MIN_CHARS,
            (need_seconds or 6) * _TTS_CHARS_PER_SECOND * _TTS_LENGTH_MARGIN,
            (current or 0) * 2,          # a retry must be a real increase, not a repeat
        ))
        text = ''
        i = 0
        while len(text) < target_chars:
            text += _SPOKEN_FILLER[i % len(_SPOKEN_FILLER)]
            i += 1
        text = text.strip()

        main = await _dom_main_prompt_identity(page)
        # Finds and MARKS the box; the value itself is typed in through Playwright below.
        # Assigning .value from JS is the weaker route — this site's form is React-driven,
        # and a value it never sees is a value it never submits. Everywhere else in this
        # file that fills text uses locator.fill() for exactly that reason.
        did = await page.evaluate(with_slot_stop(r"""(args) => {
            const {text, minChars, main} = args
            const SEL = 'textarea, input[type=text], input:not([type]), [role=textbox]'
            const vis = el => el && VISIBLE(el) && !el.disabled && !el.readOnly
            const isMain = el => main && (
                (main.placeholder && el.getAttribute('placeholder') === main.placeholder) ||
                (main.id && el.getAttribute('id') === main.id) ||
                (main.ariaLabel && el.getAttribute('aria-label') === main.ariaLabel))
            // What a box says about ITSELF: its own attributes, its own label, then
            // ancestors ONLY while each still holds just this one text box.
            //
            // That last condition is the important one. Climbing a fixed number of levels
            // and concatenating everything sweeps up the NEIGHBOURING fields' labels — the
            // main prompt matched on the words "Text Input" belonging to the box below it
            // and got rewritten. Same sibling-bleed that has caused trouble here before.
            // Stopping the moment an ancestor holds a second text box means the wording
            // really does describe this field.
            const near = el => {
                let t = ' ' + (el.getAttribute('aria-label') || '')
                      + ' ' + (el.getAttribute('placeholder') || '')
                      + ' ' + (el.getAttribute('name') || '')
                      + ' ' + (el.getAttribute('id') || '')
                const id = el.getAttribute('id')
                if (id) {
                    try {
                        const l = document.querySelector('label[for="' + CSS.escape(id) + '"]')
                        if (l) t += ' ' + (l.textContent || '')
                    } catch (e) {}
                }
                const wrap = el.closest('label')
                if (wrap) t += ' ' + (wrap.textContent || '')
                let p = el.parentElement
                for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
                    if ([...p.querySelectorAll(SEL)].filter(vis).length !== 1) break
                    t += ' ' + (p.textContent || '')
                }
                return t.toLowerCase()
            }
            // Belt and braces on top of isMain(): the box the SITE presents as the main
            // prompt is the one with Clear and Sample above it. Never lengthen that,
            // whatever it happens to be labelled.
            const looksLikeMainPrompt = el => {
                let p = el.parentElement
                for (let i = 0; i < 5 && p; i++, p = p.parentElement) {
                    if ([...p.querySelectorAll(SEL)].filter(vis).length !== 1) return false
                    const t = (p.innerText || '').toLowerCase()
                    if (t.includes('clear') && t.includes('sample')) return true
                }
                return false
            }
            // Spoken-script wording only. 'prompt' is excluded on purpose: a prompt
            // describes the shot, it is not read out.
            const SPOKEN = /(text input|spoken|speech|script|dialogue|narration|say this|what to say|voice ?over|subtitle|caption text)/
            document.querySelectorAll('[data-otoy-spoken]').forEach(e => e.removeAttribute('data-otoy-spoken'))
            for (const el of [...document.querySelectorAll(SEL)].filter(vis)) {
                if (isMain(el) || looksLikeMainPrompt(el)) continue
                if (!SPOKEN.test(near(el))) continue
                if ((el.value || '').length >= minChars) continue   // already long enough
                el.setAttribute('data-otoy-spoken', '1')
                return (el.getAttribute('aria-label') || el.getAttribute('placeholder')
                        || 'spoken text').slice(0, 40)
            }
            return false
        }"""), {"text": text, "minChars": target_chars, "main": main})
        if did:
            loc = page.locator('[data-otoy-spoken="1"]').first
            before_len = len(await loc.input_value() or '')
            await loc.fill(text)                      # real typing, so React registers it
            landed = await loc.input_value()
            await page.evaluate(
                """() => document.querySelectorAll('[data-otoy-spoken]')"""
                """.forEach(e => e.removeAttribute('data-otoy-spoken'))""")
            # The field has a MAXIMUM, and hitting it is a success, not a failure.
            #
            # This box caps at 1000 characters. Asking for 1162 and getting 1000 was being
            # reported as "would not hold the longer text" and treated as no fix at all — so
            # the run announced that nothing could be changed while a thousand characters of
            # speech sat in the box. What matters is whether it GREW, not whether it reached
            # a number we invented.
            landed_len = len(landed or '')
            if landed_len <= (before_len or 0):
                print(f"  self-heal: '{did}' did not get any longer "
                      f"({landed_len} characters, was {before_len}) — it may be read-only")
                return False
            if landed_len < target_chars:
                print(f"  self-heal: '{did}' caps at {landed_len} characters "
                      f"(asked for {target_chars}) — using its maximum")
            print(f"  self-heal: audio too short → lengthened '{did}' from {before_len} to "
                  f"{landed_len} characters, retrying")
            return True
    except Exception as _e:
        print(f"  self-heal: could not lengthen the spoken text ({_e})")
    return False

# WHICH VALUES DOES THIS REJECTION ACTUALLY ALLOW?
#
# Returns the list of options the message names, or an empty list when it names none. Pure text
# work — no page, no awaits — which is why it can be read and tested on its own.
#
# THE SITE SAYS THIS FOUR DIFFERENT WAYS for the same underlying problem, and each shape here
# is one that was seen in a real failure:
#   quoted values     "Please choose 'jpeg' or 'png' for your output"
#   a comma list      "Please choose from: Aaron, Abigail, Adam…"
#   a single example  "choose a different voice, like F5-TTS"
#   an anchored tail  the allowed set trailing a recognised phrase
#
# ALL-NUMERIC RESULTS ARE THROWN AWAY DELIBERATELY. "8, 16, 24" is a discrete NUMBER constraint
# — frame counts, step counts — and belongs to the number-field healing, not the dropdown
# healing. Treating it as an enum sets a text field to "16" and the model rejects it again for
# a different reason, which reads as the heal having failed rather than having misfired.
def _enum_options_from_error(e, error_text):

    # B) INVALID ENUM CHOICE — the error names allowed values, EITHER as a
    #    comma list ("Please choose from: Aaron, Abigail, …") OR as a single
    #    example ("choose a different voice, like F5-TTS"). Set the offending
    #    field to an allowed value.
    opts = []
    # B0) QUOTED VALUES, taken directly. When the site quotes its options — "Please choose
    #     'jpeg' or 'png' for your output", 'Allowed values are "512x512" or "1024x1024"' —
    #     the quotes ARE the signal, and they are far more reliable than trying to find the
    #     end of a list inside prose. The phrase-based passes below kept only the first
    #     option here ("'png' for your output" contains spaces, so it was discarded) and
    #     found nothing at all in the second message.
    #
    #     Deliberately strict: identifier-shaped, no spaces, sane length. A quoted phrase in
    #     an unrelated sentence must not be mistaken for an enum value, because setting a
    #     field to a wrong value is worse than not healing.
    if re.search(r'(?:choose|select|pick|use|allowed|valid|supported|must be|expected)',
                 error_text, re.I):
        _quoted = re.findall(r'[\'"‘“]([A-Za-z0-9][A-Za-z0-9_.:\-]{0,38})'
                             r'[\'"’”]', error_text)
        if len(_quoted) >= 1:
            opts = [q for q in dict.fromkeys(_quoted) if q.lower() not in ('null', 'none')]

    # B1) comma/"or" list after choose/select/from/allowed/etc.
    # THE VALUE MAY BE QUOTED. This required the captured text to begin with a letter or
    # digit, so "Please choose 'jpeg' or 'png' for your output" did not match AT ALL — the
    # apostrophe stopped it dead, the whole branch was skipped, and Qwen image
    # (Edit Plus : LoRA Multi-Angle) failed every attempt with the site naming both valid
    # answers in the message. Quoting is how this site states enum values, so accepting a
    # leading quote is not an edge case.
    #
    # EVERY ANCHOR IS TRIED, NOT JUST THE FIRST. Two ways one match was the wrong one:
    #
    #   "To USE transparent backgrounds, please CHOOSE WebP or PNG as your output format."
    # The first anchor is the "use" in "To use", eight words before the real list, and the
    # options came out as ['PNG'] — one of the two answers the site had just given us.
    # Observed live on GPT Image 1 (Edit): three identical attempts.
    #
    #   "Allowed values are mp4, mov or webm when uploading a clip."
    # `allowed[^:]*` is greedy, so it ate the entire sentence and left the capture with a
    # fragment holding no list at all — nothing was extracted from a message that names
    # three valid values.
    #
    # So: walk the anchors, score what each yields, and keep the best. A tail naming TWO
    # options is worth more than one naming a single option, which is worth more than
    # nothing — and that ordering is what picks "choose" over the incidental "use".
    # The keyword and the tail are matched SEPARATELY, and that is not a style choice. As
    # one expression, the first anchor's capture runs to the end of the sentence — so
    # finditer resumes past it and every LATER anchor is inside the text already consumed.
    # In "To use transparent backgrounds, please choose WebP or PNG as your output format"
    # the real anchor is that second verb, and it was never seen: the only tail considered
    # was the one starting at "use", which yields ['PNG'] — one of the two answers the site
    # had just given us. Finding keywords first means every anchor gets a turn.
    _ANCHOR_WORD = re.compile(
        r'(?:choose|select|pick|use|available options?|allowed(?:\s+values?)?)', re.I)
    _ANCHOR_TAIL = re.compile(r'\s*(?:from|are|is|:)?\s*:?\s*'
                              r'([A-Za-z0-9\'"‘“][^.]{3,200})')

    def _options_from(tail):
        """Identifier-shaped values out of one candidate tail, or []."""
        if ',' not in tail and ' or ' not in tail:
            return []
        # CUT THE SENTENCE OFF AFTER THE OPTIONS. The site routinely names the values and
        # then keeps talking — "WebP or PNG as your output format" — and splitting the
        # whole tail leaves the last option glued to the prose, where the space filter
        # below silently throws it away. These words only introduce a trailing clause; an
        # enum value on this site is identifier-shaped and never contains one.
        head = re.split(r'\s+(?:as|for|to|in|when|instead|rather)\s+', tail, maxsplit=1)[0]
        out = [o.strip().strip("'\"") for o in re.split(r',| or | and ', head) if o.strip()]
        # drop connective/instruction fragments ("a different voice", "to
        # continue") — real enum values are short and word/id-like, not prose.
        return [o for o in out if 1 <= len(o) <= 40
                and not o.lower().startswith(('http', 'try', 'ensure', 'to ', 'a ', 'an ', 'the '))
                and ' ' not in o.strip()]

    _best = []
    for _w in _ANCHOR_WORD.finditer(error_text):
        _t = _ANCHOR_TAIL.match(error_text, _w.end())
        if not _t:
            continue
        _got = _options_from(_t.group(1))
        if len(_got) > len(_best):
            _best = _got
    # QUOTED VALUES OUTRANK A LIST DUG OUT OF PROSE, and this assignment did not know that.
    #
    # B0 above says it in its own comment — the quotes ARE the signal, "far more reliable
    # than trying to find the end of a list inside prose" — and then this line replaced its
    # answer with the prose one whenever the prose one was longer. Smart Resize, live on
    # 2026-08-26:
    #
    #     "The image dimensions you entered are incorrect. Please use the format
    #      'WIDTHxHEIGHT', such as '1920x1080'."
    #
    # B0 read ['WIDTHxHEIGHT', '1920x1080'] — both of the site's own quoted tokens. The
    # anchor walk then read the tail after "use", split it on the comma, and produced
    # ['such']. That is what went into the box, three attempts running, and the site said
    # the same thing back each time.
    #
    # B2 below was already gated this way. This one was not, and the gap is the whole bug:
    # the strongest signal was computed first and then discarded.
    if _best and not opts:
        opts = _best
    # B2) single example — "like F5-TTS" / "such as en-US" / "e.g. Aaron".
    #     Covers phrasings that give ONE valid value instead of a full list
    #     (F5 TTS: "no longer supported. Please choose a different voice,
    #     like F5-TTS, to continue.").
    if not opts:
        # single example / directive value — "like F5-TTS", "such as en-US",
        # "switch to F5-TTS", "please use aaron". The token must look like an
        # identifier (starts alphanumeric); this avoids grabbing a stray
        # ordinary word after "use".
        ex = re.search(r'(?:like|such as|e\.?g\.?,?|for example,?|switch to|switch back to|please use|use)\s+([A-Za-z0-9][A-Za-z0-9._-]{1,39})', error_text, re.I)
        if ex:
            opts = [ex.group(1).strip().strip("'\".,")]
    # all-numeric options are a discrete-NUMBER constraint (frames, steps,
    # etc.), not a text enum — hand those to case C below, not the
    # combobox/text-field logic here.
    if opts and all(re.fullmatch(r'\d+', o) for o in opts):
        opts = []
    return opts

def numbers_the_message_offers(error_text):
    """The values the site says it will accept, read out of its own words. [] if it names none.

    A PURE FUNCTION, ON PURPOSE. This reading is the part that keeps having to grow — the same
    rule has now arrived worded three different ways — and a suite that re-derives the patterns
    from the source is testing its own copy of them. Here it can be called directly.

    THE ORDER IS THE WHOLE POINT, not the alternation:

      1. WORKED EXAMPLES win outright. "6 plus a multiple of 12 (e.g., 18, 30, 42)" states a rule
         as arithmetic, which cannot be read off a sentence reliably, and then hands over three
         values it will accept. Anything the site offers as an example is by definition legal.
      2. INSTRUCTIONS next — "choose 81 or 85", "valid values: 20, 30, 40".
      3. "<setting> of <value>" LAST, and only for named settings. HeyGen restated its speed
         limit as "a video speed of 1.5 or less", with no "such as" anywhere. Allowing "of" in
         one flat alternation reads Krea's "a multiple OF 12" as the answer 12 — a frame count
         the site refuses — so it has to lose to the examples rather than compete with them.
         Naming the settings keeps "a total of 4 images" out.

    Decimals are carried through as decimals: a 0.1-step field rounded to a whole number either
    changes what is being tested or repeats the rejection.
    """
    # "OR" SEPARATES TWO VALUES AS OFTEN AS A COMMA DOES, and only the comma was allowed. The
    # docstring's own example of an instruction is "choose 81 or 85", and this read [81] from
    # it — so of a pair the site named, one was offered and the other was never tried at all.
    # Harmless where both work and silent where only the second does. A trailing "or less" is
    # unaffected: the alternation needs a DIGIT after the "or", and "less" is not one.
    _nums = r'\s*[:,]?\s*(\d+(?:\.\d+)?(?:(?:[,\s]+|\s+or\s+)\d+(?:\.\d+)?)*)'
    # 4. AN IMPERATIVE CEILING, LAST, and never for a length in time. "Please shorten it to 241
    #    frames or less" states the cure as plainly as a sentence can and matched none of the
    #    three above — there is no example, no "choose", and no "<setting> of" — so AI Avatar
    #    spent all three attempts resending the same frame count.
    #
    #    THE UNITS ARE NAMED, AND SECONDS ARE NOT AMONG THEM. "Shorten it to 6 seconds or less"
    #    is the same sentence about a different thing: the cure there is to trim the file we
    #    uploaded, which _parse_media_duration already reads and this must not pre-empt. The
    #    docstring above says durations have their own parser; this keeps out of its way by
    #    listing the units it will answer for rather than by excluding the one it must not.
    _units = (r'\s*(?:frames?|steps?|characters?|chars?|words?|tokens?|images?|items?'
              r'|iterations?|layers?|points?|colou?rs?|faces?|vertices)\b')
    m = (re.search(r'(?:such as|e\.?g\.?|for example|like)' + _nums, error_text, re.I)
         or re.search(r'(?:choose|use|valid[^0-9]{0,25})' + _nums, error_text, re.I)
         or re.search(r'(?:speed|rate|scale|duration|length|value|size)\s+of' + _nums,
                      error_text, re.I)
         or re.search(r'\b(?:shorten|reduce|lower|limit|trim|keep|cut)\b[^.]{0,40}?\bto\s+'
                      r'(\d+(?:\.\d+)?)' + _units, error_text, re.I)
         or re.search(r'\bno more than\s+(\d+(?:\.\d+)?)' + _units, error_text, re.I))
    if not m:
        return []
    out = [float(n) for n in re.findall(r'\d+(?:\.\d+)?', m.group(1))]
    return [int(n) if n == int(n) else n for n in out]


async def _put_a_number_on(page, subj, target, nums):
    """Write `target` into whichever control the field called `subj` turns out to be.

    ONE SETTER, TWO REASONS TO CALL IT. This was written for the case where the site
    rejects a number AND says which values it would accept — the cure written in the
    complaint. It is now also called when the site names a field and says nothing else,
    where the value to write comes from the field's own declared default instead.

    The value can live in several shapes, tried in order of how confidently the RIGHT
    control can be identified — slider, then dropdown or button group, then a number box
    NEAR the subject word and never a blind numeric grab, which once wrote into the seed
    field (the one numeric input that always has a value) and corrupted it while doing
    nothing for the real field.

    `nums` is the set of values the site offered, used only by the dropdown fallback so it
    can try any of them; pass [target] when there is only the one.

    Returns a short description of what it did, or a falsy value if nothing took."""
    did = await page.evaluate(with_slot_stop(r"""(args) => {
        const {val, subj} = args;
        VIS_DECL
        const near = el => { let p=el, t=''; for(let i=0;i<8&&p;i++){t+=' '+(p.getAttribute&&p.getAttribute('aria-label')||'')+' '+(p.textContent||''); p=p.parentElement;} return t.toLowerCase(); };
        const inRange = (mn,mx) => !isNaN(mn)&&!isNaN(mx)&&val>=mn&&val<=mx;
        // 1a) native range input whose range contains the value
        const ranges = Array.from(document.querySelectorAll('input[type=range]')).filter(vis);
        let t = ranges.find(s => inRange(parseFloat(s.min),parseFloat(s.max)) && (!subj||near(s).includes(subj)))
              || ranges.find(s => inRange(parseFloat(s.min),parseFloat(s.max)));
        if (t) {
            const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
            setter.call(t, String(val));
            t.dispatchEvent(new Event('input',{bubbles:true})); t.dispatchEvent(new Event('change',{bubbles:true}));
            return 'slider:'+val;
        }
        // 1b) Radix [role=slider] whose aria range contains the value
        const rs = Array.from(document.querySelectorAll('[role=slider]')).filter(vis);
        let r = rs.find(s => inRange(parseFloat(s.getAttribute('aria-valuemin')),parseFloat(s.getAttribute('aria-valuemax'))) && (!subj||near(s).includes(subj)))
              || rs.find(s => inRange(parseFloat(s.getAttribute('aria-valuemin')),parseFloat(s.getAttribute('aria-valuemax'))));
        if (r) {
            r.focus();
            const mn = parseFloat(r.getAttribute('aria-valuemin'));
            const cur = parseFloat(r.getAttribute('aria-valuenow')); const from = isNaN(cur)?mn:cur;
            // Same bug, same cure — see _set_radix_slider. This branch handles any
            // "use 81 or 85"-style rejection, so EVERY model with a Radix slider was
            // affected, not just the one that was reported.
            document.querySelectorAll('[data-otoy-slider]').forEach(
                e => e.removeAttribute('data-otoy-slider'));
            r.setAttribute('data-otoy-slider', '1');
            return 'radix-needs-real-input';
        }
        return false;
    }"""), {"val": target, "subj": subj})
    if did == 'radix-needs-real-input':
        _landed = await _set_radix_slider(page, target)
        did = f'radix-slider:{_landed:g}' if _landed is not None else False
    if not did:
        did = await _set_enum_field(page, subj, [str(n) for n in nums])
    if not did:
        did = await page.evaluate(with_slot_stop(r"""(args) => {
            const {val, subj} = args;
            VIS_DECL
            const near = el => { let p=el, t=''; for(let i=0;i<5&&p;i++){t+=' '+(p.textContent||''); if(p.getAttribute) t+=' '+(p.getAttribute('aria-label')||''); p=p.parentElement;} return t.toLowerCase(); };
            // NEAR-SUBJECT ONLY, and never the seed — a blind numeric
            // grab corrupted the seed field before.
            const cands = Array.from(document.querySelectorAll('input[type=number],input[type=text],input:not([type])'))
                .filter(i => vis(i) && !/seed/i.test((i.getAttribute('aria-label')||'')+' '+(i.placeholder||'')));
            let t = subj ? cands.find(i => near(i).includes(subj)) : null;
            if (!t) return false;
            const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
            setter.call(t, String(val));
            t.dispatchEvent(new Event('input',{bubbles:true})); t.dispatchEvent(new Event('change',{bubbles:true}));
            return 'number:'+val;
        }"""), {"val": target, "subj": subj})
    return did


async def _heal_a_number_the_error_names(page, e, error_text):
    """The site rejected a numeric setting AND said which values it would accept.

    The most valuable kind of rejection there is: the cure is written in the complaint. Reads
    the numbers the message offers, picks one that fits, and sets the field — a dropdown, a
    button group or a slider, whichever that field turns out to be.

    Returns True if a value was set; falsy if the message named no usable number, so the caller
    falls through to the branches that guess.
    """
    # THE EXAMPLES ARE OFTEN THE ONLY USABLE PART OF THE MESSAGE. Krea - Wan states its rule as
    # arithmetic — "a number of frames that is 6 plus a multiple of 12 (e.g., 18, 30, 42)" — and
    # a rule stated as arithmetic cannot be read off a sentence reliably. The worked examples
    # beside it can, and any example the site offers is by definition a value it accepts. So the
    # examples are read as the answer rather than as decoration, which also covers every other
    # model that words a constraint as a formula instead of a list.
    # AND THE NUMBER IS NOT ALWAYS A WHOLE ONE. HeyGen Avatar 3 and 4 were failing on
    #
    #     The speech speed you selected is too fast. Please choose a slower speed, such as
    #     1.5 or less, for better clarity.
    #
    # which states the cure outright — and was unreadable twice over: the number pattern needed
    # two digits, so "1.5" was not a number, and "speed" was not on the list of things a number
    # can be about. Both are now, and a decimal is carried through as a decimal: this control is
    # a 0.1-step field, so rounding the cure to 1 or 2 would either change the test or repeat
    # the rejection. Nine of the twelve failures in the last run were this shape of message —
    # a site that says exactly what it wants and is not being listened to.
    #
    # AND THE SAME RULE ARRIVES WORDED THREE WAYS, so it is asked three times IN ORDER. HeyGen
    # restated its speed limit as "Please choose a video speed of 1.5 or less" — no "such as" at
    # all, the value simply following "of" — and the pattern above missed it entirely.
    #
    # THE ORDER IS THE WHOLE POINT. Allowing "of" in one flat alternation reads "a number of
    # frames that is 6 plus a multiple OF 12" as the answer 12, which is not a valid frame count
    # and is not what that sentence offers — its worked examples are. So examples win outright,
    # instructions come next, and "<setting> of <value>" is the last resort, with the settings it
    # will accept named explicitly. "A total of 4 images" matches none of them.
    m = numbers_the_message_offers(error_text)
    # PLURALS COUNT TOO. "Values between 18 and 162 are accepted" is the site's own house style
    # and the singular-only list could not see it — the word that says what the number is about
    # is usually plural precisely because a range is being described.
    if m and re.search(r'\b(frames?|steps?|seconds?|durations?|counts?|values?|numbers?'
                       r'|speeds?|rates?|scales?)\b', e):
        nums = list(m)
        subj = ''
        sn = re.search(r'\b(?:number of\s+)?(frames?|steps?|duration|seconds?|speed|rate|scale)\b', e)
        if sn:
            subj = sn.group(1).rstrip('s')
        else:
            # THE SITE OFTEN NAMES THE FIELD IN QUOTES, and that is a better subject than any
            # word list can be. Verbatim, from Patina - Material:
            #
            #     The 'Tile Stride' value needs to be an even number (like 2, 4, or 6).
            #
            # "value" is enough to say that a number is being discussed and says nothing about
            # WHICH one — which matters, because a subject-less search is the thing that once
            # wrote into the SEED field, the one numeric input that always has a value. A quoted
            # name is the site telling us exactly which label to look for.
            qn = re.search(r"['\"‘“]([A-Za-z][A-Za-z0-9 _-]{2,39})['\"’”]",
                           error_text)
            if qn:
                subj = qn.group(1).strip().lower()
        if nums:
            # The value can live in several shapes. Try them in order of how
            # confidently we can identify the RIGHT control:
            #   1. SLIDER (native input[type=range] or Radix [role=slider]) —
            #      Wan Effects' "Num Frames" is a slider, not a number box.
            #      Disambiguate from other sliders (e.g. FPS 5-24) by which
            #      slider's [min,max] actually CONTAINS the target value — 81
            #      is inside Num Frames (81-100) but not FPS. This needs no
            #      exact label and can't grab the wrong slider.
            #   2. DROPDOWN / button-group ("choose either 81 or 85").
            #   3. NUMBER input NEAR the subject word only — never a blind
            #      "any numeric input", which previously grabbed the SEED
            #      field (the one numeric input that always has a value) and
            #      corrupted it while doing nothing for the real field.
            target = nums[0]
            did = await _put_a_number_on(page, subj, target, nums)
            if did:
                print(f"  self-heal: invalid {subj or 'number'} → set to a valid value ({target}) [{did}], retrying")
                # AND WHEN THE COMPLAINT WAS "TOO HIGH", REMEMBER THE CEILING. Setting the
                # control is only half a repair: the randomising sweep re-rolls this field on
                # the NEXT attempt and nothing stops it rolling higher than the value that was
                # just refused. That is how Clarity Ai - Crystal Upscaler went 7.9 -> 14 ->
                # 36.7 across three attempts of one run, each worse than the last, and FlashVSR
                # (Upscale) reaches the same place through this branch instead: "The upscale
                # factor you entered is too high. Please choose a smaller value (e.g., 2x or
                # 4x)" is read correctly here, set correctly, and then rolled away again.
                #
                # Only for a stated ceiling. "Choose 81 or 85 frames" names a set, not a bound,
                # and capping a field at 81 because the site listed it first would quietly stop
                # the run ever exercising 85.
                if subj and re.search(r'too (?:high|large|big|many)|smaller value|lower value'
                                      r'|reduce|too much', e):
                    try:
                        _save_learned_constraint(RUN.model_name, subj, {'max': target})
                    except Exception:
                        pass
                return True

    # THE SITE NAMED A FIELD AND A BOUND, IN ITS OWN ORDINARY WORDS. The branch above needs
    # the message to OFFER numbers in one of a few shapes ("such as 5", "choose 5"); the
    # site more often states a rule instead — "The guidance scale must be 5 or less" — and
    # that is precisely what the learner already parses for the next run. Reading it here
    # too means the SAME attempt can be saved: Bria - Fibo (Edit) spent six attempts across
    # two runs being told the same sentence (2026-08-26), and the field was on the page the
    # whole time. One parser, two moments.
    try:
        # NOT WHEN A SPECIALISED CURE OWNS THIS MESSAGE. "Your audio is too short for the
        # number of frames you requested" is about the FILE and the spoken line, and the
        # avatar cure below knows how to lengthen both; a generic "set the named number"
        # would steal it and set a slider instead (caught by test_audio_too_short_heal while
        # this was being written). A message that talks about a clip is not a message about
        # a numeric field, however many numbers it contains.
        _about_media = _heal_means('about_a_file', e) or re.search(
            r'\b(audio|video|clip|footage|soundtrack|recording)\b', e)
        _stated = None if _about_media else the_rule_the_site_stated(error_text)
        if _stated:
            _fld, _rule = _stated
            # A NAME THAT TRAILS OFF INTO THE SENTENCE IS NOT A FIELD NAME.
            _fld = re.sub(r'\s+(you|we|they|it|is|are|was|were)$', '', str(_fld).strip(),
                          flags=re.I)
            if len(_fld) < 3:
                _stated = None
        if _stated:
            _lo, _hi = _rule.get("min"), _rule.get("max")
            if _lo is not None or _hi is not None:
                _target = _hi if _hi is not None else _lo
                if _lo is not None and _hi is not None:
                    _target = _lo + (_hi - _lo) / 2.0
                _target = int(_target) if float(_target).is_integer() else round(float(_target), 2)
                _did = await _put_a_number_on(page, _fld, _target, [_target])
                if _did:
                    print(f"  self-heal: the site stated a limit for {_fld!r} → set it to "
                          f"{_target} [{_did}], retrying")
                    return True
    except Exception:
        pass

def the_field_the_message_names(error_text):
    """The field a rejection blames, when blaming it is all the message does.

    "Invalid form configuration. Validation failed for field \"Strength\"" says which control
    is wrong and nothing whatsoever about what would be right — no acceptable value, no range,
    no list to choose from. Every other repair here reads the cure out of the complaint, so all
    of them look at this and correctly decline.

    Returns the field name, or '' when the message is not of this shape. Deliberately narrow:
    it wants the word "field" followed by a name, which is the site's own house style for this
    rejection, rather than any quoted phrase anywhere in any sentence.
    """
    m = (re.search(r'\bfield\s*[:\-]?\s*[\'"\u2018\u201c]([A-Za-z][A-Za-z0-9 _./-]{1,39})'
                   r'[\'"\u2019\u201d]', error_text or '')
         or re.search(r'\bfield\s*[:\-]?\s+([A-Za-z][A-Za-z0-9 _./-]{1,39}?)\s*$',
                      (error_text or '').strip()))
    return (m.group(1).strip() if m else '')


def the_value_the_site_itself_suggests(field_name):
    """What that field's own schema says it should be, or None.

    THE ONE VALUE WE KNOW IS ACCEPTABLE. The site publishes a default for its own controls, and
    a default is by definition a value the site is willing to receive — so when the rejection
    offers nothing, the schema does. That is not guessing: it is asking the same source that
    just refused us.

    Matched on the schema's title first and its key second, both loosened the way the site's own
    labels differ from its keys ("Tile Stride" against tile_stride). Returns None rather than a
    guess when the field is not found or has no default, because writing an invented value into
    a control the site is already unhappy about is worse than letting it fail visibly.
    """
    schema = schema_for(RUN.platform_name or RUN.model_name) or {}
    props = schema.get('properties') or {}
    if not props:
        return None
    def flat(x):
        return re.sub(r'[^a-z0-9]', '', str(x).lower())
    want = flat(field_name)
    if not want:
        return None
    _model = RUN.platform_name or RUN.model_name
    for key, spec in props.items():
        if not isinstance(spec, dict):
            continue
        # THE HEADING THE PAGE SHOWS COUNTS TOO. The name reaching this function came off the
        # page or out of a refusal, and where the page heads a field differently from the schema
        # ("Image Files" for `image_urls`) neither the title nor the key can match it.
        if (flat(spec.get('title') or '') == want or flat(key) == want
                or flat(the_label_the_site_shows_for(_model, key)) == want):
            d = spec.get('default')
            return d if d is not None else None
    return None


_A_THING_IT_COULD_NOT_FETCH = re.compile(
    r"\b(?:could\s*n[o']t|cannot|can\s*not|unable\s+to|failed\s+to)\s+"
    r"(?:download|fetch|load|retrieve|find|use|open|access)\s+"
    r"(?:the|your|this)?\s*([a-z][a-z ]{1,24}?)\s*"
    r"(?:you\s+(?:selected|chose|provided|supplied|gave)|file|path|url|\.|,|$)", re.I)


# THE LINK FORM: Path becomes the full URL, Weight Name empties. The mirror image of what
# _open_optional_lora_group writes; see the heal below for which variant wants which.
_LORA_URL_FORM_JS = r"""(url) => {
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
    const put = (el, v) => {
        const proto = el.tagName === 'TEXTAREA'
            ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
        el.focus();
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, v);
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        el.blur();
    };
    let n = 0;
    for (const el of document.querySelectorAll('textarea,input[type=text],input:not([type])')) {
        if (!vis(el)) continue;
        const h = head(el).trim();
        if (/^path/i.test(h)) { put(el, url); n++; }
        else if (/^weight\s*name/i.test(h) && (el.value || '').trim()) { put(el, ''); }
    }
    return n;
}"""


_WANTS_A_LINK_NOT_A_REPO = re.compile(
    r"publicly available http\(?s\)?\s*link|must be a (?:valid )?(?:web address|url|http)",
    re.I)


async def _heal_a_lora_that_wants_the_url_form(page, error_text):
    """This variant wants the LINK form, not the repository form. Give it the link.

    THE SITE TAKES A LORA TWO WAYS AND NOT EVERY MODEL TAKES BOTH — established by the owner
    filling the form by hand, and then measured across the family:

        LTX 2.3 : 22B (LoRA) [V2V] / [Distilled] LoRA [V2V]   repo id + weight name  ✓
        LTX v2.3 - [Quality] Inpaint LoRA                     "We could not access your LoRA
                                                               file. Please ensure it's a
                                                               publicly available HTTP(S) link"

    The app sends the repository pair because that is the form proven on the harder V2V case.
    Where a variant refuses it, the site says so in its own words and names the alternative —
    so this reads the refusal rather than guessing, swaps Path back to the full URL, empties
    Weight Name (which has nothing to name once the path is the file), and remembers the
    choice so the next run starts in the right form.
    """
    if not _WANTS_A_LINK_NOT_A_REPO.search(error_text or ""):
        return False
    url = _lora_url_for_current_model()
    if not url or not str(url).lower().startswith("http"):
        return False
    try:
        did = await page.evaluate(with_slot_stop(_LORA_URL_FORM_JS), url)
    except Exception:
        return False
    if not did:
        return False
    _save_learned_constraint(RUN.model_name, "lora path form", {"accepts": ["url"]})
    print("  self-heal: this variant wants the LINK form, not the repository one — Path is "
          "the full URL now and Weight Name is empty, and that is remembered for next time")
    return True


async def _heal_a_named_choice_the_site_could_not_fetch(page, error_text):
    """A link we pasted did not come down — and this field publishes NAMES instead.

    "We couldn't download the font you selected. Please check that the font path is correct
    and try again."  Auto caption, reported live 2026-09-03, with the answer sitting in the
    field's own tooltip the whole time:

        "Font for generated captions. Choose one in 'Arial','Standard','Garamond',
         'Times New Roman','Georgia', or pass a url to a .ttf file"

    Five answers that cannot fail to download, and one that can. The fill side no longer
    reaches for the link (a box publishing named answers is not a media field), but this is the
    half the owner asked for: the site says what went wrong, the tooltip says what would work,
    and nothing joined the two.

    GENERAL BY CONSTRUCTION rather than a font rule — it reads whatever noun the sentence
    complains about, finds the field of that name, and uses that field's OWN published names.
    A field that publishes none is left alone, so this can only ever swap a link for a value
    the site itself offered.
    """
    m = _A_THING_IT_COULD_NOT_FETCH.search(error_text or "")
    if not m:
        return False
    noun = (m.group(1) or "").strip()
    if not noun:
        return False
    model = RUN.platform_name or RUN.model_name
    names = the_names_a_field_offers(model, noun)
    if not names:
        return False
    want = random.choice(names)
    # The site's own heading for that field where it has one — `txt_font` publishes the title
    # "Txt Font" and the page shows "TXT FONT", and the noun in the sentence is just "font".
    label = the_label_the_site_shows_for(model, noun) or noun
    if await type_into_the_box_under_the_label(page, label, want):
        print(f"  self-heal: the site could not download the {noun} we gave it → its own "
              f"tooltip offers {names}, so {want!r} went in instead (a name needs no fetching)")
        return True
    print(f"  self-heal: the site could not download the {noun} we gave it and its tooltip "
          f"offers {names}, but no box headed {label!r} could be found to put one in")
    return False


async def _heal_a_field_the_site_would_only_name(page, error_text):
    """The site named a field and told us nothing else — put it back to its own default.

    WHY THIS WAS MISSING. Every other branch reads the cure out of the complaint: a list to
    choose from, a number the message offers, a size it states. This rejection has none of
    that. Patina - Material failed with

        Invalid form configuration. Validation failed for field "Strength"

    and nothing healed it, because there was nothing in the sentence to heal it WITH — so the
    same model failed the same way on every attempt, and the run reported a mystery.

    The answer is not in the message; it is in the schema. That field is published as
    "from undefined to 1, default 0.75" — the site never states a lower bound, so our own
    randomiser is free to pick a value the server will not take. Putting the control back to
    the site's declared default asks the same source that just refused us what it is willing to
    receive.

    LAST RESORT, ON PURPOSE. This runs after every branch that has real information, so a
    message that DOES say what it wants is still answered with what it asked for. It fires only
    when a field is named, the schema knows that field, and the schema states a default.
    """
    field = the_field_the_message_names(error_text)
    if not field:
        return False
    want = the_value_the_site_itself_suggests(field)
    if want is None:
        print(f"  self-heal: the site blamed '{field}' and said nothing else, and its schema "
              f"states no default — leaving it to fail, which is worth showing the web team")
        return False
    subj = field.strip().lower()
    if isinstance(want, bool):
        return False              # a switch is the prerequisite pass's job, not this one
    if isinstance(want, (int, float)):
        did = await _put_a_number_on(page, subj, want, [want])
    else:
        did = await _set_enum_field(page, subj, [str(want)])
    if not did:
        print(f"  self-heal: the site blamed '{field}' and its default is {want!r}, but that "
              f"control could not be found on the page")
        return False
    print(f"  self-heal: the site blamed '{field}' without saying what it wanted → put it back "
          f"to the default it publishes ({want!r}) [{did}], retrying")
    _save_learned_constraint(RUN.model_name or '', field, {'safe_value': want})
    return True


def _minus_what_another_field_rules_out(opts, subj):
    """Drop the offered values that a partner field on this same form makes illegal.

    THE THIRD PASS THAT SETS ONE CONTROL, and the third to need telling. Hi3D (Multi-view): the
    fill narrowed Resolution correctly to ['1536pro'], the site then refused for its own reasons,
    and this branch read the six values out of the refusal — the site lists the WHOLE enum when
    it complains — and set 1536, which is legal for v1.5/v2.0 and refused for the v2.1 the form
    was pinned to. Three attempts, each one undoing the right answer.

    A refusal says what a field accepts in general. It cannot know what the rest of the form has
    been set to. The schema can.

    Its own function because inlining it pushed _the_repair_this_message_asks_for past two hundred lines, and
    that ratchet may only ever come down. Returns the list unchanged when no rule governs it.
    """
    # The options go too: where the refusal's wording matches no control ("a valid image size"
    # against a box headed "Resolution"), the values it listed are what identify the field.
    governed = _values_a_partner_allows(RUN.platform_name or RUN.model_name, subj, opts)
    if not governed or not opts:
        return opts
    keep = [o for o in opts if str(o) in {str(v) for v in governed}]
    if not keep or len(keep) >= len(opts):
        return opts
    print(f"  self-heal: another field on this form rules out "
          f"{sorted(set(map(str, opts)) - set(map(str, keep)))} — choosing from {keep}")
    return keep


def _mk_parse_duration_cap(error_text):
    """The 'N seconds or less' cap a rejection states, or None if it isn't one.

    Reuses the same sentence parser the tooltips and schema descriptions go through, so a cap
    is read the same way wherever the site writes it. Guarded on 'at least', because a message
    can name a floor and a ceiling in one breath and only the too-long complaint belongs here.
    """
    text = error_text or ''
    if re.search(r'\bat least\b|\btoo short\b', text, re.I):
        return None
    try:
        rng = _parse_media_duration(text)
    except Exception:
        return None
    return (rng or (None, None))[1]


# A SIZE MULTIPLIER, AND NEVER A GUIDANCE SCALE. "Scale" on its own is the most overloaded word
# on these forms — guidance scale, noise scale, cfg scale are all common and none of them makes
# the output any bigger — so bare "scale" is deliberately not enough. Reducing a guidance scale
# to answer a size complaint would leave the size exactly as it was and quietly change what the
# run is testing, which is the worse of the two failures. The explicit forms cost a little
# coverage (ESRGAN heads its slider just "Scale") and are worth it.
_A_MULTIPLIER = re.compile(
    # NO TRAILING \b AFTER "upscale": an underscore is a word character, so \b never matches
    # between "upscale" and "_factor" — which is the raw key Chrono Edit (LoRA : Upscaler)
    # actually publishes, and the one model this was written for would have been missed.
    r'\bupscal(?:e|ing)|\bscal(?:e|ing)[ _-]?(?:factor|by)\b|\bmagnif|\bzoom\b', re.I)

# THE PATTERN THE TEST PROVES IS THE PATTERN THE PAGE RUNS. _A_MULTIPLIER was compiled here,
# pinned by tests/test_an_upscaler_asks_for_less.py, and read by nothing - the program below
# carried its own looser copy (no word boundaries), so the tested regex and the used regex were
# two. One source now, spliced in as a string (E16).
_READ_A_MULTIPLIER_JS = """() => {
    VIS_DECL
    const near = el => { let p = el, t = ''; for (let i = 0; i < 5 && p && p !== document.body; i++) {
        t += ' ' + (p.textContent || ''); if (p.getAttribute) t += ' ' + (p.getAttribute('aria-label') || '');
        p = p.parentElement; } return t.toLowerCase(); };
    const want = new RegExp(%s, 'i');
    for (const el of Array.from(document.querySelectorAll(
            'input[type=range],input[type=number],[role=slider]'))) {
        if (!vis(el)) continue;
        if (!want.test(near(el))) continue;
        const now = parseFloat(el.value !== undefined && el.value !== ''
                               ? el.value : el.getAttribute('aria-valuenow'));
        if (!isFinite(now)) continue;
        const lo = parseFloat(el.min !== undefined && el.min !== ''
                              ? el.min : el.getAttribute('aria-valuemin'));
        return {now: now, lo: isFinite(lo) ? lo : null,
                label: (near(el).match(/(up)?scal(e|ing)[ _-]?(factor|by)?/) || [''])[0].trim()};
    }
    return null;
}""" % json.dumps(_A_MULTIPLIER.pattern)


async def _reduce_a_multiplier_that_blew_the_size_limit(page, e):
    """The output was too big because we asked for too much magnification. Ask for less.

    Only for a complaint about SIZE — the caller has already established that — and only when
    this form actually carries a magnification control. Everything else falls through to the
    cures that treat the input file as the problem, which is right for every model that is not
    multiplying its input by a number we chose.

    HALVED RATHER THAN MINIMISED, because a run exists to exercise the model: dropping straight
    to 1x tests nothing an upscaler is for. Halving converges in a couple of attempts and leaves
    the value somewhere the model is actually doing work.

    AND THE CEILING IS REMEMBERED, which is the half that makes it stick. The randomising sweep
    re-rolls this slider on every attempt and would happily roll higher than the value just
    refused — that is how 7.9 became 36.7 across three attempts of one model. _constraints_for_model
    is already honoured when the sweep picks a number, so writing a max there is enough.
    """
    try:
        found = await page.evaluate(with_slot_stop(_READ_A_MULTIPLIER_JS))
    except Exception:
        return False
    if not found:
        return False
    try:
        now = float(found.get('now'))
    except (TypeError, ValueError):
        return False
    floor = found.get('lo')
    floor = float(floor) if isinstance(floor, (int, float)) else 1.0
    target = max(floor, round(now / 2.0, 2))
    if target >= now:                       # already at the bottom — nothing to give
        return False
    label = (found.get('label') or 'scale').strip() or 'scale'
    _save_learned_constraint(RUN.model_name, label, {'max': target})
    if await _put_a_number_on(page, label, target, [target]):
        print(f"  self-heal: the output was too big at {now}x — asked for {target}x instead "
              f"and remembered {target} as this model's ceiling")
        return True
    print(f"  self-heal: remembered {target} as the ceiling for '{label}' (was {now}) — the "
          f"control itself would not take the value, so the next attempt's roll is capped")
    return LEARNED


async def _heal_a_file_the_model_would_not_take(page, e):
    """The upload itself was the problem — too big, or too short. True if something was done.

    Both cures are LEARNED rather than applied to the page: the media picker acts on them from
    the very next attempt, so the retry stops repeating the same mistake instead of uploading
    another clip of the rejected length.

    Returns True when it healed something and falsy when the message was not about the file at
    all, so the caller simply tries the next branch.
    """

    # C2) AUDIO TOO SHORT FOR THE FRAMES ASKED FOR — "The audio is too short.
    #     Please provide audio that is at least 5.32 seconds long, or reduce the
    #     number of frames requested."
    #
    #     Squarely our fault, and the site names both cures. AI Avatar speaks the
    #     sentence typed into its text box and lip-syncs a video of that length: a
    #     short sentence (~3s of speech) with 133 frames requested cannot work. Branch
    #     C can't help — it only fires when the message offers valid NUMBERS ("such
    #     as 81, 85"), and this one offers a duration instead.
    #
    #     Take the site's own options in the order it gives them: lengthen what gets
    #     spoken (keeps the requested video length), and only if there's no such box
    #     to lengthen, shorten the video to fit the audio.
    # "TOO BRIEF" IS THE SAME COMPLAINT AS "TOO SHORT". Reported live on Wan v2.6 [T2V]:
    # "Your audio is too brief. Please use a file that is at least 3 seconds long to
    # ensure proper processing." This branch tested only for 'too short', so the message
    # did not match, the advice was discarded, and all three attempts uploaded a clip of
    # the same rejected length — which is word for word the failure this branch exists to
    # prevent. Matching on the number-bearing phrase as well means a fresh wording cannot
    # silently switch the healing off again.
    # THE UPLOAD IS TOO BIG FOR THIS MODEL — remember it and pick smaller next time.
    #
    # Checked before the too-short branch because the two can appear in one sentence:
    # 'too long or too high resolution' contains 'too long', which the length vocabulary
    # also matches. The size cure is the useful one here — there is no number to fit
    # against, only a direction — and the media picker acts on it from the very next
    # attempt, so the retry stops repeating the mistake.
    if _heal_means('too_big_for_model', e) and _heal_means('about_a_file', e):
        _mt = 'video' if _heal_means('video', e) else ('audio' if _heal_means('audio', e)
                                                       else 'image')
        # WHEN THE SITE NAMES THE NUMBER, act on the number. Luma Dream Machine - Ray 2 and
        # Ray 2 (Flash) each failed three attempts of the 20 August run to "The image you
        # uploaded is too large. Please resize it to be no more than 1920x1920 pixels and try
        # again." Preferring the smallest file in the pool — the only cure this branch had —
        # cannot answer that: three of the curated pools are 2048x2048 throughout, so the
        # smallest file is also too big and every retry sent another one.
        _side = _max_side_the_site_asked_for(e) if _mt == 'image' else None
        if _side:
            _learn_image_max_side(RUN.model_name, _side)
            _smaller = _image_within_max_side(_side)
            if _smaller and await _replace_image_in_slot(page, _smaller):
                print("  self-heal: the site takes pictures no larger than %dx%d — sent a copy "
                      "inside that limit (%s) and remembered the limit"
                      % (_side, _side, _os.path.basename(_smaller)))
                return True
        # AN UPSCALER'S OUTPUT IS TOO BIG BECAUSE OF THE MULTIPLIER, NOT THE FILE, and every
        # cure above answers the wrong question for one. Clarity Ai - Crystal Upscaler [V2V],
        # from the run of 2026-08-30, with the bodies we actually sent:
        #
        #     attempt 1   scale_factor 7.9
        #     attempt 2   scale_factor 14
        #     attempt 3   scale_factor 36.7
        #
        # against "the maximum supported resolution is 5K (5120x2880 pixels)". A 1080p clip at
        # 36.7x is about 39,000 pixels wide, so all three were refused — and the retries got
        # steadily WORSE, because the sweep re-rolls the slider on every attempt and nothing
        # told it the last roll had been too big. Chrono Edit (LoRA : Upscaler) is the same
        # shape and is told the cure outright: "reduce the upscale factor".
        #
        # Tried BEFORE preferring a smaller input, because for these models the input is not
        # what is wrong: shrinking the file and keeping a 36x multiplier just fails again with
        # a smaller source. The learned ceiling is what makes it stick — the randomiser already
        # honours {min,max} per field, so halving converges over attempts instead of re-rolling.
        _cure_said = await _reduce_a_multiplier_that_blew_the_size_limit(page, e)
        if _cure_said:
            return _cure_said
        _learn_prefer_smallest(RUN.model_name, _mt)
        return LEARNED
    # CURE -2 — THE FRAME RATE, which is a property of the clip exactly as its length is, and
    # which the site states just as plainly: "The video's frame rate is outside the acceptable
    # range. Please ensure it is between 20 and 30 frames per second." Nothing read that, so
    # every retry sent another clip from the site's own library at whatever rate it happened to
    # have. Learned here; the media roll then insists on a file we hold, because a clip we never
    # held is one whose frame rate we cannot measure — and every video in our own pool is 24.
    _fps_rule = _parse_media_fps(e)
    if _fps_rule and _we_uploaded_media_of_type('video'):
        _learn_input_media_fps(RUN.model_name, _fps_rule[0], _fps_rule[1])
        return LEARNED
    # CURE -3 — WE PUT SOMETHING IN A BOX THAT HAS TO NAME A THING THAT ALREADY EXISTS.
    #
    # The largest unrecognised group in the whole log history: 77 occurrences across four
    # wordings of one complaint, and nothing in the healing vocabulary matched any of them, so
    # the healer was told nothing it could act on and three attempts went out identical.
    #
    #   "The style ID you entered is incorrect. Please check that it is a valid 32-character
    #    identifier."   …and "36-character code, such as a UUID", and two more.
    #
    # There is no value the app can invent that would be right — the thing has to exist on the
    # account — so the cure is always the same: learn a BLANK for that box, which the smart
    # text pass already knows how to honour ("including a learned blank"). That makes the very
    # next attempt correct, and every future run, without another rejection.
    if _heal_means('names_something_that_must_exist', e):
        _boxes = [f for f in (RUN.text_fields or []) if isinstance(f, dict)
                  and _field_must_name_something_that_exists(
                      RUN.platform_name or RUN.model_name, f.get('label') or '')]
        if _boxes:
            for _f in _boxes:
                _remember_text_value(RUN.model_name, _f.get('label') or '', "")
            print("  learned: %s must leave %s empty — it names something that has to exist "
                  "on the account already, so there is nothing we could put there"
                  % (RUN.model_name, ", ".join(repr(f.get('label')) for f in _boxes)))
            return LEARNED
    if rejection_is_about_length(e):
        # CURE -1 — THE CLIP IS TOO LONG, which is the opposite complaint to everything below.
        #
        # Every cure in this branch answers "too short": lengthen the spoken text, ask for
        # fewer frames, pick a longer file. Mirage - Avatar X (Reference) says the reverse —
        # "Your video is too long. Please upload a video that is 20 seconds or less." — and
        # with no 'at least' to find, the code fell straight past the file cure and started
        # padding a text box that has nothing to do with the uploaded video. Three attempts,
        # the same over-long clip each time.
        #
        # Read the cap, remember it, and let the media layer honour it: the picker already
        # obeys a maximum wherever one is known, and ffmpeg already trims to it. The only
        # thing missing was ever being told the number.
        _cap = _mk_parse_duration_cap(e)
        if _cap:
            _mt = 'video' if (_heal_means('video', e) and not _heal_means('audio', e)) else 'audio'
            if _we_uploaded_media_of_type(_mt):
                _learn_input_media_max(RUN.model_name, _mt, _cap)
                return LEARNED
        need = None
        _ms = re.search(r'at least\s*([\d.]+)\s*second', e)
        if _ms:
            try:
                need = float(_ms.group(1))
            except ValueError:
                need = None

        # CURE 0 — IT IS A FILE WE UPLOADED, so pick a longer one.
        #
        # This must come first, because it is the only cure that applies when the audio is
        # an upload rather than typed speech. The two cures below act on a text box and a
        # frame count; when the rejection is about a FILE, both are irrelevant and the
        # retry repeats the mistake. The site names the length it wants, so remember it and
        # let the next attempt build a clip that long.
        if need and rejection_wants_a_longer_file(e):
            _mt = 'video' if (_heal_means('video', e) and not _heal_means('audio', e)) else 'audio'
            # ...BUT ONLY IF THERE IS A FILE. The site says "please upload an audio file that is
            # at least 5 seconds long" to models that have no audio slot at all — AI Avatar
            # (multi-text) types its speech into two text boxes and the site makes the audio from
            # them. This cure remembered a minimum for a clip that does not exist, reported
            # success, and by returning stopped the two cures that DO apply here from running.
            # Nine identical failures on that one model in the run of 20 August.
            #
            # Our own record of what we uploaded settles it; the site's wording cannot.
            if _we_uploaded_media_of_type(_mt):
                _learn_input_media_min(RUN.model_name, _mt, need)
                return LEARNED
            print("  self-heal: the site asked for a longer %s file, but this model has no %s "
                  "upload — its speech is typed, so lengthening the text is the cure"
                  % (_mt, _mt))
        # LENGTHEN THE SPOKEN TEXT FIRST. It is the actual cure, established by the user
        # testing this model by hand. An earlier version of this comment claimed the
        # opposite — that lengthening "does not work on this model" — and that claim was
        # wrong: it was drawn from runs where the site had silently reset the field back to
        # its own short default before Create, so the long text was never submitted at all
        # (see _verify_spoken_text_before_create). Broken evidence was used to argue against
        # a correct diagnosis. Do not repeat that.
        #
        # Fewer frames is applied too, because it is free and the site offers it, but it is
        # the secondary lever, not the primary one.
        fixed_text = await _lengthen_spoken_text(page, need)
        fixed_frames = bool(need) and await _reduce_frames_to_fit_audio(page, need)
        if fixed_frames or fixed_text:
            return True

        # Neither could be applied — say so plainly rather than reporting a heal that
        # changed nothing, which is what sent three identical attempts to the site.
        print("  self-heal: audio too short, but neither the frame count nor the spoken "
              "text could be changed — this attempt will be the same as the last")

async def _replace_image_in_slot(page, path):
    """Put `path` into the form's image slot, replacing whatever is there. True if it landed.

    Used when the site rejected the image we sent for its DIMENSIONS. The slot is not empty in
    that case, so the ordinary populate passes will not touch it - this deliberately overwrites.

    The first image-accepting file input is the target. Models that state an exact size have one
    image slot; if a future one has several, the extra slots keep what they had rather than all
    being overwritten with the same picture.
    """
    try:
        idx = await page.evaluate(with_slot_stop(r"""() => {
            VIS_DECL
            const ins = [...document.querySelectorAll('input[type=file]')];
            for (let i = 0; i < ins.length; i++) {
                const a = (ins[i].getAttribute('accept') || '').toLowerCase();
                if (!a || a.includes('image') || a.includes('png') || a.includes('jpg')) return i;
            }
            return ins.length ? 0 : -1;
        }"""))
    except Exception:
        return False
    if idx is None or idx < 0:
        return False
    try:
        await page.locator('input[type="file"]').nth(idx).set_input_files(path)
        await page.wait_for_timeout(900)      # let the site read and preview it
        return True
    except Exception as e:
        print(f'  self-heal: could not replace the image ({str(e)[:60]})')
        return False


async def _heal_a_value_the_site_offered(page, error_text):
    """The refusal listed the values that would have worked. Use one.

    A rejection often carries its own cure and the app read straight past it. Two from one run,
    each after three identical attempts:

        "We can't create transparent backgrounds with your current settings. Please choose
         webm_vp9, mov_proresks, or mkv_vp9 as your output format to enable transparency."
        "The color scheme you entered isn't valid. Please use simple text like "blue" or
         "warm colors," not complex codes or formats."

    Both name the field and the acceptable values. Both classified as UNKNOWN, so nothing
    healed, so all three attempts sent the same wrong thing and the model was written up as a
    failure. The nearest existing healer wants "must be"/"matches exactly" and identifies the
    field by matching the value against a schema enum — neither message is shaped that way.

    WHY IT IS NOT LIMITED TO ENUMS. _set_enum_field handles whichever UI shape the site used,
    and where the field is a plain box — "color scheme" is free text — the value is typed. The
    site said what it wants either way.

    AND IT IS REMEMBERED, which is the point: remember_accepted_options writes the set down
    against this model, so the next run picks a good value FIRST time rather than learning the
    same lesson again. Never raises."""
    try:
        field, values = the_values_the_message_offers(error_text)
        if not values:
            return False
        subj = field or field_the_message_names(error_text)
        if not subj:
            return False
        try:
            remember_accepted_options(RUN.model_name, subj, values)
        except Exception:
            pass
        if await _set_enum_field(page, subj, values):
            print(f"  the site listed what '{subj}' accepts — chose one of {values[:4]}")
            return True
        if await set_the_box_under_the_label(page, subj, values[0], loose=True):
            print(f"  the site listed what '{subj}' accepts — typed {values[0]!r}")
            return True
        return False
    except Exception:
        return False


async def _heal_what_the_site_said_about_a_field(page, error_text, e):
    """Everything a refusal can tell us about ONE field, read in order of how sure it is.

    LIFTED OUT OF THE CHAIN, twice now, for the same reason: each new reading of a rejection is
    one more `if` in _the_repair_this_message_asks_for, and the second one put it back over the long-function
    ratchet the first had just brought it under. These belong together — they are one question
    ("what did the site say about a field?") asked of five different sentence shapes — so they
    are collected here and the chain asks once.

    THE ORDER RUNS FROM MOST CERTAIN TO LEAST, and a repair that fixes the form NOW always
    outranks one that only teaches the next attempt:

      1-3. _heal_a_choice_the_site_refused — a value quoted, a list offered, or a refusal with
           no alternative at all. See that function for the order within it.
      4.   THE SHAPE WAS WRONG. "Please use a JSON string like `["point1", "point2"]`" is the
           site describing what it wanted, not which value.
      5.   TWO FIELDS AT ONCE, which cannot be repaired from this attempt's form at all — the
           pair is written down so the pass before the NEXT Create empties one of them.
    """
    _cure_said = await _heal_a_choice_the_site_refused(page, error_text, e)
    if _cure_said:
        return _cure_said
    _cure_said = await _heal_a_field_that_wants_the_whole_array(page, error_text)
    if _cure_said:
        return _cure_said
    _cure_said = await _heal_a_prompt_that_found_nothing(page, error_text)
    if _cure_said:
        return _cure_said
    return await _heal_two_fields_that_cannot_both_be_sent(page, error_text)


# The site looked for what we asked for and found none of it.
_FOUND_NOTHING = re.compile(
    r"could ?n[o']?t detect any|did ?n[o']?t (?:generate|detect|find) any"
    r"|no (?:objects?|masks?)[^.]{0,20}(?:found|detected)|generated no masks", re.I)


async def _heal_a_prompt_that_found_nothing(page, error_text):
    """Ask for something the field's own description holds up as an example.

    Sam 3 (3d Objects): "We couldn't detect any objects. Please try a different prompt, provide
    mask images, or lower the detection threshold." Its schema says that prompt is for
    auto-segmentation, "e.g., 'chair', 'lamp'" — two words naming a thing to find. The app sends
    a paragraph of scene description, which names nothing to segment, so the model looks for the
    whole sentence and finds none of it. Bria Video (Erase) fails the same way: "We couldn't
    detect any recognizable objects based on your prompt."

    AN EXAMPLE IS A KNOWN-GOOD VALUE, not a permitted set, which is why it lives in its own
    reader and nothing consults it while a field is working — see
    examples_the_description_offers. This is the one place it is right to reach for."""
    if not _FOUND_NOTHING.search(error_text or ''):
        return False
    # NOT WHEN THE PROMPT AND THE PICTURE ARE A PUBLISHED PAIR.
    #
    # This branch reaches for the words the field's DESCRIPTION offers — 'chair', 'lamp' — and
    # those describe the site's example photograph, which is precisely the picture the pair
    # rule now sends. So it fired four times inside a single 9.8s fill, replacing the matching
    # 'car' with 'chair' and then 'lamp' BEFORE the form was ever submitted, and the run failed
    # naming a prompt the site never saw. When the two halves already agree, the prompt is the
    # one thing on the form that must not move.
    if the_image_and_prompt_must_be_one_pair(RUN.platform_name or RUN.model_name):
        print("  self-heal: leaving the prompt alone — it names what is in the example image "
              "being sent with it, and the description's other examples describe that same "
              "picture rather than ours")
        return False
    model = RUN.platform_name or RUN.model_name
    try:
        offered = examples_the_description_offers(model)
    except Exception:
        return False
    for field, values in (offered or {}).items():
        if not values:
            continue
        label = the_label_the_site_shows_for(model, field) or field
        pick = random.choice(values)
        if await _set_text_field_value(page, label, None, pick):
            _save_learned_constraint(model, label, {'accepts': [pick]})
            print(f"  self-heal: the site found nothing to match — asked '{label}' for "
                  f"{pick!r}, which its own description offers as an example")
            return True
    return False


_TOO_MUCH_TEXT = re.compile(
    r'\btoo long\b|\bsimplif|\bshorter input\b|\blengthy\b|\bsmaller parts\b|\btoo complex\b'
    r'|\bshorten your input\b|\bsimpler or shorter\b', re.I)
# THE SAME WORDS ABOUT A FILE MEAN SOMETHING ELSE ENTIRELY. "Your video is too long. Please
# shorten it to 6 seconds or less" is a duration to trim, and halving a prompt would answer
# nothing while quietly changing what the model is being asked to make.
_ABOUT_MEDIA_LENGTH = re.compile(
    r'\b(?:video|audio|clip|footage|recording|track)\b[^.]{0,40}\b(?:too long|shorten|seconds?|'
    r'duration|frames?)\b|\b(?:seconds?|frames?)\s+or\s+(?:less|fewer)\b', re.I)


async def _heal_a_request_that_was_too_much(page, error_text):
    """The site says what we sent is too long or too complex. Send less, and remember to.

    FOUR MODELS SAY THIS FOUR WAYS, all of them refused on every attempt of three runs:

        Argil - Avatars, Bytedance - Lynx
            "your request timed out ... Please try simplifying your request or breaking it
             into smaller parts."
        Beatoven Music, Beatoven SFX
            "This can happen with complex or lengthy requests. Please try again with a
             simpler or shorter input."
        F5 TTS (Speech)        "The text you entered is too long. Please shorten your input"
        Bria - Eraser (Text)   "Your request is too long ... within the character limit."

    Two of those were filed as site-side for three runs — a timeout reads like the site being
    slow, and it is the site telling us plainly that we sent it too much. Our prompts run to a
    thousand characters, which is generous for a model that wants a sentence.

    NO NUMBER IS EVER NAMED, so there is nothing to read: the cure is to send less and keep
    sending less until it lands. Halving converges in two or three attempts and the cap is
    remembered, so the next RUN starts short rather than paying for the lesson again.

    THE FLOOR MATTERS AS MUCH AS THE CUT. Below about eighty characters a prompt stops
    describing anything, and a model that generates from nothing is not being tested — it is
    being fed. Never raises."""
    e_low = (error_text or '').lower()
    if not _TOO_MUCH_TEXT.search(e_low) or _ABOUT_MEDIA_LENGTH.search(e_low):
        return False
    try:
        found = await page.evaluate(with_slot_stop(r"""() => {
            VIS_DECL
            let best = null;
            for (const el of Array.from(document.querySelectorAll('textarea,input[type=text]'))) {
                if (!vis(el)) continue;
                const v = (el.value || '');
                if (v.length < 40) continue;              // a name or an id, not a request
                if (!best || v.length > best.len) {
                    const lab = (el.getAttribute('aria-label') || el.placeholder || '').trim();
                    best = {len: v.length, label: lab.slice(0, 60)};
                }
            }
            return best;
        }"""))
    except Exception:
        return False
    if not found or not found.get('len'):
        return False
    now = int(found['len'])
    target = max(80, now // 2)
    if target >= now:
        return False
    label = (found.get('label') or '').strip() or 'prompt'
    try:
        _save_learned_constraint(RUN.model_name, label, {'max_chars': target})
    except Exception:
        pass
    print(f"  self-heal: the site says the request was too long — capping '{label}' at "
          f"{target} characters (was {now}) and remembering it")
    return LEARNED


async def _heal_two_fields_that_cannot_both_be_sent(page, error_text):
    """The site says these two cannot both be filled. Empty the one this model does not need.

    Wan v2.7 [I2V], 2026-08-30: "Cannot provide both image_url and video_url. Use image_url for
    first-frame-to-video, or video_url for video continuation." The rule is stated in full and
    names the schema's own keys — and its schema publishes no such rule anywhere, so the
    pre-Create pass that empties one side of a conflicting pair had nothing to act on.

    THE PAIR IS LEARNED RATHER THAN CLEARED HERE, which is the whole point: that pre-Create
    pass already knows how to empty a slot, already knows to keep the side matching what the
    model MAKES (an [I2V] model keeps its image), and already runs before every attempt. It
    only ever lacked the pair. Teaching it means the very next attempt is right, and every
    future run is right on the FIRST attempt rather than paying for this lesson again.

    Never raises."""
    try:
        pair = the_pair_a_refusal_forbids(error_text, RUN.platform_name or RUN.model_name)
    except Exception:
        return False
    if not pair:
        return False
    a, b = pair
    if not remember_fields_that_conflict(RUN.model_name, a, b):
        return False
    print(f"  self-heal: the site cannot take '{a}' and '{b}' together — remembered the pair, "
          f"and the pass before Create will empty whichever this model does not need")
    return LEARNED


async def _heal_a_field_that_wants_the_whole_array(page, error_text):
    """The site asked for a JSON ARRAY where we put one member of one. Give it the array.

    Bria - Eraser (Keypoints) and Bria Video (Erase : Keypoints), 2026-08-30:

        "The keypoints you provided aren't in a valid format. Please use a JSON string like:
         `["point1", "point2"]`. Ensure valid JSON and correct syntax for your keypoints."

    Both publish `keypoints` as an array whose ITEMS are strings, and the filler treats that
    shape as a repeating group — one box per member — so it writes a single
    "{'x': 765, 'y': 344, 'type': 'positive'}" and moves on. That reading is right for every
    other array-of-strings on the site (Smart Resize's target_sizes is one box per size), which
    is why it was chosen; it is wrong here, and the only thing that can tell the two apart is
    the site saying so.

    So this does not change how the field is FILLED. It waits for the rejection that spells the
    shape out, and only then re-encodes the field's own published example as one JSON array —
    the site's example and the schema's agree on the shape, which is what makes it safe to
    write the whole thing rather than guess at contents.

    Never raises."""
    e_low = (error_text or '').lower()
    if not re.search(r'valid json|json string|as a json|json array|correct syntax', e_low):
        return False
    if not re.search(r'\[\s*[\'"]|\[\s*\{|array', error_text or ''):
        return False          # it must actually SHOW an array, not merely say "json"
    subj = field_the_message_names(error_text)
    model = RUN.platform_name or RUN.model_name
    props = (schema_for(model) or {}).get('properties') or {}
    field = _the_field_this_names(subj, props) if subj else None
    if not field:
        return False
    spec = props.get(field) or {}
    ex = spec.get('examples') or ([spec['example']] if spec.get('example') is not None else [])
    whole = next((x for x in ex if isinstance(x, list) and x), None)
    if whole is None:
        return False
    # THE MEMBERS ARE RE-ENCODED, not passed through: the site writes its examples in Python
    # (single quotes), and "Ensure valid JSON" is the half of the complaint that says so.
    out = []
    for member in whole:
        if isinstance(member, str):
            try:
                out.append(json.dumps(_as_real_json(member)))
            except Exception:
                out.append(member)
        else:
            out.append(member)
    value = json.dumps(out, separators=(", ", ": "))
    label = the_label_the_site_shows_for(model, field) or subj
    if await set_the_box_under_the_label(page, label, value, loose=True):
        print(f"  self-heal: '{label}' wanted the whole JSON array, not one member — wrote "
              f"{len(out)} keypoint(s) as one array")
        return True
    return False


async def _heal_a_choice_the_site_refused(page, error_text, e):
    """The site turned down a choice field. Three readings of that, in the order they earn.

    LIFTED OUT OF THE CHAIN because adding the third put _the_repair_this_message_asks_for one line over the
    long-function ratchet — and the ratchet was right to ask. These three are one decision with
    three sources of evidence, not three unrelated branches sitting next to each other, so they
    read better together than they did spread through a hundred-line chain.

    THE ORDER IS THE WHOLE POINT, and it runs from most certain to least:

      1. THE SITE QUOTED THE VALUE IT WANTS and named no field. Narrowest of the three, because
         it finds the field by asking which one publishes that value and gives up unless
         exactly one does — so it should keep first refusal of anything it recognises.
      2. THE SITE LISTED WHAT IT WOULD HAVE ACCEPTED. A field and its alternatives, both stated.
      3. THE SITE REFUSED AND OFFERED NOTHING. The weakest evidence and the last resort: it
         cannot repair the form at all, only drop the dead value so the next attempt stops
         re-rolling onto it.

    A repair that fixes the form NOW always outranks one that only teaches the next attempt.
    """
    _cure_said = await _heal_a_value_the_site_quoted(page, error_text, e)
    if _cure_said:
        return _cure_said
    _cure_said = await _heal_a_value_the_site_offered(page, error_text)
    if _cure_said:
        return _cure_said
    return await _heal_a_value_the_site_would_not_name(page, error_text)


async def _heal_a_value_the_site_would_not_name(page, error_text):
    """The site refused a value, named the field, and offered no alternative. Drop that value.

    F5 TTS (Speech), 2026-08-30: "The voice you selected is no longer available. Please choose
    a different voice from the list to continue." Every branch that repairs a choice needs the
    message to say what WOULD work — a list, an example, a quoted value — and this says none of
    them. So nothing was learned, and the sweep re-rolled the same twenty voices next attempt
    with the refused one still among them. Three attempts, one lottery.

    WHAT WE SENT IS ALREADY WRITTEN DOWN. RUN.enum_choices records the option pressed for each
    choice field, and its comment says diagnostics only, so it can never change what a run does.
    That standing is deliberately changed here, and this is the note saying so: the record of
    what we chose is exactly the evidence needed to know what was refused, and reading it is the
    difference between a bug report and a repair. It still cannot change anything on its own —
    the value has to have been named by a rejection first.

    THE VALUE IS ONLY DROPPED, NEVER REPLACED HERE. Choosing the next one is the enum pass's
    job and it will do it on the retry, now that the refused value is out of the list. Never
    raises."""
    def _flat(x):
        return re.sub(r'[^a-z0-9]', '', str(x or '').lower())

    subj = field_the_message_names(error_text)
    if not subj:
        return False
    e_low = (error_text or '').lower()
    if not re.search(r'no longer available|not available|is not valid|isn\'t valid'
                     r'|unavailable|has been (?:removed|retired|deprecated)', e_low):
        return False
    # AND ONLY WHEN IT OFFERS NOTHING, so the branches that can act on a named alternative keep
    # their turn — those repair the form now, while this only teaches the next attempt.
    if the_values_the_message_offers(error_text)[1]:
        return False
    try:
        chose = (RUN.enum_choices or {}).get(subj)
        if not chose:
            for _f, _v in (RUN.enum_choices or {}).items():
                if _flat(_f) == _flat(subj):
                    chose = _v
                    break
    except Exception:
        chose = None
    if not chose:
        print(f"  self-heal: the site refused this model's '{subj}' and named no alternative, "
              f"and we have no record of what we sent — leaving it to fail")
        return False
    if not remember_refused_option(RUN.model_name, subj, chose):
        return False
    print(f"  self-heal: '{chose}' is no longer accepted for '{subj}' — dropped it, so the "
          f"next attempt picks from what is left")
    return LEARNED


async def _heal_a_value_the_site_quoted(page, error_text, e):
    """The site quoted the value it wants and named no field. Find the field by the value.

    Verbatim, from HeyGen Avatar 4:

        Your input must be "happy." Please ensure your entry matches exactly.

    Three attempts, that same sentence every time, and the run reported "we could not
    work out which control the site wanted turned on" — because there is no control
    named in it. "Your input" and "your entry" are not field names, so the branch that
    heals a field the message names had nothing to hold, and the message fell all the
    way through to the switch branch, which is about something else entirely.

    THE SCHEMA KNOWS WHICH FIELD IT IS. HeyGen Avatar 4 has exactly one field whose
    allowed values include "happy" — Expression, enum ['default', 'happy'] — so the
    field the site declined to name is not ambiguous at all; it just has to be looked
    up by its VALUE instead of by its label. That is the same move as asking the schema
    for a default: the answer comes from the source that just refused us.

    ONLY WHEN EXACTLY ONE FIELD ACCEPTS THE VALUE. Two candidates means the sentence
    really is ambiguous, and writing a value into the wrong control is worse than
    failing visibly — the same reasoning that keeps every other heal here narrow.

    AND THE FULL STOP INSIDE THE QUOTES IS STRIPPED, which is not a detail: the site
    writes 'must be "happy."' with the period inside, so the value read straight out of
    the quotes is `happy.` and setting a field to that fails with the identical message
    for a fourth time. Stripped here for every quoted value, so the same sentence shape
    cannot cost another model the same three attempts.

    ITS OWN FUNCTION because it pushed _the_repair_this_message_asks_for past two hundred lines, and
    the ratchet that noticed is the reason every branch in there is worth reading on its
    own — this one is a complete decision with one question and one answer.
    """
    _quoted_vals = [q.strip().strip('.').strip(',').strip(';').strip()
                    for q in re.findall(r'[\'"‘“]([^\'"‘“’”]{1,60})[\'"’”]', error_text)]
    _quoted_vals = [q for q in dict.fromkeys(_quoted_vals) if q]
    if _quoted_vals and re.search(r'must be|matches exactly|has to be', e):
        _schema = schema_for(RUN.platform_name or RUN.model_name) or {}
        _props = _schema.get('properties') or {}
        _hits = []
        for _val in _quoted_vals:
            for _key, _spec in _props.items():
                if not isinstance(_spec, dict):
                    continue
                _en = the_enum_a_field_publishes(_spec)      # nullable enums included (E13)
                if not isinstance(_en, list):
                    continue
                for _opt in _en:
                    if isinstance(_opt, str) and _opt.strip().lower() == _val.lower():
                        _hits.append(((_spec.get('title') or _key), _opt))
                        break
        _hits = list(dict.fromkeys(_hits))
        if len(_hits) == 1:
            _fld, _val = _hits[0]
            try:
                if await _set_enum_field(page, _fld, [_val]):
                    print("  self-heal: the site quoted %r and named no field — the "
                          "schema says only %r accepts it, so that is what was set"
                          % (_val, _fld))
                    remember_accepted_options(RUN.model_name, _fld, [_val])
                    return True
            except Exception:
                pass
        elif len(_hits) > 1:
            print("  self-heal: the site quoted %s but %d different fields accept those "
                  "values (%s) — not guessing which one it meant"
                  % (_quoted_vals, len(_hits), ", ".join(f for f, _ in _hits)))
    return False


# ─────────────────────────────────────────────────────────────────────────────────────────────
# THE LAST RESORT IS A QUESTION, NOT A SHRUG — Claude, in-run, for errors no rule recognises.
#
# ASKED FOR DIRECTLY (2026-08-23): "generations errors should be opportunities to learn/heal in
# real time and not make the same mistakes twice" — WITH the owner's standing boundary repeated
# the same hour: "we are only trying to fix errors that are the apps fault, not the websites.
# the whole point of this app is to catch legitimate website side errors." So the FIRST thing
# Claude is asked is whose mistake this is. Only an "app" verdict may touch the form; a "site"
# verdict leaves the failure to fail visibly for the team, exactly like every other site bug.
#
# Bounded hard: never for error classes the rules already own (transient, credits, caps,
# timeouts, crashes — those are the site's or the account's), one ask per model per run, a
# 75-second ceiling, and every write goes through the same setter and the same learning store
# the deterministic healer uses — no new way to change the app's behaviour. When Claude is
# unreachable the QUESTION is queued (claude_help.queue_question) so the next run that can ask
# still turns tonight's failure into a lesson.

# Error classes that are never the app's own value to fix — the same ownership the report's
# rules assign. The escalation refuses these before any question is built.
_NEVER_OURS = {"TRANSIENT", "INSUFFICIENT_CREDITS", "CONCURRENCY_CAP", "TIMEOUT",
               "NO_GENERATING", "MODEL_NOT_FOUND"}

# One question per model per run — a second identical ask costs a minute and adds nothing.
_CLAUDE_HEAL_ASKED = set()

_FORM_INVENTORY_JS = with_slot_stop("""() => {
    const vis = e => VISIBLE(e);
    const out = [];
    for (const lab of Array.from(document.querySelectorAll('.generation-field-label'))) {
        if (out.length >= 24) break;
        if (!vis(lab)) continue;
        const name = (lab.textContent || '').trim().slice(0, 60);
        if (!name) continue;
        // the field block: walk up a little, stop before swallowing siblings
        let block = lab.parentElement;
        for (let i = 0; i < 2 && block && block.querySelectorAll('.generation-field-label').length <= 1; i++)
            block = block.parentElement || block;
        if (!block || block.querySelectorAll('.generation-field-label').length > 1)
            block = lab.parentElement || lab;
        const ctl = block.querySelector('input,textarea,[role="combobox"],[role="slider"]');
        let value = '';
        if (ctl) value = String(ctl.value ?? ctl.getAttribute('aria-valuenow') ?? ctl.textContent ?? '').slice(0, 48);
        const opts = Array.from(block.querySelectorAll('button'))
            .filter(b => vis(b) && b.textContent.trim().length > 0 && b.textContent.trim().length <= 24)
            .map(b => b.textContent.trim()).slice(0, 12);
        const sw = block.querySelector('[role="switch"]');
        if (sw) value = value || ('switch:' + (sw.getAttribute('aria-checked') || '?'));
        out.push({name, value, options: opts});
    }
    return out.slice(0, 24);
}""")


_ALSO_NEEDED_RES = (
    # "please also provide a 'target_pose'"  /  "you must also specify \"shot_type\""
    re.compile(r"(?:also|additionally)\s+(?:provide|specify|supply|set|enter|include|"
               r"fill in)\s+(?:a|an|the)?\s*[\'\"‘“`]([A-Za-z_][A-Za-z0-9_ .-]{1,38})"
               r"[\'\"’”`]", re.I),
    # "please provide a 'target_pose'" — the same demand without the 'also'
    re.compile(r"(?:please|must|need to)\s+(?:provide|specify|supply|set|enter)\s+"
               r"(?:a|an|the)?\s*[\'\"‘“`]([A-Za-z_][A-Za-z0-9_ .-]{1,38})"
               r"[\'\"’”`]", re.I),
)


def what_the_message_says_is_also_needed(error_text, model_name):
    """The schema field a rejection says must ALSO be filled, or None.

    TWO ROUTES, and both insist the SCHEMA agrees before anything is typed — a name pulled
    out of prose that the model has never heard of is how 'texturingfirst' happened, and the
    lesson from that was to check the claim against the form rather than trust the sentence.

      by name   "To use the 'target' camera, please also provide a 'target_pose'."
                'target_pose' is a real property of Lightx Recamera, so it is the answer.

      by value  the same sentence quotes 'target', which is a member of `camera`'s enum, and
                the schema says target_pose is "required when camera='target'". The site
                published that before we ever submitted, and said it again afterwards.

    The second route is what makes this general: it needs no wording at all, only that the
    message quote the VALUE that turned the requirement on — and a message about a
    conditional requirement always does, because that is the thing it is objecting to."""
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict) or not props:
        return None
    quoted = re.findall(r"[\'\"‘“`]([A-Za-z_][A-Za-z0-9_ .-]{1,38})[\'\"’”`]",
                        error_text or '')

    def as_key(text):
        want = re.sub(r'[^a-z0-9]', '', (text or '').lower())
        for k in props:
            if re.sub(r'[^a-z0-9]', '', k.lower()) == want:
                return k
        # THE SITE ABBREVIATES ITS OWN KEYS, and the two spellings are the same name.
        # Lightx Relight's rejection says `relight_condition_image_url` while its schema
        # calls the field `relit_cond_img_url` — same four words, three of them shortened.
        # Matched on word PREFIXES so relight/relit, condition/cond and image/img line up,
        # while a genuinely different field still fails to: every word has to pair off.
        def words(s):
            return re.findall(r'[a-z0-9]+', (s or '').lower())

        def same_word(a, b):
            # Three ways the site shortens a word, and nothing looser:
            #   cond / condition   one is a prefix of the other
            #   relight / relit    they share four letters at the front
            #   image / img        the same letters with the vowels taken out
            if len(a) >= 3 and len(b) >= 3 and (a.startswith(b) or b.startswith(a)):
                return True
            if a[:4] == b[:4] and len(a) >= 4 and len(b) >= 4:
                return True
            devowel = lambda w: re.sub(r'[aeiou]', '', w)      # noqa: E731
            return len(a) >= 3 and devowel(a) == devowel(b)

        _want = words(text)
        if len(_want) >= 2:
            for k in props:
                _have = words(k)
                if len(_have) != len(_want):
                    continue
                if all(same_word(a, b) for a, b in zip(_want, _have)):
                    return k
        return None

    # ROUTE A — a name the message quotes that this model actually has.
    for rx in _ALSO_NEEDED_RES:
        m = rx.search(error_text or '')
        if m:
            k = as_key(m.group(1))
            if k:
                return k
    for q in quoted:
        k = as_key(q)
        if k:
            return k
    # ROUTE B — a VALUE the message quotes that switches a requirement on.
    # ROUTE A2 — A FIELD NAMED IN PLAIN WORDS, with no quotes around it. SAM 2 (Seg) says
    #
    #     "To proceed, please provide either a text prompt describing what to segment or
    #      define specific areas in the video using box prompts."
    #
    # and "box prompts" is `box_prompts`, spelled the way a person would read it. Nothing is
    # quoted and there is no condition to look up, so both routes above come back empty —
    # and the model failed every attempt while the site named the answer in its own sentence.
    #
    # ONLY A MULTI-WORD KEY, and that restraint is the whole safety of it. Almost every
    # rejection contains the word "prompt", and `prompt` is a property of nearly every
    # model; matching it would send this heal off to refill the main prompt on any message
    # that happened to mention one. A key of two or more words is specific enough to be
    # meant. Longest first, so "box prompts" wins over the "prompt" inside it.
    _flat = re.sub(r'[^a-z0-9]', '', (error_text or '').lower())
    # SINGULAR AND PLURAL ARE THE SAME FIELD. The site reworded SAM 2 (Seg) from "using box
    # prompts" to "at least one prompt or bounding box prompt", and `box_prompts` stopped
    # matching on the missing 's' alone — so the model went from repairable to unrepairable
    # without anything changing on our side. Both spellings are tried, longest first, because
    # the flattened sentence contains "prompt" as well and the specific field is the one meant.
    _named = sorted((k for k in props
                     if ('_' in k or len(k) >= 12)
                     and (re.sub(r'[^a-z0-9]', '', k.lower()) in _flat
                          or re.sub(r'[^a-z0-9]', '', k.lower()).rstrip('s') in _flat)),
                    key=len, reverse=True)
    if _named:
        return _named[0]
    # ROUTE B — a VALUE the message quotes that switches a requirement on.
    #
    # SCORED, NOT FIRST-PAST-THE-POST. Lightx Relight has two fields conditioned on the same
    # control: relight_parameters for 'ic'/'bg' and relit_cond_img_url for 'ref'/'hdr'. Its
    # rejection quotes 'ref', 'hdr' AND 'bg', so both match — and taking whichever came
    # first in the schema answered with the wrong one. The field whose condition the message
    # matches MOST of is the field it is about.
    conds = conditional_requirements_for(model_name)
    lowered = {q.lower() for q in quoted}
    best, best_hits = None, 0
    for field, rules in conds.items():
        for _trigger, kind, values in rules:
            if kind != 'equals':
                continue
            hits = sum(1 for v in values if (v or '').lower() in lowered)
            if hits > best_hits:
                best, best_hits = field, hits
    return best


async def _heal_a_field_the_site_says_is_also_needed(page, error_text):
    """Fill the field the site says a choice already made on this form now requires.

    Lightx Recamera failed every attempt of two consecutive runs with

        "To use the 'target' camera, please also provide a 'target_pose'. Specify where you
         want the camera to look."

    and its own schema carries `target_pose`, described as "Target camera pose [theta, phi,
    radius, x, y] (required when camera='target')", with the example [10, -15, 0.2, 0, 0].
    The answer was published before the submission and repeated after it.

    FILLING IT BEATS AVOIDING IT. The other repair available is to move the trigger to a
    value with no extra requirement — set the camera back to 'traj' — and that would pass.
    It would also stop the run ever exercising the branch the site was asking about, which
    is the opposite of what this app is for."""
    model = RUN.platform_name or RUN.model_name or ''
    field = what_the_message_says_is_also_needed(error_text, model)
    if not field:
        return False
    want = the_value_the_schema_publishes_for(model, field)
    if want is None:
        # A FIELD THAT WANTS A LINK CAN BE ANSWERED FROM THE POOLS. Lightx Relight's
        # relit_cond_img_url is described as "URL of conditioning image (required for
        # ref/hdr)" and publishes no example, so declining here would leave a model
        # failing over a field we can supply perfectly well. Only for fields that say
        # they want a URL — anything else is still left to fail visibly.
        _spec = ((schema_for(model) or {}).get('properties') or {}).get(field) or {}
        _blurb = f"{field} {_spec.get('title') or ''} {_spec.get('description') or ''}"
        # AND THE PLURAL, which is the whole reason Bria - Fibo Edit v1.5 kept failing. The site
        # says "A reference image is required: pass image_url, or image_urls with 1-4 images",
        # the field is `image_urls`, and its description reads "1-4 reference images (files or
        # URLs)" — every occurrence plural. `\burl\b` cannot match any of them, because the
        # boundary after "url" falls on the "s", so a field the pools could have answered was
        # declined as "not a URL field" and left empty on all three attempts.
        if re.search(r'\burls?\b|\buris?\b|\blinks?\b', _blurb, re.I):
            _fam = (_family_a_field_is_asking_for(_spec.get('title') or field, '',
                                                  list((schema_for(model) or {}).get(
                                                      'properties') or {}), '')
                    or 'image')
            _pool = url_pool_for(_fam) or []
            if _pool:
                want = random.choice(_pool)
                print(f"  self-heal: '{field}' wants a {_fam} link and its schema offers no "
                      f"example — using one of ours")
    if want is None:
        print(f"  self-heal: the site says '{field}' is also needed and its schema offers no "
              f"value for it — leaving it to fail, which is worth showing the web team")
        return False
    if isinstance(want, bool):
        return False              # a switch belongs to the prerequisite pass, not this one
    # THE HEADING THE PAGE SHOWS IS WHAT IS ON THE PAGE — which is not always the title.
    #
    # This read spec['title'] directly, and that is the whole reason Bria - Fibo Edit v1.5 kept
    # failing after the label reader was fixed: the reader learned that `image_urls` is headed
    # "Image Files" on the page, and this line went on asking for "image urls" anyway. Four
    # attempts, the same message every time — "no control named 'image urls' is on this form" —
    # on a form that had the control under its real name.
    #
    # the_label_the_site_shows_for falls back to exactly this title when discovery has nothing
    # to say, so nothing that worked before can stop working.
    spec = ((schema_for(model) or {}).get('properties') or {}).get(field) or {}
    subj = (the_label_the_site_shows_for(model, field)
            or spec.get('title') or field.replace('_', ' ')).strip().lower()
    # THE ENUM SETTER FIRST, because a field with a published enum is a dropdown or a pill
    # group and typing into it does nothing. Then the plain box under the label, which is
    # the shape target_pose actually has — and the shape _set_enum_field cannot see, since
    # it identifies a control by its ancestors' text and this label is a sibling.
    did = await _set_enum_field(page, subj, [str(want)])
    if not did and await set_the_box_under_the_label(page, subj, want):
        did = 'text-under-label'
    if not did:
        # A GROUP THAT HAS NO ROW YET IS NOT A MISSING CONTROL. SAM 2 (Seg)'s answer to
        # "provide either a text prompt … or … box prompts" is a repeating group the site
        # does not mark Required, so nothing ever created a row for it and there was no
        # control to find. Opening it produces five number fields — all zero, a box of no
        # area — which its own example fills properly.
        _ex = (spec.get('examples') or [None])[0]
        if isinstance(_ex, list) and _ex:
            _ex = _ex[0]
        if isinstance(_ex, dict):
            _n = await add_a_group_row_and_fill_it(
                page, field, (the_label_the_site_shows_for(model, field)
                              or spec.get('title') or field.replace('_', ' ').title()), _ex)
            if _n:
                print(f"  self-heal: the site says '{field}' is also needed → opened its "
                      f"group and filled {_n} field(s) from the site's own example, retrying")
                return True
    if not did:
        print(f"  self-heal: the site says '{field}' is also needed and its schema offers "
              f"{want!r}, but no control named '{subj}' is on this form")
        return False
    print(f"  self-heal: the site says '{field}' is also needed → set it to the value its "
          f"own schema publishes ({str(want)[:40]!r}) [{did}], retrying")
    return True


def a_start_is_not_before_its_end(error_text):
    """Is the site saying a start we set is at or past its end?

        "The start time you entered (37.38s) is after the video ends (4.0s). Please choose
         a start time within the video's duration."          Workflow Utilities (Trim Video)
        "The segment's start time must be before its end time. Please check that the
         'start_s' value is less than 'end_s' for each segment."   Mirelo Ai - SFX v1.6

    Both name a start and a relation to an end. Asked as those two ideas rather than as the
    two sentences, because they are the same complaint written by two different teams."""
    t = (error_text or '').lower()
    if 'start' not in t:
        return False
    return bool(re.search(r'\b(?:is\s+)?after\b|\bbefore\b|\bless than\b|\bearlier than\b'
                          r'|\bwithin the\b|\bexceeds the (?:video|audio|clip)\b', t))


async def _heal_a_start_that_is_not_before_its_end(page, error_text):
    """Move every start we set to one second, which is before any end worth having.

    ONE SECOND RATHER THAN ZERO, and the two failing models are why. Trim Video publishes
    start_time with `minimum: 0`, so zero would do; Mirelo's segment says "1s <= start <
    end <= 10s" in its description, where zero is out of bounds. A value of 1 satisfies
    both, and is below any end a media file long enough to trim actually has.

    THE LIMIT THE MESSAGE NAMES STILL WINS when it is small. "the video ends (4.0s)" is the
    site telling us the whole span, and on a very short clip one second could be most of it
    — a quarter of the stated end is used instead when that is smaller.

    EVERY start field, not the first: Mirelo says "for each segment", so a form can carry
    several and repairing one leaves the same rejection waiting."""
    limit = None
    for n in re.findall(r'(\d+(?:\.\d+)?)\s*s\b', (error_text or '').lower()):
        try:
            limit = max(limit or 0.0, float(n))
        except ValueError:
            pass
    start = 1.0
    if limit and limit * 0.25 < start:
        start = round(limit * 0.25, 2)
    # AND THE GAP THE SITE ASKS FOR, WHICH MOVING THE START ALONE CANNOT GUARANTEE. Mirelo Ai -
    # SFX v1.6 (Inpaint Audio): "The start and end times for your segment need to be at least one
    # second apart." Setting the start to 1 leaves the end wherever the sweep rolled it, so a
    # segment of 1.0 -> 1.4 is refused for exactly the same reason, three attempts running.
    #
    # THE NUMBER IS A WORD, and that is why nothing was read: the digit pattern above finds no
    # match in "one second apart", so the whole rule evaporated. The site writes small counts out
    # in words far more often than not.
    _WORD_NUM = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
                 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
    gap = None
    _g = re.search(r'at least\s+(\d+(?:\.\d+)?|' + '|'.join(_WORD_NUM) + r')\s*'
                   r'(?:seconds?|s)\b[^.]{0,24}?\bapart\b', (error_text or '').lower())
    if _g:
        _raw = _g.group(1)
        gap = float(_WORD_NUM.get(_raw, _raw if _raw.replace('.', '', 1).isdigit() else 0) or 0)
    # AND THE END IS CHECKED EVEN WHEN NO GAP IS NAMED, because moving the start can CREATE the
    # very fault being repaired. Workflow Utilities (Blend Video) is refused "Your end time must
    # be after your start time"; this healer set the start to 1.0 and left an end of 0.4 exactly
    # where it was, so the retry earned the identical message. Written flat, the fix for one
    # model made the other one worse — and the suite that caught it is this function's own.
    #
    # A MARGIN, for the same reason the start uses one: a value sitting exactly on the boundary
    # is refused by a site that means "more than" when it says "at least".
    end_min = round(start + (gap if gap else 0.05), 2)   # what the end must clear
    end_set = round(start + (gap if gap else 1.0) + 0.2, 2)   # what to write when it doesn't
    if limit and end_set > limit:
        end_set = limit
    n = await page.evaluate(with_slot_stop(r"""({value, endMin, endSet}) => {
        VIS_DECL
        const labs = Array.from(document.querySelectorAll(
            '.generation-field-label,h1,h2,h3,h4,label')).filter(vis);
        const labelOf = (el) => {
            let mine = '';
            for (const L of labs) {
                if (!(L.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
                if (L.contains(el)) continue;
                const t = (L.textContent || '').trim();
                if (t && t.length < 60) mine = t;
            }
            return mine.toLowerCase();
        };
        let n = 0;
        Array.from(document.querySelectorAll(
            'input[type=number],input[type=text],textarea,input:not([type])'))
            .filter(vis).forEach(el => {
                const lab = labelOf(el) + ' ' + (el.getAttribute('aria-label') || '')
                            + ' ' + (el.placeholder || '');
                // A START, AND NOT AN END. "End Time" contains neither 'start' nor 'begin',
                // but a careless test on the whole block's text would match it through its
                // neighbour — which would set the END to one second and make things worse.
                const isStart = /\b(start|begin|from)\b/.test(lab)
                                && !/\bend\b|\bstop\b|\buntil\b/.test(lab);
                // THE END IS ONLY MOVED WHEN IT DOES NOT ALREADY CLEAR THE START. A segment
                // that is long enough is left exactly as it is — shortening one the model
                // needs would trade this rejection for a different one — but an end sitting
                // at or below the start is the fault itself, and moving the start without
                // looking is how it gets created.
                const isEnd = /\b(end|stop|until)\b/.test(lab)
                              && !/\b(start|begin|from)\b/.test(lab);
                if (!isStart && !isEnd) return;
                let put = value;
                if (isEnd) {
                    const cur = parseFloat(el.value);
                    if (isFinite(cur) && cur >= endMin) return;   // already clears it
                    put = endSet;
                }
                const proto = el.tagName === 'TEXTAREA'
                    ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                el.focus();
                Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, String(put));
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
                el.blur();
                n++;
            });
        return n;
    }"""), {"value": start, "endMin": end_min, "endSet": end_set})
    if not n:
        print("  self-heal: the site says a start is not before its end, but no start field "
              "is on this form — leaving it to fail, which is worth showing the web team")
        return False
    print(f"  self-heal: the site says the start is not before the end → set {n} time "
          f"field(s): start {start}s, and any end below {end_min}s moved to {end_set}s"
          + (f" (the {gap}s gap it asked for)" if gap else "") + ", retrying")
    return True


def the_kinds_the_site_named(error_text):
    """(what we sent, what it wanted) as media families, from "Invalid content type".

    The site's most useful sentence and one of its terser ones:

        "Invalid content type: audio/flac. Expected: image/"        LTX v2 [I2V]
        "Invalid content type: image/png. Expected: video/"         FFMpeg Compose
        "Invalid content type: application/octet-stream. Expected: video/"

    Both halves are named, so there is nothing to infer and nothing to guess at. The wanted
    half is what matters; the sent half is what says WHICH box to change, so a form with
    several is repaired precisely instead of wholesale.

    Returns (None, None) unless the message is of this shape. 'application/octet-stream' is
    a real answer for the sent half — it is what a host serves when it will not commit to a
    type — and it maps to no family, which is exactly right: no box is identified by it, so
    every box of the wrong family gets changed."""
    m = re.search(r'invalid content type:\s*([\w.+/-]+).{0,12}?expected:\s*([\w.+/-]+)',
                  error_text or '', re.I)
    if not m:
        return None, None

    def fam(token):
        t = (token or '').strip().lower().rstrip('.').split('/')[0]
        return t if t in ('image', 'video', 'audio') else None

    return fam(m.group(1)), fam(m.group(2))


async def _heal_a_file_of_the_wrong_kind(page, error_text):
    """The site said which kind it got and which kind it wanted. Give it the wanted kind.

    THIS IS THE PLAINEST ANSWER THE SITE EVER GIVES and it was going unread. LTX v2 [I2V]
    failed the run of 25 August with "Invalid content type: audio/flac. Expected: image/" —
    a FLAC in an image slot, which is the exact mistake this project keeps three separate
    failsafes against, and when they all missed, the site named the mistake in full and
    nothing acted on it.

    Only URL boxes are repaired here. A file slot that holds the wrong kind is the upload
    path's business and has its own guards; a URL box is where the wrong kind arrives when
    the family guard has mis-read a field, and it is repairable from the message alone."""
    sent, want = the_kinds_the_site_named(error_text)
    if not want:
        return False
    try:
        fields = await page.evaluate(_URL_FIELDS_ON_FORM_JS)
    except Exception as _ex:
        print(f"  self-heal: could not read this form's URL boxes ({str(_ex)[:60]})")
        return False
    fixes = []
    for f in fields:
        here = _family_of_url((f.get('value') or '').strip())
        # WHICH BOXES. When the site named what we sent, only boxes holding that kind are
        # touched — the others are innocent and changing them would undo correct work.
        # When it named something with no family (octet-stream), every box that is not
        # already the wanted kind is a candidate.
        if sent and here != sent:
            continue
        if not sent and here == want:
            continue
        pool = url_pool_for(want) or []
        if pool:
            fixes.append({"i": f["i"], "url": random.choice(pool)})
    if not fixes:
        print(f"  self-heal: the site wanted {want} and no URL box on this form holds "
              f"{sent or 'the wrong kind'} — leaving it to fail, which is worth showing "
              f"the web team")
        return False
    try:
        n = await page.evaluate(with_slot_stop(_SET_URL_FIELDS_JS), fixes)
    except Exception as _ex:
        print(f"  self-heal: could not rewrite the URL boxes ({str(_ex)[:60]})")
        return False
    if not n:
        return False
    print(f"  self-heal: the site said it got {sent or 'an untyped file'} and wanted "
          f"{want} — put {want} in {n} box(es), retrying")
    return True


def the_size_two_files_should_share(error_text):
    """The width and height to make every image on this form, from what the site said.

    Three shapes, in the order they must be tried:

      "The image is 2816x1536 pixels, but the mask is 1024x1024"   two sizes — the FIRST is
                                                                   the real image; the mask
                                                                   is what has to move
      "...identical height and width, like 1024x768 pixels"        one size, offered as an
                                                                   example — take it
      "The start and end images must be the same size."            no size at all

    The last one is the common case and it names nothing, so a default is unavoidable.
    1024x1024 is the size the site itself reaches for in every message of this kind that
    DOES name one, and a square sits inside every aspect limit a model is likely to have.
    """
    pairs = re.findall(r'(\d{2,5})\s*[x×]\s*(\d{2,5})', error_text or '')
    if pairs:
        return int(pairs[0][0]), int(pairs[0][1])
    return 1024, 1024


async def _heal_two_files_that_must_match(page, error_text):
    """Make every image on this form the same size, because the site said they must be.

    THE VOCABULARY FOR THIS EXISTED AND NOTHING CONSUMED IT. `must_match_each_other` has
    been in the meanings table for weeks, under a comment reading "Both files are ours, so
    this is entirely within our power to fix" — and no code ever fixed it. Rife and Ideogram
    v2 (Edit) each failed all three attempts on it in the run of 2026-08-26:

        "The start and end images must be the same size. Please ensure both images have
         identical width and height dimensions."
        "Your mask and image must be the same size. Please ensure both have identical
         height and width, like 1024x768 pixels."

    A recognised rejection with no cure is worse than an unrecognised one, because it reads
    as handled.

    Both slots are rewritten rather than the offending one, since the message says they must
    AGREE and never says which is wrong — moving both to one known size is the only repair
    that is certain to satisfy it. A URL sitting in either slot's own box is blanked first:
    the site reads the URL in preference to the file, which is how a matched pair silently
    came apart on this very model.

    AND THE SAME DEMAND ABOUT TIME IS ANSWERED FIRST, because none of the machinery below can
    help with it: an audio file and a video file cannot be made "the same size", and rebuilding
    images does nothing for a clip that is four seconds too long. See must_match_in_length."""
    if _heal_means('must_match_in_length', (error_text or '').lower()):
        # A TARGET, NOT A MEASUREMENT. Reading both clips back off the page would mean
        # downloading whatever the slots hold; aiming both at one short, safe length is
        # cheaper and answers the complaint just as well — the site asked for "similar in
        # duration", not for a specific one. Short, because every model that pairs an audio
        # with a video is a talking-head or lipsync model and those have the tightest caps.
        _learn_both_inputs_at_one_length(RUN.model_name, 5.0)
        print("  self-heal: the site wants our audio and video the same length — both will "
              "be picked or trimmed to about 5s from the next attempt")
        return LEARNED
    idxs = await page.evaluate(with_slot_stop(r"""() => {
        VIS_DECL
""" + ACCEPTS_IMAGE_JS + r"""
        const out = [];
        Array.from(document.querySelectorAll('input[type=file]')).forEach((inp, i) => {
            if (acceptsImage(inp)) out.push(i);
        });
        return out;
    }"""))
    if not idxs or len(idxs) < 2:
        # ONE IMAGE CANNOT DISAGREE WITH ITSELF. The site is talking about something this
        # form does not show us, and that is worth the web team seeing.
        print("  self-heal: the site says two files must be the same size, but this form "
              "has fewer than two image slots — leaving it to fail, which is worth "
              "showing the web team")
        return False
    w, h = the_size_two_files_should_share(error_text)
    made = images_at_one_size(len(idxs), w, h)
    if len(made) < 2:
        print(f"  self-heal: could not make {len(idxs)} images at {w}x{h} "
              f"(got {len(made)}) — leaving it to fail")
        return False
    cleared = await _blank_url_boxes_for_slots(page, idxs)
    if cleared:
        print(f"  self-heal: blanked {cleared} URL box(es) that the site would have read "
              f"in preference to these files")
    n = 0
    for slot, path in zip(idxs, made):
        try:
            await _upload_image_smart(page, slot, path)
            n += 1
        except Exception as _ex:
            print(f"  self-heal: slot#{slot} would not take the sized image "
                  f"({str(_ex)[:50]})")
    if not n:
        return False
    print(f"  self-heal: the site says these files must be the same size — put {n} "
          f"different pictures, all exactly {w}x{h}, in the image slots, retrying")
    _save_learned_constraint(RUN.model_name or '', 'input image',
                             {'all_images_same_size': f'{w}x{h}'})
    return True


async def _heal_a_link_the_site_could_not_fetch(page, error_text):
    """Replace every link on this form with one from a host the site has not refused.

    WHICH LINK IT WAS is printed, and that is half the point. The run log for the five
    models that failed this way on 2026-08-26 records the site's complaint and not one of
    the URLs it was complaining about, so neither this app nor the web team could tell
    whether the link was dead, wrongly typed, or simply on a host the backend will not
    fetch. A failure that does not name what it was given cannot be diagnosed by anyone.

    Returns True when at least one box now holds something different."""
    try:
        fields = await page.evaluate(_URL_FIELDS_ON_FORM_JS)
    except Exception as _ex:
        print(f"  self-heal: could not read this form's URL boxes ({str(_ex)[:60]})")
        return False
    if not fields:
        # NOT OUR LINK TO REPLACE. A model can be handed a URL by the site's own picker,
        # or hold one in a control this reader does not see; saying so is honest and
        # leaves the failure visible, which is what a run exists to produce.
        print("  self-heal: the site could not fetch a link, but this form shows no URL "
              "box we filled — leaving it to fail, which is worth showing the web team")
        return False
    props = (schema_for(RUN.model_name or '') or {}).get('properties') or {}
    fixes, said = [], []
    for f in fields:
        old = (f.get('value') or '').strip()
        fam = (_family_a_field_is_asking_for(f.get('label') or '', f.get('placeholder') or '',
                                             list(props), f.get('trackType') or '')
               or _family_of_url(old) or 'image')
        # THE REFUSAL IS RECORDED BEFORE THE REDRAW, so the pool it draws from already
        # excludes what just failed — otherwise the "different" link can be the same one.
        if the_site_refused_this_link(old, error_text):
            said.append(f"{old[:96]} ({fam})")
        pool = [u for u in (url_pool_for(fam) or []) if _host_of(u) != _host_of(old)]
        if not pool:
            pool = [u for u in (url_pool_for(fam) or []) if u != old]
        if not pool:
            continue
        fixes.append({"i": f["i"], "url": random.choice(pool)})
    if said:
        print("  self-heal: the site refused " + "; ".join(said[:3])
              + (f" and {len(said) - 3} more" if len(said) > 3 else ""))
        # PHRASED TO FOLLOW "we". The watcher writes these onto the card as "· we {note}",
        # so a note starting with "the site" came out as "we the site could not fetch …".
        note_heal_gap("gave it " + "; ".join(said[:3]) + ", which it could not fetch",
                      about=error_text)
    if not fixes:
        print("  self-heal: every link on this form was refused and the pool has no other "
              "host for it — leaving it to fail")
        return False
    try:
        n = await page.evaluate(with_slot_stop(_SET_URL_FIELDS_JS), fixes)
    except Exception as _ex:
        print(f"  self-heal: could not rewrite the URL boxes ({str(_ex)[:60]})")
        return False
    if not n:
        return False
    _hosts = sorted({_host_of(x["url"]) for x in fixes})
    print(f"  self-heal: replaced {n} link(s) with media from {', '.join(_hosts)} — "
          f"a host the site has not refused, retrying")
    return True


async def _heal_named_cures(page, error_text, e):
    """The rejections whose message IS the cure, spelled out by the site itself.

    Split from _the_repair_this_message_asks_for the day it was written, per the standing order:
    the healer was already at the long-function ceiling, and a new cohesive branch
    is a function, not another 50 lines on the pile. Returns True when a repair
    landed and Create should be pressed again, LEARNED when a cure could only teach
    the next attempt, and each cure's own answer travels up unflattened."""
    # A0000) THE SITE COULD NOT FETCH A LINK WE PASTED.
    #
    # Five models failed all three attempts on this in one run of twenty (2026-08-26):
    # FFMpeg Compose, FFmpeg Extract frame, FFMpeg Merge audio-video, FLUX 3 (Draft
    # Enhance), LTX v2 [I2V]. Every retry pasted the SAME link, because the only health
    # check was a ranged GET from our own browser and the link answered it — our browser
    # and the site's backend fetcher are different clients with different rules, and no
    # probe from this side can discover what the site's side refuses.
    #
    # The site is the only party who can answer, it answers every time it rejects one, and
    # the answer was being thrown away. So: write the refusal down (it outlives the run and
    # protects every other model that would draw the same link), then re-fill each box from
    # a DIFFERENT HOST in the same attempt. A retry that changes nothing is not a retry.
    if link_is_unreachable(e):
        return await _heal_a_link_the_site_could_not_fetch(page, error_text)
    # A0000b) TWO OF OUR OWN FILES DISAGREE ABOUT THEIR SIZE.
    #
    # Checked BEFORE the size branches further down, which all read "the site named a size"
    # as "make the image that size" — a demand for EQUALITY is a different repair, and
    # "like 1024x768 pixels" would otherwise be read as a limit on one file rather than a
    # size for both. The vocabulary for this has been in the meanings table for weeks with
    # nothing consuming it; Rife and Ideogram v2 (Edit) failed every attempt on it.
    # SIZE OR LENGTH — the cure owns both, so the gate asks the cure's own question. Until
    # 2026-09-10 this asked only about size, and HeyGen's "audio and video lengths are too
    # different" fell through every named cure to the Claude escalation, which had nothing to
    # say; the length branch inside the cure was reachable only from its own test.
    if two_files_must_agree(e):
        return await _heal_two_files_that_must_match(page, error_text)
    # A0000c) THE SITE NAMED THE KIND IT GOT AND THE KIND IT WANTED. Nothing to infer.
    if 'invalid content type' in e:
        return await _heal_a_file_of_the_wrong_kind(page, error_text)
    # A0000e) A START WE SET IS AT OR PAST ITS END. Two models, two teams' wording, one
    # complaint — and in both the cure is a smaller start, not a different file.
    if a_start_is_not_before_its_end(error_text):
        return await _heal_a_start_that_is_not_before_its_end(page, error_text)
    # A0000d) A CHOICE ALREADY MADE ON THIS FORM NOW REQUIRES ANOTHER FIELD, and the
    # schema said so before we ever submitted. Only fires when the schema agrees, so it
    # cannot invent a field out of the prose.
    # THE GATE HAS TO MATCH THE SITE'S PLAINEST WORDING TOO, and it did not. Lightx
    # Relight's rejection is "relight_condition_image_url is required when
    # relight_condition_type is 'ref', 'hdr', or 'bg'" — no "also", no "either" — so this
    # branch was skipped and the message fell through to the invalid-choice branch, which
    # read the three quoted values as a menu and PRESSED "Ref". That turns ON the very
    # condition demanding the missing field. A heal that makes the rejection more true is
    # worse than none, and it took a live run to see it.
    if re.search(r'\b(also|either|at least one|in addition)\b|\bis required\b'
                 r'|\brequired (?:when|if|for)\b', e):
        _cure_said = await _heal_a_field_the_site_says_is_also_needed(page, error_text)
        if _cure_said:
            return _cure_said
    # A00a) WE SENT TOO MUCH — see the function. A timeout that says "try simplifying your
    # request" is not the site being slow; it is the site telling us what to do about it.
    _cure_said = await _heal_a_request_that_was_too_much(page, error_text)
    if _cure_said:
        return _cure_said
    # A000) THE SITE NAMES THE CURE ITSELF, in whole sentences (both from the
    # 2026-08-24 127-model run, both previously "we could not work out which
    # control the site wanted"):
    #   - "Negative prompts are not supported. Please remove any negative prompts
    #     to continue." (Lyria 3) → blank the negative-prompt box and re-press.
    #   - "We can't process requests that combine image and audio. Please send
    #     them as separate requests." (Bytedance Seed Audio) → clear the slot that
    #     is NOT the model's own medium and re-press: an audio model keeps its
    #     audio, anything else keeps its image.
    if ('negative prompt' in e and ('not supported' in e or 'remove' in e)):
        cleared = await page.evaluate(with_slot_stop("""() => {
            VIS_DECL
            for (const lab of document.querySelectorAll('.generation-field-label')) {
                if (!/negative/i.test(lab.textContent || '')) continue;
                let block = lab.parentElement;
                for (let i = 0; i < 3 && block; i++, block = block.parentElement) {
                    const box = block.querySelector('textarea, input[type="text"]');
                    if (box && vis(box)) {
                        const set = Object.getOwnPropertyDescriptor(
                            box.tagName === 'TEXTAREA'
                                ? window.HTMLTextAreaElement.prototype
                                : window.HTMLInputElement.prototype, 'value').set;
                        set.call(box, '');
                        box.dispatchEvent(new Event('input', {bubbles: true}));
                        return true;
                    }
                }
            }
            return false;
        }"""))
        if cleared:
            print("  self-heal: the site said negative prompts are not supported — "
                  "blanked the Negative Prompt box, re-pressing Create")
            return True
    if ('combine image and audio' in e
            or ('combine' in e and 'separate request' in e)):
        _keep_audio = (RUN.model_type or '').upper() in ('T2A', 'A2A')
        _drop = 'image' if _keep_audio else 'audio'
        _did = False
        for _ in range(3):
            if not await _clear_media_slot(page, _drop):
                break
            _did = True
            await page.wait_for_timeout(250)
        if _did:
            print(f"  self-heal: the site refuses image+audio together — cleared the "
                  f"{_drop} slot (this model's own medium stays), re-pressing Create")
            return True
    return False


async def _heal_an_image_over_a_stated_ceiling(page, error_text, e):
    """An image that is too big, where the site states a CEILING rather than an exact size.

    Different repair from the exact-size branch, and it was costing an attempt every time.
    CogView 4, from a live run: "Your image is too large. Please use one with a maximum
    resolution of 1920x1080 pixels to proceed." It succeeded on the retry, so nothing looked
    broken — but one of that model's three attempts went on being told a limit we already had
    in writing.

    A ceiling is easier to satisfy than an exact size: an image AT the stated size is within
    it, so the same picture-making the exact-size branch uses answers this too. Learned as well
    as fixed, so the next run does not have to be told again.

    THREE ANSWERS, because the dispatcher needs all three: True — a picture at the ceiling is
    in the slot, press Create again; False — this IS the complaint but nothing could be done
    (no image field, or the slot would not take the picture), so the dispatcher stops and the
    failure stands; None — not this complaint at all, keep looking. Lifted out of the dispatcher
    on 2026-09-10 when the split of True from LEARNED (A13) pushed that function past the
    long-function ratchet; the branch was already a cure in everything but name."""
    _max = (re.search(r'maximum\s+resolution\s+of\s*(\d{2,5})\s*[x×]\s*(\d{2,5})',
                      error_text, re.I)
            or re.search(r'(?:no larger than|at most|not exceed|smaller than|up to)'
                         r'\D{0,14}(\d{2,5})\s*[x×]\s*(\d{2,5})', error_text, re.I))
    if not (_max and ('too large' in e or 'too big' in e or 'maximum' in e or 'exceed' in e)):
        return None
    _mw, _mh = _max.group(1), _max.group(2)
    if await page.locator('input[type="file"]').count():
        _fit = image_at_exact_size(_mw, _mh)
        if _fit and await _replace_image_in_slot(page, _fit):
            print(f'  self-heal: the site allows at most {_mw}x{_mh} — replaced the '
                  f'image with one at exactly that size, retrying')
            _save_learned_constraint(RUN.model_name or '', 'input image',
                                     {'max_pixels': f'{_mw}x{_mh}'})
            return True
        print(f'  self-heal: the site allows at most {_mw}x{_mh} and an image that size '
              f'could not be put in the slot')
    else:
        print(f'  self-heal: the site says an image may be at most {_mw}x{_mh}, but this '
              f'model has no image field — leaving it to fail, which is worth showing '
              f'the web team')
    return False


async def _ask_claude_to_heal(page, error_text):
    """Ask Claude whose mistake this rejection is, and — only if it is OURS — what to set.

    Returns True when a repair landed and Create should be pressed again. Never raises."""
    model = RUN.model_name or ""
    if not model or model in _CLAUDE_HEAL_ASKED:
        return False
    if classify_error(error_text) in _NEVER_OURS:
        return False
    _CLAUDE_HEAL_ASKED.add(model)
    try:
        inventory = await page.evaluate(_FORM_INVENTORY_JS)
    except Exception:
        inventory = []
    if not inventory:
        return False
    payload = {"model": model, "category": RUN.model_type or "",
               "error": str(error_text)[:500],
               "fields": inventory}
    if not (_claude.may_a_run_ask() and _claude.is_available()):
        # The lesson is not lost — it waits for the next run that can ask.
        _claude.queue_question("selfheal", payload)
        return False
    lines = []
    for f in inventory:
        line = f"- {f['name']}"
        if f.get("value"):
            line += f" (currently: {f['value']})"
        line += _claude.choices_line(f.get("options"))
        lines.append(line)
    prompt = (
        "An automated QA app fills generation forms on a media site like a customer would. "
        f"The site rejected a generation on the model '{model}' with this message:\n\n"
        f"  {str(error_text)[:500]}\n\n"
        "The form's fields right now:\n" + "\n".join(lines) + "\n\n"
        "First decide WHOSE mistake this rejection is. It is the APP's only when the message "
        "clearly complains about a VALUE the app chose in one of the fields above. Anything "
        "about the site's own processing, availability, plan, credits, or anything you cannot "
        "tie to a listed field is the SITE's — the app exists to surface those, never to hide "
        "them.\n\n"
        "Answer with ONLY one JSON object, nothing else:\n"
        '  {"whose": "site", "why": "<one short sentence>"}\n'
        "or\n"
        '  {"whose": "app", "field": "<a field name from the list>", '
        '"value": "<the value to set>", "why": "<one short sentence>"}\n\n'
        "Rules for an app verdict: the field MUST be one from the list; if that field has "
        "listed choices the value MUST be one of them verbatim; never the prompt field; the "
        "value must directly answer the rejection. If unsure, say site."
    )
    answer = _claude.ask(prompt, timeout=75, purpose="self-heal")
    if not answer:
        _claude.queue_question("selfheal", payload)
        return False
    verdict = _parse_heal_answer(answer)
    if not verdict:
        print("  self-heal: Claude's answer was not usable — leaving the failure as it stands")
        return False
    if verdict.get("whose") != "app":
        print("  self-heal: Claude judged this the WEBSITE's own failure — leaving it to "
              f"fail visibly ({str(verdict.get('why') or '')[:100]})")
        return False
    field = str(verdict.get("field") or "").strip()
    value = str(verdict.get("value") or "").strip()
    names = {f["name"].lower(): f for f in inventory}
    match = names.get(field.lower()) or next(
        (f for f in inventory if field.lower() in f["name"].lower()
         or f["name"].lower() in field.lower()), None)
    if not (field and value and match) or "prompt" in match["name"].lower():
        print(f"  self-heal: Claude named a field the form does not show ({field!r}) — refused")
        return False
    # A FILE OR A LINK IS NOT A VALUE ANYONE CAN TYPE. The learner below already refused to
    # remember a value for such a field; this writer did not, and on 2026-09-28 it put the
    # words "a video file (.mp4)" into a video URL box — the site answered "Failed to
    # construct 'URL': Invalid URL" and the attempt was spent. Same rule, both writers.
    if names_a_file_or_a_location(match["name"]):
        print(f"  self-heal: Claude's value {value!r} would go into {match['name']!r}, which "
              "takes a file or a link, never a phrase — refused")
        return False
    if match.get("options") and value.lower() not in [o.lower() for o in match["options"]]:
        print(f"  self-heal: Claude's value {value!r} is not one of {match['name']!r}'s own "
              "choices — refused")
        return False
    # A NUMBER IS NOT AN ENUM, and sending one through the enum setter is how a correct
    # diagnosis still failed. Chrono Edit (LoRA : Upscaler) was refused three attempts running
    # for an output that would exceed the site's 2K limit; the verdict named the right field
    # and the right value — Upscale Factor → 2 — and then:
    #
    #     self-heal: could not set 'Upscale Factor' to '2' — the setter found no control
    #
    # because that field is a slider, and the enum setter only knows dropdowns and button
    # groups. The number setter beside it handles sliders, dropdowns AND number boxes, and
    # was never reachable from here. So a field with no listed choices whose value is a
    # number goes to the setter that can write one, and the enum setter stays the fallback.
    _as_number = None
    if not match.get("options"):
        try:
            _as_number = float(value.replace(',', '').strip())
        except (TypeError, ValueError):
            _as_number = None
    did = False
    if _as_number is not None:
        did = await _put_a_number_on(page, match["name"], _as_number, [_as_number])
    if not did:
        did = await _set_enum_field(page, match["name"], [value])
    if not did:
        print(f"  self-heal: could not set {match['name']!r} to {value!r} — the setter found "
              "no control")
        return False
    # THE LESSON, so the same mistake is never made twice: recorded in the same store the
    # deterministic healer writes, which the proactive pre-Create replay reads next run —
    # from then on this repair needs no Claude at all.
    # A CEILING FOR A NUMBER, A CHOICE FOR A CHOICE. Filing "2" as the only value this slider
    # accepts would pin it there for every future run, and a run exists to exercise the model
    # across its range — a ceiling stops the refusal without freezing the field.
    _kept = True
    if _as_number is not None:
        _save_learned_constraint(model, match["name"], {'max': _as_number})
    else:
        # SAY WHAT ACTUALLY HAPPENED. The store refuses some lessons on purpose (an example
        # is not a value; a path has no choices), and this line claimed "remembered" either
        # way — a log that says a lesson stuck when it did not is how the same failure gets
        # investigated twice.
        _kept = bool(remember_accepted_options(model, match["name"], [value]))
    print(f"  self-heal: Claude judged this OUR mistake — set {match['name']!r} to {value!r} "
          f"({str(verdict.get('why') or '')[:100]}); "
          + ("remembered for future runs" if _kept else "applied this once, not remembered"))
    return True


_parse_heal_answer = _claude.parse_one_json_object


async def _reactive_self_heal(page, error_text):
    """Run the repair this message asks for, and RECORD WHAT IT WROTE.

    THE CENSUS COULD NOT NAME THE ONE WRITER THAT MATTERED. Printed at Create, it says who
    last set each box — "← set by fill_prompt", "← set by fill_missing_required_groups" —
    and on 2026-09-08 the box that had been overwritten was the only one with no name
    against it:

        textarea  'PATH' = 'https://v3.fal.media/files/rabbit/F6dvKPFL9VzK'

    The writer was a healer, and the whole heal layer was exempt from the attribution: it
    is recorded by the profile-fill timer, which heals do not go through. So the layer most
    likely to write something surprising was the one layer that never signed its work, and
    finding the culprit took three runs instead of reading one line.

    WRAPPED HERE, ONCE, rather than at the three call sites — a rule with three callers is
    how this project loses rules — and around the dispatcher rather than inside each branch,
    so every repair that exists today and every one added later is covered without being
    asked to remember."""
    try:
        # A BASELINE, not a claim. Blaming nobody for what the form already held is the
        # whole point — see baseline_only.
        await _note_what_this_pass_wrote("self-heal", (page,), seed_if_new=True)
    except Exception:
        pass                       # attribution is diagnostics; it never fails a run
    try:
        return await _the_repair_this_message_asks_for(page, error_text)
    finally:
        try:
            await _note_what_this_pass_wrote("self-heal", (page,))
        except Exception:
            pass


async def _the_repair_this_message_asks_for(page, error_text):
    """SELF-HEALING: parse a server-rejection error for a mistake WE can correct
    from the message itself, apply the fix in the DOM, and return True so the
    caller retries Create — no human needed. A cure that could only write a lesson
    down for the next attempt returns LEARNED instead (see the sentinel at the top
    of this module): truthy, so the search stops, but not a licence to press Create
    again on an unchanged form. Only ever fixes OUR-side mistakes
    the error explicitly describes; never masks a genuine site failure. Handles:
      • over-long text  → truncate the main prompt
      • invalid enum choice ("choose from: A, B, C") → set the field to A
      • wrong discrete number ("such as 81, 85")     → set the field to 81
    Best-effort; returns False if nothing applicable was found."""
    if not error_text:
        return False
    # NOTHING WE DID IS WRONG WITH A TRANSIENT SITE ERROR, so there is nothing to heal.
    #
    # "We're experiencing a temporary technical issue. Please try again in a few moments" is the
    # site saying it is unwell. Every branch below exists to correct something WE got wrong, so
    # running them on this can only produce a wrong repair or a wrong complaint — and it produced
    # the complaint: the prerequisite pass read "please try" as a request, went hunting for a
    # switch, found nothing, and appended "we could not work out which control the site wanted
    # turned on" to a failure that was never about a control. Four cards carried that line in one
    # run, all four for this same message.
    #
    # The run already classifies these — it is how a transient avoids spending one of the three
    # attempts — so this asks the same question rather than inventing a second opinion.
    if classify_error(error_text) == "TRANSIENT":
        return False
    e = error_text.lower()
    try:
        _cure_said = await _heal_named_cures(page, error_text, e)
        if _cure_said:
            return _cure_said
        # A00a) AN IMAGE THAT IS TOO BIG, where the site states a CEILING rather than an exact
        # size. Its own cure (below the dispatcher); None means "not this complaint, keep looking".
        _cure_said = await _heal_an_image_over_a_stated_ceiling(page, error_text, e)
        if _cure_said is not None:
            return _cure_said

        # A00) AN IMAGE OF THE WRONG SIZE, which no choice from the pool can fix.
        #
        # Kandinsky v5 was rejected three times in a row with "The image you uploaded isn't the
        # right size. Please use an image that is 768 pixels wide and 512 pixels tall", and then
        # Create stayed dead - which reached the card as the opaque "a required field is likely
        # missing or invalid". The model states its sizes in its own tooltip (768x512, 512x768,
        # 512x512) and the curated pool holds NOT ONE image at any of them.
        #
        # Picking a different file cannot satisfy a demand for exact dimensions - the file has to
        # be MADE. The message gives both numbers, so there is nothing to infer.
        _dims = re.search(r'(\d{2,4})\s*pixels?\s*wide.{0,24}?(\d{2,4})\s*pixels?\s*(?:tall|high)',
                          error_text, re.I)
        if not _dims:
            # The other way the site writes it: "must be 768x512" / "use 768 x 512".
            _dims = re.search(r'(?:must be|use|requires)\D{0,12}(\d{2,4})\s*[x×]\s*(\d{2,4})',
                              error_text, re.I)
        if _dims:
            _w, _h = _dims.group(1), _dims.group(2)
            # NO IMAGE SLOT MEANS IT IS NOT TALKING ABOUT AN UPLOAD, whatever the words say.
            #
            # Kandinsky v5 is TEXT-to-video and has no file input at all, yet the site refuses it
            # with "The image you provided is not the correct size. Please ensure your image is
            # exactly 768 pixels wide by 512 pixels tall." There is no image, and there is nowhere
            # to put one — an earlier version of this branch built the picture anyway and then
            # reported that it could not find a slot, which is a true statement about the wrong
            # problem.
            #
            # The model's own Resolution tooltip lists 768x512, 512x768 and 512x512 as the sizes
            # of the generated VIDEO. So on a form with no image slot the numbers are read as a
            # resolution and set on the picker, which is what the site is actually asking for.
            if not await page.locator('input[type="file"]').count():
                for _subj in ('resolution', 'size', 'aspect'):
                    if await _set_enum_field(page, _subj, [f'{_w}x{_h}', f'{_w}×{_h}']):
                        print(f'  self-heal: the site named {_w}x{_h} on a form with no image '
                              f'field — set the resolution to it, retrying')
                        return True
                print(f'  self-heal: the site says an image should be {_w}x{_h}, but this model '
                      f'has no image field and no {_w}x{_h} setting — leaving it to fail, which '
                      f'is worth showing the web team')
                return False
            _sized = image_at_exact_size(_w, _h)
            if _sized:
                if await _replace_image_in_slot(page, _sized):
                    print(f'  self-heal: the site asked for {_w}x{_h}; made one at that exact '
                          f'size and re-uploaded it')
                    return True
                print(f'  self-heal: made a {_w}x{_h} image but could not find an image slot '
                      f'to put it in')
            else:
                print(f'  self-heal: the site asked for {_w}x{_h} and one could not be made '
                      f'(no source image, or ffmpeg is not on PATH)')
        # A02) A LONGER VIDEO NEEDS PARTICULAR SETTINGS, and the site says which. Verbatim:
        #
        #      For videos over 10 seconds, please use 25 frames per second (FPS) and 1080p
        #      resolution.
        #
        # LTX 2 (Fast) publishes this in its own Duration tooltip — "Durations longer than 10
        # seconds (12, 14, 16, 18, 20) are only supported with 25 FPS and 1080p resolution" —
        # and we submitted 16 seconds at 2160p, and 12 seconds at 50 FPS, and were refused each
        # time. Read back off the site's API afterwards, that is exactly what those records say.
        #
        # THE DURATION IS KEPT AND THE OTHER TWO ARE MOVED. A longer video is the more
        # interesting thing to be testing, and the site is not objecting to it — it is objecting
        # to the combination. Shortening the clip would satisfy the rule by giving up the part
        # under test, which is the wrong way round.
        #
        # Both fields are pickers on this form, so the same enum setter that handles every other
        # named value does the work; nothing model-specific is hardcoded. The numbers come out
        # of the message, so a model that states different ones is served by the same branch.
        if ('second' in e and ('fps' in e or 'frames per second' in e)
                and re.search(r'(?:resolution|1080p|720p|480p)', e)):
            _fps = re.search(r'(\d{1,3})\s*(?:frames per second|fps)', e, re.I)
            _res = re.search(r'(\d{3,4}p)', e, re.I)
            if _fps and _res:
                # THE FIELD IS CALLED "Frames per Second" ON THE FORM, and "FPS" only in the
                # message. Looking for one word and not the other is how this branch set the
                # resolution correctly and left the frame rate exactly as the site had just
                # refused it — caught because the check asserted BOTH values rather than that
                # something had been repaired.
                _did_fps = False
                for _subj in ('frames per second', 'fps', 'frame rate'):
                    _did_fps = await _set_enum_field(page, _subj, [_fps.group(1)])
                    if _did_fps:
                        break
                _did_res = await _set_enum_field(page, 'resolution', [_res.group(1)])
                if _did_fps or _did_res:
                    print(f"  self-heal: a video this long needs {_fps.group(1)} FPS at "
                          f"{_res.group(1)} — set what the site asked for, retrying")
                    return True

        # A01) THE AVATAR WILL NOT DO WHAT WAS ASKED. Verbatim, from HeyGen Avatar 4:
        #
        #      This video avatar doesn't support the requested feature. Please choose another
        #      avatar or a different video generation option.
        #
        # Two knobs named and no way to tell which is at fault from the sentence — but the
        # site's own record settles it. The owner got this model through by hand, and the only
        # difference from our attempts was the STYLE: theirs was Auto, ours were Steampunk,
        # Anime Figure, Classic Anime, Vintage. One of our attempts used the same framing as
        # theirs and a Classic Anime style, and still failed, which is what rules the framing
        # out and the style in.
        #
        # So the STYLE goes back to Auto and the avatar is left alone. That is the right way
        # round for what this app is for: the avatar is the thing being tested, the style is
        # decoration on top of it, and backing off the decoration keeps the model under test
        # rather than swapping it for an easier one. Only ever applied when the site has
        # actually refused — a model whose avatar accepts a style is still exercised with one.
        if ('support the requested feature' in e
                or ('choose another avatar' in e or 'select another avatar' in e)):
            try:
                if await select_style(page, NO_STYLE):
                    print("  self-heal: the avatar refused the style — set it back to Auto, "
                          "retrying")
                    return True
            except Exception:
                pass

        # A02b) WHAT THE SITE SAID ABOUT ONE FIELD — five readings, in order. See the function.
        _cure_said = await _heal_what_the_site_said_about_a_field(page, error_text, e)
        if _cure_said:
            return _cure_said

        # A0) A SWITCH THAT DEPENDS ON ANOTHER SWITCH. Three models have now been rejected for
        #     this, each phrasing it differently ("To use advanced lighting (PBR), please
        #     ensure texturing is also enabled", "To use animation, you must also enable
        #     rigging"). Hardcoding the pairs means fixing the third after it fails, then the
        #     fourth — so the rejection itself is read, the switch is turned on, and the pair
        #     is written to the learned-constraints file. The next run applies it before Create
        #     and never pays for the lesson again.
        _cure_said = await heal_prerequisite_from_error(page, RUN.platform_name or RUN.model_name,
                                             error_text)
        if _cure_said:
            return _cure_said

        # A) TEXT TOO LONG → shorten the main prompt. (Exclude URL/file errors.)
        if (('too long' in e or 'shorten' in e or 'reduce the length' in e
             or 'maximum length' in e or 'exceeds the maximum' in e)
                and 'url' not in e and 'file' not in e):
            changed = await page.evaluate(with_slot_stop("""() => {
                // Shorten EVERY long visible textarea, not just the largest —
                // some models (F5 TTS voice-clone) have two long text fields
                // (reference transcript + text to speak) and the server rejects
                // if EITHER is over the limit. Cut to a hard, safely-small cap
                // at a word boundary so one pass is enough (a fixed cap, not a
                // percentage, since a percentage of an already-huge value can
                // still be over the limit — which is exactly what happened).
                const CAP = 120;
                const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;
                let n = 0;
                Array.from(document.querySelectorAll('textarea'))
                    .filter(t => VISIBLE(t) && (t.value||'').length > CAP)
                    .forEach(t => {
                        let v = t.value.slice(0, CAP);
                        const sp = v.lastIndexOf(' ');
                        if (sp > 40) v = v.slice(0, sp);   // don't cut mid-word
                        setter.call(t, v.trim());
                        t.dispatchEvent(new Event('input',{bubbles:true}));
                        t.dispatchEvent(new Event('change',{bubbles:true}));
                        n++;
                    });
                return n;
            }"""))
            if changed:
                print(f"  self-heal: input too long → shortened {changed} text field(s), retrying")
                return True
        opts = _enum_options_from_error(e, error_text)
        # A CONDITION IS NOT A MENU - and the guard belongs on THIS block, not on the whole
        # function. Until 2026-09-10 the enum block returned False from the dispatcher on any
        # "X is required when Y is Z" message, so the number cure, the file cure, the three
        # named cures, the final-attempt clear and the Claude escalation never ran for it.
        if not re.search(r'\bis required\b|\brequired (?:when|if|for)\b', e):
            # the field's subject noun ("voice", "model", "style"…). Server
            # phrasings vary a LOT for the same field ('the voice you selected',
            # 'is not an available option', 'no longer supported'), so a plain
            # "word after available/the" grab is unreliable — it pulled the
            # generic "option" out of 'not an available option' and then searched
            # near a field that doesn't exist. First look for any KNOWN enum-field
            # noun anywhere in the message; only fall back to positional grabs.
            subj = ''
            _SUBJ_VOCAB = ('voice', 'speaker', 'style', 'language', 'accent',
                           'emotion', 'character', 'preset', 'model', 'format',
                           'resolution', 'quality', 'effect', 'mode', 'ratio')
            vm = re.search(r'\b(' + '|'.join(_SUBJ_VOCAB) + r')\b', e)
            if vm:
                subj = vm.group(1)
            else:
                sm = (re.search(r'\bthe\s+([a-z ]{2,20}?)\s+you\s+(?:selected|chose|entered|provided)', error_text, re.I)
                      or re.search(r'\b(?:available|valid|supported|unsupported)\s+([a-z]{3,20})\b', error_text, re.I)
                      or re.search(r'\bdifferent\s+([a-z]{3,20})\b', error_text, re.I))
                if sm:
                    subj = sm.group(1).strip().lower().split()[-1]
            # A WORD FROM THE SENTENCE IS NOT ALWAYS A VALUE. The option extractor reads
            # quoted and listed tokens out of the message, and a message that merely
            # MENTIONS a control lends it words: "it mentions useurl" produced the option
            # 'url', which was then typed into a URL box, and the site answered "Failed to
            # construct 'URL': Invalid URL" (FFmpeg API (Extract frame), 2026-08-26). A
            # candidate that is plainly the name of a control, or a bare type word, is not
            # an answer to anything — and setting a field to one is worse than leaving it.
            _NOT_A_VALUE = {
                'url', 'urls', 'useurl', 'use url', 'file', 'files', 'image', 'video',
                'audio', 'true', 'false', 'null', 'none', 'value', 'field', 'input',
                'text', 'prompt', 'link', 'upload',
                # AND ORDINARY ENGLISH, which the sentence-based passes hand over when they
                # find no list. "Please use the format 'WIDTHxHEIGHT'" yielded 'the', and
                # that was not merely typed into a box — it was WRITTEN DOWN, and
                # learned_constraints carried {"format": {"accepts": ["the"]}} against Smart
                # Resize into every later run. A wrong lesson outlives the attempt that
                # produced it, so the filter has to catch the word before it is learned.
                'the', 'a', 'an', 'such', 'like', 'this', 'that', 'your', 'our', 'one',
                'either', 'both', 'and', 'or', 'for', 'with', 'format', 'example',
                'instead', 'other', 'another', 'please', 'valid', 'supported',
            }
            # NOR IS A DESCRIPTION OF THE SHAPE AN ANSWER. Smart Resize failed every
            # attempt of the run of 25 August with
            #
            #     "The image size you entered isn't valid. Please use the format
            #      'WIDTHxHEIGHT', like '1920x1080'."
            #
            # and the extractor read TWO quoted tokens: the template and the example. The
            # template sorted first, so the box was set to the literal text WIDTHxHEIGHT
            # and the site said the same thing again. The site had already offered a real
            # value in the same sentence — it always does, because a template alone would
            # be useless to a person too.
            #
            # A template is uppercase words joined by a separator and carrying no digits:
            # WIDTHxHEIGHT, W:H, HH:MM:SS. That shape excludes the real uppercase enum
            # members this project has met — TURBO, BALANCED, QUALITY (no separator) and
            # F5-TTS (has a digit) — so it removes placeholders without touching values.
            # AND A CONDITION IS NOT A MENU. "X is required when Y is 'ref', 'hdr', or 'bg'"
            # quotes three values, and reading them as choices made this branch press "Ref"
            # on Lightx Relight — switching ON the condition that demanded the missing
            # field. The values in that sentence describe WHEN something is needed; they are
            # not an invitation to pick one. The branch that owns this shape runs earlier.
            _looks_like_a_template = re.compile(r'^[A-Z]{1,12}(?:[:xX×/_-][A-Z]{1,12})+$')
            opts = [o for o in (opts or [])
                    if str(o).strip().lower() not in _NOT_A_VALUE
                    and not _looks_like_a_template.match(str(o).strip())]
            opts = _minus_what_another_field_rules_out(opts, subj)
            if opts:
                did = await _set_enum_field(page, subj, opts)
                # AND THE BOX UNDER THE LABEL, for the same reason the conditional-
                # requirement heal needed it: _set_enum_field identifies a control by its
                # own and its ancestors' text, which finds nothing when the label is a
                # plain sibling of the field.
                if not did and subj:
                    for _o in opts:
                        if await set_the_box_under_the_label(page, subj, _o, loose=True):
                            did = 'text-under-label'
                            break
                if did:
                    print(f"  self-heal: invalid choice → set an allowed value ({did}), retrying")
                    # AND REMEMBER WHAT IT SAID IT ACCEPTS, so the first attempt next time is
                    # not spent being told again. A published enum can list a value the server
                    # refuses — Ideogram v3 (Transparent) advertises FLASH for Rendering Speed
                    # and answers "not valid, please select one of 'TURBO', 'BALANCED', or
                    # 'QUALITY'". Nothing on our side can know that in advance; once the site
                    # has spelled out the list, offering the refused value again is a wasted
                    # attempt on a known answer.
                    #
                    # Keyed on the subject noun the message used, which is the same thing the
                    # setter just matched the control by — so what is stored is a label the
                    # filler can find again.
                    if subj:
                        remember_accepted_options(RUN.model_name, subj, opts)
                    return True

        # C) WRONG DISCRETE NUMBER — "such as 81, 85, or another valid option".
        _cure_said = await _heal_a_number_the_error_names(page, e, error_text)
        if _cure_said:
            return _cure_said
        _cure_said = await _heal_a_file_the_model_would_not_take(page, e)
        if _cure_said:
            return _cure_said

        # C2) THE SITE NAMED A FIELD AND SAID NOTHING ELSE ABOUT IT.
        #
        # "Invalid form configuration. Validation failed for field \"Strength\"" — which field
        # is wrong, and not one word about what would be right. Every branch above reads the
        # cure out of the complaint, so every one of them looks at this and correctly declines,
        # and Patina - Material failed the same way on every attempt with nothing to learn from.
        #
        # The cure is not in the message; it is in the schema. Placed here, after everything
        # that has real information, so a message that DOES say what it wants is still answered
        # with what it asked for — and before D, which only fires on a model's last attempt and
        # can only clear TEXT fields, which is no use to a number.
        # C2-C4, EACH READING THE SITE'S OWN WORDS, tried in order of how strong a signal
        # the message carries. Written as a list rather than three more if/return pairs — the
        # chain above is the longest function in the engine and every new repair lengthened
        # it, so the ones that share a shape now share a line.
        #
        #   would_only_name    the site named a field and nothing else; answer with its default
        #   named_choice       "couldn't download the font you selected" — the field's own
        #                      tooltip lists values that need no fetching
        #   wants_the_url_form this LoRA variant refuses the repository pair and says it wants
        #                      "a publicly available HTTP(S) link"
        for _repair in (_heal_a_field_the_site_would_only_name,
                        _heal_a_named_choice_the_site_could_not_fetch,
                        _heal_a_lora_that_wants_the_url_form):
            _cure_said = await _repair(page, error_text)
            if _cure_said:
                return _cure_said

        # D) FINAL-ATTEMPT LAST RESORT — a generic "your value isn't valid / pick
        #    from the list" rejection with NO allowed options given (so B/C can't
        #    set one, e.g. HeyGen's "The style you chose isn't available. Please
        #    pick a style from the provided list." — its Style Id text field got
        #    stuffed with random prose). Try the normal (with-value) fill a couple
        #    times first; ONLY on this model's LAST attempt, clear EVERY
        #    non-required text field (except the prompt) and resubmit empty (user
        #    directive). Gated on the final attempt via the fail counter so it
        #    doesn't throw away good randomized values on earlier tries.
        _reject = any(p in e for p in (
            "isn't an option", "is not an option", "not an option", "not a valid",
            "not valid", "invalid", "not available", "no longer available",
            "pick a different", "choose a different", "from the list", "from the provided",
            "not recognized", "not supported", "please select", "not one of",
            "must be one of", "isn't supported", "is not supported", "isn't a valid",
            "is not a valid"))
        _is_content_err = any(p in e for p in ("url", "file", "credit", "download", "access", "upload"))
        if _reject and not _is_content_err:
            _nm = RUN.model_name or ""
            _is_final_attempt = _model_fail_counts.get(_nm, 0) >= (MAX_MODEL_ATTEMPTS - 1)
            if _is_final_attempt:
                # _clear_secondary_text_fields prints exactly which fields it
                # blanked; we only add the "why" here when it actually cleared any.
                _cl = await _clear_secondary_text_fields(page)
                if _cl:
                    print("  self-heal: FINAL attempt — value still rejected, resubmitting with those fields empty")
                    return True
    except Exception as _he:
        print(f"  self-heal error: {_he}")
    # NOTHING MATCHED — the error no rule recognises. This is exactly the moment the owner
    # named ("errors should be opportunities to learn/heal in real time"): ask Claude whose
    # mistake it is, heal only an app-side one, queue the question when nothing can answer.
    try:
        _cure_said = await _ask_claude_to_heal(page, error_text)
        if _cure_said:
            return _cure_said
    except Exception as _ce:
        print(f"  self-heal: the Claude escalation itself failed ({_ce})")
    return False
