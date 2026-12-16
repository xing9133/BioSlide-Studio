@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 exit /b 1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
echo BioSlide Studio - Windows portable build
echo First build requires Internet access and may take several minutes.
if exist ".venv-build\Scripts\python.exe" goto build
python -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if not errorlevel 1 goto python
py -3 -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if errorlevel 1 goto missing
py -3 -m venv .venv-build
goto ready
:python
python -m venv .venv-build
:ready
if errorlevel 1 goto failed
:build
".venv-build\Scripts\python.exe" -u scripts\build_windows.py
if errorlevel 1 goto failed
echo.
echo SUCCESS. New EXE and ZIP paths are listed above.
echo The latest paths are also saved in dist\last-build.txt
if /i "%~1"=="--no-pause" exit /b 0
pause
exit /b 0
:missing
echo ERROR: Install 64-bit Python 3.11 or newer and enable Add Python to PATH.
goto failed
:failed
echo.
echo BUILD FAILED. See build-windows.log for details if available.
if /i "%~1"=="--no-pause" exit /b 1
pause
exit /b 1
