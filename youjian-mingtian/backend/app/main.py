"""幼见明天 · 幼儿园班级管理工作台（FastAPI 入口）。

- 本机服务仅监听 127.0.0.1；
- Vite 构建产物由 FastAPI 同源提供（frontend/dist）；
- 启动时若无数据则自动载入虚构演示数据。
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.classroom.db import Base, SessionLocal, engine
from app.classroom.models import *  # noqa: F401,F403 — 注册全部模型
from app.classroom.routers import api_router
from app.classroom.services import demo_service
from app.classroom.services.errors import BizError

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def _ensure_schema_and_seed() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        from app.classroom import repositories as repo
        if repo.basic.get_classroom(db) is None:
            demo_service.reset(db)
            db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _ensure_schema_and_seed()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="幼见明天 · 班级管理工作台", lifespan=lifespan)
    app.include_router(api_router)

    @app.exception_handler(BizError)
    async def biz_error_handler(_request: Request, exc: BizError):
        return JSONResponse(status_code=400, content={"detail": exc.message, "code": exc.code})

    @app.get("/api/health")
    def health():
        return {"ok": True, "app": "youjian-mingtian"}

    if FRONTEND_DIST.exists():
        app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
    return app


app = create_app()
