@echo off
rem 幼见明天 · 一键启动（首次会自动装依赖并构建前端）
setlocal
cd /d "%~dp0.."

where uv >nul 2>nul || (echo [错误] 未找到 uv，请先安装 uv && exit /b 1)

echo [1/4] 安装后端依赖...
cd backend
uv sync --quiet || (echo [错误] 后端依赖安装失败 && exit /b 1)

echo [2/4] 执行数据库迁移...
uv run alembic upgrade head || (echo [错误] 迁移失败 && exit /b 1)

echo [3/4] 构建前端（已构建则跳过）...
cd ..\frontend
if not exist dist (
  call npm.cmd install --no-fund --no-audit || (echo [错误] 前端依赖安装失败 && exit /b 1)
  call npm.cmd run build || (echo [错误] 前端构建失败 && exit /b 1)
)

echo [4/4] 启动服务（仅监听本机 127.0.0.1:8300）...
cd ..\backend
start "" http://127.0.0.1:8300/
uv run uvicorn app.main:app --host 127.0.0.1 --port 8300
endlocal
