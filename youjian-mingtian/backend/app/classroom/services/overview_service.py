"""班务首页：今天需要处理什么。"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.rules import calendar_rules as cal
from app.classroom.services import attendance_service, refund_service, sickness_service


def overview(db: Session, d: date) -> dict:
    classroom = repo.basic.get_classroom(db)
    day = attendance_service.day_view(db, d)
    month = d.strftime("%Y-%m")

    pending_contacts = sickness_service.pending_contact_children(db)

    from app.classroom.services import leave_service
    workdays_all = repo.basic.all_workdays(db)
    notes_to_print = [
        s for s in repo.leaves.active_segments(db)
        if s.print_status in ("unprinted", "reprint_needed")
        and leave_service.effective_leave_days(db, s, workdays_all)
    ]

    y, m = d.year, d.month
    workdays = repo.basic.month_workdays(db, y, m)
    confirmed = {dc.date for dc in repo.basic.confirmations_for_month(db, y, m)}
    unconfirmed_days = [wd for wd in workdays if wd not in confirmed]

    children = repo.basic.list_children(db)
    assessments = {a.child_id: a for a in repo.finance.assessments_for(db, month)}
    afterschool_unassessed = [
        c for c in refund_service.afterschool_participants(db, month)
        if not refund_service.has_effective_assessment(assessments.get(c.id))
    ]
    account_pending = [c for c in children if c.refund_account_verified == "pending"]
    adjustments = repo.finance.adjustments_for(db, month)

    return {
        "meta": {
            "class_name": classroom.name if classroom else "",
            "teacher_name": classroom.teacher_name if classroom else "",
            "semester": classroom.semester if classroom else "",
            "date": cal.fmt_date(d),
            "day_code": day.get("day_code", ""),
            "month": month,
            "demo_notice": "虚构演示数据",
        },
        "attendance": day["counts"],
        "unconfirmed_children": day["pending_children"],
        "todos": {
            "pending_contact_count": len(pending_contacts),
            "pending_contact_children": pending_contacts,
            "notes_to_print": len(notes_to_print),
            "month_end": [
                {"label": "本月考勤未确认天数", "value": len(unconfirmed_days)},
                {"label": "晚托已缴费未核定人数", "value": len(afterschool_unassessed)},
                {"label": "收款资料待核人数", "value": len(account_pending)},
                {"label": "本月退费调整待复核笔数", "value": len(adjustments)},
            ],
        },
        # 只要当日是未确认的工作日即可确认，即使剩余 0 人（当日确认状态决定，不按剩余人数）
        "confirm_rest_available": day["is_workday"] and not day["confirmed"],
    }
