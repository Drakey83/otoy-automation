# Packaging & Installer — the prompt

> **STATUS: HISTORY. Most of what this file asks for has been done.** It is kept for the reasoning
> — why each step is in this order, and what each one is guarding against — not as a to-do list.
> It is written in the imperative present, which reads as live; it is not. Where it states a fact
> about the code, check the code. The known-stale ones are corrected inline below.
>
> `PACKAGING.md` is the file manifest. `installer.nsi` and `build_windows.bat` are what actually
> ship, and they are ahead of both documents.

Written 2026-07-30. This is the **actionable prompt**: what to do, in what order, and what to
check. `PACKAGING.md` remains the source of truth for the *file manifest* (what ships and
what must not) — read it, don't duplicate it here.

## The job

Produce an installer a teammate can run on a clean Windows machine and end up with a working
copy of the app: it launches, it can discover models, it can run a queue, it can schedule an
unattended run that fires with the app closed, and it can post that run's report to Slack
with their own credentials.

## Where we are

- ~~Version `1.4.0`.~~ **The app is at 1.12.0** — `frontend/package.json` and `installer.nsi`
  agree, and they are the two that matter. Bundle target is NSIS. The installer branding is
  already wired up: installer icon, header image, sidebar image.
- ~~The desktop shell was last built on 28 July.~~ It has been rebuilt many times since. Any
  change to the shell itself still needs `build_shell.bat`, which requires the app to be
  **closed** — that part has not changed and never will.
- ~~`PACKAGING.md` records that `build_windows.bat` is wrong today.~~ **`build_windows.bat` is
  the script that builds the shipping installer.** It bundles Python 3.12.10 and ships
  `environment_config.py`, `sync_popular_favorites.py`, `environments.json`, the per-environment
  catalogues and `_ui\` — it errors out if `_ui\` is missing. `PACKAGING.md` §2 still marks
  several of those "✗ MISSING"; that section is stale, and §3 of the same file records them as
  fixed. Trust the script.

## Rules of engagement

1. Explain the plan in plain English and get agreement before building anything.
2. Never package secrets. Slack credentials are per-user and live in a file that is
   gitignored and never returned by the app's own API. The browser profile holds a live
   signed-in session — it is not shippable either.
3. Ship a copy that starts **clean**: no run logs, no run history, no schedules, no cached
   thumbnails, no pending confirmations, no leftover queue files.
4. Ship all of the curated upload media and the reference images. Every one of those files
   exists because it fixes a specific rejection from the site — a copy without them fails
   models for no visible reason.

## NEW since the last packaging plan — the scheduler changes everything about install paths

These are the traps that did not exist when `PACKAGING.md` was written. Get them wrong and
scheduled runs silently do nothing, which is the worst possible failure mode for a feature
nobody is watching.

1. **A registered Windows task bakes in absolute paths** — the Python executable, the runner
   script, and the working directory. A task registered from a development folder points at
   that folder forever. Consequences to handle:
   - An installed copy must register its **own** tasks from its own location.
   - If someone has both a development copy and an installed copy, they will fight over the
     same task names. Decide deliberately: either namespace the task names per install, or
     document that only one copy may hold schedules.
   - Moving or renaming the install folder breaks every existing task. The app already
     reconciles saved schedules against registered tasks at startup, so a first launch after
     a move should repair them — verify that it actually does.
2. **The task runner looks for a bundled Python first** (a `python\pythonw.exe` inside the
   app folder) and falls back to whatever is running it. If the bundle ships its own Python,
   confirm the scheduled task points at the bundled one, not at whatever happened to be on
   the build machine's PATH.
3. **Uninstall must remove the registered tasks.** Otherwise the uninstaller leaves scheduled
   tasks firing at a folder that no longer exists — invisible, recurring, and confusing.
   ~~There is nothing in the NSIS config for this today.~~ **Done** — `installer.nsi` has an
   `Uninstall` section that removes them, with a comment explaining why it does not use
   `schtasks /Delete /TN "OTOY Automation\*"` (it looks like it works and does not).
4. **The scheduled run needs a real console window, hidden.** The browser driver will not
   start without one. If packaging changes how the child process is launched, that behaviour
   has to survive — it is the difference between a scheduled run working and doing nothing.
5. **Run history is recovered from the run logs** when a schedule has no record. Logs are
   runtime files and must not ship; a fresh install simply has no history, which is correct.

## Also new

- **Slack setup is a per-user first-run step**, not a build step. The installer should not
  contain a token, and the app should make it obvious how a new user enters their own. Known
  traps worth putting in front of a new user: a token pasted with its variable name still
  attached will not work, reinstalling the Slack app does **not** issue a new token, and
  "channel not found" usually means the bot has not been invited rather than a typo.
- **The test suites are development-only.** Do not ship them. Do keep them in the repo.
- The app is expected to run on an ordinary 8 GB work laptop with no special graphics
  hardware. Nothing in the packaging should assume otherwise.

## Steps

1. Agree the approach with the owner (`PACKAGING.md` section 4 flags this as needing a
   decision plus a build/test cycle — mainly: does the bundle carry its own Python).
2. Fix the packaging script against the manifest in `PACKAGING.md`, including every Python
   file the app actually reads. Missing files were the known defect.
3. Add task removal to the uninstaller.
4. Close the app. Build the shell, then the installer.
5. Install on a clean path — ideally a different machine or a fresh user account, and
   deliberately **not** the development folder, so the absolute-path traps above are actually
   exercised.

## Verification checklist — install, don't just build

Run these on the installed copy, not the development one:

- [ ] It launches, the theme is right in both light and dark, and the tray button works.
- [ ] Model discovery runs and produces a catalog.
- [ ] A short queue runs end to end and the completion popup appears.
- [ ] The curated media uploads work — pick a model that needs a face, a body, and audio.
- [ ] **Schedule a run two minutes out, then close the app entirely.** It must fire, minimise
      to tray, complete, and post to Slack.
- [ ] Schedule a repeating run, let it fire twice, and confirm the calendar shows both days
      as having run — not just the latest.
- [ ] Interfere with it on purpose: click Create by hand in the automation's own window
      mid-run. The run must carry on and still produce its summary and Slack report.
- [ ] Slack: a brand-new user can enter their own credentials and send a test message.
- [ ] Uninstall. Then confirm **no scheduled tasks remain** and nothing fires afterwards.
- [ ] Reinstall over the top and confirm existing schedules still fire from the new location.

## Updated 2026-07-31 — what changed since this plan was written

**Both Slack leftovers are DONE** (user-confirmed): the bot avatar is uploaded and reports go to
the team channel. Its config file was last written 2026-07-29 and holds only a bot token and a
channel id — per-user runtime state, gitignored, and it must NOT ship.

**The uninstaller still has no task removal, and there are no NSIS hook scripts at all** — the
nsis folder contains only `header.bmp` and `sidebar.bmp`. This is step 3, and it is the one
outstanding item with a real consequence: uninstalling currently leaves Windows scheduled tasks
behind that will fire and try to launch an app that is no longer installed. Verified today by
looking, not assumed.

**Do NOT ship `Launch OTOY Automation.vbs` or the Desktop shortcut.** They were made today for
launching the dev copy by hand and from a Stream Deck, and they hardcode the developer's own
project folder. On any other machine or install path they would fail or launch the wrong copy.
The installer makes its own shortcuts — this is a development convenience only, and it is exactly
the absolute-path trap this plan already warns about, so it belongs on the exclusion list rather
than left to judgement.

**The shell now REPLACES a leaked server instead of adopting one** (unless a run, discovery or
sync is genuinely in progress — checked over `/api/status`, failing closed). This matters for the
installed copy too: adopting a stale server meant the window could be backed by a previous
session's engine code with nothing on screen saying so. Nothing to do at package time, but if an
installed copy ever seems to run old behaviour after an update, look here first.

**Three dead scripts were removed** (the pre-Tauri PyInstaller launcher and two one-off overnight
rescan babysitters). The packager only ever mentioned the launcher in a comment, so the manifest
needs no change — confirmed by reading `build_windows.bat` directly. `overnight_training.py` and
`overnight_active_backup.json` are NOT dead and must keep shipping: that json is the user's
active-queue restore point.

**The regression net is well over a hundred suites in `tests/`** — it was 17 when this line was written. Deliberately not a precise figure: a number here goes stale the next time anybody adds a test, and a doc that is wrong every other week gets ignored rather than corrected. `python -X utf8 tests/run_all.py` prints the real one. Still development-only — do not ship, do keep
in the repo. The rule that a test must never leave a Windows scheduled task behind still holds.

**Add to the verification checklist** — both were real failures found today:

- [ ] On the installed copy, confirm a voice model (AI Avatar single-text is the reference case)
      submits with a LONG spoken text field. Three separate code paths can write that box, so the
      installed copy needs all three present.
- [ ] Close the installed app and confirm no orphaned server process is left holding port 8765.
      Closing the dev shell left one behind today, which is why a restart attempt failed.
