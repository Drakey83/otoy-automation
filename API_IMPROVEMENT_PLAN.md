# API-Driven Improvement Plan

> **STATUS: HISTORY.** This is a record of work that was planned and has since been
> done, changed, or dropped. It is written in the imperative present, which reads as
> live; it is not. Where it states a fact about the code, check the code.
> `README.md` lists which documents are current.


**Why:** dev/betaprod/prod all expose authoritative JSON APIs. The confirmation
watcher already uses `/api/account/queue` (`_resolve_pending_via_queue_api` in
otoy_automation.py). The **submission side uses the API nowhere**, and
`/api/account/generations` is unused. This plan pushes the API upstream into the
run loop (speed + reliability), the learning layer, and discovery.

**Environment-agnostic by construction:** `BASE_URL = _env_cfg.base_url()` is the
active env, and the browser carries that env's session + credentials, so all API
calls (`page.request.get(f"{BASE_URL}/api/...")`) work on Dev/Beta-Prod/Prod with
no branching.

## Confirmed API surface (all GET unless noted)
- `/api/account/queue` → `{notStartedJobs, inProgressJobs, completedJobs, failedJobs, concurrentJobLimit(=10)}`; job = `{id, model, label, category, numberOfOutputs, timestamps{queuedAt,startedAt,finishedAt}}`
- `/api/account/generations?search=&sort_direction=desc&page=&record_limit=` → history: `id, costInUsd, createdAt, creationParams, model_info, error`
- `/api/account/models`, `/api/models` → model catalog (names, types, favorited/flags)
- `/api/account` → credits balance + licenses
- `POST /api/generate/cost-estimate` → `{credits}` pre-submit
- `POST /api/debug-log` → site's own (not useful to us)

## Decisions (2026-07-07)
- **Full pipelining now** (not deferred).
- **Concurrency: ramp gradually** — single tunable constant, start ~3, raise toward 10 once proven.
- **Include discovery** (Tier 3).

## Key existing touchpoints (otoy_automation.py)
- Watcher API path (reuse verbatim): `_fetch_account_queue`, `_match_queue_job`, `_resolve_pending_via_queue_api`, `QUEUE_API_MISS_GRACE_S`.
- Run loop: `main()` queue loop + 3-attempt inner loop + drains; `run_model()`; `_confirm_generation_started()` (~20s DOM "generating card" poll); `click_create()` (`_CONCURRENCY_CAP_JS` text-scrape + up-to-450s reactive wait); `_wait_for_watcher_started()` (`WATCHER_STARTED_WAIT_S=220`); `_drain_delayed_failures`.
- DEAD CODE to delete: `_pace_after_submit` (never called; misleading "runs in caller" comment).
- Learning: `_learn_constraint_from_error`, `_apply_constraints_before_create`, `_parse_constraints_from_text`, `learned_constraints.json`; diagnosis `diagnose_failure`, `get_page_errors`, `_capture_post_click_error`.
- Discovery (discover_models.py): `collect_all_model_names` (virtualized scroll-scrape), `verify_catalog_deep` (`_READ_ALL_MODELS_JS`); per-model settings/tooltip scan (`select_model_and_scan`) stays DOM-bound.

## Build sequence (incremental; commit + live-test each)

### Phase 1 — safe Tier-1 building blocks (low risk, help immediately + de-risk pipelining)
- 1a. `_queue_snapshot(page)` helper the submission side can call (wrap `_fetch_account_queue`).
- 1b. **Instant start-confirm**: after Create accepted+registered in `_confirm_generation_started`, short bounded queue-API poll (~10s) for the job appearing in notStarted/inProgress → confirmed started; else defer to watcher. Replaces the ~20s DOM card poll. Keep "miss ≠ failure".
- 1c. **API cap detection** in `click_create`: use `len(inProgress)+len(notStarted) vs concurrentJobLimit`; keep the DOM regex as fallback.
- 1d. **API-gated retries**: before any resubmit (run_model retry, `_drain_delayed_failures`, timeout retry), skip if the job is present in any bucket.
- 1e. **Right-size** `WATCHER_STARTED_WAIT_S` → ~100s when API reachable (fallback 220s).
- Delete dead `_pace_after_submit`.

### Phase 2 — pipelining (#2, the big rebuild)
- New tunable `MAX_CONCURRENT_SUBMISSIONS` (start 3).
- Decouple "submitted" from "confirmed-started": after Create + queue-appears (1b), advance to the next model's fill/submit WITHOUT the inline 220s wait; the background watcher confirms/updates `dashboard.results`.
- Gate the pick step on `active(inProgress+notStarted) < MAX_CONCURRENT_SUBMISSIONS` via the API.
- Serialize ALL `page` form-interactions (submits + all 3 retry paths) through one channel; confirmation happens async.
- Shrink `asyncio.wait_for(run_model, timeout=...)` to a submit-only timeout.
- Retry policy becomes background reconciliation off the watcher.
- Test 2-model → raise concurrency → larger.

### Phase 3 — Tier 2 learning/diagnosis
- Route queue/generations structured `error` into `_learn_constraint_from_error` (catches delayed failures the submit-time DOM scrape can't see).
- Learn real rejected value + limit from `creationParams` (needs param→label map).
- Authoritative failure diagnosis from the API instead of DOM error-scrapes (fallback kept).

### Phase 4 — Tier 3 discovery
- Model names/categories/flags from `/api/account/models` + `/api/models` instead of `collect_all_model_names` scroll-scrape; drive "which models are new → deep-scan" from the API list. Per-model settings/tooltips stay DOM-bound.
- `verify_catalog_deep` flags/counts via API (keep a periodic DOM cross-check).

### Tier 4 (optional, cheap) — later
- Output-count/cost checks (numberOfOutputs, costInUsd), live credits display, pre-submit cost-estimate.

## Guardrails
- API path is always PRIMARY with the existing DOM path as automatic fallback (mirror the watcher's pattern).
- Never break the "confirmed = watcher SAW it generating" semantic; pipelining confirms async, doesn't skip confirmation.
- Never raise after Create is accepted (duplicate-submission guard).
- Single browser = form-fills can't overlap; only confirmation-waits overlap.
- **Frontend additions must be theme-appropriate + sleek + animated:** use the Aero Glass `@theme` tokens (never hardcoded colors), match existing spacing/type, and use the codebase's animation vocabulary (`.sheen`, `animate-card-in`, `useCountUp`, spring/smooth ease vars). HARD RULE: never put `backdrop-filter` on hover-transformed grid cards (WebView2 compositor bug — see [[project_otoy_debug_state]]). Run build.bat after any frontend/src change.
