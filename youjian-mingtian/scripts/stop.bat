@echo off
rem 停止 8300 端口上的演示服务
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :8300 ^| findstr LISTENING') do taskkill /PID %%a /F >nul 2>nul
echo 已停止幼见明天服务（端口 8300）
