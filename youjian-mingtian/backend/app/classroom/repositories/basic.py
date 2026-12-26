from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classroom.models import AttendanceRecord, CalendarDay, Child, Classroom, DayConfirmation


def confirmations_for_month(db: Session, year: int, month: int) -> list[DayConfirmation]:
    start = date(year, month, 1)
    end = date(year + (month == 12), (month % 12) + 1, 1)
    return list(db.scalars(
        select(DayConfirmation).where(DayConfirmation.date >= start, DayConfirmation.date < end)
    ))


def get_classroom(db: Session) -> Classroom | None:
    return db.scalar(select(Classroom).limit(1))


def list_children(db: Session, active_only: bool = True) -> list[Child]:
    stmt = select(Child).order_by(Child.code)
    if active_only:
        stmt = stmt.where(Child.status == "active")
    return list(db.scalars(stmt))


def get_child(db: Session, child_id: int) -> Child | None:
    return db.get(Child, child_id)


def get_child_by_code(db: Session, code: str) -> Child | None:
    return db.scalar(select(Child).where(Child.code == code))


def child_valid_on(db: Session, c: Child, d: date) -> bool:
    """发生日 d 该幼儿是否属于本班有效班籍。

    - 已入园（enroll_date <= d）且在园 → 有效；
    - 离园/转班且有生效日期 → 生效日之前有效；
    - 离园/转班但缺生效日期（旧数据）→ 该日已有考勤记录则保留既有历史。
    """
    if c.enroll_date and c.enroll_date > d:
        return False
    if c.status == "active":
        return True
    if c.exit_date:
        return d < c.exit_date
    return record_for(db, c.id, d) is not None


def roster_on(db: Session, d: date) -> tuple[list[Child], list[Child]]:
    """当日有效班籍名单及其中班籍待核（缺离园/转班生效日期、按既有记录保留）的幼儿。"""
    valid: list[Child] = []
    legacy_pending: list[Child] = []
    for c in list_children(db, active_only=False):
        if child_valid_on(db, c, d):
            valid.append(c)
            if c.status != "active" and not c.exit_date:
                legacy_pending.append(c)
    return valid, legacy_pending


def all_workdays(db: Session) -> list[date]:
    return list(db.scalars(
        select(CalendarDay.date).where(CalendarDay.is_workday.is_(True)).order_by(CalendarDay.date)
    ))


def month_workdays(db: Session, year: int, month: int) -> list[date]:
    start = date(year, month, 1)
    end = date(year + (month == 12), (month % 12) + 1, 1)
    return list(db.scalars(
        select(CalendarDay.date)
        .where(CalendarDay.is_workday.is_(True), CalendarDay.date >= start, CalendarDay.date < end)
        .order_by(CalendarDay.date)
    ))


def month_calendar_days(db: Session, year: int, month: int) -> list[CalendarDay]:
    start = date(year, month, 1)
    end = date(year + (month == 12), (month % 12) + 1, 1)
    return list(db.scalars(
        select(CalendarDay).where(CalendarDay.date >= start, CalendarDay.date < end).order_by(CalendarDay.date)
    ))


def get_day_confirmation(db: Session, d: date) -> DayConfirmation | None:
    return db.scalar(select(DayConfirmation).where(DayConfirmation.date == d))


def record_for(db: Session, child_id: int, d: date) -> AttendanceRecord | None:
    return db.scalar(
        select(AttendanceRecord).where(AttendanceRecord.child_id == child_id, AttendanceRecord.date == d)
    )


def records_for_month(db: Session, year: int, month: int) -> list[AttendanceRecord]:
    start = date(year, month, 1)
    end = date(year + (month == 12), (month % 12) + 1, 1)
    return list(db.scalars(
        select(AttendanceRecord).where(AttendanceRecord.date >= start, AttendanceRecord.date < end)
    ))


def records_for_date(db: Session, d: date) -> list[AttendanceRecord]:
    return list(db.scalars(select(AttendanceRecord).where(AttendanceRecord.date == d)))
