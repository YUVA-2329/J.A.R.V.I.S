@echo off
cd /d "%~dp0"
if not exist JARVIS.exe (
  echo JARVIS.exe is missing. Extract the whole ZIP first.
  pause
  exit /b 1
)
start "" "%~dp0JARVIS.exe" --background
