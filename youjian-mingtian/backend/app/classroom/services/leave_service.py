"""请假管理服务：连续请假段、续假合并、请假条生成与打印记录。"""
from __future__ import annotations

import json
import secrets
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.models import AttendanceRecord, AuditLog, LeaveSegment, PrintBatch, PrintRecord
from app.classroom.rules import calendar_rules as cal
from app.classroom.rules.note_rules import build_note_payload, paginate_notes
from app.classroom.services import refund_service, sickness_service
from app.classroom.services.errors import BizError

TYPE_LABELS = {"sick": "病假", "personal": "事假", "other": "其他"}
SCOPE_LABELS = {"full": "全天", "am": "上午", "pm": "下午"}


def _audit(db: Session, entity: str, entity_id: str, action: str, before, after, operator: str) -> None:
    db.add(AuditLog(
        entity=entity, entity_id=entity_id, action=action,
        before_json=json.dumps(before, ensure_ascii=False, default=str),
        after_json=json.dumps(after, ensure_ascii=False, default=str),
        operator=operator,
    ))


def _focus_date(db: Session) -> date:
    from app.classroom.services import demo_service
    return demo_service.focus_date(db)


def _months_of(days: list[date]) -> set[str]:
    return {cal.fmt_date(d)[:7] for d in days}


def _reopen_corrected_followups(db: Session, child_id: int, days: list[date], seg_code: str) -> None:
    """重新登记病假后：原有更正（corrected）行不能让新病缺被跳过。

    按实际考勤重开为跟进中并重挂当前有效段；返园界限由 refresh_return_status 收回。
    """
    changed = False
    for d in days:
        fu = repo.sickness.followup_on(db, child_id, d)
        if fu is None:
            continue
        rec = repo.basic.record_for(db, child_id, d)
        if rec is None or "sick" not in (rec.am_status, rec.pm_status):
            continue
        if fu.status == "corrected":
            fu.status = "tracking"
            changed = True
        if seg_code and fu.segment_code != seg_code:
            fu.segment_code = seg_code
            changed = True
    if changed:
        db.flush()
        sickness_service.refresh_return_status(db, child_id)


def _snapshot_amounts(db: Session, months: set[str]) -> dict[str, dict]:
    """逐月保存更正前的退费快照（跨月各自独立，不再复用首月金额）。"""
    return {m: refund_service.child_amounts(db, m) for m in sorted(months)}


def _log_month_diffs(db: Session, before_by_month: dict, reason: str, detail: str,
                     operator: str = "") -> None:
    for m, before in before_by_month.items():
        after = refund_service.child_amounts(db, m)
        refund_service.log_refund_diffs(db, m, before, after, reason, detail, operator)


def _sync_attendance(db: Session, child_id: int, days: list[date], scope: str, leave_type: str,
                     operator: str, action: str) -> None:
    """把段内已到处理日的日期同步为对应缺勤；未来计划只预填，不提前点名。

    已有考勤记录（当日已确认）的日期即使晚于演示聚焦日也必须同步——
    已确认日期不可因晚于聚焦日而跳过。
    """
    focus = _focus_date(db)
    for d in days:
        rec = repo.basic.record_for(db, child_id, d)
        if d > focus and rec is None:
            continue
        am, pm = (rec.am_status, rec.pm_status) if rec else (None, None)
        if scope == "full":
            am, pm = leave_type, leave_type
        elif scope == "am":
            am = leave_type
            pm = pm if pm is not None else "present"
        else:
            pm = leave_type
            am = am if am is not None else "present"
        _set_attendance(db, child_id, d, am, pm, operator, action)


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
    # 实际出勤变化可能构成返园界限：同步结束病缺跟进
    sickness_service.refresh_return_status(db, child_id)


def _next_code(db: Session) -> str:
    n = repo.leaves.next_segment_number(db)
    return f"LS-{n:04d}"


def bump_paper_versions(db: Session, segments, operator: str, reason: str) -> int:
    """名册/班级等纸面内容变更：受影响的活跃假条升版并保留旧快照（P3）。

    姓名、班级等是请假条纸面内容：变化即 content_version +1；已印过的转入
    reprint_needed（新版本待打）；相同内容重复保存不调用本函数（不升版）。
    """
    bumped = 0
    for s in segments:
        before = {"name/内容": reason, "content_version": s.content_version}
        s.content_version += 1
        if s.print_status == "printed":
            s.print_status = "reprint_needed"
        s.updated_at = datetime.now()
        _audit(db, "leave", s.code, "纸面内容变更", before,
               {"content_version": s.content_version, "reason": reason}, operator)
        bumped += 1
    if bumped:
        db.flush()
    return bumped


def upsert_leave(db: Session, child, start: date, end: date, scope: str, leave_type: str,
                  reason: str, receiver: str, operator: str) -> LeaveSegment:
    workdays = repo.basic.all_workdays(db)
    _validate_roster_days(db, child, workdays, start, end, scope)
    if scope == "full":
        return _upsert_full(db, child, start, end, leave_type, reason, receiver, operator, workdays)
    return _upsert_half(db, child, start, scope, leave_type, reason, receiver, operator, workdays)


STATUS_LABELS = {"active": "在园", "left": "离园", "transferred": "转班"}


def _validate_roster_days(db: Session, child, workdays: list[date],
                          start: date, end: date, scope: str) -> None:
    """请假日期必须落在幼儿发生日有效班籍内：入园前、离园/转班生效日后拒绝。"""
    days = cal.working_days_in_range(workdays, start, end) if scope == "full" else [start]
    if not days:
        return  # 无工作日的情况由后续建段校验拒绝
    if child.enroll_date:
        pre_enroll = [d for d in days if d < child.enroll_date]
        if pre_enroll:
            raise BizError(
                f"请假日期早于入园日期 {cal.fmt_date(child.enroll_date)}"
                f"（{cal.fmt_date(pre_enroll[0])} 等 {len(pre_enroll)} 个工作日），入园前不得登记请假"
            )
    if child.status != "active":
        label = STATUS_LABELS.get(child.status, child.status)
        if child.exit_date:
            after_exit = [d for d in days if d >= child.exit_date]
            if after_exit:
                raise BizError(
                    f"该幼儿已{label}（生效日期 {cal.fmt_date(child.exit_date)}），"
                    f"{cal.fmt_date(after_exit[0])} 起不在有效班籍内，不能登记请假"
                )
        else:
            raise BizError(
                f"该幼儿已标记{label}但缺少离园/转班生效日期，班籍待核："
                "请先在名册补录生效日期后再登记请假"
            )


def _detect_conflicts(db: Session, child_id: int, seg_days: list[date], leave_type: str,
                      workdays: list[date]) -> None:
    """同一幼儿同一核定日只允许一个假类：异类重叠直接阻止并给出具体日期。"""
    conflicts = []
    for s in repo.leaves.active_segments(db, child_id):
        if s.leave_type == leave_type:
            continue  # 同类整段/半天走合并或并入
        s_days = cal.working_days_in_range(workdays, s.start_date, s.end_date)
        overlap = sorted(set(s_days) & set(seg_days))
        if overlap:
            scope = SCOPE_LABELS.get(s.scope, s.scope)
            dates = "、".join(cal.fmt_date(d) for d in overlap)
            conflicts.append(
                f"{cal.fmt_date(s.start_date)}~{cal.fmt_date(s.end_date)} 的{scope}"
                f"{TYPE_LABELS.get(s.leave_type, s.leave_type)}段 {s.code} 与本次"
                f"{TYPE_LABELS.get(leave_type, leave_type)}重叠：{dates}"
            )
    if conflicts:
        raise BizError("请假日期与已有假段冲突，同一天只能登记一种假别，请先通过更正入口处理：" + "；".join(conflicts))


def _upsert_full(db: Session, child, start: date, end: date, leave_type: str,
                 reason: str, receiver: str, operator: str, workdays: list[date]) -> LeaveSegment:
    if start > end:
        raise BizError("开始日期不能晚于结束日期")
    seg_days = cal.working_days_in_range(workdays, start, end)
    if not seg_days:
        raise BizError("该日期范围内没有工作日，无法建立请假段")
    _detect_conflicts(db, child.id, seg_days, leave_type, workdays)

    candidates = [
        s for s in repo.leaves.active_segments(db, child.id)
        if s.leave_type == leave_type and s.scope == "full"
    ]
    merge = [
        s for s in candidates
        if cal.spans_connected(cal.working_days_in_range(workdays, s.start_date, s.end_date), seg_days, workdays)
    ]

    involved_days = list(seg_days)
    for s in merge:
        involved_days += cal.working_days_in_range(workdays, s.start_date, s.end_date)
    for s in repo.leaves.active_segments(db, child.id):
        if s.scope != "full" and s.start_date in set(seg_days) and s.leave_type == leave_type:
            involved_days.append(s.start_date)
    before_amounts = _snapshot_amounts(db, _months_of(involved_days))

    if merge:
        target = merge[0]
        all_days = set(seg_days)
        for s in merge:
            all_days |= set(cal.working_days_in_range(workdays, s.start_date, s.end_date))
        all_days = sorted(all_days)
        audit_before = {
            "start": cal.fmt_date(target.start_date), "end": cal.fmt_date(target.end_date),
            "type": target.leave_type, "scope": target.scope,
        }
        content_changed = (
            all_days[0] != target.start_date or all_days[-1] != target.end_date
            or (reason and reason != target.reason)
            # 收条老师是纸面内容：变化即升版（P3）
            or (receiver and receiver != target.receiver_teacher)
        )
        target.start_date, target.end_date = all_days[0], all_days[-1]
        for s in merge[1:]:
            s.active = False
            s.merged_into = target.code
            content_changed = True
            if s.print_status == "printed":
                target.print_status = "reprint_needed"
        if reason and reason != target.reason:
            target.reason = reason
        if receiver and receiver != target.receiver_teacher:
            target.receiver_teacher = receiver
        if content_changed:
            target.content_version += 1
            if target.print_status == "printed":
                target.print_status = "reprint_needed"
            target.updated_at = datetime.now()
            _audit(db, "leave", target.code, "续假/合并", audit_before,
                   {"start": cal.fmt_date(target.start_date), "end": cal.fmt_date(target.end_date),
                    "type": target.leave_type, "scope": target.scope}, operator)
    else:
        target = LeaveSegment(
            code=_next_code(db), child_id=child.id, leave_type=leave_type,
            reason=reason, start_date=seg_days[0], end_date=seg_days[-1],
            scope="full", receiver_teacher=receiver,
        )
        db.add(target)
        db.flush()

    # 范围内的同类半天段并入整天段（新建与合并两种情况都要处理）
    for s in repo.leaves.active_segments(db, child.id):
        if s.id != target.id and s.scope != "full" and target.start_date <= s.start_date <= target.end_date \
                and s.leave_type == leave_type:
            s.active = False
            s.merged_into = target.code
            if s.print_status == "printed":
                target.print_status = "reprint_needed"
            target.content_version += 1
            target.updated_at = datetime.now()
            # 病缺登记行的段引用随合并更新
            if leave_type == "sick":
                fu = repo.sickness.followup_on(db, child.id, s.start_date)
                if fu is not None and fu.segment_code == s.code:
                    fu.segment_code = target.code

    # 考勤同步：已到处理日的日期按段同步缺勤；未来计划不提前点名
    _sync_attendance(db, child.id, cal.working_days_in_range(workdays, target.start_date, target.end_date),
                     "full", leave_type, operator, "请假登记/续假同步")

    if leave_type == "sick":
        focus = _focus_date(db)
        sick_days = [d for d in (all_days if merge else seg_days) if d <= focus]
        if sick_days:
            sickness_service.ensure_followups(db, child.id, sick_days, target.code, reason)
        # 撤销/更正后重登：原有 corrected 行按实际考勤重开并重挂有效段
        _reopen_corrected_followups(
            db, child.id,
            cal.working_days_in_range(workdays, target.start_date, target.end_date), target.code,
        )

    # 退费更正流水：按各自月份比较，重复提交零新增
    _log_month_diffs(db, before_amounts, "请假登记/续假调整", f"请假段 {target.code}", operator)
    return target


def _upsert_half(db: Session, child, d: date, scope: str, leave_type: str,
                 reason: str, receiver: str, operator: str, workdays: list[date]) -> LeaveSegment:
    if d not in workdays:
        raise BizError(f"{cal.fmt_date(d)} 不是工作日")
    actives = repo.leaves.active_segments(db, child.id)

    # 该日已有整天段：同类幂等返回，异类需走更正
    covering = [s for s in actives if s.scope == "full" and s.start_date <= d <= s.end_date]
    for s in covering:
        if s.leave_type == leave_type:
            return s
        raise BizError(
            f"{cal.fmt_date(d)} 已有全天{TYPE_LABELS.get(s.leave_type, s.leave_type)}假段 {s.code}，"
            f"改假别请通过更正入口处理"
        )

    halves = [s for s in actives if s.scope != "full" and s.start_date <= d <= s.end_date]
    same = [s for s in halves if s.scope == scope]
    if same:
        target = same[0]
        if target.leave_type != leave_type:
            raise BizError(
                f"{cal.fmt_date(d)} 已登记{SCOPE_LABELS[scope]}{TYPE_LABELS.get(target.leave_type, target.leave_type)}"
                f"假段 {target.code}，改假别请通过更正入口处理"
            )
        if reason and reason != target.reason:
            before_amounts = _snapshot_amounts(db, _months_of([d]))
            target.reason = reason
            target.content_version += 1
            if target.print_status == "printed":
                target.print_status = "reprint_needed"
            target.updated_at = datetime.now()
            _audit(db, "leave", target.code, "补充原因",
                   {"reason": reason}, {"reason": reason, "operator": operator}, operator)
            _log_month_diffs(db, before_amounts, "请假登记调整", f"请假段 {target.code}", operator)
        return target

    # 另一半天同类：不能拼成全天，需教师核实整日事实
    other = [s for s in halves if s.scope != scope]
    for s in other:
        if s.leave_type == leave_type:
            raise BizError(
                f"{cal.fmt_date(d)} 已登记{SCOPE_LABELS[s.scope]}{TYPE_LABELS[leave_type]}，"
                f"不能把两个半天累加为全天；确需全天更正，请教师核实整日事实后登记全天请假"
            )

    before_amounts = _snapshot_amounts(db, _months_of([d]))
    target = LeaveSegment(
        code=_next_code(db), child_id=child.id, leave_type=leave_type,
        reason=reason, start_date=d, end_date=d, scope=scope, receiver_teacher=receiver,
    )
    db.add(target)
    db.flush()

    _sync_attendance(db, child.id, [d], scope, leave_type, operator, "半天请假登记")

    if leave_type == "sick" and d <= _focus_date(db):
        sickness_service.ensure_followups(db, child.id, [d], target.code, reason)
    if leave_type == "sick":
        _reopen_corrected_followups(db, child.id, [d], target.code)

    _log_month_diffs(db, before_amounts, "半天请假登记", f"请假段 {target.code}", operator)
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
        raise BizError("续假结束日期不能早于当前结束日期（提前返园请通过更正入口处理）")
    child = repo.basic.get_child(db, seg.child_id)
    return upsert_leave(db, child, seg.start_date, new_end_d, "full", seg.leave_type,
                        seg.reason, seg.receiver_teacher, operator)


# ── 更正入口：改假别 / 提前返园 / 恢复出勤 / 撤销 ──

def correct_segment(db: Session, segment_id: int, payload: dict, operator: str) -> dict:
    seg = repo.leaves.get_segment(db, segment_id)
    if seg is None or not seg.active:
        raise BizError("请假段不存在或已撤销")
    action = payload.get("action")
    reason = (payload.get("reason") or "").strip()
    if not reason:
        raise BizError("更正必须填写原因（保存操作者、原因与前后值）")
    if action == "change_type":
        return _correct_change_type(db, seg, payload, reason, operator)
    if action == "early_return":
        return _correct_restore(db, seg, payload.get("date"), None, reason, operator, "更正:提前返园")
    if action == "revoke":
        return _correct_restore(db, seg, None, "all", reason, operator, "更正:撤销请假")
    if action == "restore_days":
        return _correct_restore(db, seg, None, payload.get("dates") or [], reason, operator, "更正:恢复出勤")
    raise BizError("更正操作不合法（支持改假别、提前返园、恢复出勤、撤销）")


def _correct_change_type(db: Session, seg: LeaveSegment, payload: dict, reason: str, operator: str) -> dict:
    new_type = payload.get("leave_type")
    if new_type not in TYPE_LABELS:
        raise BizError("假别不合法")
    if new_type == seg.leave_type:
        return {"ok": True, "changed": False, "code": seg.code,
                "start_date": cal.fmt_date(seg.start_date), "end_date": cal.fmt_date(seg.end_date),
                "content_version": seg.content_version, "active": seg.active,
                "merged_into": [], "merge_note": "假别未变化，未归并"}
    workdays = repo.basic.all_workdays(db)
    seg_days = cal.working_days_in_range(workdays, seg.start_date, seg.end_date)
    # 变更前先收集可能被归并的相邻段及其全部月份（跨月差额流水不能漏月）
    involved = list(seg_days)
    if new_type in TYPE_LABELS and seg.scope == "full":
        for s in repo.leaves.active_segments(db, seg.child_id):
            if s.id == seg.id or s.leave_type != new_type or s.scope != "full":
                continue
            if cal.spans_connected(seg_days, cal.working_days_in_range(workdays, s.start_date, s.end_date), workdays):
                involved += cal.working_days_in_range(workdays, s.start_date, s.end_date)
    before_amounts = _snapshot_amounts(db, _months_of(involved))
    audit_before = {"type": seg.leave_type, "start": cal.fmt_date(seg.start_date),
                    "end": cal.fmt_date(seg.end_date), "scope": seg.scope}
    old_type = seg.leave_type
    seg.leave_type = new_type
    seg.content_version += 1
    if seg.print_status == "printed":
        seg.print_status = "reprint_needed"
    seg.updated_at = datetime.now()

    _sync_attendance(db, seg.child_id, seg_days, seg.scope, new_type, operator, "更正:改假别")
    if old_type == "sick" and new_type != "sick":
        # 撤下病缺待办与已返园行（改后不再是病缺）；已发生的联系历史保留
        for d in seg_days:
            fu = repo.sickness.followup_on(db, seg.child_id, d)
            if fu is not None and fu.status in ("tracking", "returned"):
                fu.status = "corrected"
    if new_type == "sick":
        focus = _focus_date(db)
        sick_days = [d for d in seg_days if d <= focus]
        if sick_days:
            sickness_service.ensure_followups(db, seg.child_id, sick_days, seg.code, seg.reason)
        # 病改事再改回病：重新打开更正过的行（已返园的由返园界限收回）
        for d in seg_days:
            fu = repo.sickness.followup_on(db, seg.child_id, d)
            if fu is not None and fu.status == "corrected":
                fu.status = "tracking"
        sickness_service.refresh_return_status(db, seg.child_id)
    db.flush()
    # 与相邻同假别同时段段归并（按真实时段；时段不同或无相邻段时不归并并说明依据）
    merge = _merge_adjacent_after_change(db, seg, workdays, reason, operator)
    _audit(db, "leave", seg.code, "更正:改假别", audit_before,
           {"type": new_type, "start": cal.fmt_date(seg.start_date), "end": cal.fmt_date(seg.end_date),
            "scope": seg.scope, "reason": reason, "operator": operator,
            "merged_into": merge["merged_into"], "merge_note": merge["merge_note"]}, operator)
    _log_month_diffs(db, before_amounts, "更正:改假别", f"请假段 {seg.code}", operator)
    return {"ok": True, "changed": True, "code": merge["code"],
            "start_date": merge["start_date"], "end_date": merge["end_date"],
            "content_version": merge["content_version"], "active": True,
            "merged_into": merge["merged_into"], "merge_note": merge["merge_note"]}


def _merge_adjacent_after_change(db: Session, seg: LeaveSegment, workdays: list[date],
                                 reason: str, operator: str) -> dict:
    """改假别后按真实时段归并相邻段：仅全天段与相邻全天段归并，半天段独立核算。"""
    def _note(msg: str) -> dict:
        return {"code": seg.code, "start_date": cal.fmt_date(seg.start_date),
                "end_date": cal.fmt_date(seg.end_date),
                "content_version": seg.content_version,
                "merged_into": [], "merge_note": msg}

    seg_days = cal.working_days_in_range(workdays, seg.start_date, seg.end_date)
    actives = [s for s in repo.leaves.active_segments(db, seg.child_id) if s.id != seg.id]
    if seg.scope != "full":
        half = [s for s in actives if s.leave_type == seg.leave_type and s.scope == "full"
                and cal.spans_connected(seg_days, cal.working_days_in_range(workdays, s.start_date, s.end_date), workdays)]
        if half:
            return _note(f"相邻段 {half[0].code} 为全天时段，与{SCOPE_LABELS.get(seg.scope, seg.scope)}时段不同，不能归并：各自独立核算，同日不重复计退")
        return _note("半天段无同时段相邻同假别段：独立核算，不重复计退")

    candidates = [s for s in actives if s.leave_type == seg.leave_type and s.scope == "full"]
    merge = [s for s in candidates
             if cal.spans_connected(seg_days, cal.working_days_in_range(workdays, s.start_date, s.end_date), workdays)]
    if not merge:
        adjacent_half = [
            s for s in actives
            if s.leave_type == seg.leave_type and s.scope != "full"
            and cal.spans_connected(seg_days, cal.working_days_in_range(workdays, s.start_date, s.end_date), workdays)
        ]
        if adjacent_half:
            half_scopes = "、".join(f"{s.code}（{SCOPE_LABELS.get(s.scope, s.scope)}）" for s in adjacent_half)
            return _note(f"相邻段 {half_scopes} 为半天时段，与全天时段不同，不能归并：各自独立核算，同日不重复计退")
        return _note("无相邻同时段同假别段，保持独立核算（同日不重复计退）")

    # 归并到开始最早的一段：剩余段并入，范围取并集
    pool = [seg] + merge
    target = min(pool, key=lambda s: s.start_date)
    all_days = set(seg_days)
    for s in merge:
        all_days |= set(cal.working_days_in_range(workdays, s.start_date, s.end_date))
    all_days = sorted(all_days)
    absorbed = [s for s in pool if s.id != target.id]
    audit_before_target = {"start": cal.fmt_date(target.start_date), "end": cal.fmt_date(target.end_date)}
    target.start_date, target.end_date = all_days[0], all_days[-1]
    target.content_version += 1
    if target.print_status == "printed":
        target.print_status = "reprint_needed"
    target.updated_at = datetime.now()
    for s in absorbed:
        before = {"start": cal.fmt_date(s.start_date), "end": cal.fmt_date(s.end_date)}
        s.active = False
        s.merged_into = target.code
        if s.print_status == "printed":
            target.print_status = "reprint_needed"
        s.updated_at = datetime.now()
        if seg.leave_type == "sick":
            # 病缺登记行的段引用随合并更新
            for d in cal.working_days_in_range(workdays, s.start_date, s.end_date):
                fu = repo.sickness.followup_on(db, s.child_id, d)
                if fu is not None and fu.segment_code == s.code:
                    fu.segment_code = target.code
        _audit(db, "leave", s.code, "更正:改假别归并", before,
               {"start": cal.fmt_date(s.start_date), "end": cal.fmt_date(s.end_date),
                "merged_into": target.code, "reason": reason, "operator": operator}, operator)
    # 范围内同假别半天段并入整天段（与登记入口一致）
    for s in actives:
        if s.id != target.id and s.scope != "full" and s.leave_type == seg.leave_type \
                and target.start_date <= s.start_date <= target.end_date:
            s.active = False
            s.merged_into = target.code
            if s.print_status == "printed":
                target.print_status = "reprint_needed"
            target.content_version += 1
            if s not in absorbed:
                absorbed.append(s)
            if seg.leave_type == "sick":
                fu = repo.sickness.followup_on(db, s.child_id, s.start_date)
                if fu is not None and fu.segment_code == s.code:
                    fu.segment_code = target.code
    db.flush()
    _audit(db, "leave", target.code, "更正:改假别归并", audit_before_target,
           {"start": cal.fmt_date(target.start_date), "end": cal.fmt_date(target.end_date),
            "reason": reason, "operator": operator}, operator)
    codes = sorted({s.code for s in absorbed})
    return {"code": target.code, "start_date": cal.fmt_date(target.start_date),
            "end_date": cal.fmt_date(target.end_date),
            "content_version": target.content_version,
            "merged_into": codes,
            "merge_note": f"与相邻同时段同假别段归并：{codes} 并入 {target.code}"
                           f"（区间 {cal.fmt_date(target.start_date)} ~ {cal.fmt_date(target.end_date)}，按整段只扣首日计退，不重复核算）"}


def _correct_restore(db: Session, seg: LeaveSegment, early_return_on: str | None, mode,
                     reason: str, operator: str, action_label: str) -> dict:
    """按实际在园时段重建请假段：恢复出勤日期，剩余连续日保留，必要时拆段。"""
    workdays = repo.basic.all_workdays(db)
    seg_days = cal.working_days_in_range(workdays, seg.start_date, seg.end_date)
    if mode == "all":
        restore = list(seg_days)
    elif mode is None:  # early_return：返园当日及之后恢复出勤
        rd = cal.safe_parse_date(early_return_on, "返园日期")
        if rd < seg.start_date:
            raise BizError(
                f"返园日期不能早于请假开始日期（{cal.fmt_date(seg.start_date)}），"
                "提前返园日期须在该段有效请假工作日内"
            )
        if rd > seg.end_date:
            raise BizError(
                f"返园日期不能晚于请假结束日期（{cal.fmt_date(seg.end_date)}），"
                "提前返园日期须在该段有效请假工作日内"
            )
        if rd not in set(seg_days):
            raise BizError(
                f"{cal.fmt_date(rd)} 不是请假段 {seg.code} 内的工作日（休园/非工作日），"
                "返园日期须为有效请假工作日"
            )
        restore = [d for d in seg_days if d >= rd]
    else:  # restore_days：指定日期列表
        wanted = set()
        for ds in mode:
            d = cal.safe_parse_date(ds, "恢复出勤日期")
            if d not in set(seg_days):
                raise BizError(f"{cal.fmt_date(d)} 不在请假段 {seg.code} 的工作日范围内")
            wanted.add(d)
        restore = sorted(wanted)
    if not restore:
        raise BizError("没有需要恢复出勤的日期")
    restore_set = set(restore)

    child = repo.basic.get_child(db, seg.child_id)
    before_amounts = _snapshot_amounts(db, _months_of(seg_days))
    audit_before = {"start": cal.fmt_date(seg.start_date), "end": cal.fmt_date(seg.end_date),
                    "scope": seg.scope, "active": seg.active}
    focus = _focus_date(db)

    # 恢复考勤：该段占用的时段恢复出勤，另一半天不动；
    # 已有考勤记录（当日已确认）的日期即使晚于演示聚焦日也必须恢复
    for d in restore:
        rec = repo.basic.record_for(db, child.id, d)
        if d > focus and rec is None:
            continue
        am, pm = (rec.am_status, rec.pm_status) if rec else (None, None)
        if seg.scope == "full":
            am, pm = "present", "present"
        elif seg.scope == "am":
            am = "present"
            pm = pm if pm is not None else "present"
        else:
            pm = "present"
            am = am if am is not None else "present"
        _set_attendance(db, child.id, d, am, pm, operator, action_label)
    if seg.leave_type == "sick":
        for d in restore:
            fu = repo.sickness.followup_on(db, child.id, d)
            if fu is not None and fu.status in ("tracking", "returned"):
                # 跟进中与已返园的行都要正确撤下（保留联系历史可回看）
                fu.status = "corrected"

    # 重建段：剩余连续工作日保留；中断则拆为两段
    remaining = [d for d in seg_days if d not in restore_set]
    new_codes: list[str] = []
    new_segments: list[LeaveSegment] = []
    groups: list[list[date]] = []
    if not remaining:
        seg.active = False
        seg.merged_into = ""
    else:
        groups = [[remaining[0]]]
        for d in remaining[1:]:
            if cal.adjacent_workday(workdays, groups[-1][-1]) == d:
                groups[-1].append(d)
            else:
                groups.append([d])
        seg.start_date, seg.end_date = groups[0][0], groups[0][-1]
        seg.content_version += 1
        if seg.print_status == "printed":
            seg.print_status = "reprint_needed"
        for g in groups[1:]:
            ns = LeaveSegment(
                code=_next_code(db), child_id=child.id, leave_type=seg.leave_type,
                reason=seg.reason, start_date=g[0], end_date=g[-1],
                scope=seg.scope, receiver_teacher=seg.receiver_teacher,
            )
            db.add(ns)
            db.flush()
            new_codes.append(ns.code)
            new_segments.append(ns)
        if seg.leave_type == "sick" and groups:
            # 病缺行随拆段重挂：新段代码与独立事件，组间返园界限阻断归并
            sickness_service.relink_followups_after_split(db, child.id, seg, groups, new_segments)
    seg.updated_at = datetime.now()
    db.flush()
    _audit(db, "leave", seg.code, action_label, audit_before,
           {"start": cal.fmt_date(seg.start_date), "end": cal.fmt_date(seg.end_date),
            "active": seg.active, "reason": reason, "operator": operator,
            "new_segments": new_codes}, operator)
    _log_month_diffs(db, before_amounts, action_label, f"请假段 {seg.code}", operator)
    return {"ok": True, "changed": True, "code": seg.code, "active": seg.active,
            "start_date": cal.fmt_date(seg.start_date), "end_date": cal.fmt_date(seg.end_date),
            "new_segments": new_codes}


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
                  operator: str, note: str = "", content_version: int | None = None) -> dict:
    """单张确认：必须绑定发起预览时的纸面版本（P1）。

    - 缺少版本：拒绝（不能由前端按钮单独保证，旧请求也必须验证）；
    - 版本过期：拒绝，最新版本仍留在待打队列，不按当前最新内容补造历史；
    - 同一版本已确认成功：拒绝重复确认。
    """
    seg = repo.leaves.get_segment(db, segment_id)
    if seg is None:
        raise BizError("请假段不存在")
    if result not in ("success", "failed"):
        raise BizError("打印结果不合法")
    if content_version is None:
        raise BizError(
            "缺少可核对的纸面内容版本：请携带发起预览时的内容版本再确认，"
            "确认不能脱离所预览的纸面快照"
        )
    history = repo.leaves.print_records_for(db, segment_id)
    for p in history:
        if p.content_version == content_version and p.result == "success":
            raise BizError("该版本请假条已确认打印成功，请勿重复确认；内容变更后可重新打印")
    if content_version != seg.content_version:
        raise BizError(
            f"预览版本已过期（预览 v{content_version}，当前 v{seg.content_version}）："
            "请重新预览最新纸面内容后再确认；最新版本仍留在待打队列"
        )
    payload = note_payload(db, segment_id)
    db.add(PrintRecord(
        segment_id=segment_id, printed_by=operator, pages=pages, result=result,
        content_version=content_version, content_json=json.dumps(payload, ensure_ascii=False),
        note=note,
    ))
    seg.print_status = "printed" if result == "success" else "unprinted"
    db.flush()
    return {"ok": True}


def _segments_intersecting_month(db: Session, month: str, active_only: bool = True) -> list[LeaveSegment]:
    """与该月相交（含跨月段）的请假段，按名册顺序与开始日期排列。

    未打印的跨月段应在两个月都能查到同一条。
    """
    y, m = (int(x) for x in month.split("-"))
    workdays = repo.basic.all_workdays(db)
    child_by_id = {c.id: c for c in repo.basic.list_children(db, active_only=False)}
    segments = repo.leaves.active_segments(db) if active_only else repo.leaves.all_segments(db)
    result = []
    for s in segments:
        seg_days = cal.working_days_in_range(workdays, s.start_date, s.end_date)
        if any(d.year == y and d.month == m for d in seg_days):
            result.append(s)
    result.sort(key=lambda s: (child_by_id[s.child_id].code, s.start_date, s.code))
    return result


def month_notes(db: Session, month: str) -> dict:
    """按幼儿名册顺序及请假开始日期排列的当月请假条，每页三张。

    跨月段在两个月各出现一次（同一张条），打印版本全局唯一。
    """
    segments = _segments_intersecting_month(db, month, active_only=True)
    classroom = repo.basic.get_classroom(db)
    workdays = repo.basic.all_workdays(db)
    notes = []
    for s in segments:
        child = repo.basic.get_child(db, s.child_id)
        seg_days = cal.working_days_in_range(workdays, s.start_date, s.end_date)
        notes.append(build_note_payload(
            classroom.name if classroom else "", child.code, child.name,
            s.code, s.receiver_teacher, s.reason, s.start_date, s.end_date, s.scope,
            len(seg_days), s.content_version,
        ))
    return {"notes": notes, "pages": paginate_notes(notes)}


def _note_problems(seg: LeaveSegment, payload: dict) -> list[str]:
    """资料不全仅拦该条并提示，不能擅填或截断。"""
    problems = []
    if not payload.get("teacher"):
        problems.append("缺少收条老师")
    if not (payload.get("reason") or "").strip():
        problems.append("缺少请假原因")
    if not payload.get("sign_date"):
        problems.append("缺少落款日期")
    return problems


def print_queue(db: Session, month: str) -> dict:
    """待打印队列：与当月相交、已核实且未印的有效版本。

    按段编号与内容版本去重；已打印的版本不再入选（前月已印后次月不重复选中）；
    已撤销或被合并的无效段不作为新单。
    """
    segments = _segments_intersecting_month(db, month, active_only=True)
    classroom = repo.basic.get_classroom(db)
    workdays = repo.basic.all_workdays(db)
    rows = []
    for s in segments:
        if s.print_status == "printed":
            continue  # 已印版本不入队
        child = repo.basic.get_child(db, s.child_id)
        seg_days = cal.working_days_in_range(workdays, s.start_date, s.end_date)
        payload = build_note_payload(
            classroom.name if classroom else "", child.code, child.name,
            s.code, s.receiver_teacher, s.reason, s.start_date, s.end_date, s.scope,
            len(seg_days), s.content_version,
        )
        problems = _note_problems(s, payload)
        rows.append({
            "id": s.id,
            "segment_id": s.id,
            "code": s.code,
            "child_code": child.code,
            "child_name": child.name,
            "leave_type": s.leave_type,
            "reason": s.reason,
            "start_date": cal.fmt_date(s.start_date),
            "end_date": cal.fmt_date(s.end_date),
            "scope_label": SCOPE_LABELS.get(s.scope, s.scope),
            "content_version": s.content_version,
            "print_status": s.print_status,
            "valid": not problems,
            "problems": problems,
        })
    return {"month": month, "rows": rows, "total": len(rows)}


def create_print_batch(db: Session, segment_ids: list[int], month: str, operator: str) -> dict:
    """建立打印批次：每页三张，保存各页段号、内容版本与内容快照。

    预览、取消、导出均不记成功；资料不全的条目仅拦该条并提示，不进批次。
    """
    if not segment_ids:
        raise BizError("请至少选择一张请假条")
    seen: set[int] = set()
    chosen: list[LeaveSegment] = []
    skipped: list[dict] = []
    queue = print_queue(db, month)["rows"]
    queue_by_id = {row["id"]: row for row in queue}
    for sid in segment_ids:
        if sid in seen:
            continue  # 同一段同版本去重
        seen.add(sid)
        seg = repo.leaves.get_segment(db, sid)
        if seg is None or not seg.active:
            raise BizError(f"请假段 {sid} 不存在或已撤销/合并，不能作为新单")
        row = queue_by_id.get(sid)
        if row is None:
            # 不在当月待打队列（已印版本）时不入批次
            skipped.append({"segment_id": sid, "code": seg.code,
                            "problems": ["当前版本已打印或不与该月相交"]})
            continue
        if not row["valid"]:
            skipped.append({"segment_id": sid, "code": seg.code, "problems": row["problems"]})
            continue
        chosen.append(seg)

    if not chosen:
        raise BizError("所选请假条均不可打印：" +
                       "；".join(f"{s['code']}：{'、'.join(s['problems'])}" for s in skipped))

    classroom = repo.basic.get_classroom(db)
    workdays = repo.basic.all_workdays(db)
    page_notes = []
    for seg in chosen:
        child = repo.basic.get_child(db, seg.child_id)
        seg_days = cal.working_days_in_range(workdays, seg.start_date, seg.end_date)
        payload = build_note_payload(
            classroom.name if classroom else "", child.code, child.name,
            seg.code, seg.receiver_teacher, seg.reason, seg.start_date, seg.end_date, seg.scope,
            len(seg_days), seg.content_version,
        )
        page_notes.append({
            "segment_id": seg.id, "code": seg.code,
            "content_version": seg.content_version, "payload": payload,
        })
    pages = [page_notes[i:i + 3] for i in range(0, len(page_notes), 3)]
    pages_data = [
        {"page": idx + 1, "result": None, "notes": notes}
        for idx, notes in enumerate(pages)
    ]
    batch = PrintBatch(
        month=month, created_by=operator,
        pages_json=json.dumps(pages_data, ensure_ascii=False, default=str),
        status="pending",
        confirm_token=secrets.token_hex(16),
        demo_epoch=(classroom.demo_epoch if classroom else 1),
    )
    db.add(batch)
    db.flush()
    return _batch_view(db, batch, skipped)


def _batch_view(db: Session, batch: PrintBatch, skipped: list[dict] | None = None) -> dict:
    pages_data = json.loads(batch.pages_json or "[]")
    return {
        "id": batch.id,
        "month": batch.month,
        "created_at": batch.created_at.isoformat(sep=" ", timespec="seconds") if batch.created_at else "",
        "created_by": batch.created_by,
        "status": batch.status,
        "pages": pages_data,
        "skipped": skipped or [],
        # 确认令牌：按页确认时必须原样携带（演示重置后旧令牌失效）
        "confirm_token": batch.confirm_token,
        "demo_epoch": batch.demo_epoch,
    }


def confirm_print_batch(db: Session, batch_id: int, results: list[dict], operator: str,
                        confirm_token: str = "") -> dict:
    """按页确认打印结果：只有对应（且版本未变）的请假条变为已打印（P1/P2/P4）。

    - 确认必须携带建批时返回的令牌：令牌缺失/不匹配的旧请求一律拒绝
      （演示空间重置后批次编号被复用也不会误标新假条）；
    - 重试同一页确认不重复记录；
    - 同一版本已成功的结果不能倒退：迟到失败只留物理记录，不改状态、不重新入队；
    - 预览旧版本后段已更正时，不能拿旧确认把新版标成已印。
    """
    batch = repo.leaves.get_batch(db, batch_id)
    if batch is None:
        raise BizError("打印批次不存在（或已随演示空间重置作废）")
    if batch.confirm_token:
        if not confirm_token:
            raise BizError(
                "缺少批次确认令牌：请携带建批时返回的令牌再确认"
                "（旧请求/已作废批次一律拒绝）"
            )
        if confirm_token != batch.confirm_token:
            raise BizError(
                "批次确认令牌不匹配：该批次可能属于已重置的演示轮次，"
                "请重新建立打印批次后再确认"
            )
    pages_data = json.loads(batch.pages_json or "[]")
    if not pages_data:
        raise BizError("该批次没有可确认的页")
    by_page = {p["page"]: p for p in pages_data}

    applied, skipped = [], []
    for r in results:
        page_no = int(r.get("page", 0))
        result = r.get("result")
        if page_no not in by_page:
            raise BizError(f"页码 {page_no} 不在该批次内")
        if result not in ("success", "failed"):
            raise BizError("打印结果必须为成功或部分失败")
        page = by_page[page_no]
        if page["result"] is not None:
            skipped.append({"page": page_no, "result": page["result"]})  # 重试同一确认：不重复记录
            continue
        page["result"] = result
        applied.append({"page": page_no, "result": result,
                       "notes": [n["code"] for n in page["notes"]]})
        for n in page["notes"]:
            seg = repo.leaves.get_segment(db, n["segment_id"])
            if seg is None:
                continue
            payload = n.get("payload") or {}
            db.add(PrintRecord(
                segment_id=seg.id, printed_by=operator, pages=1,
                result=result, content_version=n["content_version"],
                content_json=json.dumps(payload, ensure_ascii=False, default=str),
                note=f"批次 #{batch_id} 第 {page_no} 页",
            ))
            if n["content_version"] == seg.content_version:
                # 版本未变：随结果更新打印状态；版本已变只留物理打印记录，不改新版状态
                already_success = any(
                    p.result == "success" and p.content_version == n["content_version"]
                    for p in repo.leaves.print_records_for(db, seg.id)
                )
                if result == "success" or not already_success:
                    # 已成功的结果不能被迟到的失败倒退，也不重新入队（P2）
                    seg.print_status = "printed" if result == "success" else "unprinted"

    if all(p["result"] is not None for p in pages_data):
        batch.status = "done"
    batch.pages_json = json.dumps(pages_data, ensure_ascii=False, default=str)
    db.flush()
    # 补打不增请假段或退费：批次确认只影响打印状态
    return {"ok": True, "id": batch_id, "status": batch.status,
            "applied": applied, "already_confirmed": skipped}


def _mentions_month(payload, month: str) -> bool:
    if not isinstance(payload, dict):
        return False
    return any(isinstance(v, str) and v.startswith(month) for v in payload.values())


def audit_list(db: Session, month: str) -> list[dict]:
    logs = list(db.query(AuditLog).order_by(AuditLog.id.desc()))
    result = []
    for log in logs:
        before = json.loads(log.before_json or "{}")
        after = json.loads(log.after_json or "{}")
        if _mentions_month(before, month) or _mentions_month(after, month):
            result.append({
                "id": log.id, "entity": log.entity, "entity_id": log.entity_id,
                "action": log.action, "before": log.before_json, "after": log.after_json,
                "operator": log.operator,
                "created_at": log.created_at.isoformat(sep=" ", timespec="seconds") if log.created_at else "",
            })
    return result
