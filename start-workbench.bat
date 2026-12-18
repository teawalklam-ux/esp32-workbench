@echo off
chcp 65001 >nul
cd /d "%~dp0"
title ESP32 Visual Workbench + AI Indicator

powershell -NoProfile -Command "try { Invoke-WebRequest -Uri 'http://127.0.0.1:8765/api/status' -TimeoutSec 1 -UseBasicParsing | Out-Null; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
  echo [ESP32 Workbench] 后台服务已在运行，正在打开网页控制台...
  start "" "http://127.0.0.1:8765"
  exit /b 0
)

echo [ESP32 Workbench] 正在启动轻量后台服务 (http://127.0.0.1:8765)...
wscript //nologo "%~dp0start-daemon.vbs"
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8765"
