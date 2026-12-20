@echo off
rem Starts the Spotter server and opens the control room in the browser (double-click or desktop shortcut).
title Spotter HUD
cd /d "%~dp0"
rem One block, because cmd reads it completely first: git pull may replace this very file.
(
  git pull --ff-only -q >nul 2>nul
  cd server
  start "Spotter Server" cmd /k py -3 server.py --open
  exit /b
)
