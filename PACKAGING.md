# Packaging Manifest & Plan — OTOY Automation

> **STATUS (2026-08-03): BUILT AND SHIPPING.** This document was written as a *plan*, and
> most of it is now history — the sections below that say "must fix before use" describe work
> that has since been done. Kept because the manifest in §2 — *the list of what the app reads at
> runtime* — is still the reference. Its **status column is not**: every ✗ in it has been fixed,
> and each is now struck through in place. §1 describes July's architecture and carries a
> correction at its end. Treat §3–§5 as a record of how the decisions were made rather than
> outstanding work.
>
> If the question is "does this file ship", the answer is `tests/test_packaging_complete.py`,
> which fails the suite when an imported module or named data file is missing from the copy list.
> A document cannot be the answer to that question; it drifted twice while claiming to be.
>
> **What actually ships now:** `dist/OTOY-Automation-Setup.exe`, ~547 MB, built by
> `build_windows.bat` + `installer.nsi`. Self-contained: bundles Python 3.12.10 and the
> Playwright browsers, so a teammate installs nothing beforehand. Installing over an
> existing copy preserves login, catalogues and learned data; only uninstalling removes
> them, along with any scheduled tasks.
>
> **Three lessons worth carrying forward, each learned by shipping a broken build:**
>
> 1. **`installer.nsi` is what ships — NOT the Tauri NSIS bundler.** `build_windows.bat`
>    stages `dist/OTOY-Automation/` then runs `makensis installer.nsi`. The `installerHooks`
>    entry in `tauri.conf.json` belongs to a bundler this build never invokes; a
>    scheduled-task cleanup written into `nsis/hooks.nsh` looked complete while being
>    attached to a file nothing ran.
> 2. **A module missing from the copy list is simply absent from the install, silently.**
>    This has happened three times: the scheduler files (`schedule_tasks.py`,
>    `run_scheduled.py`, `slack_notify.py`, `tray_watch.py`), then `browser_session.py`,
>    then `browser_icon.ico`. Imports wrapped in `try/except` make it degrade rather than
>    crash, so nothing tells you. **`tests/test_packaging_complete.py` now fails the suite if
>    any imported module or named data file is missing from the list.** Add new modules there.
> 3. **`dist/` only refreshes on a full `build_windows.bat`.** `build.bat` writes to `_ui/` in
>    the repo. Verifying an install against `dist/` after a quick build compares a stale copy
>    to itself and always "passes".
>
> **Also now bundled/handled that §2 predates:** `no_console.py` (stops helper subprocesses
> flashing console windows — must be imported by anything that spawns), `browser_session.py`
> (one shared cookie jar so a sign-in covers both browser profiles), `browser_icon.ico` (the
> automation browser's window icon), and the uninstaller using NSIS's stock uninstall icon
> rather than the app's, so the two entries are tellable apart in Add/Remove Programs.

**Original status (2026-07-08): packaging config FIXED and ready — self-contained install approach (§4 Path A). Not yet built/tested. Build sequence in §5. Dev `run.bat` is unaffected (the main.rs change is backward-compatible).**

Fixes applied this session so the installer contains everything + latest versions:
- `main.rs` now launches the **bundled** `python\python.exe` (+ bundled `browsers\`) when present, else falls back to system `py` for dev — so the packaged app needs nothing pre-installed.
- `build_windows.bat` fixed: ships `environment_config.py` + `sync_popular_favorites.py`, the `_ui/` React app (not the dead `dashboard.html`/`storefront.html`), the per-env catalogs (`models_discovered_dev/betaprod/prod.json`), `environments.json`, `learned_constraints.json`, and the **Tauri shell exe as `OTOY-Automation.exe`** (not the stale `launcher.py`). It does NOT write `credentials.json.example` — that file has never existed.
- `installer.nsi` text updated (window, not browser). `File /r` already bundles the whole dist.

Last mapped after the reliability-fix session (drift, storm, audio prompts, exact model-match, schema file-inputs, subtitle routing, cancel button, out-of-order fix, etc.).

---

## 1. How the app ran in July (superseded — see the correction at the end of this section)

```
otoy-automation-shell.exe   (Tauri/Rust window, frontend/src-tauri/target/release/)
        │  main.rs walks up from the exe to find server.py, then spawns:
        ▼
   py server.py --no-browser        ← SYSTEM Python via the Windows `py` launcher
        │  http server on 127.0.0.1:8765
        ▼
   serves _ui/index.html  (the built React frontend)
   runs otoy_automation.py / discover_models.py / sync_popular_favorites.py as subprocesses
```

- Launch (dev): `run.bat` → starts `otoy-automation-shell.exe`.
- Build the shell exe: `build_shell.bat` (`npx tauri build --no-bundle`).
- Build the React UI into `_ui/`: `build.bat`.

**Critical consequence:** `main.rs` spawns **`py`** (system Python), and the Tauri bundle config (`tauri.conf.json` → `bundle`) has **no `resources`/`externalBin`**. So:
- `tauri build` produces an NSIS installer containing **only** the shell exe + `_ui/` — **no Python backend, no Playwright browser, no data files.**
- The shell, as written, needs the teammate to already have **Python + `pip install playwright` + `playwright install chromium`** and the project files present.

~~Neither shipping path is self-contained yet. See §4.~~

**CORRECTION — this section describes July, not today.** Path A from §4 was taken and finished.
`main.rs` now launches the **bundled** `python\python.exe` with the bundled `browsers\` when they
are present, and only falls back to the system `py` launcher for a dev checkout. The shipping
installer is built by `build_windows.bat` + `installer.nsi` — *not* by `tauri build` — and it
bundles Python 3.12.10 and the Playwright browsers. A teammate installs nothing beforehand.

The diagram above is still accurate for **running from the repo**, which is why it is kept.

---

## 2. COMPLETE runtime manifest — everything the app reads

> **The ✗ marks in §2 were fixed in July and August.** The manifest — *what the app reads at
> runtime* — is still the reference and is why this section is kept. The status column is not:
> every file below now ships. The original marks are struck through rather than deleted, because
> each one is a build that went out broken and the point of the table is that they are easy to
> miss. `tests/test_packaging_complete.py` is what actually enforces this now; if you want to know
> whether something ships, that suite is the answer, not this column.

### 2a. Python code (all required — all shipping)
| File | Needed | In build_windows.bat? |
|---|---|---|
| `server.py` + the seven `server_*.py` modules | yes (the backend) | ✓ |
| `otoy_automation.py` + the 33 `oa_*.py` modules (`tests/test_docs_state_the_real_numbers.py` holds the count) | yes (the run engine) | ✓ |
| `discover_models.py` | yes (Update New/All + env-switch) | ✓ |
| `sync_popular_favorites.py` | yes (Sync button) | ✓ ~~✗ MISSING~~ (line 223) |
| `environment_config.py` | **yes — imported by ALL of the above; app won't start without it** | ✓ ~~✗ MISSING~~ (line 224) |
| `auto_trainer.py`, `run_scan_pipeline.py`, `profile_classifier.py` | Dev-master scan pipeline | ✓ |
| `scan_models.py`, `record_model.py` | scan helpers | ✓ |
| `generate_image.py`, `pipeline_zero123plus.py` | optional local image-gen (needs torch/diffusers — NOT installed by the packager, so effectively unused in the package) | ✓ (harmless) |
| `playwright_mcp_server.py` | dev-only MCP driver the installed app never starts; shipped anyway because the payload check refuses a root module that is neither shipped nor listed as a dev tool, and it is harmless in the package | ✓ |
| `report_hosting.py` | yes (the report download links) | ✓ |
| **ffmpeg / ffprobe** | **runtime prerequisite the installer does NOT ship** — PATH first, then the winget folder (`oa_tools.find_tool`); see `CLAUDE.md`. Bundling it is an owner decision (OPEN_DEFECTS G7) | n/a |
| ~~`launcher.py`~~ | **Deleted.** It was the pre-Tauri browser launcher and is no longer in the repo at all. | n/a |

### 2b. Frontend (ships `_ui/`, NOT the old HTML)
| File | Needed | Notes |
|---|---|---|
| `_ui/` (index.html, assets/, favicon.svg, icons.svg) | **yes — the actual React UI the server serves** | ✓ ~~ships the dead POC HTML instead~~ — it clears any stale `_ui` first, and **errors out if `_ui\` is absent** rather than shipping without an interface |
| `otoy-automation-shell.exe` | yes (the window) | ✓ ~~not referenced~~ — staged as `OTOY-Automation.exe` |

### 2c. Environment config + catalogs
| File | Needed | In build_windows.bat? |
|---|---|---|
| `environments.json` | **yes — dev/betaprod/prod URLs + needs_basic_auth** | ✓ ~~✗ MISSING~~ |
| `models_discovered_dev.json` (4.2M) | **yes — the DEV catalog `load_models()` reads via `_env_cfg.models_file_path()`** | ✓ ~~✗ wrong file~~ |
| `models_discovered_betaprod.json` (4.1M) | yes if shipping Beta-Prod | ✓ ~~✗~~ |
| `models_discovered_prod.json` (3.9M) | yes if shipping Prod | ✓ ~~✗~~ |
| `models_discovered.json` | the master catalogue every environment is checked against | ✓ (the build refuses to start without it) |
| `model_requirements.json` (840K) | yes (per-model slots/sliders) | ✓ |
| `model_hints.json` + `_betaprod`/`_prod` | learned hints (incl. `force_local`) | ✓ all three ~~partial (only base)~~ |
| `models_config.csv` | CSV fallback | ✓ |
| `learned_constraints.json` | optional — created at runtime if absent (loader returns {} gracefully) | ✓ |

### 2d. Local media (curated — the automation uploads these). Ship ALL of `media_upload/`

**None of this is in git** — the pools are gitignored, so they exist on the build machine and
nowhere else. A clean clone cannot build a complete installer without them.

Twelve pools the engine reads — `tools/verify_build_payload.pools_from_source` derives the list from
the engine, and the build refuses if one is empty — not the six this section originally listed.
Each was added because the site rejected something, and the note is the rejection. The last two
rows are folders kept for their notes that no code reads:

| Pool | Count | Why it exists |
|---|---|---|
| `images/` | 50 | general image input — restocked 2026-08-24 from the site's own Generated media, fingerprint-screened |
| `videos/` | 10 | general video input — mp4/mov-safe picks only, a stray `.webm` is auto-skipped |
| `audio/` | 10 | general audio input |
| `videos_speech/` | 15 | subtitle / caption / lipsync / dub models need speech *in the video* |
| `audio_speech/` | 20 | voice-clone and ASR models need a clean spoken clip |
| `Songs/` | 10 | music WITH vocals — Minimax Music asks for "a reference song, should contain music and vocals", and spoken word is refused |
| `images_face/` | 22 | avatar / talking-head / character models reject anything without one clear face |
| `images_body/` | 12 | full-body models — a head-and-shoulders portrait fails them |
| `images_garment/` | 4 | virtual try-on: the garment, flat |
| `images_product/` | 4 | product-shot models |
| `images_sketch/` | 2 | sketch-to-image |
| `frame_pairs/` | 2 | the curated first/last frame the frame-pair filler starts from |
| `face_photos/` | 2 | face-swap pairs — documented, read by nothing |
| `garment_photos/` | 2 | try-on pairs — documented, read by nothing |
| `frame_pairs/` | 2 | models wanting a first AND last frame |

Also ship `reference_images/` — 80 files, ten subjects × eight angles, for multi-view 3D slots
(see `reference_images/SETUP.md`). `build_windows.bat` `xcopy /E`s both (fully recursive) and
**verifies each pool is non-empty in the dist, failing the build loudly if any is stripped**.

### 2e. Created at runtime — do NOT package (start clean)
`run_log.json, scan_progress.json, pending_confirmations.json, delayed_failures.json, discovery_result.json, sync_result.json, my_favorites.json, ui_prefs.json, dashboard_prefs.json, window_prefs.json, pending_env_switch.json, edit_test_queue.json, model_scan_results.json, overnight_*.*, *_log.txt, console_*.txt` and the `*.flag` files.
(These leaking into a package is harmless but sloppy; `run.bat`/`main()` reset the important ones on launch.)
The two rolling diagnostics, `submit_debug.json` and `watcher_debug.json`, are written under `test-results/` beside the run videos since 2026-09-11 — they went into the program folder before that — and that folder is ignored and never packaged.

### 2f. SECRETS — NEVER package
- `credentials.json` — HTTP basic-auth creds (dev). Teammates enter theirs in the app's own
  settings, which writes this file; there is no `credentials.json.example` and nothing ships one.
- `auth.json` (504K) — saved login session cookies. **Never distribute.**
- `browser_profile/`, `browser_profile_tests/`, `browser_profile_discovery/` — authed Chromium profiles (contain the logged-in session). **Never distribute** (also huge).

### 2g. Never package (build artifacts / bulk)
`frontend/node_modules/`, `frontend/dist/`, `frontend/src-tauri/target/` (except the one shell exe), `.git/`, `_build_tmp/`, `dist/`.

---

## 3. What `build_windows.bat` USED TO GET WRONG (all fixed — kept as history)
1. **Missing modules → app won't start:** `environment_config.py`, `sync_popular_favorites.py`.
2. **Ships the wrong UI:** copies `dashboard.html`/`storefront.html`; must ship `_ui/`.
3. **Ships the wrong catalog:** copies `models_discovered.json`; must ship `models_discovered_dev.json` (+ betaprod/prod if those envs are included).
4. **Missing `environments.json`.**
5. **Builds `launcher.py` as the app entry** — that's the dead pre-Tauri browser launcher. The current entry is `otoy-automation-shell.exe`.

---

## 4. The real packaging decision (needs owner input + a build/test cycle)
The current shell spawns **system `py`**, so a truly self-contained installer needs BOTH:
1. **Bundled Python + Playwright chromium** (so teammates don't install anything). `build_windows.bat` already does the hard part here (embeddable Python 3.12 + pip + `playwright pandas` + `playwright install chromium`, minus the headless shell).
2. **`main.rs` change** to spawn the **bundled** Python (e.g. `./python/python.exe`) instead of system `py`, with `PLAYWRIGHT_BROWSERS_PATH` pointed at the bundled `browsers/`.

Two viable shapes:
- **A — Tauri window + embedded backend (recommended):** keep `otoy-automation-shell.exe` as the window; bundle `python/` + `browsers/` + all §2 files beside it; patch `main.rs` to launch the bundled python; wrap the folder with NSIS (or Tauri's own bundler via `resources`). Update `build_windows.bat` accordingly (fix §3 + swap `launcher.py`→shell exe).
- **B — dev-style (teammates install Python):** simplest, but every teammate needs Python + `pip install playwright` + `playwright install chromium`. Only acceptable for a tiny technical team.

~~Do not run `build_windows.bat` as-is~~ — **superseded.** That script is what builds the installer that ships, and it works. Everything in §3 to §5 below is a record of faults that have since been fixed, kept because each one explains why a step exists — it would produce an app that launches the wrong UI, is missing `environment_config.py`/`sync`, and reads the wrong catalog.

---

## 5. Pre-package checklist (run in this order once the approach is chosen)
1. `build.bat` — rebuild `_ui/` from the latest React source (all this session's UI fixes). ✅ done this session.
2. `build_shell.bat` — rebuild `otoy-automation-shell.exe` **only if `main.rs` changed** (it will, for Path A).
3. Confirm `git status` clean (all fixes committed). ✅
4. Fix `build_windows.bat` per §3 (or configure Tauri `resources`).
5. Package → install on a CLEAN machine (no Python, not logged in) → verify: window opens, first-run login works, a small run succeeds, Sync works, env-switch works.
