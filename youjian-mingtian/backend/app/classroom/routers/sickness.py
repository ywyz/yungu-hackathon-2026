from __future__ import annotations

from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db, get_write_db
from app.classroom.rules import calendar_rules as cal
from app.classroom.schemas.requests import ContactIn, EventReturnIn
from app.classroom.services import sickness_service
from app.classroom.services.errors import BizError

router = APIRouter(prefix="/sickness", tags=["sickness"])


@router.get("")
def list_sickness(month: str | None = None, date_from: str | None = None,
                  date_to: str | None = None, db: Session = Depends(get_db)):
    # 与 /api/reports/11 统一：起止日期成对提供、合法且不倒置；支持单独 month 查询
    if (date_from is None) != (date_to is None):
        raise BizError("开始与结束日期必须成对提供（缺一端无法确定区间）")
    if date_from is not None and date_to is not None:
        fd = cal.safe_parse_date(date_from, "开始日期")
        td = cal.safe_parse_date(date_to, "结束日期")
        if td < fd:
            raise BizError("结束日期不能早于开始日期")
    else:
        fd = td = None
    if month is not None:
        cal.safe_parse_month(month)
    return sickness_service.list_view(db, fd, td, month)


@router.post("/{followup_id}/contact")
def add_contact(followup_id: int, payload: ContactIn, db: Session = Depends(get_db)):
    # 电访人必须由老师在每次联系时确认，不再默认填班主任；写锁在 service 内于复核前开启并由 get_db 提交
    return sickness_service.add_contact(db, followup_id, payload.model_dump(), "")


@router.get("/{followup_id}/contacts")
def contacts(followup_id: int, db: Session = Depends(get_db)):
    return {"rows": sickness_service.contacts_history(db, followup_id)}


@router.post("/event/{event_id}/return")
def event_return(event_id: int, payload: EventReturnIn | None = Body(default=None),
                 db: Session = Depends(get_db)):
    return sickness_service.event_return(db, event_id, payload.model_dump() if payload else {})
