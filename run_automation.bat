@echo off
rem %~dp0 = this script's own directory — portable, no hardcoded user path
cd /d "%~dp0"
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
py -X utf8 otoy_automation.py >> console_log.txt 2>> console_err.txt
