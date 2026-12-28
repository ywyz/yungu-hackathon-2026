"""数据库引擎与会话管理（SQLite）。

单人模式（默认）：单一主库（YJM_DB_PATH），行为与历史版本一致（带访客头也不影响主库）。
多人演示模式（YJM_VISITOR_MODE=1）：同一后端实例内按访客标识（请求头
X-YJM-Visitor）隔离读写——每个访客一个独立 SQLite 库（首次访问经 Alembic 迁移到
最新结构并载入虚构演示样例），访客的重置只清自己的空间；主库不受影响。
多人模式下缺失或非法访客头的业务请求直接报错，绝不回落主库。
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path

from fastapi import Depends, HTTPException, Request
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.classroom.db_migrate import resolve_db_path, upgrade_database_to_head

BACKEND_DIR = Path(__file__).resolve().parents[2]
DB_PATH = resolve_db_path(os.environ.get("YJM_DB_PATH") or str(BACKEND_DIR / "data" / "classroom.db"))

VISITOR_HEADER = "X-YJM-Visitor"
_VISITOR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
VISITOR_REQUIRED_DETAIL = "演示空间初始化失败或缺少有效访客标识"
VISITOR_INIT_FAILED_DETAIL = "演示空间初始化失败，请稍后重试"


class Base(DeclarativeBase):
    pass


def visitor_mode_enabled() -> bool:
    """多人演示模式开关：环境变量 YJM_VISITOR_MODE（按请求时读取，便于测试切换）。"""
    return os.environ.get("YJM_VISITOR_MODE", "") in ("1", "true", "True", "yes", "on")


def _visitor_db_dir() -> Path:
    override = (os.environ.get("YJM_VISITOR_DB_DIR") or "").strip()
    return resolve_db_path(override) if override else (DB_PATH.parent / "visitors").resolve()


def _make_engine(path: Path):
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(
        f"sqlite:///{path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 20},
    )

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _record):  # pragma: no cover
        dbapi_conn.execute("PRAGMA foreign_keys=ON")
        dbapi_conn.execute("PRAGMA busy_timeout=20000")

    return eng


engine = _make_engine(DB_PATH)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

# _visitor_lock 仅保护缓存/锁字典（短临界区）；_visitor_init_locks 按访客粒度串行化初始化，
# 不同访客的建库、迁移与种子写入互不阻塞。
_visitor_lock = threading.Lock()
_visitor_init_locks: dict[str, threading.Lock] = {}
_visitor_sessions: dict[str, sessionmaker] = {}


def visitor_id_of(request: Request | None) -> str:
    """从请求头取访客标识（多人演示模式）；无头或未启用时为空串。"""
    if request is None or not visitor_mode_enabled():
        return ""
    return (request.headers.get(VISITOR_HEADER) or "").strip()


def visitor_session_factory(visitor_id: str) -> sessionmaker:
    """按访客取会话工厂：同访客并发首次访问只初始化一次，成功提交后才发布缓存。

    - 已存在访客库先迁移到 head，已有班级数据时绝不重 seed，重启后保留进度；
    - 初始化异常时关闭并 dispose 引擎、不写缓存；本次新建的半成品文件清理后允许干净重试。
    """
    if not visitor_id or not _VISITOR_ID_RE.match(visitor_id):
        raise ValueError("访客标识不合法（仅限字母、数字、下划线与短横线，1-64 位）")

    with _visitor_lock:
        cached = _visitor_sessions.get(visitor_id)
        if cached is not None:
            return cached
        lock = _visitor_init_locks.get(visitor_id)
        if lock is None:
            lock = threading.Lock()
            _visitor_init_locks[visitor_id] = lock

    with lock:
        with _visitor_lock:
            cached = _visitor_sessions.get(visitor_id)
            if cached is not None:
                return cached

        path = (_visitor_db_dir() / f"visitor-{visitor_id}.db").resolve()
        # 只要路径在初始化前已存在（含 0 字节），失败时绝不删除该文件
        path_preexisted = path.exists()
        eng = _make_engine(path)
        factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
        try:
            upgrade_database_to_head(eng)
            with factory() as db:
                try:
                    from app.classroom.services import demo_service

                    demo_service.ensure_demo_seed(db, label=f"访客数据库 {visitor_id}")
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
        except Exception:
            eng.dispose()
            if not path_preexisted:
                for suffix in ("", "-wal", "-shm", "-journal"):
                    leftover = Path(str(path) + suffix)
                    try:
                        if leftover.exists():
                            leftover.unlink()
                    except OSError:
                        pass
            raise

        with _visitor_lock:
            _visitor_sessions[visitor_id] = factory
        return factory


def get_db(request: Request = None):  # type: ignore[assignment]
    if visitor_mode_enabled():
        raw = (request.headers.get(VISITOR_HEADER) if request is not None else "") or ""
        vid = raw.strip()
        if not vid or not _VISITOR_ID_RE.match(vid):
            raise HTTPException(status_code=400, detail=VISITOR_REQUIRED_DETAIL)
        try:
            factory = visitor_session_factory(vid)
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 — 访客空间初始化失败不得回落主库
            detail = f"{VISITOR_INIT_FAILED_DETAIL}：{str(exc)[:300] or type(exc).__name__}"
            raise HTTPException(status_code=503, detail=detail) from exc
    else:
        # 单人模式：无头或带访客头均使用主库，行为与历史版本一致
        factory = SessionLocal

    db = factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def begin_write_transaction(db: Session) -> None:
    """在首次业务读取前开启 SQLite IMMEDIATE 写事务（写锁持续至 Session commit/rollback）。

    同一数据库文件的所有写事务在数据库层串行化；不同访客文件互不阻塞。
    若当前连接已处于底层 DBAPI 事务中则幂等跳过，避免重复 BEGIN。
    """
    bind = db.get_bind()
    if bind.dialect.name != "sqlite" or (bind.url.database or "") == ":memory:":
        return
    conn = db.connection()
    raw = conn.connection.dbapi_connection
    conn.exec_driver_sql("PRAGMA busy_timeout=20000")
    if not raw.in_transaction:
        conn.exec_driver_sql("BEGIN IMMEDIATE")


def get_write_db(db: Session = Depends(get_db)):
    """退费/业务配置等“先读基准再写流水”接口的受保护会话依赖：锁覆盖到本依赖提交或回滚。

    显式在此 commit/rollback 后，内层 get_db 的二次 commit 为空操作；路由异常时整体回滚。
    测试中 override get_db 指向临时库时本依赖自动沿用同一会话。
    """
    begin_write_transaction(db)
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
