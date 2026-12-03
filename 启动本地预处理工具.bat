@echo off
setlocal
chcp 65001 >nul

set "ROOT=%~dp0"
set "LAUNCHER=%ROOT%preprocessor\launcher.py"

if not exist "%LAUNCHER%" (
  echo [zhishe] launcher not found: %LAUNCHER%
  pause
  exit /b 1
)

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 "%LAUNCHER%"
  set "EXIT_CODE=%errorlevel%"
  goto end
)

where python >nul 2>nul
if %errorlevel%==0 (
  python "%LAUNCHER%"
  set "EXIT_CODE=%errorlevel%"
  goto end
)

echo [zhishe] Python 3 is required. Please install Python and make sure "py" or "python" is available.
set "EXIT_CODE=1"

:end
echo.
pause
exit /b %EXIT_CODE%
