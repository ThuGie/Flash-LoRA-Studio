@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (echo Run Setup.bat first. & goto fail)
uv pip install --python .venv --target studio\roformer --no-deps audio-separator==0.49.1 beartype==0.23.1 einops==0.8.2 rotary-embedding-torch==0.6.5 || goto fail
.venv\Scripts\python -X utf8 scripts\roformer.py || goto fail
.venv\Scripts\python -X utf8 scripts\setup_analysis.py || goto fail
echo Audio tools installed.
if not defined STUDIO_UNATTENDED pause
exit /b 0
:fail
if not defined STUDIO_UNATTENDED pause
exit /b 1
