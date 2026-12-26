from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.classroom.db import Base


class Classroom(Base):
    __tablename__ = "classrooms"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    teacher_name: Mapped[str] = mapped_column(String(50))
    semester: Mapped[str] = mapped_column(String(50), default="")
    school_year: Mapped[str] = mapped_column(String(20), default="")
    # 演示聚焦日期（工作台首页默认展示的日期）
    demo_focus_date: Mapped[str] = mapped_column(String(10), default="")
    # 演示轮次：演示空间每次重置自增，用于作废旧批次、区分重置前后
    demo_epoch: Mapped[int] = mapped_column(Integer, default=1)


class Child(Base):
    __tablename__ = "children"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(50))
    gender: Mapped[str] = mapped_column(String(4), default="")
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    classroom_id: Mapped[int] = mapped_column(ForeignKey("classrooms.id"), default=1)
    enroll_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # 离园/转班生效日期（此前班籍仍有效；旧数据缺日期时按既有记录保留并提示待核）
    exit_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # active 在园 / left 离园 / transferred 转班
    status: Mapped[str] = mapped_column(String(20), default="active")
    guardian_name: Mapped[str] = mapped_column(String(50), default="")
    guardian_phone_alias: Mapped[str] = mapped_column(String(50), default="")
    payer_name: Mapped[str] = mapped_column(String(50), default="")
    cardholder_alias: Mapped[str] = mapped_column(String(50), default="")
    # paid 已缴 / pending 待核 / none 未登记
    payment_status: Mapped[str] = mapped_column(String(20), default="none")
    afterschool_enrolled: Mapped[bool] = mapped_column(Boolean, default=False)
    afterschool_paid: Mapped[bool] = mapped_column(Boolean, default=False)
    insurance_status: Mapped[str] = mapped_column(String(20), default="unregistered")
    # verified 已核验 / pending 待核 / unverified 未核验
    refund_account_verified: Mapped[str] = mapped_column(String(20), default="unverified")
    note: Mapped[str] = mapped_column(Text, default="")


class CalendarDay(Base):
    __tablename__ = "calendar_days"

    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, unique=True)
    is_workday: Mapped[bool] = mapped_column(Boolean, default=False)
    day_code: Mapped[str] = mapped_column(String(10), default="")
    note: Mapped[str] = mapped_column(String(100), default="")


class DayConfirmation(Base):
    __tablename__ = "day_confirmations"

    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, unique=True)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime)
    confirmed_by: Mapped[str] = mapped_column(String(50))


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (UniqueConstraint("child_id", "date", name="uq_attendance_child_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id"))
    date: Mapped[date] = mapped_column(Date)
    # present / sick / personal / other / pending
    am_status: Mapped[str] = mapped_column(String(20))
    pm_status: Mapped[str] = mapped_column(String(20))


class AuditLog(Base):
    """考勤与业务更正日志（更正前后对比）。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    entity: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[str] = mapped_column(String(30))
    action: Mapped[str] = mapped_column(String(50))
    before_json: Mapped[str] = mapped_column(Text, default="")
    after_json: Mapped[str] = mapped_column(Text, default="")
    operator: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
