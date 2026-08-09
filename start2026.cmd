@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "START2026_ROOT=%~dp0"
set "START2026_SCRIPT=%~dp0tools\start2026.ps1"
set "START2026_INTERACTIVE=0"
if "%~1"=="" set "START2026_INTERACTIVE=1"

title 九章智研 - 服务控制台

if not exist "%START2026_SCRIPT%" (
    echo [错误] 未找到服务控制脚本：%START2026_SCRIPT%
    set "START2026_EXIT_CODE=2"
    goto :finish
)

where powershell.exe >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 Windows PowerShell。
    set "START2026_EXIT_CODE=3"
    goto :finish
)

pushd "%START2026_ROOT%" >nul 2>nul
if errorlevel 1 (
    echo [错误] 无法进入项目目录：%START2026_ROOT%
    set "START2026_EXIT_CODE=4"
    goto :finish
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%START2026_SCRIPT%" %*
set "START2026_EXIT_CODE=%ERRORLEVEL%"
popd >nul

:finish
if not defined START2026_EXIT_CODE set "START2026_EXIT_CODE=1"
if not "%START2026_EXIT_CODE%"=="0" (
    echo.
    echo [start2026] 执行失败，退出码：%START2026_EXIT_CODE%
    if "%START2026_INTERACTIVE%"=="1" pause
)

endlocal & exit /b %START2026_EXIT_CODE%
