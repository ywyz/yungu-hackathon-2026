from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db, get_write_db
from app.classroom.services import demo_service

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/reset")
def reset(db: Session = Depends(get_write_db)):
    return demo_service.reset(db)


@router.post("/confirm-rest")
def confirm_rest(db: Session = Depends(get_write_db)):
    return demo_service.confirm_rest(db, "林老师")


@router.post("/extend-ding")
def extend_ding(db: Session = Depends(get_db)):
    return demo_service.extend_ding(db, "林老师")


@router.post("/afterschool-ding-15")
def afterschool_ding_15(db: Session = Depends(get_write_db)):
    return demo_service.assess_ding_15(db, "林老师")


@router.post("/crossmonth")
def crossmonth(db: Session = Depends(get_db)):
    return demo_service.load_crossmonth(db, "林老师")
