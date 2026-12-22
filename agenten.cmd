@echo off
rem Shows what the agents (night training and watchdog) are doing. Closing the window stops nothing.
title Spotter Agenten
cd /d "%~dp0"
set PYTHONUTF8=1
py -3 tools\agents.py
