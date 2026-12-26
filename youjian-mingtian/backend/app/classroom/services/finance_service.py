"""班级设置：月度配置（费率/工作日/分档）、晚托核定、园历。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.models import MonthConfig
from app.classroom.services import refund_service
from app.classroom.services.errors import BizError


def assess_afterschool(db: Session, child_id: int, month: str, count: int | None,
                       zero_confirmed: bool, operator: str, note: str = "") -> dict:
    child = repo.basic.get_child(db, child_id)
    if child is None:
        raise BizError("幼儿不存在")
    if not child.afterschool_enrolled or not child.afterschool_paid:
        raise BizError("该幼儿未参加晚托或未缴费，无需核定")
    if repo.finance.month_config(db, month) is None:
        raise BizError(f"缺少 {month} 的月度配置")
    before = refund_service.child_amounts(db, month)
    a = repo.finance.get_assessment(db, child_id, month)
    if a is None:
        from app.classroom.models import AfterschoolAssessment
        a = AfterschoolAssessment(child_id=child_id, month=month)
        db.add(a)
    a.count = 0 if zero_confirmed else (count or 0)
    a.zero_confirmed = zero_confirmed
    a.assessed_by = operator
    a.assessed_at = datetime.now()
    a.note = note
    db.flush()
    after = refund_service.child_amounts(db, month)
    refund_service.log_refund_diffs(db, month, before, after, "晚托核定更新", note or "老师修改晚托请假核定次数")
    return {"ok": True, "child_id": child_id, "month": month,
            "count": a.count, "zero_confirmed": a.zero_confirmed}


def get_month_config(db: Session, month: str) -> dict:
    cfg = repo.finance.month_config(db, month)
    if cfg is None:
        raise BizError(f"缺少 {month} 的月度配置")
    return {
        "month": cfg.month, "meal_rate_cents": cfg.meal_rate_cents, "workdays": cfg.workdays,
        "care_base_cents": cfg.care_base_cents, "afterschool_fee_cents": cfg.afterschool_fee_cents,
        "care_tiers": cfg.care_tiers or [], "rule_version": cfg.rule_version,
    }


def update_month_config(db: Session, month: str, payload: dict, operator: str) -> dict:
    cfg = repo.finance.month_config(db, month)
    if cfg is None:
        cfg = MonthConfig(month=month, care_tiers=[])
        db.add(cfg)
    before = refund_service.child_amounts(db, month) if repo.finance.month_config(db, month) else {}

    changed = []
    if "meal_rate_cents" in payload and payload["meal_rate_cents"] != cfg.meal_rate_cents:
        changed.append(f"伙食费日单价 {cfg.meal_rate_cents}→{payload['meal_rate_cents']}")
        cfg.meal_rate_cents = int(payload["meal_rate_cents"])
    if "care_base_cents" in payload and payload["care_base_cents"] != cfg.care_base_cents:
        changed.append(f"保教费月基数 {cfg.care_base_cents}→{payload['care_base_cents']}")
        cfg.care_base_cents = int(payload["care_base_cents"])
    if "afterschool_fee_cents" in payload and payload["afterschool_fee_cents"] != cfg.afterschool_fee_cents:
        changed.append(f"晚托月费 {cfg.afterschool_fee_cents}→{payload['afterschool_fee_cents']}")
        cfg.afterschool_fee_cents = int(payload["afterschool_fee_cents"])
    if "workdays" in payload and payload["workdays"] != cfg.workdays:
        changed.append(f"当月工作日 {cfg.workdays}→{payload['workdays']}")
        cfg.workdays = int(payload["workdays"])
    if "care_tiers" in payload and payload["care_tiers"] != (cfg.care_tiers or []):
        changed.append("保教费分档调整")
        cfg.care_tiers = payload["care_tiers"]
    if "rule_version" in payload and payload["rule_version"]:
        cfg.rule_version = str(payload["rule_version"])
    db.flush()

    after = refund_service.child_amounts(db, month)
    refund_service.log_refund_diffs(db, month, before, after, "月度财务配置调整", "；".join(changed))
    return {"ok": True, "month": month, "changed": changed}


def update_calendar_day(db: Session, day_str: str, is_workday: bool) -> dict:
    from app.classroom.models import CalendarDay
    from app.classroom.rules.calendar_rules import safe_parse_date
    d = safe_parse_date(day_str, "园历日期")
    cd = db.scalar(__import__("sqlalchemy").select(CalendarDay).where(CalendarDay.date == d))
    if cd is None:
        cd = CalendarDay(date=d, is_workday=is_workday)
        db.add(cd)
    else:
        cd.is_workday = is_workday
    db.flush()
    return {"ok": True, "date": day_str, "is_workday": is_workday}
