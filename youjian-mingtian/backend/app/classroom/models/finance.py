from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.classroom.db import Base


class MonthConfig(Base):
    """月度财务与园历配置（费率、工作日数、保教费分档），按月可替换。"""

    __tablename__ = "month_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), unique=True)  # YYYY-MM
    meal_rate_cents: Mapped[int] = mapped_column(Integer, default=1000)
    workdays: Mapped[int] = mapped_column(Integer, default=19)
    care_base_cents: Mapped[int] = mapped_column(Integer, default=57200)
    afterschool_fee_cents: Mapped[int] = mapped_column(Integer, default=10000)
    # [{ "ratio": 0.5, "min_days": 10 }, { "ratio": 0.8, "min_days": 15 }, { "ratio": 1.0, "min_days": null }]
    care_tiers: Mapped[list] = mapped_column(JSON, default=list)
    rule_version: Mapped[str] = mapped_column(String(20), default="v1")


class AfterschoolAssessment(Base):
    """晚托请假次数核定（由老师单独核定，与白天考勤无关）。"""

    __tablename__ = "afterschool_assessments"
    __table_args__ = (UniqueConstraint("child_id", "month", name="uq_assessment_child_month"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id"))
    month: Mapped[str] = mapped_column(String(7))
    count: Mapped[int] = mapped_column(Integer, default=0)
    zero_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    assessed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    assessed_by: Mapped[str] = mapped_column(String(50), default="")
    note: Mapped[str] = mapped_column(String(200), default="")


class RefundAdjustment(Base):
    """退费更正流水：调整前后金额、原因、操作者，供追溯。已办理退费不被直接覆盖。"""

    __tablename__ = "refund_adjustments"

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(20))  # meal / care / afterschool
    child_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    month: Mapped[str] = mapped_column(String(7))
    before_cents: Mapped[int] = mapped_column(Integer, default=0)
    after_cents: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    operator: Mapped[str] = mapped_column(String(50), default="")
    # 规则依据（费用计算口径 + 规则版本），随流水保存供追溯
    rule_basis: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
