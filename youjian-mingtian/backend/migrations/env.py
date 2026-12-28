from __future__ import annotations

import configparser
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.classroom.db import Base  # noqa: E402
from app.classroom.models import *  # noqa: F401,F403,E402 — 注册全部模型

config = context.config
if (
    config.attributes.get("configure_logging", True)
    and config.config_file_name is not None
    and Path(config.config_file_name).exists()
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _ini_file_url() -> str | None:
    if not config.config_file_name or not Path(config.config_file_name).exists():
        return None
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(config.config_file_name, encoding="utf-8")
    return cp.get("alembic", "sqlalchemy.url", fallback=None)


def _abs_sqlite_url(raw_url: str, default_base: Path | None = None) -> str:
    from sqlalchemy.engine import make_url
    from app.classroom.db_migrate import resolve_db_path

    url = make_url(raw_url)
    if not url.drivername.startswith("sqlite") or not url.database or url.database == ":memory:":
        return raw_url
    p = Path(url.database).expanduser()
    if not p.is_absolute():
        p = (default_base / p) if default_base is not None else (Path.cwd() / p)
    return f"sqlite:///{p.resolve().as_posix()}"


def _resolve_url() -> str:
    """URL 优先级：attributes['url'] > 程序化 set_main_option 覆盖的 URL > YJM_DB_PATH > alembic.ini 默认值。

    相对路径规则与运行时 db.py 完全一致（相对当前工作目录）；ini 内置默认 ./data/classroom.db
    相对 alembic.ini 所在 backend 目录解析，避免不同工作目录下误建库。
    """
    from app.classroom.db_migrate import resolve_db_path

    attr_url = config.attributes.get("url")
    if attr_url:
        return _abs_sqlite_url(str(attr_url))
    current_opt = config.get_main_option("sqlalchemy.url")
    ini_default = _ini_file_url()
    if ini_default is None or current_opt != ini_default:
        return _abs_sqlite_url(current_opt)
    env_db = (os.environ.get("YJM_DB_PATH") or "").strip()
    if env_db:
        return f"sqlite:///{resolve_db_path(env_db).as_posix()}"
    return _abs_sqlite_url(current_opt, default_base=BACKEND_DIR)


def _resolve_script_location() -> str:
    loc = config.get_main_option("script_location") or "migrations"
    p = Path(loc)
    if not p.is_absolute():
        base = Path(config.config_file_name).resolve().parent if config.config_file_name else BACKEND_DIR
        p = base / p
    return str(p.resolve())


def run_migrations_offline() -> None:
    url = _resolve_url()
    config.set_main_option("script_location", _resolve_script_location())
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _verify_head_after_migration(connection) -> None:
    """命令行与应用迁移完成后统一核验：已到达 head 时结构约束/唯一索引必须与 0008 完全一致。"""
    from alembic.migration import MigrationContext
    from app.classroom.db_migrate import _head_revision, verify_head_structure_connection

    current = MigrationContext.configure(connection).get_current_revision()
    if current is not None and current == _head_revision():
        verify_head_structure_connection(connection)


def run_migrations_online() -> None:
    config.set_main_option("sqlalchemy.url", _resolve_url().replace("%", "%%"))
    config.set_main_option("script_location", _resolve_script_location())

    supplied_conn = config.attributes.get("connection")
    if supplied_conn is not None:
        context.configure(connection=supplied_conn, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        _verify_head_after_migration(supplied_conn)
        return

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    try:
        with connectable.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            # 直接 `alembic upgrade head` 遇到可识别的无版本表历史库时，先安全恢复旧版本号并显式提交
            # （SQLite non-transactional DDL 下必须在 run_migrations 前 commit，避免连接关闭回滚版本行）
            if (context.get_tag_argument() or "") != "yjm-app-managed-migrate":
                from app.classroom.db_migrate import prepare_unstamped_connection
                prepare_unstamped_connection(connection)
                connection.commit()
            with context.begin_transaction():
                context.run_migrations()
            _verify_head_after_migration(connection)
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
