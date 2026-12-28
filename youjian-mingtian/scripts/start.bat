@echo off
rem 幼见明天 · 一键启动（首次会自动装依赖并构建前端）
rem 用法：start.bat             正常启动并打开浏览器
rem       start.bat --no-browser 只启动不打开浏览器（演示/脚本用）
setlocal
cd /d "%~dp0.."
set "PORT=8300"
set "RUN_DIR=%~dp0.run"
if not exist "%RUN_DIR%" mkdir "%RUN_DIR%"

where uv >nul 2>nul
if not %errorlevel%==0 (
  echo [错误] 未找到 uv，请先安装 uv
  exit /b 1
)

rem 端口检查：先看是否本应用已在运行（健康检查通过则直接打开），否则看是否被其他程序占用
curl -s -o nul -m 2 http://127.0.0.1:%PORT%/api/health
if %errorlevel%==0 (
  echo [提示] http://127.0.0.1:%PORT%/ 上已有服务在运行（可能是本应用已在别处启动）。
  echo         如需重启，请先运行 scripts\stop.bat 停止本次启动的进程。
  if not "%~1"=="--no-browser" start "" http://127.0.0.1:%PORT%/
  exit /b 0
)
netstat -ano | findstr ":%PORT% " | findstr LISTENING >nul
if %errorlevel%==0 (
  echo [错误] 端口 %PORT% 已被其他程序占用，本应用未启动。
  echo         请用任务管理器确认占用程序，或修改 scripts\start.bat 中的 PORT 后重试。
  exit /b 1
)

echo [1/4] 安装后端依赖（遵循 uv.lock 锁文件）...
cd backend
uv sync --locked --quiet
if not %errorlevel%==0 (
  echo [错误] 后端依赖安装失败
  exit /b 1
)

echo [2/4] 执行数据库迁移...
uv run python -B -m app.classroom.db_migrate
if not %errorlevel%==0 (
  echo [错误] 迁移失败
  exit /b 1
)

echo [3/4] 构建前端（已构建则跳过；源码变更需重新构建）...
cd ..\frontend
if not exist dist (
  call npm.cmd install --no-fund --no-audit
  if not %errorlevel%==0 (
    echo [错误] 前端依赖安装失败
    exit /b 1
  )
  call npm.cmd run build
  if not %errorlevel%==0 (
    echo [错误] 前端构建失败
    exit /b 1
  )
)

echo [4/4] 启动服务（仅监听本机 127.0.0.1:%PORT%）...
cd ..\backend
rem 后台最小化启动并记录日志；stop.bat 按窗口标题精确结束本应用进程树
start "yjm-backend" /min cmd /c uv run uvicorn app.main:app --host 127.0.0.1 --port %PORT% ^> "%RUN_DIR%\server.log" 2^>^&1

rem 健康检查通过后再打开浏览器（最多等待 30 秒）
set /a WAITED=0

:wait_health
ping -n 2 127.0.0.1 >nul
curl -s -o nul -m 2 http://127.0.0.1:%PORT%/api/health
if %errorlevel%==0 goto healthy
set /a WAITED+=1
if %WAITED% lss 30 goto wait_health
echo [错误] 服务启动超时，请查看 "%RUN_DIR%\server.log"
exit /b 1

:healthy
echo [成功] 服务已就绪：http://127.0.0.1:%PORT%/
if not "%~1"=="--no-browser" start "" http://127.0.0.1:%PORT%/
endlocal
