from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db, get_write_db
from app.classroom.rules.calendar_rules import safe_parse_month
from app.classroom.schemas.requests import AssessIn
from app.classroom.services import finance_service, refund_service

router = APIRouter(tags=["refunds"])


@router.get("/refunds")
def refunds(month: str, db: Session = Depends(get_db)):
    return refund_service.compute(db, safe_parse_month(month))


@router.post("/afterschool/assess")
def assess(payload: AssessIn, db: Session = Depends(get_write_db)):
    return finance_service.assess_afterschool(
        db, payload.child_id, payload.month, payload.count,
        payload.zero_confirmed, payload.operator or "林老师", payload.note,
    )
