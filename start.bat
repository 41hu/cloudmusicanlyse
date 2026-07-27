@echo off
title NCM AI Review
cd /d "%~dp0"

set PYTHON=C:\Users\29589\AppData\Local\Programs\Python\Python310\python.exe
set NODE_EXE=C:\Program Files\nodejs\node.exe
set NCM_API_MAIN=D:\npm-global\node_modules\NeteaseCloudMusicApi\app.js

echo ========================================
echo   NCM AI Review
echo ========================================
echo.

if not exist "output" mkdir "output"

echo [0/2] Clean old processes...
taskkill /f /fi "WINDOWTITLE eq NCM-API" >nul 2>&1
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000.*LISTENING"') do (
    taskkill /f /pid %%a >nul 2>&1
)
timeout /t 1 /nobreak >nul

echo [1/2] Start Netease API...
start "NCM-API" /B "%NODE_EXE%" "%NCM_API_MAIN%"

echo Waiting for API ready...
for /l %%i in (1,1,30) do (
    curl -s -o NUL http://localhost:3000/login/status 2>nul && goto node_ok
    timeout /t 1 /nobreak >nul
)
echo [WARN] API startup timeout, continue anyway...
:node_ok
echo API ready.

echo [2/2] Start Web Server...
echo.
echo   Local:  http://localhost:8000
echo   Login:  http://localhost:8000/login
echo   Ctrl+C to stop
echo ========================================
echo.

"%PYTHON%" web.py

taskkill /f /fi "WINDOWTITLE eq NCM-API" >nul 2>&1
pause
