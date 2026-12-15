@echo off
rem Double-click this file on Windows to sign in to YouTube again (no typing needed).
rem Needs Python 3 from python.org (tick "Add python.exe to PATH" in its installer).
cd /d "%~dp0\.."
where python >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Install it from https://www.python.org/downloads/ then double-click this file again.
  pause
  exit /b 1
)
echo Installing the Google libraries...
python -m pip install -q -r pipeline\requirements-publish.txt
if errorlevel 1 ( echo Install failed. & pause & exit /b 1 )
echo.
echo A browser window opens. Pick the Google account that owns @stocksimple-n7h and, if asked, that channel.
python pipeline\publish.py --auth
if errorlevel 1 ( echo Sign-in failed. & pause & exit /b 1 )
echo.
echo Checking which channel you signed in to...
python pipeline\publish.py --whoami
echo.
echo If it says it matches, open token-youtube.json in Notepad, copy everything, and paste it into the
echo GitHub secret YOUTUBE_TOKEN_JSON (repo Settings, Secrets and variables, Actions).
pause
