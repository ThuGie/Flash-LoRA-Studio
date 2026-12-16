@echo off
cd /d "%~dp0"
if not exist ".studio\Scripts\python.exe" (echo Run Setup.bat first. & pause & exit /b 1)
echo Flash Studio   http://127.0.0.1:7867/
.studio\Scripts\python.exe -X utf8 studio\server.py
if errorlevel 1 pause
