"""表格中心 01-11 号表的数据生成。"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.rules import calendar_rules as cal
from app.classroom.rules import refund_rules
from app.classroom.services import refund_service, sickness_service
from app.classroom.services.errors import BizError


def _label(status: str, mapping: dict, default: str) -> str:
    return mapping.get(status, default)


def report_01_to_05(db: Session, code: str, month: str | None = None) -> dict:
    classroom = repo.basic.get_classroom(db)
    name = classroom.name if classroom else ""
    children = repo.basic.list_children(db, active_only=False)
    assessments = {}
    if code == "04" and month:
        assessments = {a.child_id: a for a in repo.finance.assessments_for(db, month)}
    rows = []
    for c in children:
        if code == "01":
            rows.append({
                "child_code": c.code, "child_name": c.name, "gender": c.gender,
                "birth_date": cal.fmt_date(c.birth_date) if c.birth_date else "",
                "class_name": name,
                "enroll_date": cal.fmt_date(c.enroll_date) if c.enroll_date else "",
                "status_label": _label(c.status, {"active": "在园", "left": "离园", "transferred": "转班"}, c.status),
            })
        elif code == "02":
            rows.append({
                "child_code": c.code, "child_name": c.name, "gender": c.gender,
                "birth_date": cal.fmt_date(c.birth_date) if c.birth_date else "",
                "enroll_date": cal.fmt_date(c.enroll_date) if c.enroll_date else "",
                "guardian_name": c.guardian_name, "guardian_phone_alias": c.guardian_phone_alias,
                "payer_name": c.payer_name, "cardholder_alias": c.cardholder_alias,
            })
        elif code == "03":
            rows.append({
                "child_code": c.code, "child_name": c.name,
                "payment_label": _label(c.payment_status, {"paid": "已缴费", "pending": "待核", "none": "未登记"}, c.payment_status),
                "payer_name": c.payer_name, "cardholder_alias": c.cardholder_alias,
                "account_label": _label(c.refund_account_verified, {"verified": "已核验", "pending": "待核", "unverified": "未核验"}, c.refund_account_verified),
            })
        elif code == "04":
            a = assessments.get(c.id)
            if not c.afterschool_enrolled:
                assess_label, assess_count = "未参加晚托", None
            elif not c.afterschool_paid:
                assess_label, assess_count = "已报名未缴费", None
            elif a is None:
                assess_label, assess_count = "已缴费未核定", None
            elif a.zero_confirmed:
                assess_label, assess_count = "已确认零次", 0
            else:
                assess_label, assess_count = f"已核定 {a.count} 次", a.count
            rows.append({
                "child_code": c.code, "child_name": c.name,
                "enrolled_label": "已报名" if c.afterschool_enrolled else "未报名",
                "paid_label": "已缴费" if c.afterschool_paid else "未缴费",
                "assess_label": assess_label, "assess_count": assess_count,
            })
        elif code == "05":
            rows.append({
                "child_code": c.code, "child_name": c.name, "gender": c.gender,
                "insurance_label": "已登记" if c.insurance_status == "registered" else "未登记",
                "guardian_name": c.guardian_name,
            })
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
        # 草稿未确认标识与暂停定案：待核试算不输出为完整定案
        "attendance_pending": data["attendance_pending"],
        "pending_dates": data["pending_dates"],
        "hold": data["hold"],
    }


def _attendance_pending(db: Session, month: str) -> bool:
    y, m = (int(x) for x in month.split("-"))
    workdays = repo.basic.month_workdays(db, y, m)
    confirmed = {dc.date for dc in repo.basic.confirmations_for_month(db, y, m)}
    return any(d not in confirmed for d in workdays)


def _pending_dates(db: Session, month: str) -> list[str]:
    y, m = (int(x) for x in month.split("-"))
    workdays = repo.basic.month_workdays(db, y, m)
    confirmed = {dc.date for dc in repo.basic.confirmations_for_month(db, y, m)}
    return [cal.fmt_date(d) for d in workdays if d not in confirmed]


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
        "attendance_pending": _attendance_pending(db, month),
        "pending_dates": _pending_dates(db, month),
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
        "attendance_pending": data["attendance_pending"],
        "pending_dates": data["pending_dates"],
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
        # 09 与 06/08 共用状态字段，但核验使用各自的中行核验状态
        "attendance_pending": data["attendance_pending"],
        "cannot_compute": data["afterschool"]["cannot_compute"],
        "calendar_mismatch": data["calendar_mismatch"],
        "calendar_conflict": data["calendar_conflict"],
        "total_pending": data["afterschool"]["total_pending"],
        "account_pending": data["afterschool"]["account_pending"],
        "finalizable": data["afterschool"]["finalizable"],
        "assessment_conflicts": data["afterschool"]["assessment_conflicts"],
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
    # 11 号表不列已更正（改为事假等）的行：保留在病缺模块中可回看
    rows = [r for r in data["rows"] if r["status"] != "corrected"]
    return {"code": "11", "from": cal.fmt_date(fd), "to": cal.fmt_date(td),
            "rows": rows, "stats": data["stats"]}


def build_report(db: Session, code: str, month: str,
                 from_d: str | None = None, to_d: str | None = None) -> dict:
    if code in ("01", "02", "03", "04", "05"):
        return report_01_to_05(db, code, month)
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
