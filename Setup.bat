@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>nul || (echo Install uv first. See README.md & goto fail)
where git >nul 2>nul || (echo Install Git first. See README.md & goto fail)
where nvidia-smi >nul 2>nul || (echo NVIDIA driver missing. & goto fail)
set HF_HUB_DISABLE_XET=1
set HF_HUB_DOWNLOAD_TIMEOUT=300
set UV_HTTP_TIMEOUT=300
if not exist ".venv\Scripts\python.exe" (uv venv --python 3.10 .venv || goto fail)
if not exist ".infer\Scripts\python.exe" (uv venv --python 3.12 .infer || goto fail)
if not exist ".studio\Scripts\python.exe" (uv venv --python 3.12 .studio || goto fail)
.venv\Scripts\python -X utf8 scripts\runtime.py || goto fail
uv pip install --python .studio -r configs\studio.lock || goto fail
uv pip install --python .venv -r configs\train.lock --extra-index-url https://download.pytorch.org/whl/cu126 --index-strategy unsafe-best-match || goto fail
uv pip install --python .infer -r configs\infer.lock --extra-index-url https://download.pytorch.org/whl/cu126 --index-strategy unsafe-best-match || goto fail
.venv\Scripts\python -X utf8 scripts\fetch.py || goto fail
.venv\Scripts\python -X utf8 scripts\fetch_tokenizers.py || goto fail
.venv\Scripts\python -X utf8 scripts\doctor.py || goto fail
echo Ready. Double-click Flash_Studio.bat.
if not defined STUDIO_UNATTENDED pause
exit /b 0
:fail
echo Setup stopped. Fix the issue above and run Setup.bat again.
if not defined STUDIO_UNATTENDED pause
exit /b 1
