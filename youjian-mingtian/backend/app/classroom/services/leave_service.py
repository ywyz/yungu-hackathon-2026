"""请假管理服务：连续请假段、续假合并、请假条生成与打印记录。"""
from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.models import AttendanceRecord, AuditLog, LeaveSegment, PrintRecord
from app.classroom.rules import calendar_rules as cal
from app.classroom.rules.note_rules import build_note_payload, paginate_notes
from app.classroom.services import refund_service, sickness_service
from app.classroom.services.errors import BizError


def _audit(db: Session, entity: str, entity_id: str, action: str, before, after, operator: str) -> None:
    db.add(AuditLog(
        entity=entity, entity_id=entity_id, action=action,
        before_json=json.dumps(before, ensure_ascii=False, default=str),
        after_json=json.dumps(after, ensure_ascii=False, default=str),
        operator=operator,
    ))


def _set_attendance(db: Session, child_id: int, d: date, am: str, pm: str,
                    operator: str, action: str) -> None:
    rec = repo.basic.record_for(db, child_id, d)
    before = None
    if rec is not None:
        before = {"date": cal.fmt_date(d), "am": rec.am_status, "pm": rec.pm_status}
        if rec.am_status == am and rec.pm_status == pm:
            return
        rec.am_status, rec.pm_status = am, pm
    else:
        rec = AttendanceRecord(child_id=child_id, date=d, am_status=am, pm_status=pm)
        db.add(rec)
        db.flush()
    _audit(db, "attendance", f"{child_id}:{cal.fmt_date(d)}", action,
           before, {"date": cal.fmt_date(d), "am": am, "pm": pm}, operator)


def _next_code(db: Session) -> str:
    n = repo.leaves.next_segment_number(db)
    return f"LS-{n:04d}"


def upsert_leave(db: Session, child, start: date, end: date, scope: str, leave_type: str,
                 reason: str, receiver: str, operator: str) -> LeaveSegment:
    workdays = repo.basic.all_workdays(db)
    if scope == "full":
        return _upsert_full(db, child, start, end, leave_type, reason, receiver, operator, workdays)
    return _upsert_half(db, child, start, scope, leave_type, reason, receiver, operator, workdays)


def _upsert_full(db: Session, child, start: date, end: date, leave_type: str,
                 reason: str, receiver: str, operator: str, workdays: list[date]) -> LeaveSegment:
    if start > end:
        raise BizError("开始日期不能晚于结束日期")
    seg_days = cal.working_days_in_range(workdays, start, end)
    if not seg_days:
        raise BizError("该日期范围内没有工作日，无法建立请假段")

    candidates = [
        s for s in repo.leaves.active_segments(db, child.id)
        if s.leave_type == leave_type and s.scope == "full"
    ]
    merge = [
        s for s in candidates
        if cal.spans_connected(cal.working_days_in_range(workdays, s.start_date, s.end_date), seg_days, workdays)
    ]

    before_amounts = refund_service.child_amounts(db, cal.fmt_date(seg_days[0])[:7])

    if merge:
        target = merge[0]
        all_days = set(seg_days)
        for s in merge:
            all_days |= set(cal.working_days_in_range(workdays, s.start_date, s.end_date))
        all_days = sorted(all_days)
        content_changed = (
            all_days[0] != target.start_date or all_days[-1] != target.end_date
            or (reason and reason != target.reason)
        )
        target.start_date, target.end_date = all_days[0], all_days[-1]
        for s in merge[1:]:
            s.active = False
            s.merged_into = target.code
            content_changed = True
            if s.print_status == "printed":
                target.print_status = "reprint_needed"
        # 范围内的半天段并入整天段
        for s in repo.leaves.active_segments(db, child.id):
            if s.scope != "full" and target.start_date <= s.start_date <= target.end_date and s.leave_type == leave_type:
                s.active = False
                s.merged_into = target.code
                content_changed = True
        if reason and reason != target.reason:
            target.reason = reason
        if receiver and receiver != target.receiver_teacher:
            target.receiver_teacher = receiver
        if content_changed:
            target.content_version += 1
            if target.print_status == "printed":
                target.print_status = "reprint_needed"
            target.updated_at = datetime.now()
            _audit(db, "leave", target.code, "续假/合并",
                   {"start": cal.fmt_date(target.start_date), "end": cal.fmt_date(target.end_date)},
                   {"start": cal.fmt_date(target.start_date), "end": cal.fmt_date(target.end_date)}, operator)
    else:
        target = LeaveSegment(
            code=_next_code(db), child_id=child.id, leave_type=leave_type,
            reason=reason, start_date=seg_days[0], end_date=seg_days[-1],
            scope="full", receiver_teacher=receiver,
        )
        db.add(target)
        db.flush()

    # 考勤同步：整段工作日全部视为该类型缺勤
    for d in cal.working_days_in_range(workdays, target.start_date, target.end_date):
        _set_attendance(db, child.id, d, leave_type, leave_type, operator, "请假登记/续假同步")

    if leave_type == "sick":
        sickness_service.ensure_followups(db, child.id, list(all_days if merge else seg_days),
                                           target.code, reason)

    # 退费更正流水
    affected_months = {cal.fmt_date(d)[:7] for d in (all_days if merge else seg_days)}
    for month in sorted(affected_months):
        after_amounts = refund_service.child_amounts(db, month)
        refund_service.log_refund_diffs(db, month, before_amounts, after_amounts,
                                        "请假登记/续假调整", f"请假段 {target.code}")

    return target


def _upsert_half(db: Session, child, d: date, scope: str, leave_type: str,
                 reason: str, receiver: str, operator: str, workdays: list[date]) -> LeaveSegment:
    if d not in workdays:
        raise BizError(f"{cal.fmt_date(d)} 不是工作日")
    before_amounts = refund_service.child_amounts(db, cal.fmt_date(d)[:7])

    # 同一天另外半天同类型 → 升级为全天段并与相邻全天段合并
    others = [s for s in repo.leaves.active_segments(db, child.id)
              if s.scope != "full" and s.start_date == d and s.leave_type == leave_type]
    if others:
        other = others[0]
        other.active = False
        other.merged_into = ""
        return _upsert_full(db, child, d, d, leave_type, reason or other.reason,
                            receiver or other.receiver_teacher, operator, workdays)

    existing = [s for s in repo.leaves.active_segments(db, child.id)
                if s.scope == scope and s.start_date == d and s.end_date == d]
    if existing:
        target = existing[0]
        if reason and reason != target.reason:
            target.reason = reason
            target.content_version += 1
            if target.print_status == "printed":
                target.print_status = "reprint_needed"
    else:
        target = LeaveSegment(
            code=_next_code(db), child_id=child.id, leave_type=leave_type,
            reason=reason, start_date=d, end_date=d, scope=scope, receiver_teacher=receiver,
        )
        db.add(target)
        db.flush()

    rec = repo.basic.record_for(db, child.id, d)
    am, pm = ("present", "present") if rec is None else (rec.am_status, rec.pm_status)
    if scope == "am":
        am = leave_type
    else:
        pm = leave_type
    _set_attendance(db, child.id, d, am, pm, operator, "半天请假登记")

    if leave_type == "sick":
        sickness_service.ensure_followups(db, child.id, [d], target.code, reason)

    after_amounts = refund_service.child_amounts(db, cal.fmt_date(d)[:7])
    refund_service.log_refund_diffs(db, cal.fmt_date(d)[:7], before_amounts, after_amounts,
                                    "半天请假登记", f"请假段 {target.code}")
    return target


def create_segment(db: Session, payload: dict, operator: str) -> LeaveSegment:
    child = repo.basic.get_child(db, payload["child_id"])
    if child is None:
        raise BizError("幼儿不存在")
    scope = payload.get("scope", "full")
    if scope not in ("full", "am", "pm"):
        raise BizError("请假时段不合法")
    leave_type = payload.get("leave_type", "personal")
    if leave_type not in ("sick", "personal", "other"):
        raise BizError("请假类型不合法")
    start = cal.safe_parse_date(payload.get("start"), "请假开始日期")
    end = cal.safe_parse_date(payload.get("end"), "请假结束日期") if scope == "full" else start
    if scope == "full" and end < start:
        raise BizError("请假结束日期不能早于开始日期")
    return upsert_leave(db, child, start, end, scope, leave_type,
                        payload.get("reason", ""), payload.get("receiver", ""), operator)


def extend_segment(db: Session, segment_id: int, new_end: str, operator: str) -> LeaveSegment:
    seg = repo.leaves.get_segment(db, segment_id)
    if seg is None or not seg.active:
        raise BizError("请假段不存在")
    if seg.scope != "full":
        raise BizError("半天请假暂不支持续假，请登记新的请假")
    new_end_d = cal.safe_parse_date(new_end, "续假结束日期")
    if new_end_d < seg.end_date:
        raise BizError("续假结束日期不能早于当前结束日期（提前返园请通过考勤更正处理）")
    child = repo.basic.get_child(db, seg.child_id)
    return upsert_leave(db, child, seg.start_date, new_end_d, "full", seg.leave_type,
                        seg.reason, seg.receiver_teacher, operator)


def segment_view(db: Session, s: LeaveSegment, month: str | None = None) -> dict:
    child = repo.basic.get_child(db, s.child_id)
    workdays = repo.basic.all_workdays(db)
    seg_days = cal.working_days_in_range(workdays, s.start_date, s.end_date)
    month_tuple = None
    if month:
        y, m = (int(x) for x in month.split("-"))
        month_tuple = (y, m)
    r_days = cal.refundable_days(seg_days, month_tuple)
    classroom = repo.basic.get_classroom(db)
    return {
        "id": s.id,
        "code": s.code,
        "child_id": s.child_id,
        "child_code": child.code if child else "",
        "child_name": child.name if child else "",
        "gender": child.gender if child else "",
        "class_name": classroom.name if classroom else "",
        "leave_type": s.leave_type,
        "reason": s.reason,
        "start_date": cal.fmt_date(s.start_date),
        "end_date": cal.fmt_date(s.end_date),
        "scope": s.scope,
        "scope_label": {"full": "全天", "am": "上午", "pm": "下午"}.get(s.scope, s.scope),
        "receiver_teacher": s.receiver_teacher,
        "apply_status": s.apply_status,
        "print_status": s.print_status,
        "content_version": s.content_version,
        "active": s.active,
        "merged_into": s.merged_into,
        "working_days": [cal.fmt_date(d) for d in seg_days],
        "working_days_count": len(seg_days),
        "refundable_days": [cal.fmt_date(d) for d in r_days],
        "refundable_count": len(r_days),
        "receipt_date": cal.fmt_date(cal.natural_day_before(s.start_date)),
    }


def list_segments(db: Session, month: str | None = None) -> list[dict]:
    segments = repo.leaves.all_segments(db)
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    views = [segment_view(db, s, month) for s in segments]
    views.sort(key=lambda v: (child_by_id.get(v["child_id"], None).code if v["child_id"] in child_by_id else "",
                               v["start_date"], v["code"]))
    return views


def note_payload(db: Session, segment_id: int) -> dict:
    seg = repo.leaves.get_segment(db, segment_id)
    if seg is None:
        raise BizError("请假段不存在")
    child = repo.basic.get_child(db, seg.child_id)
    classroom = repo.basic.get_classroom(db)
    workdays = repo.basic.all_workdays(db)
    seg_days = cal.working_days_in_range(workdays, seg.start_date, seg.end_date)
    payload = build_note_payload(
        classroom.name if classroom else "", child.code, child.name,
        seg.code, seg.receiver_teacher, seg.reason,
        seg.start_date, seg.end_date, seg.scope, len(seg_days), seg.content_version,
    )
    payload["print_status"] = seg.print_status
    payload["print_history"] = [
        {"printed_at": p.printed_at.isoformat(sep=" ", timespec="seconds") if p.printed_at else "",
         "printed_by": p.printed_by, "pages": p.pages, "result": p.result,
         "content_version": p.content_version}
        for p in repo.leaves.print_records_for(db, seg.id)
    ]
    return payload


def confirm_print(db: Session, segment_id: int, pages: int, result: str,
                  operator: str, note: str = "") -> dict:
    seg = repo.leaves.get_segment(db, segment_id)
    if seg is None:
        raise BizError("请假段不存在")
    if result not in ("success", "failed"):
        raise BizError("打印结果不合法")
    history = repo.leaves.print_records_for(db, seg.id)
    for p in history:
        if p.content_version == seg.content_version and p.result == "success":
            raise BizError("该版本请假条已确认打印成功，请勿重复确认；内容变更后可重新打印")
    payload = note_payload(db, segment_id)
    db.add(PrintRecord(
        segment_id=segment_id, printed_by=operator, pages=pages, result=result,
        content_version=seg.content_version, content_json=json.dumps(payload, ensure_ascii=False),
        note=note,
    ))
    seg.print_status = "printed" if result == "success" else "unprinted"
    db.flush()
    return {"ok": True}


def month_notes(db: Session, month: str) -> dict:
    """按幼儿名册顺序及请假开始日期排列的当月请假条，每页三张。"""
    y, m = (int(x) for x in month.split("-"))
    segments = [s for s in repo.leaves.active_segments(db)
                if s.start_date.year == y and s.start_date.month == m]
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    segments.sort(key=lambda s: (child_by_id[s.child_id].code, s.start_date))
    classroom = repo.basic.get_classroom(db)
    workdays = repo.basic.all_workdays(db)
    notes = []
    for s in segments:
        child = child_by_id[s.child_id]
        seg_days = cal.working_days_in_range(workdays, s.start_date, s.end_date)
        notes.append(build_note_payload(
            classroom.name if classroom else "", child.code, child.name,
            s.code, s.receiver_teacher, s.reason, s.start_date, s.end_date, s.scope,
            len(seg_days), s.content_version,
        ))
    return {"notes": notes, "pages": paginate_notes(notes)}


def audit_list(db: Session, month: str) -> list[dict]:
    logs = list(db.query(AuditLog).order_by(AuditLog.id.desc()))
    result = []
    for log in logs:
        after = json.loads(log.after_json or "{}")
        if isinstance(after, dict) and str(after.get("date", "")).startswith(month):
            result.append({
                "id": log.id, "entity": log.entity, "entity_id": log.entity_id,
                "action": log.action, "before": log.before_json, "after": log.after_json,
                "operator": log.operator,
                "created_at": log.created_at.isoformat(sep=" ", timespec="seconds") if log.created_at else "",
            })
    return result
