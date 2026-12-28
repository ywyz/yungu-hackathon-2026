"""因病缺勤追踪服务：登记行自动生成、家长联系、返园结束跟进。"""
from __future__ import annotations

import json
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.db import begin_write_transaction
from app.classroom.models import AuditLog, ContactLog, SicknessFollowup
from app.classroom.rules import calendar_rules as cal
from app.classroom.rules.calendar_rules import fmt_date
from app.classroom.services.errors import BizError

_MANUAL_RETURN_ENTITY = "sickness_manual_return"
_EVENT_SEQ_ENTITY = "sickness_event_seq"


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


def _segment_covers_sick_day(seg, d: date) -> bool:
    return bool(
        seg is not None and seg.active and not seg.merged_into
        and seg.leave_type == "sick" and seg.start_date <= d <= seg.end_date
    )


def _current_source(db: Session, child_id: int, d: date,
                    segment_code: str = "", reason: str = "") -> tuple[str, str]:
    """解析某日当前有效病缺来源：有效病假段优先；无有效段则清空段号并使用本次原因，绝不沿用撤销段。"""
    if segment_code:
        seg = repo.leaves.get_segment_by_code(db, segment_code)
        if _segment_covers_sick_day(seg, d):
            return seg.code, (seg.reason or reason or "")
    for seg in repo.leaves.active_segments(db, child_id):
        if _segment_covers_sick_day(seg, d):
            return seg.code, (seg.reason or reason or "")
    return "", (reason or "")


def _current_epoch(db: Session) -> int:
    classroom = repo.basic.get_classroom(db)
    return int(classroom.demo_epoch) if classroom and classroom.demo_epoch is not None else 1


def _manual_return_ids(db: Session, valid_fu_ids: set[int]) -> set[int]:
    """按审计顺序判断本次登记是否人工返园。日历重算改变事件编号时仍保留有效确认。"""
    if not valid_fu_ids:
        return set()
    rows = db.execute(
        select(AuditLog.entity_id, AuditLog.entity)
        .where(AuditLog.entity.in_((_MANUAL_RETURN_ENTITY, repo.sickness.REOPEN_ENTITY)),
               AuditLog.entity_id.in_([str(fid) for fid in valid_fu_ids]))
        .order_by(AuditLog.id)
    )
    manual = set()
    for fid, entity in rows:
        if entity == _MANUAL_RETURN_ENTITY:
            manual.add(int(fid))
        else:
            manual.discard(int(fid))
    return manual


def _reopen_followup(db: Session, row: SicknessFollowup) -> None:
    """复用当日登记行时记录旧电访截止编号。历史电访和返园审计均保留。"""
    last_call = db.scalar(select(func.max(ContactLog.id)).where(ContactLog.followup_id == row.id)) or 0
    db.add(AuditLog(
        entity=repo.sickness.REOPEN_ENTITY, entity_id=str(row.id), action="更正后重新登记病缺",
        before_json=json.dumps({"event_id": row.event_id, "child_id": row.child_id, "date": fmt_date(row.date)}),
        after_json=str(last_call), operator="系统",
    ))
    row.event_id = _next_event_id(db)
    row.status = "tracking"
    row.medical_status = "unknown"
    row.parent_name = row.current_condition = row.caller_teacher = row.remark = ""


def reconcile_child_followups(db: Session, child_id: int) -> None:
    """按当前园历工作日与有效病缺事实重新核对连续事件归属和事件级统一返园状态。

    - 仅把当前为园历工作日、班籍有效且仍有病缺事实的非 corrected 行纳入连续归并；休园日登记行
      保留原行不强行串联（避免休园日成为孤立行把相邻两天拆到不同组件）；
    - 连续工作日（中间无开放未请假/出勤工作日）且无自动返园界限的行归并为同一 event_id；
    - 同一人工确认返园批次的行保持原共享 event_id 与 returned 不拆段；人工返园边界不与后续新事件合并；
    - 非人工事件按真实出勤返园事实统一整组状态，绝不出现同事件一行跟进中一行已返园。
    """
    db.flush()
    workdays = repo.basic.all_workdays(db)
    workday_set = set(workdays)
    child_obj = repo.basic.get_child(db, child_id)
    fus = repo.sickness.followups_for_child(db, child_id)
    if not fus or child_obj is None:
        return
    manual_ids = _manual_return_ids(db, {f.id for f in fus})

    active_rows: list[SicknessFollowup] = []
    for fu in fus:
        if fu.status == "corrected" or fu.date not in workday_set:
            continue
        if not repo.basic.child_valid_on(db, child_obj, fu.date):
            continue
        rec = repo.basic.record_for(db, child_id, fu.date)
        if rec is not None and "sick" not in (rec.am_status, rec.pm_status):
            continue
        active_rows.append(fu)
    active_rows.sort(key=lambda f: f.date)

    comps: list[list[SicknessFollowup]] = []
    for fu in active_rows:
        if comps:
            a = comps[-1][-1]
            next_wd_ok = cal.adjacent_workday(workdays, a.date, 1) == fu.date
            if a.id in manual_ids or fu.id in manual_ids:
                # 人工返园后：仅原同一事件内当时休园未写审计、仍共享原 event_id 的历史行恢复时归回原事件；
                # 人工返园后新发生的新病缺（新 event_id）保持独立事件，不跨人工返园界限合并
                linked = next_wd_ok and a.event_id == fu.event_id
            else:
                linked = next_wd_ok and not _returns_after(db, child_id, a.date, workdays)
            if linked:
                comps[-1].append(fu)
                continue
        comps.append([fu])

    used_event_ids: set[int] = set()
    for comp in comps:
        candidates = sorted({f.event_id for f in comp if f.event_id and f.event_id not in used_event_ids})
        if candidates:
            keep = candidates[0]
        else:
            keep = _next_event_id(db)
            while keep in used_event_ids:
                keep = _next_event_id(db)
        _bump_event_seq_floor(db, keep)
        if any(f.id in manual_ids for f in comp):
            target_st = "returned"
        else:
            target_st = "returned" if any(_returns_after(db, child_id, f.date, workdays) for f in comp) else "tracking"
        for f in comp:
            f.event_id = keep
            f.status = target_st
        used_event_ids.add(keep)

    db.flush()


def ensure_followups(db: Session, child_id: int, dates: list[date], segment_code: str = "",
                     reason: str = "", explicit_reason: bool = False) -> list[SicknessFollowup]:
    """为病缺日期逐日生成登记行（同一幼儿同一天只有一行），并重新核对连续事件与返园状态。

    explicit_reason=True 表示教师通过登记例外主动提交了新的非空原因：在无申请跟进行上更新原因；
    默认 False（重复确认考勤/自动重算）保留原有无申请行原因。
    """
    workdays = repo.basic.all_workdays(db)
    result = []
    for d in sorted(set(dates)):
        existing = repo.sickness.followup_on(db, child_id, d)
        if existing is not None:
            rec = repo.basic.record_for(db, child_id, d)
            has_sick = rec is not None and "sick" in (rec.am_status, rec.pm_status)
            reopening = existing.status == "corrected" and has_sick
            has_seg_ref = bool(existing.segment_code)
            ref_seg = repo.leaves.get_segment_by_code(db, existing.segment_code) if has_seg_ref else None
            ref_stale = has_seg_ref and not _segment_covers_sick_day(ref_seg, d)
            if reopening or ref_stale or (segment_code and not has_seg_ref):
                src_code, src_reason = _current_source(db, child_id, d, segment_code, reason)
                if ref_stale:
                    # 旧段引用已失效（撤销/改假别/合并）：清空或改挂当前有效来源，绝不残留撤销段旧原因
                    existing.segment_code = src_code
                    existing.reason = src_reason or ""
                elif reopening:
                    existing.segment_code = src_code
                    # 无申请行重开且本次未给新原因时保留自身已有原因；有有效来源则用来源原因
                    existing.reason = src_reason or reason or (existing.reason if not src_code else "") or ""
                elif src_code:
                    existing.segment_code = src_code
                    existing.reason = src_reason or existing.reason or ""
            # 教师主动提交的新非空原因优先更新无申请行；其余既有无申请行保留原原因（重复确认不清空 NEW/REVISED）
            if explicit_reason and (reason or "").strip() and not existing.segment_code:
                existing.reason = reason.strip()
            if reopening:
                _reopen_followup(db, existing)
            result.append(existing)
            continue
        src_code, src_reason = _current_source(db, child_id, d, segment_code, reason)
        row = SicknessFollowup(
            child_id=child_id, date=d, event_id=_next_event_id(db),
            reason=src_reason or "", segment_code=src_code,
        )
        db.add(row)
        db.flush()
        result.append(row)
    _reconcile_or_relink_light(db, child_id)
    return result


def _reconcile_or_relink_light(db: Session, child_id: int) -> None:
    reconcile_child_followups(db, child_id)


def refresh_return_status(db: Session, child_id: int) -> None:
    """按实际考勤刷新返园状态：同一非人工事件内状态保持一致（人工确认返园与已更正行不动）。"""
    workdays = repo.basic.all_workdays(db)
    fus = repo.sickness.followups_for_child(db, child_id)
    if not fus:
        return
    manual_ids = _manual_return_ids(db, {f.id for f in fus})
    by_event: dict[int, list[SicknessFollowup]] = {}
    for fu in fus:
        if fu.status != "corrected":
            by_event.setdefault(fu.event_id, []).append(fu)
    changed = False
    for rows in by_event.values():
        if any(r.id in manual_ids for r in rows):
            continue
        if any(_returns_after(db, child_id, r.date, workdays) for r in rows):
            for r in rows:
                if r.status == "tracking":
                    r.status = "returned"
                    changed = True
    if changed:
        db.flush()


def relink_followups_after_split(db: Session, child_id: int, seg, groups, new_segments) -> None:
    """拆段后重挂病缺行：行指向新段代码；组间有返园界限，各组独立事件。"""
    if not groups:
        return
    day_to_code: dict[date, str] = {}
    for i, g in enumerate(groups):
        code = seg.code if i == 0 else new_segments[i - 1].code
        for d in g:
            day_to_code[d] = code
    for d, code in day_to_code.items():
        fu = repo.sickness.followup_on(db, child_id, d)
        if fu is not None:
            fu.segment_code = code
    reconcile_child_followups(db, child_id)


def _read_event_seq_floor(db: Session) -> int:
    raw = db.scalar(
        select(AuditLog.after_json).where(AuditLog.entity == _EVENT_SEQ_ENTITY)
        .order_by(AuditLog.id.desc()).limit(1)
    )
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


def _bump_event_seq_floor(db: Session, value: int) -> None:
    """把历史已分配事件编号高水位持久到 audit_logs（正常业务不归零、不因归并/撤销回落复用）。"""
    cur = _read_event_seq_floor(db)
    if value > cur:
        db.add(AuditLog(
            entity=_EVENT_SEQ_ENTITY, entity_id="global", action="病缺事件编号水位",
            before_json="", after_json=str(value), operator="系统",
        ))
        db.flush()


def _next_event_id(db: Session) -> int:
    cur_max = db.scalar(select(func.max(SicknessFollowup.event_id))) or 0
    nxt = max(cur_max, _read_event_seq_floor(db)) + 1
    _bump_event_seq_floor(db, nxt)
    return nxt


def _reason_display(db: Session, row: SicknessFollowup, default: str) -> str:
    seg = repo.leaves.get_segment_by_code(db, row.segment_code) if row.segment_code else None
    if seg is None or not _segment_covers_sick_day(seg, row.date):
        return row.reason or default
    suffix = {"am": "（上午）", "pm": "（下午）"}.get(seg.scope, "")
    return f"{seg.reason}{suffix}"


def _row_formal_facts(db: Session, row: SicknessFollowup, child, workday_set: set[date]) -> tuple[bool, bool, bool]:
    rec = repo.basic.record_for(db, row.child_id, row.date)
    am_sick = bool(rec and rec.am_status == "sick")
    pm_sick = bool(rec and rec.pm_status == "sick")
    roster_valid = child is not None and repo.basic.child_valid_on(db, child, row.date)
    is_workday = row.date in workday_set
    actual_sick = (am_sick or pm_sick) if rec is not None else True
    formal = row.status != "corrected" and roster_valid and is_workday and actual_sick
    return formal, am_sick, pm_sick


def _eligible_event_followup_ids(db: Session, event_id: int) -> set[int]:
    rows = list(db.scalars(select(SicknessFollowup).where(SicknessFollowup.event_id == event_id)))
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    workday_set = set(repo.basic.all_workdays(db))
    ids: set[int] = set()
    for r in rows:
        if _row_formal_facts(db, r, child_by_id.get(r.child_id), workday_set)[0]:
            ids.add(r.id)
    return ids


def list_view(db: Session, from_d: date | None = None, to_d: date | None = None,
              month: str | None = None) -> dict:
    classroom = repo.basic.get_classroom(db)
    if from_d is None or to_d is None:
        y, m = (int(x) for x in (month or "2026-09").split("-"))
        from_d = from_d or date(y, m, 1)
        to_d = to_d or date(y + (m == 12), (m % 12) + 1, 1) - __import__("datetime").timedelta(days=1)

    rows = repo.sickness.followups_between(db, from_d, to_d)
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    workday_set = set(repo.basic.all_workdays(db))
    epoch = _current_epoch(db)
    connected_events: set[int] = set()
    checked_events: set[int] = set()
    for row in rows:
        if row.event_id in checked_events:
            continue
        checked_events.add(row.event_id)
        elig_ids = _eligible_event_followup_ids(db, row.event_id)
        if repo.sickness.connected_count_in_event(db, row.event_id, elig_ids) > 0:
            connected_events.add(row.event_id)

    result_rows = []
    for row in rows:
        child = child_by_id.get(row.child_id)
        seg = repo.leaves.get_segment_by_code(db, row.segment_code) if row.segment_code else None
        seg_valid = _segment_covers_sick_day(seg, row.date)
        contacts = repo.sickness.contacts_for(db, row.id, current_only=True)
        formal, am_sick, pm_sick = _row_formal_facts(db, row, child, workday_set)
        display_code = row.segment_code if (row.status == "corrected" or seg_valid) else ""
        result_rows.append({
            "id": row.id,
            "date": fmt_date(row.date),
            "class_name": classroom.name if classroom else "",
            "child_id": row.child_id,
            "child_code": child.code if child else "",
            "child_name": child.name if child else "",
            "gender": child.gender if child else "",
            "demo_epoch": epoch,
            "reason": _reason_display(db, row, "因病缺勤"),
            "medical_status": row.medical_status,
            "medical_display": {"yes": "是", "no": "否"}.get(row.medical_status, "待核"),
            "current_condition": row.current_condition,
            "parent_name": row.parent_name,
            "caller_teacher": row.caller_teacher,
            "remark": row.remark,
            "status": row.status,
            "event_id": row.event_id,
            "segment_code": display_code,
            "contact_count": len(contacts),
            "last_outcome": contacts[-1].outcome if contacts else "",
            "connected": row.event_id in connected_events,
            "am_sick": am_sick,
            "pm_sick": pm_sick,
            "in_formal_report": formal,
        })

    valid_rows = [r for r in result_rows if r["in_formal_report"]]

    def _sessions(r) -> int:
        if r["am_sick"] and r["pm_sick"]:
            return 2
        if r["am_sick"] or r["pm_sick"]:
            return 1
        return 2 if (seg_scope_full(r)) else 1

    def seg_scope_full(r) -> bool:
        seg = repo.leaves.get_segment_by_code(db, r["segment_code"]) if r["segment_code"] else None
        return bool(seg and seg.scope == "full" and _segment_covers_sick_day(seg, date.fromisoformat(r["date"])))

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
    # 第一段（无写锁快路径）：校验基本参数、检查提交标识——外部测试/时序注入可在锁外停顿而不持锁
    row0 = repo.sickness.followup(db, followup_id)
    if row0 is None:
        raise BizError("病缺登记不存在或已随演示重置失效，本次操作未写入")
    outcome = payload.get("outcome")
    if outcome not in ("connected", "not_connected"):
        raise BizError("联系结果必须为已接通或未接通")
    teacher = (payload.get("teacher") or operator or "").strip()
    if not teacher:
        raise BizError("请确认本次实际电访的老师姓名")
    submission_id = (payload.get("submission_id") or "").strip()
    if submission_id and repo.sickness.contact_by_submission(db, followup_id, submission_id) is not None:
        return {"ok": True, "followup_id": followup_id, "deduplicated": True}

    # 第二段（受保护写事务）：持有 SQLite 写锁后重新核对身份、状态、有效病缺事实与重复提交
    db.expire_all()
    begin_write_transaction(db)
    fresh_cols = db.execute(
        select(SicknessFollowup.id, SicknessFollowup.child_id, SicknessFollowup.date,
               SicknessFollowup.event_id, SicknessFollowup.status)
        .where(SicknessFollowup.id == followup_id)
    ).one_or_none()
    if fresh_cols is None:
        raise BizError("病缺登记不存在或已随演示重置失效，本次操作未写入")

    epoch = _current_epoch(db)
    if payload.get("child_id") is not None and int(payload["child_id"]) != int(fresh_cols[1]):
        raise BizError("电访目标幼儿身份不匹配：该登记不属于所选幼儿，本次操作已作废且未写入")
    d_str = payload.get("date") or ""
    if d_str and d_str != fmt_date(fresh_cols[2]):
        raise BizError("电访目标病缺日期不匹配：登记日期已变化，请刷新列表后重新操作")
    if payload.get("event_id") is not None and int(payload["event_id"]) != int(fresh_cols[3]):
        raise BizError("电访目标病缺事件已变化，旧操作已失效，请刷新列表后重新操作")
    if payload.get("demo_epoch") is not None and int(payload["demo_epoch"]) != epoch:
        raise BizError("演示轮次已变化（旧页面/旧弹窗所属轮次已失效）：请刷新列表后重新电访")

    row = repo.sickness.followup(db, followup_id)
    child = repo.basic.get_child(db, row.child_id)
    workday_set = set(repo.basic.all_workdays(db))
    if row.status == "corrected" or not _row_formal_facts(db, row, child, workday_set)[0]:
        raise BizError("该病缺记录已更正、失效或当日非有效病缺工作日，不能新增电访")

    # 锁内再次查重：并发的同 submission_id 串行后只保留一条历史；不同标识正常追加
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
        c.outcome == "connected" for c in repo.sickness.contacts_for(db, followup_id, current_only=True)
    )
    if outcome == "connected":
        row.parent_name = parent_name
        row.medical_status = medical if medical in ("yes", "no") else "unknown"
        row.current_condition = condition
        row.caller_teacher = teacher
        row.remark = note
    else:
        if prior_connected:
            pass
        else:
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


def _row_has_sick_record(db: Session, row: SicknessFollowup) -> bool:
    rec = repo.basic.record_for(db, row.child_id, row.date)
    return bool(rec and "sick" in (rec.am_status, rec.pm_status))


def event_return(db: Session, event_id: int, payload: dict | None = None) -> dict:
    """结束指定病缺事件的跟进：绑定当前轮次、幼儿与原登记行（followup_id），只结束仍有效的病缺行。

    - 携带 followup_id（前端弹窗快照）：先核实该原登记行属于本事件与幼儿、日期一致且当前仍有
      有效病缺事实；已更正/休园失效的原行一律拒绝零写入；同一事件内其它休园历史行不否决有效行；
    - 未携带 followup_id 的旧脚本：若事件含因病缺事实消失而已更正的行则视为有歧义拒绝；
      否则只更新当前仍具有效病缺事实的跟进中行，整组无有效事实时拒绝。
    """
    payload = payload or {}
    db.expire_all()
    begin_write_transaction(db)

    epoch = _current_epoch(db)
    if payload.get("demo_epoch") is not None and int(payload["demo_epoch"]) != epoch:
        raise BizError("演示轮次已变化（旧事件所属轮次已失效）：不能确认返园，请刷新后重新操作")

    rows = list(db.scalars(select(SicknessFollowup).where(SicknessFollowup.event_id == event_id)))
    if not rows:
        raise BizError("病缺事件不存在或已失效（事件编号不作新事件复用），不能确认返园")
    if payload.get("child_id") is not None:
        cid = int(payload["child_id"])
        owned = [r for r in rows if r.child_id == cid]
        if not owned:
            raise BizError("目标幼儿不属于该病缺事件，不能执行返园操作")
        rows = owned

    workday_set = set(repo.basic.all_workdays(db))
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}

    def _formal(r: SicknessFollowup) -> bool:
        return r.status != "corrected" and _row_formal_facts(db, r, child_by_id.get(r.child_id), workday_set)[0]

    if payload.get("followup_id") is not None:
        target = next((r for r in rows if r.id == int(payload["followup_id"])), None)
        if target is None:
            raise BizError("原病缺登记行不属于该病缺事件或所选幼儿，旧返园操作已失效（零写入）")
        if payload.get("date") and payload["date"] != fmt_date(target.date):
            raise BizError("原病缺登记行日期已变化，旧返园操作已失效，请刷新列表后重新操作（零写入）")
        if target.status == "corrected" or not _formal(target):
            raise BizError("原病缺登记行已更正、当日休园或无实际病缺事实，旧返园操作无效（零写入）")
        if target.status == "returned":
            return {"ok": True, "event_id": event_id, "rows": 0, "already_returned": True}
        # 原登记行有效：只结束同事件内当前仍有效且跟进中的病缺行，休园/更正历史行保持原状
        tracking_rows = [r for r in rows if r.status == "tracking" and _formal(r)]
    else:
        # 旧式未指明原登记行的请求：若同事件存在实际病缺已消失的被更正行，无法排除旧弹窗误点，拒绝
        if any(r.status == "corrected" and not _row_has_sick_record(db, r) for r in rows):
            raise BizError("该病缺事件含已更正且已无实际病缺的原登记行，请指定当前有效登记行后再确认返园（零写入）")
        tracking_rows = [r for r in rows if r.status == "tracking" and _formal(r)]
        if not tracking_rows:
            if any(r.status == "corrected" for r in rows):
                raise BizError("该病缺记录已更正且不再处于跟进状态，不能通过返园操作重新生效；已更正历史保持不变")
            if any(r.status == "tracking" for r in rows):
                raise BizError("目标病缺当日已休园、不在有效班籍或已无实际病缺，当前病缺无效，不能确认返园（零写入）")
            return {"ok": True, "event_id": event_id, "rows": 0, "already_returned": True}

    for row in tracking_rows:
        row.status = "returned"
        db.add(AuditLog(
            entity=_MANUAL_RETURN_ENTITY, entity_id=str(row.id), action="人工确认返园",
            before_json="tracking",
            after_json=json.dumps({"child_id": row.child_id, "date": fmt_date(row.date),
                                   "event_id": event_id, "demo_epoch": epoch, "status": "returned"},
                                  ensure_ascii=False),
            operator="林老师",
        ))
    db.flush()
    return {"ok": True, "event_id": event_id, "rows": len(tracking_rows)}


def pending_contact_children(db: Session) -> list[dict]:
    """待联系家长：发生日有效班籍内且为园历工作日、当日仍有实际病缺且事件未接通的跟进中幼儿。"""
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    workday_set = set(repo.basic.all_workdays(db))
    rows = list(db.scalars(
        select(SicknessFollowup).where(SicknessFollowup.status == "tracking")
    ))
    events: dict[int, int] = {}
    for row in rows:
        if not _row_formal_facts(db, row, child_by_id.get(row.child_id), workday_set)[0]:
            continue
        events.setdefault(row.event_id, row.child_id)
    result = {}
    for event_id, child_id in events.items():
        elig_ids = _eligible_event_followup_ids(db, event_id)
        if repo.sickness.connected_count_in_event(db, event_id, elig_ids) == 0:
            child = child_by_id.get(child_id)
            if child:
                result[child.code] = {"child_id": child_id, "child_code": child.code, "child_name": child.name}
    return sorted(result.values(), key=lambda x: x["child_code"])
