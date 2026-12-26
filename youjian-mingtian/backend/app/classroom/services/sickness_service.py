"""因病缺勤追踪服务：登记行自动生成、家长联系、返园结束跟进。"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.models import ContactLog, SicknessFollowup
from app.classroom.rules.calendar_rules import adjacent_workday, fmt_date
from app.classroom.services.errors import BizError


def ensure_followups(db: Session, child_id: int, dates: list[date], segment_code: str = "",
                     reason: str = "") -> list[SicknessFollowup]:
    """为病缺日期逐日生成登记行（同一幼儿同一天只有一行）。

    连续工作日病缺归为同一事件 event_id；休息日不中断事件；跨月保持连续。
    """
    workdays = repo.basic.all_workdays(db)
    result = []
    for d in sorted(set(dates)):
        existing = repo.sickness.followup_on(db, child_id, d)
        if existing is not None:
            if segment_code and not existing.segment_code:
                existing.segment_code = segment_code
            result.append(existing)
            continue
        prev = repo.sickness.followup_on(db, child_id, adjacent_workday(workdays, d, -1)) \
            if adjacent_workday(workdays, d, -1) is not None else None
        if prev is not None:
            event_id = prev.event_id
        else:
            event_id = _next_event_id(db)
        row = SicknessFollowup(
            child_id=child_id, date=d, event_id=event_id,
            reason=reason or "", segment_code=segment_code,
        )
        db.add(row)
        db.flush()
        result.append(row)
    return result


def _next_event_id(db: Session) -> int:
    from sqlalchemy import func, select
    return (db.scalar(select(func.max(SicknessFollowup.event_id))) or 0) + 1


def _reason_display(db: Session, row: SicknessFollowup, default: str) -> str:
    seg = repo.leaves.get_segment_by_code(db, row.segment_code) if row.segment_code else None
    if seg is None:
        return row.reason or default
    suffix = {"am": "（上午）", "pm": "（下午）"}.get(seg.scope, "")
    return f"{seg.reason}{suffix}"


def list_view(db: Session, from_d: date | None = None, to_d: date | None = None,
              month: str | None = None) -> dict:
    classroom = repo.basic.get_classroom(db)
    if from_d is None or to_d is None:
        y, m = (int(x) for x in (month or "2026-09").split("-"))
        from_d = from_d or date(y, m, 1)
        to_d = to_d or date(y + (m == 12), (m % 12) + 1, 1) - __import__("datetime").timedelta(days=1)

    rows = repo.sickness.followups_between(db, from_d, to_d)
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    connected_events: set[int] = set()
    for row in rows:
        if repo.sickness.connected_count_in_event(db, row.event_id) > 0:
            connected_events.add(row.event_id)

    result_rows = []
    half_sessions = 0
    for row in rows:
        child = child_by_id.get(row.child_id)
        seg = repo.leaves.get_segment_by_code(db, row.segment_code) if row.segment_code else None
        if seg is None:
            half_sessions += 1  # 无段信息按一个时段计
        elif seg.scope == "full":
            half_sessions += 2
        else:
            half_sessions += 1
        contacts = repo.sickness.contacts_for(db, row.id)
        result_rows.append({
            "id": row.id,
            "date": fmt_date(row.date),
            "class_name": classroom.name if classroom else "",
            "child_id": row.child_id,
            "child_code": child.code if child else "",
            "child_name": child.name if child else "",
            "gender": child.gender if child else "",
            "reason": _reason_display(db, row, "因病缺勤"),
            "medical_status": row.medical_status,
            "medical_display": {"yes": "是", "no": "否"}.get(row.medical_status, "待核"),
            "current_condition": row.current_condition,
            "parent_name": row.parent_name,
            "caller_teacher": row.caller_teacher,
            "remark": row.remark,
            "status": row.status,
            "event_id": row.event_id,
            "segment_code": row.segment_code,
            "contact_count": len(contacts),
            "last_outcome": contacts[-1].outcome if contacts else "",
            "connected": row.event_id in connected_events,
        })

    pending_children = pending_contact_children(db)
    tracking_children = {r["child_code"] for r in result_rows if r["status"] == "tracking"}

    return {
        "from": fmt_date(from_d),
        "to": fmt_date(to_d),
        "rows": result_rows,
        "stats": {
            "children": len({r["child_id"] for r in result_rows}),
            "person_days": len(result_rows),
            "half_sessions": half_sessions,
            "pending_contact_count": len(pending_children),
            "pending_contact_children": pending_children,
            "tracking_children_count": len(tracking_children),
        },
    }


def add_contact(db: Session, followup_id: int, payload: dict, operator: str) -> dict:
    row = repo.sickness.followup(db, followup_id)
    if row is None:
        raise BizError("病缺登记不存在")
    outcome = payload.get("outcome")
    if outcome not in ("connected", "not_connected"):
        raise BizError("联系结果必须为已接通或未接通")

    parent_name = (payload.get("parent_name") or "").strip()
    medical = payload.get("medical_status") or ""
    condition = (payload.get("condition") or "").strip()

    if outcome == "not_connected" and (parent_name or medical or condition):
        raise BizError("未接通时不能填写家长姓名、就医情况或目前状况，也不能虚构反馈")

    next_reminder = payload.get("next_reminder") or None
    log = ContactLog(
        followup_id=followup_id,
        teacher=payload.get("teacher") or operator,
        outcome=outcome,
        parent_name=parent_name,
        feedback=condition,
        medical_status=medical,
        next_reminder=date.fromisoformat(next_reminder) if next_reminder else None,
        note=payload.get("note") or "",
    )
    db.add(log)

    if outcome == "connected":
        # 同日多次联系取最后一次有效反馈；未接通不清除已确认信息
        if parent_name:
            row.parent_name = parent_name
        if medical in ("yes", "no"):
            row.medical_status = medical
        if condition:
            row.current_condition = condition
        row.caller_teacher = log.teacher

    db.flush()
    return {"ok": True, "followup_id": followup_id}


def contacts_history(db: Session, followup_id: int) -> list[dict]:
    return [{
        "id": c.id,
        "occurred_at": c.occurred_at.isoformat(sep=" ", timespec="seconds") if c.occurred_at else "",
        "teacher": c.teacher,
        "outcome": c.outcome,
        "parent_name": c.parent_name,
        "feedback": c.feedback,
        "medical_status": c.medical_status,
        "next_reminder": fmt_date(c.next_reminder) if c.next_reminder else "",
        "note": c.note,
    } for c in repo.sickness.contacts_for(db, followup_id)]


def event_return(db: Session, event_id: int) -> dict:
    from sqlalchemy import select
    rows = list(db.scalars(select(SicknessFollowup).where(SicknessFollowup.event_id == event_id)))
    if not rows:
        raise BizError("病缺事件不存在")
    for row in rows:
        row.status = "returned"
    db.flush()
    return {"ok": True, "event_id": event_id, "rows": len(rows)}


def pending_contact_children(db: Session) -> list[dict]:
    """待联系家长：跟进中且整个事件尚无一次接通记录的幼儿。"""
    from sqlalchemy import select
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    rows = list(db.scalars(
        select(SicknessFollowup).where(SicknessFollowup.status == "tracking")
    ))
    events: dict[int, int] = {}
    for row in rows:
        events.setdefault(row.event_id, row.child_id)
    result = {}
    for event_id, child_id in events.items():
        if repo.sickness.connected_count_in_event(db, event_id) == 0:
            child = child_by_id.get(child_id)
            if child:
                result[child.code] = {"child_id": child_id, "child_code": child.code, "child_name": child.name}
    return sorted(result.values(), key=lambda x: x["child_code"])
