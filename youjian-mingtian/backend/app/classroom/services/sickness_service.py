"""因病缺勤追踪服务：登记行自动生成、家长联系、返园结束跟进。"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.models import ContactLog, SicknessFollowup
from app.classroom.rules import calendar_rules as cal
from app.classroom.rules.calendar_rules import fmt_date
from app.classroom.services.errors import BizError


def _returns_after(db: Session, child_id: int, d: date, workdays: list[date]) -> bool:
    """d 日的病缺之后是否已有实际出勤（返园界限）。"""
    rec = repo.basic.record_for(db, child_id, d)
    if rec is None:
        return False
    if rec.am_status in cal.ABSENT_STATUSES and rec.pm_status == cal.PRESENT:
        # 上午病缺、下午已出勤 → 当日返园
        return True
    if rec.pm_status in cal.ABSENT_STATUSES:
        nxt = cal.adjacent_workday(workdays, d, 1)
        if nxt is not None:
            nrec = repo.basic.record_for(db, child_id, nxt)
            if nrec is not None and nrec.am_status == cal.PRESENT:
                # 下午/全天病缺，下一工作日已出勤
                return True
    return False


def ensure_followups(db: Session, child_id: int, dates: list[date], segment_code: str = "",
                     reason: str = "") -> list[SicknessFollowup]:
    """为病缺日期逐日生成登记行（同一幼儿同一天只有一行）。

    按园历与实际返园界限归并事件：连续工作日病缺（正序、倒序或中间补录）
    归为同一事件 event_id；休息日不中断；跨月保持连续；出现返园界限则新起一段。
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
        prev_wd = cal.adjacent_workday(workdays, d, -1)
        next_wd = cal.adjacent_workday(workdays, d, 1)
        prev_fu = repo.sickness.followup_on(db, child_id, prev_wd) if prev_wd else None
        next_fu = repo.sickness.followup_on(db, child_id, next_wd) if next_wd else None
        # 返园界限：前一日病缺后已出勤、或本日病缺后已出勤 → 不与相邻日期归并
        prev_ok = prev_fu is not None and not _returns_after(db, child_id, prev_wd, workdays)
        next_ok = next_fu is not None and not _returns_after(db, child_id, d, workdays)
        if prev_ok and next_ok and prev_fu.event_id != next_fu.event_id:
            # 中间补录桥接两段：合并为前一事件
            for r in db.scalars(select(SicknessFollowup)
                                .where(SicknessFollowup.event_id == next_fu.event_id)):
                r.event_id = prev_fu.event_id
            inherit = prev_fu.event_id
        elif prev_ok:
            inherit = prev_fu.event_id
        elif next_ok:
            inherit = next_fu.event_id
        else:
            inherit = _next_event_id(db)
        row = SicknessFollowup(
            child_id=child_id, date=d, event_id=inherit,
            reason=reason or "", segment_code=segment_code,
        )
        db.add(row)
        db.flush()
        result.append(row)
    return result


def refresh_return_status(db: Session, child_id: int) -> None:
    """按实际考勤刷新返园状态：病缺之后出现出勤 → 事件相应行结束跟进。"""
    workdays = repo.basic.all_workdays(db)
    fus = repo.sickness.followups_for_child(db, child_id)
    if not fus:
        return
    returned_dates: set[date] = set()
    for fu in fus:
        if fu.status != "tracking":
            continue
        if _returns_after(db, child_id, fu.date, workdays):
            # 该日及其之前的同事件行均为已返园
            returned_dates.add(fu.date)
            for earlier in fus:
                if earlier.event_id == fu.event_id and earlier.date <= fu.date:
                    returned_dates.add(earlier.date)
    for fu in fus:
        if fu.status == "tracking" and fu.date in returned_dates:
            fu.status = "returned"
    if returned_dates:
        db.flush()


def relink_followups_after_split(db: Session, child_id: int, seg, groups, new_segments) -> None:
    """拆段后重挂病缺行：行指向新段代码；组间有返园界限，各组独立事件。

    - 每组连续工作日归属同一事件；组间（被恢复的出勤日隔开）不归并；
    - 事件原有行全部落在同一组内时沿用原事件（保留联系归属），否则另起新事件。
    """
    if not groups:
        return
    day_to_code: dict[date, str] = {}
    for i, g in enumerate(groups):
        code = seg.code if i == 0 else new_segments[i - 1].code
        for d in g:
            day_to_code[d] = code
    fus: dict[date, SicknessFollowup] = {}
    event_members: dict[int, list[date]] = {}
    for d in day_to_code:
        fu = repo.sickness.followup_on(db, child_id, d)
        if fu is not None:
            fus[d] = fu
            event_members.setdefault(fu.event_id, []).append(d)
    for d, fu in fus.items():
        fu.segment_code = day_to_code[d]
    for g in groups:
        group_set = set(g)
        gfus = [fus[d] for d in g if d in fus]
        if not gfus:
            continue
        keep = None
        for f in gfus:
            members = set(event_members.get(f.event_id, []))
            if members and members <= group_set:
                keep = f.event_id
                break
        if keep is None:
            db.flush()  # 先落库，避免下一组取到同一个 max
            keep = _next_event_id(db)
        for f in gfus:
            f.event_id = keep
        db.flush()
    db.flush()


def _next_event_id(db: Session) -> int:
    from sqlalchemy import func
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
    for row in rows:
        child = child_by_id.get(row.child_id)
        seg = repo.leaves.get_segment_by_code(db, row.segment_code) if row.segment_code else None
        contacts = repo.sickness.contacts_for(db, row.id)
        rec = repo.basic.record_for(db, row.child_id, row.date)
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
            # 按核实后的实际病缺半天（来自考勤，非申请计划）
            "am_sick": bool(rec and rec.am_status == "sick"),
            "pm_sick": bool(rec and rec.pm_status == "sick"),
        })

    # 更正（如改为事假）的行保留展示与联系历史，但不计入正式跟进统计
    valid_rows = [r for r in result_rows if r["status"] != "corrected"]

    def _sessions(r) -> int:
        if r["am_sick"] and r["pm_sick"]:
            return 2
        if r["am_sick"] or r["pm_sick"]:
            return 1
        # 考勤缺失（如周末补登或未确认）退回按段口径
        return 2 if (seg_scope_full(r)) else 1

    def seg_scope_full(r) -> bool:
        seg = repo.leaves.get_segment_by_code(db, r["segment_code"]) if r["segment_code"] else None
        return bool(seg and seg.scope == "full")

    half_sessions = sum(_sessions(r) for r in valid_rows)
    pending_children = pending_contact_children(db)
    tracking_children = {r["child_code"] for r in valid_rows if r["status"] == "tracking"}

    return {
        "from": fmt_date(from_d),
        "to": fmt_date(to_d),
        "rows": result_rows,
        "stats": {
            "children": len({r["child_id"] for r in valid_rows}),
            "person_days": len(valid_rows),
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

    teacher = (payload.get("teacher") or operator or "").strip()
    if not teacher:
        raise BizError("请确认本次实际电访的老师姓名")

    # 同一次提交（防连点）不重复记录；真正再次联系用新标识
    submission_id = (payload.get("submission_id") or "").strip()
    if submission_id and repo.sickness.contact_by_submission(db, followup_id, submission_id) is not None:
        return {"ok": True, "followup_id": followup_id, "deduplicated": True}

    parent_name = (payload.get("parent_name") or "").strip()
    medical = payload.get("medical_status") or ""
    condition = (payload.get("condition") or "").strip()

    if outcome == "not_connected" and (parent_name or medical or condition):
        raise BizError("未接通时不能填写家长姓名、就医情况或目前状况，也不能虚构反馈")

    note = (payload.get("note") or "").strip()
    next_reminder = payload.get("next_reminder") or None
    log = ContactLog(
        followup_id=followup_id,
        teacher=teacher,
        outcome=outcome,
        parent_name=parent_name,
        feedback=condition,
        medical_status=medical,
        next_reminder=date.fromisoformat(next_reminder) if next_reminder else None,
        note=note,
        submission_id=submission_id,
    )
    db.add(log)

    prior_connected = any(
        c.outcome == "connected" for c in repo.sickness.contacts_for(db, followup_id)
    )
    if outcome == "connected":
        # 接听人、老师、就医与状况从本次有效反馈一起取，不拼接不同通话
        row.parent_name = parent_name
        row.medical_status = medical if medical in ("yes", "no") else "unknown"
        row.current_condition = condition
        row.caller_teacher = teacher
        # 接通后清除失效的未接通提示（K 记录本次接通的备注，可空）
        row.remark = note
    else:
        # 未接通：只另记尝试与提醒（ContactLog），不混用老师、不覆盖已核反馈
        if prior_connected:
            # 已有有效反馈：G-K 全部保持最近一次有效反馈，不改行
            pass
        else:
            # 仅未接通：J 保留真实电访老师、K 记录必要备注；家长/就医/状况不编造
            row.caller_teacher = teacher
            row.remark = note or "未接通，稍后重拨"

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
