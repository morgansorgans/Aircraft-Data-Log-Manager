@echo off
rem Runs the app from source, for PCs where Smart App Control blocks the unsigned .exe.
rem First run: installs Python if needed, then the libraries. Later runs just start the app.
rem Plain batch and Windows' own tools only, so nothing unsigned runs before Python does.
setlocal EnableExtensions DisableDelayedExpansion
title Aircraft Data Log Manager

set "APP=%~dp0"
set "HOME_DIR=%LOCALAPPDATA%\AircraftLogManager"
set "VENV=%HOME_DIR%\venv"
set "DONE=%VENV%\installed-requirements.txt"
set "PY_SERIES=3.14"
set "PY_FULL=3.14.11"
set "PY_DIR=%LOCALAPPDATA%\Programs\Python\Python314"

if not exist "%APP%packaging\run_app.pyw" goto not_extracted

rem Set up again if the libraries changed, or if the Python the venv was made from is gone.
if not exist "%VENV%\Scripts\pythonw.exe" goto setup
fc /b "%APP%requirements.txt" "%DONE%" >nul 2>nul
if errorlevel 1 goto setup
"%VENV%\Scripts\python.exe" -c "pass" >nul 2>nul
if errorlevel 1 goto setup

:run
if "%~1"=="--self-test" goto self_test
rem One line, because an update may replace this file as soon as Python starts.
start "" "%VENV%\Scripts\pythonw.exe" "%APP%packaging\run_app.pyw" %* & exit /b 0

:self_test
"%VENV%\Scripts\python.exe" "%APP%packaging\run_app.pyw" --self-test
exit /b %ERRORLEVEL%

:setup
echo.
echo  Setting up Aircraft Data Log Manager. This only happens once and takes a few minutes.
echo.
call :find_python
if defined PY goto have_python

echo  [1/3] Installing Python %PY_SERIES% from python.org...
where winget >nul 2>nul
if errorlevel 1 goto download_python
winget install --exact --id Python.Python.%PY_SERIES% --source winget --scope user --silent --custom "Include_launcher=0" --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto have_python
echo  winget could not install it, so downloading the installer instead.

:download_python
set "INSTALLER=%TEMP%\python-%PY_FULL%-amd64.exe"
curl.exe -fL --retry 3 -o "%INSTALLER%" "https://www.python.org/ftp/python/%PY_FULL%/python-%PY_FULL%-amd64.exe"
if errorlevel 1 goto python_failed
start "" /wait "%INSTALLER%" /passive InstallAllUsers=0 Include_launcher=0 Include_test=0
del "%INSTALLER%" >nul 2>nul
call :find_python
if not defined PY goto python_failed

:have_python
echo  [1/3] Python is ready.
echo  [2/3] Preparing a private folder for the app's libraries...
%PY% -m venv --clear "%VENV%"
if errorlevel 1 goto setup_failed
echo  [3/3] Downloading the libraries, about 300 MB...
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: -r "%APP%requirements.txt"
if errorlevel 1 goto setup_failed
echo.
echo  Checking that Windows lets the libraries load...
"%VENV%\Scripts\python.exe" "%APP%packaging\check_libraries.py"
if errorlevel 2 goto blocked
if errorlevel 1 pause
copy /y "%APP%requirements.txt" "%DONE%" >nul
echo  Done. Starting the app...
goto run

rem Sets PY to a 64-bit Python 3.12 to 3.14. Skips the Microsoft Store's Python, which
rem redirects files written to AppData.
:find_python
set "PY="
set "CHECK=import sys; sys.exit(not ((3,12) <= sys.version_info[:2] <= (3,14) and sys.maxsize > 2**32 and 'WindowsApps' not in sys.base_prefix))"
for %%P in ("%PY_DIR%\python.exe" "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%ProgramFiles%\Python314\python.exe" "%ProgramFiles%\Python313\python.exe" "%ProgramFiles%\Python312\python.exe") do if not defined PY if exist %%P call :try_python %%P
for %%V in (3.14 3.13 3.12) do if not defined PY call :try_python py -%%V
if not defined PY call :try_python python
exit /b 0

:try_python
%* -c "%CHECK%" >nul 2>nul
if not errorlevel 1 set PY=%*
exit /b 0

:not_extracted
echo.
echo  The app's files are missing. Right-click the downloaded zip, choose "Extract All...",
echo  then run this file from the extracted folder.
goto failed

:python_failed
echo.
echo  Python could not be installed. Install Python %PY_SERIES% (64-bit) from
echo  https://www.python.org/downloads/windows/ and run this file again.
goto failed

:blocked
echo.
echo  Windows blocked a library that the app can't start without (see above).
goto failed

:setup_failed
echo.
echo  Setup did not finish (see the message above). Check your internet connection
echo  and run this file again.

:failed
echo.
pause
exit /b 1
