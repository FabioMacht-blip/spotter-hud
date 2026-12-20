@echo off
rem Starts the Spotter PC terminal: server and live view (double-click or desktop shortcut).
title Spotter HUD
cd /d "%~dp0"
rem Fetch the newest version first (skipped without internet).
git pull --ff-only -q >nul 2>nul
cd server
where wt >nul 2>nul
if %errorlevel%==0 (
  start "" wt -w new --title "Spotter Server" -d "%CD%" cmd /k py -3 server.py ; new-tab --title "Spotter Terminal" -d "%CD%" cmd /k "timeout /t 3 /nobreak >nul & py -3 monitor.py"
) else (
  start "Spotter Server" cmd /k py -3 server.py
  timeout /t 3 /nobreak >nul
  start "Spotter Terminal" cmd /k py -3 monitor.py
)
