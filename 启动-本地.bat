@echo off
chcp 65001 >nul
title UGNOTE Studio
cd /d "%~dp0"

set UGNOTE_HOST=0.0.0.0
set UGNOTE_PORT=8899
set UGNOTE_PASSWORD=123456

"C:\Users\89509\AppData\Local\Programs\Python\Python313\python.exe" app.py

echo.
echo Service stopped. Press any key to close.
pause >nul
