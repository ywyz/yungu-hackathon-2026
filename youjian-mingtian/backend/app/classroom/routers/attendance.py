from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.db import get_db, get_write_db
from app.classroom.rules import calendar_rules as cal
from app.classroom.schemas.requests import ConfirmIn, ExceptionIn
from app.classroom.services import attendance_service
from app.classroom.services.leave_service import audit_list

router = APIRouter(prefix="/attendance", tags=["attendance"])


@router.get("/day")
def day(date: str, db: Session = Depends(get_db)):
    return attendance_service.day_view(db, cal.safe_parse_date(date, "考勤日期"))


@router.get("/month")
def month(month: str, db: Session = Depends(get_db)):
    return attendance_service.month_view(db, cal.safe_parse_month(month))


@router.post("/exception")
def exception(payload: ExceptionIn, db: Session = Depends(get_write_db)):
    classroom = repo.basic.get_classroom(db)
    operator = payload.receiver or (classroom.teacher_name if classroom else "")
    return attendance_service.register_exception(db, payload.model_dump(), operator)


@router.post("/confirm")
def confirm(payload: ConfirmIn, db: Session = Depends(get_write_db)):
    classroom = repo.basic.get_classroom(db)
    operator = payload.operator or (classroom.teacher_name if classroom else "")
    return attendance_service.confirm_rest(db, cal.safe_parse_date(payload.date, "确认日期"), operator)


@router.get("/audit")
def audit(month: str, db: Session = Depends(get_db)):
    return {"rows": audit_list(db, cal.safe_parse_month(month))}


@router.get("/child/{child_id}")
def child_detail(child_id: int, month: str, db: Session = Depends(get_db)):
    return attendance_service.child_month_detail(db, child_id, cal.safe_parse_month(month))
