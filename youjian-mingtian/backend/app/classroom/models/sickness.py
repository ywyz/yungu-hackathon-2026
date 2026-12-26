from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.classroom.db import Base


class SicknessFollowup(Base):
    """因病缺勤追踪登记（每名幼儿每天一行）。同一幼儿连续工作日病缺归为同一事件。"""

    __tablename__ = "sickness_followups"
    __table_args__ = (UniqueConstraint("child_id", "date", name="uq_followup_child_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id"))
    date: Mapped[date] = mapped_column(Date)
    event_id: Mapped[int] = mapped_column(default=0)
    reason: Mapped[str] = mapped_column(String(100), default="")
    # unknown 待核 / yes 已就医 / no 未就医
    medical_status: Mapped[str] = mapped_column(String(20), default="unknown")
    current_condition: Mapped[str] = mapped_column(String(200), default="")
    parent_name: Mapped[str] = mapped_column(String(50), default="")
    caller_teacher: Mapped[str] = mapped_column(String(50), default="")
    remark: Mapped[str] = mapped_column(String(200), default="")
    # tracking 跟进中 / returned 已返园
    status: Mapped[str] = mapped_column(String(20), default="tracking")
    segment_code: Mapped[str] = mapped_column(String(20), default="")


class ContactLog(Base):
    """家长联系经过（同日多次联系保留全部记录；同一提交标识防重）。"""

    __tablename__ = "contact_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    followup_id: Mapped[int] = mapped_column(ForeignKey("sickness_followups.id"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    teacher: Mapped[str] = mapped_column(String(50), default="")
    # connected 已接通 / not_connected 未接通
    outcome: Mapped[str] = mapped_column(String(20))
    parent_name: Mapped[str] = mapped_column(String(50), default="")
    feedback: Mapped[str] = mapped_column(String(300), default="")
    medical_status: Mapped[str] = mapped_column(String(20), default="")
    next_reminder: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    # 客户端一次提交的唯一标识：防连点重复
    submission_id: Mapped[str] = mapped_column(String(64), default="")
