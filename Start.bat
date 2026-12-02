@echo off
setlocal
cd /d "%~dp0"
set "REPORT_PYTHON=python"
if exist ".venv\Scripts\python.exe" set "REPORT_PYTHON=.venv\Scripts\python.exe"
"%REPORT_PYTHON%" -m streamlit run app.py --server.address 127.0.0.1 --server.headless false --browser.gatherUsageStats false
if errorlevel 1 pause
