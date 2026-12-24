"""Filling the form from what we already know about the model.

Two jobs that both consult the model's own published description of itself rather than
guessing from the page: pulling every number into the range the site says it accepts, and
filling the fields the schema marks required so Create is not left disabled.

WHY BEFORE CREATE, NOT AFTER A REJECTION. Both of these could be reactive — submit, read the
complaint, fix it, resubmit. That costs an attempt and sometimes a generation. The limits are
knowable in advance, so they are applied in advance, and the reactive healing is left for the
things only the site can tell us.
"""
import re

from oa_slot_boundary import with_slot_stop
from oa_text_fields import _smart_text_value, _sole_numeric_label  # noqa: F401  (E7: they live with the text machinery now; rules code still consults them)
from oa_current_model import RUN, note_heal_gap, FIELD_WRITER, FORM_AT_SUBMIT
from oa_field_pairs import the_values_worth_offering
from oa_model_knowledge import (
    _declares_an_array,
    the_names_a_field_offers,
    the_enum_a_field_publishes,
    the_label_the_site_shows_for,
    _word_limits_for_model,
    _constraints_for_model,
    _learned_prerequisites,
    parse_prerequisite_from_error,
    remember_prerequisite,
    _load_model_schemas,
    _text_limits_for_model,
    _text_minimums_for_model,
    schema_for,
)
from oa_platform_picks import a_hosted_url_that_works
from oa_upload import (_REQUIRED_MARKER_JS, _schema_file_media_type)
from oa_widgets import _ensure_enum_field, _set_enum_field, rand_prompt





# ---------------------------------------------------------------------------------------------
# APPLYING THE LEARNED LIMITS TO A FORM — a JavaScript program, not Python.
#
# Clamping every number, slider and text length to what this model has been observed to accept
# has to happen in ONE pass over the form: the fields interact (a slider redraws its own
# maximum when a neighbour changes), so a round trip per field reads values that are already
# stale by the time they are written back.
# ---------------------------------------------------------------------------------------------
_APPLY_CONSTRAINTS_JS = """(constraints) => {
            VIS_DECL
            // TIGHT label: the input's OWN accessible name only — its aria-label/
            // name/placeholder, its associated <label for=id>, and the SINGLE
            // nearest short label in its immediate wrapper. Deliberately NOT a
            // multi-ancestor sweep of all nearby text: that was pulling a sibling
            // section's "Video Files" header onto a seed input and clamping it.
            const labelText = (el) => {
                let txt = ((el.getAttribute('aria-label') || '') + ' ' +
                           (el.getAttribute('name') || '') + ' ' +
                           (el.getAttribute('id') || '') + ' ' +
                           (el.getAttribute('placeholder') || '')).toLowerCase();
                if (el.id) {
                    const lab = document.querySelector('label[for="' + el.id + '"]');
                    if (lab && lab.textContent) txt += ' ' + lab.textContent.toLowerCase();
                }
                // wrapping <label> ancestor (input nested inside its label)
                const wrap = el.closest('label');
                if (wrap && wrap.textContent) txt += ' ' + wrap.textContent.toLowerCase();
                // one immediate-parent short leaf label, nothing further out
                const p = el.parentElement;
                if (p) {
                    const cand = Array.from(p.querySelectorAll(':scope > label, :scope > span, :scope > h3, :scope > h4'))
                        .filter(e => e.children.length === 0 && e.textContent &&
                                     e.textContent.trim().length <= 40);
                    for (const c of cand) txt += ' ' + c.textContent.toLowerCase();
                }
                // AND THE LABEL THAT COMES BEFORE IT, always.
                //
                // A Radix slider's accessible name is "Slider thumb 1" — the widget's, not
                // the field's — so a learned limit could never find one. Bria - Fibo (Edit)
                // is what that costs: the site says "The guidance scale must be 5 or less",
                // the run records {'max': 5.0} against 'guidance scale' on attempt one, and
                // attempt two re-randomises the same control because the clamp cannot tell
                // which control that is. Three attempts, twice over, with the limit written
                // down the whole time.
                //
                // The wide ancestor walk stays banned — its own comment above says why, and
                // it once let one constraint clamp three keyframes to a single number.
                // Reading order is not a wide walk and is the cure for that bug too: each
                // control gets the nearest label ABOVE it, so three keyframes get three
                // labels rather than sharing one found somewhere overhead. It is APPENDED
                // rather than substituted, because a control that does have a real name of
                // its own should keep matching by it.
                const labs = Array.from(document.querySelectorAll(
                    '.generation-field-label,h1,h2,h3,h4,label')).filter(vis);
                let mine = '';
                for (const L of labs) {
                    if (!(L.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
                    if (L.contains(el)) continue;
                    const t = (L.textContent || '').trim();
                    if (t && t.length < 60) mine = t;
                }
                if (mine) txt += ' ' + mine.toLowerCase();
                return txt;
            };
            const setVal = (el, val, proto) => {
                const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                setter.call(el, String(val));
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
            };
            const entries = Object.entries(constraints); // [label, {min,max}]
            const out = [];
            // Values already handed to fields sharing one constraint, so an INDEX field is
            // never given a number a sibling already has — see the needsUnique block below.
            const usedByLabel = {};
            const targets = [
                ...Array.from(document.querySelectorAll('input[type="number"]'))
                    .map(el => ({el, proto: window.HTMLInputElement.prototype, kind: 'number'})),
                ...Array.from(document.querySelectorAll('input[type="range"]'))
                    .map(el => ({el, proto: window.HTMLInputElement.prototype, kind: 'range'})),
            ].filter(t => vis(t.el));
            for (const {el, proto} of targets) {
                const ctx = labelText(el);
                // NEVER clamp a seed field — a random seed (e.g. 790944876) is a
                // valid huge integer, not something to pull into a small range.
                if (/\\bseed\\b/.test(ctx)) continue;
                // match the most specific (longest) constraint label contained in
                // ctx; require a label of real substance (≥4 chars) so a stray
                // "min"/"max"/"of" fragment can't match, and require the label to
                // be a whole-word run in ctx, not an accidental substring.
                // FIX (2026-07-14 audit): this actually used a bare
                // `ctx.includes(lbl)` despite the comment promising word-
                // boundary matching, so a constraint labeled "size"/"steps"
                // could clamp an unrelated "sample size"/"guidance steps"
                // field into the wrong range. Enforce the promised boundary.
                const wordMatch = (lbl) => {
                    const esc = lbl.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&');
                    return new RegExp('(?:^|\\\\W)' + esc + '(?:\\\\W|$)').test(ctx);
                };
                let best = null;
                for (const [lbl, c] of entries) {
                    if (lbl && lbl.length >= 4 && wordMatch(lbl) &&
                        (!best || lbl.length > best[0].length)) {
                        best = [lbl, c];
                    }
                }
                if (!best) continue;
                const c = best[1];
                const cur = parseFloat(el.value);
                let target = isNaN(cur) ? null : cur;
                if (target === null) {
                    // empty → pick a safe mid/boundary value inside the range
                    if (c.min != null && c.max != null) target = c.min + (c.max - c.min) / 2;
                    else if (c.max != null) target = c.max;
                    else target = c.min;
                }
                let clamped = target;
                if (c.min != null && clamped < c.min) clamped = c.min;
                if (c.max != null && clamped > c.max) clamped = c.max;
                // integer-ise unless a fractional bound implies decimals allowed
                const fractional = (c.min != null && !Number.isInteger(c.min)) ||
                                   (c.max != null && !Number.isInteger(c.max));
                if (!fractional) clamped = Math.round(clamped);

                // AN INDEX MUST STAY UNIQUE, and clamping is what destroyed that.
                //
                // REPORTED LIVE: "FLUX 3 (Keyframes) [Draft] — Each keyframe must have a
                // unique frame index. Please ensure each frame_index value is different, as
                // frame_index 10 is currently used multiple times." The fill was right; three
                // keyframes got 18, 14 and 62. Then the SAME constraint matched all three
                // fields and pulled every one of them to the shared ceiling:
                //
                //   constraint clamp 'keyframes': 18 -> 10
                //   constraint clamp 'keyframes': 14 -> 10
                //   constraint clamp 'keyframes': 62 -> 10
                //
                // Three distinct values in, one value out, three times. The collision was
                // manufactured here.
                //
                // ONLY for fields that ARE an index — position in a sequence — because that
                // is the only case where sharing a value is wrong. Two "Width" fields clamped
                // to the same 1024 is correct and must keep working, so this deliberately
                // does not de-duplicate on the constraint label alone.
                const needsUnique = /\\b(frame[\\s_-]?index|keyframe|\\bindex\\b|\\border\\b|position)\\b/
                                        .test(ctx) || /index/i.test(best[0]);
                if (needsUnique) {
                    const key = best[0];
                    if (!usedByLabel[key]) usedByLabel[key] = new Set();
                    const taken = usedByLabel[key];
                    if (taken.has(clamped)) {
                        const lo = (c.min != null) ? c.min : 0;
                        const hi = (c.max != null) ? c.max : clamped + 256;
                        let v = null;
                        // Step DOWN from the ceiling first — every value below it is inside
                        // the range by definition — then up if the bottom runs out.
                        for (let d = clamped - 1; d >= lo; d--) { if (!taken.has(d)) { v = d; break; } }
                        if (v === null) {
                            for (let u = clamped + 1; u <= hi; u++) { if (!taken.has(u)) { v = u; break; } }
                        }
                        // Genuinely no distinct value left in range: leave it. The site's
                        // complaint is then real and worth seeing rather than papering over.
                        if (v !== null) clamped = v;
                    }
                    taken.add(clamped);
                }
                if (clamped !== cur) {
                    setVal(el, clamped, proto);
                    out.push({label: best[0], from: isNaN(cur) ? null : cur, to: clamped});
                }
            }
            return out;
        }"""




async def _apply_constraints_before_create(page, model_name: str, platform_name: str = None):
    """PROACTIVE clamp: for every visible number input and slider whose label
    matches a known limit for this model, pull its current value into range.
    No-op when the model has no known constraints. DOM-driven and idempotent —
    safe to call before every Create. platform_name lets the schema-derived
    numeric bounds (keyed by the API name) apply to [TYPE]-suffixed models too."""
    constraints = _constraints_for_model(model_name, platform_name)
    if not constraints:
        return
    try:
        adjusted = await page.evaluate(with_slot_stop(_APPLY_CONSTRAINTS_JS), constraints)
        if adjusted:
            for a in adjusted:
                print(f"  constraint clamp [{model_name}] {a['label']!r}: {a['from']} → {a['to']}")
    except Exception as _e:
        print(f"  constraint apply: skipped ({_e})")


_WHAT_THE_FORM_HOLDS_JS = r"""() => {
    VIS_DECL
    // THE CONTROL'S OWN HEADING, not the panel's. Same climb-and-keep-the-shortest rule the
    // slot scan uses: the nearest ancestor whose whole text is short enough to be one field.
    const heading = el => {
        let p = el.parentElement, best = '';
        for (let d = 0; d < 6 && p; d++) {
            const t = (p.innerText || '').replace(/\s+/g, ' ').trim();
            if (t && t.length < 90) best = t;
            p = p.parentElement;
        }
        return best;
    };
    const out = [];
    for (const el of document.querySelectorAll(
            'select,[role=combobox],[aria-haspopup=listbox],textarea,input,[role=switch]')) {
        if (!vis(el)) continue;
        const tag = el.tagName.toLowerCase();
        let kind = tag, value = '';
        if (tag === 'select') {
            value = (el.options[el.selectedIndex] || {}).text || el.value || '';
        } else if (el.getAttribute('role') === 'switch' || el.type === 'checkbox') {
            kind = 'switch';
            value = (el.getAttribute('aria-checked') === 'true' || el.checked === true)
                ? 'on' : 'off';
        } else if (tag === 'input' && el.type === 'file') {
            kind = 'file';
            value = el.files && el.files.length ? el.files[0].name : '';
        } else if (el.getAttribute('role') === 'combobox'
                   || el.getAttribute('aria-haspopup') === 'listbox') {
            kind = 'chooser';
            value = (el.innerText || '').replace(/\s+/g, ' ').trim();
        } else {
            value = String(el.value || '');
        }
        const head = heading(el);
        // The page's own furniture — search boxes, the account menu, the history filters —
        // is not part of what is being submitted and only makes the record harder to read.
        if (/all generations|all statuses|newest first|signed in as|search/i.test(head)) continue;
        out.push({field: head.slice(0, 46), kind: kind,
                  value: String(value).replace(/\s+/g, ' ').trim().slice(0, 46)});
    }
    return out;
}"""


async def what_the_form_is_about_to_send(page):
    """Every control on the form and the value it holds, read at the moment of submission.

    WHY THIS EXISTS. "The site refused a value we set" is the hardest failure this project
    has, because the run log records what the app DECIDED and the site reports what it
    RECEIVED, and nothing anywhere records what the form actually held in between. Hi3D cost
    three runs to that gap: the log said `enum [Resolution]: choosing from ['1536pro']` and the
    site answered "Input should be '512', '1024', '1536', '1536pro'…" — a list containing the
    value we believed we had set. Every reading of that was a guess, and the first two were
    wrong (it was read as a site bug twice).

    CAPTURED ALWAYS, PRINTED ONLY ON A FAILURE. It is one page evaluation with no waiting, so
    a success pays almost nothing for it and says nothing about it; a failure gets the one
    piece of evidence that was missing. Never raises — a diagnostic that can break a run is
    worse than no diagnostic.
    """
    try:
        return await page.evaluate(with_slot_stop(_WHAT_THE_FORM_HOLDS_JS))
    except Exception:
        return []


def the_form_as_text(held):
    """The census as lines for a log, or '' when there is nothing to say."""
    rows = [r for r in (held or []) if isinstance(r, dict) and (r.get("field") or r.get("value"))]
    if not rows:
        return ""
    lines = ["  what the form actually held when Create was pressed:"]
    for r in rows[:24]:
        _who = FIELD_WRITER.get(r.get("field") or "")
        lines.append(f"      {r.get('kind', '?'):>8}  {r.get('field', '')!r} = "
                     f"{r.get('value', '') or '(empty)'!r}"
                     + (f"   ← set by {_who}" if _who else ""))
    if len(rows) > 24:
        lines.append(f"      …and {len(rows) - 24} more")
    return "\n".join(lines)


def _the_shape_this_field_refers_to(spec):
    """The name of the definition this field points at, or None when it describes itself.

    A schema may say a field is a `LoRAInput` or an `ImageSize` instead of describing it, and
    the definitions those names point into are not in what /api/models returns — checked
    across the whole catalogue: 363 of 1168 models make such a reference and NONE of them
    carries the definitions. So for those fields the app is told a name and nothing else.

    Nested one level too, because an array says it in its `items`: `loras` is a list OF
    LoRAInput, and the reference sits inside rather than on the field."""
    if not isinstance(spec, dict):
        return None
    if isinstance(spec.get("$ref"), str):
        return spec["$ref"].rsplit("/", 1)[-1]
    for inner in (spec.get("items"), *(spec.get("anyOf") or []), *(spec.get("oneOf") or [])):
        if isinstance(inner, dict) and isinstance(inner.get("$ref"), str):
            return inner["$ref"].rsplit("/", 1)[-1]
    return None


async def _describe_unfilled_required(page, platform_name):
    """Best-effort: using the model's API schema `required` list, report which
    required inputs still look EMPTY on the page. Lets a stuck form (Create
    stayed disabled) fail with a REAL reason — e.g. "required not filled: Video
    File" — instead of a vague "couldn't click Create". Conservative on purpose:
    a field is only named when its control is found AND clearly empty, so we
    never invent a missing field (uncertain ones are omitted). Returns a
    comma-joined string of field titles, or '' if nothing is confidently empty."""
    # THE SAME RECORD A SUBMITTED FORM GETS. The census is captured when Create is pressed,
    # so a model that never gets that far — which is the case you most want it for — had none
    # at all: Minimax H3 (Reference : LoRA) failed three runs on "required field(s) not
    # filled: Loras" with no way to see what its boxes actually held.
    #
    # Here rather than at the call site, because this function is only ever reached when the
    # form is stuck, and putting it there cost otoy_automation two module-level imports and
    # three lines it has no budget for.
    try:
        _held = await what_the_form_is_about_to_send(page)
        FORM_AT_SUBMIT[platform_name] = _held
        # PRINTED HERE, not left for the watcher. A model whose Create never became clickable
        # never reaches the queue, so the watcher's failure path — where the census is printed
        # for everything else — is never walked for it. Recording it and not showing it is the
        # same gap in a different place.
        _text = the_form_as_text(_held)
        if _text:
            print(_text)
    except Exception:
        pass
    try:
        schemas = await _load_model_schemas(page)
        schema = (schemas or {}).get(platform_name) or {}
        required = schema.get("required") or []
        props = schema.get("properties") or {}
        if not required:
            return ""
        fields = []
        # A REQUIRED FIELD WHOSE SHAPE THE SITE NEVER PUBLISHES gets named on its own, because
        # the sweep below can only report a control it can FIND and these are not controls at
        # all — they are nested objects and lists of objects (a LoRA's path and weight name,
        # a structured instruction, a segment's start and end). 363 of 1168 models have at
        # least one, because the schema says {"$ref": "#/components/schemas/LoRAInput"} and
        # the definitions section that reference points into is not in what the API returns.
        #
        # Nothing here can invent the shape. What it can do is stop the failure reading
        # "Could not click Create (a required field is likely missing or invalid)" with no
        # name attached — which is how four models failed with nothing to act on.
        unpublished = []
        for key in required:
            spec = props.get(key) if isinstance(props.get(key), dict) else {}
            if _the_shape_this_field_refers_to(spec):
                unpublished.append(spec.get("title") or key.replace("_", " ").title())
                continue
            fields.append({
                "key": key,
                "title": spec.get("title") or key.replace("_", " ").title(),
                "isFile": _schema_file_media_type(key, spec) is not None,
            })
        empty = await page.evaluate(with_slot_stop("""(fields) => {
            VIS_DECL
            const norm = s => (s || '').trim().toLowerCase();
            const out = [];
            for (const f of fields) {
                const lbl = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,label,span,p,div'))
                    .find(el => vis(el) && el.children.length === 0 &&
                        (norm(el.textContent) === norm(f.title) ||
                         norm(el.textContent) === norm(f.key.replace(/_/g, ' '))));
                if (!lbl) continue;                       // can't locate → don't guess
                // Stop the climb early if we cross into a container shared by
                // 2+ file inputs — past that point box.querySelector below
                // could grab a SIBLING slot's input instead of this field's
                // own, misreporting which required field is actually empty.
                let box = lbl.parentElement;
                for (let i = 0; i < 4 && box && box.parentElement; i++) {
                    if (f.isFile && SLOT_STOP(box)) break;
                    box = box.parentElement;
                }
                if (!box) continue;
                if (f.isFile) {
                    const fileIn = box.querySelector('input[type=file]');
                    const hasFile = fileIn && fileIn.files && fileIn.files.length > 0;
                    const hasThumb = box.querySelector('img, video');   // attached preview
                    if (!hasFile && !hasThumb) out.push(f.title);
                } else {
                    const ta = box.querySelector('textarea, input[type=text], input:not([type])');
                    const sel = box.querySelector('[aria-checked=true],[aria-selected=true],[data-state=active]');
                    if (ta && !(ta.value || '').trim() && !sel) out.push(f.title);
                }
            }
            return out;
        }"""), fields)
        named = list(dict.fromkeys(empty or []))
        # Said plainly and separately, so it reads as "we could not know" rather than as
        # "we forgot" — the two want completely different responses.
        for t in unpublished:
            named.append(f"{t} (its shape is not in anything the site publishes — the schema "
                         f"points at a definition the API does not return)")
        return ", ".join(named)
    except Exception:
        return ""


async def _describe_empty_required_on_page(page):
    """What the SCHEMA could not tell us: ask the form itself which controls it has
    marked Required and are still empty.

    _describe_unfilled_required above works from the model's API schema, matching each
    required key to a label with that exact wording. That is the better answer when it
    works, and on a flat form it usually does. It cannot describe a form whose fields
    are NESTED — FFMpeg API (Compose) is Tracks[] each holding Keyframes[], so its
    schema's required list names 'tracks', the page has no label saying "Tracks", and
    the diagnostic comes back with nothing at all.

    That is how a run ends up reporting "every required field is filled" in the same
    breath as "a required field is empty, so waiting longer cannot help" — two
    sentences from the same failure that flatly contradict each other. The second one
    was right, and neither said which field.

    So this asks the page instead, with no schema involved: every container the SITE
    has marked "Required", using the one shared marker rule rather than a fourth copy
    of it, and reports the ones whose control is empty along with the nearest heading
    above them.

    Conservative in the same way as its neighbour: a control is only named when it is
    visible, in a container marked Required, and clearly empty. Returns a comma-joined
    string, or '' when it cannot say — never a guess. Never raises: this runs on the
    failure path, and a diagnostic that can fail the model it is explaining is worse
    than no diagnostic."""
    try:
        empty = await page.evaluate(with_slot_stop(r"""() => {
            %s
            VIS_DECL
            const seen = new Set(), out = [];
            // The nearest heading ABOVE the control, which is how this site labels its
            // fields — see the note in oa_widgets: a switch here has no accessible name
            // and no label-for, so anything asking for one matches nothing at all.
            const labelFor = (el) => {
                let c = el;
                for (let i = 0; i < 6 && c; i++) {
                    let p = c.previousElementSibling;
                    while (p) {
                        const t = (p.textContent || '').replace(/\s+/g, ' ').trim();
                        if (t && t.length <= 44 && vis(p)) return t.replace(/\s*\*$/, '');
                        p = p.previousElementSibling;
                    }
                    c = c.parentElement;
                }
                return '';
            };
            const controls = Array.from(document.querySelectorAll(
                'textarea, input[type=text], input[type=url], input[type=number], '
                + 'input:not([type]), input[type=file]'));
            for (const el of controls) {
                if (el.type !== 'file' && !vis(el)) continue;
                // A file input is deliberately invisible on this site — the Browse button
                // in front of it is what a person sees — so visibility is asked of its
                // container instead, or every single one would be skipped.
                let box = el.type === 'file' ? el.parentElement : el;
                if (el.type === 'file' && !(box && vis(box))) continue;
                // Climb to the container the Required marker sits in, stopping the moment
                // one holds more than one Browse button: past that point the marker could
                // belong to a SIBLING slot, which is the long-running mis-read that used
                // to make Create unclickable.
                let c = el.parentElement, req = null;
                for (let i = 0; i < 8 && c; i++) {
                    if (browseCountIn(c) > 1) break;
                    if (hasRequiredIn(c)) { req = c; break; }
                    c = c.parentElement;
                }
                if (!req) continue;
                const filled = el.type === 'file'
                    ? ((el.files && el.files.length > 0) || !!req.querySelector('img, video'))
                    : !!(el.value || '').trim();
                if (filled) continue;
                const name = labelFor(el) || (el.placeholder || '').trim();
                const key = name || ('#' + out.length);
                if (seen.has(key)) continue;
                seen.add(key);
                out.push(name || 'an unnamed required field');
            }
            return out.slice(0, 6);
        }""" % _REQUIRED_MARKER_JS))
        return ", ".join(dict.fromkeys(empty or []))
    except Exception:
        return ""


def _schema_required_value(key, spec):
    """The value to put in a REQUIRED, non-file, non-enum schema field.

    Extracted from _fill_required_from_schema_defaults so it can be swept over the
    whole catalog in tests — this is the logic that decides whether a required box
    ends up filled or empty, and an empty required box is exactly what produces the
    opaque "Could not click Create button (a required field is likely missing or
    invalid)" failure.

    Never returns None for a required field. The earlier version deliberately gave
    up on free strings ("Prose boxes are handled by the purpose-based randomizer;
    don't guess here") and that hole is how two different models failed the same
    way in one run: "Bria - Fibo (Edit : Replace Object by Text)" (required
    `instruction`) and "Trellis v2 (Retexture)" (required `mesh_url`). Deferring to
    another pass is not a guarantee; this is the last line, so it always answers.

    Preference order, strongest first:
      1. the schema's own `default`  — the author's known-good value
      2. the schema's first `example` — also the author's, and the only sane source
         for `*_url` fields (Trellis ships the exact GLB link it wants) as well as
         for prose fields (Bria - Fibo ships a full instruction sentence)
      3. a type-appropriate synthetic value (mid-range number, True, …)
      4. classification from the field's own title + description, then a plain
         sentence — never nothing
    """
    spec = spec if isinstance(spec, dict) else {}
    t = spec.get("type")
    title = spec.get("title") or key.replace("_", " ").title()
    desc = spec.get("description") or ""
    examples = spec.get("examples") if isinstance(spec.get("examples"), list) else []

    if spec.get("default") not in (None, ""):
        return spec.get("default")
    if examples and examples[0] not in (None, ""):
        return examples[0]
    if t in ("number", "integer"):
        mn, mx = spec.get("minimum"), spec.get("maximum")
        if mn is not None and mx is not None:
            val = mn + (mx - mn) / 2                     # safe midpoint
            return int(round(val)) if t == "integer" else val
        return mn if mn is not None else (mx if mx is not None else 1)
    if t == "boolean":
        return True
    # Free string (or an untyped field): classify from what the site says the
    # field is for, and fall back to a sentence rather than leaving it blank.
    return _smart_text_value(title, desc, "", True) or rand_prompt(60)


async def _fill_required_from_schema_defaults(page, platform_name):
    """Final safety net so Create is NEVER left disabled by an empty required
    box: for each REQUIRED field still empty, set a VALID value — preferring the
    model's OWN schema `default` (the author's known-good value → best chance of
    success), else an in-range number, a valid boolean, or a valid language
    code. Enums and file inputs are already handled by _ensure_schema_fields /
    _ensure_schema_file_inputs, so this covers the text/number required boxes
    they don't. Only fills EMPTY controls — never clobbers a value the site or an
    earlier pass already set (so it doesn't reduce the intended randomness)."""
    try:
        schemas = await _load_model_schemas(page)
        schema = (schemas or {}).get(platform_name) or {}
        required = schema.get("required") or []
        props = schema.get("properties") or {}
        if not required:
            return
        plan = []
        for key in required:
            spec = props.get(key) if isinstance(props.get(key), dict) else {}
            if _schema_file_media_type(key, spec) or the_enum_a_field_publishes(spec):
                continue  # files / enums handled by the earlier passes
            # A LIST OF ROWS IS NOT A TEXT BOX, and this pass only knows how to type a value
            # into one. LTX v2.3 - [Quality] Inpaint LoRA's `loras` is a list of LoRAInput —
            # each row a path, a scale and a transformer choice — with no default and no
            # examples, so it fell all the way through to the free-text fallback. That
            # classifies from the field's own words, the description says "Max size: 3 GB per
            # LoRA", and the word "size" earned it `1024x1024` — typed into the row's PATH box.
            # The site replied, accurately, "The lora path must be a URL or a Hugging Face
            # repository."
            #
            # Five models across Video to Video were failing on five different wordings of that
            # one complaint. Rows are the row machinery's business; leaving them alone here is
            # not a gap, it is the correct division.
            if _declares_an_array(spec) or _the_shape_this_field_refers_to(spec):
                continue
            title = spec.get("title") or key.replace("_", " ").title()
            val = _schema_required_value(key, spec)
            if val is None:
                continue
            plan.append({"title": title, "key": key, "value": str(val)})
        if not plan:
            return
        filled = await page.evaluate(with_slot_stop("""(plan) => {
            VIS_DECL
            const norm = s => (s || '').trim().toLowerCase();
            const done = [];
            for (const p of plan) {
                const lbl = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,label,span,p,div'))
                    .find(el => vis(el) && el.children.length === 0 &&
                        (norm(el.textContent) === norm(p.title) ||
                         norm(el.textContent) === norm(p.key.replace(/_/g, ' '))));
                if (!lbl) continue;
                // Climb toward the field's control, but STOP before a container
                // that already holds more than one text/number control — past
                // that boundary box.querySelector would grab the first input in
                // document order (a sibling field's box, or the main prompt),
                // filling the wrong field and leaving the real required one
                // empty. Same shared-container guard the sibling schema passes
                // use (audit 2026-07-14).
                const ctrlSel = 'textarea, input[type=text], input[type=number], input:not([type])';
                let box = lbl.parentElement, scope = box;
                for (let i = 0; i < 4 && box && box.parentElement; i++) {
                    if (box.querySelectorAll(ctrlSel).length > 1) break;
                    scope = box; box = box.parentElement;
                }
                box = scope;
                if (!box) continue;
                // If the scoped box still contains multiple controls, take the
                // one nearest the label rather than blindly the first.
                const el = box.querySelector(ctrlSel);
                if (!el || (el.value || '').trim()) continue;   // only fill EMPTY
                const proto = el.tagName === 'TEXTAREA'
                    ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, p.value);
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                done.push(p.title);
            }
            return done;
        }"""), plan)
        if filled:
            print(f"  schema required-fill (defaults): {', '.join(filled)}")
    except Exception as e:
        print(f"  schema required-fill error: {e}")


# HOW A SWITCH IS TIED TO ITS LABEL ON THIS SITE — shared by both rule passes below, because
# getting it wrong silently disables both of them.
#
# The rules read fine and still did nothing live: Meshy v5 (Multi) was rejected for PBR without
# texturing AFTER the rule shipped. Looking at the real form explains it. Every switch is
#
#     <button type="button" role="switch" aria-checked="false" value="on" class="peer ...">
#
# with no aria-label, no name, no id, no <label for>, and no wrapping <label> — its accessible
# name is EMPTY. The visible label is a separate heading, <h3 class="generation-field-label">,
# sitting in the field's own block. So a lookup built from accessible relationships returns ""
# for every switch on the page and no rule can ever match one. That was true of the exclusion
# pass too, from the day it was written.
#
# Verified live on that form: walking out from the switch to the nearest block containing a
# .generation-field-label finds "Should Texture", "Enable Pbr", "Should Remesh", "Is A T Pose"
# and "Enable Safety Checker" — each in a block holding exactly that one switch.
#
# The one-control condition is what keeps it honest: as soon as the block being examined holds
# more than one control, its heading is a SECTION title rather than this field's name, and
# borrowing it would attach the wrong rule to the wrong switch.
_LABEL_OF_JS = r"""
    const norm = s => (s||'').toLowerCase().replace(/[^a-z0-9]+/g,'');
    const labelTextOf = el => {
        let s = (el.getAttribute('aria-label')||'') + ' ' + (el.getAttribute('name')||'')
              + ' ' + (el.getAttribute('placeholder')||'');
        const lb = el.getAttribute('aria-labelledby');
        if (lb) { const t = document.getElementById(lb); if (t) s += ' ' + (t.textContent||''); }
        const id = el.getAttribute('id');
        if (id) { try { const l = document.querySelector('label[for="'+CSS.escape(id)+'"]');
                        if (l) s += ' ' + (l.textContent||''); } catch(e){} }
        const w = el.closest('label'); if (w) s += ' ' + (w.textContent||'');
        if (norm(s)) return s;
        let n = el.parentElement, d = 0;
        while (n && d++ < 10) {
            const labs = n.querySelectorAll('.generation-field-label');
            if (labs.length) {
                const ctrls = n.querySelectorAll('[role="switch"],input,select,textarea');
                return (ctrls.length <= 1 || labs.length === 1) ? (labs[0].textContent || '') : '';
            }
            n = n.parentElement;
        }
        // No field-label class on this page: fall back to the nearest short heading that sits
        // beside the control, never one further out than its own block.
        n = el.parentElement; d = 0;
        while (n && d++ < 4) {
            for (const c of n.querySelectorAll(':scope > h3, :scope > h4, :scope > label, :scope > span'))
                if (!c.children.length && (c.textContent||'').trim().length <= 40)
                    return (c.textContent || '');
            n = n.parentElement;
        }
        return '';
    };
    // THE SAME TEXT, TWO VIEWS. `labelOf` is what every existing caller compares against - a
    // squashed name, so it can be matched against a schema key. `rawLabelOf` keeps the spaces,
    // which is the only way to get at the individual words: `norm` turns 'Should Texture' into
    // one unbroken run, and a caller that needs to strip a label's words from a sentence cannot
    // work with that. One walk feeds both, so they can never disagree about which heading
    // belongs to which control.
    const rawLabelOf = el => labelTextOf(el);
    const labelOf = el => norm(labelTextOf(el));
"""


async def _click_switch_by_tag(page, tag):
    """Click one tagged switch — the ELEMENT, never a screen coordinate.

    A DOUBLE CREATE was reported minutes after these passes started clicking, and clicking by
    coordinate is how that can happen. The x/y were measured inside the page, after a
    scrollIntoView, and then used from Python one round-trip later. Anything that moves the
    layout in between — the scroll settling, a lazy image arriving, a field expanding — leaves
    the pointer aimed at whatever has slid into that spot. On this form, pressed at exactly the
    moment before submission, the thing that can slide under it is the Create button. That is a
    second generation and a second charge, and it is not a risk worth carrying for a switch.

    Targeting the element itself removes the failure mode rather than narrowing it: Playwright
    scrolls it into view, waits for it to be stable and hittable, checks it is not covered, and
    clicks ITS centre — as a real trusted pointer event, which is what React requires. If it
    cannot be hit, nothing is clicked at all.

    The tag is removed afterwards so a later pass cannot act on a stale mark."""
    loc = page.locator(f'[data-otoy-switch="{tag}"]').first
    try:
        await loc.click(timeout=4000)
        await page.wait_for_timeout(120)
    finally:
        try:
            await page.evaluate("""(t) => {
                const el = document.querySelector('[data-otoy-switch="' + t + '"]');
                if (el) el.removeAttribute('data-otoy-switch');
            }""", tag)
        except Exception:
            pass


async def _enforce_published_field_rules(page, platform_name):
    """Honour the rules the SITE ITSELF publishes about which settings can be used together.

    Before Create we flip every switch on the form on a coin toss. The site's own field
    descriptions say, in plain English, that some of those combinations are illegal — and
    nothing read them. Three failures in one run:

      Luma Agent - Ray v3.2 [V2V]  four fields each say 'Cannot be combined with
                                   auto_controls'. We set them anyway, alongside it.
      Bytedance - Seed Audio v1.0  'Images and audio can't be combined in one request.'
                                   We attached both.
      Hyper3d - Rodin v2.5 (Fast)  the sharpest one, and the one that looks least like ours:
                                   the site said 'the Micro feature is exclusive to
                                   Extreme-High tier subscribers, upgrade your plan'. But
                                   that variant's own specification lists only three quality
                                   tiers and Extreme-High is not among them. No subscription
                                   could ever have made it pass. We turned on a switch that
                                   cannot be legal on that model, and the site's wording
                                   misnamed a model setting as a subscription tier.

    SEVEN MODELS in the catalogue publish twelve such rules today. Read from the site's own
    text rather than hardcoded per model, so a newly-scanned model is covered the moment its
    description says so.

    CONSERVATIVE BY CONSTRUCTION. It only ever turns a switch OFF, never on, and only when
    the rule names a real sibling control that is currently ON. It cannot invent a
    combination; it can only decline one the site has said is impossible. A rule it cannot
    parse is left alone.

    Never raises — a corrective pass must not be able to fail a model it was trying to save."""
    try:
        intel = _published_rules_for(platform_name)
        if not intel:
            return
        turned_off = await page.evaluate(with_slot_stop(r"""(rules) => {
            VIS_DECL
            __LABEL_OF__
            const toggles = [...document.querySelectorAll('input[type="checkbox"],[role="switch"]')].filter(vis);
            const isOn = t => t.getAttribute('role') === 'switch'
                ? t.getAttribute('aria-checked') === 'true' : !!t.checked;
            const off = [];
            for (const r of rules) {
                // The rule names a sibling. If that sibling is currently ON, this field
                // must be OFF — that is the whole of it.
                const other = toggles.find(t => labelOf(t).includes(norm(r.other)));
                if (!other || !isOn(other)) continue;
                const mine = toggles.find(t => labelOf(t).includes(norm(r.field)));
                if (!mine || !isOn(mine)) continue;
                const tag = 'otoy-excl-' + off.length;
                mine.setAttribute('data-otoy-switch', tag);
                off.push({field: r.field, other: r.other, tag: tag});
            }
            return off;
        }""".replace("__LABEL_OF__", _LABEL_OF_JS)), intel)
        # Real pointer clicks — el.click() is swallowed by React on these controls. See the
        # long note in _enforce_prerequisite_switches; this pass had the same defect, which
        # means it has never actually turned a switch off on the live site either.
        for item in (turned_off or []):
            try:
                await _click_switch_by_tag(page, item["tag"])
                print(f"  published-rule: turned OFF {item['field']} "
                      f"(site says: cannot be combined with {item['other']})")
            except Exception as e:
                print(f"  published-rule: could not clear {item.get('field')} ({str(e)[:50]})")
    except Exception as e:
        print(f"  _enforce_published_field_rules (non-fatal): {e}")
    await _enforce_prerequisite_switches(page, platform_name)


async def _enforce_prerequisite_switches(page, platform_name):
    """The other half of the same idea: some settings REQUIRE a companion switch to be on.

    The exclusion pass above can only ever turn something off. That is the safe half, and it
    is not the whole rule set the site publishes. Meshy v6 (Multi Image) failed with:

        "To use advanced lighting (PBR), please enable texturing. If you're unsure how,
         consult your software's documentation or help section for guidance."

    We had turned PBR on and left texturing off — a combination the model does not accept.
    Reported as true for every model carrying that option, so it is fixed as a class here
    rather than for the one model that happened to surface it.

    WHERE THE RULE COMES FROM. The site says it in its own field descriptions, in a form that
    parses cleanly: "Requires should_texture to be true." — three fields on that model carry
    it verbatim. Anything published that way is honoured for every model, present or future,
    with nothing to maintain.

    WHY IT IS NOT DRIVEN BY THE TOOLTIP'S LABEL. On this model the site's own tooltips are
    misattached: 'Enable Pbr' and 'Should Texture' are both handed the text for the remesh
    phase, and 'Enable Rigging' is handed the texture-prompt text. So which control a
    requirement is attached to cannot be trusted — but the requirement itself can, because the
    field it names is in the text. The prerequisite is therefore matched by its own concept
    ('should_texture' → texture) and switched on when anything on the form is using that
    concept: a texture prompt typed in, a texture image attached, or a switch like PBR that
    depends on it. That is the site's rule stated the way the site states it.

    ON, not off, is a deliberate widening of a pass that was conservative by construction — so
    it is bounded: it only ever touches a switch the site's own text names as a prerequisite,
    and only when something else on the form is already relying on it. It cannot invent a
    combination; it completes one the form has already asked for.

    Never raises."""
    try:
        # THE SITE'S OWN SCHEMA FIRST, then the scraped tooltips. See _prerequisites_for.
        needs = _prerequisites_for(platform_name, await _schema_prerequisites(page, platform_name))
        if not needs:
            return
        turned_on = await page.evaluate(with_slot_stop(r"""(needs) => {
            VIS_DECL
            __LABEL_OF__
            const toggles = [...document.querySelectorAll('input[type="checkbox"],[role="switch"]')].filter(vis);
            const isOn = t => t.getAttribute('role') === 'switch'
                ? t.getAttribute('aria-checked') === 'true' : !!t.checked;
            const fields = [...document.querySelectorAll('input,textarea')].filter(vis);
            const on = [];
            for (const n of needs) {
                const want = norm(n.field), concept = norm(n.concept);
                if (!want || !concept) continue;
                // Shortest matching label wins: 'texture' must land on "Texture" or
                // "Should Texture", never on a longer neighbour like "Texture Quality" that
                // merely contains the word.
                const mine = toggles.filter(t => labelOf(t).includes(want))
                                    .sort((a, b) => labelOf(a).length - labelOf(b).length)[0];
                if (!mine || isOn(mine)) continue;          // absent, or already satisfied
                // Is anything on this form actually relying on the concept?
                const usedByToggle = toggles.some(t => t !== mine && isOn(t) &&
                    (labelOf(t).includes(concept) || (n.partners||[]).some(p => labelOf(t).includes(norm(p)))));
                const usedByValue = fields.some(f => f.type !== 'checkbox' &&
                    labelOf(f).includes(concept) && String(f.value || '').trim() !== '');
                if (!usedByToggle && !usedByValue) continue;
                // TAGGED, NOT MEASURED. See the click loop below for why coordinates are
                // not used here.
                const tag = 'otoy-prereq-' + on.length;
                mine.setAttribute('data-otoy-switch', tag);
                on.push({field: n.field, concept: n.concept, tag: tag});
            }
            return on;
        }""".replace("__LABEL_OF__", _LABEL_OF_JS)), needs)

        # A REAL POINTER CLICK, NOT el.click() — this is the whole bug, twice reported as
        # "how is this still happening when you promised me that you fixed it".
        #
        # This site's switches are React-controlled, and as click_create says in as many words:
        # "JS .click() is silently ignored by React on controlled form buttons". What made it so
        # convincing is that the DOM DOES change — reading aria-checked straight afterwards
        # showed 'true', which is exactly what I verified against the live form and reported as
        # fixed. But the React state that builds the SUBMITTED payload never moved, so the
        # server kept receiving texturing=off and kept rejecting it for the same reason.
        #
        # A real mouse click at the control's own coordinates sends the pointerdown/pointerup/
        # click sequence React always responds to. It is what click_create, the model picker and
        # the watcher's view toggle all had to switch to for the same reason.
        for item in (turned_on or []):
            try:
                await _click_switch_by_tag(page, item["tag"])
                print(f"  published-rule: turned ON {item['field']} "
                      f"(the form is using {item['concept']}, which needs it)")
            except Exception as e:
                print(f"  published-rule: could not click {item.get('field')} ({str(e)[:50]})")
    except Exception as e:
        print(f"  _enforce_prerequisite_switches (non-fatal): {e}")






# THE PROGRAM THAT FINDS THE SWITCH, lifted out of the function that runs it.
#
# It grew past the point where a program embedded in a method is readable - the structural
# budget puts that at 71 lines and this reached 114. Naming it costs nothing at runtime and
# makes the function that calls it short enough to read in one go, which is the whole reason
# for the rule.
_FIND_PREREQ_SWITCH_JS = r"""({want, err}) => {
    VIS_DECL
    __LABEL_OF__
    const toggles = [...document.querySelectorAll('input[type="checkbox"],[role="switch"]')].filter(vis);
    const isOn = t => t.getAttribute('role') === 'switch'
        ? t.getAttribute('aria-checked') === 'true' : !!t.checked;
    let hit = want ? toggles.filter(t => labelOf(t).includes(want))
                            .sort((a, b) => labelOf(a).length - labelOf(b).length)[0]
                   : null;
    // THE FORM'S OWN CONTROLS, matched against the rejection's words. Reached when the
    // sentence gave us nothing, or gave us a name this form does not have.
    let how = hit ? 'the name in the message' : null;
    if (!hit) {
        // SEARCH THE LABEL FOR THE MESSAGE'S WORDS, not the other way round.
        //
        // Stemming the LABEL cannot work here: `norm` squashes 'Should Texture' into one
        // unbroken run, so the only stem available was 'should', which no site would
        // ever write. The message, though, still has its spaces - so take ITS words and
        // look for each in the label, which is exactly the shape `labelOf` is already in.
        //
        // A FIVE-CHARACTER PREFIX for a long word, because the site's noun and the
        // switch's verb rarely agree on the ending: 'texturing' against 'Should
        // Texture', 'rigging' against 'Enable Rigging'. Short words are matched whole,
        // which is what lets an acronym like 'PBR' land while keeping 'off', 'the' and
        // 'you' from matching anything.
        // A REQUIREMENT, NOT A CONFLICT — the guard that keeps this from doing harm.
        //
        // The form-driven match finds the controls a message talks about; it cannot tell
        // from the controls alone which DIRECTION the rule runs. 'Remesh is unavailable
        // with PBR' mentions an off switch and an on one exactly like a prerequisite
        // does, and acting on it would turn Remesh ON — the opposite of what the site
        // asked, on a model that was otherwise fine. A wrong repair is worse than none,
        // because it changes what the run is testing and looks like a pass.
        //
        // So the message has to read like something being REQUIRED, and must not read
        // like two things conflicting. The published-rules pass above is what handles
        // conflicts; this half only ever turns something on.
        const lowErr = (err || '').toLowerCase();
        // 'X is switched off' is a requirement stated as an observation, which is a
                // shape the site does use - it was the one wording this guard first rejected.
                const ASKS = ['require', 'need', 'enable', 'must', 'without', 'first', 'also',
                              'switched off', 'turned off', 'is off,', 'off for',
                      'turn on', 'switch on', 'is off', 'not enabled', 'disabled'];
        // A DEMAND THAT SOMETHING BE **OFF** IS NOT A REASON TO TURN ANYTHING ON, and
        // this is the case that needed real thought rather than another keyword list.
        //
        // There was a CONFLICTS list here ('cannot be combined', 'incompatible with'...)
        // and it turned out to be dead weight: every conflict-shaped message it caught
        // was already refused by the requirement test below, because stripping the
        // control names out leaves nothing that reads like a requirement. Proved by
        // deleting it and watching every check stay green — so it is gone rather than
        // kept as reassurance.
        //
        // What is NOT covered by that test is a requirement stated in the other
        // direction: 'Remesh requires PBR to be off' contains a genuine requirement word
        // and mentions an off control and an on one, exactly like a prerequisite. Acting
        // on it would turn Remesh ON while the site was asking for PBR to go OFF — the
        // most damaging outcome available, because it looks like a repair and changes
        // what the run is testing.
        //
        // The distinction is whether OFF is being REPORTED or DEMANDED. 'texturing is
        // switched off' reports a problem; 'must be off' demands a state. Only the
        // demand disqualifies the message, and only this half of the healer ever turns
        // something on, so a demand for off belongs to the exclusion pass above.
        const DEMANDS_OFF = ['to be off', 'must be off', 'should be off', 'be turned off',
                             'to be disabled', 'must be disabled', 'needs to be off',
                             'has to be off', 'left off', 'set to off', 'be off'];
        if (DEMANDS_OFF.some(k => lowErr.includes(k))) return 'not-a-prerequisite';
        const STOP = ['should','shall','would','the','and','for','you','use','not','are','was','this','that',
                      'with','without','please','enable','turn','must','also','your',
                      'first','when','from','have','has','its','can','cannot','only',
                      'need','needs','requires','required','before','using','set'];
        const keys = (err || '').toLowerCase().match(/[a-z]{3,}/g) || [];
        // A FIVE-CHARACTER PREFIX IS NOT A WORD, and on 2026-09-08 that cost a real diagnosis.
        // "must link to a valid safetensors file" was read as mentioning this form's "Enable
        // Safety Checker" switch, because both words start "safet" — so the failure handed to
        // the web team read "… · we could not tell which control the site meant - it mentions
        // useurl, useurl, enablesafetychecker" about a message that was purely about a file.
        //
        // The prefix was forgiving INFLECTION — "images" for "image", "enabled" for "enable" —
        // and a stem test does that job without inventing collisions. Two words are the same
        // word when they AGREE for at least five letters and BOTH have at most three letters
        // left over (s, es, ed, ing). "safetensors" and "safety" agree for five and then one
        // of them has six letters left, so they are not. Compared word to word rather than
        // against the squashed label, so "url" no longer matches the middle of "useurl".
        //
        // "One must be a PREFIX of the other" was tried first and is too strict — it broke
        // "texturing" against a switch called "Should Texture", which part at the seventh
        // letter and are plainly the same word. Shared prefix, not containment.
        const stem = (a, b) => {
            if (a === b) return true;
            let i = 0;
            while (i < a.length && i < b.length && a[i] === b[i]) i++;
            return i >= 5 && a.length - i <= 3 && b.length - i <= 3;
        };
        const probes = keys.filter(w => !STOP.includes(w));
        const mentioned = toggles.filter(t => {
            const words = rawLabelOf(t).toLowerCase().match(/[a-z]{3,}/g) || [];
            return probes.some(pr => words.some(w => stem(pr, w)));
        });
        // AND THE REQUIREMENT WORD MUST COME FROM THE SITE, NOT FROM A CONTROL'S NAME.
        //
        // Testing the raw message for 'enable' was trivially satisfied by any form that
        // has a switch called 'Enable Pbr': the label supplies the keyword itself. So
        // 'Generated with Should Remesh off and Enable Pbr on.' - a status line telling
        // us nothing at all - passed the guard and turned Remesh on.
        //
        // The mentioned labels' own words are removed before asking. What is left is the
        // site's sentence about them, which is the thing that says whether one is
        // REQUIRED. This is the only check standing between a status line and a wrong
        // flip, so it has to be asked of the right text.
        let rest = lowErr;
        for (const t of mentioned)
            for (const w of (rawLabelOf(t).toLowerCase().match(/[a-z]{3,}/g) || []))
                rest = rest.split(w).join(' ');
        if (!ASKS.some(k => rest.includes(k))) return 'not-a-prerequisite';
        // OFF is the one to turn on; ON is what depends on it. Both come from the form,
        // so the sentence never has to say which way round the rule goes.
        const off = mentioned.filter(t => !isOn(t))
                             .sort((a, b) => labelOf(a).length - labelOf(b).length);
        const on = mentioned.filter(isOn);
        if (off.length && on.length) {
            hit = off[0];
            how = 'matched against the controls on this form';
            return {label: labelOf(hit), tag: (hit.setAttribute('data-otoy-switch',
                    'otoy-heal'), 'otoy-heal'), how: how,
                    trigger: labelOf(on[0]), fromForm: true};
        }
        // AMBIGUOUS IS NOT A GUESS. Several off controls mentioned and no on one, or the
        // other way round, means the message is about something else - say so rather
        // than flip whichever sorted first.
        // 'BOTH X AND Y MUST BE ENABLED' IS NOT AMBIGUOUS — it is a demand for all of
        // them, and it was being filed as a mystery.
        //
        // Meshy v6 (Multi Image) answers "To animate, both 'Animation' and 'Rigging' must
        // be enabled. Please turn on both options in your settings to continue." Two
        // controls are named, BOTH are off, so the one-off-one-on shape below does not fit
        // and this fell through to 'ambiguous'. Nothing was flipped and the model failed
        // three times in a row, every time, with the site spelling out the answer.
        //
        // The universal word is what makes it safe. 'both', 'all', 'each' — an explicit
        // statement that every named control has to be on. Without one of those this stays
        // ambiguous, because two names joined by 'and' can just as easily be a conflict,
        // and turning a control on to satisfy a conflict is the damaging outcome this
        // whole pass is careful about.
        const DEMANDS_ALL = /\b(?:both|all|each)\b/.test(lowErr);
        if (DEMANDS_ALL && off.length >= 2 && !on.length) {
            const tags = off.map((t, i) => {
                const tag = 'otoy-heal-' + i;
                t.setAttribute('data-otoy-switch', tag);
                return {tag: tag, label: labelOf(t)};
            });
            return {all: tags, how: 'the message asks for every one of them'};
        }
        if (mentioned.length) return {ambiguous: mentioned.map(t => labelOf(t))};
                // NOT silenced here. Reaching this point means the message DID read as a
                // requirement (it passed the test above) and yet names none of this form's
                // controls - which is the interesting miss, and the one that went unnoticed for
                // three failures when a wording change had us hunting 'texturingfirst'. The
                // quiet cases exit at the guards above, before here.
                return null;
    }
    if (!hit) return null;          // no such switch on this form
    if (isOn(hit)) return '';       // already on — the rejection was about something else
    hit.setAttribute('data-otoy-switch', 'otoy-heal');
    return {label: labelOf(hit), tag: 'otoy-heal'};
}"""


async def heal_prerequisite_from_error(page, platform_name, error_text):
    """The site rejected us for a switch we left off — turn it on, and remember why.

    Called from the self-healing pass, so the retry that follows carries the fix. Returns True
    when a switch was actually flipped, which is the caller's signal to press Create again."""
    # A RULE ABOUT A VALUE IS NEVER A RULE ABOUT A SWITCH, and this is the last thing still
    # putting the heal note on a failure it had nothing to do with.
    #
    # "The speech speed you selected is too fast. Please choose a slower speed, such as 1.5 or
    # less" reads to the prerequisite pass exactly like a requirement: it asks for something,
    # and the form has a control whose label contains the word it uses. So it hunted a switch,
    # found none it could act on, and appended "we could not work out which control the site
    # wanted turned on" to a message that was about a number the whole time — beside the branch
    # that then set the number correctly.
    #
    # A message that names a value the site WILL accept has already told us what to do, and it
    # is never a switch: a switch has no value to name. Checked here, before any of the control
    # matching, because the point is that this pass should not be running on it at all.
    # "between" and "within" and "from X to Y" are the range words, and the Kling wording
    # "The duration must be between 3 and 15" has one of them where this pattern insisted on a
    # digit — so a message about a number carried the switch note on 2026-09-11.
    if re.search(r'(?:such as|e\.?g\.?|for example|like|choose|use|greater than|less than'
                 r'|at most|at least|must be|<=|>=|between|within|from)\s*[:,]?\s*["\']?\d',
                 error_text, re.I):
        return False
    pair = parse_prerequisite_from_error(error_text)
    # THE SENTENCE IS A HINT, NOT THE MECHANISM — and that is the whole repair here.
    #
    # This used to be: parse the rejection with one of four hand-written sentence patterns, pull a
    # name out of it, then go looking for a control with that name. Every step depends on the site
    # having phrased things the way it did the day the pattern was written. One extra word -
    # 'please enable texturing FIRST' - produced the name 'texturingfirst', which matched no
    # control, so nothing was flipped, nothing was learned, and Meshy failed three times.
    #
    # A NAME EXTRACTED FROM PROSE IS THE WRONG SOURCE OF TRUTH. The form already knows its own
    # controls; there are five of them, they are enumerable, and their labels are exact. So the
    # question is turned around: instead of 'does the form have the control this sentence names',
    # ask 'which of this form's controls does the rejection talk about'. The candidate set comes
    # from the page rather than from the wording, so a rewording cannot empty it. The site has to
    # name the setting somewhere in the message or the message would be useless to a person too.
    #
    # The parse still runs FIRST, because when it works it gives an exact pair and an ordering
    # (which one is the trigger, which one is required). The form-driven match is what happens
    # when the parse yields nothing, or yields a name the form has never heard of.
    trigger, needs = pair if pair else (None, None)
    try:
        flipped = await page.evaluate(with_slot_stop(_FIND_PREREQ_SWITCH_JS.replace("__LABEL_OF__", _LABEL_OF_JS)),
                                      {"want": needs, "err": error_text})
    except Exception as e:
        print(f"  self-heal: could not reach the '{needs}' switch ({str(e)[:60]})")
        return False
    # AMBIGUOUS: the message mentions controls on this form, but not in a shape that says which
    # to turn on. Recorded rather than guessed - flipping whichever sorted first would change
    # what the run is testing, and a wrong repair is harder to notice than none.
    # EVERY CONTROL THE MESSAGE DEMANDS, not one of them. A site that says "both X and Y
    # must be enabled" has answered the question completely; flipping one and retrying just
    # earns the same rejection, which is what Meshy did three times a run.
    if isinstance(flipped, dict) and flipped.get('all'):
        _tags = flipped['all']
        _names = [t.get('label') or '?' for t in _tags]
        for _t in _tags:
            try:
                await _click_switch_by_tag(page, _t['tag'])
            except Exception as e:
                print(f"  self-heal: could not click the '{_t.get('label')}' switch "
                      f"({str(e)[:50]})")
                return False
        # Recorded as each one needing the others, which is what "both must be on" means
        # and is the shape the lookup already understands.
        for _n in _names:
            remember_prerequisite(platform_name, ", ".join(x for x in _names if x != _n), _n)
        print(f"  self-heal: the site asks for every one of {', '.join(_names)} → turned "
              f"them all on and will try again")
        return True
    if isinstance(flipped, dict) and flipped.get('ambiguous'):
        _amb = ', '.join(flipped['ambiguous'][:4])
        _msg = (f"could not tell which control the site meant - it mentions {_amb}, and none of "
                f"them is on while another is off")
        print(f"  self-heal: {_msg}")
        note_heal_gap(_msg, about=error_text)
        return False
    # MATCHED FROM THE FORM rather than from the sentence. The pair is taken from the page here,
    # so what gets remembered is the real control names rather than whatever the prose called
    # them - which is what makes the lesson usable next time.
    if isinstance(flipped, dict) and flipped.get('fromForm'):
        needs = flipped.get('label') or needs
        trigger = flipped.get('trigger') or trigger
        print(f"  self-heal: the sentence gave nothing usable, so this was found by "
              f"{flipped.get('how')}: '{trigger}' is on and '{needs}' is off")
    # NOTHING TO SAY WHEN THE MESSAGE WAS NEVER ABOUT A CONTROL.
    #
    # The heal runs on EVERY failure, because a rejection that names a switch is not marked as
    # such. So a content-guidelines refusal, a 'temporary technical issue', an image of the wrong
    # size - all of them came through here, found no switch (correctly: there is none to find)
    # and had 'we could not work out which control the site wanted turned on' appended to them on
    # the card. Fifteen failures in one run carried that line and not one was about a control. A
    # note that appears on everything says nothing about anything, and it made every unrelated
    # failure read as a healing problem.
    #
    # The guards inside now say WHY they declined. Declining because the message is not a
    # prerequisite is the ordinary case and is silent; failing to find a control the message DOES
    # name is the interesting case and still speaks.
    if flipped == 'not-a-prerequisite':
        return False
    if flipped is None:
        # ON THE CARD, not only in the console. This printed and nothing else, so a healer
        # hunting a control that does not exist looked identical to no healer at all - see
        # note_heal_gap. The switch NAME is included because that is what gives it away: a
        # wording change produced 'texturingfirst', which is obviously wrong the moment it is
        # read, and was invisible for three failures because nobody read it.
        _msg = ((f"tried to turn on '{needs}' (the site says '{trigger}' needs it) and this "
                 f"form has no such control") if needs else
                ("could not work out which control the site wanted turned on, from the "
                 "message or from this form's own controls"))
        print(f"  self-heal: {_msg}")
        note_heal_gap(_msg, about=error_text)
        return False
    if flipped == "":
        return False
    # Real pointer click, for the same reason as the two passes above.
    try:
        await _click_switch_by_tag(page, flipped["tag"])
    except Exception as e:
        print(f"  self-heal: could not click the '{needs}' switch ({str(e)[:50]})")
        return False
    remember_prerequisite(platform_name, trigger, needs)
    print(f"  self-heal: the site says '{trigger}' needs '{needs}' → turned it on and "
          f"remembered it for next time, retrying")
    return True


async def _schema_prerequisites(page, platform_name):
    """The prerequisite pairs the site states in its OWN field definitions.

    WHY THIS EXISTS ALONGSIDE THE TOOLTIP READER. Both read the same sentence - 'Requires
    should_texture to be true.' - but they disagree about WHICH FIELD it belongs to, and that
    is the whole difference between a rule that works and one that guesses.

    The scan attaches tooltips by walking the DOM, and on Meshy v5 (Multi) the site's own
    tooltips are misattached: the requirement landed on 'Texture Image File', a url field,
    while the control that actually depends on it is the Enable Pbr switch. So the tooltip
    reader has to infer the dependant from a shared word ('texture'), and only turns the
    prerequisite on when it can find something else on the form using that word.

    The schema states it on `enable_pbr` itself. That names both halves exactly - the trigger
    and the thing it requires - with no word-matching anywhere. Eleven fields across three
    models carry it today and any model added later is covered for free.

    Returns [{field, concept, partners}] in the same shape the tooltip reader returns, so the
    caller merges the two without caring which produced what. Never raises: a schema we cannot
    read leaves the tooltip path exactly as it was.
    """
    import re as _re
    try:
        schemas = await _load_model_schemas(page)
        props = ((schemas or {}).get(platform_name) or {}).get('properties') or {}
    except Exception as e:
        print(f"  schema prerequisites: could not read the schema ({str(e)[:60]})")
        return []
    PAT = _re.compile(r'requires' + chr(92) + 's+([a-z][a-z0-9_]{2,})' + chr(92) + 's+to' + chr(92) + 's+be' + chr(92) + 's+true', _re.I)
    out, seen = [], set()
    for key, spec in props.items():
        if not isinstance(spec, dict):
            continue
        m = PAT.search(spec.get('description') or '')
        if not m:
            continue
        required = m.group(1).lower()
        # 'should_texture' -> 'texture', the same reduction the tooltip reader uses, so a
        # label like 'Should Texture' is matched whichever way the site worded it.
        concept = _re.sub(r'^(should|enable|enables|is|use|uses|allow|with|has)_', '', required)
        # THE TRIGGER IS THE FIELD THE SENTENCE IS WRITTEN ON. `enable_pbr` carries the
        # requirement, so 'pbr' is what has to be ON for the rule to apply - stated rather
        # than guessed from a shared word.
        trigger = _re.sub(r'^(should|enable|enables|is|use|uses|allow|with|has)_', '', key.lower())
        # EVERY DEPENDANT IS A PARTNER, not just the first one found.
        #
        # This used to `continue` on a concept it had already seen, which reads like harmless
        # de-duplication and silently threw away the very field that mattered. On Meshy v7
        # (Multi Image) THREE fields say "Requires should_texture to be true" — texture_image_url,
        # texture_prompt and enable_pbr. The first one claimed the concept and the other two were
        # dropped, so 'pbr' never became a known user of 'texture'.
        #
        # The consequence is precise: the pass only turns a prerequisite on when it can see
        # something relying on it, and with PBR missing from the partner list, a form with PBR on
        # and texturing off looked like nothing needed texturing. The run failed on exactly that
        # — "To use PBR, please also enable texturing." — which is the same sentence this whole
        # pass was written for, one model version later.
        _new = [trigger.replace('_', ' '), key.lower().replace('_', ' ')]
        _already = next((o for o in out if o['concept'] == concept.replace('_', ' ')), None)
        if _already:
            for _p in _new:
                if _p not in _already['partners']:
                    _already['partners'].append(_p)
            continue
        seen.add(concept)
        out.append({'field': required.replace('_', ' '),
                    'concept': concept.replace('_', ' '),
                    'partners': _new})
    if out:
        print(f"  schema prerequisites for {platform_name}: "
              + ', '.join(f"{p['partners'][0]} needs {p['field']}" for p in out))
    return out


def _prerequisites_for(platform_name, from_schema=()):
    """Switches this model's own text says must be ON for something else to work.

    Returns [{field, concept, partners}] — 'field' is the switch to turn on, 'concept' the
    word that identifies what depends on it, 'partners' extra labels known to depend on it
    where the wording does not share the concept word (PBR is the site's term for a lighting
    feature that needs texturing, and does not contain 'texture')."""
    import re as _re
    tips = list(getattr(RUN, 'help_tooltips', None) or [])
    PAT = _re.compile(r"requires\s+([a-z][a-z0-9_]{2,})\s+to\s+be\s+true", _re.I)
    # THE SCHEMA'S PAIRS GO IN FIRST and claim their concepts, so a tooltip that attaches the
    # same requirement to the wrong field cannot overwrite a rule that names both halves.
    out = [dict(p) for p in (from_schema or ())]
    seen = {p.get('concept') for p in out}
    for tp in tips:
        for m in PAT.finditer(tp.get('help') or ''):
            token = m.group(1).lower()
            # 'should_texture' → 'texture': drop the leading verb so the concept matches how
            # the DEPENDENT fields are named (Texture Prompt, Texture Image File).
            concept = _re.sub(r'^(should|enable|enables|is|use|uses|allow|with|has)_', '', token)
            if concept in seen:
                continue
            seen.add(concept)
            out.append({'field': token.replace('_', ' '),
                        'concept': concept.replace('_', ' '),
                        # PBR is advanced lighting; the site's error says plainly that it needs
                        # texturing, and the word 'texture' is nowhere in its label.
                        'partners': ['pbr', 'advanced lighting'] if 'textur' in concept else []})

    # PBR NEEDS TEXTURING, whether or not this model spells it out.
    #
    # Thirteen models in the catalogue carry a PBR control; only three describe the
    # requirement in text. Going by the descriptions alone would fix the model that surfaced
    # it and leave the other ten to fail the same way — and it was reported as true of every
    # model with the option. So the pair is stated here directly.
    #
    # It stays bounded exactly like the parsed rules: it does nothing unless a PBR control is
    # ON, and nothing unless this model actually HAS a texturing switch to turn on (Hunyuan-3d
    # offers PBR with no texturing control, and is left alone).
    if not any('textur' in (p['concept'] or '') for p in out):
        out.append({'field': 'texture', 'concept': 'texture',
                    'partners': ['pbr', 'advanced lighting']})

    # PAIRS THIS MODEL HAS ALREADY TAUGHT US by rejecting a generation, applied before Create
    # so the lesson is only ever paid for once. See parse_prerequisite_from_error.
    for learned in _learned_prerequisites(platform_name):
        if not any(p['concept'] == learned['concept'] for p in out):
            out.append(learned)
    return out


async def _apply_conditional_setting_rules(page):
    """Honour a rule the model publishes about which settings a LONGER video needs.

    LTX 2 (Fast) says it in its own Duration tooltip:

        Durations longer than 10 seconds (12, 14, 16, 18, 20) are only supported with 25 FPS and
        1080p resolution.

    and the settings sweep, which picks each option on a coin toss, chose 16 seconds at 2160p and
    12 seconds at 50 FPS. The site refused both, naming the rule back at us. There is a repair
    that reads that refusal and corrects the form, and it works — but it costs an attempt every
    time, and the rule was on the page before we ever pressed anything.

    THE DURATION IS WHAT IS KEPT. A longer clip is the more interesting thing to be testing and
    the site does not object to it; it objects to the combination. Shortening the clip would
    satisfy the rule by giving up the part under test.

    Read from the model's own scanned tooltips, so a model that states different numbers — or a
    new model that states this at all — is covered without being named here. Never raises: a rule
    we cannot apply must not stop a submission.
    """
    import re as _re
    try:
        tips = list(getattr(RUN, 'help_tooltips', None) or [])
        rule = None
        for t in tips:
            help_text = (t or {}).get('help') or ''
            m = _re.search(r'longer than\s+(\d+)\s*seconds?.{0,80}?'
                           r'(\d{1,3})\s*FPS.{0,40}?(\d{3,4}p)', help_text, _re.I | _re.S)
            if m:
                rule = (int(m.group(1)), m.group(2), m.group(3))
                break
        if not rule:
            return False
        limit, want_fps, want_res = rule
        # WHAT THE FORM IS ACTUALLY SET TO, read rather than assumed — the sweep may not have
        # touched the duration at all, and correcting a form that is already legal would change
        # settings nobody chose.
        chosen = await page.evaluate(with_slot_stop(r"""() => {
            VIS_DECL
            let best = null;
            for (const el of document.querySelectorAll('button,[role=radio],option')) {
                if (!vis(el) && el.tagName !== 'OPTION') continue;
                const on = el.getAttribute('aria-checked') === 'true'
                        || el.getAttribute('aria-pressed') === 'true'
                        || el.selected === true
                        || (el.dataset && el.dataset.state === 'on');
                if (!on) continue;
                const m = (el.textContent || '').trim().match(/^(\d{1,3})\s*s(ec)?$/i);
                if (m) best = parseInt(m[1], 10);
            }
            return best;
        }"""))
        if not chosen or chosen <= limit:
            return False
        did = False
        for subj in ('frames per second', 'fps', 'frame rate'):
            if await _set_enum_field(page, subj, [want_fps]):
                did = True
                break
        if await _set_enum_field(page, 'resolution', [want_res]):
            did = True
        if did:
            print(f"    published rule: {chosen}s is over this model's {limit}s limit, so it "
                  f"needs {want_fps} FPS at {want_res} — set before pressing Create")
        return did
    except Exception:
        return False


def _published_rules_for(platform_name):
    """Combination rules this model publishes in its own field descriptions.

    Returns [{field, other}] — 'field' cannot be on while 'other' is. Parsed from the scanned
    tooltips, so it needs no per-model knowledge and no new data file."""
    import re as _re
    # RUN.help_tooltips is the scanned per-field intelligence for the model being worked on
    # right now — set by begin_model at the top of run_model, so it is already loaded and
    # needs no catalogue lookup. platform_name is taken for the signature's sake and for the
    # log line; the data is per-run state, not per-name.
    tips = list(getattr(RUN, 'help_tooltips', None) or [])
    if not tips:
        return []
    PAT = _re.compile(r"can(?:not|'t) be combined with\s+([a-z0-9_]+)", _re.I)
    out = []
    for tp in tips:
        label = (tp.get('label') or '').strip()
        m = PAT.search(tp.get('help') or '')
        if not label or not m:
            continue
        other = m.group(1)
        # A field that names ITSELF is the site describing the pair from the other side;
        # acting on it would turn the wrong one off.
        if _re.sub(r'[^a-z0-9]', '', label.lower()) == _re.sub(r'[^a-z0-9]', '', other.lower()):
            continue
        out.append({'field': label, 'other': other})
    return out

# ---------------------------------------------------------------------------------------------
# CHOOSING THE RIGHT OPTION IN A DROPDOWN — a JavaScript program, not Python.
#
# The site's schema names an allowed value; the visible option text rarely matches it exactly
# ("a-pose" against "A pose"). Matching has to happen next to the live options, in one pass,
# because the list is rebuilt each time it opens.
# ---------------------------------------------------------------------------------------------
_MATCH_ENUM_OPTION_JS = """(plan) => {
            VIS_DECL
            const norm = s => (s || '').trim().toLowerCase();
            const isSel = b => b.getAttribute('aria-checked') === 'true'
                || b.getAttribute('aria-selected') === 'true'
                || b.getAttribute('aria-pressed') === 'true'
                || b.getAttribute('data-state') === 'active'
                || /(?:^|\\s)(active|selected)(?:\\s|$)/.test(b.className || '');
            // Never click the model selector / style picker / result filters —
            // clicking one drifts the model (a model card's text can contain an
            // enum token like "Baby", so it must be excluded explicitly).
            const isPicker = el => {
                const al = (el.getAttribute('aria-label') || '').toLowerCase();
                return al.includes('selected model') || al.includes('click to change')
                    || al.includes('select style') || al.startsWith('all models')
                    || al.includes('input type filter') || al.startsWith('filter:');
            };
            const done = [];
            for (const p of plan) {
                const label = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,label,span,p,div'))
                    .find(el => vis(el) && el.children.length === 0 &&
                        (norm(el.textContent) === norm(p.title) ||
                         norm(el.textContent) === norm(p.key.replace(/_/g, ' '))));
                if (!label) continue;
                let box = label.parentElement;
                for (let i = 0; i < 3 && box && box.parentElement; i++) box = box.parentElement;
                if (!box) continue;
                // The button/radio/tab group next to the label. A real enum-option
                // label is SHORT — cap at 24 chars so a model-card description /
                // prompt / other prose element can't be mistaken for an option.
                const btns = Array.from(box.querySelectorAll('button,[role="radio"],[role="option"],[role="tab"]'))
                    .filter(b => vis(b) && !isPicker(b) && (b.textContent || '').trim().length <= 24);
                // Need a genuine multi-option group (≥2), else it's a dropdown
                // trigger — leave those to _ensure_enum_field.
                if (btns.length < 2) continue;
                // MATCHING AN OPTION TO AN ALLOWED VALUE — two defects, both found on one
                // field. Meshy v6 (Multi Image) Preview was rejected with "Validation failed
                // for field Pose Mode"; the site's own schema allows exactly
                // ['a-pose', 't-pose', ''] and the form offers "A pose", "T pose", "Default".
                //
                //   1. PUNCTUATION. Matching was on the raw lowercased text, so 'a-pose' was
                //      compared against "a pose" — a hyphen against a space — and never
                //      matched. Neither did 't-pose'. So NO button mapped to a real value.
                //   2. THE EMPTY STRING. '' is a legitimate enum value here ("no specific
                //      pose"), and `"anything".includes("")` is TRUE — so every button on the
                //      page "contained" an allowed value. Between them, every option looked
                //      valid, nothing looked out-of-enum, and this entire corrective pass
                //      quietly did nothing on the one field that needed it.
                //
                // Both sides are now flattened to letters and digits, so 'a-pose' matches
                // "A pose", "A-Pose" and "a pose" alike; and an empty allowed value is never
                // used for text matching, because it is the ABSENCE of a choice — there is no
                // wording that can stand for it.
                const flat = s => norm(s).replace(/[^a-z0-9]+/g, '');
                const matchable = p.allowed.filter(a => flat(a).length > 0);
                const containsAllowed = b => {
                    const t = flat(b.textContent);
                    return matchable.find(a => t.includes(flat(a))) || null;
                };
                const valid = btns.filter(b => containsAllowed(b));
                if (!valid.length) continue;   // nothing here maps to the enum; don't guess
                // Restrict to the ACTUAL option group: the sibling buttons that
                // share the valid options' own parent. Without this, an ADJACENT
                // field's short button (e.g. Gender "Male"/"Female" sitting next to
                // Age Group's baby/toddler, or a "Popular" badge) counts as an
                // out-of-enum "extra" and needlessly forces the default — killing
                // the random variety we want. If the valid options aren't simple
                // siblings, fall back to valid-only (→ no invalid option → we skip,
                // the conservative choice). Verified: Veo's Auto/Landscape16:9/
                // Portrait9:16 ARE siblings, so the real fix still fires.
                const group = valid[0].parentElement;
                let groupBtns = btns.filter(b => b.parentElement === group);
                if (groupBtns.length < 2) groupBtns = valid;
                // KEY GUARD: only intervene when THIS group has an EXTRA option
                // mapping to NO allowed token (e.g. "Auto"). Pure-valid group → the
                // current (random) selection is fine, leave it.
                const hasInvalidOption = groupBtns.some(b => !containsAllowed(b));
                if (!hasInvalidOption) continue;
                const active = groupBtns.find(isSel);
                // Already valid? (an active button whose text contains an allowed token)
                if (active && containsAllowed(active)) { continue; }
                // Otherwise force a valid one: prefer the schema default token.
                let pick = null;
                if (p.default) pick = groupBtns.find(b => containsAllowed(b) && flat(b.textContent).includes(flat(p.default)));
                if (!pick) pick = groupBtns.find(b => containsAllowed(b));
                if (!pick) continue;
                pick.click();
                done.push(p.title + '→' + (pick.textContent || '').trim());
            }
            return done;
        }"""


async def _enforce_schema_enum_selection(page, platform_name):
    """CORRECTIVE post-pass: for every string-`enum` schema field, guarantee the
    ACTIVE on-page selection is actually one of the allowed values.

    Why this exists (Veo 3.1 [I2V], "Validation failed for field Aspect Ratio"):
    the site renders some enum groups with DECORATED button text — Aspect Ratio
    shows `Auto` / `Landscape16:9` / `Portrait9:16`, Resolution shows `Auto` /
    `720p` / `1080p` — while the schema enum is the bare token set
    (`['16:9','9:16']`, `['720p','1080p']`). `_ensure_enum_field` binds buttons by
    EXACT text equality, so "Landscape16:9" never matches "16:9"; worse, the UI
    default (or the random sweep) can leave "Auto" active, which is NOT in the
    enum and the server rejects.

    STRICTLY CORRECTIVE — it acts ONLY on a group that contains an "Auto"-style
    EXTRA option mapping to NO allowed token (the sole case where a valid-looking
    selection can actually be out-of-enum). If every visible option in a group
    maps to an allowed token (Effect Scene hug/kiss/…, Voice, Output Format,
    Age Group baby/toddler/…), it does NOTHING — so it never overrides the random
    sweep's intended VARIETY and never fabricates a default. Matching is by
    substring (button "landscape16:9" ⊇ token "16:9"); it prefers the schema
    `default`, else any allowed token. Guards against grabbing the wrong control:
    excludes model/style pickers and long-text elements (a model card's
    description can contain a token like "Baby" and must never be clicked — that
    would drift the model). Runs after _ensure_schema_fields. No-op without a
    schema / enum groups. Never raises."""
    try:
        schemas = await _load_model_schemas(page)
        schema = (schemas or {}).get(platform_name)
        if not schema:
            return
        props = schema.get("properties") or {}
        plan = []
        for key, spec in props.items():
            if not isinstance(spec, dict):
                continue
            enum = the_enum_a_field_publishes(spec)
            # A nullable enum has no top-level "type" either — it lives on the anyOf member
            # beside the enum — so a type check that demanded "string" or nothing dropped
            # exactly the fields this reader was added to find.
            if not enum or spec.get("type") not in ("string", None):
                continue
            title = spec.get("title") or key.replace("_", " ").title()
            # THE SAME NARROWING THE CAREFUL PASS DOES, because this one runs after it and wins.
            # Sorting longest-first puts 1536profast ahead of 1536pro on Hi3D, so this failsafe
            # replaced a correct value with the single value the site quotes back when it
            # refuses — and both Hi3D models spent all three attempts on it.
            enum, _notes = the_values_worth_offering(
                RUN.model_name, platform_name, key, title, enum)
            for _n in _notes:
                print(f"  enum failsafe [{title}]: {_n}")
            # longest-token-first so a shorter allowed value can't shadow a longer
            # one during substring matching (e.g. never let "1" pre-empt "16:9").
            allowed = sorted((str(a).strip() for a in enum), key=len, reverse=True)
            default = spec.get("default")
            plan.append({
                "title": title,
                "key": key,
                "allowed": [a.lower() for a in allowed],
                "default": (str(default).strip().lower() if default not in (None, "") else None),
            })
        if not plan:
            return
        fixed = await page.evaluate(with_slot_stop(_MATCH_ENUM_OPTION_JS), plan)
        if fixed:
            print(f"  schema enum enforced (valid value): {', '.join(fixed)}")
    except Exception as e:
        print(f"  _enforce_schema_enum_selection error (non-fatal): {e}")


async def _ensure_prompt_and_required_filled(page):
    """FAILSAFE, run immediately before Create: guarantee the main prompt AND
    every Required text field on the page is non-empty, filling any empty one
    and VERIFYING by reading the value back (retrying if it didn't take).

    This is the fix for the intermittent greyed-out-Create / silent no-submit
    bug: a text field left empty (classically the prompt, cleared by an
    earlier step — model-switch reset, a randomize sweep, or a profile
    handler — and never repopulated) either disables Create or makes the
    submit a no-op with no error. Confirmed live: Boogu Image succeeded one
    run then silently no-submitted the next. Rather than hunt down every code
    path that could clear a field, this asserts the required end-state right
    before the click, which is the robust, redundant guarantee requested.

    DOM-driven (not dependent on discovered `text_fields`), so it works even
    for models that haven't been re-scanned yet: it fills whatever required
    text fields are actually on the page right now.
    """
    # Identify visible text fields that MUST be non-empty: the main prompt
    # (placeholder mentions 'prompt') and any field whose container is marked
    # "Required". Returns their indices (within the textarea list) + state.
    probe_js = with_slot_stop("""() => {
        // Visibility-only filter, deliberately matching Playwright's
        // 'textarea:visible' and the JS-fallback filter below, so the index
        // returned here lines up exactly with the element the fill targets.
        VIS_DECL
        const requiredNear = (el) => {
            let c = el;
            for (let i = 0; i < 4 && c; i++) {
                c = c.parentElement; if (!c) break;
                const leaves = Array.from(c.querySelectorAll('*'))
                    .filter(e => e.children.length === 0 && e.textContent.trim());
                if (leaves.some(e => e.textContent.trim().toLowerCase() === 'required')) return true;
            }
            return false;
        };
        // URL-shaped fields must NEVER be filled with prose by this failsafe,
        // even when the form marks them Required — a random sentence in a
        // URL field is GUARANTEED to fail server validation ("The URL for
        // your point map is invalid..."), which is strictly worse than
        // leaving an optional-in-schema field empty. Confirmed live
        // 2026-07-13 on Sam 3 (3d Objects): every earlier skip (randomize
        // sweep, secondary-textarea fill) held, but THIS failsafe runs last
        // — right before Create — and kept re-stuffing "Pointmap Url" with
        // a prompt sentence. Same shallow, length-bounded ancestor scan as
        // those other fixes (the label sits as plain text in a nearby div,
        // not in any label/heading element).
        const urlish = (el) => {
            let c = el;
            for (let i = 0; i < 4 && c; i++) {
                c = c.parentElement; if (!c) break;
                const t = (c.textContent || '').trim();
                if (t.length < 250 && /point\\s*map|\\burls?\\b/i.test(t)) return true;
            }
            return false;
        };
        const tas = Array.from(document.querySelectorAll('textarea')).filter(vis);
        return tas.map((ta, idx) => {
            const ph = ta.getAttribute('placeholder') || '';
            const isMainPrompt = /prompt/i.test(ph);
            return {
                idx,
                len: (ta.value || '').length,
                isMainPrompt,
                required: requiredNear(ta),
                mustFill: (isMainPrompt || requiredNear(ta)) && !(!isMainPrompt && urlish(ta)),
            };
        });
    }""")
    for _attempt in range(3):
        try:
            fields = await page.evaluate(probe_js)
        except Exception:
            return
        need = [f for f in fields if f["mustFill"] and f["len"] == 0]
        if not need:
            return  # everything required is already populated
        for f in need:
            text = rand_prompt(1000)
            i = f["idx"]
            filled = False
            try:
                # 'textarea:visible' so nth(i) aligns with the probe's
                # visible-only indexing (a hidden textarea would otherwise
                # shift the raw-locator index and fill the wrong field).
                ta = page.locator('textarea:visible').nth(i)
                await ta.fill(text, timeout=2500)
                filled = True
            except Exception:
                pass
            if not filled:
                # React-safe JS fallback (nativeInputValueSetter + input event)
                try:
                    await page.evaluate(with_slot_stop("""({i, text}) => {
                        const tas = Array.from(document.querySelectorAll('textarea'))
                            .filter(el => VISIBLE(el));
                        const ta = tas[i]; if (!ta) return;
                        ta.focus();
                        const setter = Object.getOwnPropertyDescriptor(
                            window.HTMLTextAreaElement.prototype, 'value').set;
                        setter.call(ta, text);
                        ta.dispatchEvent(new Event('input', { bubbles: true }));
                        ta.dispatchEvent(new Event('change', { bubbles: true }));
                    }"""), {"i": i, "text": text})
                except Exception:
                    pass
        await page.wait_for_timeout(200)
    # After the loop, a final check purely for the diagnostic log — we still
    # proceed to Create either way (Create's own enabled-state check + the
    # watcher are the backstops), but record if we couldn't fill something.
    try:
        leftover = [f for f in await page.evaluate(probe_js) if f["mustFill"] and f["len"] == 0]
        if leftover:
            print(f"    !! failsafe: {len(leftover)} required text field(s) still empty after 3 tries")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# The rest of the form: the widgets that are not plain text or a plain file input.
#
# These eleven came out of the engine last, and they are all the same kind of thing —
# put a value into one specific SHAPE of control before Create is pressed: a required
# dropdown with no default, a URL-mode image field, a first/last frame pair, a mask
# slot, an avatar preset, an optional LoRA group that has to be opened before it exists.
#
# None of them reach back into the engine. Every name they need resolves in this module
# or in a leaf below it, which is why the move is a move and not a copy with a shim.
# ---------------------------------------------------------------------------

# Verified real PNGs for "First Frame"/"Last Frame"-labeled file-upload slots
# (Veo 3.1 (First-Last-Frame) family) — live DOM inspection showed these are
# genuine file-upload inputs by default, NOT text/URL fields (the "Currently
# using file upload for first/last frame url..." text nearby just explains a
# toggle to switch modes, it isn't itself a text box). User-hosted, verified
# 2048x2048 real PNGs (2026-07-10).


# THE WHOLE OF THE LENGTH TRIM, named rather than inline. It outgrew the 71-line ceiling
# when the word cap arrived beside the character cap, and the project's rule is that a
# function does not carry a program of this size in its body.
_TRIM_TEXT_TO_LIMITS_JS = """({limits, words, mins, filler}) => {
    const setter = t => Object.getOwnPropertyDescriptor(
        (t.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement : window.HTMLInputElement).prototype, 'value').set;
    const nearLabel = el => {
        // STOP AT THIS FIELD'S OWN BOUNDARY. The climb used to run five ancestors
        // unconditionally, and querySelector from a shared ancestor returns the
        // FIRST matching label in the whole subtree — so on a two-field form every
        // box's "label" contained every other box's label. Measured 2026-08-26 on a
        // stand-in of the real markup: the prompt box read as
        // "prompt reference name reference name", so a cap belonging to the
        // reference name trimmed the PROMPT to 23 characters. That is the file-slot
        // sibling-bleed bug in a second place, and the same cure: the instant an
        // ancestor holds more than one control, we have walked out of this field's
        // own container and nothing beyond it describes this field.
        let p = el, out = '';
        for (let i = 0; i < 5 && p; i++) {
            if (i && p.querySelectorAll &&
                p.querySelectorAll('textarea, input[type=text], input:not([type])').length > 1)
                break;
            out += ' ' + (p.getAttribute && (p.getAttribute('aria-label') || '') || '');
            const h = p.querySelector && p.querySelector('h1,h2,h3,h4,label,[class*="label" i]');
            if (h) out += ' ' + (h.textContent || '');
            p = p.parentElement;
        }
        return (out + ' ' + (el.placeholder || '')).toLowerCase();
    };
    const fields = Array.from(document.querySelectorAll('textarea, input[type=text], input:not([type])'))
        .filter(el => VISIBLE(el) && (el.value || '').length > 0);
    let cut = 0;
    for (const el of fields) {
        const lab = nearLabel(el);
        // find the tightest matching limit for this field's label
        let lim = null;
        for (const [k, v] of Object.entries(limits)) {
            // THE SITE'S WORDS AND THE FORM'S WORDS ARE NOT THE SAME WORDS. A cap
            // read from a refusal is keyed on the sentence's phrasing — "The image
            // reference name is too long" — while the box is labelled "Reference
            // Name", so a plain contains() misses the very fact the site just
            // handed us (Pixverse c1, 2026-08-25). Dropping the leading generic
            // qualifier and trying again matches what a person would match, and
            // still refuses anything shorter than four characters, which is where
            // accidental matches live.
            // ONE qualifier, not every one it can find: a repeated strip took
            // "image reference name" down to "name", which is contained in half
            // the labels on a form and trimmed a prompt to 23 characters in
            // testing. One pass leaves "reference name", which is the field.
            const bare = k.replace(
                /^(?:the|your|a|an|input|output|source|target|image|video|audio) +/, '');
            if (lab.includes(k) || (bare.length >= 6 && bare !== k && lab.includes(bare)))
                lim = (lim === null ? v : Math.min(lim, v));
        }
        // THE WORD CAP, WHERE THE SITE COUNTED WORDS. Matched the same way as the
        // character cap, and applied first because it is the rule as stated: 192
        // characters (the x6 estimate of "32 words or less") can hold far more than
        // 32 short words, which is how Bria - Eraser (Text) kept failing on the very
        // sentence the app had already parsed.
        let wlim = null;
        for (const [k, v] of Object.entries(words || {})) {
            const bare = k.replace(
                /^(?:the|your|a|an|input|output|source|target|image|video|audio) +/, '');
            if (lab.includes(k) || (bare.length >= 6 && bare !== k && lab.includes(bare)))
                wlim = (wlim === null ? v : Math.min(wlim, v));
        }
        if (wlim !== null) {
            const ws = (el.value || '').trim().split(/\\s+/).filter(Boolean);
            if (ws.length > wlim) {
                const s2 = setter(el);
                s2.call(el, ws.slice(0, wlim).join(' '));
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
                cut++;
            }
        }
        // AND THE FLOOR, WHICH IS THE SAME SENTENCE READ THE OTHER WAY. Mirage - Avatar X's
        // required `script` is described "Use 50 to 1,500 characters"; only the ceiling was ever
        // enforced, the app does not classify that field as speech, and a short generic value
        // went in. The site answered "Invalid form configuration / Validation failed for field
        // 'Script'" and named nothing else, so three attempts sent three short values.
        //
        // Padded rather than regenerated, so whatever the fill chose on purpose is kept and only
        // extended — and never past a ceiling that applies to the same box.
        let mn = null;
        for (const [k, v] of Object.entries(mins || {})) {
            const bare = k.replace(
                /^(?:the|your|a|an|input|output|source|target|image|video|audio) +/, '');
            if (lab.includes(k) || (bare.length >= 6 && bare !== k && lab.includes(bare)))
                mn = (mn === null ? v : Math.max(mn, v));
        }
        if (mn !== null && filler) {
            let grown = el.value || '';
            while (grown.length < mn) {
                const next = (grown + ' ' + filler).trim();
                if (next.length <= grown.length) break;      // never spin on an empty filler
                grown = next;
            }
            if (lim !== null && grown.length > lim) grown = grown.slice(0, lim).trim();
            if (grown !== (el.value || '')) {
                const s3 = setter(el);
                s3.call(el, grown);
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
                cut++;
            }
        }
        if (lim === null) continue;
        const val = el.value || '';
        if (val.length <= lim) continue;
        let cutTo = val.slice(0, lim);
        const sp = cutTo.lastIndexOf(' ');
        if (sp > Math.floor(lim * 0.6)) cutTo = cutTo.slice(0, sp);   // word boundary
        const s = setter(el);
        s.call(el, cutTo.trim());
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        cut++;
    }
    return cut;
}"""


async def _apply_text_limits_before_create(page, model_name: str, platform_name: str = None):
    """PROACTIVE: for every text field whose tooltip stated a length limit
    ("Max 2500 characters"), truncate its current content to fit BEFORE Create —
    so we never submit an over-long prompt and hit "your message is too long".
    Matches a limit's field label to the on-page textarea/input by its own
    nearby label/placeholder; the 'prompt' limit also applies to the main prompt
    textarea. Truncates at a word boundary. No-op when nothing is over-limit."""
    limits = _text_limits_for_model(model_name, platform_name)
    words = _word_limits_for_model(model_name, platform_name)
    mins = _text_minimums_for_model(model_name, platform_name)
    if not limits and not words and not mins:
        return
    # A spoken sentence, because the only fields that state a floor are the ones that are read
    # aloud — and plain ASCII, because a field that rejects a short value is not the place to
    # discover what a site does with typographic punctuation.
    filler = "This is a short spoken introduction recorded for testing purposes." if mins else ""
    try:
        n = await page.evaluate(with_slot_stop(_TRIM_TEXT_TO_LIMITS_JS),
                                   {"limits": limits, "words": words,
                                    "mins": mins, "filler": filler})
        if n:
            print(f"  text-limit: adjusted {n} field(s) to the length(s) the site published")
    except Exception as _e:
        print(f"  text-limit apply error (non-fatal): {_e}")





# ---------------------------------------------------------------------------------------------
# FILLING THE FFMPEG FORM — a JavaScript program, not Python.
#
# These models take several linked fields at once (inputs, an operation, its own options), and
# choosing the operation re-renders the rest — so it is one pass or the fields written first
# are gone before the last is reached.
# ---------------------------------------------------------------------------------------------






async def _ensure_schema_fields(page, platform_name):
    """API-guided guarantee that every enum (choice) field for THIS model is
    populated in the UI. Iterates the model's inputSchema enum fields and ensures
    each labeled control has a valid value. Silent no-op when the schema is
    unavailable or the model has no enum fields."""
    schemas = await _load_model_schemas(page)
    schema = (schemas or {}).get(platform_name)
    if not schema:
        return
    props = schema.get("properties") or {}
    filled = []
    for key, spec in props.items():
        if not isinstance(spec, dict):
            continue
        enum = the_enum_a_field_publishes(spec)
        # String choice fields only — numeric enums are handled as sliders/number
        # inputs by _randomize_remaining_elements; booleans are toggles it flips.
        if not enum or spec.get("type") not in ("string", None):
            continue
        # The heading the page shows, falling back to the published title — _ensure_enum_field
        # below matches a control by this string, and the two differ on 600 fields.
        title = (the_label_the_site_shows_for(platform_name or RUN.model_name, key)
                 or spec.get("title") or key.replace("_", " ").title())
        # WHAT THE SITE HAS ALREADY REFUSED FOR THIS MODEL IS NOT AN OPTION.
        #
        # A published enum can list a value the server will not take: Ideogram v3
        # (Transparent) advertises FLASH for Rendering Speed and answers "not valid, please
        # select one of 'TURBO', 'BALANCED', or 'QUALITY'". Nothing here can know that in
        # advance — the schema is the only description of the field there is — but once the
        # site has said it, offering FLASH again spends an attempt on a known answer.
        _published = list(enum)      # kept: narrowing hides the value the control is SHOWING
        enum, _notes = the_values_worth_offering(
            RUN.model_name, platform_name, key, title, enum)
        for _n in _notes:
            print(f"  enum [{title}]: {_n}")
        # Both narrowings — what this server has actually accepted, and what a PARTNER field
        # decides is legal at all — live in the_values_worth_offering, because the failsafe
        # pass that runs after this one needs exactly the same two and used to have neither.
        state = await _ensure_enum_field(page, title, enum, key=key, published=_published)
        # 'already' means the control ALREADY holds a valid value — nothing to do, and a
        # success. Leaving it out of this list made every correctly-set required field shout
        # "could not be set", which sent me chasing a Voice bug that did not exist. A state
        # that means "fine" must never be reported as a failure.
        if state in ("clicked", "selected", "picked", "already"):
            if state != "already":
                filled.append(title)
            continue
        # A REQUIRED choice field that we did not manage to set is a silent, total failure of
        # the generation, so it must never pass quietly.
        #
        # This is exactly how AI Avatar wasted a whole afternoon. `voice` is required, has
        # twenty options, and the run presses the site's own Reset button before filling —
        # which clears it. With no voice the server generates no speech, so it reports "the
        # audio is too short" no matter how much text is typed or how few frames are asked
        # for. The word "voice" did not appear once in the run log, because this branch used
        # to say nothing at all unless it succeeded.
        if key in (schema.get("required") or []):
            forced = await _force_required_enum(page, title, enum)
            if forced:
                filled.append(f"{title} (found by its options, not its label)")
            else:
                print(f"  ⚠️  REQUIRED choice field '{title}' could not be set "
                      f"(state: {state}) — the generation will likely fail. "
                      f"Allowed: {', '.join(str(a) for a in list(enum)[:6])}"
                      f"{'…' if len(enum) > 6 else ''}")
    if filled:
        print(f"  schema fields ensured: {', '.join(filled)}")

async def _force_required_enum(page, title, allowed):
    """Last resort for a required choice field: find the control by its OPTIONS, not its label.

    Same trick that finally fixed the frame-count slider — identify the control by something
    only it can have. Here that is the option list: open each dropdown that has no value yet
    and see whether what it offers matches the values this field accepts. A dropdown offering
    "Aria / Roger / Sarah …" is the Voice field whatever its label says, or even if it has none.
    """
    wanted = {str(a).strip().lower() for a in allowed}
    try:
        for _attempt in range(6):
            opened = await page.evaluate(with_slot_stop(r"""(args) => {
                const {wanted, skip} = args
                const vis = el => el && VISIBLE(el) && !el.disabled
                const norm = s => (s || '').trim().toLowerCase()
                // Triggers that look unset: a dropdown showing a placeholder, a dash, or
                // nothing. A trigger already showing an allowed value is left alone.
                const trig = [...document.querySelectorAll(
                    'button, [role=combobox], [aria-haspopup=listbox], select')].filter(vis)
                let n = 0
                for (const t of trig) {
                    if (t.hasAttribute('data-otoy-enum-tried')) continue
                    if (n++ < skip) continue
                    const txt = norm(t.textContent)
                    if (wanted.includes(txt)) return {already: txt}
                    // Never touch the model picker or account UI.
                    if (/selected model|click to change|credits|sign(ed)? in/i.test(t.textContent || '')) continue
                    if (t.tagName === 'SELECT') {
                        const opt = [...t.options].find(o => wanted.includes(norm(o.textContent))
                                                          || wanted.includes(norm(o.value)))
                        if (opt) {
                            t.value = opt.value
                            t.dispatchEvent(new Event('change', {bubbles: true}))
                            return {set: opt.textContent.trim()}
                        }
                        continue
                    }
                    t.setAttribute('data-otoy-enum-tried', '1')
                    const r = t.getBoundingClientRect()
                    return {open: {x: r.x + r.width / 2, y: r.y + r.height / 2}}
                }
                return null
            }"""), {"wanted": sorted(wanted), "skip": 0})
            if not opened:
                return False
            if opened.get("already") or opened.get("set"):
                return True
            pt = opened["open"]
            await page.mouse.click(pt["x"], pt["y"])      # real click; JS clicks are swallowed
            await page.wait_for_timeout(220)
            hit = await page.evaluate(with_slot_stop(r"""(wanted) => {
                const norm = s => (s || '').trim().toLowerCase()
                const opts = [...document.querySelectorAll('[role=option], li, [data-radix-collection-item]')]
                    .filter(o => VISIBLE(o))
                const match = opts.filter(o => wanted.includes(norm(o.textContent)))
                if (!match.length) return null
                const pick = match[Math.floor(Math.random() * match.length)]
                const r = pick.getBoundingClientRect()
                return {label: pick.textContent.trim(), x: r.x + r.width / 2, y: r.y + r.height / 2}
            }"""), sorted(wanted))
            if hit:
                await page.mouse.click(hit["x"], hit["y"])
                await page.wait_for_timeout(180)
                print(f"    '{title}' set to '{hit['label']}' (matched by its options)")
                return True
            await page.keyboard.press("Escape")          # wrong dropdown — close and move on
            await page.wait_for_timeout(120)
        return False
    except Exception as _e:
        print(f"    could not force '{title}': {str(_e)[:90]}")
        return False
    finally:
        try:
            await page.evaluate("""() => document.querySelectorAll('[data-otoy-enum-tried]')"""
                                """.forEach(e => e.removeAttribute('data-otoy-enum-tried'))""")
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────────────
# A MEDIA URL MUST BE THE KIND OF THING ITS FIELD ASKS FOR
#
# The site says this plainly when we get it wrong — "Invalid content type: image/png.
# Expected: video/" — and in the run of 2026-08-25 it said it four times: three FFMpeg
# models handed an image where the schema's own words are "URL of the video file to use as
# the video track", and LTX v2 [I2V] handed a .flac where an image belongs. Every one of
# those was OUR mistake, and every one was knowable before Create was ever pressed: the
# field says what it wants and the URL says what it is.
#
# So this is a pre-Create sweep, in the same family as _replace_ghost_prefill: it reads the
# form as it stands, compares each media URL against the field holding it, and swaps in one
# from the right pool when they disagree. It never touches a value it cannot classify —
# an unknown extension or an unlabelled box is left exactly as it is.
_URL_FIELDS_ON_FORM_JS = with_slot_stop(r"""() => {
    VIS_DECL
    // Every visible box that is holding something URL-shaped, with the evidence needed to
    // say what KIND of media that box is asking for: its own label, its placeholder, and
    // the value of the nearest preceding 'video'/'audio' box (the FFMpeg timeline forms
    // name each track's type in a box of its own, above that track's file field).
    const out = [];
    const all = Array.from(document.querySelectorAll(
        'textarea,input[type=text],input[type=url],input:not([type])'));
    // THE LABEL THAT COMES BEFORE THIS BOX, not the first one inside some ancestor.
    //
    // The ancestor walk this replaces asked `p.querySelector('.generation-field-label')`,
    // and querySelector returns the first match in the whole subtree — so the moment two
    // fields share a container, every one of them reads the FIRST field's label. Caught
    // on 2026-08-26 by driving the link heal on a two-box form: the box labelled "Audio
    // URL", holding an .mp3, was reported as an image field and would have been handed a
    // JPG. That is exactly the shape of FFMpeg Merge audio-video's failure, and the same
    // sibling-bleed this project has been bitten by in the slot pickers.
    //
    // Reading order is what a person uses and it cannot bleed: a field's label is the last
    // label above it. Works in a flat container and a deeply nested one alike.
    const labs = Array.from(document.querySelectorAll(
        '.generation-field-label,h1,h2,h3,h4,label')).filter(vis);
    const labelBefore = (el) => {
        let best = '';
        for (const L of labs) {
            if (!(L.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
            if (L.contains(el)) continue;      // a <label> wrapping the box is not "before" it
            const t = (L.textContent || '').trim();
            if (t && t.length < 60) best = t;
        }
        return best;
    };
    let trackType = '';
    all.forEach((el, i) => {
        if (!vis(el)) return;
        const v = (el.value || '').trim();
        if (v === 'video' || v === 'audio' || v === 'image') { trackType = v; return; }
        if (!/^https?:\/\//i.test(v)) return;
        // A LORA PATH IS NOT A PICTURE BOX. Skipped HERE, in the one reader, because all
        // three link-fixing sweeps read this list and none of them knew what a LoRA was —
        // see HOLDS_WEIGHTS in oa_slot_boundary for what it cost.
        if (HOLDS_WEIGHTS(el)) return;
        let label = labelBefore(el);
        if (!label) {
            // A <label for=...> that wraps or follows its control is the one shape reading
            // order gets wrong, so the ancestor walk stays as the fallback it should
            // always have been.
            let p = el.parentElement;
            for (let d = 0; d < 6 && p; d++, p = p.parentElement) {
                const h = p.querySelector('.generation-field-label,h1,h2,h3,h4,label');
                if (h) { const t = (h.textContent || '').trim();
                         if (t && t.length < 60) { label = t; break; } }
            }
        }
        out.push({i, value: v, label, placeholder: (el.placeholder || '').trim(),
                  trackType});
    });
    return out;
}""")

_SET_URL_FIELDS_JS = r"""(fixes) => {
    let n = 0;
    const all = Array.from(document.querySelectorAll(
        'textarea,input[type=text],input[type=url],input:not([type])'));
    for (const f of fixes) {
        const el = all[f.i];
        if (!el) continue;
        const proto = el.tagName === 'TEXTAREA'
            ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
        el.focus();
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, f.url);
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        el.blur();
        n++;
    }
    return n;
}"""

_ADD_ROW_JS = r"""(want) => {
    VIS_DECL
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const target = norm(want);
    const b = Array.from(document.querySelectorAll('button[aria-label^="Add another "]'))
        .filter(vis)
        .find(x => norm((x.getAttribute('aria-label') || '').slice('Add another '.length))
                   === target);
    if (!b) return null;
    b.scrollIntoView({block: 'center'});
    const r = b.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    return {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2)};
}"""

_FILL_ROW_BY_PATH_JS = r"""({field, values}) => {
    VIS_DECL
    // The site names each sub-field by its own schema path — "box_prompts[0].x_min" — so a
    // row of an object array can be filled key by key with no guessing about labels.
    const boxes = Array.from(document.querySelectorAll(
        'input[type=number],input[type=text],textarea')).filter(vis);
    let n = 0;
    for (const el of boxes) {
        const aria = el.getAttribute('aria-label') || '';
        const m = new RegExp('^' + field + '\\[\\d+\\]\\.(\\w+)').exec(aria);
        if (!m) continue;
        const key = m[1];
        if (!(key in values)) continue;
        const proto = el.tagName === 'TEXTAREA'
            ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
        el.focus();
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, String(values[key]));
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        el.blur();
        n++;
    }
    return n;
}"""


async def add_a_group_row_and_fill_it(page, field, title, example):
    """Open a repeating group that has no row, and fill that row from the site's example.

    WHY A GROUP CAN BE MISSING ENTIRELY. fill_missing_required_groups adds a row only for a
    group the site marks Required, which is right — auto-adding an optional one once caused
    "Validation failed for field Addons" on a paid upgrade. But a group can be optional on
    its own and still be the answer to an either/or:

        SAM 2 (Seg): "To proceed, please provide either a text prompt describing what to
        segment or define specific areas in the video using box prompts."

    `box_prompts` is not in that model's required list, so no row was ever created and the
    only half of the choice we could satisfy was the text one — which the site was already
    refusing. Pressing "Add another Box Prompts" produces five number fields, every one
    defaulting to 0: a box of zero area, which is no answer either.

    THE SUB-FIELDS NAME THEMSELVES. Each carries its own schema path as its accessible name
    — "box_prompts[0].x_min" — so the example object can be applied key by key with nothing
    inferred from labels. Returns how many were filled; 0 means nothing was found and the
    caller should say so rather than assume."""
    if not isinstance(example, dict) or not example:
        return 0
    try:
        # Only add a row when there is none, or a retry would stack empty rows on a form.
        already = await page.evaluate(
            r"""(f) => Array.from(document.querySelectorAll('input,textarea'))
                    .some(e => new RegExp('^' + f + '\\[\\d+\\]\\.').test(
                        e.getAttribute('aria-label') || ''))""", field)
        if not already:
            where = await page.evaluate(with_slot_stop(_ADD_ROW_JS), title)
            if not where:
                return 0
            # A real pointer, for the same reason as every other button on this site.
            await page.mouse.click(float(where["x"]), float(where["y"]))
            await page.wait_for_timeout(900)
        return int(await page.evaluate(with_slot_stop(_FILL_ROW_BY_PATH_JS),
                                       {"field": field, "values": example}) or 0)
    except Exception as _e:
        print(f"  group row: could not open or fill {title!r} ({str(_e)[:60]})")
        return 0


async def set_the_box_under_the_label(page, label_text, value, loose=False):
    """Type `value` into the text-like control sitting under `label_text`. True if it landed.

    `loose` accepts a label that CONTAINS the wanted word rather than one that equals it,
    which is what a rejection's own noun needs: "The sync mode you entered isn't valid"
    yields the subject 'mode', and the control is labelled "Sync Mode". Exact matching is
    tried first either way, so a form with both a "Mode" and a "Sync Mode" still gets the
    one that was actually named.

    THE SAME WAY OF FINDING A FIELD AS THE READER ABOVE, which is the point of it being
    here rather than another matcher somewhere else. `_set_enum_field` identifies a control
    by its own and its ANCESTORS' text, which is right for a dropdown inside a labelled
    block and wrong for a label that is a plain sibling — a shape the site does use, and one
    that made the conditional-requirement heal report "no control named 'target pose' is on
    this form" about a form that had exactly that.

    Reading order settles it: a field's label is the last label above it. Matching ignores
    case, spaces and punctuation, so the schema's `target_pose` finds a label reading
    "Target Pose"."""
    return bool(await page.evaluate(with_slot_stop(r"""({want, value, loose}) => {
        VIS_DECL
        const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
        const target = norm(want);
        if (!target) return false;
        const labs = Array.from(document.querySelectorAll(
            '.generation-field-label,h1,h2,h3,h4,label')).filter(vis);
        const boxes = Array.from(document.querySelectorAll(
            'textarea,input[type=text],input[type=url],input[type=number],input:not([type])'))
            .filter(vis);
        const labelOfBox = (el) => {
            let mine = '';
            for (const L of labs) {
                if (!(L.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
                if (L.contains(el)) continue;
                const t = (L.textContent || '').trim();
                if (t && t.length < 60) mine = t;
            }
            return mine;
        };
        // EXACT FIRST, ALWAYS. A form with both a "Mode" and a "Sync Mode" must give the
        // named one to a message that named it, so the loose pass only runs when nothing
        // matched exactly.
        let hit = boxes.find(el => norm(labelOfBox(el)) === target);
        if (!hit && loose) hit = boxes.find(el => norm(labelOfBox(el)).includes(target));
        for (const el of (hit ? [hit] : [])) {
            const proto = el.tagName === 'TEXTAREA'
                ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
            el.focus();
            Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, String(value));
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new Event('change', {bubbles: true}));
            el.blur();
            return true;
        }
        return false;
    }"""), {"want": label_text, "value": value, "loose": bool(loose)}))


_FAMILY_WORDS = {
    # FONT FIRST, because it is the narrowest and the others would swallow it: Ideogram v3
    # (Layerize Text)'s "Font File H1 Url" contains "file" and would read as an image on the
    # placeholder rule. It will not enable Create until four of these are filled and its schema
    # publishes an example for none of them, so the model could not be run at all.
    'font': ('font', 'typeface'),
    'video': ('video', 'clip', 'footage', 'movie'),
    'audio': ('audio', 'sound', 'music', 'voice', 'speech', 'song'),
    'image': ('image', 'picture', 'photo', 'frame', 'mask', 'garment', 'logo'),
}


def _family_a_field_is_asking_for(label, placeholder, schema_keys, track_type):
    """What KIND of media does this box want? image/video/audio, or None when nothing says.

    Evidence in order of how directly it comes from the site: the model's own schema key
    for a field of that name (video_url is not a matter of opinion), then the visible
    label, then the placeholder's example URL. A track type is deliberately NOT used —
    on the FFMpeg timeline a track named 'video' has been measured wanting images once and
    videos once, so it is learned per model instead (see expected_media_for).
    """
    lab = (label or '').strip().lower()
    # A BOX THAT PUBLISHES NAMED ANSWERS IS NOT ASKING FOR A FILE, whatever its label says.
    #
    # This function claims a field by the words in its name, and "font" is one of them — which
    # is right for Ideogram v3 (Layerize Text)'s four Font File Url fields and wrong for Auto
    # caption's `txt_font`, whose own tooltip lists five font NAMES and mentions a .ttf link
    # only as an alternative. The link went in, and the site said "We couldn't download the
    # font you selected. Please check that the font path is correct and try again."
    #
    # Asked first, because it is the site's own words about this exact field and everything
    # below it is inference from a label.
    if the_names_a_field_offers(RUN.platform_name or RUN.model_name, label or ''):
        return None
    for key in (schema_keys or ()):
        k = key.lower()
        base = k.replace('_url', '').replace('_file', '').replace('_', ' ').strip()
        if base and (base == lab or (lab and base in lab)):
            for fam, words in _FAMILY_WORDS.items():
                if any(w in k for w in words):
                    return fam
    for fam, words in _FAMILY_WORDS.items():
        if any(w in lab for w in words):
            return fam
    ph = (placeholder or '').lower()
    for fam in _FAMILY_WORDS:
        if any(('.' + e) in ph for e in _EXTS_BY_FAMILY[fam]):
            return fam
    return None


_EXTS_BY_FAMILY = {
    'font': ('ttf', 'otf', 'woff', 'woff2'),
    'image': ('jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'avif', 'heic', 'tiff', 'svg'),
    'video': ('mp4', 'mov', 'webm', 'm4v', 'avi', 'mkv'),
    'audio': ('mp3', 'wav', 'ogg', 'm4a', 'flac', 'aiff', 'aac'),
}


def _family_of_url(url):
    """image/video/audio from the URL's own extension, or None when it does not say."""
    tail = str(url or '').split('?')[0].split('#')[0].rsplit('/', 1)[-1].lower()
    if '.' not in tail:
        return None
    ext = tail.rsplit('.', 1)[-1]
    for fam, exts in _EXTS_BY_FAMILY.items():
        if ext in exts:
            return fam
    return None


def _schema_example_url(props, label, family):
    """A URL the SITE publishes as an example for this field, of the right kind, or None.

    Preferred over our own hosted pool because it is the site describing what belongs in
    its own field: public, reachable by its backend, and served with a real content type.
    Ours is on raw.githubusercontent.com, which hands an .mp4 over as
    application/octet-stream — which the FFMpeg family rejects by name.
    """
    want = (label or "").strip().lower()
    for key, spec in (props or {}).items():
        if not isinstance(spec, dict):
            continue
        title = str(spec.get("title") or key.replace("_", " ")).strip().lower()
        base = key.replace("_url", "").replace("_", " ").strip().lower()
        if want and not (title == want or base == want or (base and base in want)):
            continue
        for ex in (spec.get("examples") or []):
            if isinstance(ex, str) and ex.startswith("http") and _family_of_url(ex) == family:
                return ex
    # No field matched by name: any example of the right KIND on this model is still the
    # site's own file, and better than a link its backend may refuse.
    for spec in (props or {}).values():
        if not isinstance(spec, dict):
            continue
        for ex in (spec.get("examples") or []):
            if isinstance(ex, str) and ex.startswith("http") and _family_of_url(ex) == family:
                return ex
    return None


async def media_urls_must_match_their_fields(page, platform_name=None):
    """Swap any media URL sitting in a field that wants a different kind. Count of swaps.

    Called just before Create. Never raises — a form it cannot read is a form it leaves
    alone, which is the same outcome as not having run at all.
    """
    try:
        boxes = await page.evaluate(_URL_FIELDS_ON_FORM_JS)
    except Exception:
        return 0
    if not boxes:
        return 0
    try:
        _sc = schema_for(platform_name or RUN.platform_name or RUN.model_name) or {}
        _props = (_sc.get("properties") or {})
        _keys = list(_props.keys())
    except Exception:
        _keys, _props = [], {}
    fixes, said = [], []
    for b in boxes:
        want = _family_a_field_is_asking_for(b.get("label"), b.get("placeholder"),
                                             _keys, b.get("trackType"))
        got = _family_of_url(b.get("value"))
        if not want or not got or want == got:
            continue
        # THE SITE'S OWN EXAMPLE FIRST, our pool second. Measured live on 2026-08-26, while
        # this very guard was being verified: it correctly swapped an image for a video on
        # FFMpeg Compose and Extract frame, and the site then answered "Invalid content
        # type: application/octet-stream. Expected: video/" — because our hosted pool is on
        # raw.githubusercontent.com, which serves an .mp4 as a generic binary. The schema's
        # own example for that same field is a public, correctly-typed media URL. When the
        # site publishes an example of what belongs in a field, that is the best possible
        # answer to "what should be in this field".
        _url = _schema_example_url(_props, b.get("label"), want) or None
        if not _url:
            # A DRAW THAT ANSWERS, not just a draw. The pools carry the site's own published
            # examples now — hundreds of them, gathered from schemas written over years — and
            # a list that size has dead entries: the pool suite probes every one and found 39
            # gone on 2026-08-26. Pasting a dead link produces exactly the failure this guard
            # exists to prevent, so the pick is verified before it is used.
            _url = await a_hosted_url_that_works(page, want)
            if not _url:
                continue
        fixes.append({"i": b["i"], "url": _url})
        said.append(f"{(b.get('label') or 'a URL box')!r} wants {want} but held {got}")
    if not fixes:
        return 0
    try:
        n = await page.evaluate(_SET_URL_FIELDS_JS, fixes)
    except Exception:
        return 0
    if n:
        print(f"  pre-create: fixed {n} media URL(s) that did not match their field — "
              + "; ".join(said[:3])
              + ("…" if len(said) > 3 else "")
              + " (the site answers 'Invalid content type' to exactly this)")
    return n
