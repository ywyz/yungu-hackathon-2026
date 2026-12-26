from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db
from app.classroom.rules import calendar_rules as cal
from app.classroom.schemas.requests import ContactIn
from app.classroom.services import sickness_service
from app.classroom.services.errors import BizError

router = APIRouter(prefix="/sickness", tags=["sickness"])


@router.get("")
def list_sickness(month: str | None = None, date_from: str | None = None,
                  date_to: str | None = None, db: Session = Depends(get_db)):
    fd = cal.safe_parse_date(date_from, "开始日期") if date_from else None
    td = cal.safe_parse_date(date_to, "结束日期") if date_to else None
    if fd is not None and td is not None and td < fd:
        raise BizError("结束日期不能早于开始日期")
    if month:
        cal.safe_parse_month(month)
    return sickness_service.list_view(db, fd, td, month)


@router.post("/{followup_id}/contact")
def add_contact(followup_id: int, payload: ContactIn, db: Session = Depends(get_db)):
    return sickness_service.add_contact(db, followup_id, payload.model_dump(),
                                        payload.teacher or "林老师")


@router.get("/{followup_id}/contacts")
def contacts(followup_id: int, db: Session = Depends(get_db)):
    return {"rows": sickness_service.contacts_history(db, followup_id)}


@router.post("/event/{event_id}/return")
def event_return(event_id: int, db: Session = Depends(get_db)):
    return sickness_service.event_return(db, event_id)
