from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.classroom.db import begin_write_transaction
from app.classroom.models import LeaveSegment, PrintBatch, PrintRecord
from app.classroom.models.leave import PrintBatchPageConfirmation


def active_segments(db: Session, child_id: int | None = None) -> list[LeaveSegment]:
    stmt = select(LeaveSegment).where(LeaveSegment.active.is_(True))
    if child_id is not None:
        stmt = stmt.where(LeaveSegment.child_id == child_id)
    stmt = stmt.order_by(LeaveSegment.id)
    return list(db.scalars(stmt))


def all_segments(db: Session) -> list[LeaveSegment]:
    return list(db.scalars(select(LeaveSegment).order_by(LeaveSegment.id)))


def get_segment(db: Session, segment_id: int) -> LeaveSegment | None:
    return db.get(LeaveSegment, segment_id)


def get_segment_by_code(db: Session, code: str) -> LeaveSegment | None:
    return db.scalar(select(LeaveSegment).where(LeaveSegment.code == code))


def next_segment_number(db: Session) -> int:
    import sqlalchemy as sa
    n = db.scalar(sa.select(sa.func.max(LeaveSegment.id))) or 0
    return n + 1


def print_records_for(db: Session, segment_id: int) -> list[PrintRecord]:
    return list(db.scalars(
        select(PrintRecord).where(PrintRecord.segment_id == segment_id).order_by(PrintRecord.id)
    ))


def get_batch(db: Session, batch_id: int) -> PrintBatch | None:
    return db.get(PrintBatch, batch_id)


# ── 批次页并发确认：数据库级原子认领与不走 ORM 缓存的最新页状态读写 ──


def ensure_busy_timeout(db: Session, milliseconds: int = 15000) -> None:
    """为当前连接设置 SQLite busy timeout，避免并发写直接报 database is locked。"""
    ms = int(milliseconds)
    db.connection().exec_driver_sql(f"PRAGMA busy_timeout={ms}")


def claim_page_confirmation(db: Session, batch_id: int, page: int, result: str,
                            operator: str = "") -> bool:
    """用唯一约束原子认领（batch_id, page, result）；抢到返回 True，已有该结果返回 False。

    INSERT OR IGNORE 由 SQLite 写锁串行化：后到请求阻塞至先到事务提交后再判定冲突，
    返回 rowcount=0，天然避免同页同结果重复写入。
    """
    ensure_busy_timeout(db, 20000)
    # 在首次 claim INSERT 前取得 SQLite 写事务锁；后续状态重读/写历史与本次事务提交绑定
    begin_write_transaction(db)
    # 取得写锁后再核对批次行仍存在（排除停顿期间 demo/reset 已清空但未建新批的情况），
    # 避免直接向已不存在的 batch_id 插入页认领触发外键 500
    exists_batch = db.execute(
        select(PrintBatch.id).where(PrintBatch.id == batch_id)
    ).first()
    if exists_batch is None:
        from app.classroom.services.errors import BizError
        raise BizError("打印批次不存在（已随演示空间重置作废或删除），旧批次确认已失效且零写入")
    res = db.execute(text(
        "INSERT OR IGNORE INTO print_batch_page_confirmations "
        "(batch_id, page, result, operator, created_at) "
        "VALUES (:batch_id, :page, :result, :operator, :created_at)"
    ), {
        "batch_id": batch_id, "page": page, "result": result,
        "operator": operator,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
    })
    return res.rowcount == 1


def release_page_confirmation(db: Session, batch_id: int, page: int, result: str) -> None:
    """认领后发现页面已成功（如迟到失败）时撤回本次多余认领，保持记录干净。"""
    db.execute(
        delete(PrintBatchPageConfirmation).where(
            PrintBatchPageConfirmation.batch_id == batch_id,
            PrintBatchPageConfirmation.page == page,
            PrintBatchPageConfirmation.result == result,
        )
    )


def fresh_batch_state(db: Session, batch_id: int) -> tuple[list[dict], str]:
    """直接以 Core 查询读取数据库当前 pages_json/status，绕过会话身份映射中的旧对象。"""
    row = db.execute(
        select(PrintBatch.pages_json, PrintBatch.status).where(PrintBatch.id == batch_id)
    ).one_or_none()
    if row is None:
        return [], "pending"
    return json.loads(row[0] or "[]"), row[1] or "pending"


def save_batch_pages(db: Session, batch_id: int, pages_data: list[dict], status: str) -> None:
    """以 Core UPDATE 落库页结果，避免并发请求用旧 ORM 快照整行覆盖已确认页。"""
    db.execute(
        update(PrintBatch).where(PrintBatch.id == batch_id).values(
            pages_json=json.dumps(pages_data, ensure_ascii=False, default=str),
            status=status,
        )
    )
