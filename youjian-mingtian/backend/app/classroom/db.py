"""数据库引擎与会话管理（SQLite）。"""
from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("YJM_DB_PATH", str(BACKEND_DIR / "data" / "classroom.db")))


class Base(DeclarativeBase):
    pass


def _make_engine():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(
        f"sqlite:///{DB_PATH}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _record):  # pragma: no cover
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return eng


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    finally:
        db.close()
