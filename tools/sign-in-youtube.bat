@echo off
rem Double-click this file on Windows to sign in to YouTube again.
rem Needs Python 3 from python.org. It looks for it in the usual places.
setlocal
cd /d "%~dp0\.."
set "PY="

py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY (
  for %%P in (python.exe) do if not "%%~$PATH:P"=="" (
    python -c "import sys; sys.exit(0 if sys.version_info[0]==3 else 1)" >nul 2>nul && set "PY=python"
  )
)
if not defined PY (
  for /d %%D in ("%LocalAppData%\Programs\Python\Python3*" "%ProgramFiles%\Python3*" "%ProgramFiles(x86)%\Python3*") do (
    if exist "%%~D\python.exe" if not defined PY set "PY="%%~D\python.exe""
  )
)
if not defined PY (
  echo Could not find Python 3. Install it from https://www.python.org/downloads/
  echo then CLOSE this window and double-click this file again.
  echo If you already installed it, send Claude a screenshot of this window.
  pause
  exit /b 1
)
echo Using: %PY%
%PY% --version

echo Installing the Google libraries...
%PY% -m pip install -q -r pipeline\requirements-publish.txt
if errorlevel 1 (
  echo.
  echo The install failed. Send Claude a screenshot of this window.
  pause
  exit /b 1
)
echo.
echo A browser window opens. Pick the Google account that owns @stocksimple-n7h and, if asked, that channel.
%PY% pipeline\publish.py --auth
if errorlevel 1 ( echo Sign-in failed. & pause & exit /b 1 )
echo.
echo Checking which channel you signed in to...
%PY% pipeline\publish.py --whoami
echo.
echo If it says it matches, open token-youtube.json in Notepad, copy everything, and paste it into the
echo GitHub secret YOUTUBE_TOKEN_JSON (repo Settings, Secrets and variables, Actions).
pause
