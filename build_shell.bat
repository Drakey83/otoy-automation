@echo off
echo ============================================
echo   OTOY Automation  -  Build Native Shell (Tauri)
echo ============================================
echo.
cd /d "%~dp0"

REM Rebuilds the native Tauri desktop shell exe. Only needed when the Rust
REM shell under frontend\src-tauri\ changes (e.g. main.rs) - NOT for everyday
REM React UI edits (use build.bat for those; the shell loads the UI live from
REM the local server, so a UI change never requires a native rebuild).
REM
REM --no-bundle skips the slow NSIS installer step and just produces the
REM runnable exe. tauri build also re-runs "npm run build" (its
REM beforeBuildCommand) to refresh frontend\dist first; we then redeploy _ui\
REM so the app is immediately runnable after this script.

REM Ensure Cargo/Rust is on PATH (rustup installs it here) even if this
REM console didn't inherit it.
set "PATH=%USERPROFILE%\.cargo\bin;%PATH%"

echo [1/2] Building Tauri shell (this also rebuilds the React UI)...
cd frontend
call npx tauri build --no-bundle
REM Judge success by the EXE, not by ERRORLEVEL. `call npx …` came back non-zero
REM after a build that had plainly succeeded ("Built application at: …"), so this
REM branch fired, printed the Rust-toolchain error, and skipped the _ui deploy
REM below — leaving a stale UI behind with no sign that anything was wrong.
if exist "src-tauri\target\release\otoy-automation-shell.exe" goto :shell_ok
echo.
echo ERROR: Tauri shell build failed. Check output above.
echo ^(Need the Rust toolchain? Install from https://rustup.rs^)
pause
exit /b 1

:shell_ok
echo.
echo [2/2] Deploying refreshed UI to _ui\...
cd ..
if exist _ui\ rmdir /s /q _ui
xcopy /E /I /Q frontend\dist _ui
if ERRORLEVEL 1 (
    echo.
    echo ERROR: Deploy failed.
    pause
    exit /b 1
)

echo.
echo ============================================
echo   Shell built:
echo   frontend\src-tauri\target\release\otoy-automation-shell.exe
echo   Run run.bat to launch.
echo ============================================
echo.
