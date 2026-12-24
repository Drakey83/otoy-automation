@echo off
echo ============================================
echo   OTOY Automation  -  Build UI
echo ============================================
echo.
cd /d "%~dp0"

REM This builds ONLY the React UI and deploys it to _ui\, which is what the
REM Tauri shell window loads live from the local server
REM (http://127.0.0.1:8765/_ui/index.html). For everyday UI changes this is all
REM you need: rebuild here, then just reload the window (no native rebuild).
REM
REM To rebuild the native Tauri shell exe itself (only needed when the Rust
REM shell under frontend\src-tauri\ changes, e.g. main.rs), run build_shell.bat.

echo [1/2] Building React app...
cd frontend
call npm run build
if ERRORLEVEL 1 (
    echo.
    echo ERROR: React build failed. Check output above.
    pause
    exit /b 1
)

echo.
echo [2/2] Deploying to _ui\...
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
echo   UI build complete. Run run.bat to launch.
echo   (Changed the native shell? run build_shell.bat)
echo ============================================
echo.
