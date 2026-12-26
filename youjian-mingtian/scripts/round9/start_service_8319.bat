@echo off
rem Round 9 isolated single-user demo service (port 8319) - temp DB only
set YJM_DB_PATH=C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\demo.db
cd /d %~dp0..\..\backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8319
