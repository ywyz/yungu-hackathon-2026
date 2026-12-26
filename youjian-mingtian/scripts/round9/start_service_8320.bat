@echo off
rem Round 9 multi-visitor demo service (port 8320) - visitor mode, temp DBs only
set YJM_DB_PATH=C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\visitor-main.db
set YJM_VISITOR_MODE=1
set YJM_VISITOR_DB_DIR=C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\visitors
cd /d %~dp0..\..\backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8320
