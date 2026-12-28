@echo off
rem 一键恢复初始虚构演示数据（仅作用于本项目的演示数据库）
curl -s -m 20 -X POST http://127.0.0.1:8300/api/demo/reset > "%TEMP%\yjm-reset.json" 2>nul
if not %errorlevel%==0 goto fail
findstr /c:"ok" "%TEMP%\yjm-reset.json" >nul
if not %errorlevel%==0 goto fail
type "%TEMP%\yjm-reset.json"
echo 已恢复初始演示数据（也可在界面首页点击「恢复初始演示数据」）。
del "%TEMP%\yjm-reset.json" >nul 2>nul
exit /b 0

:fail
echo [错误] 恢复失败：请先启动服务（scripts\start.bat），再运行本脚本。
echo        若服务已启动仍失败，请查看 scripts\.run\server.log 中后端错误。
del "%TEMP%\yjm-reset.json" >nul 2>nul
exit /b 1
