from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.db import get_db, get_write_db
from app.classroom.models import Classroom
from app.classroom.schemas.requests import CalendarDayIn, ClassroomIn, MonthConfigIn
from app.classroom.rules import calendar_rules as cal
from app.classroom.services import attendance_service, finance_service
from app.classroom.services.errors import BizError

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("")
def settings(db: Session = Depends(get_db)):
    classroom = repo.basic.get_classroom(db)
    return {
        "classroom": {
            "name": classroom.name if classroom else "",
            "teacher_name": classroom.teacher_name if classroom else "",
            "semester": classroom.semester if classroom else "",
            "school_year": classroom.school_year if classroom else "",
            "demo_focus_date": classroom.demo_focus_date if classroom else "",
        },
        "months": [c.month for c in repo.finance.month_configs(db)],
    }


@router.put("/classroom")
def update_classroom(payload: ClassroomIn, db: Session = Depends(get_db)):
    classroom = repo.basic.get_classroom(db)
    if classroom is None:
        raise BizError("尚未初始化演示数据")
    old_name = classroom.name
    classroom.name = payload.name
    classroom.teacher_name = payload.teacher_name
    classroom.semester = payload.semester
    classroom.school_year = payload.school_year
    if payload.demo_focus_date:
        classroom.demo_focus_date = payload.demo_focus_date
    db.flush()
    # 班级名是请假条纸面内容：变化即升版（新版本待打）；同名不升版（P3）
    if classroom.name != old_name:
        from app.classroom.services import leave_service
        leave_service.bump_paper_versions(
            db, repo.leaves.active_segments(db), classroom.teacher_name,
            f"班级名称修改：{old_name} → {classroom.name}",
        )
    return {"ok": True}


@router.get("/month-config")
def get_month_config(month: str, db: Session = Depends(get_db)):
    return finance_service.get_month_config(db, cal.safe_parse_month(month))


@router.put("/month-config")
def update_month_config(month: str, payload: MonthConfigIn, db: Session = Depends(get_write_db)):
    return finance_service.update_month_config(db, cal.safe_parse_month(month),
                                               payload.model_dump(exclude={"operator"}, exclude_none=True),
                                               payload.operator or "林老师")


@router.get("/calendar")
def calendar(month: str, db: Session = Depends(get_db)):
    return attendance_service.month_view(db, cal.safe_parse_month(month))


@router.put("/calendar-day")
def update_calendar_day(payload: CalendarDayIn, db: Session = Depends(get_write_db)):
    return finance_service.update_calendar_day(db, payload.date, payload.is_workday)


@router.get("/months")
def months(db: Session = Depends(get_db)):
    return {"months": attendance_service.available_months(db)}
