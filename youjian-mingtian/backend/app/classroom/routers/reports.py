from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db
from app.classroom.rules.calendar_rules import safe_parse_date, safe_parse_month
from app.classroom.services import report_service

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/{code}")
def report(code: str, month: str = "2026-09", date_from: str | None = None,
           date_to: str | None = None, db: Session = Depends(get_db)):
    return report_service.build_report(
        db, code, safe_parse_month(month),
        safe_parse_date(date_from, "开始日期") if date_from else None,
        safe_parse_date(date_to, "结束日期") if date_to else None,
    )
