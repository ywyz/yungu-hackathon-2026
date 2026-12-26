from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db
from app.classroom.services import report_service

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/{code}")
def report(code: str, month: str = "2026-09", date_from: str | None = None,
           date_to: str | None = None, db: Session = Depends(get_db)):
    return report_service.build_report(db, code, month, date_from, date_to)
