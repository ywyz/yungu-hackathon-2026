from __future__ import annotations

from datetime import date

from sqlalchemy import Integer, String, cast, func, select
from sqlalchemy.orm import Session

from app.classroom.models import AuditLog, ContactLog, SicknessFollowup

REOPEN_ENTITY = "sickness_reopened"


def followup(db: Session, followup_id: int) -> SicknessFollowup | None:
    return db.get(SicknessFollowup, followup_id)


def followups_between(db: Session, from_d: date, to_d: date) -> list[SicknessFollowup]:
    return list(db.scalars(
        select(SicknessFollowup)
        .where(SicknessFollowup.date >= from_d, SicknessFollowup.date <= to_d)
        .order_by(SicknessFollowup.date, SicknessFollowup.child_id)
    ))


def followup_on(db: Session, child_id: int, d: date) -> SicknessFollowup | None:
    return db.scalar(
        select(SicknessFollowup).where(SicknessFollowup.child_id == child_id, SicknessFollowup.date == d)
    )


def followups_for_child(db: Session, child_id: int) -> list[SicknessFollowup]:
    return list(db.scalars(
        select(SicknessFollowup)
        .where(SicknessFollowup.child_id == child_id)
        .order_by(SicknessFollowup.date)
    ))


def contact_by_submission(db: Session, followup_id: int, submission_id: str) -> ContactLog | None:
    return db.scalar(
        select(ContactLog).where(
            ContactLog.followup_id == followup_id, ContactLog.submission_id == submission_id
        )
    )


def _current_contact():
    """仅统计同一登记行最近一次重开后的电访，按递增编号区分同秒写入。"""
    last_old_call = (
        select(cast(AuditLog.after_json, Integer))
        .where(AuditLog.entity == REOPEN_ENTITY,
               AuditLog.entity_id == cast(ContactLog.followup_id, String))
        .order_by(AuditLog.id.desc()).limit(1).correlate(ContactLog).scalar_subquery()
    )
    return ContactLog.id > func.coalesce(last_old_call, 0)


def contacts_for(db: Session, followup_id: int, *, current_only: bool = False) -> list[ContactLog]:
    stmt = select(ContactLog).where(ContactLog.followup_id == followup_id)
    if current_only:
        stmt = stmt.where(_current_contact())
    return list(db.scalars(stmt.order_by(ContactLog.id)))


def connected_count_in_event(db: Session, event_id: int,
                             eligible_ids: set[int] | None = None) -> int:
    """事件内已接通次数；提供 eligible_ids 时只统计当前有效病缺行上的接通记录。"""
    stmt = select(func.count(ContactLog.id)).where(ContactLog.outcome == "connected", _current_contact())
    if eligible_ids is not None:
        if not eligible_ids:
            return 0
        stmt = stmt.where(ContactLog.followup_id.in_(eligible_ids))
    else:
        stmt = stmt.where(ContactLog.followup_id.in_(
            select(SicknessFollowup.id).where(
                SicknessFollowup.event_id == event_id,
                SicknessFollowup.status != "corrected",
            )
        ))
    return db.scalar(stmt) or 0
