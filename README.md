# OTOY Automation

A Windows desktop app that automatically exercises every AI generation model on OTOY
Studio, so the team can tell each day which models are broken.

The site hosts roughly 1,100 models — text-to-image, image-to-video, video-to-video,
text-to-audio, 3D mesh, lipsync, upscalers — each with its own form and its own required
inputs. Checking them by hand is impossible. The app drives a real Chrome browser through
the site: picks a model, fills every field with something valid, uploads whatever media
that model needs, presses Create, and records whether the generation actually succeeded.
The result is a pass/fail picture of the whole catalogue, posted to Slack.

**It is a testing tool, not a content tool.** Its job is to make site-side breakage visible
to the web team, so a failure caused by the site is meant to fail loudly rather than be
worked around.

![The dashboard: every queued model as a card, with run totals across the top](docs/screenshots/dashboard-dark.png)

---

## WHAT IT LOOKS LIKE

**Dashboard.** The run queue as a grid of cards, one per model, each showing its type, its
estimated credit cost and its live status. Totals for started, confirmed, failed and remaining sit
across the top; quick groups, environments, the schedule calendar and the Slack switch sit down
the left.

| Dark | Light |
| --- | --- |
| ![Dashboard, dark theme](docs/screenshots/dashboard-dark.png) | ![Dashboard, light theme](docs/screenshots/dashboard-light.png) |

**Catalog.** Every model the scan found on the active environment, searchable and filterable by
type (T2I, I2I, T2V, I2V, V2V, I23D, T2A, A2A). Click a card to put it in the run queue.

| Dark | Light |
| --- | --- |
| ![Catalog, dark theme](docs/screenshots/catalog-dark.png) | ![Catalog, light theme](docs/screenshots/catalog-light.png) |

**Adding models, scheduling, and asking about a run.**

| Add models to the queue | Scheduled runs | Ask Claude |
| --- | --- | --- |
| ![Add-models panel with search and type filters](docs/screenshots/add-models.png) | ![Schedule calendar](docs/screenshots/schedule.png) | ![Assistant tab with suggested questions](docs/screenshots/claude-tab.png) |

---

## WHAT IT DOES

- **Scans the site into a catalogue.** Discovery opens every model page and records its controls,
  required fields, help text and input schema, so the app knows what each form needs.
- **Fills any form without per-model scripting.** Prompts, sliders, dropdowns and toggles are
  randomized within the limits the form states; secondary text boxes are filled by what their
  label says they are (lyrics, tags, a negative prompt, a size).
- **Supplies the right media.** Models that need an image, video, audio clip, mask or mesh get
  one from local pools or hosted files, measured and trimmed to the model's limits with ffmpeg.
- **Confirms the real outcome.** Pressing Create is not success. A second, hidden browser watches
  Usage History and only records a pass or fail after seeing the same result twice.
- **Retries and learns.** A model gets three attempts. When the site rejects a value and says
  why, the limit is saved and respected on the next run.
- **Optionally tests the Edit form too.** A second pass re-runs every confirmed success through
  its Edit form.
- **Works across environments.** Each environment keeps its own catalogue, costs and learned
  hints, and one sign-in is shared between the run browser and the scan browser.
- **Runs unattended.** Schedules are registered with Windows Task Scheduler and run with the app
  closed.
- **Reports to Slack.** One end-of-run report with what passed, what failed and why.
- **Estimates cost before it spends.** Each card shows the model's expected credits, and the run
  button shows the queue size.
- **Answers questions about a run.** The Claude tab reads the run log and catalogue and answers
  in plain words; it cannot change anything.
- **Ships as a desktop app.** A Tauri window around a React dashboard, with a tray icon, light
  and dark themes, and an NSIS installer that bundles Python and the browsers.

---

## HOW IT WORKS

```mermaid
flowchart LR
    UI["Dashboard<br/>React + Tauri"] <--> S["server.py<br/>local API on :8765"]
    S --> D["discover_models.py<br/>scan the site"]
    D --> C[("Catalogue<br/>JSON on disk")]
    S --> E["otoy_automation.py<br/>+ 33 oa_* modules"]
    C --> E
    E -->|"pick model, fill form,<br/>upload media, press Create"| B["Chrome<br/>via Playwright"]
    E --> W["Hidden watcher<br/>reads Usage History"]
    W -->|"pass / fail, seen twice"| L[("Run log")]
    L --> UI
    L --> K["Slack report"]
```

For each model in the queue the engine opens the model's category page, selects the model, fills
the prompt and every other field, checks that nothing required is empty, and presses Create. It
does not wait for the result: it moves to the next model as long as the account is under the
site's concurrent-job limit. The watcher confirms each generation separately, matching jobs by
name, category and timestamp. `AUTOMATION_BLUEPRINT.md` covers each stage and the reasons behind
it.

**Site addresses are placeholders here.** Every environment address in this repository is a
`*.example.com` stand-in, so the app cannot reach a site until you set real ones. Set each
environment from the arrow beside its name on the dashboard, or in `environments.json`, which the
app creates on first launch. The standalone scripts and browser tests hold their own copy:
`BASE_URL` in `auto_trainer.py`, `record_model.py` and `scan_models.py`, plus
`playwright.config.ts`, `specs/fixtures.ts` and `specs/global-setup.ts`.

**Built with** Python and Playwright (engine and scans), a standard-library HTTP server, React 19
with Tailwind v4 (interface), Tauri/Rust (window) and NSIS (installer). State is JSON files on
disk; there is no database.

**Not in this repository.** The scanned model catalogues, cost tables, run logs and the
environment list are generated on each machine and are left out here, along with sign-in
sessions and media pools. A fresh checkout builds its own catalogue on the first discovery scan;
the tests that read a catalogue snapshot need one first.

---

## THE OTHER DOCUMENTS, AND WHICH ARE LIVE

Eighteen markdown files sit beside this one in a clean checkout (nineteen here, because one report is gitignored) with nothing to say which are current plans and which
are finished history. These seven are live; everything else is a record of work that is done.

| Document | What it is for |
| --- | --- |
| `WHEN_A_MODEL_FAILS.md` | **Start here when a card goes red.** Whose problem it is, what to send the web team, and how to check whether something really generated twice. |
| `AUTOMATION_BLUEPRINT.md` | How the engine works: discovery, filling a form, choosing media, submitting, confirming. Read before changing any of it. |
| `frontend/README.md` | How the interface is built and where the design decisions live. |
| `PACKAGING.md` | How the installer is built, and the three ways it has shipped broken. |
| `OPEN_DEFECTS.md` | **The working list of open defects.** Every item carries a file and line and came from an independent review. Tick items off there rather than starting a new list. |
| `FINISH_IT.md` | How to work that list, in what order, and how to score progress honestly — plus why re-running review panels does not measure improvement. The scoring prompts themselves live in `tests/peak_panel_prompts/`. |
| `API.md` | Every route the server answers. **Generated from the server's own source** — `server.py` plus the `server_routes_*` modules that define the handlers — and a suite rebuilds it and fails if it has drifted, so it cannot describe a server that does not exist. |

`CLAUDE.md` is the styling guide plus six rules that override it and one about the engine.
`QUESTIONS_FOR_YOU.md` is answered and closed — it is kept for the reasoning behind the answers,
not as a list of anything outstanding, and it says so at the top. The rest — the `*_PROMPT.md` files, `*_REPORT.md`, the one-off
scan notes — are history, kept because they record why something is the way it is.

---

## INSTALLING (for teammates)

Run **`OTOY-Automation-Setup.exe`**. Python and the browsers are bundled; the one thing that is
not is **ffmpeg**, which measures every media file and builds the hover clips. Install it once with
`winget install Gyan.FFmpeg` — the app looks on PATH and then in that install folder (see
`CLAUDE.md`).

On first launch a browser opens and asks you to sign in to the environment. Sign in once
and it is remembered; the app shares that session between the browser it runs models in and
the one it scans with, so you are only asked once per environment.

Installing over an existing copy keeps your login, catalogues and learned data. Only
uninstalling removes them — along with any scheduled runs you created.

---

## RUNNING FROM THE REPO (for development)

Written as a sequence rather than a summary, because the previous version could not actually bring
a clean checkout up: it never mentioned `npm install`, never mentioned `requirements.txt`, and told
you to launch an executable that lives in a folder git does not track. Each step below was followed
on a real machine.

**What you need first.** Python 3.12 (3.12.10 here), Node 22 or newer (v24 here), and — only if you
intend to rebuild the native window — the Rust toolchain from rustup.

```text
1.  pip install -r requirements.txt
2.  python -m playwright install chromium
3.  cd frontend  &&  npm install  &&  cd ..   :: the interface
3b. npm install                        :: ROOT - only if you will run specs\
4.  build.bat                         :: builds the React UI into _ui\
5.  run.bat                           :: starts the server and opens the app
```

**There are two `npm install`s, and the second one is invisible until it bites.** The root
`package.json` is a different project from the interface's — it is the Playwright test
harness that `specs\` runs on, and it has its own `node_modules\`. Nothing in the five
steps used to install it, so `npx playwright test` on a clean checkout failed on a machine
that had followed the setup exactly. Skip 3b if you are not running `specs\`; the app
itself does not need it.

**Step 3 is the one that is easy to miss.** `build.bat` runs `npm run build`, which needs
`node_modules/`, which is not in git. Without it step 4 fails with an error about a missing script
rather than a missing install.

**Step 5 works on a fresh clone, and that took a fix rather than a sentence.** `run.bat` used to
stop with an error unless `frontend\src-tauri\target\release\otoy-automation-shell.exe` already
existed — and that file is gitignored, needs the Rust toolchain, and only `build_shell.bat`
produces it. So the five steps above ended at step 5 on exactly the machine this section is
written for. It now falls back: with the native shell built you get the real window, and without
it the server opens the same interface in your default browser and says why. Everything except
the window frame behaves identically. You only need `build_shell.bat` and Rust if you are changing
the frame itself (`frontend/src-tauri/src/main.rs`).

**Signing in.** The app drives a real browser against otoy.studio and needs a session. There is no
`credentials.json.example` in the repo — PACKAGING.md used to promise one. Launch the app, press
Start Run, and sign in when the browser opens; the session persists in `browser_profile/`, which is
also gitignored and must never be committed or copied.

### What a fresh checkout does NOT have

The five steps above give you a running app. They do not give you a *complete* one, and the gaps
are quiet rather than loud — this is the section that did not exist, and its absence is why
`requirements.txt` claimed the media pools were committed when they are gitignored.

| Missing | What breaks | How to get it |
|---|---|---|
| `media_upload/` — twelve pools the engine reads (`tools/verify_build_payload.py` derives the list from the engine; the build refuses if one is empty) plus two folders kept for their notes and read by nothing, hundreds of MB | Every upload slot falls back to a random pick or is left empty. Models that need a face, a garment, a spoken clip or a frame pair fail, and they fail as if the *site* rejected them | Copy from a machine that has them, or rebuild with the `tools/generate_*` scripts. `PACKAGING.md` §2d lists all thirteen and what each is for; `AUTOMATION_BLUEPRINT.md` §3 goes deeper on the four the routing logic keys off |
| `reference_images/` — 80 files, ten subjects × eight angles | Multi-view 3D models get nothing | Same. `reference_images/SETUP.md` has the exact layout and filenames |
| `models_discovered.json` — the master catalogue | `build_windows.bat` refuses to build. Discovery does NOT refuse — it starts with an empty master and silently re-scans everything, which is hours | Run discovery once. The **per-environment** catalogues *are* tracked, so the app itself comes up fine without it |
| `node_modules/`, `_ui/` | Step 4 fails | Steps 3 and 4 |
| `browser_profile*/`, `credentials.json` | No signed-in session | Sign in once, as above |
| The native shell exe | You get the browser fallback instead of the app window | `build_shell.bat` (needs Rust) |

**Discovery is a separate, slow, first-time step.** The tracked per-environment catalogues are a
snapshot; they go stale as the site adds models. Rebuilding the master catalogue from scratch takes
a few hours of real browsing. "Update New Models" is the incremental version and is what you
normally want — see the discovery section below.

| Script | Builds |
|--------|--------|
| `build.bat` | The React UI only — run after any change under `frontend/src/` |
| `build_shell.bat` | UI + the native Rust shell (after changing `main.rs`) |
| `build_windows.bat` | The whole installer: stages `dist/`, bundles Python and the browsers |

`tests\run_all.py` runs the full suite. It prints its own count — no number is quoted here, because
three different ones were quoted in thirty lines of this file and a reader could not tell whether
their run had been complete.

`--fast` does **not** mean "no browser". Only **four** suites reach for the app's own signed-in
profile, and those are the ones that could derail a live run by fighting it for that session.
Everything else that drives a browser gets a fresh throwaway one that has never heard of the app,
so `--fast` runs those too — including the money-path suites, which cost about a second each and
whose exclusion once let three broken money behaviours through the gate untouched. It defers the
four, plus anything it has *measured* slower than six seconds, and it names what it deferred and
why, every time. Budget about two and a half minutes.

---

## HOW IT'S PUT TOGETHER

| Part | What it is |
|------|-----------|
| `server.py` + `server_*.py` (8 files) | Local HTTP server on **8765**. Serves the UI, exposes the JSON API, owns all state on disk, launches everything else. Long-lived. `server.py` holds the request dispatch and the routes that have not been moved out yet; `server_state` owns the paths and locks, `server_children` spawns the engine and the edit round, `server_runlog` reads and prunes the run log, `server_scan` tracks discovery progress, and `server_routes_models` / `server_routes_discovery` / `server_routes_run` are route groups mixed into the one handler class. |
| `otoy_automation.py` | The automation itself — Playwright, async. A fresh process per run. Holds the run loop and the phase entry points; the work it orchestrates lives in the `oa_*.py` modules beside it. |
| `oa_*.py` (33 files) | The engine, split by job. `oa_edit_round` (the second pass that re-runs successful models through their Edit form), `oa_upload` (getting a file into a slot), `oa_platform_picks` (deciding where that file comes from — the 25/75 roll, the platform-picker doors and the safety nets), `oa_profiles` (per-model recipes), `oa_form_prefill` (the site's own field rules) / `oa_form_fillers` (frame pairs, masks, presets — the shape-specific slots) / `oa_text_fields` / `oa_widgets` (filling the form), `oa_selfheal` (reading a site refusal and putting the form right so Create can be pressed again), `oa_slot_boundary` (the one copy of the rule for where one upload slot stops and the next begins), `oa_media_pools` (choosing upload files), `oa_navigation` (finding a model on the site), `oa_watcher` (proving a generation finished), `oa_create` (pressing Create), `oa_windows` (win32 window + tray), `oa_learning` / `oa_model_knowledge` (what models have taught us), `oa_selflearn` (turning our own failures into values the next run reads), `oa_bug_clip` (cutting the short clip a QA ticket carries), `oa_image_size` (reading a picture's dimensions from its header), `oa_current_model` + `oa_phase` (the two shared state objects every module reads). |
| `discover_models.py` | Scans the site to build the model catalogue for an environment. Separate process, separate browser profile. |
| `frontend/` | React 19 + Tailwind v4 dashboard, built into `_ui/`. Wrapped by a Tauri/Rust shell (`frontend/src-tauri/src/main.rs`) that provides the window, tray icon and process supervision. |
| `run_scheduled.py` | What Windows Task Scheduler executes when a schedule fires. Runs with the app closed. |
| `schedule_tasks.py` | Registers and removes the Windows scheduled tasks. |
| `slack_notify.py` | Posts the end-of-run report. |
| `browser_session.py` | One shared cookie jar, so a sign-in covers both browser profiles. |
| `no_console.py` | Imported by anything that spawns subprocesses — stops helper processes flashing console windows. |

State is JSON files on disk. There is no database.

### Where the state actually lives

"JSON files on disk" was the whole treatment for a long time, and it is not enough to work with —
there are three catalogue files with almost the same name and they do different jobs. The ones
worth knowing:

| File | What it holds | Committed? |
|---|---|---|
| `models_discovered.json` | **The master catalogue.** Every model ever seen on *any* environment. Discovery checks new finds against it; nothing reads it at run time | no |
| `models_discovered_<env>.json` | **What each environment actually shows**, and which models are active there. This is what a run reads | **yes**, all three |
| `model_hints_<env>.json` | What the app has learned per model: accepted formats, longer timeouts, failure counts. Deleting an entry forgets it | **`model_hints_betaprod.json` only** — the dev and prod ones are not, which is an inconsistency rather than a design |
| `learned_constraints.json` | Field limits learned from site refusals — shared across all three environments | no |
| `model_requirements.json` | The per-model slot and slider cheat sheet, rebuilt by the scan pipeline | **yes** |
| `model_costs_<env>.json` | Measured credit cost per model | no |
| `run_log.json` | The current run: every result, every log line. The interface polls it | no — reset each run |
| `environments.json` | The three base URLs and whether each needs basic auth. Hand-editable | **yes** |
| `ui_prefs.json` | Theme, window bounds, active environment, and the toggles | no |
| `schedules.json` | The saved schedules, mirrored into Windows Task Scheduler | no |
| `my_favorites.json` | This machine's starred models | no |
| `logs/submissions.jsonl` | **Append-only.** Every press of Create, written *before* it happens. The only reliable answer to "did that charge twice" | no |

Two rules that are easy to get wrong. **Per-environment files are separate files** — editing
`model_hints.json` changes nothing on Beta-Prod. And **the master catalogue is not the run
catalogue**; a model can be in the master and not shown on an environment.

Almost none of this is committed, which is deliberate: it is per-machine, per-environment learned
state, and sharing it would mean sharing one machine's failures with everyone.

### Testing it, twice

There are **two** test harnesses in this repo and they are unrelated:

- **`tests/`** — the Python suites, run by `tests/run_all.py`. This is the real one, it gates every
  commit, and everything below is about it.
- **`specs/`** — a handful of Playwright TypeScript specs, run by `npm test` from the repo root
  via `playwright.config.ts`. They drive a real browser against **dev.example.com** using
  `credentials.json`. They are not in the commit gate and not in `run_all.py`. Treat them as
  scratch exploration rather than a suite — if you run them, you are making real requests against
  a real environment, and they share `browser_profile/` with the app, so they cannot run while it
  is open any more than the Python browser suites can.

### Keeping it honest

| Command | When | What it does |
|---|---|---|
| `python -X utf8 -m ruff check .` | automatic, every commit | Finds defects certain from the code alone — a name that does not exist, a name defined twice. Under a second. Configured in `ruff.toml`. |
| `python -X utf8 tests/run_all.py --fast` | automatic, every commit | Everything except the four suites that share the app's signed-in browser, and anything measured slower than six seconds. About two and a half minutes. |
| `python -X utf8 tests/run_all.py` | **before deploying** | Everything, including the ones that drive a real Chromium. Minutes. Do not run during a live run — the app has one signed-in browser profile and they will fight over it. |
| `python -X utf8 verify_deploy.py` | **after deploying** | Does the INSTALLED app hold exactly this code? By content, not date. |
| `python -X utf8 tests/measure_coverage.py` | when you want the number | How much of the project the suite actually EXECUTES, from Python's own tracer — no dependency. Slow, so it is a measurement rather than a gate. Read the never-executed list first: a line that ran is not a line that was checked, but a file at zero is unambiguous. |
| `python -X utf8 backup_history.py` | weekly-ish | Writes the whole history to the NAS as one verified file. |
| `python -X utf8 install_hooks.py` | once per checkout | Installs the commit gate. The first two rows above depend on it. |

The first two are automatic because everything that has gone badly wrong here got past a check
that existed and had not been run at that moment.

`backup_history.py` exists because the NAS file backup was measured on 2026-08-07 and its copy
of the history was stuck at 121 commits while the live project was at 294 — the working files
copied perfectly, the tiny pointer files git uses to say "the history is here" did not. A
backup that looks complete and is not is worse than none.

---

## ENVIRONMENTS

Three targets — **Development**, **Beta-Prod**, **Production** — each with its own URL and
its own model catalogue (`models_discovered_<env>.json`), because the same model can exist
on one and not another. Exactly one is active at a time, chosen by the Environment button
on the Dashboard.

Switching runs a **reconcile scan**: it checks what is genuinely live there and hides
anything that is not. Hidden, never deleted — a model that reappears comes straight back
with its full history. Development is the master catalogue; the others copy known models
from it rather than rediscovering everything.

Two values are tracked, and the distinction matters:

* **Active** — where the app is pointed right now.
* **Home** — where *you* put it, written only by the Dashboard's own Environment button.

A scheduled run borrows the active environment and hands it back. If that run is killed
before it can, the app returns to **home** at startup — so a run that died overnight can
never decide what environment you open into.

---

## THE QUEUE AND QUICK GROUPS

The queue is the set of models marked active in the current environment; pressing Start Run
runs exactly those. Alongside it are four Quick Groups — Popular, Favorites, My Favorites,
Unpublished — which are flags on each model, **per environment**. My Favorites is the exception: it is per MACHINE, not per environment. The counts differ
substantially between environments, which matters when scheduling.

---

## TWO-PART SUCCESS

A model is marked **started (1 of 2)** once the job is confirmed submitted, and
**confirmed (2 of 2)** only once a background watcher sees it finish on the site's own
history page. That is why the Status Key reads the way it does. A job that submits fine but
fails during generation is caught by the second stage rather than being reported a success.

A run is not over when the queue empties — the confirmation pass takes minutes more, and
the dashboard says "Confirming results…" until it is genuinely done.

---

## SCHEDULED RUNS

A schedule targets an environment and a source: a Quick Group, a frozen custom list, or
whatever happens to be queued at the time. Windows Task Scheduler fires it, so it works
with the app closed.

When one fires it:

1. Starts the app minimised to the tray, if the app was not already open. An app you have
   open and on screen is left alone.
2. Switches to the schedule's environment and aligns the visible queue with the models it
   is about to run, so the cards on screen are the run.
3. Runs.
4. Then, in this order and within seconds of each other: the browser closes, the completion
   popup appears, the Slack report goes out, the environment switches back, and the run's
   results are cleared (they belong to the environment that produced them).
5. Closes the app again, if it was the one that opened it.

Multiple schedules across different environments coexist. Overlapping runs queue rather than
collide — a second waits up to three hours for the first to finish, then reports that it was
skipped.

A schedule is only ever deleted by you deleting it, by **Clear all**, or by uninstalling.
Nothing prunes them automatically.

---

## SLACK REPORTS

Each person enters their own credentials in the app; they are stored locally in
`slack_config.json` and never shared or committed. Scheduled runs always report when they finish; a run you start by hand reports only if you arm it with the Slack toggle first.

The icon colour is the verdict, and it is kept meaningful:

| Colour | Meaning |
|--------|---------|
| Green | Every model in the run succeeded |
| Red | Models genuinely failed, or the runner crashed |
| Grey | Stopped, cancelled, nothing to run, skipped for an overlap, or a connectivity test |

Red is deliberately rare. A channel where routine outcomes arrive in red teaches people to
ignore red.

---

## THE APP'S TWO SCREENS

The app is one window with two screens, switched from the pill in the header.

**Dashboard** is the run. Every queued model is a card: dim while it waits, pulsing while it
generates, then green or red. The card carries the result's own picture once there is one, and
clicking it opens that generation on the site. Underneath is the run log, with a slider to make it
taller. Cards can be dragged to reorder the queue before a run starts.

**Catalog** is the catalogue — every model discovered on the active environment. Click a card
to add it to the queue or take it out; the change is saved immediately, so there is no Save
button. Search by name, filter by type, and use the heart to mark a favourite.

---

## MANAGING MODELS

Click a model in the **Catalog** to add or remove it from the queue. There is no separate save
step and no CSV **for a normal run**: the catalogue is `models_discovered_<environment>.json`,
written by discovery and
by the app itself.

> **`models_config.csv` is still live, as a fallback.** If the catalogue has no active
> models at all, `load_models()` reads the CSV instead — and `otoy_automation.py` still
> tells you to "add it to models_config.csv with active=YES". So the CSV is neither
> gone nor the normal path: it is what runs when the catalogue is empty. Worth knowing
> before deleting it.

**Update New Models** scans the site for anything added since the last scan and adds it to the
catalogue, skipping what is already there. **Update All Models** re-scans everything from scratch —
much slower, and only needed when something about the catalogue is wrong rather than missing.

Deleting a model from the catalogue makes it eligible to be re-learned by the next scan. A model
that is no longer live on an environment is hidden rather than deleted, so switching back restores
it with its settings intact.

---

## WHAT GETS RANDOMIZED

Every generation picks randomly from:

- **Prompt** — 425 type-specific prompts organized by model type:
  - T2I: landscapes, architecture, portraits, sci-fi, fantasy, wildlife, abstract
  - I2I: style transfers, material transformations, era shifts, lighting changes, color grades
  - T2V: cinematic nature sequences, urban tracking shots, slow-motion elements, abstract motion
  - I2V: camera movements, atmospheric effects, subject animation, light transitions
- **Style** — read from the picker itself, so the site owns the list.
  The 17 names in `oa_text_banks.STYLES` are the fallback for when the page cannot be read,
  and include both spellings of "no style": dev calls it **None** (since the picker became a
  dropdown on 9 Sep 2026), beta-prod and prod still call it **Auto**.
- **Seed** — random number each time
- **All sliders** — random value within each slider's valid range
- **Aspect ratio / size** — random valid option for each model
- **Output format** — Png, Jpeg, or Webp where applicable

---

## SELF-HEALING — HOW THE SCRIPT LEARNS

After every run, the script saves what it learned to `model_hints.json`. On the next run it reads this file and applies fixes automatically.

**What it learns:**

| Situation | What happens |
|-----------|-------------|
| Model timed out | Timeout for that model is increased by 50% for next run — for a SITE timeout. Our own watchdog timeout is deliberately not escalated |
| Model timed out on retry | Timeout increased again — keeps escalating until it succeeds |
| Model succeeds after failing | Failure count resets, learned timeout is kept |
| Model fails repeatedly | The count is kept and shown, but the model is **still attempted every run** — see below |

**Nothing is ever auto-skipped.** There is a skip mechanism, and it is switched off on
purpose: `MAX_CONSECUTIVE_FAILURES` is 999, which no model reaches. The point of this app is to
tell the web team what is broken, and a model that quietly stopped being attempted is a model
nobody is reporting. A persistent failure is meant to stay visible and keep failing. If you ever
do want the old behaviour, that one constant in `otoy_automation.py` is the whole switch.

**When a failure happens**, the script immediately diagnoses the page and prints what it found — error alerts, whether the generate button was disabled, whether the model on screen matches what was expected, credit issues, and a suggested cause.

You can open `model_hints.json` to see the history. Delete an entry to reset what the script has learned about that model.

### The other half: reading the refusal and trying again

Everything above is *passive* — it notices a pattern over several runs. There is a second,
faster mechanism that acts within the same attempt, and it is where most recovered generations
actually come from. It lives in `oa_selfheal.py`.

When Create is pressed and the site says no, it usually says **why**, in a sentence written for a
person. Seven functions read that sentence, work out which control it is about, put a legal value
in, and press Create again:

| What the site said | What it does |
|---|---|
| "must be between 81 and 129" | Finds the field named in the message, puts an in-range value in — and **remembers the range**, so the next run on this model starts in bounds instead of failing the same way |
| "please choose WebP or PNG" | Reads the options out of the complaint and picks one the site listed, rather than guessing again |
| A voice or style that is not on the list | Same idea — the refusal names the valid set |
| Spoken text too short for the frames asked for | Lengthens the text, or reduces the frames to fit the audio |
| A file it will not take | Tries another format from the pool, and learns which formats this model actually accepts |

Two things make this worth understanding. **It only fixes our side.** A site-side failure — a
model that is genuinely broken, a plan restriction — is left to fail visibly, because a run that
quietly works around the site's bugs stops being a bug report. And **a wrong guess is written to
disk**, so the parsers deliberately learn nothing rather than learn something plausible: an error
that is not a numeric rejection teaches nothing at all. `tests/test_selfheal_reads_the_error.py`
covers exactly that, and the negative cases are most of it.

Comma-grouped numbers took a while to notice: `"must be between 20,000 and 2,000,000"` matched
none of the patterns, so nothing was learned and one model failed identically on every run for
weeks while the log looked normal.

---

## TIMEOUTS

Timeouts are set per model type and escalate automatically:

| Model type | Default timeout |
|-----------|----------------|
| Anything with `LoRA` in its name | 180s — these are slow on the server, around 100s to generate |
| T2V / I2V / V2V (video) | 180s |
| T2A / A2A (audio) and I23D (3D) | 210s — these can take 80s just to confirm, on top of generating |
| Everything else | 120s |

A model's own learned timeout, if it has one, beats all of these.

If a model times out, it goes into a **retry queue** and runs again at the end of the batch with 1.5× the timeout. If it times out on retry, the escalated timeout is saved to `model_hints.json` and applied on the next full run.

---

## WHERE THE INPUT MEDIA COMES FROM

Models needing an input file are fed from **curated local pools** that ship with the app,
under `media_upload/`:

| Pool | For |
|------|-----|
| `images/`, `images_face/`, `images_body/` | general, face and full-body image inputs |
| `images_garment/`, `images_product/`, `images_sketch/` | try-on, product and sketch models |
| `audio/`, `audio_speech/` | audio and speech inputs |
| `videos/`, `videos_speech/` | video and lipsync inputs |
| `frame_pairs/` | models wanting a first AND last frame |
| `reference_images/` (repo root) | multi-view 3D — ten subjects, each photographed from the same eight angles |

Each pool exists because a specific site rejection required it — a model that refuses a
portrait where it wants a full body, or speech where it wants singing. **Do not delete
these**; they are load-bearing test data, not samples.

Video inputs are split deliberately: roughly a quarter come from these local files and
three quarters from the site's own media picker, so both upload paths stay exercised.

For models that can take an existing generation, the site's own picker is used first. There
is no hardcoded path on anyone's machine.

---

## DISCOVERY (SCANNING FOR NEW MODELS)

Run **`discover.bat`** (or click **Update New Models** in the catalog) to scan the site for all available models. It:

- Navigates through the eight page types it is scoped to
- Scrolls through the model picker to load all models
- For each new model: selects it, reads its settings (sliders, button groups)
- Saves results to `models_discovered.json` after every model (safe to stop and resume)
- On re-run: skips models already in the catalog, only processes new ones

The first full scan takes a few hours for 1,100+ models. Subsequent scans for new models only are much faster.

---

## WATCHING A MODEL RUN

The run browser is visible by default — the window with the app's own icon. Watch it work through
a model's form and you can usually see the problem directly.

For what the engine believed at the time, the run log in the app carries every step with its
timing, and the console log beside it carries the raw detail. A card that failed shows the site's
own error message on hover, in full.

---

## TROUBLESHOOTING

**"Chrome is already running" / profile locked:**
Close Chrome before running any bat file — you have to do it yourself. Only ONE of the three
entry points ever killed a browser for you (`discover.bat`), and what it killed was every
`chrome.exe` on the machine: your own windows and, if a run happened to be going, that
run's browser too. Playwright's Chromium is also called `chrome.exe`, so there was no way
for that command to tell them apart. It now refuses to start while a run is in progress
and closes only the browser holding the discovery profile.

`run.bat` frees port 8765 and touches no browser. `run_automation.bat` touches nothing.

**Model failed — "No 'Generating' thumbnail appeared":**
The generation didn't start. Check the diagnose output in the console — it will tell you if the generate button was disabled, an alert appeared, or if there was a model mismatch.

**Model keeps failing, run after run:**
It is not being skipped — nothing is (see LEARNING above), so it will keep being attempted and
keep reporting. Open `model_hints.json` and find the model entry: it holds the failure count, the
last error, and any timeout the app has learned. Delete the entry to forget all of that and start
clean, then watch the run browser to see what the form actually does.

**Model name doesn't match the site:**
The catalogue stores two names — the site's own name, and an internal one that may carry a `[T2V]`
style suffix when the same model exists under more than one type. Anything matched against the
live page uses the site's name. If a model cannot be found on the picker, delete it from the
catalogue and let the next scan re-learn it.

**Timeout escalated very high:**
Open `model_hints.json` and reduce or delete the `timeout_override` for that model. The self-healing system escalates conservatively but you can tune it manually.

**A model seems to have generated twice / credits look too high:**
Open `submissions.jsonl` in the logs folder — `%LOCALAPPDATA%\OTOY Automation\logs` on an installed copy, or the repo's own `logs\` folder in a dev checkout. It records every press of Create before it happens, which code path pressed it, and every queue job the site returned. If two jobs really were created for one run, there is a `DOUBLE_SUBMIT` line naming both job ids and the gap between them. Search the file for `DOUBLE` first — if there is nothing, nothing was submitted twice.

Two things that look like a double but aren't:
- **Several images from one generation.** Some models (Grok Imagine image, for example) return 3–4 images per prompt, and the site files each as its own record in the history. They all share one `queue_id`, and the ledger logs one job. Only a *second queue_id* is a second charge.
- **Edit Verification.** When it's switched on, every model that succeeded is deliberately run a second time through its Edit form, so a second generation per model is the feature working. The ledger marks those with `"phase": "edit"`, and the Slack report covers both rounds separately.

The log is append-only and kept across upgrades and uninstalls, so it's still readable days later.
