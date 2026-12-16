@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (echo Run Setup.bat first. & goto fail)
.venv\Scripts\python -X utf8 -c "import sys;sys.path.insert(0,'trainer-v4');from backend import scores;scores.fetch()" || goto fail
echo Score model installed.
if not defined STUDIO_UNATTENDED pause
exit /b 0
:fail
if not defined STUDIO_UNATTENDED pause
exit /b 1
