@echo off
rem 停止本次由 start.bat 启动的幼见明天服务（只结束本应用的进程，不按端口批量强杀）
setlocal
set "PORT=8300"

rem start.bat 用固定窗口标题「yjm-backend」启动了本应用：先确认该窗口存在，再精确结束其进程树
tasklist /FI "WINDOWTITLE eq yjm-backend*" 2>nul | findstr /i "cmd.exe" >nul
if %errorlevel%==0 (
  taskkill /T /F /FI "WINDOWTITLE eq yjm-backend*" >nul 2>nul
  echo 已停止本次启动的幼见明天服务（进程树 yjm-backend）。
  goto :done
)

rem 未找到本应用进程：核实端口上是否有别的程序在听，绝不盲目结束
netstat -ano | findstr ":%PORT% " | findstr LISTENING >nul
if %errorlevel%==0 (
  echo [提示] 未找到本次启动记录（窗口 yjm-backend），端口 %PORT% 上仍有其他程序在监听。
  echo         本脚本不会结束非本应用启动的进程；请在任务管理器中自行确认后再处理。
) else (
  echo [提示] 幼见明天服务当前未在运行。
)

:done
endlocal