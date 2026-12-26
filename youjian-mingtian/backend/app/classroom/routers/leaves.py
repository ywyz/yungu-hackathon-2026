from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db
from app.classroom.schemas.requests import CorrectIn, ExtendIn, PrintConfirmIn, SegmentIn
from app.classroom.services import leave_service

router = APIRouter(prefix="/leaves", tags=["leaves"])


@router.get("")
def list_leaves(month: str | None = None, db: Session = Depends(get_db)):
    return {"rows": leave_service.list_segments(db, month)}


@router.post("")
def create_segment(payload: SegmentIn, db: Session = Depends(get_db)):
    seg = leave_service.create_segment(db, payload.model_dump(), payload.receiver)
    return {"ok": True, "code": seg.code, "id": seg.id}


@router.post("/{segment_id}/extend")
def extend(segment_id: int, payload: ExtendIn, db: Session = Depends(get_db)):
    seg = leave_service.extend_segment(db, segment_id, payload.end_date, payload.operator or "林老师")
    return {"ok": True, "code": seg.code, "end_date": str(seg.end_date),
            "content_version": seg.content_version, "print_status": seg.print_status}


@router.post("/{segment_id}/correct")
def correct(segment_id: int, payload: CorrectIn, db: Session = Depends(get_db)):
    """更正入口：改假别 / 提前返园 / 恢复出勤 / 撤销（审计留痕，保留旧版本）。"""
    return leave_service.correct_segment(db, segment_id, payload.model_dump(),
                                         payload.operator or "林老师")


@router.get("/{segment_id}/note")
def note(segment_id: int, db: Session = Depends(get_db)):
    return leave_service.note_payload(db, segment_id)


@router.get("/{segment_id}/prints")
def prints(segment_id: int, db: Session = Depends(get_db)):
    return {"rows": leave_service.note_payload(db, segment_id)["print_history"]}


@router.post("/{segment_id}/print")
def confirm_print(segment_id: int, payload: PrintConfirmIn, db: Session = Depends(get_db)):
    return leave_service.confirm_print(db, segment_id, payload.pages, payload.result,
                                       payload.operator or "林老师", payload.note)
