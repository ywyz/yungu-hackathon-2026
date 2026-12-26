"""表格中心 01-11 号表的数据生成。"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.rules import calendar_rules as cal
from app.classroom.rules import refund_rules
from app.classroom.services import refund_service, sickness_service
from app.classroom.services.errors import BizError


def _child_row(child, classroom_name: str) -> dict:
    return {
        "child_id": child.id, "child_code": child.code, "child_name": child.name,
        "gender": child.gender,
        "birth_date": cal.fmt_date(child.birth_date) if child.birth_date else "",
        "class_name": classroom_name,
        "enroll_date": cal.fmt_date(child.enroll_date) if child.enroll_date else "",
        "status": child.status,
        "guardian_name": child.guardian_name,
        "guardian_phone_alias": child.guardian_phone_alias,
        "payer_name": child.payer_name,
        "cardholder_alias": child.cardholder_alias,
        "payment_status": child.payment_status,
        "afterschool_enrolled": child.afterschool_enrolled,
        "afterschool_paid": child.afterschool_paid,
        "insurance_status": child.insurance_status,
        "refund_account_verified": child.refund_account_verified,
    }


def report_01_to_05(db: Session, code: str) -> dict:
    classroom = repo.basic.get_classroom(db)
    name = classroom.name if classroom else ""
    children = repo.basic.list_children(db, active_only=False)
    rows = [_child_row(c, name) for c in children]
    return {"code": code, "rows": rows, "class_name": name}


def report_06(db: Session, month: str) -> dict:
    data = refund_service.compute(db, month)
    return {
        "code": "06",
        "month": month,
        "class_name": data["class_name"],
        "teacher_name": data["teacher_name"],
        "rows": data["care"]["rows"],
        "total_cents": data["care"]["total_cents"],
        "config": data["config"],
        "tier_conflict": data["tier_conflict"],
        "tier_conflicts": data["tier_conflicts"],
    }


def report_07(db: Session, month: str) -> dict:
    """月度请假统计：每段在当月存在可计退日期（扣除首日后 ≥1 天）生成一行。"""
    y, m = (int(x) for x in month.split("-"))
    classroom = repo.basic.get_classroom(db)
    # 段工作日用全局工作日计算，跨月段首日只扣除一次
    workdays = repo.basic.all_workdays(db)
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    segments = repo.leaves.active_segments(db)
    rows = []
    for s in sorted(segments, key=lambda s: (child_by_id[s.child_id].code, s.start_date, s.id)):
        if s.scope != "full":
            continue
        seg_days = cal.working_days_in_range(workdays, s.start_date, s.end_date)
        r_days = cal.refundable_days(seg_days, (y, m))
        if not r_days:
            continue
        child = child_by_id[s.child_id]
        rows.append({
            "class_name": classroom.name if classroom else "",
            "teacher_name": classroom.teacher_name if classroom else "",
            "child_code": child.code,
            "child_name": child.name,
            "segment_code": s.code,
            "count": len(r_days),
            "dates": [cal.fmt_date(d) for d in r_days],
            "receipt_date": cal.fmt_date(cal.natural_day_before(s.start_date)),
        })
    return {
        "code": "07",
        "month": month,
        "rows": rows,
        "total_count": sum(r["count"] for r in rows),
    }


def report_08(db: Session, month: str) -> dict:
    data = refund_service.compute(db, month)
    return {
        "code": "08",
        "month": month,
        "class_name": data["class_name"],
        "rows": data["meal"]["rows"],
        "total_days": data["meal"]["total_days"],
        "total_cents": data["meal"]["total_cents"],
        "rate_cents": data["config"]["meal_rate_cents"],
    }


def report_09(db: Session, month: str) -> dict:
    data = refund_service.compute(db, month)
    return {
        "code": "09",
        "month": month,
        "class_name": data["class_name"],
        "teacher_name": data["teacher_name"],
        "rows": data["afterschool"]["rows"],
        "total_cents": data["afterschool"]["total_cents"],
        "config": data["config"],
    }


def report_10(db: Session, month: str) -> dict:
    from app.classroom.services import leave_service
    return {"code": "10", "month": month, **leave_service.month_notes(db, month)}


def report_11(db: Session, month: str | None = None,
              from_d: str | None = None, to_d: str | None = None) -> dict:
    if from_d and to_d:
        fd, td = cal.parse_date(from_d), cal.parse_date(to_d)
    else:
        y, m = (int(x) for x in (month or "2026-09").split("-"))
        fd = date(y, m, 1)
        td = date(y + (m == 12), (m % 12) + 1, 1) - __import__("datetime").timedelta(days=1)
    data = sickness_service.list_view(db, fd, td)
    return {"code": "11", "from": cal.fmt_date(fd), "to": cal.fmt_date(td),
            "rows": data["rows"], "stats": data["stats"]}


def build_report(db: Session, code: str, month: str,
                 from_d: str | None = None, to_d: str | None = None) -> dict:
    if code in ("01", "02", "03", "04", "05"):
        return report_01_to_05(db, code)
    if code == "06":
        return report_06(db, month)
    if code == "07":
        return report_07(db, month)
    if code == "08":
        return report_08(db, month)
    if code == "09":
        return report_09(db, month)
    if code == "10":
        return report_10(db, month)
    if code == "11":
        return report_11(db, month, from_d, to_d)
    raise BizError(f"未知的表格编号 {code}")
