@echo off
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3
if not exist .venv\Scripts\python.exe %PY% -m venv .venv
if not exist .venv\Scripts\python.exe (
  echo Python was not found. Please do step 1 in READ ME FIRST.txt, then try again.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo The setup did not finish. Check your internet connection and try again.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m streamlit run app.py --server.address localhost --server.maxUploadSize 10 --browser.gatherUsageStats false --client.toolbarMode viewer
pause
