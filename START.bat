@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "UV_CACHE_DIR=%~dp0.runtime\cache"
set "UV_PYTHON_INSTALL_DIR=%~dp0.runtime\python"
set "UV_PYTHON_INSTALL_BIN=0"
set "UV_PYTHON_INSTALL_REGISTRY=0"
set "UV_UNMANAGED_INSTALL=%~dp0.runtime\uv"
set "HF_HOME=%~dp0models\hf"
set "UV=%~dp0.runtime\uv\uv.exe"

.venv\Scripts\python.exe -c "import faster_whisper" >nul 2>&1 && goto run

echo First time setup. Internet lagbe, kichu somoy nibe...
if not exist "%UV%" powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
if exist .venv rmdir /s /q .venv
"%UV%" venv --python 3.11 --managed-python .venv || goto fail
"%UV%" pip install --python .venv\Scripts\python.exe -r requirements.txt || goto fail

:run
.venv\Scripts\python.exe app.py
pause
exit /b
:fail
echo Setup failed. Internet check kore abar START.bat chalan.
pause
