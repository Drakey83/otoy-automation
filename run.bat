@echo off
echo ============================================
echo   OTOY Model Automation
echo ============================================
echo.

:: Change to the script directory (project root)
cd /d "%~dp0"

:: Kill any existing server on port 8765 so a fresh one can bind
echo Stopping any existing server on port 8765...
for /f "tokens=5" %%p in ('netstat -ano 2^>nul ^| findstr ":8765 "') do (
    taskkill /PID %%p /F >nul 2>&1
)
timeout /t 1 /nobreak >nul

:: Clear previous run log so the dashboard starts fresh
if exist run_log.json del run_log.json

:: Harmless leftover from the Electron era: VS Code injects ELECTRON_RUN_AS_NODE=1.
:: The Tauri shell ignores it, but clearing it costs nothing and avoids surprises.
set ELECTRON_RUN_AS_NODE=

:: Launch the native Tauri shell.  Its main.rs starts server.py with --no-browser,
:: waits for the server on :8765, then shows the window snapped to the right half of
:: the screen (the automation browser takes the left half).  Closing the window kills
:: the server process tree.
set "SHELL_EXE=frontend\src-tauri\target\release\otoy-automation-shell.exe"
if exist "%SHELL_EXE%" (
    echo Launching OTOY Automation...
    start "" "%SHELL_EXE%"
    echo App launched. Close the window to exit.
    echo.
    exit /b 0
)

:: NO NATIVE SHELL, SO SERVE IT IN A BROWSER INSTEAD.  This used to be a hard error, which
:: meant a fresh clone could not run the app at all: the exe is gitignored, needs the Rust
:: toolchain, and only build_shell.bat produces it.  The server opens the dashboard in the
:: default browser whenever --no-browser is absent, so everything except the native window
:: frame works exactly the same way.
echo Native window not built yet - opening in your browser instead.
echo   ^(Run build_shell.bat, and install Rust from rustup.rs, to get the real window.^)
echo.
python -X utf8 server.py
