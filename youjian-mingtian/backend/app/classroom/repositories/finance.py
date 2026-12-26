from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classroom.models import AfterschoolAssessment, MonthConfig, RefundAdjustment


def month_config(db: Session, month: str) -> MonthConfig | None:
    return db.scalar(select(MonthConfig).where(MonthConfig.month == month))


def month_configs(db: Session) -> list[MonthConfig]:
    return list(db.scalars(select(MonthConfig).order_by(MonthConfig.month)))


def assessments_for(db: Session, month: str) -> list[AfterschoolAssessment]:
    return list(db.scalars(
        select(AfterschoolAssessment).where(AfterschoolAssessment.month == month)
    ))


def get_assessment(db: Session, child_id: int, month: str) -> AfterschoolAssessment | None:
    return db.scalar(
        select(AfterschoolAssessment)
        .where(AfterschoolAssessment.child_id == child_id, AfterschoolAssessment.month == month)
    )


def adjustments_for(db: Session, month: str) -> list[RefundAdjustment]:
    return list(db.scalars(
        select(RefundAdjustment).where(RefundAdjustment.month == month).order_by(RefundAdjustment.id)
    ))
