@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
set "HERE=%~dp0"
set "SCRIPT=%HERE%md2ugnote.py"

if "%~1"=="" (
    echo.
    echo  [用法] 把 .md 文件或整个文件夹拖到本 bat 图标上即可
    echo.
    pause
    exit /b
)

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 没找到 python，请先安装 Python 3 并勾选 Add to PATH
    pause
    exit /b
)

echo.
echo  正在转换: %~1
echo.
python "%SCRIPT%" "%~1" --notebook "%~n1"
if errorlevel 1 (
    echo.
    echo  [失败] 转换出错，详见上面的提示
) else (
    echo.
    echo  [完成] 生成的 .ugnote 已放在原文件旁边，可直接导入绿联笔记
)
echo.
pause