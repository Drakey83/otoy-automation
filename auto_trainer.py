"""
OTOY Automation Auto-Trainer
=============================
Automatically scans every model whose profile is 'generic' and performs a
deep UI scan that captures the elements the standard discovery scan MISSES:

  • Aspect-ratio buttons  — aria-label "Select X aspect ratio"
  • Image-count buttons   — aria-label "Generate N images"
  • Whether a Sample/Clear enhance button exists
  • Whether the model takes image, video, or audio input

These are written back into models_discovered.json as enriched settings so
the generic profile runner can click them reliably using their aria-labels.

After all scans complete, the profile classifier is re-run — new patterns
detected in the settings (e.g. a LoRA setting) can upgrade a model from
'generic' to a specialised profile automatically.

Usage:
  python auto_trainer.py                     # scan ALL models (generic + trained)
  python auto_trainer.py --generic-only      # scan only profile='generic' models
  python auto_trainer.py --type T2I          # scan only Text-to-Image models
  python auto_trainer.py --limit 20          # stop after 20 models
  python auto_trainer.py --resume            # skip models already marked trained

Press Ctrl+C at any time — progress is saved after each model.
"""

import browser_session as _bsess
import asyncio, json, os, sys
import environment_config as _env_cfg
from oa_model_knowledge import input_flags_from_slots   # the one derivation of the input flags
import oa_timing as _timing
# At the top, because DEEP_SCAN_JS below is wrapped where it is defined. It used to be imported
# just above deep_scan(), the one caller that remembered to wrap — see the note on the constant.
from oa_slot_boundary import with_slot_stop
from oa_upload import _settle_until          # a poll with a ceiling, not a sleep (B41)
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
import tray_watch
from profile_classifier import reclassify_all

# DEV, DELIBERATELY, whatever environment is active — this is not an oversight.
#
# Dev gets every model the moment it is released and is the SOURCE OF TRUTH for the catalog;
# Beta-Prod should have the same set, and Production only ever carries models already tested
# and judged to be working. This scanner builds the master reference, so it must read the
# environment that has everything — not whichever one the interface happens to be pointed at.
# "Update All Models" is Dev-only for the same reason and refuses to run anywhere else.
#
# Confirmed by the project owner on 2026-08-12, after a structural audit flagged it as a
# possible defect. Written down here so the next person to notice it — or the next audit —
# does not "fix" it into scanning an environment that is missing the newest models.
BASE_URL = "https://dev.example.com"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DISCOVERED_FILE = os.path.join(BASE_DIR, "models_discovered.json")
CREDS_FILE = os.path.join(BASE_DIR, "credentials.json")
PROFILE_DIR = os.path.join(BASE_DIR, "browser_profile_discovery")

# ---------------------------------------------------------------------------
# Deep-scan JS — captures the elements SCAN_SETTINGS_JS misses
# ---------------------------------------------------------------------------

# WRAPPED WHERE IT IS DEFINED, so no importer can forget.
#
# This program holds fourteen `VISIBLE(` markers that with_slot_stop expands before the browser
# sees them. It used to be a bare string, wrapped at ONE of its two call sites: deep_scan() below
# did, discover_models did not. So every model the app's own discovery buttons added was scanned
# by a program that threw "VISIBLE is not defined" on its first line — swallowed by the caller's
# except — and recorded BLANK: no prompt, no image input, no required fields, and auto_trained
# stamped True so --resume never came back for it. Seventy models in the installed dev catalogue
# carried that signature on 2026-09-10, including ten the owner had discovered the day before.
#
# A shared constant that needs a splice is spliced once, here. deep_scan() passes it straight
# through; tests/test_every_in_page_program_is_defined proves no unexpanded marker reaches a page.
DEEP_SCAN_JS = with_slot_stop("""() => {
    const result = {
        has_prompt: false,
        has_sample_button: false,
        has_image_input: false,
        has_video_input: false,
        has_audio_input: false,
        enhanced_groups: []
    };

    // ── Basic capability flags ────────────────────────────────────────────
    const ta = document.querySelector('textarea');
    result.has_prompt = !!(ta && VISIBLE(ta));

    const allClickable = Array.from(document.querySelectorAll(
        'button,[role="radio"],[role="tab"]'
    )).filter(b => VISIBLE(b));

    result.has_sample_button = !!allClickable.find(b => b.textContent.trim() === 'Sample');
    result.has_image_input   = !!allClickable.find(b => /browse uploaded/i.test(b.textContent));
    result.has_video_input   = !!(
        document.querySelector('input[type="file"][accept*="video"]') ||
        allClickable.find(b => /video/i.test(b.textContent) && /upload|browse/i.test(b.textContent))
    );
    result.has_audio_input   = !!(
        document.querySelector('input[type="file"][accept*="audio"]') ||
        allClickable.find(b => /audio/i.test(b.textContent) && /upload|browse/i.test(b.textContent))
    );

    // ── Chrome button skip set ────────────────────────────────────────────
    const SKIP_TEXT = new Set([
        'sample','clear','create','generate','cancel','close','back','next',
        'ok','done','submit','reset','browse uploaded files','use selected file',
        'upload','use url','load more','select all','deselect all','save'
    ]);
    const isChrome = btn => {
        const txt = (btn.textContent || '').trim().toLowerCase();
        return SKIP_TEXT.has(txt) || txt.length === 0 || txt.length > 40
            || /^[<>←→↑↓\\+\\-×✕▼▾]$/.test(txt);
    };

    // Labels that are UI chrome, not model settings
    const SKIP_GROUP_LABELS = new Set([
        'filter gallery','image actions','video actions','media actions',
        'gallery filters','gallery actions','file actions','actions',
        'tools','edit options','download options','sort by','view options',
        'tabs','navigation','media type','media filters'
    ]);

    // ── findLabel — label for a button cluster container ──────────────────
    const findLabel = container => {
        // 0. Text/label child INSIDE container that comes before the first button
        const firstBtn = container.querySelector(
            'button,[role="radio"],[role="tab"],input,select,[role="slider"],[role="combobox"]'
        );
        if (firstBtn) {
            for (const ch of container.children) {
                if (ch === firstBtn || ch.contains(firstBtn)) break;
                if (!ch.querySelector('button,input,select,[role="radio"],[role="slider"],[role="combobox"]')) {
                    const t = (ch.textContent||'').trim().split('\\n')[0].trim();
                    if (t && t.length > 1 && t.length < 60) return t;
                }
            }
        }

        // 1. aria-label on container
        let lbl = (container.getAttribute('aria-label') || '').trim();
        if (lbl) return lbl;

        // 2. aria-labelledby
        const llby = container.getAttribute('aria-labelledby');
        if (llby) {
            const el = document.getElementById(llby);
            if (el) { lbl = (el.textContent || '').trim(); if (lbl) return lbl; }
        }

        // 3. Previous sibling elements (section header above the button row)
        let sib = container.previousElementSibling;
        for (let i = 0; i < 4 && sib; i++) {
            if (sib.querySelector('button,input,select,textarea,[role="radio"],[role="slider"]')) break;
            lbl = (sib.textContent || '').trim().split('\\n')[0].trim();
            if (lbl && lbl.length > 1 && lbl.length < 60) return lbl;
            sib = sib.previousElementSibling;
        }

        // 4. Parent's own children before this container
        const parent = container.parentElement;
        if (parent) {
            for (const child of parent.children) {
                if (child === container || child.contains(container)) break;
                if (!child.querySelector('button,input,select,[role="radio"],[role="slider"]')) {
                    lbl = (child.textContent || '').trim().split('\\n')[0].trim();
                    if (lbl && lbl.length > 1 && lbl.length < 60) return lbl;
                }
            }
            // 5. Grandparent scan
            const gp = parent.parentElement;
            if (gp) {
                for (const child of gp.children) {
                    if (child.contains(container)) break;
                    if (!child.querySelector('button,input,select,[role="radio"],[role="slider"]')) {
                        lbl = (child.textContent || '').trim().split('\\n')[0].trim();
                        if (lbl && lbl.length > 1 && lbl.length < 60) return lbl;
                    }
                }
            }
        }
        return '';
    };

    // ── detectAs — map label/options to a semantic category ───────────────
    const detectAs = (label, options) => {
        const l = label.toLowerCase();
        const o = (options || []).join(' ').toLowerCase();
        if (/aspect.?ratio/.test(l))                           return 'aspect_ratio';
        if (/\\bcount\\b|number.?of.?image|images per/.test(l)) return 'count';
        if (/\\bduration\\b/.test(l))                          return 'duration';
        if (/output.?format|\\bformat\\b/.test(l) || /mp4|webm|mov/.test(o)) return 'output_format';
        if (/\\bresolution\\b/.test(l) || /720p|1080p|\\b4k\\b|\\b2k\\b/.test(o)) return 'resolution';
        if (/\\bquality\\b/.test(l))                           return 'quality';
        if (/\\bstyle\\b/.test(l))                             return 'style';
        if (/\\bplacement\\b/.test(l))                         return 'placement';
        if (/\\bscale\\b/.test(l))                             return 'scale';
        if (/motion.?strength|motion.?amount/.test(l))         return 'motion_strength';
        if (/\\bcamera\\b/.test(l))                            return 'camera';
        if (/\\bmodel\\b/.test(l) && (options||[]).length <= 8) return 'model_variant';
        if (/\\blora\\b/.test(l))                              return 'lora';
        if (/\\bsampler\\b/.test(l))                           return 'sampler';
        if (/\\bscheduler\\b/.test(l))                         return 'scheduler';
        if (/\\blanguage\\b/.test(l))                          return 'language';
        if (/\\bvoice\\b/.test(l))                             return 'voice';
        return null;
    };

    // ── Button-group scan ─────────────────────────────────────────────────
    const seenContainers = new Set();
    const candidates = [];

    // Strategy A: group by direct parent
    for (const btn of allClickable) {
        if (isChrome(btn)) continue;
        const p = btn.parentElement;
        if (!p || seenContainers.has(p)) continue;
        seenContainers.add(p);
        const cluster = Array.from(p.querySelectorAll(
            'button,[role="radio"],[role="tab"]'
        )).filter(b => VISIBLE(b) && !isChrome(b));
        if (cluster.length >= 2) candidates.push({ container: p, btns: cluster });
    }

    // Strategy B: role=radiogroup / role=group containers
    for (const rg of document.querySelectorAll('[role="radiogroup"],[role="group"]')) {
        if (!VISIBLE(rg) || seenContainers.has(rg)) continue;
        seenContainers.add(rg);
        const cluster = Array.from(rg.querySelectorAll(
            'button,[role="radio"],[role="tab"]'
        )).filter(b => VISIBLE(b) && !isChrome(b));
        if (cluster.length >= 2) candidates.push({ container: rg, btns: cluster });
    }

    // Keep only most-specific containers; exclude dialogs and nav
    const pageLevel = candidates
        .filter(c => !candidates.some(o => o !== c && c.container.contains(o.container)))
        .filter(c => !c.container.closest('[role="dialog"]') &&
                     !c.container.closest('nav,[role="navigation"],header'));

    const seenLabels = new Set();
    for (const { container, btns } of pageLevel) {
        const rawLabel = findLabel(container);
        if (!rawLabel) continue;
        const label = rawLabel.replace(/\\s+/g, ' ').split('\\n')[0].trim();
        const key   = label.toLowerCase();
        if (seenLabels.has(key) || SKIP_GROUP_LABELS.has(key)) continue;
        seenLabels.add(key);

        const options    = btns.map(b => (b.textContent || '').trim().split('\\n')[0].trim()).filter(Boolean);
        const ariaLabels = btns.map(b => b.getAttribute('aria-label')).filter(Boolean);

        // Skip groups that are purely Sample/Clear
        if (options.every(o => ['sample','clear'].includes(o.toLowerCase()))) continue;

        result.enhanced_groups.push({
            type: 'button_group',
            label,
            detected_as: detectAs(label, options),
            options,
            aria_labels: ariaLabels
        });
    }

    // ── findInputLabel — label for a single form control ─────────────────
    const findInputLabel = el => {
        if (el.id) {
            const lf = document.querySelector('label[for="' + el.id + '"]');
            if (lf) return (lf.textContent||'').trim().split('\\n')[0].trim();
        }
        let lbl = (el.getAttribute('aria-label')||'').trim();
        if (lbl) return lbl;
        const llby = el.getAttribute('aria-labelledby');
        if (llby) {
            const el2 = document.getElementById(llby);
            if (el2) { lbl = (el2.textContent||'').trim().split('\\n')[0].trim(); if (lbl) return lbl; }
        }
        const wrap = el.closest('label');
        if (wrap) {
            lbl = Array.from(wrap.childNodes).filter(n => n.nodeType===3)
                .map(n => n.textContent.trim()).join(' ').trim();
            if (!lbl) lbl = (wrap.textContent||'').trim().replace(/[\\d.%]+/g,'').trim().split('\\n')[0].trim();
            if (lbl && lbl.length > 1) return lbl;
        }
        const par = el.parentElement;
        if (par) {
            let sib = el.previousElementSibling;
            for (let i=0; i<3 && sib; i++, sib=sib.previousElementSibling) {
                if (!sib.querySelector('input,select,button,[role="slider"],[role="combobox"]')) {
                    lbl = (sib.textContent||'').trim().split('\\n')[0].trim();
                    if (lbl && lbl.length>1 && lbl.length<60) return lbl;
                }
            }
            for (const ch of par.children) {
                if (ch === el || ch.contains(el)) break;
                if (!ch.querySelector('input,select,button,[role="slider"],[role="combobox"]')) {
                    lbl = (ch.textContent||'').trim().split('\\n')[0].trim();
                    if (lbl && lbl.length>1 && lbl.length<60) return lbl;
                }
            }
        }
        return findLabel(par || el);
    };

    // ── Slider scan — both native range and Radix [role="slider"] ─────────
    const SLIDER_SKIP = new Set(['seed','random seed']);
    const detectSlider = l => {
        if (/\\bscale\\b/.test(l))             return 'scale';
        if (/\\bopacity\\b/.test(l))            return 'opacity';
        if (/\\bstrength\\b|intensity/.test(l)) return 'strength';
        if (/\\bsteps?\\b|inference/.test(l))   return 'steps';
        if (/guidance|cfg/.test(l))             return 'guidance';
        if (/\\bduration\\b/.test(l))           return 'duration';
        if (/motion/.test(l))                   return 'motion_strength';
        if (/creativ|variation/.test(l))        return 'creativity';
        if (/temperature|temp/.test(l))         return 'temperature';
        if (/\\bspeed\\b/.test(l))              return 'speed';
        if (/\\bweight\\b/.test(l))             return 'weight';
        if (/\\bblur\\b/.test(l))               return 'blur';
        if (/\\bnoise\\b/.test(l))              return 'noise';
        if (/contrast/.test(l))                 return 'contrast';
        if (/brightness/.test(l))               return 'brightness';
        if (/saturation/.test(l))               return 'saturation';
        if (/sharpn/.test(l))                   return 'sharpness';
        return null;
    };

    // Native input[type="range"]
    for (const sl of Array.from(document.querySelectorAll('input[type="range"]'))
            .filter(s => VISIBLE(s) &&
                         !s.closest('[role="dialog"]') && !s.closest('nav,header'))) {
        let lbl = findInputLabel(sl);
        if (!lbl) continue;
        lbl = lbl.split('\\n')[0].trim();
        const key = lbl.toLowerCase();
        if (SLIDER_SKIP.has(key) || seenLabels.has(key)) continue;
        seenLabels.add(key);
        result.enhanced_groups.push({
            type: 'slider', label: lbl, detected_as: detectSlider(key),
            min: parseFloat(sl.min||'0'), max: parseFloat(sl.max||'100'),
            step: parseFloat(sl.step||'1'), default_value: parseFloat(sl.value)
        });
    }

    // Radix/custom [role="slider"]
    for (const sl of Array.from(document.querySelectorAll('[role="slider"]'))
            .filter(s => VISIBLE(s) &&
                         !s.closest('[role="dialog"]') && !s.closest('nav,header'))) {
        // Try to find the slider root (container with aria-orientation or data attrs)
        const root = sl.closest('[data-orientation],[aria-orientation]') || sl.parentElement;
        let lbl = findInputLabel(sl);
        if (!lbl && root) lbl = findLabel(root);
        if (!lbl) continue;
        lbl = lbl.split('\\n')[0].trim();
        const key = lbl.toLowerCase();
        if (SLIDER_SKIP.has(key) || seenLabels.has(key)) continue;
        seenLabels.add(key);
        result.enhanced_groups.push({
            type: 'slider', label: lbl, detected_as: detectSlider(key),
            min: parseFloat(sl.getAttribute('aria-valuemin')||'0'),
            max: parseFloat(sl.getAttribute('aria-valuemax')||'100'),
            step: parseFloat(sl.getAttribute('aria-valuestep')||'1'),
            default_value: parseFloat(sl.getAttribute('aria-valuenow')||'0')
        });
    }

    // ── Toggle/switch scan ────────────────────────────────────────────────
    for (const tog of Array.from(document.querySelectorAll(
            'input[type="checkbox"],[role="switch"]'))
            .filter(t => VISIBLE(t) &&
                         !t.closest('[role="dialog"]') && !t.closest('nav,header'))) {
        let lbl = findInputLabel(tog);
        if (!lbl) continue;
        lbl = lbl.split('\\n')[0].trim();
        const key = lbl.toLowerCase();
        if (seenLabels.has(key)) continue;
        seenLabels.add(key);
        const isOn = tog.type === 'checkbox' ? tog.checked :
                     tog.getAttribute('aria-checked') === 'true';
        result.enhanced_groups.push({
            type: 'toggle', label: lbl, detected_as: null,
            options: ['on','off'], default_value: isOn
        });
    }

    // ── Native <select> scan ──────────────────────────────────────────────
    for (const sel of Array.from(document.querySelectorAll('select'))
            .filter(s => VISIBLE(s) &&
                         !s.closest('[role="dialog"]') && !s.closest('nav,header'))) {
        let lbl = findInputLabel(sel);
        if (!lbl) continue;
        lbl = lbl.split('\\n')[0].trim();
        const key = lbl.toLowerCase();
        if (seenLabels.has(key)) continue;
        seenLabels.add(key);
        const opts = Array.from(sel.options).map(o => o.text.trim()).filter(Boolean);
        if (opts.length < 2) continue;
        result.enhanced_groups.push({
            type: 'select', label: lbl, detected_as: detectAs(lbl, opts), options: opts
        });
    }

    // ── Custom combobox/dropdown (Radix Select, non-native) ───────────────
    for (const cb of Array.from(document.querySelectorAll('[role="combobox"]'))
            .filter(el => VISIBLE(el) &&
                          !el.closest('[role="dialog"]') && !el.closest('nav,header'))) {
        let lbl = findInputLabel(cb);
        if (!lbl) continue;
        lbl = lbl.split('\\n')[0].trim();
        const key = lbl.toLowerCase();
        if (seenLabels.has(key) || SKIP_GROUP_LABELS.has(key)) continue;
        seenLabels.add(key);
        const curVal = (cb.textContent||'').trim().split('\\n')[0].replace(/[▼▾↓⌄]+/g,'').trim();
        result.enhanced_groups.push({
            type: 'combobox', label: lbl, detected_as: detectAs(lbl, curVal ? [curVal] : []),
            options: [], current_value: curVal
        });
    }

    // ── Number input scan ─────────────────────────────────────────────────
    for (const ni of Array.from(document.querySelectorAll('input[type="number"]'))
            .filter(n => VISIBLE(n) &&
                         !n.closest('[role="dialog"]') && !n.closest('nav,header'))) {
        let lbl = findInputLabel(ni);
        if (!lbl) continue;
        lbl = lbl.split('\\n')[0].trim();
        const key = lbl.toLowerCase();
        if (SLIDER_SKIP.has(key) || seenLabels.has(key)) continue;
        seenLabels.add(key);
        result.enhanced_groups.push({
            type: 'number_input', label: lbl, detected_as: detectSlider(key),
            min: parseFloat(ni.min||'0'), max: parseFloat(ni.max||'9999'),
            step: parseFloat(ni.step||'1'), default_value: parseFloat(ni.value||ni.min||'0')
        });
    }

    // ── Text fields: EVERY textarea / text input / contenteditable ─────────
    // Previously discovery only recorded a single has_prompt boolean and
    // never enumerated text fields — so a model's SECONDARY required text
    // field (e.g. ElevenLabs - Eleven v3's "DialogueBlock #1 > TEXT
    // (Required)", a second <textarea placeholder="Enter text here">) was
    // completely invisible, and the automation left it empty, which greys
    // out Create / fails the generation. Now every text field is captured,
    // each flagged with whether it's marked "Required" and whether it's the
    // main prompt, so the filler knows to populate ALL of them.
    const requiredNear = (el) => {
        // true if any ancestor within 4 levels contains a leaf whose exact
        // text is "Required" (case-insensitive) — matches the observed
        // structure where the field's container holds [<label>, "Required"].
        let c = el;
        for (let i = 0; i < 4 && c; i++) {
            c = c.parentElement;
            if (!c) break;
            const leaves = Array.from(c.querySelectorAll('*'))
                .filter(e => e.children.length === 0 && e.textContent.trim());
            if (leaves.some(e => e.textContent.trim().toLowerCase() === 'required')) return true;
        }
        return false;
    };
    const textFieldLabel = (el) => {
        let c = el;
        for (let i = 0; i < 4 && c; i++) {
            c = c.parentElement;
            if (!c) break;
            const leaves = Array.from(c.querySelectorAll('*'))
                .filter(e => e.children.length === 0 && e.textContent.trim());
            const lbl = leaves.find(e => {
                const t = e.textContent.trim();
                return t && t.length < 30 && t.toLowerCase() !== 'required'
                    && !/enter .*here|prompt here|type .*here/i.test(t);
            });
            if (lbl) return lbl.textContent.trim();
        }
        return '';
    };
    result.text_fields = [];
    for (const tf of Array.from(document.querySelectorAll(
            'textarea, input[type="text"], [contenteditable="true"]'))
            .filter(t => VISIBLE(t) &&
                         !t.closest('[role="dialog"]') && !t.closest('nav,header'))) {
        const placeholder = tf.getAttribute('placeholder') || '';
        const label = textFieldLabel(tf);
        const required = requiredNear(tf);
        const isMainPrompt = /prompt/i.test(placeholder) || /prompt/i.test(label);
        result.text_fields.push({
            type: 'text_input',
            label: label || placeholder || 'text',
            placeholder,
            required,
            is_main_prompt: isMainPrompt,
            detected_as: isMainPrompt ? 'prompt' : (required ? 'required_text' : 'text'),
        });
    }

    // ── EVERY "Required" marker on the page, mapped to its control type ────
    // Explicit, exhaustive capture so nothing marked Required slips through
    // (per the requirement to see EVERY required field). Records the label
    // and what kind of control the Required marker sits next to (textarea,
    // file upload, combobox, etc.) so the filler can be sure to satisfy each.
    result.required_fields = [];
    for (const req of Array.from(document.querySelectorAll('*'))
            .filter(e => e.children.length === 0 &&
                         e.textContent.trim().toLowerCase() === 'required' &&
                         VISIBLE(e) &&
                         !e.closest('[role="dialog"]') && !e.closest('nav,header'))) {
        let c = req, control = '', label = '';
        for (let i = 0; i < 6 && c; i++) {
            c = c.parentElement;
            if (!c) break;
            if (!control) {
                if (c.querySelector('textarea')) control = 'textarea';
                else if (c.querySelector('input[type="file"]')) control = 'file';
                else if (c.querySelector('[role="combobox"],select')) control = 'combobox';
                else if (c.querySelector('input')) control = 'input';
            }
            if (!label) {
                const leaves = Array.from(c.querySelectorAll('*'))
                    .filter(e => e.children.length === 0 && e.textContent.trim());
                const lbl = leaves.find(e => {
                    const t = e.textContent.trim();
                    return t && t.length < 30 && t.toLowerCase() !== 'required';
                });
                if (lbl) label = lbl.textContent.trim();
            }
            if (control && label) break;
        }
        result.required_fields.push({ label, control });
    }

    // ── Blind-spot audit: flag any visible interactive control NOT covered
    // by the categories scanned above ── This makes discovery self-auditing:
    // instead of trusting a hand-picked sample of model pages, EVERY model
    // reports any control type the scan doesn't understand, so a new blind
    // spot (like the text-field one was) can never hide across the catalog.
    // Aggregate result.unrecognized_controls across all models to review.
    result.unrecognized_controls = [];
    const KNOWN = el => {
        const tag = el.tagName.toLowerCase();
        const type = (el.getAttribute('type') || '').toLowerCase();
        const role = (el.getAttribute('role') || '').toLowerCase();
        if (tag === 'button' || role === 'button' || role === 'radio' || role === 'tab') return true; // buttons / button groups
        if (tag === 'textarea' || role === 'textbox' || el.isContentEditable) return true; // text fields
        if (role === 'slider') return true;                                             // sliders
        if (role === 'switch') return true;                                             // toggles
        if (role === 'combobox' || tag === 'select') return true;                       // dropdowns
        if (role === 'radiogroup' || role === 'group' || role === 'tablist') return true; // group containers
        if (role === 'menu' || role === 'menuitem' || role === 'listbox' || role === 'option' || role === 'presentation') return true;
        if (tag === 'input') {
            // range/number/checkbox/text/search/file are all handled or are chrome
            if (['range','number','checkbox','text','search','file','hidden','radio','submit','button'].includes(type) || type === '') return true;
        }
        return false;
    };
    const seenUnknown = new Set();
    for (const el of Array.from(document.querySelectorAll(
            'input,textarea,select,[role],[contenteditable="true"]'))) {
        if (!VISIBLE(el)) continue;                       // not visible
        if (el.closest('[role="dialog"]') || el.closest('nav,header')) continue;
        if (KNOWN(el)) continue;
        const tag = el.tagName.toLowerCase();
        const type = el.getAttribute('type') || '';
        const role = el.getAttribute('role') || '';
        // only genuine INPUT-widget roles — NOT layout/output roles like
        // separator (panel resize handle), scrollbar, progressbar, meter,
        // which are chrome, not settings the user fills.
        const INTERACTIVE_ROLES = ['spinbutton','searchbox','colorpicker','datepicker'];
        // Real input tags or genuine input-widget roles only — no focusable-
        // element fallback (that caught chrome like the panel resize separator).
        const looksInput = ['input','select','textarea'].includes(tag) ||
            INTERACTIVE_ROLES.includes(role.toLowerCase());
        if (!looksInput) continue;
        const key = tag + '|' + type + '|' + role;
        if (seenUnknown.has(key)) continue;
        seenUnknown.add(key);
        result.unrecognized_controls.push({
            tag, type, role,
            aria: (el.getAttribute('aria-label') || '').slice(0, 60),
        });
    }

    return result;
}""")


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------

def load_discovered():
    """The catalogue this scan will add to, or a clean stop before it starts.

    The shared reader separates a catalogue that is ABSENT — ordinary, a first scan — from one
    that EXISTS and will not parse. On the second, this refuses to run at all rather than
    scanning for hours and declining to save at the end, which is what every other loader in
    the app does. The difference is that those run inside a live app that has to keep working;
    this is a command-line scanner whose only product IS the catalogue, so there is nothing
    left to do once it cannot be written. Stopping in the first second, with the reason and the
    location of the preserved copy, is the whole of the useful behaviour.
    """
    data, safe = _env_cfg.read_json(DISCOVERED_FILE, {"models": []},
                                    label="models_discovered.json")
    if not safe:
        raise SystemExit(
            f"\nStopping before the scan starts: {DISCOVERED_FILE} exists but could not be "
            f"read.\nScanning now would end by writing a fresh catalogue over it, replacing "
            f"every model with just the ones this run happened to reach.\nA copy of the "
            f"unreadable file is beside it, ending in .corrupt. Restore or delete it, then "
            f"run this again.")
    return data


def save_discovered(data):
    """Checkpoint the catalogue. Written after every model in a scan that runs for hours.

    THE SHARED WRITER, and this function used to be a hand-rolled copy of it — the same
    write-to-temp, the same ten-attempt PermissionError retry for the dashboard's HTTP polls,
    written out again a few lines apart. The copy had drifted in one respect, and it was the
    respect that mattered: after five seconds of contention it gave up on the rename and
    byte-copied the temp file into the live path through `open(DISCOVERED_FILE, "w")`.

    That open TRUNCATES the catalogue to nothing before a single byte is written, and it is
    reached only when the file is already contended — the one moment the process is most
    likely to be interrupted. If anything failed in between, or the read it was copying from
    threw, the app had no catalogue at all: 1,147 models, gone, presenting as "the app forgot
    every model" rather than as a damaged file. The comment above it called this "better than
    losing the save entirely."

    It also hid from tests/test_atomic_writes.py, which asked whether the body of a truncating
    write serialised JSON. This one copied bytes, so it did not, so it was never looked at.
    That gate is gone now. The read side is guarded in load_discovered, which stops the scan
    before it starts rather than letting it reach here with nothing worth saving.
    """
    try:
        _env_cfg.write_machine_json(DISCOVERED_FILE, data)
    except PermissionError:
        # Raised only after the shared writer's own ten retries. The previous catalogue is
        # intact and complete, this checkpoint is skipped, and the next model saves again.
        print(f"  !! save_discovered: {DISCOVERED_FILE} stayed locked — this save was skipped, "
              f"will retry after the next model")


def load_creds():
    if not os.path.exists(CREDS_FILE):
        return None
    with open(CREDS_FILE, encoding="utf-8") as f:
        c = json.load(f)
    if c.get("basic_auth_username") not in (None, "", "YOUR_USERNAME_HERE"):
        return {"username": c["basic_auth_username"], "password": c["basic_auth_password"]}
    return None


# ---------------------------------------------------------------------------
# Merge enhanced groups into a model's existing settings
# ---------------------------------------------------------------------------

def merge_enhanced(existing_settings: list, scan: dict) -> list:
    """Replace existing settings that match by label or detected_as; add the rest."""
    new_groups = [g for g in scan.get("enhanced_groups", [])
                  if g.get("options") or g.get("type") in
                  ("slider", "toggle", "combobox", "number_input")]
    new_labels   = {g["label"].lower() for g in new_groups if g.get("label")}
    new_detected = {g["detected_as"] for g in new_groups if g.get("detected_as")}

    # Keep existing settings not being overwritten by the fresh scan
    base = [s for s in existing_settings
            if s.get("label", "").lower() not in new_labels
            and s.get("detected_as") not in new_detected]

    base.extend(new_groups)
    return base


# ---------------------------------------------------------------------------
# Browser helpers
# ---------------------------------------------------------------------------

async def open_browser(p):
    creds = load_creds()
    # Brand the browser Chromium with the OTOY icon before launch (the trainer
    # opens its own browser during --resume). Local import + guarded so a branding
    # hiccup never blocks training. No-op when already current.
    try:
        import otoy_automation as _auto
        _auto._ensure_browser_icon_branded(p.chromium.executable_path)
    except Exception:
        pass
    ctx = await p.chromium.launch_persistent_context(
        user_data_dir=PROFILE_DIR,
        headless=False,
        slow_mo=0,
        no_viewport=True,
        args=_bsess.launch_args(),
        http_credentials=creds,
    )
    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
    # A broken in-page program must be LOUD even when its caller swallows the error — see
    # oa_timing.install_wait_tracer. The engine's page has had this since the timing work; the
    # scanner's did not, which is one of the two reasons a blank deep scan went unnoticed.
    _timing.install_wait_tracer(page)
    for pg in list(ctx.pages):
        if pg != page:
            try:
                await pg.close()
            except Exception:
                pass
    # Snap the window to the left half (0,0) — matches the other scan browsers and
    # lets the tray watcher locate it — then mirror the desktop shell's "Minimize
    # to Tray" onto it, so the trainer's browser hides with the dashboard mid-scan
    # (previously it ignored the button). See tray_watch.
    try:
        _cdp = await ctx.new_cdp_session(page)
        _wid = (await _cdp.send("Browser.getWindowForTarget"))["windowId"]
        _sc = await page.evaluate("() => ({aw: screen.availWidth, ah: screen.availHeight})")
        await _cdp.send("Browser.setWindowBounds", {"windowId": _wid, "bounds": {
            "left": 0, "top": 0, "width": int(_sc["aw"]) // 2, "height": int(_sc["ah"]),
            "windowState": "normal"}})
    except Exception:
        pass
    try:
        import asyncio as _asyncio
        _asyncio.create_task(tray_watch.watch(page, "trainer"))
    except Exception:
        pass
    return ctx, page


async def navigate_to(page, url):
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass
    # Wait for the model picker to be ready — exits as soon as it appears
    await wait_for_picker_btn(page)


async def wait_for_picker_btn(page, max_wait_ms=8000) -> bool:
    """Wait until the 'Selected model' button is visible."""
    try:
        await page.wait_for_selector(
            'button[aria-label*="Selected model"]', state="visible", timeout=max_wait_ms
        )
        return True
    except Exception:
        return False


from oa_navigation import select_model_for_a_scan as select_model


async def deep_scan(page) -> dict:
    """Run the deep-scan JS and return the result dict."""
    try:
        await page.wait_for_timeout(1000)  # Let React re-render after model selection
        # Already spliced where it is defined — wrapping it again here is what let the OTHER
        # caller believe the constant was safe to use bare. Exactly once, at the definition.
        return await page.evaluate(DEEP_SCAN_JS)
    except Exception as e:
        print(f"    deep_scan error: {e}")
        return {}


async def capture_help_tooltips(page):
    """Open every ⓘ 'Show help' popover on the page and record its guidance
    text, tied to the field it describes. Confirmed live: each field's help is
    a click-to-open Radix dialog (button[aria-label="Show help"],
    aria-haspopup="dialog"), e.g. clicking the Prompt field's icon yields
    "The prompt to generate an image from." This is the richest per-field
    "how to use it" source on the page — captured for EVERY field so the
    filler/constraint-learner can consult real guidance instead of guessing.

    Uses real mouse clicks (this React app swallows synthetic .click()) and
    closes each popover with Escape before the next. Best-effort per button —
    one failure never aborts the rest.
    """
    tips = []
    # COUNT the help buttons first, then handle each BY INDEX — scrolling it into
    # view and RE-READING its coordinates right before the click. The old version
    # snapshotted every button's coordinates up front and clicked them blind; any
    # help icon BELOW THE FOLD (e.g. "Addons" at the bottom of a long form) had an
    # off-screen y, so the coordinate click hit nothing, the popover never opened,
    # and that field's tooltip was silently dropped — which is why long forms only
    # captured the first few above-the-fold tooltips. Same fix as click_create's
    # scroll-into-view guard.
    try:
        count = await page.evaluate("""() =>
            Array.from(document.querySelectorAll('button[aria-label="Show help"]'))
                .filter(b => !b.closest('nav,header')).length
        """)
    except Exception:
        count = 0

    # POLLED, NOT SLEPT (B41, 2026-09-10). Three fixed waits per help button - 200 ms for the
    # scroll to settle, 250 ms for the popover to open, 120 ms for it to close - were 570 ms per
    # button whether or not the thing waited for had already happened; over the catalogue's
    # 9,374 tooltips that is 1.48 hours of standing still per full re-scan. Same ceilings, same
    # safety: each wait ends the moment its own question answers yes.
    _on_screen_js = """(i) => {
        const btns = Array.from(document.querySelectorAll('button[aria-label="Show help"]'))
            .filter(b => !b.closest('nav,header'));
        const b = btns[i]; if (!b) return true;
        const r = b.getBoundingClientRect();
        return r.top >= 0 && r.bottom <= window.innerHeight;
    }"""
    _popover_open_js = with_slot_stop("""() =>
        Array.from(document.querySelectorAll('[role="dialog"], [role="tooltip"]'))
            .some(el => VISIBLE(el) && (el.textContent || '').trim().length > 2)""")
    _popover_gone_js = with_slot_stop("""() =>
        !Array.from(document.querySelectorAll('[role="dialog"], [role="tooltip"]'))
            .some(el => VISIBLE(el) && (el.textContent || '').trim().length > 2)""")
    seen_labels = set()
    for i in range(count or 0):
        try:
            # Scroll button i into view, then return its FRESH on-screen coords.
            info = await page.evaluate("""(i) => {
                const btns = Array.from(document.querySelectorAll('button[aria-label="Show help"]'))
                    .filter(b => !b.closest('nav,header'));
                const b = btns[i];
                if (!b) return null;
                b.scrollIntoView({block: 'center', inline: 'center'});
                let label = '';
                const scope = b.parentElement || b;
                const h = scope.querySelector('h3, .generation-field-label, label');
                if (h) label = (h.textContent || '').trim().slice(0, 60);
                const r = b.getBoundingClientRect();
                return { label, x: Math.round(r.left + r.width / 2),
                         y: Math.round(r.top + r.height / 2), vh: window.innerHeight };
            }""", i)
            if not info:
                continue
            # scrollIntoView may smooth-scroll — settle, then re-read once if the
            # button is still off-screen (so we never click a stale off-screen y).
            await _settle_until(page, lambda _i=i: page.evaluate(_on_screen_js, _i), 200, step_ms=40)
            if info["y"] < 0 or info["y"] > (info.get("vh") or 100000):
                info = await page.evaluate("""(i) => {
                    const btns = Array.from(document.querySelectorAll('button[aria-label="Show help"]'))
                        .filter(b => !b.closest('nav,header'));
                    const b = btns[i]; if (!b) return null;
                    const r = b.getBoundingClientRect();
                    let label=''; const scope=b.parentElement||b;
                    const h=scope.querySelector('h3, .generation-field-label, label');
                    if (h) label=(h.textContent||'').trim().slice(0,60);
                    return { label, x: Math.round(r.left+r.width/2), y: Math.round(r.top+r.height/2), vh: window.innerHeight };
                }""", i)
                if not info:
                    continue
            await page.mouse.click(info["x"], info["y"])
            await _settle_until(page, lambda: page.evaluate(_popover_open_js), 250, step_ms=40)
            text = await page.evaluate(with_slot_stop("""() => {
                const els = Array.from(document.querySelectorAll('[role="dialog"], [role="tooltip"]'))
                    .filter(el => VISIBLE(el) && (el.textContent || '').trim().length > 2);
                if (!els.length) return '';
                // the most-recently-opened / innermost is last in document order
                return (els[els.length - 1].textContent || '').trim().slice(0, 400);
            }"""))
            label = info.get("label", "")
            if text:
                key = (label, text)
                if key not in seen_labels:
                    seen_labels.add(key)
                    tips.append({"label": label, "help": text})
            # close the popover before the next one
            await page.keyboard.press("Escape")
            await _settle_until(page, lambda: page.evaluate(_popover_gone_js), 120, step_ms=40)
        except Exception:
            try:
                await page.keyboard.press("Escape")
            except Exception:
                pass
    return tips


# ---------------------------------------------------------------------------
# Main training loop
# ---------------------------------------------------------------------------

async def train(args):
    if "--help" in args or "-h" in args:
        # ASKED, NOT STARTED. Until 2026-09-10 there was no help branch: `--help` was just an
        # unknown word and the trainer opened a browser and began scanning (D9).
        print(__doc__ or "auto_trainer.py [--generic-only] [--type T2I] [--limit N] [--resume]")
        return
    generic_only = "--generic-only" in args
    limit_arg = next((args[i + 1] for i, a in enumerate(args) if a == "--limit"), None)
    type_arg = next((args[i + 1] for i, a in enumerate(args) if a == "--type"), None)
    resume = "--resume" in args
    limit = int(limit_arg) if limit_arg else None

    data = load_discovered()
    models = data["models"]

    # Filter candidates — default is ALL models so every profile gets a deep scan
    candidates = []
    for m in models:
        if generic_only and m.get("profile", "generic") != "generic":
            continue
        if type_arg and m.get("type", "").upper() != type_arg.upper():
            continue
        if resume and m.get("auto_trained"):
            continue
        candidates.append(m)

    if not candidates:
        print("No models to train — all already have specialised profiles.")
        return

    print(f"\n{'='*55}")
    print("  OTOY Automation Auto-Trainer")
    print(f"{'='*55}")
    print(f"  Scanning: {'generic only' if generic_only else 'ALL models'}")
    print(f"  Models to scan: {len(candidates)}")
    if limit:
        print(f"  Limit: {limit}")
    if type_arg:
        print(f"  Type filter: {type_arg}")
    print()

    # Group by url_path — all models of the same type share the same page URL
    # e.g. every T2I model lives on /text-to-image
    url_groups: dict[str, list] = {}
    for m in candidates:
        url_groups.setdefault(m["url_path"], []).append(m)

    from playwright.async_api import async_playwright

    scanned = 0
    improved = 0

    async with async_playwright() as p:
        ctx, page = await open_browser(p)

        try:
            # Navigate to the site first
            await navigate_to(page, BASE_URL)

            for base_url, group in url_groups.items():
                if limit and scanned >= limit:
                    break

                page_url = BASE_URL + base_url
                print(f"\n-- {base_url} ({len(group)} models) --")
                await navigate_to(page, page_url)

                for m in group:
                    if limit and scanned >= limit:
                        break

                    name = m["name"]
                    print(f"  Scanning: {name}  ", end="", flush=True)

                    # Prefer the real site name (platform_name) when present —
                    # it's the clean, unsuffixed name the dropdown actually
                    # shows for disambiguated duplicate-name variants.
                    ok = await select_model(page, m.get("platform_name") or name)
                    if not ok:
                        print("✗ (could not select)")
                        scanned += 1
                        continue

                    scan = await deep_scan(page)
                    if not scan:
                        print("✗ (scan failed)")
                        scanned += 1
                        continue

                    # Merge enhanced groups into existing settings
                    old_settings = m.get("settings", [])
                    new_settings = merge_enhanced(old_settings, scan)

                    groups_found = scan.get("enhanced_groups", [])
                    if groups_found:
                        m["settings"] = new_settings
                        improved += 1
                        net = len(new_settings) - len(old_settings)
                        sign = "+" if net >= 0 else ""
                        tags = [f"{g.get('type','btn')}:{g.get('detected_as') or g.get('label','?')}"
                                for g in groups_found]
                        print(f"✓  {sign}{net} net, {len(groups_found)} found: " + ", ".join(tags))
                    else:
                        print("✓  (no settings found)")

                    # Store basic capability flags
                    m["has_prompt"] = scan.get("has_prompt", False)
                    m["has_sample_button"] = scan.get("has_sample_button", False)
                    # FROM THE SLOTS discovery recorded, when it recorded any — this scan's
                    # own button test reads every picker as an image input, which is how
                    # 315 dev rows came to carry the wrong flags (2026-10-02; see
                    # input_flags_from_slots). The scan's flags stand only for a form
                    # with no recorded slots.
                    m.update(input_flags_from_slots(m.get("file_inputs"))
                             if m.get("file_inputs")
                             else {k: scan.get(k, False) for k in
                                   ("has_image_input", "has_video_input", "has_audio_input")})
                    # NEW: every text field (main prompt + any secondary
                    # required text fields like ElevenLabs' DialogueBlock TEXT)
                    # and an exhaustive list of every "Required" marker on the
                    # page. Stored as dedicated keys (not merged into settings)
                    # so the form-filler can populate EVERY required field, and
                    # so we can see at a glance which models have hidden
                    # required inputs that were silently breaking generation.
                    m["text_fields"] = scan.get("text_fields", [])
                    m["required_fields"] = scan.get("required_fields", [])
                    m["required_text_field_count"] = sum(
                        1 for t in scan.get("text_fields", [])
                        if t.get("required") and not t.get("is_main_prompt"))
                    # Blind-spot audit: any control the scan couldn't categorize.
                    m["unrecognized_controls"] = scan.get("unrecognized_controls", [])
                    # Per-field help text — open every ⓘ popover and record its
                    # guidance, tied to the field. The richest "how to use it"
                    # source on the page (see capture_help_tooltips docstring).
                    m["help_tooltips"] = await capture_help_tooltips(page)
                    m["auto_trained"] = True

                    scanned += 1

                    # Save after every model so Ctrl+C loses at most one scan
                    save_discovered(data)

        except KeyboardInterrupt:
            print("\n\nInterrupted — progress saved.")
        finally:
            try:
                await ctx.close()
            except Exception:
                pass

    # Re-run the classifier so new setting patterns can promote models from generic
    print(f"\n{'='*55}")
    print(f"  Scanned: {scanned}  |  Settings improved: {improved}")
    print(f"{'='*55}")
    print("\nRe-running profile classifier on all models...")
    reclassify_all(DISCOVERED_FILE)
    print("\nDone. Restart the automation server to pick up the changes.")


if __name__ == "__main__":
    asyncio.run(train(sys.argv[1:]))
