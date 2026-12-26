from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.classroom.models import ContactLog, SicknessFollowup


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


def contacts_for(db: Session, followup_id: int) -> list[ContactLog]:
    return list(db.scalars(
        select(ContactLog).where(ContactLog.followup_id == followup_id).order_by(ContactLog.id)
    ))


def connected_count_in_event(db: Session, event_id: int) -> int:
    return db.scalar(
        select(func.count(ContactLog.id))
        .where(ContactLog.followup_id.in_(
            select(SicknessFollowup.id).where(SicknessFollowup.event_id == event_id)
        ), ContactLog.outcome == "connected")
    ) or 0
