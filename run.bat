@echo off
cd /d %~dp0
if not exist .venv (
  echo First start: installing packages, this takes a few minutes...
  py -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
if not exist .env copy .env.example .env
.venv\Scripts\python -u -m heagent.app.server
echo.
echo ==== The app stopped. Copy the text above and send it to Claude. ====
pause
