@echo off
rem 一键恢复初始虚构演示数据
powershell -NoProfile -Command "try { Invoke-RestMethod -Uri http://127.0.0.1:8300/api/demo/reset -Method Post -TimeoutSec 20 | ConvertTo-Json -Compress } catch { Write-Output '恢复失败：请先启动服务（scripts\start.bat）' }"
echo 已请求恢复初始演示数据（也可在界面中点击“恢复初始演示数据”）
