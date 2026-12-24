"""The edit-verification round: every model that succeeded, run again through its Edit form.

WHY IT IS ITS OWN FILE. It is a whole phase — its own queue, its own browser, its own retry drain,
its own finish and its own Slack report — and it lived inside a 5,905-line module alongside the
main run loop, confirmation, self-repair, sign-in and profile dispatch. A ratchet on function
length could not see that; the module ratchet added on 13 August could, and this is the first cut
it asked for. 1,041 lines.

HOW IT REACHES BACK, AND WHY IT IS ONE IMPORT RATHER THAN SIXTEEN. This code needs sixteen things
that stay in the main module — the run flags, the sign-in check, the timeout table, the Slack
report, five constants. Importing those by name would take a copy at import time, and a copy of
anything the run varies is the precise failure that oa_current_model.py and oa_phase.py exist to
prevent: the copy stops tracking the original and nothing errors.

So the parent is imported as a MODULE and every reference is an attribute lookup — `_oa.thing` —
resolved at call time, every time. It cannot go stale. It is also a real import cycle, and that is
declared rather than hidden: the cycle is safe only because nothing here touches `_oa` while the
module is being loaded, and it would stop being safe the moment something did.

WHAT THIS ROUND IS FOR. A model that submitted successfully is not proof its Edit form works, and
the Edit form is a different set of fields with different rules. Running the confirmed successes
back through it doubles a run's credits, which is why it is a switch rather than the default.
"""
# THE STANDARD LIBRARY IS IMPORTED HERE, everything else comes through the parent. Routing these
# through `_oa` as well would work — they are attributes of its namespace like anything else — and
# would turn `time.time()` into `time.time()`, which is absurd to read and breaks every check
# that looks for a literal line of code. Three suites failed on exactly that before this.
import asyncio
from oa_slot_boundary import with_slot_stop
import json
import os
import random
import time
from datetime import datetime

import sys as _sys
from oa_cancel import _sleep_unless_stopped
# The one definition of "counts as a success" — a leaf, imported by name on purpose (the engine
# is reached through sys.modules below, but a verdict predicate is not the engine's to own).
from oa_verdicts import is_a_confirmed_success, is_unconfirmed

# THE PROFILE THIS ROUND OPENS, named rather than computed at the point of use.
#
# It was spelled out inline, which meant nothing could point it anywhere else — so the
# suite covering this round waited on the REAL browser profile, and during a full sweep
# something else held it. The suite hung for its whole 180-second timeout and was reported
# as a failure, while passing perfectly when run on its own. A suite that only passes when
# nothing else is running is one everybody learns to ignore.
#
# scan_models and auto_trainer already name theirs; this one now does too.
_PROFILE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser_profile")


class _Engine:
    """The engine module, resolved when it is USED rather than imported.

    THIS SHAPE EXISTS BECAUSE THE OBVIOUS ONE BROKE THE APP. The first version of this file said
    `import otoy_automation as _oa`, which is a circular import — and it survived every test and
    then failed the moment the app tried to start, because a test IMPORTS the engine and the server
    RUNS it, and those are not the same thing.

    Run as a program, the engine's module is called `__main__`. So `import otoy_automation` did not
    find it; it started loading a SECOND copy of the same file, which asked for this module back
    while this module was still half-built. ImportError, the child process died on the spot, and
    the app sat on "Starting…" forever with nothing to report. Seventy suites green on code that
    could not start.

    Looking the engine up in sys.modules instead fixes it completely, and by removing the cycle
    rather than tiptoeing around it: nothing is imported, so there is no second copy and no
    half-built module to race. `otoy_automation` is preferred when it exists, `__main__` is the
    answer when the engine is the program being run, and either way it is the SAME object the run
    is using — which is the property that matters, because a second copy of the run's state would
    be a far quieter bug than an ImportError.
    """
    __slots__ = ()

    def __getattr__(self, name):
        mod = _sys.modules.get("otoy_automation") or _sys.modules.get("__main__")
        return getattr(mod, name)


# ONLY THE ENGINE'S OWN STATE goes through this. Twenty-two calls used to fetch `os`, `time`
# and `async_playwright` through it — the standard library and a third-party symbol, borrowed
# from the engine's namespace for no reason. Each one widened the surface the engine has to
# keep exporting and was invisible to go-to-definition, which is the whole complaint about
# this proxy. They are ordinary imports now.
#
# EXCEPT ONE, AND IT IS NOT AN EXCEPTION SO MUCH AS THE POINT. `async_playwright` still
# resolves through here, because the edit round's whole behavioural suite works by
# rebinding that name on the engine and running the REAL function against a fake browser
# factory — no site, no login, no credits, in under a second. Resolving it at call time is
# the seam that makes that possible. I imported it directly during the cleanup above,
# calling it a third-party symbol borrowed for no reason; it had a reason, and the suite
# then tried to launch a real browser and died on the driver connection.
_oa = _Engine()


def load_edit_test_queue():
    """Reads edit_test_queue.json — {"models": [{"name","type","platform_name"}, ...]}
    written by server.py's POST /api/run-edit-test handler. Deliberately just
    name/type/platform_name per entry: run_edit_test() never needs url_path,
    profile, or settings (it doesn't navigate to the model's own generation
    page or go through run_profile()/profile_generic() — see run_edit_test()'s
    docstring for why)."""
    if os.path.exists(_oa.EDIT_TEST_QUEUE_FILE):
        try:
            with open(_oa.EDIT_TEST_QUEUE_FILE, encoding="utf-8") as f:
                raw = json.load(f).get("models", [])
        except Exception:
            return []
        # Normalise here rather than trusting the writer. There are now two
        # writers (the API handler and run_scheduled.py's edit round), and the
        # second one wrote plain name STRINGS, which killed the whole round on
        # its first model with "string indices must be integers" — the round
        # launched, opened a browser, generated nothing, and reported nothing,
        # which looked from the outside like the feature never triggered.
        # A string entry carries a name and nothing else, so that's what it becomes.
        out = []
        for entry in raw:
            if isinstance(entry, str):
                out.append({"name": entry, "type": "T2I"})
            elif isinstance(entry, dict) and entry.get("name"):
                out.append(entry)
        return out
    return []


# FINDING ONE GENERATION'S ROW ON /history, as a named program rather than seventy
# lines inside a function. A row is whatever CONTAINS an Edit pencil — see inside.
_FIND_EDIT_ROW_JS = r"""({name, category, genId}) => {
    const norm = s => (s || '').trim().toLowerCase().replace(/[\s_\-]+/g, '');
    const wantCat = norm(category);
    const coordsFor = (r, matchedBy) => {
        r.scrollIntoView({block: 'center'});
        const pencil = r.querySelector('button[aria-label="Edit generation"]');
        if (!pencil) return {rowFound: true, coords: null, matchedBy};   // row present, pencil not yet
        const rect = pencil.getBoundingClientRect();
        return {rowFound: true, coords: {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2}, matchedBy};
    };
    // THE HISTORY IS NOT A TABLE ANY MORE, and this asked for 'tbody tr'.
    //
    // Measured live 2026-09-05, the free half of the Edit Verification plan: the page
    // carries TWELVE controls labelled "Edit generation" and zero table rows, so every
    // row-match found nothing while the buttons it wanted were in plain sight. That is
    // why the read-only half was never confirmed and the feature stayed sealed.
    //
    // A row is whatever CONTAINS a pencil, so the pencils are what it starts from — that
    // holds whether the site renders a table, a list or a grid of cards. Falls back to
    // the old selector where a table really is present, since nothing says it cannot come
    // back and one shape does not need to exclude the other.
    const pencils = Array.from(document.querySelectorAll('[aria-label="Edit generation"]'))
        .filter(b => VISIBLE(b));
    const rowOf = b => {
        let el = b.parentElement;
        for (let i = 0; i < 8 && el && el !== document.body; i++) {
            // Stop at the box that holds this pencil AND some text of its own — one step
            // wider and it swallows the neighbouring generation.
            if (el.querySelectorAll('[aria-label="Edit generation"]').length > 1) break;
            if ((el.innerText || '').trim().length > 12) return el;
            el = el.parentElement;
        }
        return b.parentElement;
    };
    const rows = pencils.length ? Array.from(new Set(pencils.map(rowOf)))
                                : Array.from(document.querySelectorAll('tbody tr'));
    // PREFERRED: match by the generation's unique ID. The site embeds a
    // generation's own id in its row's links/thumbnails, so a row whose
    // markup contains genId anywhere (any attribute value, incl. href/src)
    // is unambiguously THAT generation — no name/category guessing.
    if (genId) {
        for (const r of rows) {
            let hit = false;
            for (const el of [r, ...r.querySelectorAll('*')]) {
                for (const attr of el.attributes) {
                    if (attr.value && attr.value.indexOf(genId) !== -1) { hit = true; break; }
                }
                if (hit) break;
            }
            if (hit) return coordsFor(r, 'id');
        }
    }
    // FALLBACK: site model name (+ soft category preference).
    let nameOnly = null;
    for (const r of rows) {
        // BY CELL WHERE THERE ARE CELLS, BY TEXT WHERE THERE ARE NOT. The fourth <td>
        // held the model name while the history was a table; a card layout has no cells
        // at all, so the row's own text is what carries the name. Both are exact matches
        // on the model's name — the looser one only decides WHERE to look for it.
        const cells = Array.from(r.querySelectorAll('td'));
        let named, rowCat;
        if (cells.length >= 4) {
            named = (cells[3].textContent || '').trim() === name;
            rowCat = norm(cells[1] ? cells[1].textContent : '');
        } else {
            const txt = (r.innerText || '').replace(/\s+/g, ' ');
            named = !!name && txt.indexOf(name) !== -1;
            rowCat = '';
        }
        if (!named) continue;
        if (!wantCat || !rowCat || rowCat === wantCat) return coordsFor(r, 'name+category');
        if (!nameOnly) nameOnly = r;   // remember first name match as a fallback
    }
    if (nameOnly) return coordsFor(nameOnly, 'name');
    return {rowFound: false, coords: null, matchedBy: null};
}"""


async def _open_edit_form_for(page, name, category=None, generation_id=None):
    """Find the target generation's row on /history (must already be in list
    view — see _oa.ensure_history_list_view) and click its pencil icon
    (aria-label="Edit generation", confirmed live) to open the Edit form.

    When `generation_id` is given (Phase 1's authoritative site ID for the
    generation we made — see _oa.Dashboard.set_generation_id), the row is matched
    by that unique ID: we scan each row for the id appearing in ANY attribute
    or descendant href/src (the site embeds a generation's own id in its row's
    links/thumbnails), which is immune to the model-name ambiguity that broke
    the name-text path. If no id is supplied or no row carries it, we fall back
    to matching by `name` (the SITE name / platform_name) + a soft category
    preference.

    Clicking Edit reloads the ORIGINAL generation — its model, prompt, and
    image file(s). The caller deliberately does NOT re-select the model
    afterward: if the site ever fails to carry the model (or any setting)
    over, that is a genuine site-side bug this edit-verification pass exists
    to surface, not to paper over (see run_edit_test's comment + the
    "Don't Mask Site Bugs" rule).

    Reuses the same tbody/tr row-matching approach already proven in
    _check_pending_confirmations_once() (model name in cells[3] of an
    8-column row: Thumbnail, Category, Prompt, Model Name, Time Started,
    Duration, Cost, Actions). Also matches on Category (cells[1]) when given
    — several catalog entries share one literal site-side model name across
    input-type variants (e.g. "XAI - Grok Imagine (Edit)" for both its I2I
    and I2V forms), so name alone can land on the wrong row's Edit form.
    """
    # The /history list is VIRTUALIZED — only ~15 rows exist in the DOM at once,
    # so a target row below the fold is simply not present to a plain scan (the
    # "row wasn't found" cause, confirmed live 2026-07-21 + user-reported: "you
    # need to scroll down to find them"). Two-part fix:
    #   1) FILTER the list via its search box to this model's name, which
    #      surfaces its row near the top without any scrolling.
    #   2) still POLL + SCROLL the list container while re-scanning, so if the
    #      search box is absent/ineffective the row is loaded by scrolling to it.
    # The row is scrolled into view before its pencil coords are read, so the
    # real mouse click always lands on-screen.
    # Category is a SOFT preference, not a hard filter: the site's Category
    # column text may not be byte-identical to our _oa.CATEGORY_BY_TYPE slug
    # (case, spaces vs hyphens), so we normalize both sides and, if no row
    # matches BOTH name and category, fall back to the first (topmost = most
    # recent) name-only match — which, since Phase 2 runs right after Phase 1,
    # is the generation we just created. This still disambiguates same-named
    # input-type variants when the category text lines up, without letting a
    # format mismatch hide the row entirely.

    # 1) Filter the list to this model via the history search box (harmless no-op
    #    if the box isn't present). Its own text stays until we navigate away via
    #    the Edit click, so a single set is enough.
    try:
        await page.evaluate(r"""(name) => {
            const box = document.querySelector(
                'input[placeholder*="Search prompts" i], input[placeholder*="Search" i]');
            if (!box) return;
            const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
            setter.call(box, name);
            box.dispatchEvent(new Event('input', {bubbles: true}));
            box.dispatchEvent(new Event('change', {bubbles: true}));
        }""", name)
        await page.wait_for_timeout(900)   # let the filter apply
    except Exception:
        pass

    # 2) Poll; when the row isn't rendered yet, SCROLL the tallest scrollable
    #    container (the results/history list) to load more virtualized rows.
    #    HALFWAY through, if we still haven't found the row, CLEAR the search
    #    filter once and rescan from the top — the "Search prompts" box may
    #    filter by prompt TEXT rather than model name, in which case typing the
    #    model name into it hides every row (including the one we want). After
    #    clearing, the pure scroll-to-find path below can still reach the row.
    async def _clear_search_filter():
        try:
            await page.evaluate(r"""() => {
                const box = document.querySelector(
                    'input[placeholder*="Search prompts" i], input[placeholder*="Search" i]');
                if (!box) return;
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                setter.call(box, '');
                box.dispatchEvent(new Event('input', {bubbles: true}));
                box.dispatchEvent(new Event('change', {bubbles: true}));
            }""")
            await page.wait_for_timeout(700)
        except Exception:
            pass

    coords = None
    _cleared = False
    for _attempt in range(24):
        try:
            res = await page.evaluate(with_slot_stop(_FIND_EDIT_ROW_JS),
                                      {"name": name, "category": category, "genId": generation_id})
        except Exception:
            res = None
        if res and res.get("coords"):
            coords = res["coords"]
            _matched_by = res.get("matchedBy")
            # Surface HOW we located the row so a name-only match (no id linkage
            # in the row markup) is visible in the logs and we can tighten it.
            if generation_id and _matched_by != "id":
                print(f"  [EditForm] '{name}': generationId {generation_id} not found in any /history row markup — fell back to '{_matched_by}' matching.")
            else:
                print(f"  [EditForm] '{name}': located Edit row via {_matched_by}.")
            break
        # Halfway with no hit → drop the (possibly row-hiding) search filter and
        # restart scanning from the top of the list.
        if _attempt == 11 and not _cleared:
            _cleared = True
            await _clear_search_filter()
            try:
                await page.evaluate(r"""() => {
                    const cands = Array.from(document.querySelectorAll('*')).filter(el => {
                        const s = getComputedStyle(el);
                        return (s.overflowY === 'auto' || s.overflowY === 'scroll') &&
                               el.scrollHeight > el.clientHeight + 40;
                    });
                    cands.sort((a, b) => b.scrollHeight - a.scrollHeight);
                    if (cands[0]) cands[0].scrollTop = 0; else window.scrollTo(0, 0);
                }""")
            except Exception:
                pass
            await page.wait_for_timeout(400)
            continue
        try:
            await page.evaluate(r"""() => {
                const cands = Array.from(document.querySelectorAll('*')).filter(el => {
                    const s = getComputedStyle(el);
                    return (s.overflowY === 'auto' || s.overflowY === 'scroll') &&
                           el.scrollHeight > el.clientHeight + 40;
                });
                cands.sort((a, b) => b.scrollHeight - a.scrollHeight);
                const el = cands[0];
                if (el) el.scrollTop = Math.min(el.scrollTop + el.clientHeight * 0.8, el.scrollHeight);
                else window.scrollBy(0, window.innerHeight * 0.8);
            }""")
        except Exception:
            pass
        # Twelve seconds of polling for a row; Cancel is heard within half of one.
        if await _sleep_unless_stopped(0.5):
            return False

    if not coords:
        return False

    # Real mouse click — same React-swallows-synthetic-clicks reason every
    # other control in this file uses page.mouse.click() over JS .click().
    await page.mouse.click(coords['x'], coords['y'])
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception:
        pass
    await page.wait_for_timeout(600)
    return True


async def run_edit_test(page, model, dashboard):
    """Phase 2 (edit-verification): re-open `model`'s Edit form and resubmit
    with every field randomized, tracked separately from its original result
    via dashboard.edit_results (see _oa.Dashboard.update_edit()).

    Deliberately does NOT go through run_profile()/profile_generic() — those
    are keyed to the model's ORIGINAL generation-page fields as scanned into
    model_requirements.json, which live testing confirmed differ materially
    from the Edit form's actual fields per model (e.g. Grok Imagine (Edit)'s
    edit form has far fewer fields than Nano Banana 2 (Edit)'s). Instead this
    relies entirely on generic, DOM-agnostic helpers that don't care what
    form they're looking at.
    """
    name = model['name']
    model_type = model.get('type', 'T2I')
    category = _oa.CATEGORY_BY_TYPE.get(model_type, model_type)
    # Mirror run_model's global assignment. Without this, every model-scoped
    # helper _oa._confirm_generation_started calls (the drift guard, cost/duration
    # record, the numeric clamp) saw the PREVIOUS main-phase model's name — so
    # the drift guard "Model drifted before Create" would fail every edit test
    # after 3 wasted attempts, and cost/constraints got recorded/applied under
    # the wrong model. (Confirmed by the lifecycle audit 2026-07-14.)
    _oa.RUN.begin_model(
        name=name,
        platform_name=model.get('platform_name', name),
        model_type=model_type,
        # KNOWN GAP, PRESERVED ON PURPOSE. The edit round has never had the scanned
        # text_fields/help_tooltips, so the intelligent secondary-text fill returns
        # immediately on every edit test. Supplying them here would switch that on for the
        # first time — a behaviour change wearing a refactor's clothes. Left off until it is
        # decided on its own merits. Previously this was three ABSENT lines saying nothing.
        text_fields=[],
        help_tooltips=[],
        started_at=time.time())
    dashboard.update_edit(name, 'running')
    start = time.time()

    try:
        _oa._raise_if_cancelled()
        await _oa.ensure_history_list_view(page)
        # Match the /history row by the SITE's model name (platform_name), NOT
        # the internal catalog name — the internal name carries an input-type
        # suffix (e.g. "XAI - Grok Imagine (Edit) [V2V]") that never appears in
        # the site's "Model Name" column ("XAI - Grok Imagine (Edit)"), so
        # matching on it found no row and every such model failed with "Could
        # not locate/open the Edit form" even though its Edit pencil was right
        # there. (Same platform_name-vs-internal-name gotcha as the inspection
        # scripts.)
        site_name = model.get('platform_name') or name
        # generation_id (from Phase 1's queue-API confirmation, threaded through
        # edit_test_queue.json) lets _open_edit_form_for target the EXACT
        # generation's row by its unique ID — authoritative, no name ambiguity.
        # Falls back to platform_name matching if it's absent (e.g. a success
        # that was confirmed via the DOM-scrape path rather than the API).
        opened = await _open_edit_form_for(page, site_name, category,
                                           generation_id=model.get('generation_id'))
        if not opened:
            raise Exception(
                "Could not locate/open the Edit form for this model on /history — "
                "it may not have an Edit option, or its row wasn't found."
            )

        # DO NOT re-select the model here. Clicking a generation's own Edit
        # pencil is supposed to reload THAT generation — its model, prompt, and
        # image(s). If the site fails to carry the model over, that is a real
        # site-side bug, and surfacing it is the entire point of this
        # edit-verification pass — masking it with an explicit
        # select_model_on_page() call would defeat the tool's purpose (see the
        # "Don't Mask Site Bugs" project rule). We open the correct Phase-1
        # generation's Edit form (via _open_edit_form_for), randomize the
        # fields, click Create, and let the two-step confirmation report
        # whatever the site actually does — including that failure, visibly.

        # A real person editing a generation doesn't always keep the same input
        # files — a good share of the time they swap the image/video/audio too.
        # So on a randomized 25–50% share of edits, RE-PICK the uploaded files
        # using the SAME robust selectors as a normal run (the 25/75 local-vs-
        # website split, the browse-panel scrolling, the content-specific pools,
        # and the type-safety), clearing the original file first. The rest of the
        # time we keep whatever the Edit form reloaded. (Threshold drawn fresh
        # each edit so the rate naturally varies within the 25–50% band.)
        if random.random() < random.uniform(0.25, 0.50):
            present = await _oa._slot_media_types_present(page)
            print(f"  [edit] changing uploaded files this pass — slots: {sorted(present) or 'none detected'}")
            try:
                if 'image' in present:
                    await _oa.upload_image_from_platform(page, clear_existing=True)
                if 'video' in present:
                    await _oa.select_video_from_platform(
                        page, prefer_speech=_oa._model_needs_speech_video(name), clear_existing=True)
                if 'audio' in present:
                    await _oa.select_audio_from_platform(page, clear_existing=True)
            except Exception as _e:
                print(f"  [edit] media re-pick issue (non-fatal — keeping originals): {_e}")
        else:
            print("  [edit] keeping the original uploaded files this pass")

        # Randomize everything: a fresh random prompt (reuses the same
        # rand_prompt()-backed helper run_profile() itself uses elsewhere),
        # then every other interactive element on whatever this Edit form
        # actually has — sliders, toggles, button-groups, comboboxes, secondary
        # textareas. _oa._randomize_remaining_elements is already generic/live-DOM
        # driven (not JSON-driven), so it works correctly regardless of which
        # fields a given model's Edit form happens to expose.
        await _oa.fill_prompt(page, 1000)
        await _oa._randomize_remaining_elements(page)
        _oa._raise_if_cancelled()

        # Re-assert table view + closed nav drawer right before submitting —
        # same defensive re-check run_model() does, in case any interaction
        # above reopened the drawer or flipped the view.
        await _oa.ensure_table_view_and_close_nav(page)

        # Register for Usage-History confirmation the instant Create is
        # accepted (see run_model's matching comment / _confirm_generation_
        # started's docstring). Pacing runs in the caller, not here.
        _edit_submitted_iso = datetime.now().isoformat()
        _edit_search_name = model.get('platform_name') or name  # exact name Usage History shows
        def _register_pending_edit():
            _oa.add_pending_confirmation(name, category, _edit_submitted_iso, phase="edit", search_name=_edit_search_name)
        await _oa._confirm_generation_started(page, on_submitted=_register_pending_edit,
                                          search_name=_edit_search_name, category=category, submitted_iso=_edit_submitted_iso)

    except Exception as e:
        duration = time.time() - start
        page_error = await _oa.get_page_errors(page)
        error_msg = page_error or str(e)[:150]
        dashboard.update_edit(name, 'failed', error=error_msg, duration=duration)
        raise  # propagate so main_edit_test() can retry, mirroring run_model()


def _edit_round_is_coming(dashboard=None):
    """Would an edit round actually start after this run? Not "is the setting on" — would
    one _oa.RUN.

    This MUST match the dashboard's own test, because the dashboard is the thing that
    launches the round: App.tsx filters `r.status === 'success'` and only fires when that
    list is non-empty. Keying the main run's silence on the SETTING instead meant a run
    where nothing was confirmed went quiet waiting for a round that never started, so
    nothing was ever posted and the armed switch was left for an unrelated later run to
    spend. Anything stricter than the dashboard's test brings back the opposite bug — a
    premature report at half time.

    Safe to read now: by the time this is called the confirmation watcher is stopped and
    its browser closed, so no result can still turn into a success.
    """
    try:
        if dashboard is not None:
            _res = dashboard.results or {}
        else:
            with open(_oa.DASHBOARD_LOG_FILE, encoding="utf-8") as _f:
                _res = (json.load(_f).get("results") or {})
        return any(isinstance(r, dict) and r.get("status") == "success" for r in _res.values())
    except Exception:
        # Unreadable — assume NO round is coming, which means report. Silence is the failure
        # being fixed here, so every uncertainty resolves towards saying something.
        return False


async def _drain_delayed_edit_failures(page, dashboard, hints, by_name):
    """Retry every "edit"-phase entry sitting in delayed_failures.json.

    THE MISSING HALF. _drain_delayed_failures' own docstring says edit-phase entries are
    "left untouched for main_edit_test()'s equivalent loop to pick up" — that loop was
    never written, so nothing ever read them. The consequence, reported live: LTX 2.3 :
    22B (Reference) hit the site's "We're experiencing a technical issue. Please try again
    in a few moments" during the edit round and was never retried, while its card said
    "Slight hiccup — retrying".

    Why the 2-attempt loop around run_edit_test did not cover it: that loop only sees
    errors run_edit_test RAISES, during the model's own turn. This failure was found
    minutes later by the background watcher reading the site's history, long after the
    loop had moved on — the watcher wrote it to delayed_failures.json and printed "will
    retry", and then nothing came back for it.

    Mirrors the main-run helper exactly: claim the entries before retrying so nothing
    double-processes them, respect the same per-run attempt cap, and let the WATCHER
    decide success or failure rather than declaring a recovery here.
    """
    # THE CLAIM, AND ITS ORDER, LIVE IN oa_learning SO A TEST CAN CALL THEM. Both rules are in
    # there: rewrite before retrying, and read the name defensively.
    delayed, _leave = _oa.claim_delayed(_oa.load_delayed_failures(), "edit", by_name)
    if not delayed:
        return hints
    _oa.save_delayed_failures(_leave)

    print("")
    print(f"{'=' * 40}")
    print(f"Retrying {len(delayed)} delayed edit-test failure(s)...")
    print(f"{'=' * 40}")
    for entry in delayed:
        if _oa._stop_requested():
            print("!! Stop requested - cancelling remaining edit retries.")
            break
        name = entry["name"]
        model = by_name[name]
        if _oa._model_fail_counts.get(name, 0) >= _oa.MAX_MODEL_ATTEMPTS:
            print(f"  -> Skipping edit retry of '{name}' - already at the "
                  f"{_oa.MAX_MODEL_ATTEMPTS}-attempt cap this run.")
            continue
        print(f"  ~ Retrying edit test for '{name}' "
              f"(attempt {_oa._model_fail_counts.get(name, 0) + 1}/{_oa.MAX_MODEL_ATTEMPTS}): "
              f"{entry.get('error', '')[:80]}")
        try:
            await asyncio.wait_for(run_edit_test(page, model, dashboard),
                                   timeout=_oa._get_model_timeout(model, hints))
        except _oa.RunCancelled:
            break
        except asyncio.TimeoutError:
            print(f"  '{name}' edit retry timed out - the watcher still has it")
        except Exception as e:
            # Never even submitted, so it counts against the cap.
            _oa._model_fail_counts[name] = _oa._model_fail_counts.get(name, 0) + 1
            hints = _oa.learn_from_failure(hints, name, str(e), 0)
        for _ in range(2):
            if _oa._stop_requested():
                break
            await page.wait_for_timeout(500)
    return hints


# CLOSE THE EDIT ROUND DOWN AND REPORT IT.
#
# Its own summary, its own Slack section, its own thumbnails. The edit round is a SECOND set of
# results with its own successes and failures, so folding them into the first would double every
# count — see _append_edit_round_section.
async def _finish_the_edit_round(page, context, dashboard, edit_models, cancelled):
    try:
        # .get('status'): these dicts are loaded raw off disk at the start of this phase,
        # and a raise here would now skip the report, the housekeeping AND the popup.
        # THREE COUNTS, NOT TWO — the same rule the main run's print_summary follows. This line
        # counted success_pending as succeeded, so an edit round whose one model was never
        # confirmed finished announced itself as fully clean. One predicate decides (oa_dashboard).
        _succeeded = sum(1 for r in dashboard.edit_results.values()
                         if is_a_confirmed_success(r))
        _unconfirmed = sum(1 for r in dashboard.edit_results.values() if is_unconfirmed(r))
        _failed = sum(1 for r in dashboard.edit_results.values() if r.get('status') == 'failed')
        print(f"\n{'='*50}")
        print(f"EDIT VERIFICATION COMPLETE — {len(edit_models)} model(s)")
        print(f"  OK Succeeded: {_succeeded}")
        if _unconfirmed:
            print(f"  ?? Unconfirmed: {_unconfirmed}  "
                  f"(started, never confirmed finished — not counted as succeeded)")
        print(f"  FAIL Failed:    {_failed}")
        print(f"{'='*50}")
        print(f"\nFull log saved to: {_oa.DASHBOARD_LOG_FILE}")
        _oa._post_slack_report_for_manual_run()

        # Fill in any late-rendering edit-test thumbnails (video posters land
        # seconds-to-minutes after the job completes) before the session closes —
        # so the Edit Test view's cards show their result image just like the
        # original run's cards do, instead of a blank green card.
        #
        # CAPPED at five minutes, as main() caps its own: uncapped, this was observed
        # holding a finished run silent for minutes on end.
        #
        # Gated on `cancelled`, not only the stop flag: the model loop CLEARS that flag
        # before setting cancelled, so after a Stop the flag test alone is False and a
        # stopped round still paid for thumbnails before the popup. And on
        # OTOY_SKIP_LOCAL_THUMBS, which main() honours for exactly this reason — a
        # scheduled run sets it, and the scheduler's Slack post and environment handback
        # both wait on this process exiting.
        _skip_edit_thumbs = os.environ.get("OTOY_SKIP_LOCAL_THUMBS") == "1"
        if not cancelled and not _oa._stop_requested() and not _skip_edit_thumbs:
            await _oa._finishing_step(_oa._backfill_all_result_urls(page, dashboard), 300,
                                  "backfill edit-test thumbnails")

        # BOUNDED, WITH THE SAME FALLBACK main() HAS. Capping the close without it created a
        # new failure this change was supposed to prevent: on timeout _oa._finishing_step gives
        # up and carries on, so the popup below would announce a finished round with the
        # Chrome window still on screen — and that window keeps holding browser_profile,
        # which the NEXT main run attaches to as a tab instead of launching cleanly. One
        # stray window costs a whole later run.
        if await _oa._finishing_step(context.close(), 90, "close the edit-test browser") is None:
            _oa._force_close_browser()
    finally:
        # Profile released — and in the `finally` so a failure above cannot leave the
        # app thinking a browser is still held (which would block the next run).
        _oa._release_draining_flag()
        # LAST, because this is what fires the completion popup. It used to be set BEFORE
        # the backfill and the browser close, so the popup appeared while the browser was
        # still open and Slack had not been told anything — word for word the complaint
        # main() was rewritten to fix, still live on this path.
        dashboard.set_phase('edit_complete')


# RETRY THE EDIT ROUND'S FAILURES, in rounds.
#
# Same shape and same reason as the main run's: a retry can itself fail and become a fresh
# delayed failure, so it repeats until a round produces nothing new, bounded by the per-model
# attempt cap. The edit round had NO self-heal or retry at all for a long time and nothing
# recorded that as a decision — it was simply missing.
async def _retry_the_edit_failures(page, dashboard, hints, edit_models, cancelled):
    # hints is REBOUND by the drain (record_success returns a new dict rather than
    # mutating), so it has to travel both ways or the successes this round records are
    # lost the moment it returns — the same trap the queue-API resolver has.
    _e_round = 0
    _e_deadline = time.time() + 30 * 60
    while not cancelled and _e_round < _oa.MAX_MODEL_ATTEMPTS:
        if _oa._stop_requested() or time.time() > _e_deadline:
            break
        _e_now = [d for d in _oa.load_delayed_failures() if d.get("phase") == "edit"]
        if not _e_now:
            break
        _e_round += 1
        if _e_round > 1:
            print(f"  an edit retry failed while being confirmed - going again "
                  f"(round {_e_round}), {len(_e_now)} model(s) still have attempts left")
        hints = await _drain_delayed_edit_failures(
            page, dashboard, hints, {m['name']: m for m in edit_models})
        # Wait for what was just resubmitted before judging whether to go again.
        _e_names = {e["name"] for e in _e_now}
        _e_wait = time.time() + 10 * 60
        while time.time() < _e_wait:
            if _oa._stop_requested():
                break
            if not [d for d in _oa.load_pending_confirmations()
                    if d["name"] in _e_names and d.get("phase") == "edit"]:
                break
            await asyncio.sleep(15)
    return hints


# WAIT FOR THE EDIT ROUND'S OWN GENERATIONS.
#
# Phase 2 submits real generations, so it needs the same confirmation drain the main run does.
# Without it the round reports before the site has finished, and an edit that was still running
# is counted as a failure.
async def _wait_for_the_edit_generations(page, dashboard, hints, edit_models, cancelled):
    if not cancelled:
        print(f"\n{'═'*40}")
        print("Edit-test queue complete — confirming delayed results in the background...")
        print(f"{'═'*40}")
        _drain_deadline = time.time() + 40 * 60
        _by_name = {m['name']: m for m in edit_models}
        while time.time() < _drain_deadline:
            _pending_edit = [p for p in _oa.load_pending_confirmations() if p.get("phase") == "edit"]
            # Retry a late-discovered failure RIGHT HERE, inside the wait, so it does
            # not have to wait for every other still-pending job to confirm first.
            #
            # "DUE" MUST MEAN WHAT THE DRAIN MEANS. _drain_delayed_edit_failures only
            # handles entries whose model is in THIS round (`d["name"] in by_name`), and
            # returns immediately when none are. This test asked only whether an
            # edit-phase entry existed at all — so a note left behind by a PREVIOUS round,
            # naming a model this round is not running, sent us round this loop forever:
            # the drain did nothing, `continue` skipped the sleep below, and the result was
            # a tight loop for the full forty minutes, pegging a core, re-reading two JSON
            # files thousands of times a second, starving the very confirmations it was
            # waiting for — and holding the Slack report hostage the whole time.
            #
            # Matching the two conditions removes the cause. The sleep before `continue`
            # removes the CLASS: no future mismatch here can spin, whatever causes it.
            if not _oa._stop_requested():
                _due = [d for d in _oa.load_delayed_failures()
                        if d.get("phase") == "edit" and d.get("name") in _by_name]
                if _due:
                    hints = await _drain_delayed_edit_failures(
                        page, dashboard, hints, _by_name)
                    await asyncio.sleep(2)
                    continue
            if _oa._stop_requested() or not _pending_edit:
                break
            print(f"  ...{len(_pending_edit)} edit-test generation(s) still pending confirmation")
            await asyncio.sleep(15)
    return hints


# RE-_oa.RUN EACH CONFIRMED SUCCESS WITH RANDOMISED SETTINGS.
#
# The point of the round: take a generation the main run PROVED works, open its Edit form, change
# the settings, and submit again. Only confirmed successes are eligible — re-editing something
# that never worked tests nothing and spends credits doing it.
#
# Returns whether the round was cancelled, because a Stop pressed here has to stop the phases
# that follow as well.
async def _rerun_each_confirmed_success(page, dashboard, hints, edit_models, cancelled):
    for model in edit_models:
        if _oa._stop_requested():
            print("\n!! Stop requested — shutting down gracefully.")
            _oa._clear_stop_flag()
            cancelled = True
            break
        name = model['name']
        model_timeout = _oa._get_model_timeout(model, hints)
        for attempt in range(1, 3):
            try:
                await asyncio.wait_for(run_edit_test(page, model, dashboard), timeout=model_timeout)
                break
            except _oa.RunCancelled:
                # Cancel mid edit-test — stop the edit run now. Leave the flag
                # set so the model loop's own stop check ends it cleanly.
                #
                # And take this model off "generating" first, for the same reason as
                # the main run: a cancelled model left mid-flight goes on showing as
                # in progress long after everything has stopped.
                try:
                    dashboard.update_edit(name, 'waiting')
                except Exception:
                    pass
                print("\n!! Cancel requested — stopping the edit run.")
                cancelled = True
                break
            except asyncio.TimeoutError:
                # If the edit-test already registered a pending confirmation,
                # Create WAS accepted and the job is really running on the site —
                # the timeout only cancelled our local wait. Treat it as
                # submitted (the watcher confirms it async during edit_draining)
                # instead of re-submitting a DUPLICATE generation. Mirrors
                # main()'s _already_submitted guard.
                _already_submitted = any(
                    p["name"] == name and p.get("phase") == "edit"
                    for p in _oa.load_pending_confirmations()
                )
                if _already_submitted:
                    print(f"  ⏳ '{name}' edit-test submit-wait timed out but it DID submit — moving on; watcher confirms async.")
                    break
                if attempt < 2:
                    print(f"  ↻ '{name}' edit-test timed out — retrying once...")
                    await page.wait_for_timeout(3000)
                else:
                    dashboard.update_edit(name, 'failed',
                                           error=f'Timed out after {model_timeout}s on edit-test')
            except Exception as e:
                if attempt < 2:
                    print(f"  ↻ '{name}' edit-test failed ({str(e)[:80]}) — retrying once...")
                    await page.wait_for_timeout(3000)
                # else: already recorded 'failed' by run_edit_test()'s own except block
        for _ in range(4):
            if _oa._stop_requested():
                break
            await page.wait_for_timeout(500)
    # Whether a Stop landed. It has to travel back: the phases that follow — the
    # confirmation drain, the retries, the report — all check it, and a cancel that
    # only stopped THIS loop would let them run anyway.
    return cancelled


async def main_edit_test(slow_mo: int = 0):
    """Phase 2 entry point — launched as its own process by server.py's
    POST /api/run-edit-test (mirroring how /api/run-automation launches
    main() above), never invoked directly from within a live main() run.

    Deliberately a leaner sibling of main(), not a byte-for-byte mirror:
    edit-verification is an opt-in secondary check, not the primary run, so
    it uses a single 2-attempt retry per model (matching the spirit of the
    existing delayed-failure retry loop) instead of main()'s full 3-tier
    system (per-model retry + timeout-requeue + delayed-failure requeue).

    Critically, this does NOT construct a fresh _oa.Dashboard(models) from
    load_models() — that reads the CURRENT active queue, which may have
    changed since the original run finished, and a fresh _oa.Dashboard would
    reset `results` to all-'waiting', destroying the very Phase-1 results
    this feature exists to keep visible. Instead it loads the existing
    run_log.json and rebuilds just enough model context (model_list/
    model_types) from what THAT run actually recorded, then restores the
    real results/edit_results on top before touching anything.
    """
    print("=" * 50)
    print("OTOY Edit Verification (Phase 2)")
    print(f"Starting at {datetime.now().strftime('%H:%M:%S')}")
    if slow_mo:
        print(f"[SLOW MODE] slow_mo={slow_mo}ms — for testing only")
    print("=" * 50)

    # Clear any stale stop flag up front — see the identical note in main().
    # Phase 2 is user-initiated after Phase 1 completes, so any flag present
    # at this point is stale, never a live stop request meant for this run.
    _oa._clear_stop_flag()

    edit_models = load_edit_test_queue()
    if not edit_models:
        print("\nNo models queued for edit verification. Exiting.")
        return
    print(f"\nLoaded {len(edit_models)} model(s) for edit verification")
    _oa._load_model_requirements()
    _oa._build_constraint_sets()   # tooltip + learned numeric field limits (proactive clamp)

    hints = _oa.load_hints()

    # Rebuild dashboard context from the ORIGINAL run's own record of itself
    # (see docstring) rather than the current live model queue.
    _existing = {}
    if os.path.exists(_oa.DASHBOARD_LOG_FILE):
        try:
            with open(_oa.DASHBOARD_LOG_FILE, encoding="utf-8") as _f:
                _existing = json.load(_f)
        except Exception:
            _existing = {}
    _model_list = _existing.get('model_list') or [m['name'] for m in edit_models]
    _model_types = _existing.get('model_types') or {m['name']: m.get('type', 'T2I') for m in edit_models}
    dashboard = _oa.Dashboard([{'name': n, 'type': _model_types.get(n, 'T2I')} for n in _model_list])
    dashboard.results = _existing.get('results', dashboard.results)
    dashboard.edit_results = _existing.get('edit_results', {})
    # Carry forward Phase 1's log lines. A fresh _oa.Dashboard() starts with an
    # empty log_entries, so without this the very first _save_log() in Phase 2
    # (via set_phase('edit_running') below) would overwrite run_log.json's
    # 'log' array with [], erasing every Phase-1 entry. The user needs BOTH
    # phases' history visible in the run log even after Phase 2 takes over, so
    # we seed Phase 2's log with the original run's entries and append to them.
    dashboard.log_entries = list(_existing.get('log', []))
    # Preserve the credit baseline across phases so "Credits Spent" continues
    # accumulating from Phase 1's starting balance (the run genuinely spent
    # those credits) instead of resetting to null when Phase 2 begins.
    dashboard.credit_balance = _existing.get('credit_balance')
    dashboard.credit_balance_start = _existing.get('credit_balance_start')
    dashboard.credit_balance_env = _existing.get('credit_balance_env')
    # Phase 1's ending balance IS Phase 2's starting balance — the baseline the edit
    # round's own credit spend is measured from. Without it the report could only give a
    # combined figure, so the edit half showed a duration and no credits at all.
    dashboard.edit_credit_start = _existing.get('credit_balance')
    if _existing.get('start_time'):
        try:
            dashboard.start_time = datetime.fromisoformat(_existing['start_time'])
        except Exception:
            pass
    # State the size of this round up front, so the dashboard can show how many models
    # it is going to verify instead of counting results as they trickle in.
    dashboard.edit_total = len(edit_models)
    dashboard.set_phase('edit_running')

    print(f"Log file: {_oa.DASHBOARD_LOG_FILE}\n")

    # Through the engine ON PURPOSE — see the note by _oa above.
    async with _oa.async_playwright() as p:

        profile_dir = _PROFILE_DIR
        http_credentials = _oa._env_cfg.get_http_credentials()

        # RESILIENT LAUNCH — the edit run starts right as the MAIN run's browser is
        # still closing on the SAME profile. If we launch into that window,
        # Chromium attaches us as a TAB in the dying browser (the "white tab over
        # the original") and when the main run exits it takes us down with it —
        # crashing the edit run and leaving it stuck. So: launch with retries, and
        # after each launch run a liveness probe (open+close a page) — if we
        # attached to a browser that's about to die, that fails, and we close,
        # wait for the profile to free up, and relaunch. If it still can't get a
        # stable browser, end edit verification CLEANLY (never leave it hung).
        # Icon comes from the branded exe (done in main()); nothing to do at runtime.
        _oa._ensure_browser_icon_branded(p.chromium.executable_path)
        # WAIT for the main run's browser to fully close (its marker to clear)
        # before we launch — this is the real fix for the handoff crash. The main
        # run signals 'complete' (which triggers us) BEFORE its own thumbnail
        # backfill + browser close, so at this instant its browser is usually
        # still open on the profile; launching now would attach us as a tab in it.
        # Poll up to ~3 min; if the marker never clears (main run crashed without
        # cleanup — atexit should prevent that), fall through and let the launch
        # retry below handle it rather than hang forever.
        _mb_wait_deadline = time.time() + 180
        _waited_msg = False
        while os.path.exists(_oa.MAIN_BROWSER_FLAG) and time.time() < _mb_wait_deadline:
            if _oa._stop_requested():
                break
            if not _waited_msg:
                print("  edit-test: waiting for the main run's browser to close before launching…")
                _waited_msg = True
            await asyncio.sleep(2)
        await asyncio.sleep(2)   # small extra grace after the marker clears

        # The marker above is written and removed by the main run, and it clears BEFORE
        # Chrome has actually exited — which is why waiting on it plus two seconds still
        # left the profile locked and lost a whole verification round to "Opening in
        # existing browser session". Wait for the profile itself to be free; that is the
        # condition the launch actually depends on. Off the event loop, since it polls.
        try:
            await asyncio.to_thread(_oa._wait_for_profile_free,
                                    profile_dir)
        except Exception as _e:
            print(f"  edit-test: profile-free check skipped ({str(_e)[:60]})")

        # TELL CHROMIUM ITS LAST SESSION ENDED CLEANLY — the one place it matters MOST and
        # the only launch that did not do it. main() calls this before its own launch; this
        # round opens the SAME profile moments after the main run may have been force-killed,
        # so it is the path most likely to meet a "restore your tabs?" bubble, and it had no
        # defence. Left unmarked, Chromium restores the previous session: extra tabs and
        # extra WINDOWS wearing our own icon, which is exactly the "two browsers" that took
        # weeks to track down, plus a modal bubble that nothing here was dismissing.
        _oa._mark_browser_profile_clean(profile_dir)

        context = None
        _launch_err = None
        for _attempt in range(1, 7):
            if _oa._stop_requested():
                break
            try:
                context, page = await _oa.open_a_browser_for(p, profile_dir, "edit_run", slow_mo=slow_mo, http_credentials=http_credentials)
                # If Phase 2 is launching while the user is minimized to the tray,
                # get this window OFF the desktop IMMEDIATELY (via CDP, which targets
                # our exact window) — before the 2s stabilize + probe + goto below,
                # otherwise it flashes full-screen for ~5s until _oa._apply_window_position
                # runs. The tray watcher + _oa._apply_window_position then keep it hidden.
                if os.path.exists(_oa.TRAY_MINIMIZE_FLAG):
                    try:
                        _ip = page
                        _cdp0 = await context.new_cdp_session(_ip)
                        _wid0 = (await _cdp0.send("Browser.getWindowForTarget"))["windowId"]
                        await _cdp0.send("Browser.setWindowBounds", {"windowId": _wid0, "bounds": {"windowState": "minimized"}})
                    except Exception:
                        pass
                await asyncio.sleep(2)
                _oa._ledger("page_open", which="edit_liveness_probe")
                _probe = await context.new_page()   # liveness probe — fails if we attached to a dying browser
                await _probe.close()
                _oa._ledger("page_close", which="edit_liveness_probe")
                break
            except Exception as _e:
                _launch_err = _e
                print(f"  edit-test browser launch attempt {_attempt}/6 failed ({str(_e)[:90]}) — main run's browser may still be closing; waiting 5s and retrying…")
                try:
                    if context:
                        await context.close()
                except Exception:
                    pass
                context = None
                await asyncio.sleep(5)
        if context is None:
            print(f"  edit-test couldn't get a stable browser after 6 tries ({str(_launch_err)[:80]}) — ending edit verification cleanly (NOT stuck).")
            dashboard.set_phase('edit_complete')
            try:
                _rf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "automation_running.flag")
                if os.path.exists(_rf):
                    os.remove(_rf)
            except Exception:
                pass
            return

        # THE CLICK GUARD, THE SUBMIT DEFUSAL, THE DIALOG AUTO-DISMISS, THE SUBMIT RECORDER AND
        # THE CRASH WATCHDOG ALL ARRIVE WITH THE BROWSER - open_a_browser_for is the one bring-up
        # since E17 (2026-09-11). This round used to install four of the five for itself, in a
        # copy that had drifted from main()'s, and had no watchdog, no session restore and no
        # profile trim at all.
        #
        # Two of those had cost real money before they were copied here, and the reasons stay
        # written down: the SUBMIT RECORDER is the double-charge guard's only source of truth
        # (_oa.RUN.last_observed_submit_at is set nowhere else), so for as long as this round
        # went without it the guard built after Veo 3.1 was billed 360 credits and then 240
        # for one job was silently inert - in the phase that RANDOMISES every control, which
        # is precisely what made the site self-submit in the first place. And the DIALOG
        # AUTO-DISMISS matters most here: while an alert or "leave site?" box is on screen,
        # Playwright blocks every call to that page and waits forever, so one dialog wedged a
        # whole verification round for a reason invisible in the log - and this phase reopens
        # a profile the main run may have force-killed, the likeliest moment to meet one.

        # Same reasoning as main(): stale pending-confirmation entries from a
        # crashed previous edit-test run would get checked against fresh
        # /history rows under a stale timestamp. Only clear THIS phase's
        # entries — a genuinely concurrent main() run can't exist (both claim
        # the same automation_running.flag), so there's nothing else to
        # preserve here in practice, but scope it by phase anyway for safety.
        _oa.save_pending_confirmations([p for p in _oa.load_pending_confirmations() if p.get("phase") == "main"])

        # Snap left BEFORE navigating so it doesn't sit small/top-left during load.
        try:
            await _oa._apply_window_position(page, context)
        except Exception:
            pass

        try:
            await page.goto(_oa.BASE_URL, wait_until="domcontentloaded", timeout=30000)
            for _ in range(10):
                if _oa._stop_requested():
                    break
                await page.wait_for_timeout(300)
        except Exception as e:
            print(f"Note: Initial page load issue: {e}")

        await _oa._apply_window_position(page, context)

        await _oa._wait_for_site_recovery(page, _oa.BASE_URL)

        already_logged_in = False
        try:
            already_logged_in = await page.evaluate("""() => {
                const el = document.querySelector('[aria-label*=\"Signed in\"], [aria-label*=\"credits available\"]');
                return !!el;
            }""")
        except Exception:
            pass

        # THE SAME SIGN-IN AS THE MAIN _oa.RUN, not a second copy of it. This was written out
        # again here and had already drifted: it never shared the session afterwards, so
        # signing in during an edit round taught nothing to any other browser and the user
        # was asked for it again next time. That is fixed by using the one implementation.
        # BOTH values, because the shared sign-in returns (signed_in, page). Binding only the
        # first name here would quietly put the whole tuple into already_logged_in — truthy,
        # so nothing would raise and the round would carry a pair where it expects a flag.
        # This round passes no `reopen`, so the page cannot change under it; it is unpacked
        # anyway so the two callers keep the same shape and neither drifts again.
        already_logged_in, page = await _oa._ensure_signed_in(
            page, context, already_logged_in, what="edit verification")

        _watcher_browser, _watcher_page = await _oa._launch_hidden_history_watcher(p, context, http_credentials)
        _watcher_stop = asyncio.Event()

        async def _relaunch_watcher():
            """Rebuild the watcher's own hidden browser after it wedges.

            THE EDIT ROUND HAD NO SELF-HEAL AT ALL, and nothing recorded that as a decision —
            main() passes this in, main_edit_test() passed nothing, and BOTH of the watcher's
            recovery paths are gated on its presence. So in Phase 2 they were dead code: a
            watcher browser that died took every edit-round confirmation with it, the round sat
            at "confirming results" for the full forty minutes with a healthy-looking
            heartbeat, and then reported results nothing had ever confirmed.

            Reassigns _watcher_browser so the end-of-round cleanup always closes the CURRENT
            browser rather than the dead one, and returns the fresh page for the watcher loop
            to adopt — same contract as main()'s.
            """
            nonlocal _watcher_browser
            try:
                await _watcher_browser.close()
            except Exception:
                pass
            _watcher_browser, _new_page = await _oa._launch_hidden_history_watcher(
                p, context, http_credentials)
            return _new_page

        _watcher_task = asyncio.create_task(
            _oa.watch_pending_confirmations(_watcher_page, dashboard, _watcher_stop, hints,
                                        relaunch=_relaunch_watcher)
        )
        # STOP REACHES THIS WATCHER TOO. main() bridged its Stop flag to its watcher's event; this
        # round never did, so its confirmations ran on after Stop for as long as the drain lasted.
        asyncio.create_task(_oa._bridge_stop_flag(_watcher_stop))

        # Phase 2 keeps whatever tray state the shell currently has (so if the
        # user minimized during Phase 1, the edit run's window stays tucked away
        # too) — mirror it, but do NOT clear the flag here.
        #
        # HIDE IT IMMEDIATELY if we are meant to be in the tray, before the watcher's first
        # tick. The watcher polls every 400ms and only acts once the window is already
        # visible, so it takes the window away AFTER it has appeared — a flash on screen.
        # Harmless while someone is sitting there; wrong during a scheduled run with the app
        # closed, which is the case the user named: nothing should appear on an unattended
        # machine, and Phase 2 opening its own browser is the most visible thing that can.
        if os.path.exists(_oa.TRAY_MINIMIZE_FLAG):
            try:
                _hwnd = _oa._win_find_automation_hwnd()
                if _hwnd:
                    _oa._win_set_tray_hidden(_hwnd, True)
                    _oa._remember_tray_hidden(_hwnd)
                    print("  [tray] edit run's browser went straight to the tray")
            except Exception as _e:
                print(f"  [tray] could not hide the edit browser up front ({_e}) — "
                      "the watcher will still catch it")
        _tray_task = asyncio.create_task(_oa._watch_tray_minimize(page, context))

        _RUNNING_FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "automation_running.flag")
        with open(_RUNNING_FLAG, 'w', encoding="utf-8") as _rf:
            _rf.write(str(os.getpid()))
        import atexit as _atexit
        # Only ours — see _oa._release_flag_if_ours. A blind delete here handed the lock away
        # from whichever process had claimed it in the meantime.
        _atexit.register(lambda: _oa._release_flag_if_ours(_RUNNING_FLAG))
        _atexit.register(_oa._release_draining_flag)

        cancelled = False
        cancelled = await _rerun_each_confirmed_success(page, dashboard, hints, edit_models, cancelled)

        # Same non-blocking pattern as main(): clear the running flag before
        # the drain phase, so the dashboard's "Running" indicator (and the
        # ability to start another run) isn't held hostage by however long a
        # handful of edit-test confirmations take to resolve in the background.
        _oa._release_flag_if_ours(_RUNNING_FLAG)
        # Same handover as the main run — the edit round's drain is just as long, and the
        # app relaunching during it killed it in exactly the same way.
        _oa._claim_draining_flag()
        dashboard.set_phase('edit_draining')

        hints = await _wait_for_the_edit_generations(page, dashboard, hints, edit_models, cancelled)

        # Final rounds: anything the watcher flagged during the wait above still has
        # attempts left. Bounded by the same cap, and each pass consumes what it claims,
        # so this cannot spin.
        hints = await _retry_the_edit_failures(page, dashboard, hints, edit_models,
                                               cancelled)

        _watcher_stop.set()
        try:
            await asyncio.wait_for(_watcher_task, timeout=30)
        except Exception:
            pass
        # BOUNDED. main() wraps every finishing await in _oa._finishing_step because "a wedged
        # browser makes those awaits hang FOREVER… that cost a whole run's report". This
        # phase used none of them: the watcher close, the thumbnail backfill and the browser
        # close were all unbounded, and the Slack report sat AFTER all three. The catch-all
        # in __main__ does not save that — a hang inside asyncio.run never reaches a finally,
        # so the report is lost rather than late.
        await _oa._finishing_step(_watcher_browser.close(), 60, "close the watcher browser")

        # REPORT NOW, TIDY UP AFTERWARDS — the same ordering main() was deliberately
        # rewritten to, and the one this phase never got. The results are final at this
        # instant; everything below is cosmetic.
        #
        # try/finally so the completion phase is ALWAYS set. Moving set_phase to the end
        # introduced a way for it never to run at all: a hard kill or a PermissionError out of
        # the log write during housekeeping would leave the log stuck at 'edit_draining'
        # forever — no completion popup ever, the status bar still claiming the round is
        # running, and Slack already reported. Under the OLD ordering the phase was written
        # first, so that could not happen. The reorder has to carry this or it trades one
        # silent stall for another.
        await _finish_the_edit_round(page, context, dashboard, edit_models, cancelled)


def run_edit_round_cli(slow_mo=0):
    """The --edit-test entry point, as a CALLABLE FUNCTION.

    Extracted from the __main__ block for one reason: the guarantee below could not be tested
    while it lived there. A test can import this module and call main_edit_test, but it cannot
    execute __main__, so the very safety net that stops a run going silent was the one thing no
    test could reach — and going silent is the bug this whole area exists to prevent. Proven
    exactly that way: the first behavioural test of the no-browser path reported nothing, and it
    took a moment to see that the product was fine and the wrapper was simply unreachable.

    REPORT FROM EVERY EXIT, not just the tidy one. main_edit_test ends with its own call, which
    covers the path where it reaches the end. It has several where it does not: an empty queue,
    failing to get a browser after six tries, a stop request, and any unhandled error. On all of
    those the main run has ALREADY gone deliberately quiet waiting for this process to speak, so
    a silent exit here means the run is never reported at all. The finally covers the paths
    nobody has thought of yet, which is the point — an audit found more of them than had been
    listed.

    Exactly once is guaranteed by PHASE.slack_report_posted, set before the message is dispatched, so
    the normal path posting and this running afterwards cannot produce two copies. If the round
    died before writing anything, the report says "stopped after N of M" from the model count
    recorded when it started.

    A hang is the one thing this cannot save: a coroutine wedged inside asyncio.run never
    reaches a finally. That is why every finishing await inside the round is bounded.
    """
    try:
        asyncio.run(main_edit_test(slow_mo=slow_mo))
    finally:
        try:
            _oa._post_slack_report_for_manual_run()
        except Exception as _e:
            print(f"\nSlack report skipped ({_e})")
