from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db
from app.classroom.rules import calendar_rules as cal
from app.classroom.schemas.requests import (
    BatchConfirmIn, CorrectIn, ExtendIn, PrintBatchIn, PrintConfirmIn, SegmentIn,
)
from app.classroom.services import leave_service

router = APIRouter(prefix="/leaves", tags=["leaves"])


@router.get("")
def list_leaves(month: str | None = None, db: Session = Depends(get_db)):
    return {"rows": leave_service.list_segments(db, month)}


@router.get("/queue")
def print_queue(month: str, db: Session = Depends(get_db)):
    """待打印队列：与当月相交、已核实且未印的有效版本（默认批量选择）。"""
    return leave_service.print_queue(db, cal.safe_parse_month(month))


@router.post("/print-batch")
def create_print_batch(payload: PrintBatchIn, db: Session = Depends(get_db)):
    """建立打印批次（每页三张，保存段号/版本/内容快照）；预览取消导出不记成功。"""
    return leave_service.create_print_batch(db, payload.segment_ids,
                                            cal.safe_parse_month(payload.month),
                                            payload.operator or "林老师")


@router.post("/print-batch/{batch_id}/confirm")
def confirm_print_batch(batch_id: int, payload: BatchConfirmIn, db: Session = Depends(get_db)):
    """按页确认打印结果：必须携带建批令牌；只有对应版本变为已打印；重试同一确认不重复记录。"""
    return leave_service.confirm_print_batch(db, batch_id, payload.results,
                                              payload.operator or "林老师",
                                              payload.confirm_token)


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
    # segment_uid / demo_epoch 用 getattr 读取，主线程在 schemas 补齐字段后即可透传
    return leave_service.confirm_print(
        db, segment_id, payload.pages, payload.result,
        payload.operator or "林老师", payload.note, payload.content_version,
        segment_uid=getattr(payload, "segment_uid", None),
        demo_epoch=getattr(payload, "demo_epoch", None),
    )
