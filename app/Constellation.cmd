@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tools\launch.py %*
) else (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>&1
    if errorlevel 1 (
        py -3 tools\launch.py %*
    ) else (
        python tools\launch.py %*
    )
)
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo See the short message above, or .local\launcher.log for details.
echo First launch needs Python 3.11+ available as python or py.
pause
exit /b 1
