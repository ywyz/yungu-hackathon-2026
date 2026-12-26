from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classroom.models import LeaveSegment, PrintBatch, PrintRecord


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
