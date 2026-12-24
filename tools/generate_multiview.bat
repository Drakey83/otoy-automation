@echo off
echo ============================================
echo   Generate Multi-View Reference Images
echo ============================================
echo.
echo Phase 1: Front views with SDXL-Turbo (~1 min)
echo Phase 2: Angle views with Zero123++ (~20-30 min)
echo         (downloads ~6GB on first run, cached after)
echo.
echo DO NOT close this window while it is running.
echo.

cd /d "%~dp0"

sd_env\Scripts\python.exe generate_multiview_sets.py

echo.
echo ============================================
if %ERRORLEVEL% NEQ 0 (
    echo   ERROR - see output above for details
) else (
    echo   Done! Images saved to reference_images/
)
echo ============================================
echo.
pause
