@echo off
REM One-time setup: makes a private Python folder (.venv) here and installs the packages in requirements.txt.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version || (echo Python is not installed. Get Python 3.10 or newer from https://www.python.org/downloads/ and tick "Add python.exe to PATH". & pause & exit /b 1)
%PY% -m venv .venv || (echo Could not make the .venv folder. & pause & exit /b 1)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements-local.txt || (echo Installing the packages failed. See the messages above. & pause & exit /b 1)
echo.
echo Setup finished. Double-click start_dashboard.bat to open the dashboard.
pause
