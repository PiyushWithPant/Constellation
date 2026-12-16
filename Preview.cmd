@echo off
setlocal
cd /d "%~dp0"
title Constellation - Demo Preview
set "PREVIEW_PYTHON_ARGS="
if exist "app\.venv\Scripts\python.exe" (
    set "PREVIEW_PYTHON=app\.venv\Scripts\python.exe"
    goto run
)
if exist "..\.venv\Scripts\python.exe" (
    set "PREVIEW_PYTHON=..\.venv\Scripts\python.exe"
    goto run
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>&1
if errorlevel 1 (
    set "PREVIEW_PYTHON=py"
    set "PREVIEW_PYTHON_ARGS=-3"
) else (
    set "PREVIEW_PYTHON=python"
)

:run
"%PREVIEW_PYTHON%" %PREVIEW_PYTHON_ARGS% -B tools\serve.py --rebuild --open --auto-port %*
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo Preview could not start. See the error above.
echo Python 3.11+ is required. No installation or deployment was performed.
pause
exit /b 1
