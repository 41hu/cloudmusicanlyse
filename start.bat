@echo off
chcp 65001 >nul
title 网易云红心歌单 AI 锐评

echo ========================================
echo   网易云红心歌单 AI 锐评
echo ========================================
echo.

:: 设置环境变量（根据你的实际路径修改）
set NODE_EXE=node
set NCM_API_MAIN=NeteaseCloudMusicApi/app.js
set DEEPSEEK_API_KEY=你的DeepSeek密钥

:: 启动 Node API 服务
echo [1/2] 启动网易云 API 服务...
start /B "NCM-API" "%NODE_EXE%" "%NCM_API_MAIN%" >nul 2>&1
timeout /t 6 /nobreak >nul

:: 启动 Web 服务
echo [2/2] 启动 Web 服务...
echo.
echo 打开浏览器访问: http://localhost:8000
echo 按 Ctrl+C 停止服务
echo ========================================
echo.

cd /d "%~dp0"
python web.py
pause
