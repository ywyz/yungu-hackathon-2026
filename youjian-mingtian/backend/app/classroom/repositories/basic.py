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
