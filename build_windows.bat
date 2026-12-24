@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo =========================================================
echo   OTOY Automation - Windows Alpha Build
echo =========================================================
echo.
echo This script will auto-install any missing build tools.
echo Internet access is required.
echo.

:: -- Auto-install prerequisites ------------------------------------------------

:: PyInstaller is NOT installed here any more (B44, 2026-09-10): it was pip-installed into the
:: SYSTEM Python on every build and never invoked - the PyInstaller launcher died in August.

:: NSIS (for single-file installer)
set NSIS=C:\Program Files (x86)\NSIS\makensis.exe
if not exist "%NSIS%" (
    echo [Setup] NSIS not found. Installing via winget - free, takes ~30 sec...
    winget install NSIS.NSIS --silent --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo       WARNING: winget install failed.
        echo       Install NSIS manually from https://nsis.sourceforge.io/ then re-run.
    ) else (
        echo       NSIS installed successfully.
    )
) else (
    echo [Setup] NSIS already installed.
)
:: Refresh path so NSIS is found even if just installed
set NSIS=C:\Program Files (x86)\NSIS\makensis.exe
echo.

:: -- Configuration -------------------------------------------------------------
set APP_NAME=OTOY-Automation
set PYTHON_VER=3.12.10
set PYTHON_EMBED_URL=https://www.python.org/ftp/python/%PYTHON_VER%/python-%PYTHON_VER%-embed-amd64.zip
set GET_PIP_URL=https://bootstrap.pypa.io/get-pip.py
set SRC=%~dp0
set BUILD=%~dp0_build_tmp
set DIST=%~dp0dist\%APP_NAME%

:: -- Refuse to build without the MASTER catalog --------------------------------
:: models_discovered.json is the master catalog. discover_models.py checks a model against
:: it to decide whether an expensive per-model scan is needed, and run_scan_pipeline.py
:: reads it to rebuild the requirements cheat sheet. Shipping without it means a fresh
:: install re-scans every model on every environment (hours, silently) and the cheat-sheet
:: rebuild fails on every discovery run while still reporting success — which is why that
:: file sat frozen for months.
::
:: Checked HERE, before anything is deleted or downloaded, so a missing file costs a second
:: rather than a full build. It is deliberately not in version control and the only way to
:: produce one is a full signed-in scan of Dev, so the message says exactly that.
if not exist "%SRC%models_discovered.json" (
    echo.
    echo ERROR: models_discovered.json is missing.
    echo        This is the MASTER model catalog. Without it a fresh install re-scans every
    echo        model on every environment, and the requirements cheat sheet silently never
    echo        rebuilds.
    echo        It is not in version control by design. Copy it from a machine that has one,
    echo        into: %SRC%
    echo.
    exit /b 1
)

:: EVERYTHING THAT WOULD END THE BUILD LATE IS CHECKED HERE, FIRST (B44, 2026-09-10). The _ui
:: folder, the shell exe, build_exclude.txt and the two tools\ scripts were each checked at the
:: step that needed them - after the download, the pip install and the browser fetch - so
:: forgetting build_shell.bat cost a full download-and-pip cycle before the build said so.
if not exist "%SRC%_ui" (
    echo ERROR: _ui\ missing - run build.bat first to build the React UI.
    exit /b 1
)
if not exist "%SRC%frontend\src-tauri\target\release\otoy-automation-shell.exe" (
    echo ERROR: the native shell exe is missing - run build_shell.bat first.
    exit /b 1
)
if not exist "%SRC%build_exclude.txt" (
    echo ERROR: build_exclude.txt is missing - without it the media scratch cache ships.
    exit /b 1
)
if not exist "%SRC%tools\verify_build_payload.py" (
    echo ERROR: tools\verify_build_payload.py is missing.
    exit /b 1
)
if not exist "%SRC%tools\write_install_lists.py" (
    echo ERROR: tools\write_install_lists.py is missing.
    exit /b 1
)

:: -- Clean previous build ------------------------------------------------------
echo [Clean] Removing previous build...
if exist "%BUILD%" rmdir /s /q "%BUILD%"
if exist "%DIST%"  rmdir /s /q "%DIST%"
mkdir "%BUILD%"
mkdir "%DIST%"
mkdir "%DIST%\python"

:: -- Step 1: Download + extract Python embeddable ------------------------------
echo.
echo [1/7] Downloading Python %PYTHON_VER% embeddable...
curl -L "%PYTHON_EMBED_URL%" -o "%BUILD%\python-embed.zip"
if errorlevel 1 (
    echo ERROR: Download failed. Check your internet connection.
    exit /b 1
)
:: tar, not Expand-Archive (B44): bsdtar ships with Windows 10+ and reads .zip; this skips a
:: PowerShell start-up and .NET extraction for an 11 MB archive.
if not exist "%DIST%\python" mkdir "%DIST%\python"
tar -xf "%BUILD%\python-embed.zip" -C "%DIST%\python"
if errorlevel 1 (
    echo ERROR: could not extract the Python archive.
    exit /b 1
)
echo       Done.

:: -- Step 2: Enable site-packages in embedded Python ---------------------------
echo.
echo [2/7] Configuring embedded Python...
:: Find the ._pth file (name varies with minor version, e.g. python311._pth)
for %%f in ("%DIST%\python\python3*._pth") do set PTH_FILE=%%f
if not defined PTH_FILE (
    echo ERROR: Could not find ._pth file in embedded Python.
    exit /b 1
)
:: Find the stdlib zip name (e.g. python312.zip - varies by version)
for %%f in ("%DIST%\python\python3*.zip") do set STDLIB_ZIP=%%~nxf
:: Write the new .pth: stdlib zip + current dir + PARENT dir (the install root,
:: where server.py and the local modules like environment_config.py live) +
:: site-packages + enable site module. The ".." line is essential: embedded
:: Python runs isolated and uses ONLY this ._pth for sys.path (it does NOT add
:: the launched script's own folder, and it ignores PYTHONPATH/PYTHONHOME), so
:: without ".." every "import environment_config" fails with ModuleNotFoundError
:: and the server never starts (window shows "127.0.0.1 refused to connect").
(
    echo !STDLIB_ZIP!
    echo .
    echo ..
    echo Lib\site-packages
    echo import site
) > "%PTH_FILE%"
mkdir "%DIST%\python\Lib\site-packages"
echo       Done: %PTH_FILE%

:: -- Step 3: Install pip into embedded Python -----------------------------------
echo.
echo [3/7] Installing pip into embedded Python...
curl -L "%GET_PIP_URL%" -o "%BUILD%\get-pip.py"
"%DIST%\python\python.exe" "%BUILD%\get-pip.py" --no-warn-script-location
if errorlevel 1 (
    echo ERROR: pip installation failed.
    exit /b 1
)
echo       Done.

:: -- Step 4: Install Python dependencies --------------------------------------
echo.
:: playwright ONLY (B44, 2026-09-10). pandas was installed into every build and nothing imports
:: it - the one `_pd.` in the repo is a ctypes DWORD. With numpy and its libs it was about
:: 128 MB of the bundled python folder (measured on the August dist); the installer saving is
:: an estimate until a build is run, which this change does not do.
echo [4/7] Installing playwright (this may take a few minutes)...
"%DIST%\python\python.exe" -m pip install playwright --no-warn-script-location
if errorlevel 1 (
    echo ERROR: pip install failed.
    exit /b 1
)
echo       Done.

:: -- Step 5: Download Playwright Chromium browser ------------------------------
echo.
echo [5/7] Downloading Playwright Chromium (~180 MB, please wait)...
set PLAYWRIGHT_BROWSERS_PATH=%DIST%\browsers
"%DIST%\python\python.exe" -m playwright install chromium
if errorlevel 1 (
    echo ERROR: playwright install chromium failed.
    exit /b 1
)
echo       Done.

:: KEEP the headless Chromium shell. It was previously deleted here "to save
:: ~112 MB" on the false assumption that the app always runs non-headless -- but
:: otoy_automation.py's background history watcher (the core did-it-start /
:: did-it-finish confirmation for EVERY model) launches with headless=True, which
:: needs exactly this chrome-headless-shell binary. Deleting it made every run in
:: the packaged build crash right after login (the watcher launch threw, tearing
:: the whole browser down) while the dev build worked fine (its shell lives in the
:: normal Playwright cache). The 112 MB is the cost of a working watcher.

:: -- Step 6: Copy application files --------------------------------------------
echo.
echo [6/7] Copying application files...

:: Python source files. environment_config.py is imported by ALL the others
:: (the app won't even start without it) and sync_popular_favorites.py backs the
:: "Sync Popular & Favorites" button + env-switch catch-up - both were missing.
::
:: Added 2026-07-31, and between them they are the WHOLE scheduling feature - every one
:: was missing, so an installed copy could register nothing, run nothing on a schedule,
:: report nothing to Slack, and had no tray. It would have started and looked completely
:: normal, which is exactly why this went unnoticed:
::   schedule_tasks.py  registers and REMOVES the Windows scheduled tasks
::   run_scheduled.py   the runner Task Scheduler launches when a schedule fires
::   slack_notify.py    posts the end-of-run report
::   tray_watch.py      the minimise-to-tray behaviour a scheduled run depends on
::   browser_session.py the shared cookie jar, so a sign-in covers both browser profiles
::   no_console.py      stops helper subprocesses flashing console windows
:: And claude_help.py beside it: the two routes a teammate connects their own Claude
::   through (the command line already on their machine, or their own key). Without it
::   an installed copy writes the rules-only write-up and nothing explains why.
:: And qa_report.py, added 2026-08-20: it writes the end-of-run failure write-up, the
::   text file the owner reviews and copies bugs out of. Caught by the packaging suite
::   the moment it was imported rather than after shipping, which is the fourth time
::   that check has earned its place.
:: It happened AGAIN with browser_session.py, and in the quietest possible way: the
:: import is wrapped in a try/except so a missing module degrades to the old behaviour
:: rather than crashing. The packaged app would have gone on asking for a second login
:: with nothing on screen to say why. If you add a module, add it here.
:: README.md ships too. A teammate who only receives the .exe otherwise has no
:: documentation at all - the docs lived only in the repo, which they do not have.
:: NOTE: no comments inside the for(...) list below - batch treats them as filenames.
for %%f in (
    server.py
    server_state.py
    server_runlog.py
    server_children.py
    server_routes_models.py
    server_routes_discovery.py
    server_routes_run.py
    server_scan.py
    otoy_automation.py
    oa_edit_round.py
    oa_text_banks.py
    oa_current_model.py
    oa_phase.py
    oa_model_knowledge.py
    oa_field_pairs.py
    oa_learning.py
    oa_cancel.py
    oa_navigation.py
    oa_media_pools.py
    oa_masks.py
    oa_tools.py
    oa_upload.py
    oa_verdicts.py
    oa_platform_picks.py
    oa_retired_pictures.py
    oa_widgets.py
    oa_profiles.py
    oa_dashboard.py
    oa_randomize.py
    oa_form_prefill.py
    oa_selfheal.py
    oa_slot_boundary.py
    scan_shared.py
    oa_form_fillers.py
    oa_text_fields.py
    oa_create.py
    oa_watcher.py
    oa_timing.py
    oa_ledger.py
    oa_windows.py
    open_generation.py
    discover_models.py
    sync_popular_favorites.py
    environment_config.py
    auto_trainer.py
    scan_models.py
    run_scan_pipeline.py
    record_model.py
    generate_image.py
    profile_classifier.py
    pipeline_zero123plus.py
    playwright_mcp_server.py
    schedule_tasks.py
    run_scheduled.py
    slack_notify.py
    tray_watch.py
    browser_session.py
    no_console.py
    login_overlay.py
    qa_report.py
    claude_help.py
    claude_chat.py
    claude_history.py
    report_hosting.py
    oa_selflearn.py
    oa_image_size.py
    oa_bug_clip.py
) do (
    if exist "%SRC%%%f" (
        copy /Y "%SRC%%%f" "%DIST%\%%f" >nul
        echo       Copied %%f
    )
)

:: Config + per-environment catalog/data files. The app reads the PER-ENV
:: catalogs via environment_config.models_file_path() (models_discovered_dev.json,
:: NOT the old single models_discovered.json), and needs environments.json for the
:: dev/betaprod/prod URLs + basic-auth flags.
for %%f in (
    environments.json
    models_discovered.json
    models_discovered_dev.json
    models_discovered_betaprod.json
    models_discovered_prod.json
    model_requirements.json
    model_hints.json
    model_hints_betaprod.json
    model_hints_prod.json
    learned_constraints.json
    model_costs.json
    model_costs_betaprod.json
    model_costs_prod.json
    model_schemas.json
    media_durations.json
    models_config.csv
    reference_prompts.json
    window_prefs.json
    browser_icon.ico
    README.md
    API.md
) do (
    if exist "%SRC%%%f" (
        copy /Y "%SRC%%%f" "%DIST%\%%f" >nul
        echo       Copied %%f
    )
)

:: Built React UI - server.py serves _ui\index.html. (The old dashboard.html /
:: storefront.html were the dead pre-React POC and are intentionally NOT shipped.)
:: THE BUILT INTERPRETER MUST BE ABLE TO IMPORT THE APP (D8, 2026-09-10). The ._pth above
:: decides sys.path and the payload loop above silently skips a missing file; a build that
:: passed both has shipped three times unable to import its own server. One import, from the
:: install root the ._pth points at, fails the build on the machine that made it.
set OTOY_NO_TASK_SYNC=1
"%DIST%\python\python.exe" -c "import sys; sys.argv.append('--no-browser'); import environment_config, server"
if errorlevel 1 (
    echo ERROR: the built interpreter cannot import the app - see the traceback above.
    exit /b 1
)
if exist "%SRC%_ui" (
    REM MIRROR, don't merge. xcopy only ever ADDS, so every build left the PREVIOUS
    REM build's bundle behind: vite names each bundle by content hash, so a new one
    REM never overwrites the old. Found index-CujVOznr.js still shipping alongside
    REM index-7DLYH_1Y.js — 375KB of dead weight, and worse, a second bundle that
    REM looks live to anyone debugging which code the app is actually running.
    REM build.bat already wipes its own _ui for exactly this reason; this is the
    REM same rule, applied where the installer's payload is assembled.
    REM
    REM REM, not ::, and that is not a style choice. Inside a parenthesised block cmd
    REM tries to read :: as a label and prints "The system cannot find the drive
    REM specified." for it — four of those landed in the middle of a build log, looking
    REM for all the world like the payload had failed to copy. It had not; the noise
    REM came from the comments explaining the copy.
    if exist "%DIST%\_ui" rmdir /s /q "%DIST%\_ui"
    xcopy /E /I /Y /Q "%SRC%_ui" "%DIST%\_ui" >nul
    REM Parens ESCAPED in the echo below. Inside a parenthesised if-block, an unescaped
    REM closing bracket ENDS the block, so this line closed the if early: the else branch
    REM then ran unconditionally and the build died with "_ui missing - run build.bat
    REM first" immediately after copying _ui fine. Which is also why this comment spells
    REM "bracket" out instead of typing one.
    echo       Copied _ui\ React frontend ^(stale bundles cleared first^)
) else (
    echo       ERROR: _ui\ missing - run build.bat first to build the React UI.
    exit /b 1
)

:: Reference images (8-angle sets for multi-view 3D slots - Hunyuan3d / Hyper3d).
:: xcopy /E = ALL subfolders + files, recursively.
if exist "%SRC%reference_images" (
    xcopy /E /I /Y /Q "%SRC%reference_images" "%DIST%\reference_images" >nul
    echo       Copied reference_images\
) else (
    echo       ERROR: reference_images\ missing at source. && exit /b 1
)

:: Local upload media the automation relies on. media_upload\ holds FIFTEEN sub-pools
:: on disk (see _MEDIA_DIR in oa_media_pools.py), of which the run engine reads twelve
:: by name:
::   images  videos  audio  videos_speech  audio_speech  Songs  images_face  images_body
::   images_garment  images_product  images_sketch  frame_pairs
:: SIX was the old number and it was wrong twice over: it undercounted the pools, and
:: the check thirty lines below already said ELEVEN, so this file disagreed with
:: itself. Counted from disk rather than copied from either.
:: xcopy /E copies ALL of them recursively - do not narrow this.
if exist "%SRC%media_upload" (
    REM /EXCLUDE TAKES AN UNQUOTED PATH. xcopy is alone among these tools in that: quote it
    REM and you get 'Can't read file: "…build_exclude.txt"' even though the file is right
    REM there — and xcopy then copies EVERYTHING anyway, so the exclusion silently did
    REM nothing and media_upload\_trimmed went into the installer — every clip the
    REM automation has ever cut, a folder that grows without limit. Nothing failed; the
    REM payload was just quietly bigger every build.
    REM
    REM %SRC% already ends in a backslash, so it joins directly with no separator.
    xcopy /E /I /Y /Q /EXCLUDE:%SRC%build_exclude.txt "%SRC%media_upload" "%DIST%\media_upload" >nul
    if errorlevel 1 (
        echo       ERROR: could not copy media_upload\ - the run pools would be missing.
        exit /b 1
    )
    echo       Copied media_upload\
) else (
    echo       ERROR: media_upload\ missing at source. && exit /b 1
)
:: THE SILHOUETTE MASKS, built once from the site's own segmentation (see
:: build_object_masks.py). Derived rather than curated, but they cost an hour of
:: generations to rebuild, so a fresh install ships with them rather than falling back
:: to drawn rectangles until somebody reruns the builder.
if exist "%SRC%_object_masks" (
    xcopy /E /I /Y /Q "%SRC%_object_masks" "%DIST%\_object_masks" >nul
    echo       Copied _object_masks\
)
mkdir "%DIST%\run_videos" 2>nul

:: -- VERIFY the assembled payload ----------------------------------------------
:: Moved out of this file and into tools\verify_build_payload.py, which reads the media
:: pool list out of otoy_automation.py's own source instead of repeating it here.
::
:: The hand-written loop this replaces asked the wrong question three ways: it listed SIX
:: pools when the run engine reads ELEVEN (frame_pairs, images_body, images_garment,
:: images_product and images_sketch were never checked at all); it accepted a folder
:: containing any file, so a pool holding only its README passed, as did reference_images
:: with all ten angle sets empty; and it only looked at the top level, so the pools whose
:: files live in per-set subfolders were judged on their loose files alone.
echo       Verifying the assembled payload...
REM "%SRC%." — the trailing dot matters. %SRC% is %~dp0, which ENDS IN A BACKSLASH, so
REM "%SRC%" closes as \" — an escaped quote — and the argument arrived as
REM C:\Users\...\otoy_automation" with a quote glued on the end. The verifier then could not
REM open the source file it reads the pool list out of and refused to verify anything, which
REM is the right behaviour and exactly why the whole build stopped here. A dot before the
REM quote makes it a normal path character and the path still resolves to the same folder.
python -X utf8 "%SRC%tools\verify_build_payload.py" "%DIST%" --source "%SRC%."
if errorlevel 1 (
    echo.
    echo ERROR: the assembled payload failed verification - see above. Not shipping it.
    exit /b 1
)

:: credentials.json - copy template but NOT sensitive auth data
if exist "%SRC%credentials.json" (
    echo       NOTE: credentials.json NOT copied - teammates must configure their own.
    echo       Enter it in the app: Environments ^> Development ^> Set login.
)

:: -- Step 7: Ship the native Tauri shell as the app entry ----------------------
:: The app window IS the Tauri shell (otoy-automation-shell.exe). Its main.rs
:: finds server.py beside it and now launches the BUNDLED python\python.exe when
:: present (this dist). The old PyInstaller launcher.py is dead (pre-Tauri) and
:: is NOT used. Build the shell first with build_shell.bat (bakes in the
:: bundled-python main.rs change).
echo.
echo [7/7] Bundling the native Tauri shell...
set SHELL_EXE=%SRC%frontend\src-tauri\target\release\otoy-automation-shell.exe
if not exist "%SHELL_EXE%" (
    echo ERROR: shell exe not found at "%SHELL_EXE%".
    echo        Run build_shell.bat first ^(it rebuilds the Tauri shell + React UI^).
    exit /b 1
)
copy /Y "%SHELL_EXE%" "%DIST%\%APP_NAME%.exe" >nul
echo       Copied %APP_NAME%.exe (Tauri shell)

:: credentials.json.example so teammates know the required format. Real
:: credentials.json / auth.json are secrets and are never bundled. Written with
:: redirect-prefixed echoes + a label instead of a nested parens block, so there
:: are no parentheses for cmd to misread.
if exist "%DIST%\credentials.json.example" goto :cred_done
>  "%DIST%\credentials.json.example" echo {
>> "%DIST%\credentials.json.example" echo   "basic_auth_username": "your-dev-username",
>> "%DIST%\credentials.json.example" echo   "basic_auth_password": "your-dev-password"
>> "%DIST%\credentials.json.example" echo }
echo       Wrote credentials.json.example
:cred_done
echo       Done.

:: -- Generate the installer's two lists ----------------------------------------
:: One source of truth for "what the uninstaller may delete" and "what the installer must not
:: overwrite". Both are derived from the payload that was actually assembled, so neither can
:: fall behind what is shipped — two hand-maintained copies would drift the first time the
:: payload changed, and that failure is silent and destroys user data.
::
:: Must run AFTER the exe is copied in (step 7) so the manifest includes it, and BEFORE NSIS,
:: which compiles the .nsh half into Setup.exe.
echo.
echo [Lists] Generating the install/uninstall manifests...
python -X utf8 "%SRC%tools\write_install_lists.py" "%DIST%" "%BUILD%\installer_lists.nsh"
if errorlevel 1 (
    echo.
    echo ERROR: could not generate the installer lists - not shipping a build whose
    echo        uninstaller would not know what it is allowed to delete.
    exit /b 1
)

:: -- Optional: Create NSIS installer ------------------------------------------
echo.
set NSIS=C:\Program Files (x86)\NSIS\makensis.exe
if exist "%NSIS%" (
    echo [Bonus] NSIS found - building installer...
    REM DELETE THE OLD ONE FIRST. If NSIS fails, the previous build's installer was left
    REM sitting in the output folder looking like the current one — ready to be handed to
    REM someone. Combined with the "BUILD COMPLETE" banner below printing regardless of the
    REM outcome, a failed installer step was indistinguishable from a successful one.
    REM REM, not ::, for the reason spelled out at the _ui copy above — and with NO
    REM parentheses in the text, for the reason spelled out there as well: a bare ^) inside
    REM a parenthesised block CLOSES it. Written with brackets in this comment, the else
    REM branch below ran on a build where NSIS had been found and worked perfectly, and
    REM printed "NSIS not found" straight after "Installer created".
    if exist "%SRC%dist\%APP_NAME%-Setup.exe" del /q "%SRC%dist\%APP_NAME%-Setup.exe"
    "%NSIS%" "%SRC%installer.nsi"
    if errorlevel 1 (
        echo.
        echo ERROR: NSIS failed - NO installer was produced. The dist folder is still
        echo        usable as a zip, but there is nothing to hand to anyone.
        exit /b 1
    )
    if not exist "%SRC%dist\%APP_NAME%-Setup.exe" (
        echo.
        echo ERROR: NSIS reported success but produced no installer file.
        exit /b 1
    )
    echo       Installer created: dist\%APP_NAME%-Setup.exe
) else (
    echo.
    echo ERROR: NSIS not found - no installer was created, so this build is NOT complete.
    echo        Install NSIS from https://nsis.sourceforge.io/ and re-run. Until 2026-09-10 this
    echo        path printed [Skip] and fell into the BUILD COMPLETE banner with exit code 0.
    exit /b 1
)

:: -- Done ----------------------------------------------------------------------
echo.
echo =========================================================
echo   BUILD COMPLETE
echo =========================================================
echo.
echo   App folder:  dist\%APP_NAME%\
echo   Launcher:    dist\%APP_NAME%\%APP_NAME%.exe
echo.
echo   To distribute:
echo     Option A (installer) - share dist\%APP_NAME%-Setup.exe
echo     Option B (zip)       - zip dist\%APP_NAME%\ and share
echo.
echo   Teammates must set up credentials.json and log in
echo   to dev.example.com on first run (browser will open automatically).
echo.
pause
