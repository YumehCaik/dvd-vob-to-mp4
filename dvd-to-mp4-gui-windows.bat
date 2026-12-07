@echo off
REM DVD/VOB to MP4 GUI (Windows)
REM Requires: Python 3 installed, and ffmpeg available (in PATH or next to this file)
cd /d "%~dp0"
python dvd-to-mp4-gui.py
if errorlevel 1 (
  echo.
  echo If this failed, install Python 3 and ffmpeg, then try again.
  pause
)
