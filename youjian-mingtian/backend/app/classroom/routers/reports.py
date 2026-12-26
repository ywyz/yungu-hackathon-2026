from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.classroom.db import get_db
from app.classroom.rules.calendar_rules import safe_parse_date, safe_parse_month
from app.classroom.services import report_service
from app.classroom.services.errors import BizError

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/{code}")
def report(code: str, month: str = "2026-09", date_from: str | None = None,
           date_to: str | None = None, db: Session = Depends(get_db)):
    # 日期区间只做一次解析与校验（服务层直接消费 date 对象，不再重复解析）
    if date_from is not None or date_to is not None:
        if date_from is None or date_to is None:
            raise BizError("开始与结束日期必须成对提供（缺一端无法确定区间）")
        fd = safe_parse_date(date_from, "开始日期")
        td = safe_parse_date(date_to, "结束日期")
        if td < fd:
            raise BizError("结束日期不能早于开始日期")
    else:
        fd = td = None
    return report_service.build_report(db, code, safe_parse_month(month), fd, td)
