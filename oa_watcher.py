"""Proving a generation actually finished.

A job being submitted is not a job being done, and the two can be minutes or an hour apart.
This watches the site's own account queue from a separate hidden browser and resolves every
submission to a real outcome.

WHY A SEPARATE BROWSER, AND WHY THE SITE'S API. Both were learned by being wrong. Reading the
visible page's own DOM was fooled in both directions — a job still generating twenty minutes
later was marked done in twenty-eight seconds, and a job that never produced anything at all
was marked started. The account queue is the site's own record and is the only thing that
settles it. The separate browser exists so this polling never disturbs the form the run is
filling in.

TWO-STAGE ON PURPOSE. A model is 'started' when we see the job appear, and only 'succeeded'
when the queue says it completed. Collapsing those into one is how a run reported a clean
sweep of generations that had failed.
"""
import asyncio

from oa_cancel import _stop_requested
import environment_config as _env_cfg
import json
import os as _os
import re
from datetime import datetime

from oa_navigation import (_ERROR_PAGE_CHECK_JS, recover_if_the_page_crashed,
                           start_crash_watchdog)
from oa_slot_boundary import with_slot_stop
from oa_windows import _no_throttle_args
from oa_current_model import RUN, take_heal_gaps, FORM_AT_SUBMIT
from oa_form_prefill import the_form_as_text
from oa_ledger import _ledger
from oa_create import PENDING_CONFIRMATIONS_FILE, click_create, load_pending_confirmations
import browser_session as _bsess
from oa_dashboard import (_cache_thumbnail_local, _fetch_generation_result_url,
                          _mesh_page, capture_mesh_thumbnail_now, generation_id_for,
                          local_clip_for, nudge_the_site_to_draw_it)
from oa_learning import (
    MAX_MODEL_ATTEMPTS, _model_fail_counts, classify_error, learn_from_failure,
    learn_from_success,
)
from oa_model_knowledge import BASE_URL, _save_model_costs, load_model_costs
from oa_navigation import _norm_name


DELAYED_FAILURES_FILE      = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "delayed_failures.json")


# ONE WRITER FOR BOTH OF THESE, AND IT IS THE ONE THE REST OF THE APP ALREADY USES.
#
# They used to differ. This one retried a locked rename six times and raised on the last, with a
# comment explaining exactly why that mattered — and its sibling thirty lines below did a bare
# os.replace, so a transient Windows lock from the virus scanner or the indexer raised straight
# into a watcher pass wrapped in `except Exception`, and the retry note for those models was lost
# with no trace. delayed_failures.json is what decides whether a model gets attempts two and
# three; it was the one WITHOUT the careful handling.
#
# Rather than copy the careful version across, both now call environment_config.atomic_write_json,
# which is strictly better than either: it names its temp file with mkstemp so two writers cannot
# collide on one fixed `.tmp`, it fsyncs before the rename, it retries ten times, and it raises on
# a persistent lock so a caller can report a skipped save rather than believing one happened.
#
# The retry is what makes this safe, not the rename. tests/test_atomic_writes.py used to check
# only for temp-then-replace, which both spellings satisfied.
def save_pending_confirmations(items):
    _env_cfg.atomic_write_json(PENDING_CONFIRMATIONS_FILE, items)


def load_delayed_failures():
    if _os.path.exists(DELAYED_FAILURES_FILE):
        try:
            with open(DELAYED_FAILURES_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def save_delayed_failures(items):
    _env_cfg.atomic_write_json(DELAYED_FAILURES_FILE, items)


# How many past measurements to keep per model. Five is enough for a median to mean
# something and small enough that 1,189 models stay a file worth reading every run.
_HISTORY_KEPT = 5


def _record_model_cost(name, **fields):
    """Merge per-model measured facts into the persistent cache (despite the
    name, also holds non-cost data like duration — kept as one small file
    rather than proliferating one JSON per metric). Only non-None values
    overwrite. Recognized fields: estimated, actual, generation_id,
    result_url, duration (real generation time in seconds, from a confirmed
    success — see #5 time-ETA capture in watch_pending_confirmations)."""
    if not name:
        return
    costs = load_model_costs()
    cur = dict(costs.get(name, {}))
    for k, v in fields.items():
        if v is not None:
            cur[k] = v
    cur["measured_at"] = datetime.now().isoformat()
    # A SHORT HISTORY, so a model can be compared against ITSELF.
    #
    # Everything above is a snapshot that the next run overwrites, which means a model that used
    # to take 30 seconds and now takes 900 reports as a perfectly clean success — nothing in the
    # app can see the difference. That is the one class of site regression no amount of reading
    # the current run can find.
    #
    # Bounded to the last few, and only durations and credit estimates: this file already holds
    # 1,189 models and is read on every run, so it is not allowed to grow without limit.
    if fields.get("duration") is not None or fields.get("estimated") is not None:
        hist = list(cur.get("history") or [])
        hist.append({"at": cur["measured_at"],
                     "duration": fields.get("duration") or cur.get("duration"),
                     "estimated": fields.get("estimated") or cur.get("estimated")})
        cur["history"] = hist[-_HISTORY_KEPT:]
    costs[name] = cur
    _save_model_costs()


def _parse_credits(text):
    """Parse a credits number out of label text — 'CREDITS REQUIRED: 210',
    '807,240 credits available', '1.2k credits', '3M' — into an int, or None if
    no number is present. Handles thousands commas and k/m suffixes."""
    if not text:
        return None
    import re as _re
    m = _re.search(r'([\d][\d,]*(?:\.\d+)?)\s*([kmb])?', str(text), _re.I)
    if not m:
        return None
    try:
        num = float(m.group(1).replace(',', ''))
    except Exception:
        return None
    mult = {'k': 1e3, 'm': 1e6, 'b': 1e9}.get((m.group(2) or '').lower(), 1)
    return int(round(num * mult))


async def _read_credit_balance(page):
    """Read the signed-in account's current credit balance from the credits
    pill's aria-label ('807,240 credits available…') as an int, or None."""
    try:
        txt = await page.evaluate(r"""() => {
            const el = document.querySelector('[aria-label*="credits available" i]');
            if (el) return el.getAttribute('aria-label');
            return null;
        }""")
        return _parse_credits(txt)
    except Exception:
        return None


async def read_the_site_build(page, dashboard):
    """Note which build of the site this run is testing, once. Never raises.

    WHY IT EXISTS. Every website bug the app writes up carried this line:

        DEV BUILD NUMBER:
          >>> ADD THIS BEFORE SENDING — the app does not know it <<<

    and it was the first thing the web team asks for. The app does know it: the site prints it
    in its own footer, on every page, in a paragraph of its own —

        Dev build {dev-ssm_v3.15.7} Aug 21, 2026

    So it is read from the page the watcher already has open and kept with the run, and the
    ticket carries it. Read ONCE — the build cannot change under a running run, and a per-cycle
    lookup would be a DOM query every forty seconds for a value that never moves.

    Falls back to leaving it unset, in which case the ticket asks for it exactly as before. It
    is never guessed at: a wrong build number is worse than a blank one.
    """
    try:
        if getattr(dashboard, "site_build", None):
            return
        txt = await page.evaluate(r"""() => {
            for (const el of document.querySelectorAll('p,span,div,footer')) {
                if (el.children.length) continue;
                const t = (el.textContent || '').trim();
                if (t.length < 120 && /build/i.test(t) && /v\d+\.\d+/i.test(t)) return t;
            }
            return null;
        }""")
        if txt and str(txt).strip():
            dashboard.site_build = str(txt).strip()
            print(f"  [Watcher] the site says it is: {dashboard.site_build}")
    except Exception:
        pass


async def _refresh_credits_spent(page, dashboard):
    """Re-read the account's LIVE credit balance mid-run and push it to the
    dashboard so 'Credits Spent' (credit_balance_start − current) ticks up in
    REAL TIME as generations confirm — instead of only jumping at run end.
    Called at each success confirmation. Best-effort: a None read (page not on a
    site page for a moment) is ignored — set_balance() no-ops on None, leaving the
    last known value — so this never disrupts confirmation. The credits pill is in
    the site header on every page, so the watcher's own page reads it with no nav."""
    try:
        dashboard.set_balance(await _read_credit_balance(page))
        # AND WHICH BUILD OF THE SITE THIS IS, from the same page and on the same trip. It
        # returns immediately once it has an answer, so this costs one DOM query per run.
        await read_the_site_build(page, dashboard)
    except Exception:
        pass


async def ensure_history_list_view(page):
    """Navigate to /history and force it into LIST view.

    Unlike the per-model results panel's anonymous icon buttons (which
    ensure_table_view_and_close_nav has to identify via SVG rect-counting),
    /history's Grid/List toggle buttons carry real aria-label="Grid view" /
    "List view" AND a real aria-pressed state — confirmed live, so this is a
    direct lookup, not a heuristic guess.

    List view matters because it's the only one that shows a failed row's
    full/expandable error text inline (confirmed live: Gallery view shows
    just a thumbnail + a colored dot, nothing else) — both
    _check_pending_confirmations_once()'s error-scraping and
    _open_edit_form_for()'s row-matching depend on being in list view.
    """
    try:
        await page.goto(f"{BASE_URL}/history", wait_until="domcontentloaded", timeout=20000)
        # FORCE-FRESH: navigating to /history can render a STALE, virtualized
        # list that doesn't include a just-completed generation — confirmed live
        # via watcher_debug: the search returned 7 older "Kling Image v3" rows
        # every cycle for 3 min while the brand-new one never showed up, so the
        # watcher falsely concluded it "never appeared" and triggered a wasteful
        # retry. A full reload resets the virtualized list and refetches, so the
        # newest rows actually render at the top ("Newest First"). This is the
        # in-code version of the manual "refresh to make it show up" the user
        # relies on. Cheap relative to the ~12s cycle and worth it: seeing real
        # generations is the watcher's whole job.
        # LET IT FINISH STARTING BEFORE RELOADING IT. domcontentloaded fires long before this
        # site's application has mounted, and the reload below used to land in that window —
        # every cycle, roughly every twelve seconds, for as long as a run lasts. Tearing a
        # half-started application down and starting it again is a good way to produce exactly
        # the client-side exception the owner sees on this browser and never sees by hand, and
        # it costs nothing to wait for the same button the code already waits for afterwards.
        try:
            await page.wait_for_selector('button[aria-label="List view"]', timeout=8000)
        except Exception:
            pass
        try:
            await page.reload(wait_until="domcontentloaded", timeout=20000)
        except Exception:
            pass
        # AND THE SECOND BROWSER GETS THE SAME RECOVERY THE FIRST ONE HAS.
        #
        # "this happens constantly on the secondary browser but not when i am manually
        # manipulating the website" — the site's own "Application error: a client-side exception
        # has occurred" screen. recover_if_the_page_crashed has existed for a while and reloads
        # straight through it; it was wired into the Create path and into navigation, both of
        # which are the FIRST browser. Nothing ever asked this one, so the watcher sat on a dead
        # page reading no rows, cycle after cycle.
        #
        # That is not a cosmetic problem, and it is the same defect as the other complaint the
        # same afternoon: a watcher that cannot read /history confirms nothing, so generations
        # stay at 'running' and 'success_pending', and the run ends with cards that never got a
        # verdict. One dead page, two symptoms.
        #
        # Cheap: the check is one DOM read per ~12s cycle, and the reload only runs when the
        # site is actually serving its error screen.
        try:
            await recover_if_the_page_crashed(page, where="the watcher's history page")
        except Exception:
            pass
        # FIX: a fixed 800ms settle was fine on an already-warm browser session
        # but too short on a genuinely fresh launch_persistent_context (first
        # navigation in a brand-new profile session render pipeline is slower)
        # — confirmed live, this caused _open_edit_form_for()'s row-matching
        # to run before the Grid/List toggle button (or the rows themselves)
        # existed yet, silently returning "row not found". Wait for the
        # toggle button explicitly instead of guessing a fixed delay.
        try:
            await page.wait_for_selector('button[aria-label="List view"]', timeout=8000)
        except Exception:
            pass
    except Exception:
        return

    try:
        coords = await page.evaluate(with_slot_stop("""() => {
            const btn = Array.from(document.querySelectorAll('button')).find(
                b => (b.getAttribute('aria-label') || '').toLowerCase() === 'list view');
            if (!VISIBLE(btn)) return null;
            if (btn.getAttribute('aria-pressed') === 'true') return null;  // already active
            const r = btn.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }"""))
        if coords:
            # Real mouse click, not JS .click() — this React app silently
            # swallows synthetic clicks on controlled buttons everywhere
            # else in this file, and there's no reason to expect this
            # control to be different.
            await page.mouse.click(coords['x'], coords['y'])
            await page.wait_for_timeout(400)
    except Exception:
        pass

    # Wait for a REAL data row — not just any 'tbody tr'. Confirmed live: on
    # first navigation the table briefly renders a single loading-skeleton
    # row that also matches 'tbody tr' but has fewer than 4 real <td> cells,
    # so a plain wait_for_selector('tbody tr') resolves before actual row
    # data (and the model-name cell _open_edit_form_for depends on) exists.
    try:
        await page.wait_for_function(
            "() => { const r = document.querySelector('tbody tr'); "
            "return r && r.querySelectorAll('td').length >= 4; }",
            timeout=8000,
        )
    except Exception:
        pass


async def _resubmit_if_queue_says_nothing_started(page, ident, tries=2):
    """Click Create again, but ONLY when the account queue positively shows no job.

    The whole safety of this rests on asking an authoritative source. A DOM scrape missing a
    "Generating" card means little; the queue API listing every job for the account and not
    ours means the submission did not happen. If the API can't be reached, or answers with
    our job present, nothing is clicked.

    Returns True if a resubmission was made AND confirmed to have started.
    """
    if not ident:
        return False
    for attempt in range(tries):
        try:
            q = await _fetch_account_queue(page)
        except Exception:
            q = None
        if not q:
            print("    the queue API didn't answer — not resubmitting (can't tell if it started)")
            return False
        jobs = _queue_buckets(q)
        st, _ = _match_queue_job(ident, _index_queue_jobs(jobs), set())
        if st:
            return False           # it did start after all — leave it to the watcher

        # THE QUEUE IS NOT THE ONLY PLACE A SUBMITTED JOB CAN BE.
        #
        # A model that finishes fast can be gone from the queue API entirely by the time this
        # check runs — it is no longer notStarted, inProgress, or even completedJobs; it has
        # moved into the generations history. Reading only the queue then concludes "nothing
        # was submitted" and presses Create a second time.
        #
        # Measured on XAI - Grok Imagine, which generates in about ten seconds: two jobs two
        # seconds apart, same prompt, three credits each, from one requested run. It was only
        # ever this model and other fast ones, which is exactly the signature — a slow model
        # is still sitting in the queue when we look, so it was never resubmitted.
        #
        # So ask the history too, which is where finished work lives permanently. Only
        # resubmit when BOTH say there is nothing.
        try:
            _dl, _th = await _fetch_generation_result_url(page, ident.get("search_name") or ident.get("name"))
            if _dl or _th:
                print("    the generations history already has this one — NOT pressing Create "
                      "again (it finished before the queue check ran)")
                return False
        except Exception as _e:
            # Can't tell → don't resubmit. Spending credits twice is worse than a model
            # occasionally needing the watcher to pick it up.
            print(f"    couldn't check the history ({str(_e)[:60]}) — not resubmitting blind")
            return False

        print(f"    the queue API shows nothing was submitted — pressing Create again "
              f"(try {attempt + 1} of {tries})")
        _ledger("resubmit_decision", model=ident.get("search_name") or ident.get("name"),
                reason="queue and history both showed nothing", attempt=attempt + 1)
        try:
            if not await click_create(page, caller="resubmit_guard"):
                print("    Create still wouldn't take — leaving it to the watcher")
                return False
        except Exception as _e:
            print(f"    couldn't press Create again: {str(_e)[:100]}")
            return False
        # Give the resubmission the same chance to show up as the original got.
        for _poll in range(20):
            await page.wait_for_timeout(500)
            try:
                q2 = await _fetch_account_queue(page)
                if not q2:
                    continue
                jobs2 = _queue_buckets(q2)
                st2, _ = _match_queue_job(ident, _index_queue_jobs(jobs2), set())
                if st2:
                    print(f"    the second press worked — job is now {st2}")
                    return True
            except Exception:
                pass
    return False


def _parse_history_time(raw):
    """Usage History's "Time Started" cell renders a calendar icon + date on
    one line and a clock icon + time on the next — textContent concatenates
    them with NO guaranteed separator anywhere: confirmed live the raw text
    can be "7/3/20261:54:23 AM" (date and time digits run together with zero
    separator), not just a missing space before "AM".

    Two bugs this had to survive, both confirmed live against real scraped
    rows before landing on this version:
    1. Reconstructing "15AM" (no space) instead of "15 AM" for strptime,
       which requires that space literally — broke EVERY row's parse.
    2. Searching for the time pattern anywhere in the whole string let a
       greedy `\\d{1,2}` hour match steal the year's trailing digit, e.g.
       matching "61" as the hour out of "...20261:54:23..." (year "2026" +
       real hour "1"), which then fails to parse as a 12-hour clock value.
    Fixed by finding the date first, then searching for the time ONLY in
    the substring AFTER the date match ends — there's no ambiguity left to
    exploit once the year's own 4 digits are excluded from consideration.
    Both bugs independently made every pending item look permanently
    unmatched (confirmed live: this is what caused Bernini-R (Reference
    Edit) — a model that legitimately succeeds — to get marked failed with
    "never appeared in Usage History" during testing of this logic)."""
    if not raw:
        return None
    m_date = re.search(r'\d{1,2}/\d{1,2}/\d{4}', raw)
    if not m_date:
        return None
    m_time = re.search(r'(\d{1,2}):(\d{2}):(\d{2})\s*([AP]M)', raw[m_date.end():], re.I)
    if not m_time:
        return None
    try:
        return datetime.strptime(
            f"{m_date.group(0)} {m_time.group(1)}:{m_time.group(2)}:{m_time.group(3)} {m_time.group(4).upper()}",
            "%m/%d/%Y %I:%M:%S %p",
        )
    except Exception:
        return None


# ── PRIMARY watcher: the site's own authoritative job-queue API ──────────────
# GET /api/account/queue returns the logged-in account's jobs already bucketed
# by real status: notStartedJobs / inProgressJobs / completedJobs / failedJobs
# (+ concurrentJobLimit). A job's status is simply which bucket it's in — no DOM
# scraping, no virtualization, no stale thumbnails, no dot-color/timestamp
# guessing. This is the primary confirmation path; _check_pending_confirmations_
# once() falls back to DOM scraping only if this API is unavailable.
#
# ENVIRONMENT-AGNOSTIC BY CONSTRUCTION: BASE_URL is the ACTIVE environment's URL
# (_env_cfg.base_url()) and watcher_page carries that same environment's session
# + HTTP credentials, so the identical code serves Dev / Beta-Prod / Production
# with no per-environment branching.

# HOW MANY TIMES A SINGLE MODEL MAY BE PUT BACK IN THE QUEUE, and the one place that decides.
#
# There are four paths that can re-queue a failed model — the queue API's "failed" and "never
# appeared", and the history scrape's equivalents — and each of them grew its own copy of the
# rule. Three of the four have already been fixed for "retries forever", separately, each time
# after it happened. The fourth is the transient branch, which still re-queues unconditionally.
#
# A TRANSIENT FAILURE STILL DOES NOT SPEND ONE OF THE THREE REAL ATTEMPTS. That intent is right
# and is kept: a site having a moment is not the model's fault, and three bad minutes should not
# permanently give up on a healthy model. But "does not count" was implemented as "is not counted
# at all", and every re-queue submits to the site again and spends real credits. A night of "high
# demand" therefore meant one model looping until the credits ran out.
#
# So a transient gets its own, much more generous ceiling. A real hiccup clears in one or two
# retries; a site having a bad night now stops after a handful.
MAX_TRANSIENT_REQUEUES = 6
_model_transient_counts = {}      # name -> transient re-queues this run


def _mark(dashboard, phase, name, status, **kw):
    """Record a verdict on the dashboard - the edit round's table for an edit-round item, the
    main run's otherwise. Thirteen branches each chose the table for themselves (E18)."""
    record = dashboard.update_edit if phase == "edit" else dashboard.update
    record(name, status, **kw)


def _requeue_later(name, err, phase):
    """Queue a failure for the end-of-run retry - one writer, where four branches each opened,
    appended to and saved the same file (E18)."""
    delayed = load_delayed_failures()
    delayed.append({"name": name, "error": err, "phase": phase})
    save_delayed_failures(delayed)


def _may_requeue(name, err):
    """Decide whether a failed model goes back in the queue, and account for it.

    Returns (requeue, note). `note` is the sentence to print — it names which ceiling applied,
    because "giving up" and "giving up for a different reason" are worth telling apart in a log
    somebody reads at 3am.
    """
    etype = classify_error(err)
    if etype == "TRANSIENT":
        n = _model_transient_counts[name] = _model_transient_counts.get(name, 0) + 1
        if n <= MAX_TRANSIENT_REQUEUES:
            return True, (f"transient site error {n}/{MAX_TRANSIENT_REQUEUES} "
                          f"(no attempt consumed) — will retry")
        return False, (f"giving up after {MAX_TRANSIENT_REQUEUES} transient site errors — "
                       f"the site has been failing this one all run, which is worth reporting")
    n = _model_fail_counts[name] = _model_fail_counts.get(name, 0) + 1
    if n < MAX_MODEL_ATTEMPTS:
        return True, f"attempt {n}/{MAX_MODEL_ATTEMPTS} — will retry"
    return False, f"giving up after {MAX_MODEL_ATTEMPTS} attempts"


QUEUE_API_MISS_GRACE_S = 90   # never seen in the queue + older than this → never started → fail+retry

# HOW LATE A QUEUE JOB CAN APPEAR AND STILL BE THE ONE WE SUBMITTED. Our own job is queued
# by the press itself, so this is slack for a slow site rather than a real window — and its
# whole purpose is to stop "closest in time" matching a generation somebody made by hand
# afterwards. Comfortably longer than QUEUE_API_MISS_GRACE_S above, so a job that arrives
# late enough to be refused here has already been reported as never having started.
_A_JOB_THIS_LATE_IS_NOT_OURS_MS = 180 * 1000

# LONGER THAN ANY MODEL PLAUSIBLY TAKES. Not a timeout — the run has its own, per model — but the
# point past which "the site has no record of this" stops meaning "it has not finished yet" and
# starts meaning "it produced nothing". Sora v2 [Pro] has been measured running for sixteen
# minutes after its queue emptied, and the end-of-run drain gives up at forty, so this sits
# between the two.
_LONGER_THAN_ANY_MODEL_TAKES_S = 25 * 60


async def _fetch_generation_failure_message(page, generation_id, search_name):
    """Look up a failed generation's REAL error text
    (attributes.failureMessage) from /api/account/generations, matched by the
    generationId the failedJobs queue entry carries. Returns the message or
    None. Env-agnostic (BASE_URL + the page's own session)."""
    if not generation_id:
        return None
    try:
        import urllib.parse as _up
        q = _up.quote(search_name or "")
        resp = await page.request.get(
            f"{BASE_URL}/api/account/generations?search={q}&sort_direction=desc&page=1&record_limit=12",
            timeout=10000)
        if resp.status != 200:
            return None
        data = await resp.json()
        for rec in (data.get("data") or []):
            if rec.get("id") == generation_id:
                fm = (rec.get("attributes") or {}).get("failureMessage")
                return str(fm).strip() if fm else None
    except Exception:
        pass
    return None


# ONE PREVIEW AT A TIME, and never on the path that has to be quick.
#
# Caching a result's picture means downloading it and, for a video, running ffmpeg over it. Both
# are slow and neither is urgent - the card already has the site's own url and shows it. What IS
# urgent is the lookup that records that url, because it gives up after eighteen seconds and a
# model that misses its window has no picture for the rest of the run.
#
# The bound matters as much as the scheduling: without it, eight models finishing together start
# eight downloads on one connection, which is the same jam arriving by a different route.
_PREVIEW_SLOT = asyncio.Semaphore(1)


def _schedule_preview_cache(page, dashboard, name, thumb_url, key, search, phase):
    """Cache a finished result's still and hover clip, off the caller's critical path.

    Fire-and-forget on purpose: nothing downstream waits for a preview, and a failure here must
    leave the remote url in place exactly as before rather than affect the run.
    """
    async def _work():
        async with _PREVIEW_SLOT:
            try:
                _loc = await _cache_thumbnail_local(page, thumb_url, key, render_hint=search)
                if not _loc:
                    return
                dashboard.set_local_thumb(name, _loc, phase=phase)
                _clip = local_clip_for(key)
                if _clip:
                    dashboard.set_local_clip(name, _clip, phase=phase)
                    print(f"  [Watcher] '{name}': hover clip ready at generation time")
            except Exception as e:
                print(f"  [Watcher] '{name}': could not cache the preview now "
                      f"({str(e)[:60]}) - the end-of-run sweep will retry")
    try:
        asyncio.create_task(_work())
    except RuntimeError:
        pass          # no running loop (a test calling this directly) - the sweep still covers it


def _site_json_over_plain_http(path):
    """Ask the site for JSON with an ordinary HTTP request — no browser at all.

    THE FAILURE THIS ANSWERS, measured live on 21 August. Confirmation is the app's one
    authoritative question — has this job finished — and it was asked exclusively through a
    hidden browser page. That page died; every relaunch ran out of its two-minute budget; and
    three generations the site had already finished sat at "Started (1 of 2)" with nothing else
    in the app able to ask. Reported as "why is this not considered confirmed as I can see that
    it was successfully generated", and then, exactly right: "this needs to be way more robust".

    Nothing about this question needs a rendered page. It is one authenticated GET returning
    JSON, and the session it needs is already on disk — so this route cannot be taken away by a
    browser crash, a wedged navigation, or a machine too busy to start Chromium.

    BLOCKING, so callers hand it to a thread. Returns the parsed JSON or None.
    """
    import base64
    import urllib.request
    url = BASE_URL + path
    try:
        cookie = _bsess.cookies_for(url)
        if not cookie:
            # No shared session on disk means no signed-in identity to ask with. Not an error:
            # it is the state a fresh install is in before its first login.
            return None
        # A BROWSER'S USER-AGENT, and it is not decoration. MEASURED against the real dev site,
        # every combination in one go:
        #
        #     basic auth only                      403
        #     cookies only                         403
        #     both                                 403
        #     both plus a browser User-Agent       200
        #
        # So the site refuses a request that does not look like a browser, whatever credentials
        # it carries. Without this line the whole no-browser route returns nothing on the very
        # environment it was written for — and the suite could not see it, because a stubbed
        # urlopen answers whatever it is asked. That is the second time a stub has covered for
        # a real failure in this file's history, so the check now asserts this header exists.
        req = urllib.request.Request(url, headers={
            "Cookie": cookie,
            "Accept": "application/json",
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")})
        creds = _env_cfg.get_http_credentials()
        if creds:
            raw = "%s:%s" % (creds.get("username", ""), creds.get("password", ""))
            req.add_header("Authorization",
                           "Basic " + base64.b64encode(raw.encode("utf-8")).decode("ascii"))
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return None


async def _site_json(page, path, shaped=None):
    """Ask the site for JSON, through the page if there is one and over plain HTTP if not.

    ONE PLACE FOR THE TWO ROUTES. The page's own request context is preferred — it is already
    open and already signed in — but it is not required, which is the whole point: a browser
    that has died or wedged no longer takes the site's answers with it.

    `shaped` is an optional predicate that says whether the reply is the thing we asked for. A
    200 carrying the wrong shape (a login page, an error envelope) has to count as "no answer"
    or the caller acts on nonsense; without it, only transport failures would fall through to
    the second route.
    """
    def ok(data):
        return data is not None and (shaped is None or shaped(data))

    if page is not None:
        try:
            resp = await page.request.get(BASE_URL + path, timeout=10000)
            if resp.status == 200:
                data = await resp.json()
                if ok(data):
                    return data
        except Exception:
            pass
    data = await asyncio.to_thread(_site_json_over_plain_http, path)
    return data if ok(data) else None


def _looks_like_the_queue(data):
    return isinstance(data, dict) and "completedJobs" in data


async def _the_site_made_something(page, search_name, queue_id=None, since=None):
    """What the site actually has for this submission. Evidence, not inference.

    Returns one of:
        ("failed", message)      the record exists and carries the site's own failure text
        ("made_something", None) the record exists and did not fail
        ("nothing", None)        the site answered and has NO record of this submission
        ("cannot_tell", None)    the site did not answer, so nothing can be concluded

    WHY THIS EXISTS, and it is the second false success in one run. Tada 1B was reported as
    Confirmed on a run where the site has exactly ONE generation of that model — created 25
    minutes AFTER the app confirmed it, by hand, by the owner. So the app confirmed a generation
    that did not exist and could not have existed.

    The rule that did it is the "aged out of the live queue" one, and its own reasoning names
    the assumption: a job seen in the queue and later absent from it must have completed,
    BECAUSE a failure would still be in failedJobs, which we poll every cycle. That is sound
    while the watcher is polling. It is false the moment the watcher stops — and this watcher's
    browser had been dead for eleven minutes, so the job it had seen went through whatever it
    went through entirely unobserved, and its absence afterwards proved nothing at all.

    Inference cannot be patched into evidence, so this asks instead. Matched by our own queue
    id when we have one; by "a generation of this model created at or after we submitted" when
    we do not, which is the aged-out path's situation.

    "cannot_tell" is deliberately distinct from "nothing". A site that will not answer must not
    turn every waiting model into a failure — that would be this bug in the other direction.
    """
    if not search_name:
        return ("cannot_tell", None)
    import urllib.parse as _up
    data = await _site_json(
        page,
        "/api/account/generations?search=%s&sort_direction=desc&page=1&record_limit=30"
        % _up.quote(search_name),
        shaped=lambda d: isinstance(d, dict) and "data" in d)
    if not data:
        return ("cannot_tell", None)
    records = [r for r in (data.get("data") or []) if isinstance(r, dict)]
    for rec in records:
        gh = (rec.get("meta") or {}).get("generation_history") or {}
        attrs = rec.get("attributes") or {}
        if queue_id:
            if not (isinstance(gh, dict) and gh.get("queue_id") == queue_id):
                continue
        elif since is not None:
            # NO ID TO MATCH ON, so the question weakens to "did this model produce anything
            # after we asked it to" — and this is genuinely weaker, which is worth stating.
            #
            # MEASURED: a record's createdAt is when the generation FINISHED, not when it was
            # asked for. ElevenLabs Dubbing was pressed at 15:42:57 and its record reads
            # 15:43:12 — exactly its 15.4-second duration later. So the honest window runs from
            # our submission to however long that model is allowed to take, and a sixteen-minute
            # generation and somebody's manual attempt half an hour later can both sit inside
            # it. Nothing here can separate those two; only the job id can, which is why it is
            # kept above and why this branch is the fallback rather than the rule.
            made = _parse_iso_z(attrs.get("createdAt") or attrs.get("created_at"))
            if made is None or made < since:
                continue
        else:
            return ("cannot_tell", None)
        fm = attrs.get("failureMessage")
        said = str(fm).strip() if fm else ""
        return ("failed", said) if said else ("made_something", None)
    return ("nothing", None)


def _parse_iso_z(text):
    """A site timestamp as a naive local datetime, or None. The site writes UTC with a Z."""
    if not text:
        return None
    try:
        # `fromisoformat` needs the offset spelled out; a trailing Z is the one form it will not
        # read. MEASURED against a real record — "2026-08-21T21:33:14.784Z" is 16:33 in New York
        # — so the Z is UTC and `astimezone()` is what turns it into this machine's clock.
        raw = str(text).replace("Z", "+00:00")
        got = datetime.fromisoformat(raw)
        if got.tzinfo is not None:
            got = got.astimezone().replace(tzinfo=None)
        return got
    except Exception:
        return None


async def _the_site_says_it_failed(page, search_name, queue_id):
    """The site's own failure text for a job its QUEUE called completed, or None.

    THE BUG THIS EXISTS FOR, reported with the site's own panel open beside the app: "this
    generation failed yet the app is saying it was successful". The queue's completed bucket
    means FINISHED PROCESSING, not PRODUCED A RESULT — the generation record for that very id
    read "We're sorry, your request took too long to process", and nothing on the success path
    ever looked at it. A run whose whole purpose is telling the web team what is broken had
    quietly recorded one of their failures as a pass.

    Matched EXACTLY, by the queue job's own id against the record's
    meta.generation_history.queue_id, because several catalogue entries share one site name and
    a "newest for this name" match would read another generation's verdict onto this card.

    Returns None when it cannot tell — no record yet (a poster still rendering), no answer from
    the site, no id to match on. None means "no evidence of failure", never "it failed", so an
    unanswered question can never invent a failure for the web team to chase.
    """
    if not (search_name and queue_id):
        return None
    import urllib.parse as _up
    data = await _site_json(
        page,
        "/api/account/generations?search=%s&sort_direction=desc&page=1&record_limit=30"
        % _up.quote(search_name),
        shaped=lambda d: isinstance(d, dict) and "data" in d)
    if not data:
        return None
    for rec in (data.get("data") or []):
        if not isinstance(rec, dict):
            continue
        gh = (rec.get("meta") or {}).get("generation_history") or {}
        if not (isinstance(gh, dict) and gh.get("queue_id") == queue_id):
            continue
        fm = (rec.get("attributes") or {}).get("failureMessage")
        return str(fm).strip() or None if fm else None
    return None


def _queue_buckets(q):
    """The four job lists of an /api/account/queue answer, under the names _match_queue_job reads.

    Written out five times across two modules until 2026-09-10 (B29) - the same four keys, the
    same `or []`, hand-aligned. A shape with five writers is how this project loses a shape."""
    return {"notStarted": q.get("notStartedJobs") or [], "inProgress": q.get("inProgressJobs") or [],
            "completed": q.get("completedJobs") or [], "failed": q.get("failedJobs") or []}


async def _fetch_account_queue(watcher_page):
    """Fetch the active environment's /api/account/queue as parsed JSON, or None
    if unavailable (caller then falls back to DOM scraping).

    TWO ROUTES, and the second is the whole reason a dead browser no longer stops
    confirmations. The page's own authenticated request context is tried first — it is already
    open, it carries the right cookies and basic-auth for whichever environment is active, and
    it costs nothing extra. When there is no page, or the page cannot answer, the same question
    goes out as a plain HTTP request signed with the session already saved on disk.

    A page that is merely SLOW is not a reason to wait: the page route is given the same ten
    seconds it always had, and then the plain route gets its turn.
    """
    return await _site_json(watcher_page, "/api/account/queue", shaped=_looks_like_the_queue)


def submitted_time(item):
    """When this submission happened. ONE answer, for every caller that needs it.

    THE BUG THIS FIXES, AND WHY IT WAS THE WORST KIND. Four places parsed
    `item["submitted_at"]` and they gave THREE different answers to the same bad input:

        _match_queue_job      -> None, which switched OFF the "queued before we submitted"
                                 rejection and made every candidate score 0, so the FIRST
                                 same-named job won. During testing this account accumulates many
                                 same-named jobs, so that first one is routinely a COMPLETED job
                                 from an earlier run — recorded as this submission's success.
                                 A false success is the worst output this app can produce: it is
                                 the one thing the web team trusts.
        the confirmation pass -> datetime.now(), so the item looked brand new forever and the
                                 never-appeared path could not fire.
        two more sites        -> unguarded. They raise.

    WHAT IT DOES NOW. A record we cannot read is REPAIRED to this moment and said out loud, and
    that is deliberately not the same as guessing:

      * the matcher gets a real reference time again, so the age rejection works and a stale job
        from an hour ago is refused rather than being tied at score 0 with everything else;
      * a genuinely-ours job queued seconds ago still matches, well inside the 60s tolerance;
      * the worst case is a false NEGATIVE — our own job looks too old and is not claimed — which
        leaves the item pending for the miss-streak path to resolve honestly. A missed
        confirmation costs a re-check. A false confirmation costs the truth.

    `submitted_at` is written in exactly one place, so reaching here at all means the pending file
    was corrupted or hand-edited. It should be loud, and it is.
    """
    raw = item.get("submitted_at")
    try:
        return datetime.fromisoformat(raw)
    except Exception:
        now = datetime.now()
        print(f"    ⚠️  '{item.get('name', '?')}' has an unreadable submitted_at ({raw!r}) — "
              f"treating it as now. This submission cannot be matched against an older "
              f"same-named job, which is the safe direction.")
        item["submitted_at"] = now.isoformat()
        return now


def _queue_job_duration(job, submitted):
    """Real duration from the job's own timestamps when available, else wall clock."""
    try:
        ts = job.get("timestamps") or {}
        fin = ts.get("finishedAt"); start = ts.get("startedAt") or ts.get("queuedAt")
        if fin and start and fin >= start:
            return (fin - start) / 1000.0
    except Exception:
        pass
    return (datetime.now() - submitted).total_seconds()


def _index_queue_jobs(jobs_by_status):
    """Group the account's jobs by their normalised name, once per pass.

    WHY THIS EXISTS. The matcher below used to walk all four buckets for every pending model and
    lowercase every job's name on every comparison. The completed bucket is the account's whole
    history and grows all run, so late in a full catalogue that is thousands of jobs re-scanned
    per waiting model, five times a minute.

    Returns {normalised name: [(status, job), ...]} — the same information, arranged so a model
    can look itself up instead of searching for itself.
    """
    index = {}
    for status, jobs in jobs_by_status.items():
        for j in jobs:
            jname = (j.get("model") or j.get("label") or "").strip().lower()
            if jname:
                index.setdefault(jname, []).append((status, j))
    return index


def _match_queue_job(item, jobs_index, claimed_ids):
    """Find the queue job that belongs to a pending item — matched by platform
    name + category + the queue time closest to our submission — skipping any
    job already claimed by another pending item this pass. Returns
    (status, job) or (None, None).

    `jobs_index` comes from _index_queue_jobs. It takes the index rather than the raw buckets so
    there is exactly one shape to reason about."""
    search_name = (item.get("search_name") or item["name"]).strip().lower()
    category = (item.get("category") or "").strip().lower()
    # ONE helper, so a bad record cannot mean four different things. It never returns None,
    # so the age rejection below is always armed — that is the whole fix.
    submitted_ms = submitted_time(item).timestamp() * 1000
    best = None  # (score, status, job)
    # ONLY THE JOBS THAT SHARE THIS NAME, instead of every job in the account.
    for status, j in jobs_index.get(search_name) or ():
        jid = j.get("id")
        if jid and jid in claimed_ids:
            continue
        jcat = (j.get("category") or "").strip().lower()
        if category and jcat and jcat != category:
            continue
        q = (j.get("timestamps") or {}).get("queuedAt") or j.get("timestamp")
        if submitted_ms is not None and q is not None:
            delta = q - submitted_ms
            # A job queued well before we submitted is an OLDER same-named
            # job (we pile up many during testing), not ours — 60s tolerance
            # covers minor clock skew between this machine and the site.
            if delta < -60000:
                continue
            # AND A JOB QUEUED LONG AFTERWARDS IS NOT OURS EITHER, which had no rule at all.
            #
            # THE FALSE SUCCESS THIS FIXES, and it is the worst kind the app can produce.
            # Tada 1B was reported as Confirmed on a run where, in the owner's words, "from
            # everything i can see it never even ran" — and the generation the app had latched
            # onto was one THEY created by hand, minutes later, to check whether the model
            # worked at all. Pressing Create had produced nothing; a same-named job appeared
            # nineteen minutes later; the match was by name, category and "closest in time",
            # and closest-in-time with no ceiling will eventually match anything.
            #
            # Our own job reaches the queue in the same breath as the press — the press IS the
            # queueing — so three minutes is already far more slack than the site has ever
            # needed. Past that the honest answer is the one the app already knows how to give:
            # no job ever appeared, so it likely never started. Which is what happened.
            if delta > _A_JOB_THIS_LATE_IS_NOT_OURS_MS:
                continue
            score = abs(delta)
        else:
            score = 0
        if best is None or score < best[0]:
            best = (score, status, j)
    return (best[1], best[2]) if best else (None, None)

# ── WRITING BACK WHAT IS STILL WAITING ────────────────────────────────────────────────────────
#
# ONE copy, for both confirmation passes. This logic sat at the tail of each of them, and the two
# were semantically IDENTICAL (verified by comparing their syntax trees — they differed only in
# where the line breaks and comments fell). Both are among the longest functions in the project,
# and this was the same thirteen lines twice.
def _merge_and_save_what_is_still_pending(pending, still_pending):
    """Save what is still waiting, WITHOUT clobbering anything registered while we worked.

    THE BUG THIS EXISTS FOR. A confirmation pass takes many seconds and awaits on almost every
    line. During that window run_model's add_pending_confirmation — a separate load-append-save
    on the same file, interleaved by asyncio — can register a NEWLY submitted model. Blindly
    saving a list derived from the snapshot loaded at the top of the pass clobbers that fresh
    entry, silently dropping the model from tracking so it strands at 'running' forever even
    though it actually succeeded. Confirmed live: Nano Banana 2 succeeded on the site but never
    appeared in any watcher pending list, because its registration was eaten by exactly this.

    So: re-read the file NOW and merge —
      * drop only the keys THIS pass actually resolved (success/failed),
      * keep our in-place-updated versions of the items we still own (streak/miss counters),
      * preserve every other entry, since those were added during our awaits.

    NOTHING IN HERE MAY AWAIT. asyncio is single-threaded, so with no await there is nothing to
    yield to and this read-modify-write cannot be interleaved. That is the entire guarantee, and
    it is why this is a plain `def` rather than an `async def`: a future edit that needs to await
    something has to notice it is changing that guarantee.
    """
    resolved_keys = {_pending_key(it) for it in pending} - {_pending_key(it) for it in still_pending}
    updated_by_key = {_pending_key(it): it for it in still_pending}
    current = load_pending_confirmations()
    merged = []
    seen = set()
    for it in current:
        k = _pending_key(it)
        seen.add(k)
        if k in resolved_keys:
            continue                                  # we resolved it this pass — remove
        merged.append(updated_by_key.get(k, it))       # ours if we updated it, else keep as-is
    # Carry forward any keeper that is not in the re-read file yet, so none is ever lost.
    for it in still_pending:
        if _pending_key(it) not in seen:
            merged.append(it)
    save_pending_confirmations(merged)



def _backfill_thumbs_from_completed_rows(dashboard, completed_rows):
    """Give an already-confirmed card its picture the moment the site's row grows one.

    A job confirmed in ~20s beats the site's own thumbnail renderer: at confirm time the
    completed row's thumbnailUrl is empty, the history-search fallback flakes, and the card
    sits green-and-blank until the end-of-run backfill. The queue poll keeps receiving that
    row every cycle though, and thumbnailUrl appears on it shortly after — so each cycle,
    any success we recorded WITHOUT a thumbnail is checked against the rows in hand. Pure
    dictionary work on data already fetched; no extra request, never raises. Audio is
    excluded for the same reason as at confirm: its "thumbnail" is the sound file itself,
    and recording that puts the slashed-picture icon on cards that must never wear it.
    """
    try:
        import re as _re
        import urllib.parse as _uq
        by_id = {}
        for row in completed_rows or []:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            if "audio" in str(row.get("category") or "").lower():
                continue
            th = row.get("thumbnailUrl")
            if th and str(th).startswith("http"):
                by_id[row["id"]] = str(th)
        if not by_id:
            return
        for phase, store in (("main", dashboard.results), ("edit", dashboard.edit_results)):
            for name, rec in list((store or {}).items()):
                if not isinstance(rec, dict) or rec.get("status") != "success":
                    continue
                if rec.get("thumbnail_url"):
                    continue
                th = by_id.get(rec.get("queue_id"))
                if not th:
                    continue
                link = rec.get("result_url") or (
                    f"{BASE_URL}/history?search="
                    + _uq.quote(_re.sub(r"\s*\[[^\]]+\]$", "", name)))
                dashboard.set_result_url(name, link, thumbnail_url=th, phase=phase)
                print(f"  [thumb] '{name}': the completed row grew its thumbnail — "
                      f"taken on a later poll")
    except Exception:
        pass


def _report_the_failure(name, err, note, search_name=None):
    """Say the model failed, and in the same breath what its form actually held.

    ONE STEP, NOT TWO. The site's complaint and the values it is complaining about belong
    together in the log; separating them is how they came to be separated in the first place.

    ON A FAILURE ONLY, because this is the one moment the answer is worth reading: the site
    has just said it did not like something, and the run log until now has recorded what the
    app DECIDED rather than what the form HELD. Hi3D spent three runs in that gap — the log
    said Resolution was set to '1536pro' while the site listed '1536pro' among the values it
    would have accepted, and there was nothing anywhere to tell the two stories apart."""
    print(f"  [Watcher/API] '{name}' FAILED — {note}: {err[:150]}")
    # UNDER THE NAME IT WAS WRITTEN UNDER (A27, 2026-09-10). click_create records the census under
    # RUN.platform_name - the site's name for the model - and this read it under the pending item's
    # catalogue name, which carries the "[TYPE]" suffix the site never shows. For the 172 of 1,207
    # models whose two names differ, the census was silently absent from exactly the failures it
    # was written for. The item carries the site name as `search_name`; ask for that first.
    held = the_form_as_text(FORM_AT_SUBMIT.get(search_name or name) or FORM_AT_SUBMIT.get(name))
    if held:
        print(held)


async def _why_a_job_never_appeared(watcher_page):
    """The sentence for a job the queue never showed, and whether the site itself was down.

    Returns (err, crashed).

    WHICH SIDE OF THE WIRE IT DIED ON, which the app has always known and never said. "the job
    likely never actually started" is a guess, and it was the whole message. Every one of these
    reads the same whatever happened, so nobody can act on one: it covers a Create press that
    never registered, a request the site dropped, and a page that had died under us.

    Two facts settle it and both are already recorded. The submissions ledger says whether
    Create was PRESSED. RUN.last_observed_submit_at says whether a generation request was
    actually seen LEAVING the browser — written by the network recorder, so it is the one thing
    that cannot be inferred wrongly. Measured on the run that prompted this: LTX 2.5 [Fast]
    [I2V] had presses 1, 2 and 3 in the ledger, so the button was found and clicked, and the
    question is only whether anything left. A press with no request is OURS — the click landed
    on nothing. A request with no job is the SITE's, and the failure report routes those to
    different piles.

    WAS THE PAGE ALIVE WHEN WE PRESSED CREATE? Ask before blaming the model. AI Avatar
    (multi-text) reached success_pending — our own confirmation saw it start — and nine minutes
    later the queue said no such job existed, three times over. The site had been serving
    "Application error: a client-side exception has occurred" during that run: pressing Create
    on a crashed page looks exactly like this, and counting it against the model is both wrong
    and expensive, because three strikes stops it being tried again. Read off the watcher's own
    page rather than the run's, which is the honest limit of this check: it says "the site was
    crashing around now", not "this specific submission hit a crashed page". Still worth acting
    on — a crashed site is not the model's fault either way — and worth SAYING, so the card
    stops pointing at a model that may be perfectly fine. If the probe itself throws, the safe
    answer is "not crashed": otherwise an unreadable page would excuse every failure in the run.

    Lifted out of the resolver's loop on 2026-09-10 (A15/A16 grew that function past the
    long-function ratchet); the wording is unchanged."""
    _sent = float(getattr(RUN, 'last_observed_submit_at', 0) or 0)
    _since = (_sent - float(getattr(RUN, 'work_started_at', 0) or 0))
    err = ("No matching job ever appeared in the account queue — and no generation "
           "request was seen leaving the browser either, so the Create press did not "
           "register"
           if _sent <= 0 else
           "No matching job ever appeared in the account queue — but a generation "
           "request WAS seen leaving the browser %.0fs in, so the site received it "
           "and queued nothing" % _since)
    _crashed = False
    try:
        _crashed = bool(await watcher_page.evaluate(_ERROR_PAGE_CHECK_JS))
    except Exception:
        _crashed = False
    if _crashed:
        err = ("The site was serving its own error page while this was submitted, so no "
               "job was ever created — the model itself was never really tried")
    return err, _crashed


async def _resolve_pending_via_queue_api(watcher_page, dashboard, hints):
    """Primary confirmation pass driven by the queue API. Returns True if it
    handled this cycle (API reachable), False if unavailable so the caller
    falls back to DOM scraping. Mirrors the DOM path's side effects exactly:
    updates run_log.json (via dashboard), model_hints.json, delayed_failures.json,
    and race-safely merge-saves pending_confirmations.json."""
    queue = await _fetch_account_queue(watcher_page)
    if queue is None:
        return False
    jobs_by_status = _queue_buckets(queue)
    pending = load_pending_confirmations()
    _write_watcher_debug("queue_api", {
        "counts": {k: len(v) for k, v in jobs_by_status.items()},
        "pending": [{"name": it["name"], "started": it.get("started_confirmed"),
                     "seen": it.get("seen_in_queue")} for it in pending],
    })
    # EVERY CYCLE, not only while something is pending: a fast job is confirmed before the
    # site has rendered its little preview, so the row's thumbnailUrl is empty at the one
    # moment the confirm path looks at it — and the history text-search fallback is the
    # measurably flaky one. But this same poll keeps RECEIVING that row, and the site fills
    # thumbnailUrl in a little later. Free data, already fetched. Two 20-second successes
    # sat as blank green cards for a whole run this way (owner, 2026-08-24, two arrows).
    _backfill_thumbs_from_completed_rows(dashboard, jobs_by_status["completed"])
    if not pending:
        return True

    still_pending = []
    # BUILT ONCE FOR THE WHOLE PASS. This is the entire optimisation: the grouping used to
    # happen implicitly inside the matcher, per pending model, over a job list that grows all
    # run.
    jobs_index = _index_queue_jobs(jobs_by_status)
    claimed_ids = set()

    # WRAPPED, so a pass that dies part-way still SAVES what it resolved. Until 2026-09-10 an
    # exception here skipped the merge-save below: the items already recorded as failed (and
    # queued for resubmission) stayed in the pending file, the caller fell back to the DOM
    # scrape with the same snapshot, and each was recorded and resubmitted again — twice per
    # model. The item that raised and every item after it are kept; the ones resolved before
    # it are dropped exactly as on the normal path; then the exception goes up unchanged.
    _current = None
    try:
        for item in pending:
            _current = item
            name = item["name"]; phase = item.get("phase", "main")
            submitted = submitted_time(item)
            status, job = _match_queue_job(item, jobs_index, claimed_ids)
            if status is not None:
                item["api_miss_streak"] = 0          # seen in some bucket: a run of misses is broken
            if job is not None and job.get("id"):
                claimed_ids.add(job["id"])
                item["seen_in_queue"] = True
                # AND WHICH JOB IT WAS. Kept because it is the only thing that identifies this
                # submission later: the queue lists recent jobs only, so once ours drops off it the
                # id is the sole way to ask the site what that particular job produced. Without it
                # the aged-out path below can only reason about time — and MEASURED against the
                # site, a record's createdAt is when the generation FINISHED (exactly one duration
                # after the press), so a slow legitimate generation and somebody's later manual one
                # sit in the same window and no amount of time arithmetic separates them.
                item["queue_job_id"] = job["id"]

            if status == "failed":
                # Real error text: the failedJobs entry carries a generationId; the
                # generations API's failureMessage is the ACTUAL reason (e.g.
                # "Unsupported file type…" or "temporary technical issue…"), far more
                # useful in the list view than a generic "job failed".
                _gen_id = job.get("generationId") if job else None
                _real = await _fetch_generation_failure_message(watcher_page, _gen_id, item.get("search_name") or name)
                err = str(_real or job.get("error") or job.get("errorMessage")
                          or "Generation failed (reported by the account job queue)")
                dur = _queue_job_duration(job, submitted)
                # A TRANSIENT site hiccup ("high demand… try again in a few moments")
                # is NOT this model's fault — classify BEFORE touching the run-level
                # attempt cap, exactly as record_failure/hints already do for
                # consecutive_failures. Otherwise 3 transient site errors in one run
                # would permanently give up on a perfectly healthy model. Transient
                # failures are re-queued without consuming an attempt.
                _requeue, _note = _may_requeue(name, err)
                # A REPAIR THAT WAS TRIED AND COULD NOT BE APPLIED IS PART OF THE FAILURE.
                # Without this the card shows only what the site said, so a broken healer reads as
                # a site problem - which is exactly how the same rejection got reported three times
                # in one run with nobody suspecting the mechanism meant to prevent it.
                for _gap in take_heal_gaps(err):
                    err = f"{err} · we {_gap}"
                # AND WHEN THE SITE REFUSED A CHOICE, SAY WHICH CHOICE.
                #
                # Only for the messages where it is the answer, because appending our settings to
                # every failure would bury the ones it explains. "The feature you're trying to use
                # isn't supported yet" names no feature: Kling Video v1 [Standard] Effects and
                # v1.5 [Pro] Effects each burned three attempts on that sentence while v1.6,
                # offering the identical eight effects, succeeded. Which of the eight was the
                # question, and until the picks were recorded neither end could answer it.
                #
                # Read off the ITEM, not the live record — the item was written at submit and the
                # current model is somebody else by now.
                try:
                    if re.search(r"isn't supported yet|not supported yet|unsupported (?:feature|"
                                 r"option|combination)|invalid (?:option|selection)", err, re.I):
                        _chose = item.get("enum_choices") or {}
                        if _chose:
                            err = (err + " · we had chosen "
                                   + ", ".join("%s = %s" % (k, v)
                                               for k, v in sorted(_chose.items())))
                except Exception:
                    pass
                # THE RETRY IS VISIBLE ON THE CARD. Six invisible retries look exactly like
                # zero ("These never seem to retry", 2026-08-24, with the amber cards circled
                # — they had each been retried repeatedly). The note carries the count, so it
                # rides the error text: hover shows it in full and the amber caption shows
                # the n/m.
                if _requeue:
                    err = f"{err} · {_note}"
                _mark(dashboard, phase, name, 'failed', error=err, duration=dur)
                learn_from_failure(hints, name, err, 0, upload_sources=item.get("upload_sources"))
                _report_the_failure(name, err, _note, search_name=item.get("search_name"))
                if _requeue:
                    _requeue_later(name, err, phase)
                continue

            if status == "completed":
                dur = _queue_job_duration(job, submitted)
                _sn = item.get("search_name") or name
                _qid = job.get("id") if job else None

                # COMPLETED IS NOT THE SAME AS SUCCEEDED, and believing it was is how one of the
                # web team's own failures got recorded as a pass. The queue's completed bucket
                # means the job stopped processing; the GENERATION record is what says whether
                # anything came out of it. Asked before the card is marked, because a card that
                # says Confirmed and is wrong is worse than one that takes a second longer.
                #
                # Silence is not a failure. _the_site_says_it_failed returns None for "cannot
                # tell" — no record yet, no answer — and then this proceeds exactly as it always
                # did, so the app never invents a failure for the team to chase.
                _said = await _the_site_says_it_failed(watcher_page, _sn, _qid)
                if _said:
                    print(f"  [Watcher/API] '{name}' is in the queue's COMPLETED list, but the "
                          f"site's own record for it says: {_said}")
                    _ledger("completed_but_failed", model=_sn, queue_id=_qid, message=_said)
                    _mark(dashboard, phase,
                        name, 'failed', error=_said, duration=dur)
                    learn_from_failure(hints, name, _said, 0, upload_sources=item.get("upload_sources"))
                    # AND IT GETS ITS ATTEMPTS BACK (G8, owner decision 2026-09-11). This was the
                    # one failure branch in the watcher that marked a model failed and walked
                    # away: the other four all ask _may_requeue. So the SAME failure, on the same
                    # model, was retried or not depending on which path happened to confirm it —
                    # the queue API's completed-but-failed verdict never retried, while the
                    # history page's verdict for the identical outcome did. A verdict that
                    # depends on the route is not a verdict about the model. Same cap as
                    # everywhere else, so a genuinely broken model still stops at three and a
                    # transient site error still does not consume one.
                    _requeue, _note = _may_requeue(name, _said)
                    print(f"  [Watcher/API] '{name}' — {_note}")
                    if _requeue:
                        _requeue_later(name, _said, phase)
                    continue

                _model_fail_counts.pop(name, None)  # real success → clear the attempt counter
                print(f"  [Watcher/API] '{name}' confirmed SUCCESS via queue API ({dur:.1f}s)")
                _mark(dashboard, phase, name, 'success', duration=dur)
                # EXPERIMENTAL (result links / card thumbnails): match THIS generation
                # EXACTLY by the completed queue job's id — job['id'] equals the
                # generation record's meta.generation_history.queue_id — so models
                # whose input-type variants share one site name never share a picture.
                # Store the queue_id for the end-of-run backfill, and fire a quick
                # background grab now (images are ready immediately; a video's poster
                # renders a bit later and gets filled by the backfill). Runs for BOTH
                # phases — into edit_results for phase 'edit' — so the edit-test view's
                # cards get their thumbnail instead of a blank green card. _sn and _qid are the
                # same two values the verdict check above already worked out.
                _store = dashboard.edit_results if phase == "edit" else dashboard.results
                if _qid and name in _store:
                    # THROUGH THE SETTER, so it reaches the log. Writing straight into the dict
                    # left the id in memory only: the end-of-run backfill could still see it, but
                    # nothing else could — not a restarted app, not the card, not anyone reading
                    # the log afterwards to work out why a success had no picture. It is the one
                    # thing that identifies WHICH generation is ours, so it is worth saving.
                    dashboard.set_queue_id(name, _qid, phase=phase)
                try:
                    # queue_thumb: the completed queue row already carries thumbnailUrl —
                    # see find_and_record_the_picture for why that matters. NEVER for audio:
                    # an audio job's "thumbnail" is the sound file itself, and recording it
                    # sent an mp3 to the preview checker, which flagged it undrawable, which
                    # put the slashed-picture icon on audio cards — the one classification
                    # audio must never wear (owner, 2026-08-24, three cards circled).
                    _cat = str((job or {}).get("category") or "").lower()
                    asyncio.create_task(find_and_record_the_picture(
                        watcher_page, dashboard, name, _sn, _qid, phase,
                        queue_thumb=None if "audio" in _cat
                        else (job or {}).get("thumbnailUrl")))
                except Exception:
                    pass
                await _refresh_credits_spent(watcher_page, dashboard)   # live Credits Spent
                hints = learn_from_success(hints, name)
                # NOTE: an earlier version tried to record a per-model ACTUAL cost
                # here from job.get("cost") — confirmed via a live run that the
                # account-queue job object never actually carries that field (it's
                # only on the separate /api/account/generations detail endpoint,
                # and there it's costInUsd — a different unit than the "credits"
                # estimate, which we decided not to conflate). Per-run actual cost
                # is now tracked via the balance-delta instead (see
                # dashboard.credit_balance_start / credit_balance in main()).
                # Credits-awareness (#5, time ETA): record this model's real
                # generation duration for the "usually ~Ns" estimate + run ETA.
                # Main phase only — an edit-test resubmit isn't representative of
                # a normal generation's typical timing.
                if phase != "edit":
                    try:
                        _record_model_cost(name, duration=dur)
                    except Exception:
                        pass
                continue

            if status in ("inProgress", "notStarted"):
                item["aged_out_streak"] = 0     # seen alive: any run of absences is broken
                if status == "inProgress" and not item.get("started_confirmed"):
                    item["started_confirmed"] = True
                    dur = (datetime.now() - submitted).total_seconds()
                    print(f"  [Watcher/API] '{name}' confirmed generating via queue API")
                    _mark(dashboard, phase, name, 'success_pending', duration=dur)
                still_pending.append(item)
                continue

            # Not matched in any bucket this cycle.
            age = (datetime.now() - submitted).total_seconds()
            if item.get("seen_in_queue"):
                # It was in the queue on a previous cycle and has now dropped out of
                # the (recent-only) completed/failed lists. A failure would still be
                # in failedJobs — which we poll every cycle — so a previously-seen job
                # that has simply aged off the live queue is a completed success.
                # Two consecutive cycles, not one — see rule 2 in the redundancy block below.
                _n = item["aged_out_streak"] = item.get("aged_out_streak", 0) + 1
                if _n < TERMINAL_STREAK_REQUIRED:
                    print(f"  [Watcher/API] '{name}' aged out ({_n}/{TERMINAL_STREAK_REQUIRED}) — confirming next check")
                    still_pending.append(item)
                    continue
                # ASK, DO NOT ASSUME. The inference behind this path — "a failure would still be
                # in failedJobs, which we poll every cycle" — holds only while we are polling, and
                # a watcher whose browser has died is not. That is how Tada 1B was confirmed on a
                # run where the site never had a generation of it at all.
                _verdict, _said = await _the_site_made_something(
                    watcher_page, item.get("search_name") or name,
                    queue_id=item.get("queue_job_id"), since=submitted)
                if _verdict == "failed":
                    dur = (datetime.now() - submitted).total_seconds()
                    print(f"  [Watcher/API] '{name}' aged out of the queue and the site's own "
                          f"record for it says: {_said}")
                    _mark(dashboard, phase, 
                        name, 'failed', error=_said, duration=dur)
                    learn_from_failure(hints, name, _said, 0, upload_sources=item.get("upload_sources"))
                    continue
                if _verdict == "nothing":
                    # STILL RUNNING IS NOT THE SAME AS PRODUCED NOTHING, and the difference is
                    # time. A generation's record only appears once it FINISHES — measured: a
                    # record's createdAt is the press plus the job's own duration — so "the site
                    # has no record" is the normal state of a job that is merely still going.
                    #
                    # Concluding failure there would be the same defect as the false success,
                    # pointing the other way: a 3D model that takes four minutes would be called
                    # broken at two. So this waits until the job has had longer than any model
                    # plausibly needs, and only then says the site produced nothing.
                    _age = (datetime.now() - submitted).total_seconds()
                    if _age < _LONGER_THAN_ANY_MODEL_TAKES_S:
                        print(f"  [Watcher/API] '{name}' has left the queue and the site has no "
                              f"record for it yet — {_age:.0f}s in, still waiting")
                        still_pending.append(item)
                        continue
                    dur = (datetime.now() - submitted).total_seconds()
                    _why = ("The site has no generation for this at all — it left the queue "
                            "without producing anything, so nothing was created to look at.")
                    print(f"  [Watcher/API] '{name}' aged out of the queue and the site has NO "
                          f"generation for it — recording that instead of a success")
                    _ledger("aged_out_with_nothing_made", model=item.get("search_name") or name)
                    _mark(dashboard, phase, 
                        name, 'failed', error=_why, duration=dur)
                    learn_from_failure(hints, name, _why, 0, upload_sources=item.get("upload_sources"))
                    continue
                # "cannot_tell" keeps the old behaviour: a site that will not answer must not turn
                # every waiting model into a failure, which would be this bug pointing the other way.
                dur = (datetime.now() - submitted).total_seconds()
                print(f"  [Watcher/API] '{name}' completed (aged out of live queue, x{_n}) — success")
                _mark(dashboard, phase, name, 'success', duration=dur)
                # AND ITS PICTURE. This path recorded the success and stopped, so a model confirmed
                # by ageing out of the queue got a green card with nothing on it — no thumbnail, no
                # link, no id. There is no queue job to take an id from here, which is fine: the
                # lookup falls back to the newest record for this name.
                try:
                    asyncio.create_task(find_and_record_the_picture(
                        watcher_page, dashboard, name,
                        item.get("search_name") or name, None, phase))
                except Exception:
                    pass
                await _refresh_credits_spent(watcher_page, dashboard)   # live Credits Spent
                if phase != "edit":
                    try:
                        _record_model_cost(name, duration=dur)
                    except Exception:
                        pass
                continue
            item["api_miss_streak"] = item.get("api_miss_streak", 0) + 1
            if age > QUEUE_API_MISS_GRACE_S:
                # RULE 3 APPLIES TO THE QUEUE API TOO. Until 2026-09-10 this path failed a never-seen
                # job — and queued a real resubmission — on ONE unmatched observation past the grace,
                # while the DOM fallback below demanded MISS_STREAK_REQUIRED consecutive misses AND the
                # age. One empty match is also what a category-string mismatch, a job claimed by the
                # same-named twin in the other phase, or one malformed reply looks like. Same
                # constant as the DOM path, deliberately: one rule, defined once.
                _misses = item["api_miss_streak"]
                if _misses < MISS_STREAK_REQUIRED:
                    print(f"  [Watcher/API] '{name}' not in the queue yet ({_misses}/{MISS_STREAK_REQUIRED} "
                          f"checks, {int(age)}s old) — confirming next check before calling it never-appeared")
                    still_pending.append(item)
                    continue
                # WHICH SIDE OF THE WIRE IT DIED ON — and whether the site itself was down — is
                # answered by _why_a_job_never_appeared, above this function, in the site's own terms.
                err, _crashed = await _why_a_job_never_appeared(watcher_page)
                if _crashed:
                    print(f"  [Watcher/API] '{name}' never registered AND the site is showing an "
                           f"error page — treating as the site's, not the model's")
                    still_pending.append(item)
                    _mark(dashboard, phase, 
                        name, 'running', error=None)
                    continue
                # BUG FIX: this branch used to re-queue UNCONDITIONALLY (no attempt
                # cap), unlike the 'failed' branch above — so a model that never
                # registers (e.g. Stable Audio SFX, 0 generations ever created)
                # retried forever, always "attempt 1/3", spawning a re-submission
                # storm that made the grid flicker out of order. Now it increments
                # the SAME per-run counter and stops at MAX_MODEL_ATTEMPTS.
                _model_fail_counts[name] = _model_fail_counts.get(name, 0) + 1
                _n = _model_fail_counts[name]
                _mark(dashboard, phase, name, 'failed', error=err)
                learn_from_failure(hints, name, err, 0, upload_sources=item.get("upload_sources"))
                if _n < MAX_MODEL_ATTEMPTS:
                    print(f"  [Watcher/API] '{name}' never appeared in queue API (>{int(age)}s) "
                          f"(attempt {_n}/{MAX_MODEL_ATTEMPTS}) — will retry")
                    _requeue_later(name, err, phase)
                else:
                    print(f"  [Watcher/API] '{name}' never appeared in queue API — giving up after {MAX_MODEL_ATTEMPTS} attempts")
                continue
            still_pending.append(item)  # too early — keep waiting for it to appear
    except Exception:
        _from = next((_i for _i, _it in enumerate(pending) if _it is _current), 0)
        for _it in pending[_from:]:
            if not any(_it is _kept for _kept in still_pending):
                still_pending.append(_it)
        _merge_and_save_what_is_still_pending(pending, still_pending)
        raise

    # Race-safe merge-save (same pattern as the DOM path): re-read now (no awaits
    # between here and the save), drop only keys we resolved, keep our updated
    # survivors, and preserve any entries added concurrently during our awaits.
    _merge_and_save_what_is_still_pending(pending, still_pending)
    return True


# ─────────────────────────────────────────────
# READING ONE HISTORY ROW
# ─────────────────────────────────────────────
def _pending_key(it):
    """What identifies a pending job: its name AND which phase it belongs to.

    Both halves matter. The same model runs twice in a session — the main run and the
    edit round — and keying on the name alone lets one resolve the other, marking a job
    finished on the strength of a different job's row.

    This existed TWICE in this file, nested inside two different functions under two
    different names, with identical bodies. Two copies of an identity function is two
    chances for the identity to drift.
    """
    return (it["name"], it.get("phase", "main"))


def _corroborated_status(r):
    """Return 'success' | 'failed' | None(=uncertain) for a matched row,
    combining the dot color with independent corroborating signals so no
    lone indicator can flip the verdict."""
    cost = (r.get("cost") or "").strip()
    cost_is_zeroish = cost in ("", "0", "--", "-")
    # Failure: red dot is the primary signal. Corroborated by ANY of:
    # error text present, a placeholder/"failure" thumbnail, or zero cost.
    # A red dot with none of those is suspicious → uncertain.
    if r.get("dotRed"):
        if r.get("hasErrText") or r.get("isPlaceholderImg") or cost_is_zeroish:
            return "failed"
        return None
    # Also treat a clear failure image + error text as failed even if the
    # dot somehow didn't read as red (belt-and-suspenders for the exact
    # empty-thumbnail rejection case that silently passed as success before).
    if r.get("hasErrText") and r.get("isPlaceholderImg"):
        return "failed"
    # Success: green dot, corroborated by the ABSENCE of contradicting
    # failure signals. A green dot alongside error text or a placeholder
    # image is contradictory → uncertain, keep watching rather than guess.
    if r.get("dotGreen"):
        if r.get("hasErrText") or r.get("isPlaceholderImg"):
            return None
        return "success"
    return None  # yellow, no dot, or anything ambiguous


# READING THE HISTORY PAGE FOR EVERY MODEL WE ARE STILL WAITING ON.
#
# Returns {model name: [rows]} plus a short diagnostic string for the log.
#
# ONE SEARCH PER DISTINCT MODEL, not one per pending job — a model with a main run and an edit
# round in flight is two jobs and one search. The site's own search box is what filters, so it
# is typed with the model's SITE name: our catalogue name carries a [T2V]-style suffix the
# website has never shown, and typing that finds nothing at all. That mismatch is the single
# most repeated source of silent "never appeared" failures in this project.
#
# The wait after typing is a poll, not a sleep: the table re-renders when the filter lands, and
# reading it too early returns the previous model's rows — which is how a job was once
# confirmed against someone else's result.
async def _scrape_history_rows_for_pending(watcher_page, pending_names, search_name_by_name,
                                     search_selector, has_search,
                                     rows_by_name, search_diag):
    for pname in pending_names:
        try:
            if has_search:
                # page.fill() handles React-controlled inputs correctly (it
                # sets the value via the native setter and fires the right
                # events, same mechanism the manual approach needed) and
                # avoids passing a DOM handle + a string as two separate
                # evaluate() args — Playwright's Python evaluate() only
                # accepts ONE arg, which was silently erroring out every
                # search and causing every model to falsely time out as
                # "never appeared."
                await watcher_page.fill(search_selector, search_name_by_name.get(pname, pname))
                # Wait for the FILTERED rows to actually RENDER before reading —
                # the old fixed 600ms read the table before it updated on slow
                # render days, so it saw 0 rows and falsely "missed" a job that
                # was really there (confirmed live: searching + waiting for the
                # row to render reliably surfaces the completed green row). Poll
                # until this model's row renders, or a short timeout if it truly
                # isn't there yet. This makes the watcher RELIABLE without
                # lowering the confirmation bar.
                # The FULL site name, normalized — not stripped at the first '[', which
                # collapsed 43 families of distinct models onto one string and let a
                # SIBLING variant's row satisfy this 'has our row rendered yet?' poll,
                # so the table got read before the row we actually wanted was there.
                _core_pn = _norm_name(search_name_by_name.get(pname, pname))
                for _w in range(14):  # up to ~4.2s, breaks as soon as the row renders
                    try:
                        _ready = await watcher_page.evaluate("""(core) => {
                            const trs = Array.from(document.querySelectorAll('tbody tr'));
                            if (!trs.length) return false;
                            return trs.some(tr => (tr.textContent || '').toLowerCase().includes(core));
                        }""", _core_pn)
                    except Exception:
                        _ready = False
                    if _ready:
                        break
                    await watcher_page.wait_for_timeout(300)

            # Expand truncated error text so a real failure carries a real
            # message — cheap now since the filtered set is always small.
            for _ in range(3):
                spans = await watcher_page.query_selector_all('span:has-text("(expand)")')
                if not spans:
                    break
                for s in spans:
                    try:
                        await s.click(timeout=300)
                    except Exception:
                        pass
                await watcher_page.wait_for_timeout(200)

            found_rows = await watcher_page.evaluate("""() => {
                const rows = Array.from(document.querySelectorAll('tbody tr'));
                return rows.slice(0, 20).map(r => {
                    const cells = Array.from(r.querySelectorAll('td'));
                    if (cells.length < 5) return null;
                    const category = cells[1] ? cells[1].textContent.trim() : '';
                    const promptCell = cells[2] ? cells[2].textContent : '';
                    const model = cells[3] ? cells[3].textContent.trim() : '';
                    const timeText = cells[4] ? cells[4].textContent.trim() : '';
                    const cost = cells[6] ? cells[6].textContent.trim() : '';

                    // Primary status signal: every thumbnail carries a small
                    // colored dot in its bottom-right corner — bg-green-500
                    // (success), bg-red-500 (failed), bg-yellow-500 (in
                    // progress) — confirmed live and directly against the
                    // site. Replaces two earlier, fragile text-based
                    // heuristics that both silently defaulted ambiguous/empty
                    // states to "success".
                    const dot = cells[0] ? cells[0].querySelector('[class*="rounded-full"][class*="absolute"][class*="bg-"]') : null;
                    const dotClass = dot ? dot.className : '';
                    const dotGreen = /bg-green-500/.test(dotClass);
                    const dotRed = /bg-red-500/.test(dotClass);
                    const dotYellow = /bg-yellow-500/.test(dotClass);
                    const noDot = !dot;

                    // Corroborating signals (used by the Python side to
                    // cross-check the dot, so no single indicator can produce
                    // a false positive/negative on its own):
                    //  - error text in a .text-red-400 element (failure)
                    //  - thumbnail alt="failure" or the no-media placeholder
                    //    image (failure) vs a real generated thumbnail (success)
                    const errEl = r.querySelector('.text-red-400');
                    const img = cells[0] ? cells[0].querySelector('img') : null;
                    const imgAlt = img ? (img.getAttribute('alt') || '') : '';
                    const imgSrc = img ? (img.getAttribute('src') || '') : '';
                    const isPlaceholderImg = /no-media|failure/i.test(imgAlt) || /no-media/i.test(imgSrc);

                    let err = errEl ? errEl.textContent.replace(/\\(expand\\)|\\(collapse\\)/g, '').trim() : '';
                    if (!err) {
                        const parts = promptCell.split('(collapse)').filter(Boolean);
                        err = parts.length > 1 ? parts[1].trim() : '';
                    }
                    return {
                        model, category, timeText, cost, err,
                        dotGreen, dotRed, dotYellow, noDot,
                        hasErrText: !!errEl, isPlaceholderImg,
                    };
                }).filter(Boolean);
            }""")
            rows_by_name[pname] = found_rows
            search_diag[pname] = len(found_rows)
        except Exception as e:
            rows_by_name[pname] = []
            search_diag[pname] = f"error: {e}"


# ── Redundancy / anti-false-positive-and-negative rules ──────────────
# Nearly every failure mode found while building this system was a false
# positive (a rejection or still-in-progress job misread as success) or a
# false negative (a real success misread as "never appeared"). So NO
# terminal verdict (success or failed) is ever recorded from a single
# observation. Instead:
#   1. The dot color is cross-checked against independent corroborating
#      signals (error text, thumbnail placeholder image, cost) — a dot
#      whose color CONTRADICTS its corroborators is treated as uncertain,
#      not trusted.
#   2. A terminal verdict must be observed on TWO consecutive checks
#      (~24s apart — two CHECK_INTERVAL_S cycles) with the SAME result
#      transient/mid-render misread on one scrape can't finalize anything.
#   3. "Never appeared" requires MULTIPLE consecutive misses AND the age
#      threshold — one hiccup (e.g. a slow search filter) can't strand a
#      model that's actually fine.
#
# RULE 2 APPLIES TO THE QUEUE API TOO, and for a long time it did not. The streak was enforced on
# the DOM fallback while the PRIMARY path — the queue reader above — recorded a terminal `success`
# the first time a previously-seen job was missing from every bucket, reasoning that a real
# failure would still be listed under failedJobs.
#
# The reasoning is sound; the evidence is the weakest behind any verdict here. Everywhere else
# something was SEEN: a dot, an error string, a cost, a status field. There, nothing was — success
# was inferred from ABSENCE, which is also what a single dropped API response looks like, and what
# a name collision looks like when a twin in the other phase claims the job id first
# (_match_queue_job matches on search_name and skips already-claimed ids). One unlucky cycle and a
# model nobody confirmed is reported to the team as working.
#
# The one-cycle shortcut below does not extend to it, and the contrast is the argument: that
# shortcut needs a billed cost alongside a success dot — four independent signals agreeing.
# Absence is not a signal, so it does not get the shortcut.
# tests/test_the_verdict_needs_evidence.py drives this.
TERMINAL_STREAK_REQUIRED = 2
MISS_STREAK_REQUIRED = 3



async def _gather_history_rows_for_pending(watcher_page, pending, dashboard, hints):
    """Collect the evidence for one confirmation pass, or None if there is nothing to judge.

    Two sources, in order. The site's own queue API is authoritative and, when it answers,
    resolves every waiting job by itself — including re-saving the pending list — so there is
    nothing left for the caller to do. Only when it is unavailable does this fall back to
    typing each waiting model's SITE name into Usage History's own search box and scraping the
    rows that come back.

    Returns the rows keyed by our internal model name, or None meaning ABANDON THIS PASS.

    The None is not "no rows". All three of its causes mean the same thing — the API already
    handled the cycle, the page's JS context was destroyed twice running, or list view has no
    rows at all — and in the first of those the pending file has ALREADY been re-saved, so
    carrying on with the snapshot taken at the top of the pass would resurrect entries it just
    removed. Test it with `is None`, never for falsiness: the dict is never empty on the
    success path today, so a falsy test happens to behave identically, and the day that changes
    it silently turns every waiting job into "row not seen".
    """
    try:
        if await _resolve_pending_via_queue_api(watcher_page, dashboard, hints):
            return
    except Exception as _e:
        # ABANDON THE PASS. The resolver has already recorded verdicts and merge-saved the
        # pending file for the items it got through; scraping the DOM now, with the snapshot
        # taken at the top of this pass, would judge those same items a second time — two
        # failure records and two resubmissions per model (2026-09-10). The next cycle starts
        # from the saved file.
        print(f"  [Watcher/API] queue-API path errored ({_e}); abandoning this pass — the next "
              f"cycle starts from what was saved")
        return None

    # NO PAGE MEANS NO FALLBACK, and saying so is better than crashing on it. The API route
    # above works without a browser; everything below this line reads a rendered page, so a
    # pass reached with no page has already had its only chance. Returning None is this
    # function's own word for "abandon this pass", which the caller already handles.
    if watcher_page is None:
        _write_watcher_debug("api_only_pass", {"resolved": False})
        return

    await ensure_history_list_view(watcher_page)
    try:
        has_rows = await watcher_page.evaluate("() => !!document.querySelector('tbody tr')")
    except Exception:
        # Execution context can be transiently destroyed right after
        # ensure_history_list_view()'s own click triggers a re-render —
        # one short retry rather than bailing on a purely transient race.
        await watcher_page.wait_for_timeout(500)
        try:
            has_rows = await watcher_page.evaluate("() => !!document.querySelector('tbody tr')")
        except Exception:
            return
    if not has_rows:
        _write_watcher_debug("no_rows", {"url": watcher_page.url})
        return

    # Usage History's row list is lazy-loaded/virtualized — confirmed live,
    # repeatedly, that trying to make the WHOLE list visible at once (tall
    # viewport + scroll-triggered cascade loading) is fundamentally
    # unreliable: row counts swung from 1 up to 100+ and back down
    # unpredictably, and a model's own row could sit completely un-rendered
    # for minutes at a stretch — long enough to blow past the 3-minute
    # "never appeared" timeout for models that had ALREADY succeeded
    # (Bernini-R, ACE-Step — both previously rock-solid — failed this way in
    # back-to-back test runs). Scrolling more, or waiting longer, never
    # reliably fixed it; the list's own virtualization behavior just isn't
    # something a viewport trick can fully control.
    #
    # The robust fix: don't try to see the whole list. Use the page's own
    # "Search prompts, models, or settings..." box to filter down to just
    # ONE pending item's name at a time. A filtered result set of a handful
    # of rows is small enough to always render completely, regardless of
    # whatever virtualization the unfiltered list does — there's no long
    # list left to virtualize.
    search_selector = 'input[placeholder*="Search prompts"]'
    has_search = await watcher_page.query_selector(search_selector) is not None
    rows_by_name = {}
    search_diag = {}
    # Search Usage History by the model's REAL site name (search_name), not our
    # internal `name` — the latter may carry a "[TYPE]" disambiguation suffix
    # (e.g. "Kling Image v3 [I2I]") that never appears in the history's Model
    # Name column, so searching by it returns nothing. Fall back to `name` for
    # older pending entries written before search_name existed.
    search_name_by_name = {it["name"]: (it.get("search_name") or it["name"]) for it in pending}
    pending_names = sorted({it["name"] for it in pending})
    # rows_by_name and search_diag are filled IN PLACE — they are the sweep's own working
    # store, read by the matching pass below, not results this hands back.
    await _scrape_history_rows_for_pending(
        watcher_page, pending_names, search_name_by_name, search_selector,
        has_search, rows_by_name, search_diag)

    # Restore the default (unfiltered) view as a courtesy — harmless if this
    # fails since nothing here depends on it for the next check.
    try:
        if has_search:
            await watcher_page.fill(search_selector, '')
    except Exception:
        pass

    _write_watcher_debug("scraped", {
        "search_result_counts": search_diag,
        "pending": [{"name": it["name"], "category": it.get("category"),
                     "submitted_at": it["submitted_at"],
                     "started_confirmed": it.get("started_confirmed")} for it in pending],
    })
    return rows_by_name

def _fail_or_keep_waiting_without_a_history_row(item, still_pending, dashboard, hints):
    """This model has no row in Usage History yet. Decide whether that is a failure.

    Takes the ITEM rather than its five separate fields. Passing name, phase, submitted and
    started_confirmed individually would be four parameters carrying one thing, and they are
    only ever read together — the item is the subject here.

    NEVER APPEARED IS THE HARDEST VERDICT TO GET RIGHT, which is why so little of this is a
    straight "no row means failed": a slow search filter, a row pushed below the fold, a page
    still rendering — any of those look identical to a job that never started. So a miss has to
    repeat, AND the job has to be old enough, before this gives up on it.

    Every path here ends the item's turn; the caller does the `continue`. That is faithful
    because the original block could not fall through either — all three of its exits were a
    continue, so nothing after it ever ran for this item.
    """
    name = item["name"]
    phase = item.get("phase", "main")
    started_confirmed = item.get("started_confirmed", False)
    submitted = submitted_time(item)
    item["term_status"] = None
    item["term_streak"] = 0
    item["miss_streak"] = item.get("miss_streak", 0) + 1
    age = (datetime.now() - submitted).total_seconds()
    if not started_confirmed and age > 180 and item["miss_streak"] >= MISS_STREAK_REQUIRED:
        # No matching row in Usage History across multiple consecutive
        # checks spanning >3 min — confirmed live this genuinely
        # happens (ElevenLabs - Eleven v3, every run: no error on the
        # category page, but no real generation was ever created).
        # Requiring several consecutive misses (not just one) guards
        # against a single transient scrape/search hiccup stranding a
        # model that's actually fine.
        err = "No matching generation ever appeared in Usage History — the job likely never actually started"
        # Count this against the per-run attempt cap and only re-queue
        # while under it. Without this it retried FOREVER: this model
        # SUBMITS fine (so the drain's resubmit never throws, and the drain
        # only increments the counter on a throw) but never appears in
        # history (so we land here again) — neither path bumped the counter,
        # so the cap never tripped. Mirrors the queue-API 'never appeared'
        # branch above (_resolve_pending_via_queue_api).
        _model_fail_counts[name] = _model_fail_counts.get(name, 0) + 1
        _n = _model_fail_counts[name]
        print(f"  [Watcher] '{name}' never appeared in Usage History (>{item['miss_streak']} checks, >3 min) — treating as failed (attempt {_n}/{MAX_MODEL_ATTEMPTS})")
        _mark(dashboard, phase, name, 'failed', error=err)
        learn_from_failure(hints, name, err, 0, upload_sources=item.get("upload_sources"))
        if _n < MAX_MODEL_ATTEMPTS:
            _requeue_later(name, err, phase)
        else:
            print(f"  [Watcher] '{name}' — giving up after {MAX_MODEL_ATTEMPTS} attempts (not re-queuing)")
        return
    if age > 3600:
        print(f"  [Watcher] '{name}' still unresolved after 60 min — leaving as success_pending")
        return
    still_pending.append(item)
    return


# THE NUMBER IN THE REPORT HAS TO BE THE NUMBER. An "unconfirmed" model is one the site
# was still thinking about when the report went out — honest at that instant and stale
# minutes later. Bytedance - Lynx went to Slack as "1 unconfirmed" and was resolved
# eleven minutes afterwards: it had failed, "your request took too long to process".
# The app got it right; the only thing anybody reads got it wrong.
#
# The owner chose to WAIT rather than send a follow-up, knowing the report is then as
# late as the slowest straggler. That is the trade; the ceiling keeps it from meaning
# "never". Lives here rather than in the engine because confirming a generation is this
# module's job — confirm_without_a_browser, which it calls, is directly below.
# How long the report may wait for a model the site has not answered on. The owner chose
# accuracy over speed here — the report is now as late as the slowest straggler — so this is
# the backstop that keeps "as late as the slowest" from meaning "never". Lynx, the case that
# prompted it, resolved in eleven minutes.
_STRAGGLER_CEILING_S = 15 * 60


async def _settle_the_stragglers(dashboard, hints, ceiling_s=_STRAGGLER_CEILING_S):
    """Ask the site about every model still without a verdict, before the run reports."""
    import time as _t
    pend = _unsettled_names(dashboard)
    if not pend:
        return
    print(f"\n  {len(pend)} model(s) have no verdict yet — asking the site before reporting, "
          f"so the number in the report is the number ({', '.join(pend[:4])}"
          f"{'…' if len(pend) > 4 else ''})")
    _deadline = _t.time() + ceiling_s
    while _t.time() < _deadline:
        if _stop_requested():
            break
        try:
            await confirm_without_a_browser(dashboard, hints)
        except Exception:
            pass
        pend = _unsettled_names(dashboard)
        if not pend:
            print("  every model has a verdict now — reporting")
            return
        await asyncio.sleep(15)
    pend = _unsettled_names(dashboard)
    if pend:
        print(f"  {len(pend)} model(s) still had no answer after {int(ceiling_s / 60)} minutes, "
              f"so the report says unconfirmed and means it: {', '.join(pend[:6])}")


def _unsettled_names(dashboard):
    out = []
    for store in ((dashboard.results or {}), (getattr(dashboard, 'edit_results', None) or {})):
        out += [n for n, r in store.items()
                if (r or {}).get('status') in ('running', 'success_pending')]
    return out

async def confirm_without_a_browser(dashboard, hints, seconds=60):
    """One confirmation pass that needs no browser of any kind. Says whether it could answer.

    THE SECOND CONFIRMER. Reported as the run sitting there with nothing generating and nothing
    remaining, taking five to ten minutes to admit it had finished: the watcher's browser had
    died, and the pending list that nothing else could clear was the only thing holding the run
    open. The watcher itself now works without a browser, which covers a dead PAGE; this is for
    a dead TASK, and lives here rather than in the run loop because asking the site what
    finished is this module's job.

    Bounded and never raising: a safety net that can hang is not a safety net.
    """
    try:
        await asyncio.wait_for(_check_pending_confirmations_once(None, dashboard, hints),
                               timeout=seconds)
        return True
    except Exception as e:
        print(f"     the direct check could not answer either ({type(e).__name__})")
        return False


async def _check_pending_confirmations_once(watcher_page, dashboard, hints):
    """One pass: re-check /history for every job in pending_confirmations.json
    and resolve whatever has real evidence now. Returns nothing — updates
    run_log.json (via dashboard), model_hints.json, and delayed_failures.json
    directly so both the live main loop and a one-shot drain call see the
    same effect.

    Matches by model name AND category (never name alone) — confirmed live
    that several catalog entries share one literal site-side model name
    across input-type variants (our own "[I2V]"/"[T2V]" disambiguation
    suffixes never appear in Usage History's Model Name column at all; only
    the separate Category column distinguishes them), and additionally
    requires the row's own "Time Started" to be at/after our submission —
    confirmed live that a same-named older row can otherwise get mistaken
    for the current submission and falsely confirm it as done seconds after
    it was actually submitted (a genuinely 20+-minute job "confirmed" in 28s).
    Among multiple candidates, picks whichever is closest in time to our
    submission, not just the first in DOM order.
    """
    pending = load_pending_confirmations()
    if not pending:
        return

    # FIX: this used to do its own bare goto()+fixed wait, with no explicit
    # list-view enforcement — it happened to work in practice as long as the
    # browser profile's list-view preference was already active from some
    # earlier session, but that's an unverified assumption, not a guarantee.
    # Confirmed live: a Phase-2 test sat at "still pending" for the FULL
    # 40-minute drain window without ever resolving, most likely because its
    # watcher tab wasn't actually in list view — Gallery view's DOM has no
    # 'tbody tr' at all, so the row-scraping below would silently find zero
    # rows and treat every pending item as unmatched forever. Reusing
    # ensure_history_list_view() (navigate + force list view + wait for a
    # real data row, not just a loading skeleton) closes that gap.
    #
    # PRIMARY PATH: resolve everything from the site's authoritative queue API
    # first. If it handled this cycle, we're done — no DOM scraping at all. The
    # scrape below runs ONLY as a fallback when the API is unavailable.
    rows_by_name = await _gather_history_rows_for_pending(
        watcher_page, pending, dashboard, hints)
    if rows_by_name is None:
        return


    still_pending = []
    for item in pending:
        name = item["name"]
        category = item.get("category", "")
        phase = item.get("phase", "main")
        started_confirmed = item.get("started_confirmed", False)
        submitted = submitted_time(item)
        # Match against the real site name, not our (possibly suffixed) `name`.
        search_name = item.get("search_name") or name

        candidates = []
        for r in rows_by_name.get(name, []):
            # Compare on the site name, normalized — our `name`'s "[TYPE]" suffix
            # never appears in the history's Model Name column. Same-site-name
            # variants are still told apart by category + timestamp below.
            if r["model"].strip().lower() != search_name.strip().lower():
                continue
            if category and r["category"] and r["category"] != category:
                continue
            row_time = _parse_history_time(r.get("timeText"))
            if row_time is None:
                continue
            delta = (row_time - submitted).total_seconds()
            if delta < -10:  # meaningfully older than our submission — a stale row, not ours
                continue
            candidates.append((abs(delta), r))
        candidates.sort(key=lambda c: c[0])
        match = candidates[0][1] if candidates else None

        if not match:
            # Reset any terminal streak — we didn't even see the row this time.
            _fail_or_keep_waiting_without_a_history_row(
                item, still_pending, dashboard, hints)
            continue

        # We found the row — reset the miss streak.
        item["miss_streak"] = 0
        # ANY matched row proves this job DID appear in Usage History, so it can
        # never be a "never appeared → failed" false-negative from here on — even
        # if later polls transiently miss the (virtualized/lazy-loaded) row.
        # FIX: a fast model (Ideogram v2 Turbo, 15s) was first seen already GREEN
        # (success), so started_confirmed never got set (it was only set on a
        # YELLOW dot); the next poll missed the row and wrongly flipped it to
        # "never appeared → failed" despite having just observed the success.
        item["started_confirmed"] = True

        if match["dotYellow"]:
            # In progress — interim, not terminal. Safe to act on a single
            # observation (worst case it's just an early "generating" promote).
            item["term_status"] = None
            item["term_streak"] = 0
            if not started_confirmed:
                item["started_confirmed"] = True
                dur = (datetime.now() - submitted).total_seconds()
                print(f"  [Watcher] '{name}' confirmed generating via Usage History")
                _mark(dashboard, phase, name, 'success_pending', duration=dur)
            still_pending.append(item)
            continue

        # Cross-check the dot against corroborating signals.
        status = _corroborated_status(match)
        if status is None:
            # Uncertain (no dot, or dot contradicts its corroborators, or a
            # bare red dot with no supporting evidence) — don't guess. Reset
            # the streak and wait for a clearer reading next cycle.
            item["term_status"] = None
            item["term_streak"] = 0
            still_pending.append(item)
            continue

        # Terminal candidate — normally require TWO consecutive matching
        # observations, guarding against a single transient misread. FAST PATH:
        # a success that ALSO shows a real billed cost is corroborated by FOUR
        # independent signals at once — green dot + real generated thumbnail +
        # no error text (all three already required by _corroborated_status to
        # return 'success') PLUS a non-zero cost proving the job actually
        # completed and was charged. Those four can't plausibly all misread on
        # the same observation, so such a success is confirmed on the FIRST
        # sighting instead of waiting a whole extra ~poll cycle. Failures, and
        # any success WITHOUT a billed cost yet, still require the full two
        # consecutive observations — reliability for the ambiguous cases is
        # unchanged.
        _cost = (match.get("cost") or "").strip()
        _cost_billed = _cost not in ("", "0", "--", "-")
        required_streak = 1 if (status == "success" and _cost_billed) else TERMINAL_STREAK_REQUIRED

        if item.get("term_status") == status:
            item["term_streak"] = item.get("term_streak", 1) + 1
        else:
            item["term_status"] = status
            item["term_streak"] = 1

        if item["term_streak"] < required_streak:
            print(f"  [Watcher] '{name}' observed {status} ({item['term_streak']}/{required_streak}) — confirming on next check")
            still_pending.append(item)
            continue

        dur = (datetime.now() - submitted).total_seconds()
        if status == "failed":
            err = match["err"] or "Delayed failure — server rejected the job after generation started"
            print(f"  [Watcher] '{name}' confirmed FAILED (x{item['term_streak']}): {err[:150]}")
            _mark(dashboard, phase, name, 'failed', error=err, duration=dur)
            learn_from_failure(hints, name, err, 0, upload_sources=item.get("upload_sources"))
            # Cap resubmissions on THIS (DOM) path too — it used to re-queue
            # every cycle with no attempt accounting (the queue-API path caps;
            # this one didn't), so when the queue API was unavailable a real
            # failure could resubmit indefinitely = credit-burning storm. Same
            # rule: TRANSIENT site hiccups don't consume an attempt.
            _requeue, _note = _may_requeue(name, err)
            print(f"  [Watcher] '{name}' — {_note}")
            if _requeue:
                _requeue_later(name, err, phase)
        else:
            print(f"  [Watcher] '{name}' confirmed successful via Usage History (x{item['term_streak']})")
            _mark(dashboard, phase, name, 'success', duration=dur)
            # AND ITS PICTURE — same omission as the aged-out path above. A model confirmed
            # from Usage History is just as successful as one the queue API reported, and its
            # card was just as blank.
            try:
                asyncio.create_task(find_and_record_the_picture(
                    watcher_page, dashboard, name,
                    item.get("search_name") or name, None, phase))
            except Exception:
                pass
            await _refresh_credits_spent(watcher_page, dashboard)   # live Credits Spent

    # RACE FIX (confirmed live): this check ran across several seconds of
    # awaits (navigate + per-model Usage-History searches). During that
    # window, run_model()'s add_pending_confirmation() (a separate load-append-
    # save on the same file, interleaved via asyncio) can register a NEWLY
    # submitted model. Blindly doing save_pending_confirmations(still_pending)
    # — a list derived from the STALE `pending` snapshot loaded at the top of
    # this function — would clobber that fresh entry, silently dropping the
    # model from tracking so it strands at 'running' forever even though it
    # actually succeeded (confirmed live: Nano Banana 2 succeeded on the site
    # but never appeared in any watcher pending list — its registration was
    # eaten by exactly this clobber).
    #
    # Fix: re-read the file NOW (no awaits between here and the save, so this
    # read-modify-write is atomic under asyncio's single thread) and merge:
    #   - drop only the keys THIS pass actually resolved (success/failed),
    #   - keep our in-place-updated versions of the items we still own
    #     (streak/miss counters etc.),
    #   - preserve any other entries — these were added concurrently during
    #     our awaits and must NOT be lost.
    _merge_and_save_what_is_still_pending(pending, still_pending)


WATCHER_DEBUG_FILE = _os.path.join(_env_cfg.ARTIFACTS_DIR, "watcher_debug.json")   # beside the run's other diagnostics (B48)


def _write_watcher_debug(tag, data):
    """Temporary diagnostic aid: stdout is fully buffered when redirected to
    a file (see server.py's Popen), so prints from the watcher's background
    task are invisible until the whole process exits — useless for live
    debugging. This writes a small rolling JSON log instead, readable at any
    time without waiting for the process to end."""
    try:
        _os.makedirs(_os.path.dirname(WATCHER_DEBUG_FILE), exist_ok=True)
        entries = []
        if _os.path.exists(WATCHER_DEBUG_FILE):
            try:
                with open(WATCHER_DEBUG_FILE, encoding="utf-8") as f:
                    entries = json.load(f)
            except Exception:
                # torn-read-ok: a rolling 50-entry diagnostic of what the watcher last saw,
                # kept only because a background task's prints are buffered until the process
                # exits. It discards older entries by design; losing it costs nothing.
                entries = []
        entries.append({"time": datetime.now().strftime('%H:%M:%S'), "tag": tag, **data})
        entries = entries[-50:]
        _env_cfg.atomic_write_json(WATCHER_DEBUG_FILE, entries, default=str)
    except Exception:
        # torn-read-ok: same rolling diagnostic as above. Failing to write it must never
        # interrupt the watcher, which is the only thing that notices a finished job.
        pass


# THE LAST SESSION THAT WORKED, kept so a rebuild does not depend on the run's own browser.
_LAST_STORAGE_STATE = None


async def _storage_state_for_the_watcher(main_context):
    """The signed-in session to give the hidden watcher, without hanging on a busy browser.

    THIS WAS THE FIRST LINE OF THE REBUILD and it reached into the RUN's browser to export its
    cookies. So when the watcher's page died, rebuilding it required the run's browser to answer
    promptly — and a rebuild happens precisely when things are going badly, which is when it is
    least likely to. Every relaunch on 21 August spent its whole two-minute budget and failed
    with an empty error, because an asyncio timeout has no message: nothing in the log said
    WHICH step had run out of time.

    Bounded, and it falls back to the session that worked last time rather than failing. A
    slightly older cookie jar is worth vastly more than no watcher at all — and if the session
    has genuinely expired, the watcher's own login check says so in its own words.
    """
    global _LAST_STORAGE_STATE
    try:
        state = await asyncio.wait_for(main_context.storage_state(), timeout=20)
        _LAST_STORAGE_STATE = state
        return state
    except BaseException as e:
        if _LAST_STORAGE_STATE is None:
            raise RuntimeError(
                "could not export the signed-in session from the run's browser "
                "(%s) and there is no earlier one to fall back on" % type(e).__name__) from None
        print("  [Watcher] the run's browser could not hand over its session (%s) — "
              "rebuilding with the one from last time" % type(e).__name__)
        return _LAST_STORAGE_STATE


async def _launch_hidden_history_watcher(p, main_context, http_credentials):
    """Launch a second, genuinely headless (not minimized — no window exists
    at all) browser dedicated to watching Usage History, using the main
    browser's own exported login session.

    A second process can't just reuse browser_profile directly — confirmed
    the hard way earlier that Chromium allows only one process per
    persistent profile dir; a second launch against the same one fails
    outright with "Opening in existing browser session". Exporting
    storage_state (cookies + local storage) and importing it into a fresh,
    unrelated headless context sidesteps that lock entirely while still
    landing already logged in.
    """
    storage_state = await _storage_state_for_the_watcher(main_context)
    _ledger("browser_open", model=RUN.model_name, which="history_watcher",
            headless=True)
    # Headless counts as background to Chrome too, and this browser's whole job is polling
    # the queue API and the history page on timers — precisely what throttling holds back.
    # Headless, so no restore bubble is possible here — but it goes through the shared list
    # anyway. The rule that matters is 'no launch writes its own args', and one exception
    # 'because this one is fine' is exactly how the other eleven drifted in the first place.
    watcher_browser = await p.chromium.launch(
        headless=True, args=_bsess.launch_args(_no_throttle_args()))
    # WE OWN THIS PROCESS FROM HERE.
    #
    # Nothing else holds a reference to the browser just launched, and Playwright's Browser has
    # no finaliser — so if anything below raises, that Chromium becomes unreachable and survives
    # to the end of the run. The watcher retries this every 12 seconds, so one unclosed browser
    # per failed attempt stacks up on a machine that is, by definition, already in trouble.
    # Nothing sweeps them mid-run: _force_close_browser only fires if the MAIN context's close
    # times out.
    #
    # BaseException rather than Exception, and that is load-bearing. asyncio.CancelledError is a
    # BaseException, and the relaunch timeout further down cancels this coroutine mid-launch —
    # so `except Exception` would leak on precisely the path that timeout creates. The two
    # changes have to ship together for that reason: bounding the wait without this would make
    # the leak MORE frequent, not less.
    try:
        watcher_context = await watcher_browser.new_context(
            storage_state=storage_state,
            http_credentials=http_credentials,
            ignore_https_errors=False,
            # Confirmed live: Usage History's row list is virtualized/windowed —
            # only rows that fit within the viewport actually exist in the DOM;
            # anything scrolled (or, since we never scroll, simply pushed down
            # by newer "Newest First" submissions) past the fold un-mounts
            # entirely. Playwright's default 1280x720 viewport barely fits 2-3
            # of these tall row cards, so a model's own row could vanish from
            # the scrape before the watcher ever got a chance to match it —
            # confirmed live: Bernini-R's and Alibaba Happy Horse's own rows
            # both disappeared within a couple of checks, well before their
            # jobs could possibly have finished, causing false "never appeared"
            # failures. A generously tall viewport avoids needing to scroll at
            # all for any realistically-sized run.
            #
            # THE COST IS NOT FREE, and the sentence that used to end this comment said it was
            # — "since nothing ever renders a real window (headless=True)". Headless skips
            # PAINT. It does not skip LAYOUT, and the history list is virtualised: it builds
            # rows to fill whatever viewport it is given. Asking for 12,000px therefore asks it
            # to mount and lay out roughly sixteen times the DOM it otherwise would, every time
            # this page is opened — which is every twelve seconds for the length of a run.
            #
            # LEFT AS IT IS ON PURPOSE, because what it buys is not cosmetic. Bernini-R's and
            # Alibaba Happy Horse's rows both vanished from the scrape within a couple of checks
            # — long before their jobs could have finished — and were recorded as "never
            # appeared" failures on generations that were running perfectly. A false failure on
            # a real generation is worse than a layout pass.
            #
            # WHAT WOULD SETTLE IT: the site caps the account at ten concurrent generations, so
            # the rows that can matter at any moment are bounded, and a height derived from that
            # cap rather than a round number would keep the guarantee at a fraction of the cost.
            # That needs measuring against a live run — how tall a row card actually is, and how
            # far back the scrape needs to see — which is not something to guess at, because
            # guessing low reintroduces exactly the failure above.
            viewport={"width": 1280, "height": 12000},
        )
        watcher_page = await watcher_context.new_page()
        # This tab has NO checkpoint recoveries at all — it lives the whole run and only ever
        # polls. The watchdog is the only thing that will ever reload its crash screen.
        start_crash_watchdog(watcher_page, where="on the watcher's tab")
        await ensure_history_list_view(watcher_page)
    except BaseException:
        try:
            await watcher_browser.close()
        except BaseException:
            pass
        raise
    try:
        logged_in = await watcher_page.evaluate(
            "() => !!document.querySelector('[aria-label*=\"Signed in\"], [aria-label*=\"credits available\"]')"
        )
        has_list_toggle = await watcher_page.evaluate(
            "() => !!document.querySelector('button[aria-label=\"List view\"]')"
        )
        row_count = await watcher_page.evaluate("() => document.querySelectorAll('tbody tr').length")
    except Exception as e:
        logged_in, has_list_toggle, row_count = None, None, f"eval failed: {e}"
    _write_watcher_debug("launch", {
        "url": watcher_page.url, "logged_in": logged_in,
        "has_list_toggle": has_list_toggle, "row_count": row_count,
        "cookie_count": len(storage_state.get("cookies", [])),
    })
    return watcher_browser, watcher_page


# HOW LONG A MESH RENDER IS GIVEN before the card is allowed to show an icon instead. The site
# draws these a few seconds after the job completes, so these waits are generous rather than
# hopeful — and the last one is the point at which "it is still coming" stops being true.
_MESH_RENDER_WAITS_S = (8, 15, 30, 60)


# HOW LONG THE VIEWER IS GIVEN to load a mesh before the render is looked for again. The site
# draws the render from what its own viewer loads, and the two meshes that had not appeared at
# 43 seconds in the measurement are the two largest files on that run.
_VIEWER_LOAD_S = 25


async def _keep_after_the_mesh_render(page, dashboard, name, search_name, queue_id, phase):
    """Get a 3D card's render out of the site, then say honestly if there is not going to be one.

    THREE ANSWERS, AND THE SITE GIVES ALL THREE ITSELF. This used to consult a hand-kept list of
    "containers the site never renders", built by cross-tabulating one run. The list was wrong,
    and provably: Tripo3d h3.1 returns an FBX and has a render, while Tripo3d h3.1 (t2-3d)
    returns an FBX and has none. The container is not what decides — so nothing here guesses at
    it any more. The tile itself says which of three states it is in (see
    nudge_the_site_to_draw_it for the measurement), and each has its own answer:

        a render          take it
        a file icon       the site shows an icon for this container and offers Download rather
                          than View Mesh, so the card shows an icon too, at once — waiting for
                          a picture nothing is drawing only keeps it blank longer
        a placeholder     the site has not drawn one AND will not on its own. Open the mesh in
                          its own viewer once, the way a person would, and it draws one.

    RUNS BESIDE THE RUN, not in it: a model finishing must not wait on a picture. Every failure
    here is silent by design — the worst case is a card that shows the file icon the site itself
    shows, which is the honest fallback rather than a blank square.
    """
    seen = {}
    # FIRST, FOR A RENDER THAT IS SIMPLY LATE. Most GLB results have one within seconds of the
    # job finishing, and those cost nothing but the looking.
    for wait in _MESH_RENDER_WAITS_S[:2]:
        await asyncio.sleep(wait)
        try:
            if await capture_mesh_thumbnail_now(page, dashboard, name, search_name, queue_id,
                                                phase=phase, saw=seen):
                print(f"  [Watcher] '{name}': the mesh render arrived {wait}s later")
                return True
        except Exception:
            pass
        if seen.get("state") == "file-icon":
            kind = str(seen.get("kind") or "file").lower()
            try:
                dashboard.mark_no_thumbnail(
                    name, "the site shows a .%s file icon for this result rather than a "
                          "picture — there is no render to take" % kind, phase=phase)
                print(f"  [Watcher] '{name}': the site shows a .{kind} icon for this one, "
                      f"so the card does too")
            except Exception:
                pass
            return False

    # THEN OPEN IT ONCE, which is what makes the site draw it.
    if seen.get("state") == "placeholder":
        try:
            gid = generation_id_for(search_name, queue_id)
            if gid and await nudge_the_site_to_draw_it(await _mesh_page(page), gid,
                                                       search_hint=search_name,
                                                       hold_s=_VIEWER_LOAD_S):
                print(f"  [Watcher] '{name}': the site had drawn no render, so it was opened "
                      f"in the site's own mesh viewer once")
        except Exception:
            pass

    for wait in _MESH_RENDER_WAITS_S[2:]:
        await asyncio.sleep(wait)
        try:
            if await capture_mesh_thumbnail_now(page, dashboard, name, search_name, queue_id,
                                                phase=phase, saw=seen):
                print(f"  [Watcher] '{name}': the mesh render arrived after it was opened")
                return True
        except Exception:
            pass
    # NO RENDER IS COMING. Said on the card rather than left as an empty square for the rest of
    # the run.
    try:
        dashboard.mark_no_thumbnail(
            name, "the site drew no render for this mesh, even after its own viewer was opened "
                  "on it — worth the web team's attention", phase=phase)
        print(f"  [Watcher] '{name}': still no mesh render after "
              f"{sum(_MESH_RENDER_WAITS_S) + _VIEWER_LOAD_S}s — the card falls back to an icon")
    except Exception:
        pass
    return False


async def _site_json_without_a_page(path):
    """The lookup's fetcher for a run with no browser: the plain-HTTP site GET this module
    already uses for the queue, so a success confirmed without a page still gets its
    picture instead of twelve silent failures (A25, 2026-09-10)."""
    return await _site_json(None, path)


async def find_and_record_the_picture(watcher_page, dashboard, name, search_name,
                                     queue_id=None, phase="main", queue_thumb=None):
    """Find this generation's thumbnail and record it against the card.

    ONE LOOKUP, THREE CALLERS — and the two that were missing are the whole bug. A model is
    marked successful from three separate places in this watcher:

      * the queue API reporting the job completed,
      * the job AGEING OUT of the live queue — gone without a failure, so it finished,
      * confirmation from Usage History.

    Only the first ever asked for a picture. The other two recorded the success and stopped, so
    a model confirmed either of those ways got a green card reading "Confirmed (2 of 2)" that
    never showed anything — no thumbnail, no link, not even the id saying which generation was
    ours. Reported five times in one run, each time with the generation open on the site,
    finished, its picture plainly there. Eight of that run's 125 successes were in that state,
    and SEVEN OF THE EIGHT had no queue id, which is the fingerprint of the two callers that
    never got here.

    `queue_id` may be None, which is exactly the case those two are in. The lookup then falls
    back to the newest record carrying a thumbnail for this name — what it was built to do. An
    exact id is better when there is one, because it is what stops two variants sharing a site
    name from sharing a picture; but having no id is no reason to show nothing at all.

    Never raises. This is the card's picture, not the run.

    `queue_thumb` (2026-08-24): the completed queue row ALREADY carries thumbnailUrl, so the
    card gets its picture the instant the success is confirmed — recorded first, before any
    lookup. The history text-search this function then runs for the richer record is
    measurably FLAKY (the same query answered 5 rows and then 0 two minutes apart), which is
    why cards used to sit blank until the end-of-run backfill got lucky ("It should give the
    queue card as soon as the thumbnail is available").
    """
    try:
        import urllib.parse as _uq
        if queue_thumb and str(queue_thumb).startswith("http"):
            dashboard.set_result_url(
                name, f"{BASE_URL}/history?search={_uq.quote(search_name or name)}",
                thumbnail_url=str(queue_thumb), phase=phase)
            print(f"  [thumb] '{name}': took the picture straight off the completed queue row")
    except Exception:
        pass
    # LONG ENOUGH TO ACTUALLY FIND IT. This was six tries three seconds apart — eighteen
    # seconds, shared with the six to eight other models in flight and the queue poll on the
    # watcher's one connection. Backing off rather than adding tight retries: the early tries
    # cover the ordinary case in the same time as before, and the later ones spread out so a
    # slow moment costs contention once rather than repeatedly.
    _waits = (2, 3, 3, 4, 6, 8, 12, 16, 20, 25, 30, 30)
    for _try in range(len(_waits)):
        try:
            _dl, _th = await _fetch_generation_result_url(watcher_page, search_name,
                                                         queue_id=queue_id,
                                                         fetch=_site_json_without_a_page)
            if _th:
                dashboard.set_result_url(name, _dl, _th, phase=phase)
                # THE SITE'S OWN ID FOR THIS GENERATION, recorded here because this is the
                # moment we know which record is ours. It is what lets the card open the EXACT
                # generation rather than the newest tile for that model.
                dashboard.set_generation_id(
                    name, generation_id_for(search_name, queue_id), phase=phase)
                # A 3D result's "thumbnail" is the mesh file, which draws nothing. Its real
                # picture is the render the site makes, and that has to be read off the history
                # page — do it now, or the card shows the photo that went IN.
                if not await capture_mesh_thumbnail_now(
                        watcher_page, dashboard, name, search_name, queue_id, phase=phase):
                    # AND IF THE RENDER IS NOT DRAWN YET, KEEP ASKING — then stop pretending.
                    #
                    # REPORTED WITH TWO ARROWS DRAWN AT TWO CARDS: "you keep saying that you are
                    # fixing these no thumbnail Complete issue but it keep popping up", and then
                    # "this one shows a zip file icon on the website, what happened to falling
                    # back to icons?"
                    #
                    # Both halves were true at once. The site's render appears a few seconds
                    # AFTER the job finishes, so a single attempt at completion time misses it
                    # regularly — two of four Rodin models in that run. And the card's icon
                    # fallback was deliberately withheld until the whole RUN ended, because the
                    # earlier instruction was "I only want to see that as a very last resort".
                    # Per-run is far too coarse: a card confirmed in the first ten minutes of a
                    # two-hour run sat blank for the rest of it.
                    #
                    # So the giving-up moment moves from the end of the run to the end of THIS
                    # model's own attempts, which is what "last resort" should have meant.
                    asyncio.create_task(_keep_after_the_mesh_render(
                        watcher_page, dashboard, name, search_name, queue_id, phase))
                # AND THE LOCAL COPY, scheduled rather than awaited and bounded to one at a
                # time: this downloads with a 120-second timeout on the watcher's own
                # connection, which every other model's lookup shares. Awaiting it here once
                # cost ten models their link in a single run.
                _schedule_preview_cache(watcher_page, dashboard, name, _th,
                                        queue_id or name, search_name, phase)
                return True
            if _dl:            # record found; link set, thumbnail still rendering
                dashboard.set_result_url(name, _dl, None, phase=phase)
        except Exception:
            # ONE BAD MOMENT IS NOT AN ANSWER. This used to abandon the whole lookup on the
            # first error, so a page busy with another model's request cost this one its
            # picture permanently.
            pass
        await asyncio.sleep(_waits[_try])
    # WHICH OF THE TWO THINGS WENT WRONG, because they need opposite fixes and one message
    # could not tell them apart. One extra request, only on the give-up path, asks the same
    # question WITHOUT the id: a record found means the search works and our id-matching came
    # up empty; nothing found means the search itself is what failed, and the name we search
    # by is the thing to look at.
    _why = "reason unknown"
    try:
        _anydl, _anyth = await _fetch_generation_result_url(watcher_page, search_name,
                                                           queue_id=None,
                                                           fetch=_site_json_without_a_page)
        if _anyth or _anydl:
            _why = ("the site has records under this name but none matching this run's queue "
                    "id %s" % (queue_id or "(none recorded)"))
        else:
            _why = ("the site returned NO history records for the name we search by (%r) — "
                    "that name is the thing to check" % search_name)
    except Exception as _e:
        _why = "the follow-up lookup also failed (%s)" % str(_e)[:60]
    print(f"  [thumb] '{name}' generated but its picture could not be found after "
          f"{sum(_waits)}s — {_why}; the end-of-run pass will try again")
    return False


async def watch_pending_confirmations(watcher_page, dashboard, stop_event, hints, relaunch=None):
    """Background task, started alongside the main per-model loop, on its own
    hidden headless browser (see _launch_hidden_history_watcher) — the sole
    place either phase's "did it start" and "did it finish" confirmations
    come from. Neither is inferred from the visible page's own DOM anymore
    (confirmed live that local heuristics can be fooled both ways: a job
    that's still generating 20+ minutes later falsely marked done in 28
    seconds, and a job that never created a real generation at all falsely
    marked as started) — Usage History is the one shared source of truth.

    Runs concurrently with the main loop (never blocks it) precisely because
    real generation can take "dozens of minutes"; synchronously waiting per
    model would make every run take that long for every model, defeating
    the point.

    Every check (CHECK_INTERVAL_S, 12s) does a FRESH page load of /history (ensure_history_list_
    view() calls page.goto(), which re-fetches the history data from the
    site's API — not a cached render). This periodic fresh reload is
    deliberate and load-bearing: confirmed live that a generation's thumbnail
    can get stuck showing the "Generating" animation even after it's actually
    finished, and only a page refresh flips it to the real completed state.
    So a job momentarily read as in-progress (yellow) simply gets re-read on
    the next fresh load; combined with the two-consecutive-observation rule,
    it settles to its true final status within a couple of cycles rather than
    being stranded at success_pending by a stale animation.
    """
    # Lowered from 40s: the user needs the watcher seeing in-progress/success
    # much faster. Each check is a per-model targeted search (small filtered
    # row set — not a full-list scrape), so a much shorter interval is cheap.
    # This also shortens the two-consecutive-observation confirmation latency
    # from up to 80s down to as little as ~24s. The "never appeared → failed"
    # gate is UNCHANGED (still requires age > 180s, see MISS_STREAK_REQUIRED
    # below) — this only speeds up seeing real progress/success, not how fast
    # a genuine non-start gets called a failure.
    CHECK_INTERVAL_S = 12
    # A single /history check is normally a few seconds; if one ever blows past
    # this, the watcher page is wedged (a navigation that never resolves) and we
    # must not let it freeze the whole confirmation system. Bound every check.
    CHECK_TIMEOUT_S = 90
    # THE RELAUNCH WAS THE ONE UNBOUNDED AWAIT IN THIS LOOP, which bounds everything else.
    #
    # _launch_hidden_history_watcher opens by reading storage_state from the MAIN browser — and
    # a wedged browser stack is precisely what makes us relaunch in the first place. So the
    # recovery path could hang forever, taking every remaining confirmation with it while the
    # drain phase spent its full 40-minute deadline waiting on a watcher that would never tick
    # again. 120s clears a real worst case (storage_state + launch + ensure_history_list_view's
    # own 20+20+8+8s budgets) without being generous enough to matter, and it only ever fires on
    # a path that is already broken. The existing handlers catch asyncio.TimeoutError, so the
    # log lines and the every-tick retry are unchanged.
    RELAUNCH_TIMEOUT_S = 120

    async def _rebuild_the_watcher(why):
        """Rebuild the hidden browser and SAY WHAT HAPPENED, whatever happens.

        An asyncio timeout carries no message, so both relaunch sites logged `error: ""` — four
        failures in a row that said nothing about where the time went. A budget that expires is
        now reported as a budget that expired, with the number in it.
        """
        try:
            page = await asyncio.wait_for(relaunch(), timeout=RELAUNCH_TIMEOUT_S)
            _write_watcher_debug("relaunch_ok", {"why": why})
            return page, True
        except asyncio.TimeoutError:
            said = "ran out of its %ds budget" % RELAUNCH_TIMEOUT_S
        except Exception as e:
            said = "%s: %s" % (type(e).__name__, e) if str(e) else type(e).__name__
        print(f"  [Watcher] rebuild after {why} failed — {said}")
        _write_watcher_debug("relaunch_failed", {"why": why, "error": said})
        return None, False
    # SELF-HEAL: the watcher is the SOLE source of "did it finish". If its hidden
    # page/browser crashes or a check keeps failing, the old loop would spin
    # uselessly forever — every check erroring on a dead page — and no model
    # would ever get confirmed (stuck at 'pending'/'running' indefinitely). Now
    # we detect that and rebuild the watcher via `relaunch` (supplied by main()).
    consecutive_failures = 0
    while not stop_event.is_set():
        # If the page died (crash / closed), rebuild before checking.
        page_dead = watcher_page is None
        try:
            page_dead = page_dead or watcher_page.is_closed()
        except Exception:
            page_dead = True
        if page_dead and relaunch is not None:
            print("  [Watcher] hidden page is gone — relaunching the watcher browser")
            _write_watcher_debug("relaunch", {"reason": "page_dead"})
            _fresh, _got = await _rebuild_the_watcher("a dead page")
            if _got:
                watcher_page = _fresh
                consecutive_failures = 0

        try:
            # LIVENESS AND WORKLOAD ARE TWO DIFFERENT QUESTIONS, asked separately. Folding
            # them into one condition would report a perfectly healthy watcher with nothing
            # to confirm as a dead page, which is the opposite of the lie being fixed.
            try:
                page_alive = watcher_page is not None and not watcher_page.is_closed()
            except Exception:
                page_alive = False
            if page_alive:
                if load_pending_confirmations():
                    # _check_pending_confirmations_once() begins with a fresh
                    # ensure_history_list_view() navigation, so each pass already
                    # reloads /history — no separate reload() needed (a prior
                    # version did both, double-loading every cycle for nothing).
                    # Bounded by CHECK_TIMEOUT_S so a wedged navigation can't freeze
                    # the loop (and thus the whole run's confirmations).
                    await asyncio.wait_for(
                        _check_pending_confirmations_once(watcher_page, dashboard, hints),
                        timeout=CHECK_TIMEOUT_S)
                # INSIDE the liveness guard, both of them. They used to sit outside it, so a
                # permanently dead page reset the failure streak and wrote a healthy
                # "heartbeat" every twelve seconds — the diagnostics claiming everything was
                # fine while nothing was being confirmed at all. The edit round's own docstring
                # already blames exactly that reading for a round that was lost.
                consecutive_failures = 0
                _write_watcher_debug("heartbeat", {"pending": len(load_pending_confirmations())})
            else:
                # NO PAGE IS NO LONGER NO CONFIRMATIONS. The site's queue answers an ordinary
                # HTTP request signed with the session on disk, so the authoritative half of
                # every pass still runs while the browser is being rebuilt — which is exactly
                # the window in which three finished generations sat unconfirmed for a quarter
                # of an hour with nothing able to ask about them.
                #
                # Bounded like the page version: a slow network must not stall the loop that
                # is also trying to relaunch the browser.
                if load_pending_confirmations():
                    try:
                        await asyncio.wait_for(
                            _check_pending_confirmations_once(None, dashboard, hints),
                            timeout=CHECK_TIMEOUT_S)
                    except asyncio.TimeoutError:
                        print("  [Watcher] the no-browser confirmation pass timed out")
                # Not a heartbeat — and deliberately NOT counted as a failure either. The
                # page_dead branch above already retries every tick; incrementing here would
                # additionally trip the forced rebuild below, firing two relaunches per dead
                # page and doubling browser churn at the worst possible moment.
                _write_watcher_debug("no_page",
                                     {"pending": len(load_pending_confirmations())})
        except asyncio.TimeoutError:
            consecutive_failures += 1
            print(f"  [Watcher] check exceeded {CHECK_TIMEOUT_S}s — page likely wedged (streak {consecutive_failures})")
            _write_watcher_debug("check_timeout", {"streak": consecutive_failures})
        except Exception as e:
            consecutive_failures += 1
            print(f"  [Watcher] check failed: {e}")
            _write_watcher_debug("loop_exception", {"error": str(e), "streak": consecutive_failures})

        # Repeated failures on a page that still reports "open" (wedged, not
        # closed) — force a rebuild so we recover instead of spinning forever.
        if consecutive_failures >= 3 and relaunch is not None:
            print("  [Watcher] 3 consecutive check failures — forcing a watcher rebuild")
            _write_watcher_debug("force_rebuild", {"streak": consecutive_failures})
            _fresh, _got = await _rebuild_the_watcher("3 failed checks")
            if _got:
                watcher_page = _fresh
            consecutive_failures = 0

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=CHECK_INTERVAL_S)
        except asyncio.TimeoutError:
            pass
