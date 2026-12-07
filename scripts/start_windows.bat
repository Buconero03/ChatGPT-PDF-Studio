@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo Creating Python virtual environment...
  py -3 -m venv ".venv" || goto error
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto error
)
if "%PCE_HOME%"=="" set "PCE_HOME=%CD%\pce_data"
echo Files will be stored in: %PCE_HOME%
".venv\Scripts\python.exe" -m pce --data "%PCE_HOME%" serve --idle-seconds 600
goto end
:error
echo Startup failed. Install Python 3.11+ and rerun.
pause
:end
endlocal
