@echo off
echo ============================================
echo   OTOY Model Discovery
echo ============================================
echo.
echo This scans dev.example.com for all models and
echo their settings. A first FULL scan of 1,100+ models takes a few hours;
echo an incremental "new models only" pass is minutes.
echo Subsequent runs only scan NEW models.
echo.
echo Results saved to models_discovered.json
echo.

cd /d "%~dp0"
:: A run in progress owns a browser that is ALSO called chrome.exe. This used to
:: force-kill every chrome.exe on the machine, which meant starting a scan while a
:: run was going silently killed the run - and took your own Chrome windows with it.
if exist "%~dp0automation_running.flag" (
  echo A run is in progress. Stop it from the app first, then scan.
  echo Nothing was closed.
  pause
  exit /b 1
)
:: Close only the browser holding the discovery profile, matched on its command line,
:: so your own Chrome and any other automation browser are left alone.
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'chrome.exe' -and $_.CommandLine -like '*browser_profile*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 2 /nobreak >nul

py -3.12 discover_models.py

echo.
pause
