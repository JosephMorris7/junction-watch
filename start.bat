@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Creating the Python environment...
  py -3.13 -m venv .venv || goto :error
)
if not exist ".venv\installed.ok" (
  echo Installing packages. This happens once and takes several minutes.
  ".venv\Scripts\python.exe" -m pip install torch==2.15.0 torchvision==0.29.2 || goto :error
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :error
  echo ok> ".venv\installed.ok"
)
if not exist "models\clip_b32_datacomp.ts" ".venv\Scripts\python.exe" -m server.ambulance
set "APP_PASSWORD="
set /p "APP_PASSWORD=Choose a dashboard password for this session: "
if not defined APP_PASSWORD goto :error
echo.
echo Open http://127.0.0.1:8000   Username: officer
echo Keep this window open. Press Ctrl+C to stop.
echo.
".venv\Scripts\python.exe" -m uvicorn server.main:app --host 127.0.0.1 --port 8000
pause
exit /b
:error
echo.
echo Could not start. Copy the messages above to get help.
pause
exit /b 1
