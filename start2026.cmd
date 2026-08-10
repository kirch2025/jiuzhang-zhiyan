@echo off
setlocal EnableExtensions DisableDelayedExpansion

for /f "tokens=2 delims=:" %%A in ('chcp') do set "START2026_ORIGINAL_CODEPAGE=%%A"
for /f "tokens=*" %%A in ("%START2026_ORIGINAL_CODEPAGE%") do set "START2026_ORIGINAL_CODEPAGE=%%A"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "START2026_ROOT=%~dp0"
set "START2026_SCRIPT=%~dp0tools\start2026.ps1"
set "START2026_INTERACTIVE=0"
if "%~1"=="" set "START2026_INTERACTIVE=1"
set "START2026_ACTION=%~1"
set "START2026_TAIL=%~2"

if not "%~3"=="" (
    echo [错误] 参数过多。请执行 start2026.cmd help 查看用法。
    set "START2026_EXIT_CODE=5"
    goto :finish
)

if /i "%START2026_ACTION%"=="up" set "START2026_ACTION=start"
if /i "%START2026_ACTION%"=="down" set "START2026_ACTION=stop"
if /i "%START2026_ACTION%"=="ps" set "START2026_ACTION=status"
if /i "%START2026_ACTION%"=="tail" set "START2026_ACTION=logs"
if /i "%START2026_ACTION%"=="diag" set "START2026_ACTION=doctor"
if /i "%START2026_ACTION%"=="-h" set "START2026_ACTION=help"
if /i "%START2026_ACTION%"=="--help" set "START2026_ACTION=help"
if /i "%START2026_ACTION%"=="/?" set "START2026_ACTION=help"

if not defined START2026_ACTION set "START2026_ACTION=menu"

if defined START2026_TAIL if /i not "%START2026_ACTION%"=="logs" (
    echo [错误] 第二个参数只用于 logs，例如：start2026.cmd logs 80
    set "START2026_EXIT_CODE=6"
    goto :finish
)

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

if defined START2026_TAIL (
    powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%START2026_SCRIPT%" "%START2026_ACTION%" "%START2026_TAIL%"
) else (
    powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%START2026_SCRIPT%" "%START2026_ACTION%"
)
set "START2026_EXIT_CODE=%ERRORLEVEL%"
popd >nul

:finish
if not defined START2026_EXIT_CODE set "START2026_EXIT_CODE=1"
if not "%START2026_EXIT_CODE%"=="0" (
    echo.
    echo [start2026] 执行失败，退出码：%START2026_EXIT_CODE%
    if "%START2026_INTERACTIVE%"=="1" pause
)

if defined START2026_ORIGINAL_CODEPAGE chcp %START2026_ORIGINAL_CODEPAGE% >nul

endlocal & exit /b %START2026_EXIT_CODE%
