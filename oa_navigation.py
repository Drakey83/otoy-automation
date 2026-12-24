"""Getting to the right page, and proving the right model is selected.

Navigation and the site's own state: opening a model's page with retries, waiting for it to be
ready, recognising the site being down and putting an honest overlay over it, opening the model
picker, and — the fiddly part — confirming that the model now showing IS the one we asked for.

That last job is why several of these are longer than they look. The site's name for a model
and our catalog's name are not the same string: ours carries a [T2V]/[I2I] suffix the website
never shows. Matching them is the single most repeated source of silent "could not locate the
model" failures in this project, so the comparison is deliberate rather than clever.

This became liftable the moment Cancel moved to its own leaf — a two-line file check was the
only thing tying six hundred lines of navigation to the rest of the engine.
"""
import asyncio as _asyncio
import json
# _re_btn is this module's alias for re, used by the two name-matching helpers below.
# It came over with them from the engine; the import did not. Model selection matches on
# those helpers, so the whole app could not find ANY model on the site without this.
import re as _re_btn

import environment_config as _env_cfg
from oa_slot_boundary import with_slot_stop
from oa_cancel import _raise_if_cancelled, _stop_requested, _sleep_unless_stopped

# The active environment's URL, derived here rather than imported from the engine — importing
# the engine from an extracted module is the cycle the binding gate refuses.
BASE_URL = _env_cfg.base_url()


# ---------------------------------------------------------------------------------------------
# GETTING TO THE TABLE VIEW AND OUT OF THE NAV — a JavaScript program, not Python.
#
# Run before reading the model list. One pass because closing the nav re-lays out the page, so
# the view control located beforehand is in a different place by the time it is pressed.
# ---------------------------------------------------------------------------------------------
_TABLE_VIEW_JS = """() => {
            VIS_DECL
            const isActive = b => {
                if (b.getAttribute('aria-pressed') === 'true') return true;
                if (b.getAttribute('aria-selected') === 'true') return true;
                const cls = typeof b.className === 'string' ? b.className : '';
                return /\\bactive\\b|\\bselected\\b|\\bcurrent\\b/.test(cls);
            };

            // Primary strategy: aria-label="List view" — confirmed live across
            // every category page (text-to-video, image-to-3d, text-to-audio,
            // and /history all use this exact label + a real aria-pressed
            // state), unlike the anonymous icon buttons this used to have to
            // guess at via SVG rect-counting. The toggle's on-page POSITION
            // does vary by category (this is a direct label lookup anywhere
            // on the page, not tied to any particular layout), which is
            // exactly why the old panel-locating heuristic wasn't reliable
            // enough to promise "every page, every category."
            let btn = Array.from(document.querySelectorAll('button')).find(
                b => vis(b) && (b.getAttribute('aria-label') || '').toLowerCase() === 'list view');
            if (btn) {
                if (isActive(btn)) return null;  // already in list view — nothing to do
                const r = btn.getBoundingClientRect();
                return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
            }

            // Fallback: the original panel-locating + SVG-rect-counting
            // heuristic, for the unlikely case some page doesn't label its
            // toggle buttons at all.
            const search = document.querySelector('input[placeholder*="Search prompts"]');
            if (!search) return null;
            const searchRect = search.getBoundingClientRect();
            let panel = search.parentElement;
            for (let i = 0; i < 10 && panel && panel !== document.body; i++) {
                const r = panel.getBoundingClientRect();
                if (r.height > 400 && r.width < window.innerWidth * 0.75) break;
                panel = panel.parentElement;
            }
            if (!panel || panel === document.body) return null;
            const panelTop = panel.getBoundingClientRect().top;
            const iconBtns = Array.from(panel.querySelectorAll('button')).filter(b => {
                if (!vis(b)) return false;
                if ((b.textContent || '').trim() !== '') return false;
                const r = b.getBoundingClientRect();
                if (r.width > 60 || r.height > 60) return false;
                if (r.top - panelTop > 140) return false;
                if (r.left < searchRect.left - 50) return false;
                return !!b.querySelector('svg');
            });
            if (iconBtns.length < 2) return null;
            const rectCount = b => {
                const svg = b.querySelector('svg');
                return svg ? svg.querySelectorAll('rect, [width][height]').length : 0;
            };
            const byRects = iconBtns.slice().sort((a, z) => rectCount(a) - rectCount(z));
            let table = byRects[0];
            if (rectCount(table) === rectCount(byRects[byRects.length - 1])) {
                table = iconBtns.slice().sort(
                    (a, z) => z.getBoundingClientRect().left - a.getBoundingClientRect().left)[0];
            }
            if (isActive(table)) return null;
            const r = table.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }"""


async def ensure_table_view_and_close_nav(page):
    """Keep the page in the state training expects, on every model page:
      1. Close the left navigation drawer if it slid open (it must stay closed).
      2. Force the results panel into TABLE (list) view, never gallery.

    Used to force GALLERY view (with an opt-in table-view companion function
    for a user preference) — both removed entirely. Gallery view lacks
    the row structure and error/metadata text automation depends on
    elsewhere (confirmed live building the edit-verification feature:
    gallery shows only a thumbnail + a colored dot, nothing else), so
    there's no longer a real choice to offer — table is simply correct.

    Both use page.mouse.click() with real coordinates — React ignores JS clicks
    on these controlled controls.  Safe to call repeatedly (idempotent).
    """
    # ── 1. Close the nav drawer if open ───────────────────────────────────
    try:
        nav_close = await page.evaluate(with_slot_stop("""() => {
            // vis: element must have offsetParent AND be actually visible in the viewport.
            // CSS-transform-closed drawers have offsetParent !== null but negative coordinates —
            // checking r.right > 0 catches those off-screen elements and rejects them.
            const vis = el => {
                if (!VISIBLE(el)) return false;
                const r = el.getBoundingClientRect();
                return r.right > 0 && r.bottom > 0 && r.width > 0 && r.height > 0;
            };
            // The drawer is open when its 'Sign Out' button (or nav links) are visible.
            const signOut = Array.from(document.querySelectorAll('button,a'))
                .find(b => vis(b) && /sign\\s*out/i.test(b.textContent || ''));
            if (!signOut) return null;  // drawer not open
            // Find the drawer container, then its close (×) button near the top.
            const drawer = signOut.closest(
                'aside,nav,[class*="drawer"],[class*="sidebar"],[role="dialog"]') ||
                signOut.parentElement;
            const scope = drawer || document;
            const closeBtn = Array.from(scope.querySelectorAll('button')).find(b => {
                if (!vis(b)) return false;
                const t = (b.textContent || '').trim();
                const lbl = (b.getAttribute('aria-label') || '').toLowerCase();
                return t === '×' || t === '✕' || t === 'X' ||
                       lbl.includes('close') || lbl.includes('dismiss');
            });
            if (!closeBtn) return null;
            const r = closeBtn.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }"""))
        if nav_close:
            print(f"    nav_drawer: closing (was open) at ({nav_close['x']:.0f},{nav_close['y']:.0f})")
            await page.mouse.click(nav_close['x'], nav_close['y'])
            # Cancel is checked in every slice of this wait: the model picker can poll for twenty
        # seconds, and a Cancel pressed inside it used to go unheard for all of them.
        if await _sleep_unless_stopped(0.2):
            return None
    except Exception:
        pass

    # ── 2. Switch results panel to table (list) view ──────────────────────
    try:
        table = await page.evaluate(with_slot_stop(_TABLE_VIEW_JS))
        if table:
            await page.mouse.click(table['x'], table['y'])
            await page.wait_for_timeout(150)
    except Exception:
        pass


async def _read_selected_model_name(page):
    """Ground-truth: what model does the selector button currently show?
    Returns '' if it can't be read. Used to catch the model silently drifting
    away from the one we selected (e.g. back to the page default) before we
    submit — the VEED-instead-of-Cosmos bug the user spotted 'changing right at
    the very end'."""
    try:
        return await page.evaluate("""() => {
            const b = document.querySelector('button[aria-label*="Selected model"], button[aria-label*="Click to change"]');
            if (!b) return '';
            const al = b.getAttribute('aria-label') || '';
            const m = al.match(/selected model:\\s*(.+?)\\.?\\s*(?:click to change)?\\.?\\s*$/i);
            if (m && m[1]) return m[1].trim();
            return (b.innerText || '').trim().split('\\n')[0].trim();
        }""") or ''
    except Exception:
        return ''


def _norm_name(s):
    """A model name reduced to what can be compared: whitespace collapsed, lowercased.

    NO BRACKET IS STRIPPED, and that is the whole point. This replaced a helper that
    split at the first '[' and kept only the prefix, on the theory that the bracket was
    always our own internal ' [I2V]'-style suffix. Many real site names CONTAIN brackets
    — 'FLUX.2 [Pro]', 'Stable Audio 3 [Medium] Base', 'Kling Video o3 [4k]' — so that
    split collapsed whole families of distinct models onto one string. Measured against
    the live dev catalog: 43 collapsed strings covering 2 or more real models, 26 of them
    under 'flux.2' alone.

    Our internal suffix is handled by asking with the SITE's name (platform_name) rather
    than by mangling the string. Everything that compares a name against the page must go
    through here, so the rule cannot drift apart again — it already had, three ways, in
    this one file.
    """
    return _re_btn.sub(r'\s+', ' ', s or '').strip().lower()


async def _selected_model_matches(page, expected: str) -> bool:
    """Is the model the page is showing EXACTLY the one we asked for?

    Callers must pass the SITE's name for the model (platform_name), not our catalog
    name — the site never renders our '[T2V]' suffix.

    Exact, because this check's entire job is catching the wrong model, and the loose
    version could not: it compared bracket-stripped prefixes with `core in seen or seen
    in core`, which on the live catalog accepted 1,522 distinct wrong-model pairs —
    'FLUX.2 [Dev]' passed while the page showed 'FLUX.2 [Max]'. That is precisely the
    VEED-instead-of-Cosmos submission this guard was added to prevent. Same comparison
    select_model_on_page settled on after the same bug, on the same reader.
    """
    seen = await _read_selected_model_name(page)
    return bool(seen and expected and _norm_name(seen) == _norm_name(expected))


# WHERE THE MATCHING OPTION IS ON SCREEN, polled until it renders.
#
# Returns (coords, last_probe). Coordinates rather than a locator because the picker's list is
# virtualised: the element found by a selector is frequently replaced between finding it and
# clicking it, and clicking a stale handle is what submitted the WRONG MODEL — the single worst
# class of bug this file has had. Coordinates are read and used in the same breath.
#
# It gives up early when the picker has rendered options but none of them match, rather than
# burning the full twenty seconds on a search that is never going to succeed.
async def _find_the_option_coords(page, _target_core):
    coords = None
    _probe_result = {}
    for _poll in range(100):   # up to ~20s (100 x 200ms) — same ceiling, finer granularity
        _probe_result = await page.evaluate(with_slot_stop(f"""() => {{
            const dialog = document.querySelector('[role="dialog"]');
            if (!dialog || !VISIBLE(dialog)) return {{ coords: null, totalCount: 0 }};
            const core = {json.dumps(_target_core)};
            const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
            const firstLine = el2 => norm((el2.innerText || '').split('\\n')[0]);
            // EXACT first-line match ONLY. The catalog has 544 name-substring
            // collisions (e.g. "Bernini-R" vs "Bernini-R (Edit)", "Seedream v4"
            // vs "Seedream v4.5"), so ANY substring/includes match risks
            // selecting the WRONG model. No exact match → return null → the
            // caller retries and ultimately fails loudly instead of guessing.
            const opts = Array.from(dialog.querySelectorAll('[role="option"]'))
                .filter(e => VISIBLE(e));
            let el = opts.find(o => firstLine(o) === core);
            const btns = Array.from(dialog.querySelectorAll('button'))
                .filter(b => VISIBLE(b) && !b.getAttribute('aria-label'));
            if (!el) {{
                el = btns.find(b => firstLine(b) === core);
            }}
            const totalCount = opts.length + btns.length;
            if (!el) return {{ coords: null, totalCount }};
            // Filtered results can render BELOW the dialog's visible area
            // (CONFIRMED root cause: FLUX.2 [Pro], the 9th match, sat at
            // y=1249 while the dialog ended at 914 — its click coordinates
            // landed in EMPTY SPACE past the dialog, so the click hit nothing
            // and the selection silently never registered, every time).
            // Scroll it into the dialog, then verify the click point actually
            // lands on THIS option before trusting the coords.
            el.scrollIntoView({{ block: 'center' }});
            const r = el.getBoundingClientRect();
            const x = r.left + r.width / 2, y = r.top + r.height / 2;
            const at = document.elementFromPoint(x, y);
            const clickable = !!(at && (at === el || el.contains(at) ||
                (at.closest && at.closest('[role="option"]') === el)));
            return {{ coords: {{ x, y }}, totalCount, clickable }};
        }}"""))
        _c = _probe_result.get('coords')
        if _c:
            coords = _c  # keep the latest post-scroll coords as a fallback
            if _probe_result.get('clickable'):
                break    # option is scrolled into view AND the point hits it
        # FAST BAIL: if the picker dialog is open but rendering literally
        # ZERO selectable items at all (not just "target not found yet"),
        # this isn't a slow-filter — the list itself failed to render
        # (seen after a prior model's page left things in a broken state).
        # No amount of extra waiting fixes that; stop wasting the other
        # ~17s of this 20s ceiling so the caller's reload-and-retry (see
        # the verify_attempt loop above) can happen sooner.
        if _poll >= 15 and _probe_result.get('totalCount', 0) == 0:
            break
        await page.wait_for_timeout(200)   # SPEED: was 500ms; loop exits the instant the option renders
    # The last probe goes back too: when nothing matched, its totalCount is what tells the
    # caller whether the picker was empty or full of options that simply were not this one —
    # and that distinction is the difference between "still loading" and "wrong name".
    return coords, _probe_result


# OPENING THE MODEL PICKER, with three goes at it.
#
# Returns (opened, why_not). The picker is a dialog behind a button whose accessible name
# carries the model currently selected, and a stray dialog left over from something else will
# absorb the click — so each attempt clears those first, then presses, then confirms the dialog
# is really there rather than assuming the press worked.
_PICKER_IS_OPEN_JS = """() => ({
    dialogCount: document.querySelectorAll('[role="dialog"]').length,
    searchInputCount: document.querySelectorAll('input[placeholder*="Search models"]').length,
})"""

# Is the point we are about to click actually ON the button? The option finder has asked this
# for months and the opener never did, which is the whole difference between a click that is
# swallowed silently and one that says so.
_POINT_HITS_THE_BUTTON_JS = with_slot_stop("""(pt) => {
    const b = document.querySelector('button[aria-label*="Selected model"], button[aria-label*="Click to change"]');
    if (!b) return {hit: false, what: 'button gone'};
    const at = document.elementFromPoint(pt.x, pt.y);
    if (!at) return {hit: false, what: 'nothing at the point'};
    if (at === b || b.contains(at)) return {hit: true};
    const cls = (at.className || '').toString().slice(0, 60);
    return {hit: false, what: at.tagName + (cls ? '.' + cls : '')};
}""")


async def _press_the_picker_button(page, model_btn_selector, search_selector, bx):
    """Press the model-selector button until the picker is really open. Returns (how, why_not).

    THREE WAYS, BECAUSE ONE OF THEM GETS SWALLOWED AND WE CANNOT TELL WHICH IN ADVANCE.
    The coordinate click is first and stays first: locator.click() genuinely does hang on this
    React app mid-render, which is why it was abandoned. But a coordinate click has its own
    failure — anything painted over the button absorbs it, and the click reports success either
    way. Measured on the live site with the window at its normal size, a point sitting under a
    sticky panel gave: mouse click, no dialog; element.click(), dialog open. Both are one line.

    Twenty-four models failed a whole run with "Model selection never switched", the picker
    never having opened at all, while a second mechanism that would have worked went untried.
    So: try the cheap one, check, and fall back rather than fail the model.
    """
    ways = [
        ('mouse', lambda: page.mouse.click(bx['x'], bx['y'])),
        ('element.click()', lambda: page.evaluate(with_slot_stop("""() => {
            const b = document.querySelector('button[aria-label*="Selected model"], button[aria-label*="Click to change"]');
            if (b) b.click();
        }"""))),
        ('a forced click', lambda: page.locator(model_btn_selector).first.click(
            timeout=5000, force=True)),
    ]
    why = 'no attempt ran'
    for how, press in ways:
        if how == 'mouse':
            # Report what is really under the point, so a swallowed click is diagnosable
            # instead of being guessed at afterwards.
            try:
                hit = await page.evaluate(_POINT_HITS_THE_BUTTON_JS,
                                          {'x': bx['x'], 'y': bx['y']})
                if not hit.get('hit'):
                    print(f"    select_model: the click point is covered by "
                          f"{hit.get('what')} — going straight to a real click")
                    continue
            except Exception:
                pass
        try:
            await press()
        except Exception as e:
            why = f"{how} raised {str(e).splitlines()[0][:70]}"
            continue
        try:
            # The first way gets the slow-load patience. A FALLBACK does not need it: by then
            # the page has already had ten seconds, and a click that registers at all opens
            # this dialog in well under one — so a long wait here would only add half a minute
            # to every genuine failure.
            await page.locator(search_selector).first.wait_for(
                state="visible", timeout=10000 if how == 'mouse' else 4000)
            return how, None
        except Exception:
            state = await page.evaluate(_PICKER_IS_OPEN_JS)
            why = (f"{how} at ({bx['x']:.0f},{bx['y']:.0f}) left no search box — {state}")
    return None, why


async def _open_the_model_picker(page, model_btn_selector, search_selector):
    modal_open = False
    _open_fail_reason = None
    for attempt in range(3):
        try:
            # Clear any stray dialogs before trying — they can absorb the click
            if await page.evaluate("() => !!document.querySelector('[role=\"dialog\"]')"):
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(200)

            btn = page.locator(model_btn_selector).first
            await btn.wait_for(state="visible", timeout=15000)
            # Open via a REAL mouse-coordinate click. locator.click() HANGS on
            # this React app when the page is mid-render (confirmed live on a slow-
            # load day: the click "succeeds" but is swallowed, leaving the picker
            # closed or half-open). Mouse coords are reliable.
            # SCROLL FIRST (2026-07-11 fix): confirmed live the button can
            # sit above the viewport (rect.y negative — e.g. after landing
            # on a page mid-scroll from a prior model's state) even though
            # offsetParent !== null still reports it as "visible". A click
            # at those coordinates hits nothing, no dialog opens, and the
            # whole 3-attempt retry loop was doomed regardless of how many
            # times it retried — this, not any stale selection state, was
            # the real cause of the repeated "Bria" stuck-selector error.
            _bx = await page.evaluate(with_slot_stop("""() => {
                const b = document.querySelector('button[aria-label*="Selected model"], button[aria-label*="Click to change"]');
                if (!b) return {found: false};
                b.scrollIntoView({block: 'center', inline: 'center'});
                const r = b.getBoundingClientRect();
                return {
                    found: true, visible: VISIBLE(b),
                    ariaLabel: b.getAttribute('aria-label'),
                    x: r.left + r.width/2, y: r.top + r.height/2,
                    vh: window.innerHeight,
                    dialogCount: document.querySelectorAll('[role="dialog"]').length,
                };
            }"""))
            if not _bx.get('found') or not _bx.get('visible'):
                _open_fail_reason = f"attempt {attempt+1}: selector button found={_bx.get('found')} visible={_bx.get('visible')} ariaLabel={_bx.get('ariaLabel')!r} dialogsOpen={_bx.get('dialogCount')}"
                raise Exception("selector button not rendered yet")
            # Off-screen EITHER direction is un-clickable: above the fold
            # (y<0) OR below it (y>viewport height, e.g. scrollIntoView
            # thwarted by an inner scroll container / sticky header). The
            # negative-only check missed the below-fold case — a coordinate
            # click there lands on nothing and no dialog opens.
            _vh = _bx.get('vh') or 100000
            if _bx['y'] < 0 or _bx['y'] > _vh:
                # scrollIntoView can animate (smooth-scroll CSS) rather than
                # jump instantly — give it a moment then re-read the rect
                # once before trusting these coordinates.
                await page.wait_for_timeout(400)
                _bx = await page.evaluate(with_slot_stop("""() => {
                    const b = document.querySelector('button[aria-label*="Selected model"], button[aria-label*="Click to change"]');
                    if (!b) return {found: false};
                    const r = b.getBoundingClientRect();
                    return { found: true, visible: VISIBLE(b),
                             x: r.left + r.width/2, y: r.top + r.height/2, vh: window.innerHeight };
                }"""))
                _vh2 = _bx.get('vh') or 100000
                if not _bx.get('found') or not _bx.get('visible') or _bx['y'] < 0 or _bx['y'] > _vh2:
                    _open_fail_reason = f"attempt {attempt+1}: button still off-screen after scroll settle (y={_bx.get('y')})"
                    raise Exception("selector button off-screen")
            _how, _why = await _press_the_picker_button(page, model_btn_selector,
                                                        search_selector, _bx)
            if not _how:
                _open_fail_reason = f"attempt {attempt+1}: {_why}"
                raise Exception("picker did not open")
            if _how != 'mouse':
                print(f"    select_model: the coordinate click was swallowed — opened the "
                      f"picker with {_how} instead")
            modal_open = True
            break
        except Exception:
            if attempt < 2:
                await page.wait_for_timeout(500)
    # The reason travels with the verdict. "Could not open the picker" on its own is
    # unactionable; which of the three attempts failed and how is what makes a failure log
    # worth reading afterwards.
    return modal_open, _open_fail_reason


# SELECT THE MODEL: open the picker, search it, click the option, close up.
#
# ONE ATTEMPT'S WORTH. The caller wraps this in a verify-and-retry loop, because clicking the
# right option and the page ACTUALLY switching are two different things — that gap is what
# submitted the wrong model more than once, and it is why verification lives outside this and
# not inside it.
#
# Every failure is CAUGHT AND RETURNED rather than raised. The caller has to distinguish "this
# attempt failed, try again" from "three attempts failed, fail loudly with the reason", and an
# exception escaping here would collapse those into one.
async def _try_to_select_the_model(page, model_name, model_btn_selector, search_selector,
                                   target_core, verify_attempt):
    selection_error = None
    try:
      # Step 1: Click the combobox button to open the model selector modal.
      # Retry up to 3 times — a stray dialog or degraded page state (e.g. after an
      # HTTP error retry cycle) can prevent the picker from opening on the first click.
      modal_open, _open_fail_reason = await _open_the_model_picker(page, model_btn_selector, search_selector)

      if not modal_open:
          print(f"    select_model: could not open picker for '{model_name}': {_open_fail_reason}")
          raise Exception(f"Could not open model selector modal for '{model_name}'")

      # Step 1.5: Ensure gallery/grid view is active in the model picker modal.
      # The modal has a pair of small icon buttons (gallery = 2×2 grid, list = lines).
      # We always want gallery view so the model card structure matches what we click.
      try:
          coords = await page.evaluate(with_slot_stop("""() => {
              const dialog = document.querySelector('[role="dialog"]');
              if (!dialog) return null;
              const allBtns = Array.from(dialog.querySelectorAll('button'));

              // Strategy 1: aria-label or title containing gallery/grid
              let galleryBtn = allBtns.find(b => {
                  const label = (b.getAttribute('aria-label') || b.getAttribute('title') || '').toLowerCase();
                  return label.includes('gallery') || label.includes('grid');
              });

              // Strategy 2: SVG button whose SVG has 4+ <rect> elements (2×2 grid icon)
              if (!galleryBtn) {
                  galleryBtn = allBtns.find(b => {
                      if (!VISIBLE(b)) return false;
                      const svg = b.querySelector('svg');
                      return svg && svg.querySelectorAll('rect').length >= 4;
                  });
              }

              // Strategy 3: first of a pair of small icon-only buttons (view toggles)
              if (!galleryBtn) {
                  const iconBtns = allBtns.filter(b => {
                      if (!VISIBLE(b)) return false;
                      const hasSvg = !!b.querySelector('svg');
                      const r = b.getBoundingClientRect();
                      return hasSvg && b.innerText.trim() === '' && r.width < 50 && r.height < 50;
                  });
                  if (iconBtns.length >= 2) galleryBtn = iconBtns[0];
              }

              if (!VISIBLE(galleryBtn)) return null;

              // If already active/selected, nothing to do
              const active = galleryBtn.getAttribute('aria-pressed') === 'true'
                  || galleryBtn.getAttribute('data-active') === 'true'
                  || galleryBtn.getAttribute('data-state') === 'active'
                  || galleryBtn.classList.contains('active')
                  || galleryBtn.classList.contains('selected');
              if (active) return null;

              const r = galleryBtn.getBoundingClientRect();
              return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
          }"""))
          if coords:
              print(f"    ensure_gallery_view: clicking at ({coords['x']:.0f},{coords['y']:.0f})")
              await page.mouse.click(coords['x'], coords['y'])
              await page.wait_for_timeout(200)
      except Exception:
          pass

      # Step 2: Fill the model name into the search box inside the dialog.
      # Strip bracket characters that confuse the search filter (e.g. "Wan v2.1 [Pro]")
      try:
          search = page.locator(search_selector).first
          search_term = model_name.replace('[', '').replace(']', '').replace('{', '').replace('}', '').strip()
          await search.fill(search_term, timeout=5000)
          # Let the site's async filter actually apply before we probe+click.
          # Without this, the first probe can read the PRE-filter list, grab a
          # match's coordinates, and then the list re-renders as the filter lands
          # — so the click hits whatever shifted into that spot (leaving the page
          # on the previous model). A short settle removes that race.
          await page.wait_for_timeout(300)
      except Exception:
          raise Exception(  # noqa: B904 - the underlying timeout adds noise, not information
              f"Could not type in model search box for '{model_name}'") from None

      # Step 3: READINESS-poll until the target option actually renders in the
      # filtered list (slow-load safe — the list can take seconds to filter),
      # then MOUSE-CLICK it at its coordinates. We do NOT use locator.click on
      # the option: on this React app it is silently SWALLOWED (reports success
      # but never selects), which left the picker open on a random model and was
      # the root cause of the wrong-model submissions. Coordinate clicks work.
      coords = None
      coords, _probe_result = await _find_the_option_coords(page, target_core)

      if not coords:
          print(f"    select_model: '{model_name}' attempt {verify_attempt+1}: totalCount={_probe_result.get('totalCount')} — no matching option found in picker")
          raise Exception(f"Model '{model_name}' option never appeared in picker (slow load / not found)")

      print(f"    select_model: mouse-clicking '{model_name}' option at ({coords['x']:.0f},{coords['y']:.0f})")
      await page.mouse.click(coords['x'], coords['y'])

      # Readiness: wait for the picker to CLOSE (selection registered). If it doesn't, the
      # Step 4 verify below is the real ground-truth check and will trigger a retry — so a
      # picker that stays up isn't fatal here.
      #
      # NO VISIBLE DIALOG, rather than NO DIALOG AT ALL — and that distinction is worth six
      # seconds per model. `wait_for_selector(state="detached")` on a selector that matches
      # several elements waits for EVERY match to leave the document, so a single dialog that
      # stays mounted and hidden anywhere on the page makes it impossible to satisfy. It then
      # burns its whole 6s timeout on every single model, after the picker has already shut.
      #
      # Demonstrated on a page shaped like the real one — one hidden mounted dialog plus a
      # picker that really does close: the old wait timed out at 6,016 ms, this resolves in 12.
      # Across a 1,147-model run that is close to two hours of doing nothing.
      #
      # It still WAITS when the picker genuinely stays open (verified separately), which is the
      # half that matters: a fix that just returned immediately would quietly remove the
      # readiness check this exists to be.
      try:
          # wait_for_function, not evaluate - the same JavaScript through a different door,
          # and the only call of its kind in the engine that carries this rule.
          await page.wait_for_function(with_slot_stop(
              """() => {
                  const dialogs = Array.from(document.querySelectorAll('[role="dialog"]'))
                  return !dialogs.some(d => VISIBLE(d))
              }"""), timeout=6000)
      except Exception:
          await page.keyboard.press("Escape")
          await page.wait_for_timeout(200)

    except Exception as _sel_e:
      selection_error = _sel_e
    # THE ERROR COMES BACK rather than escaping. The caller has to tell 'this attempt
    # failed, try again' from 'three attempts failed, fail loudly and say why', and an
    # exception thrown from here collapses those into one.
    return selection_error



# ─────────────────────────────────────────────
# SELECT MODEL ON PAGE
# ─────────────────────────────────────────────
async def select_model_on_page(page, model_name, *, attempts=3):
    """Open the model selector modal and choose the correct model.

    The selector button has role="combobox" aria-haspopup="dialog"
    and aria-label starting with "Selected model:"

    attempts is how many times to try the whole open→search→click→verify cycle. A run
    wants all three, because each retry bounces the page to force a remount and that is
    what clears a stuck selector — worth ~90-110s to avoid failing a model outright. The
    two SCANNERS pass 1: they walk the entire catalog, most of a scan's selection failures
    are models that genuinely are not on the page they are looking at, and spending three
    page loads per miss across a thousand models would add hours. They get the part that
    matters — the exact-name match — at the speed they need.
    """
    # The model selector button has aria-label "Selected model: X. Click to change."
    # Do NOT use 'button[aria-expanded="false"][role="combobox"]' — it matches
    # the filter dropdowns (All Generations / All Statuses) which are the wrong buttons.
    model_btn_selector = 'button[aria-label*="Selected model"], button[aria-label*="Click to change"]'

    # Search input inside the model picker dialog.
    # Confirmed placeholder: "Search models, descriptions, or vendors..."
    # Scoped to [role="dialog"] to avoid matching the global page search bar.
    search_selector = '[role="dialog"] input[placeholder*="Search models"]'

    # The model this selection MUST end on, verified after the click.
    # BUG FIX: this used to split at the FIRST '[' and keep only the prefix — but
    # many real model names CONTAIN brackets ("[Small]", "[Pro]", "[Medium]"),
    # so "Stable Audio 3 [Small] SFX Outpainting" collapsed to "stable audio 3",
    # which then loosely matched/verified the WRONG variant ("...SFX Base
    # Outpainting"). Strip ONLY our own trailing "[TYPE]" disambiguation suffix
    # (I2I/A2A/T2V/…) — an all-caps/digit code at the very end — and keep the
    # rest of the name intact, so matching + verification are on the FULL name.
    # ONLY the exact "[TYPE]" codes discovery itself appends (verified against
    # the catalog: name-minus-platform_name is always one of these seven). We
    # deliberately do NOT strip any other trailing bracket — a maker-named
    # qualifier like "[Small]", "[Pro]", "[Edit]", or even "[3D]" is part of the
    # real model name and must stay, so we match the site's actual name.
    # `model_name` here is ALREADY the real site name — run_model passes
    # model.get('platform_name', name), and platform_name is the maker's exact
    # name with NO suffix (our internal "[TYPE]" disambiguation lives only on
    # `name`, and only ever when platform_name is also set). So we do NOT strip
    # any bracket: some models legitimately have "[T2I]"-style codes in their
    # REAL name, and stripping would then mangle the target. Just normalize
    # whitespace + case and match the FULL real name exactly.
    # _norm_name and the selector-button reader are module-level now. Both used to be
    # defined again right here — the reader byte-for-byte identical to
    # _read_selected_model_name 350 lines above it, under a different name. Two names for
    # one read of one button is how the pre-Create guard and this verification ended up
    # applying two different matching rules to the same string.
    _target_core = _norm_name(model_name)

    # Whole selection (open → search → click) is wrapped in a verify-and-retry
    # loop. A click that reports success but leaves the page on the WRONG model
    # (e.g. the page's default model, VEED (Avatars) on /text-to-video) used to
    # go undetected — we'd then fill and submit the wrong model, and the watcher
    # would search Usage History for the intended name and never find it
    # ("never appeared → failed"). Now we confirm the selector button actually
    # shows the target, retry if not, and fail loudly rather than submit wrong.
    last_seen = ''
    _target_url = page.url
    for verify_attempt in range(max(1, attempts)):
      # A failed attempt often means the SELECTOR'S OWN persisted state is
      # stuck (confirmed live: it survives a same-URL reload — it's carried in
      # localStorage/similar, not just React memory). Two models in the same
      # category (e.g. two /video-to-video models) share one URL, so a plain
      # reload of that URL just restores the same stuck selection. Bouncing
      # through an unrelated page first and then back forces a real remount
      # that actually drops the stuck state, instead of guaranteeing the same
      # doomed retry 3 times in a row (this was costing ~90-110s per attempt).
      if verify_attempt > 0:
          try:
              await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=15000)
              # AND ACTUALLY DELETE THE REMEMBERED SELECTION, rather than hoping a remount
              # drops it. The bounce above was written because the stuck selection survives a
              # same-URL reload — which is exactly what "it is kept in storage" means, and
              # storage survives the bounce too. Twenty-four models failed a run still showing
              # the model before them, several of them after all three bounces.
              #
              # BY NAME, AND NOTHING THAT COULD BE A SIGN-IN. Clearing storage wholesale would
              # log the browser out mid-run and cost far more than it saved, so only keys that
              # name a model are touched, and any key that looks like credentials is left alone
              # even if it does.
              await page.evaluate("""() => {
                  const drop = [];
                  for (const store of [localStorage, sessionStorage]) {
                      for (let i = 0; i < store.length; i++) {
                          const k = store.key(i);
                          if (!k) continue;
                          if (!/model/i.test(k)) continue;
                          if (/auth|token|session|cred|user|account|sign|login/i.test(k)) continue;
                          drop.push([store, k]);
                      }
                  }
                  for (const [store, k] of drop) { try { store.removeItem(k); } catch (e) {} }
                  return drop.map(d => d[1]);
              }""")
              await page.wait_for_timeout(300)
              await page.goto(_target_url, wait_until="domcontentloaded", timeout=15000)
              await _wait_for_page_ready(page, _target_url)
              await ensure_table_view_and_close_nav(page)
          except Exception:
              pass
      selection_error = None
      selection_error = await _try_to_select_the_model(
          page, model_name, model_btn_selector, search_selector, _target_core,
          verify_attempt)

      # Step 4: VERIFY the page actually switched to the target model. Reading
      # the selector button is the ground truth — a click that "succeeded" but
      # left the default model loaded is caught here.
      # SPEED: poll the selector button (returns the instant the selection
      # registers) instead of a blind 400ms settle then a single read. In the
      # common case this returns in ~100ms; the longer patience in the miss case
      # actually REDUCES false "wrong model → retry" churn.
      last_seen = ''
      # Up to ~2.6s (was ~0.8s) — exits INSTANTLY the moment the target shows, so
      # the fast/common case is unchanged. The extra patience only kicks in when
      # the selection is slow to REGISTER on the page (the exact transient behind
      # "never switched — page still shows <previous model>"): catching it here
      # avoids the ~90-110s page-reload retry that would otherwise fire.
      for _v in range(26):
          last_seen = await _read_selected_model_name(page)
          if _norm_name(last_seen) == _target_core:
              break
          await page.wait_for_timeout(100)
      last_low = _norm_name(last_seen)
      # EXACT match — a substring check (the old code) would verify a
      # near-identical WRONG model as correct (e.g. "Bernini-R" is inside
      # "Bernini-R (Edit)"; 544 such collisions in the catalog).
      if last_low and last_low == _target_core:
          if verify_attempt > 0:
              print(f"    select_model: verified '{model_name}' loaded (attempt {verify_attempt + 1})")
          return   # selection confirmed on the page
      print(f"    select_model: page shows {last_seen!r}, expected {model_name!r}"
            + (f" (open/click error: {selection_error})" if selection_error else "")
            + f" — retrying ({verify_attempt + 1}/{max(1, attempts)})")
      await page.wait_for_timeout(400)

    # All attempts failed to land on the right model — fail LOUDLY so run_model
    # marks it failed instead of silently filling + submitting the wrong model
    # (the VEED-Avatars-instead-of-Cosmos bug).
    # WHICH OF THE TWO IT WAS, in the message that gets stored. "Never switched" covers a
    # picker that never opened AND a click that did not take, and those have opposite cures —
    # a whole run of twenty-four of these could not be told apart afterwards because the only
    # place the difference was written was a print nobody kept.
    raise Exception(
        f"Model selection never switched to '{model_name}' — page still shows "
        f"'{last_seen or 'unknown'}' after {max(1, attempts)} attempt(s)"
        + (f" · last attempt: {selection_error}" if selection_error else
           " · the picker opened and the option was clicked, but the page did not change")
    )


# ─────────────────────────────────────────────
# RUN A SINGLE MODEL
# ─────────────────────────────────────────────
_MODEL_SELECTOR_CSS = (
    'button[role="combobox"][aria-haspopup="dialog"], '
    'button[aria-label*="Selected model"], '
    'button[aria-label*="Click to change"]'
)


# A page that failed to load at all (Cloudflare worker exception, Chrome's
# own network-error page, a bare 5xx) has no signed-in indicator either — so
# every "not logged in" check below used to slap a "please sign in" overlay
# on top of a genuinely DEAD site, telling the user to log in when the real
# problem was the site being down. Confirmed live against dev.example.com
# mid-outage: it showed "Sign-in Required" over a literal Cloudflare
# "Error 1101 — Worker threw exception" page. This check runs first and
# gates the login checks below.
_ERROR_PAGE_CHECK_JS = """() => {
    const b = document.body ? document.body.innerText : '';
    const t = document.title || '';
    // WHICH KIND OF BROKEN, not merely whether. Returns 'app-crash', 'infrastructure', or ''
    // — and the empty string is deliberate, so every caller that only wants a yes/no keeps
    // working unchanged: '' is falsy and either name is truthy. One rule, one place, no
    // second copy of the wording to drift out of step.
    //
    // WHY THE DISTINCTION EARNS ITS KEEP. The two need opposite treatment and were getting
    // the same one. An infrastructure failure — a 5xx, a Cloudflare page, dev's HTTP Basic
    // Auth prompt — has to be waited out patiently, about twenty seconds between tries,
    // because re-navigating every few seconds wipes a half-typed sign-in box (reported in
    // exactly those words: "refreshes every 3 seconds, not enough time to sign in"). The
    // site's OWN crash is the opposite: there is no login box on that page, nothing to
    // protect, and waiting cannot help because a thrown exception does not un-throw. It
    // clears on a reload or not at all.
    //
    // Reported with the page on screen and the run still going: "still stuck, it needs to
    // reload until it starts working again". It was reloading — twice quickly, then once
    // every twenty seconds, against the site root. That is the patient treatment applied to
    // the impatient case.
    if (/Application error: a (client|server)-side exception/i.test(b)) return 'app-crash';
    return (
        b.includes('Worker threw exception') ||
        t.includes('Worker threw exception') ||
        // THE SITE'S OWN CRASH, which every other entry in this list misses.
        //
        // Reported with the page on screen: "the automation page errored out but for some
        // reason its not selecting refresh in order to recover". It was not refusing to
        // recover — it never knew anything was wrong. Every other test here is for an
        // INFRASTRUCTURE failure: a Cloudflare page, an HTTP 5xx, a dead worker, a
        // chrome-error: URL. A client-side exception in the site's own application is served
        // as an ordinary 200 with a plain sentence in the body, so this check answered "the
        // page is fine" and the run carried on against a dead page.
        //
        // It also explains the model-selection failures that report the page showing
        // 'unknown': there is no model-selector button to read on a crashed page, so the
        // readback comes back empty and three attempts are spent on it.
        //
        // Both wordings of the site's own crash are handled by the early return above; these
        // are the infrastructure failures, which want the patient treatment instead.
        /Error 1\\d{3}/.test(b) ||
        b.includes("This page isn't working") ||
        b.includes('HTTP ERROR 5') ||
        (b.includes('Cloudflare') && b.includes('Ray ID')) ||
        window.location.protocol === 'chrome-error:'
    ) ? 'infrastructure' : '';
}"""


# HOW MANY TIMES TO RELOAD A CRASHED PAGE, and why it is not two.
#
# Established by hand, by the owner, with the run going: "i just fixed it by manually clicking
# refresh twice". Two was what it took THAT time — so two is the floor, not the ceiling, and a
# fix that stops at exactly the number seen once will fail the first time the site needs three.
# The follow-up asked for the general form: "cant you watch for that code and keep refreshing if
# you see it?"
#
# So: keep reloading while it is still crashed, up to this many times, with a short gap. Bounded
# rather than endless because a page that is still throwing after this many fresh loads is not a
# transient any more, and at that point the patient outage loop is the honest place to be — it
# says so on screen instead of hammering silently.
_CRASH_RELOAD_TRIES = 6
_CRASH_RELOAD_GAP_MS = 1200


_STORAGE_IN_USE_JS = """async () => {
    // HOW MUCH THE SITE'S ORIGIN IS HOLDING, asked at the moment it crashed.
    //
    // Proposed while watching it happen: "the bug could be caused by the cache size too
    // possibly". It is a real candidate and, unusually, a decidable one — running out of
    // storage quota is a known cause of exactly the client-side exception the site serves, and
    // it would explain the part that otherwise makes no sense: "it doesnt do it when manually
    // using the app only in automation". The automation profile has been accumulating for
    // weeks (474MB when this was written, 332MB of it HTTP cache and 53MB IndexedDB); a person
    // opening the site in their own browser carries a fraction of that.
    //
    // Measured rather than argued, and measured WHEN IT BREAKS rather than afterwards, because
    // afterwards is a different number. A few crashes with their usage beside them either show
    // a threshold or rule the idea out — both of which are worth more than the debate.
    try {
        if (!navigator.storage || !navigator.storage.estimate) return null;
        const e = await navigator.storage.estimate();
        return {usedMB: Math.round((e.usage || 0) / 1048576),
                quotaMB: Math.round((e.quota || 0) / 1048576),
                pct: e.quota ? Math.round((e.usage / e.quota) * 100) : null};
    } catch (err) { return null; }
}"""


async def storage_in_use(page):
    """{usedMB, quotaMB, pct} for the page's origin, or None. Never raises."""
    try:
        return await page.evaluate(_STORAGE_IN_USE_JS)
    except Exception:
        return None


async def the_page_is_dead(page, ask_seconds=10):
    """Can this page still be DRIVEN at all? True when it cannot, whatever the reason.

    NOT the same question as recover_if_the_page_crashed's, and conflating them cost a run.
    That one asks "is the site showing its own error screen", which a reload fixes. This one
    asks whether the page object itself is still usable — closed, renderer crashed, target
    gone — and the only cure is a NEW page (Playwright's own guidance: after a crash, ongoing
    and subsequent operations throw; a reload does not bring it back, measured 2026-08-25).

    WHY IT IS ASKED WITH A REAL QUESTION rather than page.is_closed(): a crashed page is NOT
    closed. is_closed() answers False for it forever, which is exactly how a resumed run
    burned ~180 models in forty seconds — each one selected, each one instantly "Page
    crashed", the loop's browser-still-there guard waving every one of them through. So ask
    the page something trivial and see whether an answer comes back.

    A page that is merely FROZEN (the site's infinite re-render) answers nothing either, and
    is likewise counted dead — that is right: a page that cannot answer 1+1 in ten seconds
    cannot fill a form, and a fresh one costs seconds.

    Never raises. False on doubt is deliberately NOT the default here — an unanswerable page
    is dead by definition, and the cost of being wrong is one browser relaunch.
    """
    if page is None:
        return True
    try:
        if page.is_closed():
            return True
    except Exception:
        return True
    try:
        await _asyncio.wait_for(page.evaluate("1"), ask_seconds)
        return False
    except Exception:
        return True


async def recover_if_the_page_crashed(page, where=""):
    """Reload a page showing the site's own crash screen, until it stops showing it.

    Returns True if it had to recover, False if the page was fine (the common case, and it
    costs one evaluate).

    WHY THIS IS SEPARATE FROM _wait_for_page_ready, which already reloads: that runs when a
    page is LOADED, and the crash does not happen then. Verbatim from the run of 20 August,
    with the crash on screen and the run still working through its queue — models were
    navigating, finding their form, filling it, and only then dying:

        HeyGen Avatar 4 — No matching job ever appeared in the account queue

    That is what pressing Create on a page that died mid-fill looks like. The page was healthy
    when we arrived and dead by the time it mattered, so a check at the door could never see
    it. This is the check for the moments in between.
    """
    try:
        kind = await page.evaluate(_ERROR_PAGE_CHECK_JS)
    except Exception:
        return False              # cannot ask; not worth reloading a page on a guess
    if kind != 'app-crash':
        return False              # fine, or an outage the patient loop owns
    label = (" " + where) if where else ""
    # MEASURED BEFORE THE RELOAD, because a reload is exactly what would change it. The caller
    # records this beside the model and the step; see _STORAGE_IN_USE_JS for why.
    used = await storage_in_use(page)
    if used:
        print(f"    (the site's origin was holding {used.get('usedMB')}MB of "
              f"{used.get('quotaMB')}MB when it threw)")
    recover_if_the_page_crashed.last_storage = used
    # THE EVIDENCE GOES DOWN BEFORE THE RELOAD WIPES IT — the errors the page emitted before
    # dying are exactly what its own crash screen says to go and look at.
    record_crash_evidence(page, where=where)
    for _try in range(1, _CRASH_RELOAD_TRIES + 1):
        print(f"    the site threw its own error page{label} — reloading "
              f"({_try}/{_CRASH_RELOAD_TRIES})")
        try:
            await page.reload(wait_until="domcontentloaded", timeout=30000)
        except Exception:
            pass
        await page.wait_for_timeout(_CRASH_RELOAD_GAP_MS)
        try:
            if await page.evaluate(_ERROR_PAGE_CHECK_JS) != 'app-crash':
                print("    the page came back")
                return True
        except Exception:
            pass
    print("    still throwing after %d reloads — handing over to the outage wait"
          % _CRASH_RELOAD_TRIES)
    try:
        await _wait_for_site_recovery(page, BASE_URL)
    except Exception:
        pass
    return True


async def keep_recovering_the_page(page, where="", interval_s=10):
    """A watchdog that reloads this page within seconds of the site's crash screen appearing —
    for as long as the page lives, whatever the page is doing.

    WHY THE CHECKPOINTS WERE NOT ENOUGH. recover_if_the_page_crashed runs at three moments:
    before a model starts, before Create is pressed, and after a failure. Between those moments
    a page can sit for minutes — a long generation wait, the concurrency cap, the drain — and
    the app keeps OTHER pages open that have no checkpoints at all: the watcher's tab, the
    mesh-render tab, a viewer window. Reported with the crash filling a whole window: "why is
    this not getting refreshed in the secondary browser whenever it shows up?" Because nothing
    was looking at that page at that moment. This looks every few seconds.

    RUNS BESIDE THE PAGE as its own task, started where the page is created, and dies with it:
    a closed page ends the loop silently. Every cycle is guarded — a watchdog that could crash
    a run would be a poor trade for a reload. It reuses recover_if_the_page_crashed wholesale,
    so what a recovery IS (how many reloads, when to hand over to the outage wait) stays
    written in exactly one place.

    CHEAP ON PURPOSE: one evaluate per cycle per page, nothing when the page is healthy, and
    the interval is seconds rather than milliseconds because the crash page is a parked state,
    not a race.
    """
    import asyncio as _aio
    while True:
        try:
            await _aio.sleep(interval_s)
        except Exception:
            return
        try:
            if page.is_closed():
                return
        except Exception:
            return
        try:
            await recover_if_the_page_crashed(page, where=where)
        except Exception:
            # One bad cycle is not a reason to stop watching; the next one asks again.
            pass


def _attach_crash_sniffer(page):
    """A rolling buffer of this page's own JavaScript errors, kept from birth.

    THE CRASH SCREEN'S OWN INSTRUCTION is "see the browser console for more information" — and
    nothing ever did: by the time the app notices the screen, the error that caused it is long
    emitted, and console events cannot be read after the fact. So every watched page remembers
    its last few errors as they happen, and the recovery empties that memory into the evidence
    file the moment the crash screen is seen. Asked for directly: "can you sniff out what you
    think the cause of it might be, i know its on the websites side."
    """
    from collections import deque
    import time as _t
    if getattr(page, "_otoy_errors", None) is not None:
        return
    buf = deque(maxlen=12)
    page._otoy_errors = buf

    def _page_error(err):
        try:
            buf.append({"when": _t.strftime("%H:%M:%S"), "kind": "uncaught",
                        "text": str(err)[:600]})
        except Exception:
            pass

    def _console(msg):
        try:
            if msg.type in ("error",):
                buf.append({"when": _t.strftime("%H:%M:%S"), "kind": "console",
                            "text": (msg.text or "")[:600]})
        except Exception:
            pass

    try:
        page.on("pageerror", _page_error)
        page.on("console", _console)
    except Exception:
        pass


def _evidence_path():
    """Where crash evidence lands. A function so a suite can point it at a sandbox — writing
    test rows into the real evidence file would salt the very record it exists to keep clean."""
    import os as _os
    return _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "logs",
                         "site_crash_evidence.jsonl")


def record_crash_evidence(page, where=""):
    """One line of evidence per crash, into logs/site_crash_evidence.jsonl. Never raises.

    What the web team gets per crash: when, which of our pages, the page's address, the site's
    build stamp if the footer had one earlier, how much storage the site's origin was holding,
    and the last JavaScript errors the page emitted before dying — the exact thing its own
    crash screen says to go and look at.
    """
    import json as _json
    import os as _os
    import time as _t
    try:
        row = {"when": _t.strftime("%Y-%m-%d %H:%M:%S"), "page": where or "?",
               "url": (page.url or "")[:200],
               "storage": getattr(recover_if_the_page_crashed, "last_storage", None),
               "errors": list(getattr(page, "_otoy_errors", []) or [])}
        _os.makedirs(_os.path.dirname(_evidence_path()), exist_ok=True)
        with open(_evidence_path(), "a", encoding="utf-8") as fh:
            fh.write(_json.dumps(row, ensure_ascii=True) + "\n")
        for e in row["errors"][-3:]:
            print("    [crash-evidence] %s %s: %s" % (e["when"], e["kind"], e["text"][:140]))
        if not row["errors"]:
            print("    [crash-evidence] the page emitted no JavaScript errors before the crash "
                  "screen — recorded that too, because it narrows the cause")
    except Exception:
        pass


def start_crash_watchdog(page, where="", interval_s=10):
    """Attach the watchdog to a page. Fire-and-forget; safe to call anywhere a page is born."""
    import asyncio as _aio
    _attach_crash_sniffer(page)
    try:
        return _aio.create_task(keep_recovering_the_page(page, where=where,
                                                         interval_s=interval_s))
    except Exception:
        return None


_SITE_DOWN_OVERLAY_JS = """() => {
    const ID = '__otoy_site_down_overlay__';
    if (document.getElementById(ID)) return;
    const el = document.createElement('div');
    el.id = ID;
    el.style.cssText = [
        'position:fixed','inset:0','z-index:2147483647',
        'background:rgba(7,7,15,0.92)','backdrop-filter:blur(8px)',
        'display:flex','align-items:center','justify-content:center',
        'font-family:system-ui,-apple-system,sans-serif',
        'pointer-events:none'
    ].join(';');
    el.innerHTML = `
      <div style="pointer-events:auto;background:#0d0d1a;border:1px solid rgba(239,68,68,0.4);border-radius:14px;
                  padding:36px 40px;max-width:440px;width:90%;text-align:center;
                  box-shadow:0 0 0 1px rgba(239,68,68,0.12),0 24px 64px rgba(0,0,0,0.7);">
        <div style="font-size:36px;margin-bottom:16px;">🚧</div>
        <div style="font-size:19px;font-weight:600;color:#ef4444;margin-bottom:10px;">
          Site Unavailable
        </div>
        <div style="font-size:14px;color:#9ca3af;line-height:1.65;margin-bottom:20px;">
          This environment isn't responding right now (server error).<br><br>
          <span style="font-size:12px;color:#6b7099;">
            We'll keep checking automatically and continue as soon as it's back.
          </span>
        </div>
        <button id="__otoy_site_down_overlay_dismiss__" style="cursor:pointer;background:rgba(239,68,68,0.14);
                border:1px solid rgba(239,68,68,0.4);border-radius:8px;color:#ef4444;font-weight:600;
                font-size:13px;padding:9px 18px;font-family:inherit;">Dismiss</button>
      </div>`;
    document.body.appendChild(el);
    const dismissBtn = document.getElementById('__otoy_site_down_overlay_dismiss__');
    if (dismissBtn) dismissBtn.onclick = () => el.remove();
}"""


_SITE_DOWN_OVERLAY_REMOVE_JS = """() => {
    const el = document.getElementById('__otoy_site_down_overlay__');
    if (el) el.remove();
}"""


async def _wait_for_site_recovery(page, base_url, *, stop_requested=None):
    """Call before any 'not logged in' check. No-ops instantly if the page
    loaded fine; otherwise shows a distinct 'Site Unavailable' overlay (not
    the login one) and re-navigates/polls until the error page clears.

    stop_requested is the CALLER'S Cancel check, because the only way out of
    this loop is that check and there are three different Cancel buttons: a run
    writes stop_automation.flag, a catalog scan writes stop_discovery.flag, a
    Popular/Favourites sync writes stop_sync.flag. Defaulting to the run's flag
    for every caller is what made the scan's Cancel a no-op here — and the
    stale-flag direction is just as bad: it reports "stopped" for a scan nobody
    cancelled, and the caller then scans a signed-out page."""
    if stop_requested is None:
        stop_requested = _stop_requested
    # COULD NOT ASK IS NOT THE SAME AS "IT IS FINE", and this probe used to say it was.
    # The identical question is asked three times in this function against the identical script,
    # and the two inside the recovery loop below (`:777`, `:789`) both choose `broken = True` when
    # the evaluate throws. This one — the gate that decides whether recovery is entered AT ALL —
    # was the only one choosing False. Same question, same exception, opposite answers, and the
    # permissive one is the one that matters: a False here skips recovery entirely and hands the
    # caller a broken or signed-out page to scan.
    #
    # A wrong True costs one extra probe: the loop re-asks immediately at `:777` and returns at
    # once if the page is fine. A wrong False costs the run.
    try:
        broken = await page.evaluate(_ERROR_PAGE_CHECK_JS)
    except Exception:
        broken = True
    if not broken:
        return

    print("\n⚠ The site appears to be down (error page detected) — will keep retrying automatically.")
    try:
        await page.evaluate(_SITE_DOWN_OVERLAY_JS)
    except Exception:
        pass

    # Poll patiently. The wait between re-checks is deliberately long (~20s):
    # dev sits behind an HTTP Basic Auth prompt, and this is the exact path a
    # user hits on first run while typing their login. The old 3s loop
    # re-navigated the page out from under them every few seconds, wiping the
    # half-typed sign-in box before they could submit it (user-reported —
    # "refreshes every 3 seconds, not enough time to sign in"). We ALSO re-check
    # the current page BEFORE re-navigating, so a login that just succeeded is
    # detected without a fresh goto() that would discard the authenticated page.
    RECHECK_STEPS = 66  # ~20s, in 300ms interruptible slices
    while broken:
        if stop_requested():
            break
        for _ in range(RECHECK_STEPS):
            if stop_requested():
                break
            await page.wait_for_timeout(300)
        if stop_requested():
            break
        # Recovered on its own (e.g. the user just finished signing in)? Then do
        # NOT navigate — a fresh goto() here would throw away their new session.
        try:
            broken = await page.evaluate(_ERROR_PAGE_CHECK_JS)
        except Exception:
            broken = True
        if not broken:
            break
        # Still broken after the wait — try a fresh load in case it was a real
        # (5xx) outage that has since come back.
        try:
            await page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
        except Exception:
            pass
        try:
            broken = await page.evaluate(_ERROR_PAGE_CHECK_JS)
        except Exception:
            broken = True

    try:
        await page.evaluate(_SITE_DOWN_OVERLAY_REMOVE_JS)
    except Exception:
        pass
    if not stop_requested():
        print("The site is back up.\n")


async def _wait_for_page_ready(page, url_path):
    """Wait for the model selector to appear — and if the page has crashed, reload it.

    THIS IS WHERE A CRASH WENT UNNOTICED, and it is the chokepoint every model passes through.
    The wait timed out after ten seconds, paused another second and a half, and returned as
    though the page were fine — so the run went on to hunt for controls on a dead page. Asked
    directly: "the automation page errored out but for some reason its not selecting refresh in
    order to recover". It never knew to.

    A RELOAD FIRST, NOT THE PATIENT LOOP. The site's own client-side crash almost always clears
    on a reload, and _wait_for_site_recovery is built for a genuine outage: it waits about
    twenty seconds between attempts, deliberately, so it cannot wipe a half-typed sign-in box.
    Spending that on a crash that a two-second reload fixes would cost the run far more than the
    crash does. So: reload twice, quickly, and only hand over to the patient loop if the page is
    still broken — which by then means the site really is down rather than having thrown.
    """
    for _try in range(3):
        try:
            await page.wait_for_selector(_MODEL_SELECTOR_CSS, state="visible", timeout=10000)
            return                              # the form is up; nothing else to do
        except Exception:
            pass
        # No selector. Is the page broken, or merely slow?
        try:
            broken = bool(await page.evaluate(_ERROR_PAGE_CHECK_JS))
        except Exception:
            # COULD NOT ASK IS NOT "IT IS FINE" — the same reasoning as the gate in
            # _wait_for_site_recovery. A page that cannot even run a script is not healthy, and
            # a wrong "broken" costs one reload while a wrong "fine" costs the model.
            broken = True
        if not broken:
            await page.wait_for_timeout(1500)   # just slow — the old fallback, unchanged
            return
        if _try < 2:
            print(f"    page ready: the site is showing an error page — reloading "
                  f"({_try + 1}/2)")
            try:
                await page.reload(wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass
            await page.wait_for_timeout(800)
            continue
        # Still broken after two reloads: this is an outage rather than a thrown exception, and
        # the patient loop is the right tool — it shows the "Site Unavailable" overlay and keeps
        # trying without hammering.
        print("    page ready: still an error page after two reloads — waiting for the site")
        try:
            await _wait_for_site_recovery(page, BASE_URL)
        except Exception:
            pass


async def _navigate_with_retry(page, url, max_retries=5, base_wait=3.0):
    """Navigate to url, retrying on HTTP 5xx or Chrome's own error page.

    Exponential backoff: 3 s → 6 s → 12 s → 24 s between attempts.
    Between retries, navigates back to BASE_URL so the user never sees
    the Chrome 'This page isn't working' error screen during the wait.
    Each wait is interruptible so Cancel responds in ≤500 ms.
    Raises Exception if all attempts fail.
    """
    last_err = "navigation not attempted"
    for attempt in range(max_retries):
        _raise_if_cancelled()      # a Cancel is RunCancelled, never a recordable Exception (A18)
        response = None
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception as e:
            last_err = str(e)

        status = response.status if response else None
        server_error = status is not None and status >= 500

        # Detect Chrome's own error page — rendered even when goto() doesn't raise
        is_error_page = False
        try:
            # THE SHARED RULE, not a third copy of it. This carried its own shorter
            # list — no Cloudflare page, no worker exception, and crucially not the site's own
            # "Application error: a client-side exception has occurred" — so a navigation that
            # landed on a crashed page was retried by nothing and reported as a success.
            is_error_page = await page.evaluate(_ERROR_PAGE_CHECK_JS)
        except Exception:
            pass

        # Success: response received, no server error, no error page
        if response is not None and not server_error and not is_error_page:
            return response

        # Failure — navigate back to home page immediately so the user sees
        # the OTOY studio home page during the wait instead of the error screen
        last_err = f"HTTP {status}" if status else (last_err or "server error")
        if attempt < max_retries - 1:
            wait_s = base_wait * (2 ** attempt)  # 3 → 6 → 12 → 24 seconds
            path = url.split('/')[-1] or url
            print(f"  ↺ {last_err} on /{path} — retrying in {wait_s:.0f}s (attempt {attempt + 1}/{max_retries})")
            # Clear the error page from the browser window immediately
            try:
                await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=10000)
            except Exception:
                pass
            steps = int(wait_s * 2)
            for _ in range(steps):
                _raise_if_cancelled()
                await page.wait_for_timeout(500)

    raise Exception(f"{last_err} on {url} after {max_retries} attempts — page unavailable")

async def select_model_for_a_scan(page, model_name):
    """Choose this model in the picker, the way a SCAN needs it. True if the page really
    ended up on it.

    ONE COPY OF A WRAPPER THAT WAS WRITTEN TWICE, identically, in auto_trainer.py and
    scan_models.py. Both already imported select_model_on_page and both wrapped it the same
    way, so the duplication bought nothing and risked the two drifting — which matters here
    because these scanners WRITE the field data every run later fills from.

    IT USED TO BE ITS OWN IMPLEMENTATION in both, and the loosest of the three in the
    project: it searched on the name with brackets stripped and accepted the first card where
    `first === target || first.includes(target) || target.includes(first)`. That exact rule is
    recorded here as a paid-for bug — it loosely matched and verified the WRONG variant — and
    the live catalogue makes it reachable 1,522 different ways, so asking for FLUX.2 [klein]
    4B could land on any FLUX.2 card. A mis-selection then records one variant's fields under
    another variant's name, arriving fresh from a scan rather than from age.

    attempts=1 DELIBERATELY. The shared version retries three times with a page bounce, which
    is right for a run — it clears a stuck selector and saves the model — but a scan walks the
    whole catalogue and most of its misses are models that genuinely are not on the page being
    looked at. Three page loads per miss across a thousand models would add hours for nothing.
    """
    try:
        await select_model_on_page(page, model_name, attempts=1)
        return True
    except Exception as e:
        print(f'    select_model: {e}')
        try:
            await page.keyboard.press('Escape')
        except Exception:
            pass
        return False
