@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set UGNOTE_HOST=0.0.0.0
set UGNOTE_PORT=8899
set UGNOTE_PASSWORD=123456

echo.
echo   AI 日志 -^> 绿联笔记  本地服务
echo   ------------------------------------
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 没找到 python。请安装 Python 3 并勾选 Add Python to PATH
    echo 下载地址: https://www.python.org/downloads/
    echo.
    pause
    exit /b
)

for /f "tokens=2 delims=:" %%i in ('ipconfig ^| findstr /c:"IPv4"') do (
    for /f "tokens=1" %%j in ("%%i") do (
        if not defined LANIP set LANIP=%%j
    )
)

echo   本机访问: http://127.0.0.1:8899
if defined LANIP echo   手机/同 Wi-Fi 设备: http://%LANIP%:8899
echo   浏览器会自动打开，关闭本窗口即停止服务
echo.

python app.py

echo.
echo   服务已停止
pause
