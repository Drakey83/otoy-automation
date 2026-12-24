# Cleanup + Bugfix Pass — the prompt

> **STATUS: HISTORY.** This is a record of work that was planned and has since been
> done, changed, or dropped. It is written in the imperative present, which reads as
> live; it is not. Where it states a fact about the code, check the code.
> `README.md` lists which documents are current.


Updated 2026-07-30, after the scheduler / Slack / picker work. Supersedes the earlier
version of this plan.

## The job

Do a thorough cleanup and bugfix pass on this app: remove code that is genuinely dead or
duplicated, then work a prioritised bug list. The app works and is in daily use — the goal
is to make it easier to change without breaking, **not** to redesign it.

## Where we are

- Branch: `cleanup-bugfix`. Clean baseline is commit `574bfc2`; we are ~90 commits past it.
- The last several of those commits are the scheduler, Slack reporting, the themed
  date/time pickers, and a batch of robustness fixes. None of that is cleanup — it is new
  work that landed on this branch.
- **There is no git remote.** Every commit exists on one disk only. Worth fixing before a
  pass whose main activity is deleting things.

## Rules of engagement

1. **Explain in plain English before changing anything.** The owner is technically minded
   but not a programmer. No file paths, function names, or line numbers in explanations —
   describe what a thing *does*.
2. **Never delete on assumption.** Produce a list of candidates with evidence for each, get
   approval, then delete in small batches, verifying after each.
3. **Only fix our-side bugs.** Site-side failures (plan gating, broken models) must keep
   failing visibly so the web team sees them. An "avoid and retry" layer was explicitly
   reverted once already — do not reintroduce it.
4. **Never deactivate a model or assume its requirements.** Ask first.
5. Run `build.bat` after any frontend change; no need to ask.
6. **Fix the CLASS, not the instance.** After any fix, sweep for every other place the same problem
   can occur and apply it there too; prefer one shared value or chokepoint over copies; say in the
   report what else the fix now covers and what you checked and found clean. The user had to ask for
   this twice in one session — the same slider bug turned out to exist in three places, one of which
   silently affected every model with a slider.
7. **A live report is ground truth.** If their observation and your measurements disagree, doubt the
   measurement. Proving you WROTE a value is not proving it is there when it counts.

## FIRST STEP — preserve the regression net

Eight test suites now exist that drive the real app and check real behaviour. **They live in
a temporary session folder and will be lost.** Move them into the project (a `tests/`
folder) before touching a single line of cleanup — for a pass that deletes code, this is the
most valuable thing we have.

| Suite | What it protects |
|---|---|
| `test_run_state` | Calendar run-state colouring, run history, recovery of history from the run logs |
| `test_schedule_mgmt` | Every schedule listed, per-row edit/cancel, clear-all including the Windows tasks |
| `test_time_wheel` | Time picker: three wheels, all 60 minutes, typing, bad input refused |
| `test_wheel_precision` | One wheel notch = one value; no sticking, skipping, or dropped notches |
| `test_date_typing` | 29 date formats parse to the right day; impossible dates refused |
| `test_default_time` | A new schedule defaults to 1:00 AM in field and wheels |
| `test_live_countdown` | Countdowns follow the clock instead of freezing when opened |
| `test_cascade` | One cascade tempo; no cascade at all when animations are off |
| `test_cascade_parity` | The queue, the Add-Models pills and Storefront cascade IDENTICALLY |
| `test_robustness` | Hung tidy-up steps time out; stray dialogs can't wedge a run; Create is re-pressed only when the queue says nothing started; spoken text padded up front |
| `test_audio_too_short_heal` | The "audio too short" self-heal, both cures, and slider step-snapping |
| `test_radix_slider` | The frame slider actually MOVES (dispatched key bursts do not move it) |
| `verify_no_regression` | Both themes render; the catalog poll still delivers changes; motion resumes when visible; the animations toggle works both ways |

Plus measurement harnesses worth keeping for any future performance claim: `measure_rows_drag`,
`measure_scroll`, `measure_grab`, `measure_idle`, `audit_weight`.

They each use an isolated schedules file and a spare port, and clean up any Windows tasks
they register. Keep that property — a test that leaves a scheduled task behind on the
owner's machine is worse than no test.

## Protected systems — never break, flag as KEEP

Original list:

- Auto-discovery (API-first model catalog)
- Environment switching (Dev / Beta-Prod / Prod, reconcile scan, rollback)
- Sync popular & favorites
- Self-healing (correcting values the site rejected)
- Learning (per-model memory of accepted values)
- Special + random file uploads and the curated media pools
- Tooltip knowledge (what each setting is and how to fill it)
- The "Modern Aero Glass" design system — tokens, aurora, glass, animations, light+dark
- Thumbnails: result previews plus the local cache that makes view-switching instant
- The created icons: the branded browser window icon and the app icons
- Installer branding: the NSIS header and sidebar images and the installer icon
- **Failed-run screen recording**: records every run; deletes the videos if nothing failed,
  keeps them if anything did. Verified working. Check the edit-verification run keeps parity.

Added 2026-07-30 — all built after the original list, all load-bearing:

- **The Windows scheduling engine.** Registers real scheduled tasks, survives the app being
  closed, waits rather than colliding with a manual run, and minimises to tray when it
  fires. Several non-obvious Windows traps are handled deliberately (battery, sleep,
  catch-up, one-off versus repeating triggers, and a hidden console the browser driver still
  needs). Do not "simplify" any of that.
- **Slack reporting.** Credentials are per-user, entered in the app, and never leave the
  machine or come back out of the API. Do not centralise, log, or ship them.
- **Run history and its recovery from the logs.** A missing record must never be reported as
  "didn't run" — the distinction between "we know it failed" and "we have no record" is the
  whole point.
- **The dialog auto-dismiss and the end-of-run timeouts.** These look like pointless
  belt-and-braces. They are the fix for an entire class of freeze: an unhandled browser
  dialog blocks every call to that page forever, and the tidy-up steps used to be able to
  swallow the summary and the Slack report.
- **The themed date and time pickers**, including the forgiving typed-input parsers and the
  hand-rolled wheel scrolling. The scrolling is deliberately not the browser's default.

Added 2026-07-31 — all measured, all easy to mistake for over-engineering:

- **The glow is a plain gradient with NO filter.** `filter: blur()` on those two large fixed
  elements was the single reason the app felt heavy on any hardware: scrolling 100ms/frame with it,
  16.7ms without. The stop values were measured off the real blurred output. Do not "simplify" it
  back to a blur, and do not add a filter to anything large that glass panels sit over. Full list of
  what was ruled out is in the blur-perf memory note.
- **The catalog poll's ETag.** `/api/model-catalog` is polled every 2s and the file is 5.4MB; an
  unchanged poll is now a stat() and a 304 (3.47MB/96ms → 0 bytes/2ms). Deleting the ETag check
  silently restores the app's heaviest cost.
- **The unchanged-response guards** in all five polling hooks. Without them every poll re-renders
  every card and log row for no new information.
- **Ambient motion pauses while the window is hidden.** The app is in the tray for most of a long
  run; it was animating to an empty screen. On its own attribute so it cannot fight the user's toggle.
- **The centre bar's hysteresis** (see the worked example below). Removing it reinstates a visible
  oscillation.
- **The cascade's three shared values** (`--cascade-step`, `--cascade-rise`, `--cascade-cap`, sized
  to the window by `useCascadeCap`). Three private copies is exactly how they drifted apart.
- **`_set_radix_slider`.** Dispatched key bursts cannot move a Radix slider — React collapses them
  into one step. This is why the frame count never moved for weeks. Three call sites route through it.
- **Schema-DESCRIBED ranges.** Several models declare a wider range than their own description
  accepts, and four ship a default that is invalid (AI Avatar multi / multi-text / single-text,
  InfiniTalk). The narrowing pass is what keeps values submittable.
- **The spoken-text padding and the last-moment re-check.** The site puts its own short default back
  into that field after we fill it; proving we typed it is not proving it survived to submit.
- **The submitted-request recorder** (`submitted_requests.json`). It ignores the cost-estimate
  endpoint on purpose — reading one of those as "what the site received" produced a confidently wrong
  conclusion. It is the only way to answer "what did we actually submit".
- **Thumbnail retries.** A transient load failure used to be recorded as permanently broken.

## Deletion candidates — investigate, don't assume

- The overlapping upload helper stack (eight-plus paths doing similar work). Highest-value
  target, and the riskiest: the file-type safety layers live here.
- Per-script duplicated file, credential, and progress helpers.
- Vestigial UI wiring and the unused desktop-shell bridge commands (the tray is driven by a
  flag file instead).
- `MAX_CONSECUTIVE_FAILURES = 999`, which makes the auto-skip branches unreachable. **Decision
  2026-07-31: left completely alone.** Asked, and the call came back as "whatever is safest" —
  which is neither touching run behaviour nor deleting branches that would be the implementation
  if auto-skip is ever wanted. Revisit only on a direct request.
- Old backup files and superseded standalone scripts. **Batch 1 done 2026-07-31:** removed the
  pre-Tauri PyInstaller launcher (build_windows.bat already documented it as dead) and the one-off
  overnight rescan pair `_night_orchestrator.py` / `_rescan_supervisor.py` (the orchestrator
  hardcoded a specific July run — "the ~164 new models, minus the 34 ghosts"; `rescan_tooltips.py`
  itself stays). **Investigated and KEPT:** `overnight_training.py` is not dead — `auto_trainer.py`
  really exists, it spends credits across the whole catalog, and `overnight_active_backup.json` is
  its restore point for the user's active queue, so neither is a leftover. `scan_models.py` and
  `playwright_mcp_server.py` kept by choice (cited as the reference implementation, and hands-on
  site inspection respectively).

**Struck off the list:** the two job-confirmation paths (the account-queue API and the
page-scraping fallback). These are no longer duplication — the press-Create-again fix
depends on the API being authoritative with the scrape as a secondary signal. Keep both.

## Bug list

**1. A live run can lose its Cancel button — and worse, its guard.** Confirmed 2026-07-31: the
automation process was alive and mid-queue while `automation_running.flag` had been deleted, so the
UI offered "Start Run" again. The missing button is cosmetic; the real risk is that a SECOND run can
be started on top of a live one, both driving the same browser profile. The liveness check deletes
the flag when it believes the owning process is dead — find why it concluded that wrongly, refuse to
delete a flag whose process is demonstrably alive, and give the automation a heartbeat so a momentary
read failure cannot orphan it.

**2. The file-type checker may be crying wolf.** In a real run it announced three times that an image
slot held a video and "fixed" it, then gave up with "no clear handle — logging only". A manual Create
on that same form succeeded, so the form was fine. Same family as the false-positive that cost weeks
before, and it burns attempts on models that would have worked.

**3. AI Avatar — FIXED, confirmed by the user 2026-07-31.** The cure was the one the user found by
manual testing and handed over: the Text Input needs a LOT of spoken-sounding words, and the frame
count needs to stay low so the two match. Too much text is harmless (the site truncates it); too
little is the only thing that fails. Do not reopen this, and do not re-diagnose it — three confident
diagnoses of my own (frames, text length, voice) were all wrong, and the user's manual test was
right. The remaining work here is the generalisation the user asked for: the same pad-the-spoken-text
and hold-frames-down treatment should reach every other model that reads its own text aloud, not just
this one.

**4. Confirm on a real run, not a stand-in:** the press-Create-again path, and that the third attempt
now happens when the second fails during confirmation.

**5. Smaller:** 22 of 622 visible cards land together at the end of a 4K cascade sweep; the queue
does not replay its cascade on Quick Group changes while the other two places do (deliberate, but
inconsistent — ask before changing, entrances firing mid-run are risky).

## Housekeeping

- No git remote (see above).
- Five separate browser-profile folders, about 2.8 GB between them.
- The project folder is 7.5 GB, of which roughly 5.5 GB is rebuildable.
- A run can leave dozens of browser processes behind; worth understanding why.

## How to verify

Run the suites above. Beyond them, exercise the real flow — and know these traps, every one of which
produced a confident wrong answer during the session that wrote this list:

- **`page.set_content()` runs inline `<script>` only on the FIRST call.** Call it again and you get
  markup with no handlers, so a stand-in silently does nothing and the code under test looks broken.
  Symptom: the first case in a loop passes and every later one fails identically. Use
  `goto("about:blank")` before each `set_content`.
- **`!important` in a rule beats a keyframe.** An injected override that was meant to test a smaller
  layer had silently stopped the animation instead, and produced a 3x "improvement" that was not real.
- **Measure the element you mean.** A "verified" reading of the title row reported a rock-steady
  position for a bar that was visibly moving.
- **The harness is not the app.** No title bar; the tray button is null outside Tauri, so one fewer
  control and a different header height; frames are throttled. It could not reproduce either the
  header oscillation or the real-world slider choppiness. When a measurement matters, have the
  RUNNING app report its own numbers — there is precedent for that (the app POSTing into
  ui_prefs.json for the sidebar work).
- **Headless frame timings mean little.** A drag measured at 66.7ms/frame headless was perfectly
  smooth in the real app; the same harness later reported a real 100ms→16.7ms win. Direction is
  usable, absolute numbers are not.
- **A staleness/liveness check can delete something live.** See bug 1.

## Suggested order

1. Move the suites into `tests/` (they are the safety net for everything below).
2. Bug 1 — the run flag. It is a correctness-and-credits risk, not cosmetics.
3. Bug 2 — the file-type false positive, which is costing real generations now.
4. Only then start deleting: the upload helper stack first, in small approved batches, running the
   suites after each.
5. Bug 3 needs the user present for one manual generation; do it whenever they are around.
