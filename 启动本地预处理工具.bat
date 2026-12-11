@echo off
setlocal
chcp 65001 >nul
rem 把视频文件拖到这个文件上，或者双击后按提示操作。
set "ROOT=%~dp0"

where uv >nul 2>nul
if errorlevel 1 (
  echo 需要先安装 uv：在 PowerShell 里运行
  echo   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 ^| iex"
  echo 装好后重新打开这个文件。
  pause
  exit /b 1
)

if "%~1"=="" (
  uv run --project "%ROOT%." --package zhishe-preprocessor zhishe start
) else (
  uv run --project "%ROOT%." --package zhishe-preprocessor zhishe start "%~1"
)
set "EXIT_CODE=%errorlevel%"
echo.
pause
exit /b %EXIT_CODE%
