"""数据库引擎与会话管理（SQLite）。

单人模式（默认）：单一主库（YJM_DB_PATH），行为与历史版本一致。
多人演示模式（YJM_VISITOR_MODE=1）：同一后端实例内按访客标识（请求头
X-YJM-Visitor）隔离读写——每个访客一个独立 SQLite 库（首次访问自动建库并
载入虚构演示样例），访客的重置只清自己的空间；主库不受影响。
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path

from fastapi import Request
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("YJM_DB_PATH", str(BACKEND_DIR / "data" / "classroom.db")))

VISITOR_HEADER = "X-YJM-Visitor"
_VISITOR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class Base(DeclarativeBase):
    pass


def visitor_mode_enabled() -> bool:
    """多人演示模式开关：环境变量 YJM_VISITOR_MODE（按请求时读取，便于测试切换）。"""
    return os.environ.get("YJM_VISITOR_MODE", "") in ("1", "true", "True", "yes", "on")


def _visitor_db_dir() -> Path:
    override = os.environ.get("YJM_VISITOR_DB_DIR")
    return Path(override) if override else DB_PATH.parent / "visitors"


def _make_engine(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(
        f"sqlite:///{path}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _record):  # pragma: no cover
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return eng


engine = _make_engine(DB_PATH)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

_visitor_lock = threading.Lock()
_visitor_sessions: dict[str, sessionmaker] = {}


def visitor_id_of(request: Request | None) -> str:
    """从请求头取访客标识（多人演示模式）；无头或未启用时为空串。"""
    if request is None or not visitor_mode_enabled():
        return ""
    return (request.headers.get(VISITOR_HEADER) or "").strip()


def visitor_session_factory(visitor_id: str) -> sessionmaker:
    """按访客取会话工厂；首次访问自动建库、建表并载入虚构演示样例。"""
    with _visitor_lock:
        if visitor_id in _visitor_sessions:
            return _visitor_sessions[visitor_id]
        path = _visitor_db_dir() / f"visitor-{visitor_id}.db"
        eng = _make_engine(path)
        factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
        _visitor_sessions[visitor_id] = factory

    # 建表与样例初始化在锁外执行（首次访问时一次）
    from app.classroom import models as _models  # noqa: F401 — 注册全部模型
    Base.metadata.create_all(eng)
    with factory() as db:
        from app.classroom import repositories as repo
        from app.classroom.services import demo_service
        if repo.basic.get_classroom(db) is None:
            demo_service.reset(db)
            db.commit()
    return factory


def get_db(request: Request = None):  # type: ignore[assignment]
    vid = visitor_id_of(request)
    if vid:
        if not _VISITOR_ID_RE.match(vid):
            from app.classroom.services.errors import BizError
            raise BizError("访客标识不合法（仅限字母、数字、下划线与短横线，1-64 位）")
        factory = visitor_session_factory(vid)
    else:
        factory = SessionLocal
    db = factory()
    try:
        yield db
        db.commit()
    finally:
        db.close()
