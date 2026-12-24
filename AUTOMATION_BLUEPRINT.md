# OTOY Automation — Field & Generation Logic Blueprint

**Purpose of this file:** the "why and how" map of how the automation understands
model forms, fills fields, submits generations, and confirms results. Read this
before changing discovery, form-filling, media selection, or the confirmation
watcher — most of the design here is the scar tissue of specific, confirmed
failures, and the non-obvious choices are non-obvious *on purpose*. Update it
when the architecture changes.

Primary files: `otoy_automation.py` (the run loop and the two phase entry points) plus the
33 `oa_*.py` modules it orchestrates — the engine was one 19,974-line file until 2026-08-07
and is now 5,632 lines of orchestration over modules named for the job they do (2,739 of those are code — just about half the file is the reasoning behind it). The most recent
cut, on 2026-08-13, lifted the whole edit-verification round into `oa_edit_round.py` (§9). Two of them
matter to everything else: `oa_current_model.py` holds `RUN` and `oa_phase.py` holds `PHASE`,
single objects imported by name across every module. They work ONLY because they are never
reassigned — `RUN = ...` anywhere would give each module its own copy and silently restore
the per-model-global bug this replaced. `tests/test_binding_cohesion.py` enforces that, and
also enforces that no module references a helper that stayed behind in another file.

Also: `auto_trainer.py`
+ `discover_models.py` (discovery scan), `server.py` (endpoints), `frontend/src`
(dashboard). Data: `models_discovered.json` (the catalog + per-model field
intelligence), `model_hints.json` (learned per-model timeouts/failures),
`learned_constraints.json` (per-field numeric limits learned from errors, §8),
`pending_confirmations.json` / `delayed_failures.json` (in-flight watcher state).

---

## 1. The core loop (per model)

1. Navigate to the model's category page (`url_path`, e.g. `/text-to-image`).
2. Force **list view** + close the nav drawer (`ensure_table_view_and_close_nav`).
   Gallery view lacks the row/error DOM the confirmation logic needs.
3. Select the model in the picker (`select_model_on_page`) — by `platform_name`
   when present (see §6 gotcha on bracket suffixes).
4. Fill the form: main prompt + every other field (`run_profile` → a per-model
   profile handler or `profile_generic` → `_randomize_remaining_elements`).
5. **Failsafe before submit** (`_ensure_prompt_and_required_filled`): guarantee
   the main prompt AND every "Required" text field is non-empty, verified by
   read-back. This exists because an empty required field silently greys out
   Create / makes submit a no-op with no error (confirmed live: Boogu Image
   succeeded one run, silently no-submitted the next).
6. Click Create + a short local check for immediate rejections
   (`_confirm_generation_started`): a NEW "Generating" badge must appear, OR we
   defer to the watcher. Only a credits dialog / explicit error toast is a hard
   local failure. Registration for confirmation happens the INSTANT Create is
   accepted (before the local poll) — see §5 gotcha.
7. Move straight to the next model. THERE IS NO PACING SLEEP, and this step used to claim
   one — `_pace_after_submit`, a function that exists in no file in this repository. What
   actually holds the run back is the site's own concurrency cap: the loop submits while the
   account is under `concurrentJobLimit` and waits only when it is not
   (`MAX_CONCURRENT_SUBMISSIONS`, and the note at otoy_automation.py's throttle comment says it
   in one line: "No fixed throttle between models (speed-first)"). A blind sleep between models
   was removed precisely because it ate the generation-timeout budget.
8. A hidden headless watcher confirms the real outcome via Usage History (§5).

---

## 2. Discovery — what the scan captures and WHY

Discovery (`auto_trainer.py` `DEEP_SCAN_JS`, shared by `discover_models.py`) opens
each model page, selects the model, and records into `models_discovered.json`:

| Field | What / why |
|---|---|
| `settings` | Button-groups, sliders, toggles, selects, comboboxes, number inputs — the controls the randomizer varies. Each has `label`, `options`, `detected_as` (semantic guess: aspect_ratio/count/duration/voice/…), min/max/step/default. |
| `text_fields` | EVERY textarea/text input, each flagged `is_main_prompt` and `required`, with `detected_as` = `prompt` \| `required_text` \| `text`. **Added because the original scan only recorded a boolean `has_prompt`** and was blind to *secondary* required text fields like ElevenLabs' DialogueBlock "TEXT (Required)" — which silently broke those models. |
| `required_fields` | Every element literally marked "Required" on the page, mapped to its control type (textarea/file/combobox/input). Exhaustive so nothing required slips through. |
| `required_text_field_count` | Count of secondary (non-prompt) required text fields — quick flag for models with hidden text requirements. |
| `help_tooltips` | The ⓘ help text for EVERY field, tied to its label. Captured by clicking each `button[aria-label="Show help"]` (a Radix **click-to-open dialog**, NOT a hover tooltip) and reading the `[role="dialog"]` content. This is the richest "how to use this field" source — 9,374 entries across the catalog, 482 of which encode explicit constraints, spread over 219 models (e.g. "Number of Frames — must be between 9 and 93", "duration (3-15s)", "Prompt Influence (0-1)"). Feeds the constraint-learning layer (§8). |
| `unrecognized_controls` | Any visible interactive control the scan did NOT categorize. Makes discovery **self-auditing** — a new blind spot can't hide catalog-wide. Currently 0 across all 1,147 models. |
| `has_prompt` / `has_image_input` / `has_video_input` / `has_audio_input` | Capability flags used to route media selection. |
| `platform_name` | The model's real site name when our catalog stores a disambiguation suffix (see §6). |

**Both discovery buttons run this same scan.** "Update New Models"
(`/api/run-discovery`) = quick reconcile (add new site models + detect stale);
"Update All Models" (`/api/run-discovery-full`, `--full`) = wipe + full re-scan.
Reconciliation is in `discover_models.py`: it collects the site's current model
list per category, adds new ones, and **detects** (does not auto-delete) models
no longer on the site → HIDDEN on that environment and reported in the dashboard's
discovery-result popup (§7). Safety: hide candidates only from NON-cancelled runs, and only within
categories that actually collected (so a failed page load never purges anything).

---

## 3. Media / asset system

Two asset roots, both at project root:

### `media_upload/` — the local file pool (the "25%" path)
- `images/`, `videos/`, `audio/` — general local files.
- `videos_speech/` — clips with **audible speech**. Separate because lipsync/
  dub/translate/talking models fail with "couldn't detect speech" against random
  silent b-roll. Routed by `_model_needs_speech_video()` / `_SPEECH_MODEL_RE`
  (`lipsync|translate|dub|talk|caption|hummingbird`). Deliberately NOT "avatar"
  (avatars need a FACE still, a different failure mode).
- `audio_speech/` — clean single-voice **speech** clips (15–20s; bounds ≥10s
  Minimax min, ≤30s Kling max; WAV/MP3). The audio analogue of `videos_speech/`:
  voice-clone / reference-audio TTS models (Minimax Voice Clone, Index TTS v2,
  Zonos, F5 TTS, Dia, …) need real speech, not a random clip. **Data-driven**
  routing: `_model_needs_speech_audio()` tests set membership in
  `_SPEECH_AUDIO_MODELS`, built once from `models_discovered.json` field intel
  (`_VOICE_HELP_RE` matches voice-clone/reference-audio help text, excludes pure
  music via `_MUSIC_HELP_RE`) — 15 models.
- `images_face/` — clear single-face portraits. Avatar / talking-head / character
  models (HeyGen Avatar 4, Sora Characters, Kling Image o3, Firered, …) fail with
  "couldn't detect a face" on a random image. **Data-driven** routing:
  `_model_needs_face_image()` tests `_FACE_MODELS` (has_image_input + `_FACE_HELP_RE`
  on help text) **or the model's own name** (avatar / talking-head / lip-sync, the same
  words the audio routing has used since 10 July) — 58 models (re-derived 2026-10-02; §9
  says why the count moved). The name half was added
  2026-08-20: two Kling AI Avatar models were rejected three times each with "We couldn't
  find a clear subject in your image" because neither had help text captured saying it
  wants a face, so both were handed scenery from the general pool. The intent was already
  written down one comment away — the speech-video rule excludes "avatar" precisely
  *because* an avatar's image input needs a face — and the image side had never been told.
  Asking one rule for both halves of a model moved 34 to 59.

### The 25% / 75% media-source rule (established, do NOT override)
When a model needs a media INPUT, pick a **local** `media_upload/` file **25%**
of the time; otherwise **75%** use the platform's own "Browse Uploaded Files" →
"Uploaded Files" / "Generated Media" picker.

**For IMAGES the rule lives in exactly one place: `fill_image_slot_with_the_split`
(`oa_upload.py`), and `tests/test_the_25_75_split_is_alive.py` holds it there.** The history is
the warning: the odds sat inside `upload_image_from_platform`, which a handful of hand-written
profiles call — but the DEFAULT per-model slot filler (`_fill_slots_by_accept`), the path most
models take, picked a local file directly with no roll, so a seventeen-model run's images were
100% `media_upload/images` while this very section described a working split. The owner caught
it from the queue thumbnails (2026-08-22). The default filler now walks through the door.

**HOW A PLATFORM PICK LANDS (2026-08-22 rework, verified live).** On a platform roll the door
first sources a file through the site's own APIs — `/api/account/files` (24k+ uploads) or
`/api/account/generations` (15k+ finished generations), uniformly random over the REAL total
via `meta.total_record_count`, Generated Media favoured 7:3 (`_PLATFORM_SOURCE_WEIGHTS`; the
owner asked for generated variety) — and delivers it through the slot's own **Use-URL toggle**
(`_fill_slot_from_platform_via_url`). This exists because the picker dialog was measured
failing two ways at once: its lazy grid mounts only the newest ~20 items (so "random" picks
were always the latest uploads, defeating a 24,164-file library), and in the run's browser the
grid sometimes reads empty outright. The dialog remains the FALLBACK (aimed per-slot at the
Browse button inside the slot's own widget — `_browse_button_for_slot` — so multi-image forms
roll too; with a tab-bounce remount and a cold-open tiles wait), and the local pool is the
fallback of last resort ("local should be a fall back" — owner). Both roll outcomes print, and
a gated roll prints WHY — a silent local is indistinguishable from a broken split, which is how
this died the first time.
Video and audio keep their odds inside `select_video_from_platform` /
`select_audio_from_platform`; the schema safety net rolls before its local paths for all three
types. Recent-pick tracking
(`_AVOID_LAST`, `_recent_local`/`_recent_platform`) reduces repetition.

**Curated-pool override (the exception to 25/75):** when a model *needs* a
specific kind of asset that a random pick can't guarantee — a face, single-voice
speech, or speech in a video — the odds flip to **100% from the curated local
pool** (`images_face` / `audio_speech` / `videos_speech`), with a fallback chain:
curated pool → general local pool → platform picker. Rationale: for these models
a random platform/general pick usually FAILS the model's own content check, so
the local curated file is the *reliable* path, not the variety path. General
models are unaffected — they keep the 25/75 split. The routing key is
`RUN.model_name` (upload helpers don't receive the model name as an arg), set by
`run_model` via `RUN.begin_model(...)` before each profile runs.

> This used to be a module global, `_current_model_name`, and replacing it is what
> made splitting the engine possible at all. Thirty-one functions read it, spread
> across the whole file, so every one of them was pinned to the file that defined
> it — Python's `global` binds per module, so a moved reader would have got its own
> copy and gone quietly stale in one of the two run phases. `RUN` is one object,
> imported by name, never reassigned. Do not reassign it.

### `reference_images/` — multi-view sets for 3D
- One folder per object (`dragon`, `chess_king`, `coffee_mug`, …), each with 8
  named angles: `front/back/left/right/top/bottom/front_left/front_right`
  (.jpg or .png). See `reference_images/SETUP.md`.
- Used by 3D multi-view profiles (`profile_hunyuan3d_multiview`): they discover
  the page's slots two ways —
  1. **Labeled Browse-button / file-input slots** ("FRONT VIEW", "BACK IMAGE
     FILE", …): each slot is matched to the right angle image by keyword
     (`_SLOT_TO_IMAGE` exact → `_match_slot_to_image` fuzzy), unmatched/generic
     slots filled from `_MULTIVIEW_PRIORITY` order (front first). One object set
     per run so all slots depict the same object.
  2. **Single multi-file dropzone** (one `input[type=file][multiple]`, labeled
     "Image Files" plural — Meshy v6 Multi Image, Tripo3d Multi-view, ReconViaGen):
     a **fast path** batch-uploads up to 4 distinct angles (front/back/left/right)
     in one `set_input_files([...])` call, so these get genuine multi-view coverage
     instead of a lone front shot. Added because the single-image `hyper3d_rodin`
     profile only knew the label "INPUT IMAGE FILE", never matched "Image Files",
     and fell through to the random platform picker.
- **Which models route here** is set in `_MODEL_NAME_PROFILE_OVERRIDE` →
  `hunyuan3d_multiview`. Membership was chosen from `models_discovered.json` field
  intel, NOT model-name guessing: only genuine multi-image 3D models qualify.
  The Wan "Reference" models (I2V/V2V — single reference image, handled by
  `generic`/`wan_v2v`) and Vecglypher (T2I / single-image SVG) were explicitly
  NOT routed here despite matching a name pattern, because they have no
  multi-view image slots.

---

## 4. Field-filling logic

- **Main prompt**: `fill_prompt` → `rand_prompt()` from the sample prompt pool.
- **Other controls**: randomized generically (`_randomize_remaining_elements`)
  or by a per-model profile handler for models with quirky forms.
- **Secondary text fields are label-classified, not filled with one prompt.**
  Every textarea beyond index 0 (index 0 is the main prompt, left to
  `fill_prompt`) is classified by its own **context text** (placeholder +
  aria-label + nearest heading/label) and filled from the matching bank, inside
  the `_randomize_remaining_elements` JS sweep — which is the LAST writer to
  secondary textareas, so this is where the content actually takes effect:
  - `size|resolution|dimension|width|height` → a literal `1024x1024`.
  - `negative` → `NEGATIVE_PROMPTS`.
  - `lyric|verse|chorus|song` → `_LYRICS_PHRASES` (song lyrics).
  - `tag|keyword|booru|danbooru` → `_TAGS_PHRASES` (comma tags).
  - `instruction|command|edit|describe the change|modif…` → `_INSTRUCTION_PHRASES`
    (imperative edit instruction).
  - `label|class|categor|objects to|segment|detect` → `_LABELS_PHRASES`
    (object class lists).
  - everything else (dialogue, scene text, context) → speech/singable phrases —
    the previous universal default, which stays safe for those.
  Why this shape: a lyrics box filled with a scene description, or a tag box
  filled with a full sentence, either produces nonsense or (for strict
  validators) is rejected. Classifying by the field's own self-description is the
  robust, DOM-driven way to get the RIGHT kind of content without hardcoding per
  model. `_ensure_prompt_and_required_filled` only fills fields still empty at
  submit time, so it never clobbers a classified value.
  **But it is not the last writer, and this paragraph used to imply it was.**
  `_apply_smart_text_values` runs nine lines AFTER it and is the authoritative
  secondary-text pass — it recalculates every non-prompt box from learned values,
  tooltips and labels, and overrides whatever the blind fillers typed. That ordering
  is why it carries its own guard against blanking a box that already holds a real
  asset: without it the pass cleared working LoRA links and a curated mesh, and the
  site correctly refused to submit. Verified from the call sites, not from memory:
  `_ensure_prompt_and_required_filled` at otoy_automation.py:1768,
  `_apply_smart_text_values` at :1777.

---

## 5. Generation confirmation — the hidden watcher

`run_model`/`run_edit_test` only SUBMIT; the real success/failure verdict comes
from a **hidden headless browser** (`_launch_hidden_history_watcher`) that
watches Usage History. Why headless+separate: Chromium allows only one process
per profile dir, so we export the main browser's `storage_state` (login) into a
fresh headless context — no window, no profile-lock conflict.

`watch_pending_confirmations` loop (every 12s — `oa_watcher.CHECK_INTERVAL_S`) →
`_check_pending_confirmations_once`:
- Navigates fresh to `/history` each cycle (a stuck "Generating" thumbnail only
  clears on refresh — confirmed live).
- Matches each pending item by **name + category + timestamp** (never name
  alone — variants share one site-side name; only Category distinguishes them;
  timestamp rejects stale same-name rows).
- Status comes from the row's **thumbnail dot color**: `bg-green-500` success,
  `bg-red-500` failed, `bg-yellow-500` in-progress — cross-checked against
  corroborating signals (error text, placeholder image, cost).
- **Two-consecutive-observation rule**: no success/failure is committed until
  the same terminal status is seen twice (~24s apart, two 12s cycles). Kills transient misreads.
  The interval was 40s until it was measured: the confirmation latency it forced was up to 80s,
  and 12s brings that down to about 24s.
- "Never appeared" → failed only after MULTIPLE consecutive misses + a >3-min
  age (one hiccup can't strand a model that's actually fine).

Uses the site's **search box** to filter Usage History to one model at a time —
the row list is virtualized/lazy-loaded, so scraping the whole list is unreliable
(rows un-mount as they scroll out); a filtered result set is small enough to
always render fully.

---

## 5b. The edit-verification round — the second pass

`oa_edit_round.py`, and it is a whole phase rather than a step: its own queue, its own browser, its
own retry drain, its own finish and its own Slack report. Nothing outside its own module docstring
described it until now, which is why it is here — this document claimed to map the pipeline end to
end and stopped at confirmation.

**What it is for.** A model that submitted successfully is not proof its Edit form works, and the
Edit form is a different set of fields with different rules. So every model the watcher CONFIRMED
is run a second time through that form. It doubles a run's credits, which is why it is a switch
rather than the default.

**How it runs.** `main_edit_test` claims the run flag, launches its own browser, walks the
confirmed successes, and hands each to `run_edit_test` — which opens the model's Edit form
(`_open_edit_form_for`), fills it, presses Create through the same `click_create` the main run
uses, and registers the submission for confirmation. The same hidden watcher proves the outcome;
this phase never declares a success itself.

**How it finishes.** `_wait_for_the_edit_generations` drains what is still pending on a 40-minute
deadline, `_drain_delayed_edit_failures` retries anything the watcher found broken after the model's
own turn had passed, and `_finish_the_edit_round` posts one report and sets the completion phase the
popup listens for.

**The one thing to know before changing it.** It reaches back into the engine as `_oa.thing` —
resolved out of `sys.modules` at call time, never imported. Importing the engine by name is a
circular import that survives every test and kills the app the moment it is launched as a program,
because run that way the engine's module is `__main__`. `tests/test_engine_starts_as_a_program.py`
exists because of that.

---

## 5c. Scheduled runs

`run_scheduled.py`, launched by Windows Task Scheduler rather than by the app. It is a separate
program, so it starts the engine the same way the server does and is covered by the same
launch check.

A schedule is a row in `schedules.json` with an environment, a queue and a time. The runner claims
the same run flag the manual path uses — one run at a time, whichever started it — syncs the queue
for the chosen environment, runs it, and posts its own report. Three Windows traps are documented
in the file itself: battery and sleep policy and catch-up all need XML registration, a one-off
needs a TimeTrigger rather than a schedule, and the child process needs a new hidden console or it
flashes a window at whoever is logged in.

---

## 5e. Retries and timing — four mechanisms, three ledgers, two threes

This is the hardest part of the codebase to reason about, and until 2026-09-11 it was written
down nowhere. Every constant below is quoted with the value the module holds; the docs gate
re-derives each one from the code.

- **`SUBMIT_ATTEMPTS = 3`** (`otoy_automation.py`), and only attempt 1 is inline. Attempts 2 and 3
  are deferred to the end-of-run drains. It was argued down to 2 once and put back by explicit
  owner instruction: the inline version produced "82 started, 82 confirmed, 31 to go, and nothing
  running".
- **`MAX_MODEL_ATTEMPTS = 3`** (`oa_learning.py`) is a different constant with the same value — how
  many confirmed failures a model may collect before the watcher stops re-queueing it. Do not
  unify them.
- **Three attempt ledgers**, not interchangeable: `_attempts_spent` (the deferred timeout queue,
  local to the run loop), `_model_fail_counts` (`oa_learning`, shared with the watcher), and
  `_model_transient_counts` (`oa_watcher`) — plus `hints[name]['consecutive_failures']`, which is
  the learned record across runs.
- **`TERMINAL_STREAK_REQUIRED = 2`** (`oa_watcher.py`): no terminal verdict from a single
  observation. The one exception is a success that also shows a billed cost. Absence never gets
  that shortcut.
- **`MAX_TRANSIENT_REQUEUES = 6`** (`oa_watcher.py`): a transient site error does not consume one
  of the three real attempts, but it is bounded — "does not count" was once "not counted at all",
  and a bad night looped one model until the credits ran out.
- **`_A_JOB_THIS_LATE_IS_NOT_OURS_MS = 180 * 1000`** (`oa_watcher.py`) and the −60 s skew floor both
  stay: removing either restores "closest in time with no ceiling eventually matches anything" —
  the Tada 1B false success, confirmed against a generation the owner made by hand 19 minutes
  later.
- `_the_site_says_it_failed` and `_the_site_made_something` return `None` / `cannot_tell` for "the
  site would not answer". That is not a failure and is never converted into one.
- **The end-of-run order is load-bearing:** settle the books before the summary (otherwise
  tried-and-parked models are announced as never tried); release the draining flag before
  `set_phase('complete')`; `set_phase('complete')` only after the browser closes (the popup fires
  on that phase); the Slack flag set before dispatch so a mid-send failure cannot post twice.

---

## 5d. Where things live, and why the graph runs one way

The 33 modules form a DAG — `tests/test_structural_budget.py` proves it, and since 2026-09-10 the
same proof spans every module in the project root (the server, the scripts and the tools
included), with every import that stays inside a function registered by name with its reason —
and two moves on
2026-08-13 are what made that true. Both are worth knowing before looking for something where it
used to be.

**Prerequisite handling is split by what it touches.** Reading a rejection that names a switch,
and remembering what it said, are pure knowledge and live in `oa_model_knowledge.py` beside the
learned-constraints store they read and write: `parse_prerequisite_from_error`,
`remember_prerequisite`, `_learned_prerequisites`, and the two name helpers. FLIPPING the switch
needs a live page, so `heal_prerequisite_from_error` and `_prerequisites_for` stayed in
`oa_form_prefill.py`. Before the split, `oa_learning` reached up to `oa_form_prefill` with an
import buried 500 lines into a function.

**The hosted-URL pools live in the pools module.** `_IMAGE_URL_POOL`, `_LORA_URL_POOL` and
`_MESH_URL_POOL` are in `oa_media_pools.py`; `oa_upload` and `oa_randomize` import them back.
They were in those two modules, so `_our_hosted_assets()` — which has to know every URL we might
legitimately put in a text field — reached upward for them behind two bare excepts that would
have swallowed a real breakage as quietly as they swallowed the cycle.

**The rule that follows from both.** An import written inside a function, between two modules
here, is nearly always a note that something is in the wrong module. If one is genuinely needed
for load order, add it to `DEFERRED_ALLOWED` with the reason — there is exactly one entry, and it
is `oa_edit_round` reaching the engine through `sys.modules` (§5b).

**The seven that were in no document at all.** §5d explains the shape of the graph; these are
the modules that had no entry anywhere, which is different from being unimportant — two of them
hold the two permanent records this project is judged on. Each line is the module's own opening
sentence, so it cannot drift out of step with the code without the code changing too.

| Module | Lines | What it is |
|---|---|---|
| `deploy_local.py` | 139 | Copy this folder's code into the installed app — the half that was missing |
| `login_overlay.py` | 188 | The "please sign in" overlay drawn into the automation browser |
| `oa_cancel.py` | 87 | Cancel: the flag on disk, and the exception that gets out of the way of everything |
| `oa_dashboard.py` | 1794 | The run log, and everything the dashboard reads out of it |
| `oa_ledger.py` | 87 | The submission ledger: one permanent line per press of Create, and per job it produced |
| `oa_text_banks.py` | 636 | The text the automation types into a form: styles, prompts and phrase banks |
| `oa_timing.py` | 274 | A stopwatch on every stage of a model, so where the time goes is recorded rather than guessed |

Two of those deserve a sentence more than a table row gives them. **`oa_ledger.py` is the only
record that survives an uninstall** — console logs rotate and get overwritten, so when the
question is "did we charge for that twice", it is the ledger that answers, and section 4 of
`WHEN_A_MODEL_FAILS.md` is written on top of it. **`oa_dashboard.py` is the run log**, which is
both what the interface renders and what the Slack report is built from; at 1,794 lines it is the
second-largest module here and it appeared in no document.

**`model_schemas.json` was also undocumented.** It is the site's own `inputSchema` for every
model, saved during a scan, and it is what lets the filler populate enum dropdowns and button
groups without guessing from labels. It is written only when the schema actually changed, so a
scan that finds nothing new leaves the file's timestamp alone — do not read an old timestamp as a
stale file.

---

## 6. Hard-won gotchas (the landmines)

- **React swallows synthetic `.click()`** on controlled buttons. Always use real
  pointer events: `page.mouse.click(x,y)` or `locator.click()`. Applies to
  Create, model selection, view toggles, help popovers.
- **…but NEVER `locator.click()` on a button that detaches itself — use
  `page.mouse.click(x,y)`.** Playwright re-runs its *entire* click action if the
  element goes away mid-action, and for Create "it submitted, so it detached" is
  indistinguishable from "it never clicked". The retry is a second real press
  ~1.5s later — a second generation and a second charge. Proven from the site's
  own queue, where job ids embed their queuedAt epoch-ms: XAI - Grok Imagine had
  three pairs ~1.5s apart (`job_1785706528372`/`…529996`,
  `job_1785637676217`/`…674655`, `job_1785633154940`/`…153444`) from single
  requested runs. `click_create` now fires one `page.mouse.click()` at coordinates
  from its own JS probe, which already does scroll-into-view, enabled, and
  `elementFromPoint` obstruction checks — everything `locator.click()`'s
  actionability was there for, minus the retry.
- **`click_create` is the ONLY thing that presses Create**, and both a normal run
  and the edit round reach it through `_confirm_generation_started`. That is what
  makes a submit fix apply to every model in both phases at once — and what makes
  adding a second submit path a whole-catalog regression.
  `tests/test_no_double_submit.py` asserts both facts structurally.
- **Multi-output models file several generation records under ONE `queue_id`**
  (Grok Imagine image returns 3–4 images per prompt). Only a *second queue_id*
  means a double submit. Reading the generations history without grouping by
  queue_id makes normal behaviour look like a bug.
- **The submission ledger** (`submissions.jsonl`, beside the run logs in
  `%LOCALAPPDATA%\OTOY Automation\logs`, survives reinstall) records every Create
  press *before* it happens — with the pressing path named (`first_press`,
  `after_filling_file_slots`, `after_schema_defaults`, `after_self_heal`,
  `resubmit_guard`) — every queue job the site returns, and a `DOUBLE_SUBMIT` line
  with both job ids and the measured gap whenever the site shows two jobs inside a
  ±40s window. It exists because the double-charge above could only be diagnosed
  by querying the generations API and decoding epoch-ms out of job ids, days after
  the credits were gone. Logged before the click on purpose: a press that submits
  and *then* raises is exactly the case an after-the-fact log misses.
- **Catalog name vs site name (bracket suffixes):** our catalog disambiguates
  same-named variants across categories with suffixes like ` [I2V]` / ` [T2A]`
  that the site's dropdown does NOT have. Select by the name BEFORE the first
  bracket (or by `platform_name`). Searching the full suffixed name filters the
  real model out of the list → "could not select" (was 172 of 268 failures).
- **`save_discovered` must retry on `PermissionError`:** on Windows, `os.replace`
  fails if another process holds a read handle (the dashboard polls
  `models_discovered.json` every 2s). Without retry, the whole scan crashed on
  its final save. Retries ~10×/0.5s, then falls back to in-place write.
- **Timeout cancellation stranding models:** `run_model` is wrapped in
  `asyncio.wait_for`; a timeout raises `CancelledError`, which is NOT an
  `Exception` subclass, so `except Exception` never runs and the model was left
  at 'running' forever, unregistered. Fixed by registering for confirmation the
  instant Create is accepted, and by pacing OUTSIDE the timeout wrapper.
- **Watcher/​run_model file race:** both do read-modify-write on
  `pending_confirmations.json`; the watcher holds a stale snapshot across its
  awaits and its final save clobbered entries added meanwhile (silently dropping
  a model → stuck 'running'). Fixed by merge-on-save: re-read the file, remove
  only keys THIS pass resolved, preserve everything else.
- **Timestamp parsing:** Usage History's "Time Started" cell concatenates date
  and time with no reliable separator ("7/3/20261:54:23 AM"). Parse the date
  first, then the time from the substring AFTER it (a greedy hour match otherwise
  steals a digit from the year → "61" as the hour), and rejoin with an explicit
  space for `%I:%M:%S %p`.
- **Help text needs a real interaction:** the ⓘ is a click-to-open Radix dialog
  (`aria-haspopup="dialog"`), not a hover tooltip and not an attribute. Click →
  read `[role="dialog"]` → Escape.

---

## 7. Stale-model reconciliation — discovery HIDES, it never deletes

Discovery detects models in the catalogue but no longer on the site (e.g.
"Maya - Stream" removed, "Sana" → "Sana v1.5 : ...", "Alibaba - Happy Horse"
→ "…v1.1"). It **hides** them on that environment and leaves them in the master
catalogue, so nothing is ever lost and a model that comes back is simply shown
again. The keys in `discovery_result.json` are `newly_hidden` and `newly_shown`.

`DiscoveryResultModal` (rendered at App level so it shows on either tab) reports
what changed and has one button: **Got it!**

> **This section used to describe something else, and the something else does not
> exist.** It said discovery wrote `stale_candidates` and that the modal offered
> **Keep them / Remove N**, with Remove calling `/api/delete-models`. There are no
> such buttons, the modal never calls that route, and the string `stale_candidates`
> appears in no file in the repo. `DiscoveryResultModal.tsx` carries the line
> `// No more confirm-before-delete here — discovery never deletes anything.`
>
> The behaviour was deliberately removed and this document kept describing it, which
> is worse than saying nothing: a reader plans around a safety prompt that will never
> appear. Deleting is a separate, explicit action the operator takes in the catalogue.

---

## 8. Constraint-learning layer (IMPLEMENTED)

Goal: never submit a numeric field with a value the server will reject, and
never fail the same way twice. Two halves share one parser
(`_parse_constraints_from_text`).

**Shared parser** — `_parse_constraints_from_text(text)` → `{min, max}` (either
may be `None`), or `None`. High-precision phrasings only: "between A and B",
parenthetical `(0-1)`, "N or less/more", "at most/no more than/maximum/up to/≤ N",
"at least/minimum/≥ N". It **deliberately skips** numbers glued to a unit
(`8MB`, `5000px`, `30s`, `100%`) via `_CONSTRAINT_UNIT_SKIP_RE`, so file-size /
pixel / duration caps don't masquerade as scalar field limits. It stays
conservative (e.g. bare `0-100` without parens is NOT matched) because a false
positive that clamps the wrong field is worse than a miss — and the DOM's own
`min`/`max` already covers most well-formed sliders. Validated on the real
tooltip corpus: 482 field limits across 219 models. (Every constraint the parser
finds in the corpus today is a min/max pair — §2's figure and this one are the
same measurement, and they are kept equal on purpose.)

**Proactive** (`_apply_constraints_before_create`, called in
`_finalize_form_before_create` — NOT in `_confirm_generation_started`, and not
immediately after the required-field failsafe as this said for a long time. The real
order in that function is: required-field failsafe → smart secondary-text pass →
main-prompt last word → **this clamp** → the text-length clamp. It matters because the
two passes in between rewrite field values, so a clamp placed before them would be
undone. Read the function rather than this list if you are changing the order): for each visible `input[type=number]` / `input[type=range]`, build its
context text (aria-label/name/placeholder + nearby short labels), match the
**most specific** (longest) known constraint label contained in it, and clamp the
current value into range (empty → a safe mid/boundary value; integer-ised unless
a bound is fractional). Known limits = tooltip-derived (`_build_constraint_sets`
parses every model's `help_tooltips` once at startup) **merged with** anything
learned from past errors. Because it only targets number/range inputs, a
constraint parsed off a text-only field (a prompt char-limit, "up to @Video15")
is inert — it never truncates a textarea.

**Reactive** (`_learn_constraint_from_error`): when Create is rejected with a
descriptive validation error (e.g. Chrono's "must be 12 or less"), parse the
`{min,max}` AND the field name (`_ERROR_FIELD_RES`: quoted `"Field"`, `field X`,
or `Label must be …`), then persist it to `learned_constraints.json` (tightest
bound wins) and fold it into the live map immediately. Two call sites:
- **Immediate rejection** (before the confirmation is registered): learn, then
  **re-clamp and re-submit ONCE**. A successful retry is the only thing that ever
  gets registered — so the model self-repairs *within the same run*.
- **Post-registration poll error**: no safe same-run retry (already registered),
  so just learn+persist; the dynamic queue re-runs the model and the proactive
  pass applies the new limit next time.

**Escalation order (user's rule), fully automated for 1–2:**
1. Field's own page data (tooltips) — proactive clamp. ✅
2. Learn from errors — reactive learn + retry + persist. ✅
3. Web research — not yet automated (manual for now).
4. Ask the user — last resort.
Everything learned is written back to `learned_constraints.json` so it's fixed
permanently, not re-solved each run.

---

## 9. Curated-pool status + remaining needs

> Counts below are COUNTED FROM DISK, not carried forward. Two reviews disagreed about
> them (20 vs 21 clips, 22 vs 23 portraits, 12 vs 13 body shots) because each copied the
> previous figure. Re-derive with `ls media_upload/<pool>` rather than editing a number.
> As of 2026-08-18, counting MEDIA files only — each pool also carries its own README.md,
> and counting that is exactly where the disagreement came from (20 vs 21, 22 vs 23,
> 12 vs 13). All 13 pools: images_face 22, audio_speech 20, videos_speech 15, images_body 12, audio 10, images 50, videos 10, images_garment 4, images_product 4, face_photos 2, frame_pairs 2, garment_photos 2, images_sketch 2.

Analogous to `videos_speech/` (which fixed the "no speech detected" failures),
the scan surfaced criteria a random pick can't guarantee. Status:

- **`media_upload/audio_speech/`** — ✅ populated (21 clips) + wired.
  `_model_needs_speech_audio()` routes **46** of the 1,207 catalogued models here at
  100% odds (see §3 curated-pool override). This said 15 for a long time and that was
  never the predicate's answer — it was the size of one hand-written set inside it,
  before the name matching was added around it. Re-derived 2026-08-17 by running the
  predicate over the live catalogue, which is the only way to get it right; the same
  run gives `_model_needs_face_image()` 59 and `_model_needs_speech_video()` 27.
- **`media_upload/images_face/`** — ✅ populated (23 portraits) + wired.
  `_model_needs_face_image()` routes 58 avatar/character models here at 100% odds
  (re-derived the same way; it read 34 until 20 August, when the rule started asking the
  model's NAME as well as its help text — 25 avatar models had been getting scenery; and 61
  until 2 October, when the repaired input flags (A35) brought in Topaz's three
  face-enhancement models and Hi3D's two, took out three video-only rows that never had an
  image slot, and "target face count" — the polygon sense a mesh model's help uses, 43 times
  across the catalogue and never beside a human face — stopped counting as a face, which
  took five 3D models out (A41)).
- **Multi-view 3D coverage** — ✅ generalized. 5 genuine multi-image models
  (Meshy v5 Multi, Meshy v6 Multi Image + Preview, Tripo3d h3.1 Multi-view,
  Tripo3d v2.5 Multiview-to-3d, ReconViaGen) added to `hunyuan3d_multiview`, plus a
  single-multi-file-dropzone batch-upload fast path (§3). The Wan "Reference"
  (video) and Vecglypher (SVG) models were checked against field intel and
  correctly left OUT — they have no multi-view image slots.
- Possible **short-video** need if general `videos/` clips exceed low duration
  caps (86 models' tooltips quote a figure in seconds, re-counted 2026-08-17 from the
  live catalogue; the older figure here was 79) — verify actual clip lengths
  before deciding. (Still open.)

(See also `models_to_review.md` for site-side bugs and stale/renamed entries.)

---

*Living document — update when discovery fields, media routing, the confirmation
watcher, or the constraint layer change.*
