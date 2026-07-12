@echo off
chcp 65001 >nul
title 网易云红心歌单 AI 锐评 (公网模式)

echo ========================================
echo   网易云红心歌单 AI 锐评 - 公网模式
echo ========================================
echo.
echo 安全提示:
echo   - 公网链接任何人可见，勿长时间暴露
echo   - 用完后按 Ctrl+C 即可关闭
echo ========================================
echo.

:: 设置环境变量（根据你的实际路径修改）
set NODE_EXE=node
set NCM_API_MAIN=NeteaseCloudMusicApi/app.js
set DEEPSEEK_API_KEY=你的DeepSeek密钥

:: 检查 ngrok
where ngrok >nul 2>&1
if %errorlevel% neq 0 (
    echo [!] 未找到 ngrok
    echo     请安装: https://ngrok.com/download
    pause
    exit /b
)

:: 启动服务
echo [1/3] 启动网易云 API 服务...
start /B "NCM-API" "%NODE_EXE%" "%NCM_API_MAIN%" >nul 2>&1
timeout /t 6 /nobreak >nul

echo [2/3] 启动 Web 服务...
cd /d "%~dp0"
start /B "NCM-WEB" python web.py
timeout /t 4 /nobreak >nul

echo [3/3] 启动 ngrok 隧道...
echo.
echo ========================================
echo   把下面的 ngrok 链接发给好友即可
echo   (Ctrl+C 关闭所有服务)
echo ========================================
echo.

ngrok http 8000

:: 清理
taskkill /F /FI "WINDOWTITLE eq NCM-*" >nul 2>&1
echo 服务已关闭
pause
