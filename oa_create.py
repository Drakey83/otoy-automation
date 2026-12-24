"""Pressing Create, and recording that we did.

The single most consequential click in the app: everything before it is free, everything after
it costs credits. So this is deliberately the most careful code here.

WHAT IT GUARDS AGAINST, all of it learned the expensive way:

  * PRESSING TWICE. A double press is a double charge, and the site sometimes submits on its
    own when a setting changes — so a press is recorded the instant it happens, in a permanent
    file, and the site's own network traffic is watched so a submission WE did not make is
    still noticed.
  * PRESSING TOO EARLY. A form that looks complete may still have an upload resolving. Create
    then goes through against a file reference that points at nothing.
  * READING THE PAGE WRONG. The site prints banners that are not errors — 'Last provided
    file:', 'Supported formats:' — and capturing one as the failure reason destroys the real
    error and teaches the automation nothing.
"""
import json
import os as _os
import random
import re
import time
from datetime import datetime

import environment_config as _env_cfg
import oa_masks as _masks_mod
from oa_slot_boundary import with_slot_stop
from oa_cancel import _stop_requested
from oa_current_model import RUN, FORM_AT_SUBMIT
from oa_form_prefill import (
    what_the_form_is_about_to_send,
    _apply_conditional_setting_rules, _enforce_published_field_rules)
from oa_form_fillers import (
    _fill_a_published_entry_shape, _fill_ffmpeg_form, _fill_visible_urlmode_image_fields)
from oa_ledger import _ledger
from oa_field_pairs import the_switch_a_field_requires
from oa_model_knowledge import (
    fields_that_cannot_be_combined, fields_that_must_reference_something_real,
    schema_for, the_kind_of_media_a_field_takes, the_kind_this_model_keeps,
    the_label_the_site_shows_for,
    values_a_switch_requires, values_the_description_lists)
from oa_navigation import recover_if_the_page_crashed
from oa_learning import _DOUBLE_REPORTED
from oa_media_pools import (
    _AUDIO_EXTS, _IMG_EXTS, _VIDEO_EXTS, _audio_pool_for_model, _image_pool_for_model,
    _pick_local_media, _video_pool_for_model,
)
from oa_phase import PHASE
from oa_upload import (
    _SLOT_FOLDERS, _SLOT_LOADED, _UPLOAD_TRACKER,
    place_file_in_slot, forget_slot_upload,
    _clear_media_slot, _upload_image_smart, _verify_and_fix_file_types, _wait_uploads_idle,
)
from oa_platform_picks import _populate_all_empty_file_slots
from oa_widgets import _set_enum_field, _step


PENDING_CONFIRMATIONS_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "pending_confirmations.json")


# Presses seen this process, per model — the basis of the in-process duplicate
# warning. Keyed by model name, value is a list of ISO timestamps.
_SUBMIT_PRESSES = {}


def _ledger_queue_scan(ident, jobs_by_status, matched_job=None, status=None):
    """Record the queue job our press produced — and flag it when the site shows
    MORE than one job for this model around our submission time.

    This is the authoritative double-submit detector, because it reads the site's
    own queue rather than trusting our own bookkeeping. It is the check that was
    missing: the pairs of jobs 1.5s apart were sitting in this exact API the
    whole time, and nothing ever looked for a second one.
    """
    try:
        name = (ident.get("search_name") or ident.get("name") or "").strip().lower()
        if not name:
            return
        try:
            sub_ms = datetime.fromisoformat(ident["submitted_at"]).timestamp() * 1000
        except Exception:
            sub_ms = None
        if matched_job is not None:
            _ledger("queue_job", model=ident.get("search_name") or ident.get("name"),
                    job_id=matched_job.get("id"), status=status,
                    phase="edit" if PHASE.is_edit_test else "main")
        mine = []
        for _status, jobs in (jobs_by_status or {}).items():
            for j in jobs or []:
                if (j.get("model") or j.get("label") or "").strip().lower() != name:
                    continue
                q = (j.get("timestamps") or {}).get("queuedAt") or j.get("timestamp")
                if sub_ms is None or q is None:
                    continue
                # Our own submission window only. A wider net would pick up
                # yesterday's same-named jobs and cry wolf every run.
                if abs(q - sub_ms) <= 40000:
                    mine.append((q, j.get("id"), _status))
        # ONE SUBMISSION, NOT ONE MODEL.
        #
        # This memory was keyed on `name` — the SITE's name for the model — and our catalog
        # deliberately shares those across input-type variants: 128 site names cover 276
        # entries, because our "[I2V]" suffix never appears on the site. The set is also
        # process-lifetime and never cleared. So the first DOUBLE_SUBMIT written under
        # "wan v2.6" permanently silenced the genuine double submits of Wan v2.6 [I2I], [T2V]
        # and [I2V] for the rest of the run — and silenced the SAME model's later submissions
        # too, its retry and its edit-phase press.
        #
        # What is suppressed is not a console line. It is the DOUBLE_SUBMIT record in the
        # permanent forensic ledger: the evidence that a generation ran twice and will be
        # charged twice.
        #
        # `name` itself is untouched on purpose. It is compared against the queue's own
        # `j.get("model")` above and against each pending entry's `search_name` below, both of
        # which are site names — switching it to our suffixed catalog name (the obvious way to
        # make the key unique) would empty `mine` and leave a dead detector that looks wired.
        # ident's submitted_at belongs to the submission being judged and is the same object
        # across every poll, so this still writes exactly one record per finding.
        report_key = (name, str(ident.get("submitted_at") or ""))
        if len(mine) < 2 or report_key in _DOUBLE_REPORTED:
            return

        # HOW MANY OF THOSE JOBS ARE EXPLAINED BY OUR OWN SUBMISSIONS?
        #
        # This matched on the site-side model NAME alone, and several catalog entries share
        # one literal site name across input-type variants — 128 of them, by 2 to 4 entries
        # each. add_pending_confirmation's own comment spells this out and takes `category`
        # for exactly this reason: "XAI - Grok Imagine (Edit)" is both an I2I and an I2V
        # model, and our "[I2V]" suffix never appears on the site at all.
        #
        # So queueing both variants of one model produced two correct, separately-requested
        # jobs with the same name inside the same window, and this declared them a double
        # charge — in the PERMANENT forensic ledger, the file whose whole purpose is to be
        # trusted days later when nothing else remembers. A detector that cries wolf there is
        # worse than no detector.
        #
        # Counting our own outstanding submissions under that name settles it without
        # weakening anything: two jobs against two pending confirmations is arithmetic, two
        # jobs against one is still a double submit and still reported.
        try:
            _ours = sum(1 for _p in load_pending_confirmations()
                        if (_p.get("search_name") or _p.get("name") or "").strip().lower()
                        == name)
        except Exception:
            _ours = 0
        if len(mine) <= max(1, _ours):
            return
        # A DELIBERATE RETRY IS NOT A DOUBLE. Kling v3 [Pro] Turbo, 2026-08-22 run 5:
        # attempt 1's URL-mode pick was rejected by the site ("valid HTTPS URL or a Data
        # URI"), the failure-retry legitimately re-ran the model 33s later, and this
        # detector flagged the failed job plus its requested retry as a double charge —
        # while the ledger itself had recorded BOTH presses (press: 2). One press per job
        # is arithmetic, not a double: count our own recorded presses inside the jobs' own
        # window. 45s of slack covers submit latency in both directions.
        try:
            _qs = [m[0] for m in mine]
            _lo, _hi = min(_qs) / 1000.0 - 45, max(_qs) / 1000.0 + 45
            _recent_presses = sum(
                1 for _p in _SUBMIT_PRESSES.get(RUN.model_name or "?", [])
                if _lo <= _p.timestamp() <= _hi)
        except Exception:
            _recent_presses = 0
        if len(mine) <= max(1, _ours, _recent_presses):
            return

        _DOUBLE_REPORTED.add(report_key)
        mine.sort()
        ids = [m[1] for m in mine]
        gap = (mine[-1][0] - mine[0][0]) / 1000.0
        # "generated twice", not "charged twice". The site does not charge for a generation
        # unless it succeeds, so the cost depends on how those jobs end — stating it as a
        # certainty overstates what this evidence shows, in the one file meant to be relied on
        # afterwards.
        print(f"    LEDGER: the site has {len(mine)} queue jobs for this model within "
              f"{gap:.2f}s of one submission, and only {max(1, _ours)} was requested — "
              f"{', '.join(str(i) for i in ids)}. That is a DOUBLE SUBMIT: it generated "
              f"twice, and will be charged for each one that succeeds.")
        _ledger("DOUBLE_SUBMIT", model=ident.get("search_name") or ident.get("name"),
                job_ids=ids, gap_seconds=round(gap, 3),
                presses_recorded=len(_SUBMIT_PRESSES.get(RUN.model_name or "?", [])),
                phase="edit" if PHASE.is_edit_test else "main")
    except Exception:
        pass


def _ledger_press(model, phase, caller):
    """Record a Create press and shout if it's the second one for this model.

    The shout is the point: a second press within 30s of the first is either a
    deliberate resubmit (the queue said nothing started) or a bug, and either
    way it costs credits. It goes to the console AND the ledger so it's visible
    live and still provable afterwards.
    """
    try:
        now = datetime.now()
        presses = _SUBMIT_PRESSES.setdefault(model or "?", [])
        gap = (now - presses[-1]).total_seconds() if presses else None
        presses.append(now)
        _ledger("create_press", model=model, phase=phase, caller=caller,
                press=len(presses),
                gap_seconds=round(gap, 3) if gap is not None else None)
        if gap is not None and gap < 30:
            print(f"    LEDGER: this is press #{len(presses)} of Create for {model} "
                  f"({gap:.2f}s after the last one, by {caller}) — if both submitted, "
                  f"that is two lots of credits")
            _ledger("DOUBLE_PRESS_WARNING", model=model, phase=phase,
                    caller=caller, press=len(presses), gap_seconds=round(gap, 3))
    except Exception:
        pass


def load_pending_confirmations():
    if _os.path.exists(PENDING_CONFIRMATIONS_FILE):
        try:
            with open(PENDING_CONFIRMATIONS_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


_CONCURRENCY_CAP_JS = r"""() => {
    const body = document.body ? document.body.innerText : '';
    const m = body.match(/Maximum\s+(\d+)\s+concurrent generations reached/i);
    return m ? { atCap: true, limit: parseInt(m[1], 10) } : { atCap: false };
}"""


async def _clear_overlays_before_create(page):
    """Press Escape to clear any transient overlay that could sit over the Create
    button and swallow the click — a stray dialog, a file-preview modal, a help
    tooltip, or (rarely) a genuinely-open account menu. Cheap and safe here: it
    runs after all form-filling, right before Create, when nothing we still need
    should be open.

    Returns True ONLY if the account menu is GENUINELY on-screen. IMPORTANT: an
    earlier naive check (offsetParent !== null) false-flagged that menu as "open"
    on literally every Create — the account/nav drawer is rendered in the DOM but
    slid OFF-SCREEN (x ≈ -239) when closed, not removed, so its "Sign out" button
    is always present in the DOM. The correct openness test is whether it's
    actually inside the viewport, which is what this checks."""
    def _open_check_js():
        return """() => {
            const vw = window.innerWidth, vh = window.innerHeight;
            // Detect the ON-SCREEN account menu by ANY 'Sign Out' affordance —
            // aria-label OR visible text. (The old check only matched aria-label
            // "sign out of your account"; the real popup button is just
            // "Sign Out", so the menu went undetected and blocked Create.)
            return Array.from(document.querySelectorAll('button, a')).some(el => {
                const lbl = (el.getAttribute('aria-label') || '') + ' ' + (el.textContent || '');
                if (!/sign\\s*out/i.test(lbl)) return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0 && r.left < vw && r.top < vh;
            });
        }"""
    genuinely_open = False
    try:
        genuinely_open = await page.evaluate(_open_check_js())
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(150)
        # Escape doesn't always dismiss this account popover. If it's STILL
        # on-screen, close it the Radix way — click its own trigger button
        # (the one showing aria-expanded="true"), which toggles it shut. Safe:
        # it only ever clicks the menu's own trigger, never a form control.
        if await page.evaluate(_open_check_js()):
            await page.evaluate("""() => {
                const trig = Array.from(document.querySelectorAll(
                    '[aria-haspopup="menu"][aria-expanded="true"], [aria-haspopup="dialog"][aria-expanded="true"], [aria-haspopup="true"][aria-expanded="true"]'))[0];
                if (trig) trig.click();
            }""")
            await page.wait_for_timeout(150)
    except Exception:
        pass
    return genuinely_open


_CREATE_BTN_SELECTOR = '[data-testid="submit-for-generation-button"]'


async def _create_is_enabled(page):
    """THE ORACLE: is the Create/Generate button currently clickable (i.e. every
    required field is satisfied)? Read-only — does NOT click. Prefers the stable
    test id, falls back to a Create/Generate text match. This is the site's own
    'is this form valid?' signal, used to drive Create-as-source-of-truth."""
    try:
        return await page.evaluate(with_slot_stop("""(sel) => {
            let btn = document.querySelector(sel);
            if (!VISIBLE(btn)) {
                btn = Array.from(document.querySelectorAll('button')).filter(b =>
                    (b.textContent||'').trim().match(/create|generate/i) && VISIBLE(b)).pop();
            }
            if (!btn) return false;
            return !btn.disabled
                && btn.getAttribute('aria-disabled') !== 'true'
                && !btn.classList.contains('disabled');
        }"""), _CREATE_BTN_SELECTOR)
    except Exception:
        return False


_CLEAR_THE_SECOND_JS = with_slot_stop(r"""({keepLabel, clearLabel}) => {
    VIS_DECL
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    // TWO NAMES FOR THE SAME FIELD. The schema's title and the field's own key are both
    // plausible on-page labels — Seed Audio publishes "Image URL" and the form says
    // "Image File" — so either is accepted rather than betting on one.
    const want = {keep: (keepLabel || []).map(norm).filter(Boolean),
                  clear: (clearLabel || []).map(norm).filter(Boolean)};
    const CONTROLS = 'textarea,input,select,[role=switch],[role=slider],[role=textbox]';

    // WHICH CONTROL BELONGS TO WHICH FIELD — the shared reading-order rule, so a control
    // inside a repeating row is still attributed to the field it belongs to rather than to
    // the row heading above it.
    const mine = {keep: [], clear: []};
    for (const el of Array.from(document.querySelectorAll(CONTROLS))) {
        if (!vis(el) && el.type !== 'file') continue;
        const n = norm(FIELD_NAME(el));
        if (n && want.keep.includes(n)) mine.keep.push(el);
        else if (n && want.clear.includes(n)) mine.clear.push(el);
    }
    const filled = el => {
        if (el.type === 'file') return HAS_FILE(el);
        if (el.getAttribute('role') === 'switch')
            return el.getAttribute('aria-checked') === 'true' || el.dataset.state === 'checked';
        return !!(el.value || '').trim();
    };
    // BOTH SIDES, OR NOTHING. Clearing a field because the other one MIGHT be filled would
    // throw away a value the model needed and turn a working form into a broken one.
    if (!mine.keep.some(filled) || !mine.clear.some(filled))
        return {acted: false, keep: mine.keep.length, clear: mine.clear.length};

    let cleared = 0, slotToClear = false;
    for (const el of mine.clear) {
        if (!filled(el)) continue;
        if (el.getAttribute('role') === 'switch') { el.click(); cleared++; continue; }
        // A FILE SLOT IS EMPTIED BY ITS OWN × BUTTON, which is a real mouse click and cannot be
        // done from here. Reported back so the caller can do it — the first version just
        // skipped, so Bytedance - Seed Audio v1.0 kept both an image and an audio clip and kept
        // being told "I can only process either an image or audio at a time, not both together".
        if (el.type === 'file') { slotToClear = true; continue; }
        const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype
                                                : window.HTMLInputElement.prototype;
        const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
        setter.call(el, '');
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        cleared++;
    }
    return {acted: cleared > 0, cleared, slotToClear,
            keep: mine.keep.length, clear: mine.clear.length};
}""")


_EMPTY_THE_FIELD_JS = with_slot_stop(r"""(label) => {
    VIS_DECL
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const want = norm(label);
    let cleared = 0;
    // AN EXACT HEADING MATCH, THEN A CONTAINING ONE — because an exact match on the nearest
    // preceding heading is the whole test, and when the heading is worded even slightly
    // differently from the label we asked for, the field is simply never emptied. Four Recraft
    // v4 style variants have failed every attempt of four runs on a style_id we invented and
    // this pass was meant to blank; Ideogram v3 (Layerize Text) and Mirage - Avatar X show the
    // same shape from the neighbouring exclusivity clear.
    //
    // EXACTLY ONE CANDIDATE, or nothing happens. Clearing a field nobody asked about is worse
    // than leaving one filled: the first costs a required value, the second costs one refusal
    // the site will explain. So a loose match only counts when it is unambiguous.
    const boxes = Array.from(document.querySelectorAll('textarea,input,[role=textbox]'))
        .filter(el => vis(el) && el.type !== 'file' && (el.value || '').trim());
    // THE SHARED RULE — see NAMES_FIELD. This pass and the two never-fill guards were three
    // hand-written copies of the same question that did not agree, and the disagreement is
    // exactly why the Recraft style variants kept failing: this one could find the box, the
    // ones that must never write to it could not.
    let targets = boxes.filter(el => norm(FIELD_NAME(el)) === want);
    if (!targets.length) {
        const loose = boxes.filter(el => NAMES_FIELD(el, label));
        if (loose.length === 1) targets = loose;
    }
    for (const el of targets) {
        const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype
                                                : window.HTMLInputElement.prototype;
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, '');
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        cleared++;
    }
    return {cleared};
}""")


_WHICH_SLOTS_HOLD_A_FILE_JS = with_slot_stop(r"""() => {
    const kinds = new Set();
    for (const el of Array.from(document.querySelectorAll('input[type=file]'))) {
        if (!HAS_FILE(el)) continue;
        const k = SLOT_TYPE(el);
        if (k) kinds.add(k);
    }
    return Array.from(kinds);
}""")


async def _resolve_fields_that_cannot_coexist(page):
    """Empty the second of any two fields the model's own schema says cannot both be set.

    THE SITE SAYS SO IN ADVANCE and we filled both anyway. Three run failures traced to this,
    each one reading like something else entirely:

      Bytedance - Seed Audio v1.0  "I can only process either an image or audio at a time, not
                                    both together." — image_url says "Cannot be combined with
                                    audio references."
      Luma Agent - Ray v3.2 [V2V]  "You can't use auto_controls and edit_strength at the same
                                    time." — auto_controls says exactly that, in its own
                                    description, before anything is submitted.
      Kling Video o3 (six variants) prompt and multi_prompt, "but not both".

    The app already reads these descriptions for the rule's other half — which field becomes
    REQUIRED when another is set. This is the same sentence in the same place, and reading only
    half of it is why the site had to be the one to say no.

    Runs before Create rather than during the fill because a dozen routes write these fields and
    only one place sees the finished form. Best-effort; never raises."""
    try:
        pairs = fields_that_cannot_be_combined(RUN.platform_name or RUN.model_name)
        if not pairs:
            return
        model = RUN.platform_name or RUN.model_name
        for keep, clear in pairs:
            # A MEDIA FIELD IS NOT FOUND BY ITS SCHEMA TITLE. Bytedance - Seed Audio v1.0
            # publishes image_url as "Image URL"; the form renders an upload widget labelled
            # "Image File". So the label match found nothing, the pass did nothing, and the
            # model kept being refused with "I can only process either an image or audio at a
            # time, not both together" — the very rule it had just read. Slots are addressed by
            # the KIND of file they take, which the schema does state.
            keep_kind = the_kind_of_media_a_field_takes(model, keep)
            clear_kind = the_kind_of_media_a_field_takes(model, clear)
            swapped = False
            _withheld = False
            # KEEP THE SIDE THE MODEL IS ABOUT — its input kind when its type names one, else
            # what it makes (the_kind_this_model_keeps, the one table the fill-time door reads
            # too, so since 2026-10-02 the dropped slot is normally never filled and this pass
            # is the backstop). The pair is ordered by which field's description states the
            # prohibition, which is deterministic and, for a media pair, sometimes the wrong
            # way round.
            #
            # Bytedance - Seed Audio v1.0 says it on image_url — "Cannot be combined with audio
            # references" — so the image was kept and the audio cleared. The site refused it
            # anyway, and its own record shows why: with audio_urls null and only an image sent,
            # the answer was still "I can only process either an image or audio at a time". It
            # is a text-to-SPEECH model; the voice IS the audio, so an image can never be the
            # half to keep. Attaching one asks for both whatever the other field holds.
            if keep_kind and clear_kind and keep_kind != clear_kind:
                _keeps = the_kind_this_model_keeps()
                if _keeps and clear_kind == _keeps and keep_kind != _keeps:
                    keep, clear = clear, keep
                    keep_kind, clear_kind = clear_kind, keep_kind
                    swapped = True
                    print(f"  both cannot be sent, and this model keeps its {_keeps} — keeping "
                          f"the {keep_kind} and dropping the {clear_kind}")
            if clear_kind:
                held = await page.evaluate(_WHICH_SLOTS_HOLD_A_FILE_JS)
                # THE DOOR ALREADY DID THIS PASS'S WORK when it left the dropped side empty on
                # purpose; a WARNING predicting a refusal here was wrong on every run since.
                _withheld = bool(clear_kind not in (held or [])
                                 and clear_kind in getattr(RUN, 'slots_left_empty_on_purpose', ()))
                # WHEN THE MODEL'S OWN OUTPUT DECIDED IT, the other side does not have to be
                # present. Seed Audio was refused with audio_urls NULL and only an image
                # attached — the image alone is what asks for both — so waiting for a partner
                # that will never be there is waiting forever.
                if clear_kind in (held or []) and (
                        swapped or not keep_kind or keep_kind in (held or [])):
                    if await _clear_media_slot(page, clear_kind):
                        print(f"  the schema says a {keep_kind or keep} and a {clear_kind} "
                              f"cannot both be sent — emptied the {clear_kind} slot")
                        try:
                            RUN.slots_left_empty_on_purpose.add(clear_kind)
                        except AttributeError:
                            pass
                        continue
                # NOT EVERY MEDIA FIELD IS AN UPLOAD SLOT, and returning here because it might
                # be one is how Seed Audio kept both. `audio_urls` is an array of STRINGS: the
                # site renders it as URL boxes, so there is no slot to empty and the value sits
                # in text. The media attempt is a first try, not a branch — anything it does not
                # resolve falls through to clearing by label below.
            # No guard on a missing title: the field's own key is passed as a second candidate
            # below, so a schema that publishes no title is still addressable.
            keep_label = the_label_the_site_shows_for(model, keep)
            clear_label = the_label_the_site_shows_for(model, clear)
            r = await page.evaluate(_CLEAR_THE_SECOND_JS, {
                "keepLabel": [keep_label, keep.replace("_", " ")],
                "clearLabel": [clear_label, clear.replace("_", " ")]})
            if (r or {}).get("acted"):
                print(f"  the schema says '{keep_label}' and '{clear_label}' cannot both be set "
                      f"— cleared '{clear_label}'")
            # A FILE SLOT NEEDS ITS OWN × PRESSED, with a real mouse click.
            if (r or {}).get("slotToClear"):
                kind = the_kind_of_media_a_field_takes(
                    RUN.platform_name or RUN.model_name, clear)
                if kind and await _clear_media_slot(page, kind):
                    print(f"  the schema says '{keep_label}' and '{clear_label}' cannot both be "
                          f"set — emptied the {kind} slot")
            # AND IF NOTHING WAS ACTUALLY CLEARED, SAY SO.
            #
            # This pass spoke only on success, so a decision it could not carry out looked
            # exactly like one it never had to make. Bytedance - Seed Audio v1.0 printed
            # "keeping the audio and dropping the image", cleared nothing, and was refused by
            # the site with the very rule it had just read — "you've tried to combine image and
            # audio references, but they can't be used together" — on every attempt of every
            # run. The log had one line about it and that line implied success.
            #
            # A rule the app knows, decides on, and then fails to apply is worse than one it
            # never read: it produces a failure nobody can trace back to a cause.
            if not (r or {}).get("acted") and not (r or {}).get("slotToClear"):
                if _withheld and clear_label:
                    print(f"  the schema says '{keep_label}' and '{clear_label}' cannot both be "
                          f"set — the {clear_kind} side was left empty on purpose and no slot "
                          f"holds one; nothing to clear")
                else:
                    print(f"  WARNING: the schema says '{keep_label}' and '{clear_label}' cannot "
                          f"both be set, and nothing here could clear '{clear_label}' — the site "
                          f"will refuse this pairing, and this line is the reason why")
    except Exception:
        pass


_SET_TO_ONE_OF_JS = with_slot_stop(r"""({label, values}) => {
    VIS_DECL
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const want = norm(label);
    const ok = new Set(values.map(norm));
    let fixed = null;
    for (const el of Array.from(document.querySelectorAll('textarea,input,[role=textbox]'))) {
        if (!vis(el) || el.type === 'file') continue;
        if (norm(FIELD_NAME(el)) !== want) continue;
        const now = (el.value || '').trim();
        if (now && ok.has(norm(now))) return {already: now};   // a value it published is fine
        const pick = values[0];
        const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype
                                                : window.HTMLInputElement.prototype;
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, pick);
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        fixed = {was: now, now: pick};
    }
    return fixed || {};
}""")


async def _use_a_value_the_description_lists(page):
    """Where a field names its options in a sentence, use one of them.

    See values_the_description_lists. An enum is already honoured by the selection pass; the
    same set written as prose was invisible, and Auto caption spent three attempts being told
    its font could not be loaded. Best-effort; never raises."""
    try:
        for field, values in values_the_description_lists(RUN.platform_name or RUN.model_name).items():
            label = the_label_the_site_shows_for(RUN.platform_name or RUN.model_name, field)
            if not label or not values:
                continue
            r = await page.evaluate(_SET_TO_ONE_OF_JS, {"label": label, "values": values})
            if (r or {}).get("now"):
                print(f"  '{label}' lists its options in its description — used "
                      f"{r['now']!r} instead of {r.get('was')!r}")
    except Exception:
        pass


_IS_THIS_SWITCH_ON_JS = with_slot_stop(r"""(label) => {
    VIS_DECL
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const want = norm(label);
    for (const t of Array.from(document.querySelectorAll('input[type=checkbox],[role=switch]'))) {
        if (!vis(t)) continue;
        if (norm(FIELD_NAME(t)) !== want) continue;
        return t.getAttribute('role') === 'switch'
            ? (t.getAttribute('aria-checked') === 'true' || t.dataset.state === 'checked')
            : !!t.checked;
    }
    return null;
}""")


async def _satisfy_a_switch_that_needs_a_value(page):
    """When a switch is on, put the field it depends on into a value it accepts.

    The boolean half of this rule is already honoured — "Requires enable_rigging to be true".
    Luma Agent - Ray v3.2 states the other half on `hdr`: "Requires HDR access on the account
    and a resolution of 720p or 1080p." Resolution is an enum defaulting to 540p, so switching
    HDR on and leaving the default is a combination the model rejects, and it said so three
    attempts running: "To use HDR, please ensure your video resolution is either 720p or 1080p."

    Only acts when the switch is actually ON, so a model left in its default state is untouched.
    Best-effort; never raises."""
    try:
        model = RUN.platform_name or RUN.model_name
        for switch, target, values in values_a_switch_requires(model):
            switch_label = the_label_the_site_shows_for(model, switch) or switch.replace('_', ' ')
            if await page.evaluate(_IS_THIS_SWITCH_ON_JS, switch_label) is not True:
                continue
            target_label = the_label_the_site_shows_for(model, target) or target.replace('_', ' ')
            if await _set_enum_field(page, target_label, values):
                print(f"  '{switch_label}' is on, which needs '{target_label}' to be one of "
                      f"{values} — set it")
    except Exception:
        pass


async def _turn_on_what_makes_a_limit_apply(page):
    """Switch on the phase a numeric limit depends on, when the schema says the limit is ignored
    without it.

    Meshy v7 was refused with "Your 3D model is too complex. Please simplify it to under 320,000
    faces" while asking for a target_polycount of 30,000 — a number thirty times inside the
    limit. Its own schema explains the contradiction:

        should_remesh: "Whether to enable the remesh phase. When false, returns unprocessed
                        triangular mesh IGNORING topology and target_polycount."

    Remesh was off, so the polycount we set was discarded and the raw mesh went to rigging. A
    limit that is ignored is worse than no limit: it reads, in our own logs, as a value we chose
    and respected.

    Read from the description rather than named per model: any field that says another one is
    ignored unless it is true is the same rule. Only ever switches something ON, and only when
    the field it protects has a value on the form. Best-effort; never raises."""
    try:
        model = RUN.platform_name or RUN.model_name
        props = (schema_for(model) or {}).get('properties') or {}
        for name, spec in props.items():
            if not isinstance(spec, dict):
                continue
            desc = spec.get('description') or ''
            # TWO WORDINGS OF ONE RULE, and the shorter one is the model that failed.
            #   Meshy v7 (Multi Image): "When false, returns triangular mesh IGNORING topology
            #                            and target_polycount."
            #   Meshy v7:               "When false, returns UNPROCESSED triangular mesh."
            # The second names nothing it voids, but "unprocessed" is the same statement: the
            # phase does not run, so what it would have controlled is not controlled. Matching
            # only the explicit list left the model that was actually failing uncovered.
            m = re.search(r"when\s+false[^.]*?ignor\w*\s+([a-z0-9_,\s]+)", desc, re.I)
            unprocessed = re.search(r"when\s+false[^.]*?\bunprocessed\b", desc, re.I)
            if not m and not unprocessed:
                continue
            depends = ([w.strip() for w in re.split(r",|\band\b", m.group(1)) if w.strip()]
                       if m else [])
            if depends and not any(d in props for d in depends):
                continue
            label = the_label_the_site_shows_for(model, name) or name.replace('_', ' ')
            if await page.evaluate(_IS_THIS_SWITCH_ON_JS, label) is False:
                if await _turn_switch_on(page, label):
                    _what = ', '.join(d for d in depends if d in props) or 'the phase it runs'
                    print(f"  '{label}' was off, which makes {_what} ignored — turned it on")
    except Exception:
        pass


async def _turn_on_what_another_switch_requires(page):
    """Turn on the switch that a switch we HAVE turned on says it needs. Never raises.

    See the_switch_a_field_requires. Meshy v7's `enable_animation` says "Requires enable_rigging
    to be true", the sweep flips the two independently, and about half the time the site answers
    "To animate your model, please ensure rigging is also enabled." It read as a regression in
    the sweep of 29 August and was not one — the run before had passed on a lucky roll of the
    same coin, which is what makes an intermittent failure with a published cure worth fixing
    rather than re-rolling.

    ONLY WHEN THE TRIGGER IS ACTUALLY ON. Turning rigging on regardless would quietly stop the
    run ever exercising the rigging-off path, which is the branch the site might be broken in —
    the same reasoning as the repair that fills a required field rather than avoiding it.
    """
    try:
        model = RUN.platform_name or RUN.model_name
        for field, partner, must_be_on in the_switch_a_field_requires(model):
            trigger = the_label_the_site_shows_for(model, field) or field.replace('_', ' ')
            if await page.evaluate(_IS_THIS_SWITCH_ON_JS, trigger) is not True:
                continue
            needed = the_label_the_site_shows_for(model, partner) or partner.replace('_', ' ')
            state = await page.evaluate(_IS_THIS_SWITCH_ON_JS, needed)
            if must_be_on and state is False and await _turn_switch_on(page, needed):
                print(f"  '{trigger}' is on and its own description says it needs '{needed}' "
                      f"on too — turned it on")
    except Exception:
        pass


_TURN_SWITCH_ON_JS = with_slot_stop(r"""(label) => {
    VIS_DECL
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const want = norm(label);
    for (const t of Array.from(document.querySelectorAll('input[type=checkbox],[role=switch]'))) {
        if (!vis(t)) continue;
        if (norm(FIELD_NAME(t)) !== want) continue;
        const on = t.getAttribute('role') === 'switch'
            ? (t.getAttribute('aria-checked') === 'true' || t.dataset.state === 'checked')
            : !!t.checked;
        if (on) return {already: true};
        const r = t.getBoundingClientRect();
        t.scrollIntoView({block: 'center'});
        const q = t.getBoundingClientRect();
        return {x: Math.round(q.left + q.width / 2), y: Math.round(q.top + q.height / 2),
                w: Math.round(r.width)};
    }
    return null;
}""")


async def _turn_switch_on(page, label):
    """Press a switch ON with a real mouse click. False if it is absent or already on.

    A real click because this site's React ignores a scripted one — the same reason every other
    button in this file is pressed by coordinates."""
    try:
        spot = await page.evaluate(_TURN_SWITCH_ON_JS, label)
        if not spot or spot.get("already"):
            return False
        await page.mouse.click(spot["x"], spot["y"])
        await page.wait_for_timeout(250)
        return await page.evaluate(_IS_THIS_SWITCH_ON_JS, label) is True
    except Exception:
        return False


async def _empty_any_invented_reference(page):
    """Blank an optional field that has to name something already on the account.

    See fields_that_must_reference_something_real. Cleared rather than never-filled because a
    dozen routes write these boxes and only this pass sees the finished form — the same reason
    the exclusivity rule is resolved here. Best-effort; never raises."""
    try:
        for field in fields_that_must_reference_something_real(RUN.platform_name or RUN.model_name):
            label = the_label_the_site_shows_for(RUN.platform_name or RUN.model_name, field)
            if not label:
                continue
            r = await page.evaluate(_EMPTY_THE_FIELD_JS, label)
            if (r or {}).get("cleared"):
                print(f"  '{label}' names something that must already exist on the account — "
                      f"left empty rather than invented")
    except Exception:
        pass


async def _finalize_form_against_create(page):
    """CREATE IS THE SOURCE OF TRUTH (user design 2026-07-20). Runs at the very
    end of run_profile, AFTER the in-depth per-model fill — never replacing it.
      A) If Create is NOT enabled, the form is missing something required: fill
         every empty file slot with its correct type (aggressive) + re-verify
         types + settle uploads, until Create goes green (or we've done what we
         can — click_create will then fail honestly with the real missing field).
      B) If Create IS enabled, ~35% of the time add THOROUGHNESS like a curious
         human would: fill 1-to-a-few otherwise-empty OPTIONAL file slots, ONE
         AT A TIME, re-checking after each that Create stays enabled — undo (clear)
         any addition that breaks it. So an optional extra can never leave the
         form in a worse state than the minimal valid fill.
    Best-effort; never raises."""
    try:
        # FIRST, because it can only make the form more valid and both branches below read
        # whether Create is enabled — a pair the site forbids has to be resolved before that
        # reading means anything.
        #
        # THE DOOR'S DECISIONS ARE KEPT. This used to empty RUN.slots_left_empty_on_purpose
        # here, so the pair pass below and part B's optional fill never saw what the fill-time
        # door had withheld: the pass warned of a refusal over a slot that was empty on purpose,
        # and part B could put the withheld file back at random (2026-10-02, run 6). The set is
        # reset per model where RUN is reset; nothing here needs it empty.
        await _resolve_fields_that_cannot_coexist(page)
        await _empty_any_invented_reference(page)
        await _use_a_value_the_description_lists(page)
        await _satisfy_a_switch_that_needs_a_value(page)
        await _turn_on_what_another_switch_requires(page)
        await _turn_on_what_makes_a_limit_apply(page)
        if not await _create_is_enabled(page):
            # A) form invalid → fill what's missing, correct types, settle.
            #
            # AND NOT THE SLOT WE JUST EMPTIED ON PURPOSE. This fills every empty file slot, so
            # it walked straight in behind the exclusivity rule and put the image back:
            # Bytedance - Seed Audio v1.0 cleared its image because the model cannot take an
            # image and audio together, then submitted one anyway and was refused with exactly
            # that. A slot emptied by a published rule is not an oversight to be corrected.
            n = await _populate_all_empty_file_slots(page, aggressive=True)
            if n:
                await _verify_and_fix_file_types(page)
                await _wait_uploads_idle(page)
                if await _create_is_enabled(page):
                    print(f"  create-truth: form was invalid → filled {n} slot(s), Create now enabled")
            return
        # B) form already valid → occasional human-like thoroughness.
        if random.random() >= 0.35:
            return
        target = random.randint(1, 3)
        added = 0
        for _ in range(target):
            # find ONE empty optional file slot + its type (skip audio-vs-visual
            # conflicts by only adding when Create stays green after).
            # SLOTS WE HAVE ALREADY FILLED ARE NOT EMPTY, whatever the page looks like.
            #
            # Qwen image (Edit Plus : LoRA Multi-Angle), three attempts, three identical
            # rejections — "We couldn't process your image. Please use a JPG or PNG file" — on a
            # run whose image pool contains nothing but JPGs and PNGs. The log says what really
            # happened: slot#1 was filled with 7.png by the main fill, and then THIS pass
            # uploaded 9.png on top of it.
            #
            # The emptiness test below cannot see the first file. When the site's own chooser +
            # crop dialog stores an image, the <input type=file> element itself stays empty and
            # the widget keeps its "click to upload" placeholder text, so a filled slot reads as
            # empty on both counts. _upload_image_smart's own docstring says it must be called
            # on a CLEAN slot; stacking a second file on a dirty one is what produced an image
            # the site could not process.
            #
            # _SLOT_LOADED is the ground truth — every slot WE filled for this model, recorded
            # at the moment of upload, precisely because the DOM cannot be trusted for this.
            _already = sorted(_SLOT_LOADED.keys())
            slot = await page.evaluate(with_slot_stop(r"""(taken) => {
                const KW = MEDIA_KW_WORDS;
                const scopeLim = el => (SLOT_STOP(el));
                const isEmpty = i => { if (HAS_FILE(i)) return false; let el=i.parentElement,s=el; for(let d=0;d<8&&el;d++){if(scopeLim(el))break;s=el;el=el.parentElement;} return !s || /click to upload|drag & drop/i.test(s.textContent||''); };
                const typeOf = i => { const a=(i.getAttribute('accept')||'').toLowerCase(); for(const t of ['image','video','audio']) if(KW[t].some(k=>a.includes(k))) return t;
                    let el=i.parentElement,tx=''; for(let d=0;d<6&&el;d++){if(scopeLim(el))break; const m=(el.textContent||'').toLowerCase(); if(/supported format|(image|video|audio)\s*file/i.test(m)){tx=m;break;} el=el.parentElement;}
                    for(const t of ['image','video','audio']) if(KW[t].some(k=>tx.includes(k))) return t; return null; };
                const ins = Array.from(document.querySelectorAll('input[type=file]'));
                for (let idx=0; idx<ins.length; idx++){ const i=ins[idx];
                    if (taken.indexOf(idx) !== -1) continue;      // we already put a file here
                    if(i.files&&i.files.length) continue; if(!isEmpty(i)) continue; return {idx, mtype: typeOf(i)}; }
                return null;
            }"""), _already)
            if not slot:
                break
            idx, mtype = slot['idx'], (slot.get('mtype') or 'image')
            if mtype == 'image':
                folder, exts = _image_pool_for_model(RUN.model_name), _IMG_EXTS
            elif mtype == 'video':
                folder, exts = _video_pool_for_model(RUN.model_name), _VIDEO_EXTS
            elif mtype == 'audio':
                folder, exts = _audio_pool_for_model(RUN.model_name), _AUDIO_EXTS
            else:
                folder, exts = _SLOT_FOLDERS['image']
            local = _pick_local_media(folder, exts, media_type=mtype)
            if not local:
                break
            try:
                if mtype == 'image':
                    ok = await _upload_image_smart(page, idx, local)
                else:
                    await place_file_in_slot(page, idx, local)
                    await page.wait_for_timeout(600)
                    ok = True
            except Exception:
                ok = False
            if not ok:
                break
            await _wait_uploads_idle(page)
            if await _create_is_enabled(page):
                added += 1
                print(f"  create-truth: added optional {mtype} slot#{idx} ({_os.path.basename(local)}) — Create still green")
            else:
                # UNDO precisely THIS slot (by index, never a whole media type —
                # that could wipe a slot the main logic filled), then stop.
                try:
                    await page.locator('input[type=file]').nth(idx).set_input_files([])
                    forget_slot_upload(idx)   # cleared → forget it, or the fill loop skips it forever
                    await page.wait_for_timeout(300)
                except Exception:
                    pass
                print(f"  create-truth: optional {mtype} slot#{idx} disabled Create — reverted, stopping")
                break
        if added:
            await _wait_uploads_idle(page)
    except Exception as _e:
        print(f"  create-truth: finalize error (non-fatal): {_e}")

async def _read_the_create_buttons_state(page):
    """What the Create button looks like right now: found, enabled, obstructed, and where.

    A description of the page and nothing else — no clicking, no waiting, no decisions. Pulled
    out because it is a 37-line JavaScript program that sat in the middle of the retry loop,
    between the Cancel check and the code that acts on what it says, making both harder to
    follow than either is alone.
    """
    return await page.evaluate(with_slot_stop("""(sel) => {
        // Prefer the stable test id; fall back to text match.
        let btn = document.querySelector(sel);
        if (!VISIBLE(btn)) {
            const btns = Array.from(document.querySelectorAll('button'));
            const targets = btns.filter(b =>
                (b.textContent.trim().includes('Create') ||
                 b.textContent.trim().includes('Generate')) &&
                VISIBLE(b)
            );
            if (!targets.length) return {found: false, enabled: false, x: 0, y: 0};
            btn = targets[targets.length - 1];
        }
        const enabled = !btn.disabled &&
            btn.getAttribute('aria-disabled') !== 'true' &&
            !btn.classList.contains('disabled');
        // Bring Create into view BEFORE the obstruction probe. Tall forms
        // push it below the fold, where its centre coordinate is off-
        // screen and elementFromPoint returns null — which the old guard
        // mis-read as "obstructed", so it NEVER clicked and eventually
        // bailed "button stayed disabled" on a perfectly clickable button.
        // This was a systemic false-fail for any long-form model.
        try { btn.scrollIntoView({block: 'center', inline: 'center'}); } catch (e) {}
        const r = btn.getBoundingClientRect();
        const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        // OBSTRUCTION GUARD: is the Create button actually the topmost
        // element at its own centre? If a popup (the account menu) sits
        // over it, elementFromPoint returns the popup — clicking these
        // coords would hit the popup's button (Settings/Notifications/
        // Sign Out), submit nothing, and risk logging the account out.
        // A null/off-screen result is NOT obstruction — only a real,
        // different element on top counts (the locator click below
        // auto-scrolls, so an off-screen centre still clicks fine).
        const top = document.elementFromPoint(cx, cy);
        const obstructed = !!top && !(top === btn || btn.contains(top) || top.contains(btn));
        return {found: true, enabled, x: cx, y: cy, obstructed};
    }"""), _CREATE_BTN_SELECTOR)



async def _wait_out_the_site_concurrency_cap(page):
    """The site says too many generations are already running. Wait for a slot to free up.

    THREE ANSWERS, because the caller has three different things to do:
        None       not at the cap — carry on and press
        'waited'   a slot may have freed up — re-check the button and try again
        'stopped'  the user pressed Stop while we waited — give up entirely

    A bare True/False would fold "not capped" and "stopped" together, and the difference
    between those two is whether this model gets pressed at all.

    The poll is every 500ms while only re-asking the SITE every 5s: asking the site is the
    expensive part, but a Cancel pressed during this wait used to have no effect until the whole
    wait finished on its own, which could be minutes.
    """
    try:
        cap = await page.evaluate(_CONCURRENCY_CAP_JS)
    except Exception:
        cap = {'atCap': False}
    if cap.get('atCap'):
        print(f"    click_create: hit the account's {cap.get('limit', '?')}-concurrent-generation "
              f"cap — waiting for a slot instead of giving up")
        click_create.last_reason = 'concurrency_cap'
        # FIX: this used to be 90 x 5s = up to 7.5 minutes with NO
        # _stop_requested() check at all — if Cancel was clicked while
        # stuck here, it had no effect until this loop finished on its
        # own. Now polled every 500ms (still only re-checking the cap
        # itself every 5s, same cadence as before) so Cancel actually
        # takes effect within ~0.5s instead of potentially minutes.
        for j in range(900):
            if _stop_requested():
                return 'stopped'
            await page.wait_for_timeout(500)
            if j % 10 != 9:
                continue
            try:
                still_capped = await page.evaluate(_CONCURRENCY_CAP_JS)
            except Exception:
                still_capped = {'atCap': True}
            if not still_capped.get('atCap'):
                break
        return 'waited'   # a slot may have freed up — the caller re-checks the button
    return None


async def _what_the_form_looked_like(page):
    """A one-line description of every control on the form and whether it holds anything.

    FOR THE ONE FAILURE NOTHING CAN EXPLAIN. When Create stays disabled, the schema says
    every required field is filled, the form marks nothing Required that is empty, and the
    page shows no message, the run has nothing left to say — and until now it said exactly
    that and stopped. Three models ended the run of 25 August there, and the next run would
    have begun as blind as the last.

    So the state goes into the failure itself, where the report and the log both carry it:
    which controls exist, which are empty, and which the site marks required or invalid.
    Whoever reads it next — this app on the following run, or the web team — starts with
    evidence instead of a shrug.

    Read-only, capped in length, and never raises: a diagnostic that breaks the failure path
    it exists to describe would be worse than none."""
    try:
        rows = await page.evaluate(with_slot_stop(r"""() => {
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
                return mine;
            };
            const out = [];
            const push = (el, kind, filled) => {
                const req = el.getAttribute('aria-required') === 'true' || el.required === true;
                const bad = el.getAttribute('aria-invalid') === 'true';
                out.push((labelOf(el) || kind).slice(0, 28) + ':' +
                         (filled ? 'set' : 'EMPTY') + (req ? '/req' : '') + (bad ? '/invalid' : ''));
            };
            Array.from(document.querySelectorAll(
                'textarea,input[type=text],input[type=url],input[type=number],input:not([type])'))
                .filter(vis).forEach(el => push(el, 'text', !!(el.value || '').trim()));
            Array.from(document.querySelectorAll('input[type=file]')).filter(vis)
                .forEach(el => push(el, 'file', !!(el.files && el.files.length)));
            Array.from(document.querySelectorAll('select')).filter(vis)
                .forEach(el => push(el, 'select', !!(el.value || '').trim()));
            Array.from(document.querySelectorAll('input[type=checkbox],[role=switch]'))
                .filter(vis).forEach(el => push(el, 'switch',
                    el.getAttribute('aria-checked') === 'true' || el.checked === true));
            Array.from(document.querySelectorAll('[role=slider]')).filter(vis)
                .forEach(el => push(el, 'slider', (el.getAttribute('aria-valuenow') || '') !== ''));
            return out;
        }"""))
    except Exception:
        return ''
    if not rows:
        return ''
    # THE EMPTY ONES FIRST, because that is what the reader is looking for.
    rows = sorted(rows, key=lambda r: ('EMPTY' not in r, r))
    text = 'the form held — ' + '; '.join(rows[:24])
    if len(rows) > 24:
        text += f' (+{len(rows) - 24} more)'
    return text[:600]


async def _commit_required_sliders(page):
    """Give every required slider a value the FORM knows about, not just one it displays.

    THE FAILURE THIS EXPLAINS, and it was found by driving the real form rather than reasoned
    about. LTX v0.9.5 (Multi-cond.) failed the run of 20 August with "Could not click Create
    button — every required field is filled and the site gave no reason on the page". The site's
    own schema says only `prompt` is required of that model; its Images and Videos fields are
    optional arrays that default to empty. But adding one item to either brings TWO fields with
    it — an Image File and a "Start Frame Num" the site marks Required — and the second is a
    Radix slider sitting at 0.

    Measured, in this order, on the live form:

        fresh form                                    Create ENABLED
        one Images item added                         Create disabled
        a real picture uploaded and stored            Create STILL disabled
        one real ArrowRight on the slider (0 -> 8)    Create ENABLED

    So the 0 it shows is the thumb's resting position, not a value the form holds. Nothing about
    the picture was ever wrong, and no amount of waiting could have helped — which is exactly
    what the app said and could not explain.

    ARROW KEYS, NOT DISPATCHED EVENTS, and the reason is already written on _set_radix_slider:
    events dispatched in one JavaScript turn are batched by React and move a slider one step
    between all of them. A real key press per turn is the only thing that moves one of these.

    THERE AND BACK, so a value some other pass chose on purpose survives. The frame-count cure
    for the avatar models sets a slider deliberately, and nudging it a step would quietly undo
    that. Two presses in opposite directions leave the number where it was and still make the
    form record it — and at either end of the range the pair is taken in the order that fits.

    ONLY WHAT THE SITE CALLS REQUIRED. The word is in the field's own block, so this asks the
    page rather than guessing which sliders matter; an optional slider nobody touched is a
    deliberate part of how this app explores a form.
    """
    try:
        marks = await page.evaluate(with_slot_stop(r"""() => {
            VIS_DECL
            const out = []
            document.querySelectorAll('[data-otoy-commit]').forEach(
                e => e.removeAttribute('data-otoy-commit'))
            // EACH SLIDER'S OWN FIELD, which is the smallest block around it that carries a
            // heading and no second slider. Both simpler ways are wrong on this form:
            //
            //   from the slider, up four levels   reaches its own widget ("0 0 120 Use arrow
            //                                     keys to adjust the value") and stops one
            //                                     short — the heading and the word Required
            //                                     are in a SIBLING block, not an ancestor
            //   from any heading, downwards       finds whichever slider happens to be inside
            //                                     that heading's ancestors, so "Prompt" laid
            //                                     claim to the inference-steps slider and a
            //                                     neighbour's "Required" spoke for it
            //
            // Growing the block until it holds a heading, and refusing it once it holds two
            // sliders, is the same boundary rule the upload slots use, for the same reason.
            let n = 0
            for (const slider of [...document.querySelectorAll('[role=slider]')].filter(vis)) {
                let block = slider.parentElement, field = null
                for (let d = 0; d < 6 && block; d++) {
                    if (SLOT_STOP(block)) break
                    if (block.querySelectorAll('[role=slider]').length > 1) break
                    if (block.querySelector('.generation-field-label')) { field = block; break }
                    block = block.parentElement
                }
                if (!field) continue
                if (!/required/i.test(field.textContent || '')) continue
                const i = n++
                slider.setAttribute('data-otoy-commit', String(i))
                out.push({i,
                          label: (field.querySelector('.generation-field-label')?.textContent
                                  || '').trim().slice(0, 30),
                          now: parseFloat(slider.getAttribute('aria-valuenow')),
                          min: parseFloat(slider.getAttribute('aria-valuemin')),
                          max: parseFloat(slider.getAttribute('aria-valuemax'))})
            }
            return out
        }"""))
    except Exception:
        return
    if not marks:
        return
    moved = 0
    for m in marks:
        try:
            thumb = page.locator('[data-otoy-commit="%d"]' % m["i"]).first
            if not await thumb.count():
                continue
            await thumb.focus()
            # At the top of the range ArrowRight does nothing, so the pair is taken the other
            # way round; anywhere else, out and back.
            at_top = m.get("max") is not None and m.get("now") is not None                 and m["now"] >= m["max"]
            first, second = ("ArrowLeft", "ArrowRight") if at_top                 else ("ArrowRight", "ArrowLeft")
            await page.keyboard.press(first)
            await page.wait_for_timeout(90)
            await page.keyboard.press(second)
            await page.wait_for_timeout(90)
            moved += 1
        except Exception:
            continue
    if moved:
        print("    click_create: %d required slider(s) given a value the form holds — %s "
              "(a number on screen is not one)"
              % (moved, ", ".join(m.get("label") or "?" for m in marks)))
    await _put_a_start_before_its_end(page, marks)


def _pair_up_starts_and_ends(marks):
    """Group the marked sliders into (start, end) pairs by what their labels say.

    A pair is two fields whose headings are the same once the words start and end are taken
    out — "Start S" and "End S", "Start Frame" and "End Frame". Nothing is assumed from the
    ORDER they appear in, because a form is free to lay them out either way round.
    """
    def base(label):
        words = re.split(r"[^a-z0-9]+", (label or "").lower())
        return " ".join(w for w in words if w and w not in
                        ("start", "begin", "beginning", "from", "end", "stop", "to", "finish"))

    def role(label):
        low = (label or "").lower()
        if re.search(r"\b(start|begin|beginning|from)\b", low):
            return "start"
        if re.search(r"\b(end|stop|finish|to)\b", low):
            return "end"
        return None

    by_base = {}
    for m in marks:
        r = role(m.get("label"))
        if r:
            by_base.setdefault(base(m.get("label")), {})[r] = m
    return [(v["start"], v["end"]) for v in by_base.values() if "start" in v and "end" in v]


async def _put_a_start_before_its_end(page, marks):
    """Make sure a start/end pair is actually in order before the form is submitted.

    THE FAILURE THIS ANSWERS, in the site's own words, three ways on one model:

        "The start time must be earlier than the end time. Please check your start and end
         time values to ensure the start is before the end."
        "It looks like your start time is after your end time."
        "Your audio segment is too short. Please provide a segment that is at least 1 second
         long."

    Reported exactly as it should have been: the message says what happened, it was the app's
    doing, and the app should have known better. Every slider on a form is given its value
    independently — which is right for a tool whose job is exploring forms, and wrong the moment
    two of those values have to agree with each other. Mirelo Ai's audio segment has a Start S
    and an End S, and picking both at random puts them the wrong way round about half the time.

    PINNED LOW, NOT WIDE, and the ranges are the reason. On that form Start runs 1–9 and End
    runs 2–10, while the uploaded clip is 5.6 seconds long — so taking End to its maximum would
    trade this failure for a segment that runs off the end of the audio. Both go to the bottom
    of their own range instead, and End is then stepped up until it is genuinely past Start:
    the shortest valid segment, which is the one guaranteed to fit inside whatever was uploaded.

    ONLY WHEN IT IS WRONG. A pair the randomiser already put in order is left completely alone,
    so this costs nothing on the forms that were never broken.
    """
    for start, end in _pair_up_starts_and_ends(marks):
        try:
            s_thumb = page.locator('[data-otoy-commit="%d"]' % start["i"]).first
            e_thumb = page.locator('[data-otoy-commit="%d"]' % end["i"]).first
            if not (await s_thumb.count() and await e_thumb.count()):
                continue

            async def value_of(thumb):
                got = await thumb.get_attribute("aria-valuenow")
                try:
                    return float(got)
                except (TypeError, ValueError):
                    return None

            s_now, e_now = await value_of(s_thumb), await value_of(e_thumb)
            if s_now is None or e_now is None or s_now < e_now:
                continue
            print("    click_create: '%s' is %g and '%s' is %g — the site rejects a start at or "
                  "after its end, so both go to the bottom of their range"
                  % (start.get("label") or "?", s_now, end.get("label") or "?", e_now))
            await s_thumb.focus()
            await page.keyboard.press("Home")
            await page.wait_for_timeout(90)
            await e_thumb.focus()
            await page.keyboard.press("Home")
            await page.wait_for_timeout(90)
            # STEPPED, because a slider's own step is whatever the site chose and pressing
            # ArrowRight is the only thing that moves one of these (see _set_radix_slider).
            # Bounded so a slider that refuses to move cannot spin here.
            for _ in range(20):
                s_now, e_now = await value_of(s_thumb), await value_of(e_thumb)
                if s_now is not None and e_now is not None and e_now > s_now:
                    break
                await page.keyboard.press("ArrowRight")
                await page.wait_for_timeout(60)
            print("    click_create: now %g and %g" % (s_now or -1, e_now or -1))
        except Exception:
            continue


async def click_create(page, caller="run_model"):
    """Click the Create/Generate button using real pointer events (React-safe).

    `caller` names whoever asked for this press, and is written to the submission
    ledger. Two presses for one model is the double-charge case, and "which code
    path pressed the second time" is the first question worth asking about it.

    JS .click() is silently ignored by React on controlled form buttons — the same
    root cause that broke the model picker.  This version returns the button's screen
    coordinates from JS and fires the actual click via page.mouse.click(), which sends
    real pointerdown/pointerup/click events that React always responds to.

    Returns True/False for backwards compatibility, but the real signal for
    "why" now lives in click_create.last_reason (checked by run_model/
    diagnose_failure) — 'ok' | 'concurrency_cap' | 'disabled'.
    """
    click_create.last_reason = 'disabled'
    # Clear any transient overlay sitting over the Create button before we click
    # (stray dialog / file-preview modal / tooltip / a genuinely-open account
    # menu) — see _clear_overlays_before_create. Cheap insurance; only logs if
    # the account menu was ACTUALLY on-screen (rare), not the off-screen phantom.
    if await _clear_overlays_before_create(page):
        print("    click_create: account menu was genuinely open over Create — cleared it")

    # THE SITE'S OWN COMBINATION RULES ARE A SUBMIT-TIME INVARIANT, so they are enforced HERE,
    # immediately before the press — not once, mid-fill, and hoped to survive.
    #
    # They were applied inside the fill, with five further passes running after them (schema
    # file inputs, required defaults, file-type verification, empty-slot population, the effects
    # failsafe) and, worse, with several OTHER code paths pressing Create again later:
    # after_filling_file_slots, after_schema_defaults, after_self_heal, and the resubmit guard.
    # Anything that re-touched a boolean, and every one of those later presses, got a form the
    # rules had never seen. That is how a model kept being rejected for a combination the rules
    # demonstrably fix — reported twice, and fairly, as still broken after being called fixed.
    #
    # Pressing Create is the only moment the form's state actually matters. Doing it here covers
    # every caller at once, including ones added later, and cannot be undone by a pass that runs
    # afterwards, because nothing does.
    #
    # This used to be imported inside the function, with a note saying a module-level import
    # would be a cycle. It would have been, once. oa_form_prefill no longer reaches back into
    # this module's neighbours in a way that returns here, so the import sits at the top with
    # every other one and the graph check in test_structural_budget.py keeps it honest.
    # Never raises — both passes swallow their own errors, and a rule we cannot apply must not
    # stop a submission.
    try:
        await _enforce_published_field_rules(page, RUN.platform_name or RUN.model_name)
        # AND THE RULES THAT ARE ABOUT VALUES RATHER THAN SWITCHES. Same moment, same reason:
        # a model that says a longer video needs particular settings said so on the page, and
        # the settings sweep picks each option on a coin toss without reading it.
        await _apply_conditional_setting_rules(page)
        # AND NO URL BOX IS LEFT ON SCREEN EMPTY. Read off the site's own record of the FFMpeg
        # runs: every submission that carried a URL was fetched and inspected, and every one
        # that carried NONE came back "We couldn't access the provided URL" — a form asking the
        # site to fetch nothing. Only ever writes into an empty box, so a correctly filled form
        # is untouched.
        await _fill_visible_urlmode_image_fields(page, RUN.platform_name or RUN.model_name)
        # AND THE NESTED-TIMELINE FILL, LAST, because a row can appear after it ran.
        #
        # FFMpeg API (Compose) is Tracks[] each holding Keyframes[], and its own fill sets
        # every Id, Type, Duration and Timestamp on the form at the moment it runs. On 19
        # August a run set three of each and Create still would not enable, with the form
        # asking for a Timestamp — while a probe of the same model found only TWO keyframes,
        # both filled. A later pass had added a third row, and a row that appears after the
        # fill has run is a row nobody fills.
        #
        # Same reasoning as the three passes above, which is why it sits with them: this is
        # the last moment before Create, so nothing can undo it. Gated on the model name, so
        # it is a no-op for everything else, and idempotent — it only writes into boxes that
        # are empty and only flips toggles that are off.
        await _fill_ffmpeg_form(page)
        # A FIELD THAT PUBLISHES ITS OWN ENTRY SHAPE — Bria's keypoint erasers state theirs and
        # were refused every attempt because the app wrote prose into them.
        await _fill_a_published_entry_shape(page)
        # AND THE MASK SLOT GETS THE LAST WORD, now the form is finished and both slots say
        # what they are holding. The swap at upload time can only use what existed when it ran,
        # and the mask slot is not always filled last — twice photographed holding a 1280x720
        # clip beside a 960x960 source.
        _wrong = await _masks_mod.a_mask_slot_that_does_not_match(page)
        if _wrong:
            # CLEARED FIRST, THEN WAITED FOR. Replacing the file in the input is not the same as
            # replacing the file the SITE holds: the first upload has already finalised to a URL,
            # and Create was pressed the moment the new one was set, so the site kept using the
            # old one — "dimensions don't match, one at 1080 and the other at 720", with the
            # right mask sitting in the slot. Every other upload in the fill waits for the
            # server to finalise; this one has to as well.
            await page.locator('input[type="file"]').nth(_wrong[0]).set_input_files([])
            forget_slot_upload(_wrong[0])   # cleared → forget it, or the record vouches for
            await page.wait_for_timeout(400)   # a file that is no longer in the slot
            await place_file_in_slot(page, _wrong[0], _wrong[1])
            await _wait_uploads_idle(page)
        # AND EVERY REQUIRED SLIDER HAS ACTUALLY BEEN TOUCHED, which is not the same as showing
        # a number. Last, for the same reason as the pass above: a slider can appear after
        # everything else has run.
        await _commit_required_sliders(page)
    except Exception as _e:
        print(f"    click_create: could not re-check the site's field rules ({str(_e)[:60]})")
    # AND IS THE PAGE STILL ALIVE? Asked HERE, which is the moment that was missing.
    #
    # The navigation already checks and reloads a crashed page, and it never fired, because the
    # crash does not happen at the door. From the run of 20 August, with the error page on
    # screen and the queue still advancing: models arrived, found their form, filled it, and
    # only then died — HeyGen Avatar 4 reported "No matching job ever appeared in the account
    # queue", which is exactly what pressing Create on a page that died mid-fill looks like.
    #
    # Reported twice, the second time with the answer in it: "still stuck, it needs to reload
    # until it starts working again" and "i just fixed it by manually clicking refresh twice —
    # cant you watch for that code and keep refreshing if you see it?" This is that, at the one
    # moment where a dead page costs a whole model.
    #
    # Cheap when nothing is wrong: one question to the page, and it returns immediately unless
    # the answer is the site's own crash. On a crash the form is gone with the page, so this
    # returns rather than pressing Create into the void — the caller records the recovery and
    # the attempt is retried on a live page.
    try:
        if await recover_if_the_page_crashed(page, where="before pressing Create"):
            # WHICH MODEL, AND AT WHICH STEP — because that is what settles whose bug it is.
            #
            # Reported after watching it happen: "it doesnt do it when manually using the app
            # only in automation". That is either us doing something a person would not, which
            # by the standing rule makes it ours to fix, or the automation opening model pages
            # a person never opens. A count cannot tell those apart; a list of models and the
            # step we were on can, and it is also exactly what the web team needs to reproduce.
            #
            # Into the forensic ledger rather than a counter, because the ledger already exists
            # for the claims that have to be trusted days later, and a second tally would be a
            # second thing to keep in step.
            _ledger("SITE_CRASHED", model=RUN.platform_name or RUN.model_name,
                    our_step=RUN.step, where="before pressing Create",
                    storage=getattr(recover_if_the_page_crashed, 'last_storage', None),
                    phase="edit" if PHASE.is_edit_test else "main")
            print("    click_create: the page had crashed and was reloaded — the form is gone "
                  "with it, so this attempt stops here and retries on a live page")
            click_create.last_reason = 'site_crashed'
            return False
    except Exception:
        pass
    # Wait up to 12 s for the button to become enabled, then fire a real mouse click.
    # FIX: was 5s (10x500ms) — console_log.txt shows video-upload models frequently
    # need a retry because the site's own upload-processing/validation regularly
    # outlasts 5s (upload reports "OK" locally well before the button unlocks),
    # burning a full retry (3s backoff + re-fill) for something that just needed
    # more patience.
    # SPEED: poll granularity is 200ms (60 x 200ms = same 12s ceiling), NOT 500ms.
    # This loop already exits the instant Create is enabled, so the only thing the
    # old 500ms interval bought was up to ~470ms of dead waiting per model after
    # the button had ALREADY unlocked. 200ms reacts ~2.5x faster with the same cap.
    _last_coords = {}
    # How many polls in a row we have seen Create present-but-disabled with nothing
    # uploading. See the early bail below.
    _stuck_disabled = 0
    for i in range(60):
        if _stop_requested():
            return False
        try:
            coords = await _read_the_create_buttons_state(page)
            _last_coords = coords or _last_coords
            # DISABLED, WITH NOTHING LEFT TO WAIT FOR.
            #
            # Create is legitimately disabled for a moment while a file finishes uploading
            # or the site revalidates the form, and that is the entire reason this loop is
            # patient. But once no upload is in flight, a disabled Create means a required
            # field is empty — a fact about the form, not a moment that passes. Standing
            # here for the full twelve seconds does not fill it in.
            #
            # Reported as the app 'sitting on model forms for extended periods doing
            # nothing', and it is: on a live run three models burned 946 seconds this way
            # across nine attempts, none of which ever succeeded, while the queue drained
            # to nothing because the pipeline submits nothing during a fill.
            #
            # 3 SECONDS, not zero. The concurrency-cap check below fires at ~2.5s and must
            # still get its chance, and a slow validation pass deserves a beat. After that
            # the answer is not going to change.
            if coords.get('found') and not coords.get('enabled') and not coords.get('obstructed'):
                try:
                    _uploading = _UPLOAD_TRACKER.get('inflight', 0) > 0
                except Exception:
                    _uploading = True          # unknown -> be patient, never hasty
                _stuck_disabled = 0 if _uploading else _stuck_disabled + 1
                if _stuck_disabled >= 15 and i >= 13:
                    print(f"    click_create: Create has been disabled for "
                          f"{_stuck_disabled * 0.2:.1f}s with nothing uploading — a required "
                          f"field is empty, so waiting longer cannot help")
                    click_create.last_reason = 'disabled'
                    return False
            else:
                _stuck_disabled = 0
            # An overlay covers Create — do NOT blind-click those coords. Clear
            # it and re-loop; never fall through to page.mouse.click() here.
            if coords.get('found') and coords.get('obstructed'):
                print("    click_create: Create is OBSTRUCTED (overlay/account menu on top) — clearing, not clicking")
                await _clear_overlays_before_create(page)
                await page.wait_for_timeout(250)
                continue
            if coords.get('enabled') and coords.get('x') and not coords.get('obstructed'):
                # Logged BEFORE the click, not after: a click that submits and
                # then raises is the exact case that caused a double charge, and
                # a ledger written after the click would have missed it.
                _step(f"click_create:{caller}")
                _ledger_press(RUN.model_name,
                              "edit" if PHASE.is_edit_test else "main", caller)
                try:
                    # ONE press, and only one. This used to be locator.click(),
                    # which is the wrong tool for a button whose entire job is to
                    # detach itself: Playwright retries the whole click action if
                    # the element goes away mid-action, and "submitted, therefore
                    # detached" is indistinguishable from "never clicked". That
                    # retry is a second real press ~1.5s later, and the site's own
                    # queue proves it happened — two jobs 1.5s apart on XAI - Grok
                    # Imagine (job_1785706528372 / job_1785706529996, and two more
                    # pairs like it), one requested run, charged twice.
                    #
                    # page.mouse.click() fires exactly one pointerdown/pointerup/
                    # click at the coordinates probed above and never re-resolves
                    # or retries. The actionability checks locator.click() gave us
                    # are already done by that probe: it scrolls Create into view,
                    # confirms it is enabled, and confirms nothing is on top of it.
                    # If the press genuinely does not land, the queue check below
                    # is what notices and presses again — deliberately, once.
                    # Open the submit window for the guard in _DEFUSE_FORM_SUBMITS_JS:
                    # inside it, form submission passes; outside it, submission is
                    # blocked and named (the crop-OK phantom on Hunyuan I2V).
                    try:
                        await page.evaluate("window.__otoyCreateWindow = Date.now()")
                    except Exception:
                        pass
                    # WHAT THE FORM ACTUALLY HELD, read in the last instant before it goes.
                    # One evaluation, no waiting; kept, not printed, so a success says nothing
                    # about it and a failure has the evidence. See
                    # what_the_form_is_about_to_send for what it cost not to have this.
                    FORM_AT_SUBMIT[RUN.platform_name or RUN.model_name] = (
                        await what_the_form_is_about_to_send(page))
                    await page.mouse.click(coords['x'], coords['y'])
                except Exception as _click_err:
                    # DO NOT blind-click again here.
                    #
                    # This used to fall through to page.mouse.click(), on the assumption
                    # that a click which raised did not happen. That assumption is false: a
                    # click can SUBMIT and then raise, because submitting is exactly what
                    # detaches the button and navigates the form out from under Playwright's
                    # post-click checks. The fallback then submitted a second time.
                    #
                    # Measured, not theorised: one Create press produced two jobs 1.5s apart
                    # (queue ids job_...253749 and job_...255262 at 21:47:33.749 and
                    # 21:47:35.262) against a single "→ XAI - Grok Imagine (Edit) [T2V]" in
                    # the log. Two generations, two lots of credits, for one requested run.
                    #
                    # There is already a correct way to decide this, and it is used right
                    # after this call: _resubmit_if_queue_says_nothing_started presses Create
                    # again ONLY when the account queue positively shows no job for us. That
                    # is the check this path was skipping. So report what happened and let
                    # that decide — if the click truly did nothing, it will press again; if
                    # it submitted, it will leave it alone.
                    print(f"    click_create: the click reported an error ({type(_click_err).__name__})"
                          " — NOT clicking again blind; the queue check decides")
                    click_create.last_reason = 'clicked_with_error'
                    return True
                click_create.last_reason = 'ok'
                return True
            if not coords.get('found'):
                break
        except Exception:
            pass

        # FIX: the site hard-caps the account at N concurrent in-flight
        # generations account-wide ("Maximum 10 concurrent generations
        # reached. Please wait for one to complete.") — the Create button is
        # disabled for that reason on MANY models simultaneously whenever the
        # queue is full, indistinguishable at a glance from a genuinely
        # missing required field. Unlike a real form-validation block, this
        # WILL resolve itself as soon as any in-flight job finishes — it just
        # needs real patience, not a fast give-up. Detected live via a user
        # screenshot showing this exact dialog while running this automation.
        if i == 12:  # ~2.5s in — cheap enough to only check once we're already waiting
            _capped = await _wait_out_the_site_concurrency_cap(page)
            if _capped == 'stopped':
                return False
            if _capped == 'waited':
                continue

        await page.wait_for_timeout(200)

    # Button never became enabled — do NOT click a disabled Create button.
    # Clicking it on dev.example.com opens a "Purchase Credits" dialog even when the
    # account has credits; the button is disabled because a required field is missing
    # (or, per click_create.last_reason == 'concurrency_cap', the queue never cleared
    # within the extra wait above).
    # Diagnostic: report the LAST observed button state so a bail is never a
    # mystery — found (button on page?), enabled (site unlocked it?), obstructed
    # (overlay on top?). If enabled=True and obstructed=False but we still got
    # here, that's a real click-logic bug to chase; enabled=False = a genuine
    # unmet required field; found=False = the Create button wasn't located.
    print("    click_create: gave up — last state: "
          f"found={_last_coords.get('found')} enabled={_last_coords.get('enabled')} "
          f"obstructed={_last_coords.get('obstructed')} (reason: {click_create.last_reason})")
    return False


# Visible text that lives in an alert-shaped container but is NOT a rejection.
#
# "Last provided file:" is the site's own banner showing leftover account-level history for a
# field — documented elsewhere in this file, where it already caused a different bug by making
# an image slot look like an audio slot. It matches [class*="alert"], so it was captured AS the
# failure reason: a run log with "Wan v2.6 [I2V] · 44.4s · Last provided file:" and nothing
# after it, twice. The real rejection was never read, so nothing could heal it and both
# attempts repeated identically.
#
# Filtered rather than trimmed: a truncated fragment in the error field is worse than no
# error, because it looks like an answer and stops anyone looking for the real one.
_NOT_AN_ERROR_PREFIXES = (
    "last provided file",
    "supported formats",
    "drag and drop",
    "browse uploaded files",
    # THE REQUIREMENTS SHEET IS NOT A REFUSAL. Some upload widgets state their input
    # spec ("Min. resolution : 720x720 / Any aspect i.e. : 956x544 / Min. duration : 3
    # seconds") in an alert-shaped container; six models in the 2026-08-24 diagnosis
    # run had that sheet reported as their FAILURE. A spec is what the site accepts,
    # not what it rejected.
    "min. resolution",
    "min. duration",
    "max. resolution",
    "max. duration",
)


async def get_page_errors(page):
    """Capture any visible error text on the page — excluding containers that are alert-shaped
    but informational (see _NOT_AN_ERROR_PREFIXES)."""
    errors = []
    ignored = []
    for sel in ['[class*="error-message"]', '[class*="alert"]', '[role="alert"]']:
        try:
            els = page.locator(sel)
            count = await els.count()
            for i in range(count):
                text = await els.nth(i).inner_text(timeout=1000)
                text = text.strip()
                if not text:
                    continue
                if text.lower().startswith(_NOT_AN_ERROR_PREFIXES):
                    ignored.append(text[:60])
                    continue
                errors.append(text[:150])
        except Exception:
            pass
    if ignored and not errors:
        # SAY SO. Silently returning None here would turn "we read the wrong thing" into "there
        # was no error", which is how this hid: the failure had a reason and we reported a
        # fragment of a banner instead.
        print(f"  page errors: ignored {len(ignored)} informational banner(s) "
              f"({ignored[0]!r}…) — no real error text found")
    return '; '.join(errors) if errors else None


SUBMIT_RECORD_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                   "submitted_requests.json")


def _install_submit_recorder(context, keep=40):
    """Record what the SITE actually sends when we press Create.

    Every diagnosis of the AI Avatar failure so far has been an inference from the form, and
    each one was wrong in turn — the frame count, the length of the spoken text, the voice. The
    form is not the evidence; the request is. This writes each generation request's body to
    submitted_requests.json so the question "what did we actually submit" has an answer instead
    of a theory.

    Passive: it only listens. A failure to record can never affect a run, so everything here is
    wrapped and silent.
    """
    def _on_request(req):
        try:
            if req.method not in ("POST", "PUT"):
                return
            url = req.url
            # The generation endpoints, not telemetry/auth chatter.
            if not re.search(r'/(generat|predict|submit|inference|queue|job|run)', url, re.I):
                return
            # The price checker fires on every keystroke and looks exactly like a submit. Recording
            # it was actively misleading: a cost-estimate body was mistaken for "what the site
            # received" and used to argue the user's own manual finding was impossible. Only the
            # real submission is worth keeping.
            if re.search(r'cost-estimate|estimate|price|validate', url, re.I):
                return
            body = None
            try:
                body = req.post_data
            except Exception:
                pass
            if not body or len(body) > 200_000:
                return
            # THE AUTHORITATIVE "a generation was submitted" SIGNAL.
            #
            # This is the actual HTTP request, seen the instant it leaves the browser —
            # unlike the account queue, which lags. Veo 3.1 double-charged because the
            # site submitted on a setting change and the queue API had not listed that job
            # in the two seconds before Create was pressed, so the guard saw nothing and
            # pressed anyway. Recorded here, there is nothing to lag behind.
            RUN.last_observed_submit_at = time.time()

            entry = {
                "at": datetime.now().isoformat(timespec="seconds"),
                "model": RUN.model_name,
                # WHAT OUR CODE WAS DOING WHEN THE SITE RECEIVED THIS.
                #
                # XAI - Grok Imagine sends TWO /api/generate calls per run, ~2s apart. The
                # first carries the site's untouched defaults (num_images 1, png) and the
                # second carries our randomised values (num_images 3, webp) — so the first
                # is fired by something in the form-filling steps, before Create is ever
                # pressed, and it costs a full generation. The request bodies proved the
                # duplication but not the cause, because nothing recorded which of our own
                # steps was in progress. This does.
                "our_step": RUN.step,
                "url": url[:200],
                "body": body[:8000],
            }
            try:
                existing = []
                if _os.path.exists(SUBMIT_RECORD_FILE):
                    with open(SUBMIT_RECORD_FILE, encoding="utf-8") as f:
                        existing = json.load(f) or []
                existing.append(entry)
                # ATOMIC: this file is READ BACK at the top of this same handler, so a
                # truncating write interrupted mid-dump leaves a half-written list that the
                # next request fails to parse — and the record of what the site submitted, the
                # thing that catches a double charge, silently stops accumulating.
                _env_cfg.atomic_write_json(SUBMIT_RECORD_FILE, existing[-keep:], indent=1)
            except Exception:
                pass
        except Exception:
            pass

    try:
        context.on("request", _on_request)
    except Exception:
        pass
