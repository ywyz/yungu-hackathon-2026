"""统一数据库结构迁移辅助（Alembic）。

四类入口（应用启动、访客数据库、start.bat 前置模块 python -m app.classroom.db_migrate、
直接 alembic upgrade head 命令行）共用同一套结构兼容性识别标准：
- 无版本表库：不仅核对表名与列名，还精确核对主键、字段类型/非空约束/默认值存在性及
  唯一约束与关键索引的结构哈希（区分 Alembic 链建库与 ORM create_all 建库两种健康 0008 形态）；
- 已标记版本库：已标记 0008 但结构约束/索引不完整的库明确拒绝启动，绝不盲目 stamp；
- 迁移完成后再次核验目标 head 结构；无法可靠识别时明确报错并停止，绝不删表、重建或覆盖数据。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
MIGRATIONS_DIR = BACKEND_DIR / "migrations"

# Alembic context 代理为进程级全局对象，非线程安全；进程内串行执行 Alembic 命令
_ALEMBIC_CMD_LOCK = threading.RLock()

APP_MANAGED_TAG = "yjm-app-managed-migrate"

# 由历史迁移链 0001~0008 在隔离临时库离线生成的精确结构指纹（列类型/notnull/pk/server_default 有无 + 非 PK 索引唯一性与列序）
_REVISION_STRUCT_HASHES: dict[str, str] = {
    "0001": "f591dc5ce46c3a440994b6b3a1b50863571760e62156be99c71abbd5857c401c",
    "0002": "fabe9d02edffad8d781fd554d8fdc44c5153a5db7cf7dc7046112bebda29d11a",
    "0003": "a3f157c5665df7d0664ad10e4ddebd549f3aaad94644701cf7405fa0045cef12",
    "0004": "a95a4d79b23eb1801db67782c9725301efc5323d65bae75bc5bb96c7b8ea7ee4",
    "0005": "fa1c6fae5fbde4adac230319c2a6c545307c94b773368faf18eaa4fbb5f89bc2",
    "0006": "be3ddff5936dae225486ce0cf1e6330a9d85c269a191d94678b5936fb0ea688b",
    "0007": "2f5c67568c67c8c85cf809a28a8fa04f75ec44554ebeea468919e779f8001d58",
    "0008": "8ec9b71bb8e97ea5ef996b174b8a47fbce659b61ca090b1f97fdd28870a2c790",
}
# ORM Base.metadata.create_all 直接建出的当前 0008 形态（与迁移链的 server_default 差异属合法形态）
_METADATA_CREATEALL_STRUCT_HASH = "d0e55f3d77c6d639dcbaa4b0d0f7991deffd015feead4bf333d6763c69191c99"


def resolve_db_path(raw: str | Path) -> Path:
    """统一文件数据库路径解析：相对路径一律相对进程当前工作目录（与 SQLite 运行时一致）。"""
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    return p.resolve()


def _sqlite_url_from_path(raw: str | Path) -> str:
    return f"sqlite:///{resolve_db_path(raw).as_posix()}"


def normalize_url(engine_or_url: Engine | str | URL) -> str:
    """把 Engine 或 URL 统一渲染为绝对 sqlite URL 字符串（正斜杠、无密码隐藏）。"""
    if isinstance(engine_or_url, Engine):
        url = engine_or_url.url
    else:
        url = make_url(str(engine_or_url))
    if url.drivername.startswith("sqlite"):
        db_name = url.database or ""
        if not db_name or db_name == ":memory:":
            raise ValueError("内存 SQLite 无法跨连接执行 Alembic 迁移，请使用文件数据库")
        return _sqlite_url_from_path(db_name)
    return url.render_as_string(hide_password=False)


def _make_cfg(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["url"] = url
    cfg.attributes["configure_logging"] = False
    return cfg


def _head_revision() -> str:
    return ScriptDirectory(str(MIGRATIONS_DIR)).get_heads()[0]


def _head_struct_hashes() -> set[str]:
    head = _head_revision()
    hashes = {_METADATA_CREATEALL_STRUCT_HASH}
    if head in _REVISION_STRUCT_HASHES:
        hashes.add(_REVISION_STRUCT_HASHES[head])
    return hashes


def _struct_hash_of_conn(conn) -> str:
    """计算连接当前数据库的精确结构哈希（排除 alembic_version 与 sqlite 内部表）。"""
    tables = [
        r[0]
        for r in conn.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
        ).fetchall()
    ]
    sig = {}
    for t in sorted(tables):
        safe_t = str(t).replace('"', '""')
        cols = [
            [r[1], (r[2] or "").upper(), int(r[3]), int(r[5]), int(r[4] is not None)]
            for r in conn.exec_driver_sql(f'PRAGMA table_info("{safe_t}")').fetchall()
        ]
        cols.sort(key=lambda x: x[0])
        idxs = []
        for ix in conn.exec_driver_sql(f'PRAGMA index_list("{safe_t}")').fetchall():
            # index_list: (seq, name, unique, origin, partial)；pk 自动索引由 cols 中 pk 序号覆盖
            if len(ix) >= 4 and ix[3] == "pk":
                continue
            ix_name = str(ix[1]).replace('"', '""')
            cols_ix = tuple(r[2] for r in conn.exec_driver_sql(f'PRAGMA index_info("{ix_name}")').fetchall())
            idxs.append([int(ix[2]), list(cols_ix)])
        idxs.sort(key=lambda x: (x[0], x[1]))
        sig[str(t)] = {"cols": cols, "indexes": idxs}
    payload = json.dumps(sig, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _infer_struct_revision(h: str) -> str | None:
    for rev, digest in _REVISION_STRUCT_HASHES.items():
        if digest == h:
            return rev
    if h == _METADATA_CREATEALL_STRUCT_HASH:
        return _head_revision()
    return None


def verify_head_structure_connection(conn) -> None:
    """核验当前连接结构属于健康 head（Alembic 链形态或合法 create_all 形态）；否则明确抛错。"""
    h = _struct_hash_of_conn(conn)
    if h not in _head_struct_hashes():
        raise RuntimeError(
            "数据库结构兼容性校验失败：主键、唯一约束/索引或字段非空约束与目标版本不一致，"
            "已安全停止迁移/启动，未重写版本号、未删除或覆盖原数据"
        )


def prepare_unstamped_connection(connection, script_location: str | Path = MIGRATIONS_DIR) -> None:
    """供 env.py 在 `alembic upgrade head` 前调用：无版本表库先按统一精确指纹安全恢复版本号。"""
    _ = script_location
    tables = [
        r[0] for r in connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
        ).fetchall()
    ]
    if not tables:
        return
    if connection.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
    ).fetchone() is not None:
        if connection.exec_driver_sql("SELECT version_num FROM alembic_version").fetchall():
            return

    best = _infer_struct_revision(_struct_hash_of_conn(connection))
    if best is None:
        raise RuntimeError(
            "数据库结构未识别且缺少有效 alembic_version（列约束/默认值/唯一索引等不完全匹配），"
            "已安全停止迁移，未写入最新版本号"
        )
    connection.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"
    )
    connection.exec_driver_sql("DELETE FROM alembic_version")
    connection.exec_driver_sql(
        "INSERT INTO alembic_version (version_num) VALUES (:rev)", {"rev": best}
    )


def upgrade_database_to_head(engine_or_url: Engine | str | URL, revision: str = "head") -> str | None:
    """把指定数据库安全升级到 Alembic revision（默认 head），不删表、不重置业务数据。"""
    url = normalize_url(engine_or_url)
    own_engine = isinstance(engine_or_url, Engine) is False
    eng: Engine = engine_or_url if isinstance(engine_or_url, Engine) else create_engine(url, poolclass=NullPool)
    try:
        with eng.connect() as conn:
            has_version_table = conn.exec_driver_sql(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ).fetchone() is not None
            current = MigrationContext.configure(conn).get_current_revision() if has_version_table else None
            has_tables = bool(conn.exec_driver_sql(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version' LIMIT 1"
            ).fetchone())
            struct_h = _struct_hash_of_conn(conn) if has_tables else ""

        cfg = _make_cfg(url)
        with _ALEMBIC_CMD_LOCK:
            if current is not None:
                # 已 stamp：若已标记 head 但结构不兼容（如缺唯一索引/多出必填列）先拒绝；旧版本正常升级
                if current == _head_revision() and struct_h not in _head_struct_hashes():
                    raise RuntimeError(
                        f"数据库已标记 {current} 但表结构约束/索引不兼容，已停止升级：{url}"
                    )
                command.upgrade(cfg, revision, tag=APP_MANAGED_TAG)
            elif not has_tables:
                # 全新空库（或仅有空 alembic_version 表）：走完整迁移链建结构
                command.upgrade(cfg, revision, tag=APP_MANAGED_TAG)
            else:
                # 无版本表库：只有精确结构指纹命中已知历史版本或健康 create_all head 才 stamp，再增量升级
                inferred = _infer_struct_revision(struct_h)
                if inferred is None:
                    raise RuntimeError(
                        f"数据库结构未识别且缺少 alembic_version（列约束/唯一索引不匹配），已拒绝自动迁移：{url}"
                    )
                command.stamp(cfg, inferred, tag=APP_MANAGED_TAG)
                command.upgrade(cfg, revision, tag=APP_MANAGED_TAG)

        with eng.connect() as conn:
            ver = MigrationContext.configure(conn).get_current_revision()
            if ver == _head_revision():
                verify_head_structure_connection(conn)
            return ver
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001 — 转为带目标路径与可读说明的启动异常
        raise RuntimeError(
            f"数据库结构迁移失败（目标 {url}，目标版本 {revision}）：{type(exc).__name__}: {exc}。"
            "请检查数据库路径是否正确、是否被其他进程占用或结构不兼容；不会自动删除或重置原库。"
        ) from exc
    finally:
        if own_engine:
            eng.dispose()


if __name__ == "__main__":
    # 供 scripts/start.bat 前置迁移调用：与应用 lifespan 完全一致的迁移入口
    import sys
    from sqlalchemy import create_engine as _create_engine

    target = resolve_db_path(os.environ.get("YJM_DB_PATH") or (BACKEND_DIR / "data" / "classroom.db"))
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite:///{target.as_posix()}"
    _eng = _create_engine(url, poolclass=NullPool)
    try:
        ver = upgrade_database_to_head(_eng)
    finally:
        _eng.dispose()
    print(f"数据库迁移完成：{target} -> {ver}", flush=True)
    sys.stdout.flush()
