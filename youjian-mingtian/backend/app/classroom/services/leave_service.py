"""请假管理服务：连续请假段、续假合并、请假条生成与打印记录。"""
from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.db import begin_write_transaction
from app.classroom.models import (
    AttendanceRecord, AuditLog, Classroom, LeaveSegment, PrintBatch, PrintRecord,
)
from sqlalchemy import select
from app.classroom.rules import calendar_rules as cal
from app.classroom.rules.note_rules import REASON_MAX, build_note_payload, paginate_notes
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


def _reopen_corrected_followups(db: Session, child_id: int, days: list[date], seg_code: str,
                                reason: str = "") -> None:
    """重新登记病假后：统一走 sickness_service 当前来源解析重开 corrected 行，不触碰不存在的行。"""
    existing_days = [
        d for d in days
        if repo.sickness.followup_on(db, child_id, d) is not None
    ]
    if existing_days:
        sickness_service.ensure_followups(db, child_id, existing_days, seg_code, reason)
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


def _current_demo_epoch(db: Session) -> int:
    classroom = repo.basic.get_classroom(db)
    return int(classroom.demo_epoch) if classroom and classroom.demo_epoch is not None else 1


def _ensure_segment_uid(seg: LeaveSegment, db: Session | None = None) -> str:
    if not seg.segment_uid:
        seg.segment_uid = str(uuid.uuid4())
        if db is not None:
            db.flush()
    return seg.segment_uid


def effective_leave_days(db: Session, seg: LeaveSegment, workdays: list[date] | None = None,
                         child=None) -> list[date]:
    """假段在园历实际工作日且发生在幼儿有效班籍内的日期集合（半天段同理）。"""
    workdays = workdays if workdays is not None else repo.basic.all_workdays(db)
    child = child if child is not None else repo.basic.get_child(db, seg.child_id)
    seg_days = cal.working_days_in_range(workdays, seg.start_date, seg.end_date)
    if child is None:
        return []
    return [d for d in seg_days if repo.basic.child_valid_on(db, child, d)]


def _paper_payload(db: Session, seg: LeaveSegment, workdays: list[date] | None = None,
                   classroom=None, child=None) -> dict:
    """仅由纸面字段生成的请假条内容快照（不含 print_status / print_history 等易变状态）。"""
    workdays = workdays if workdays is not None else repo.basic.all_workdays(db)
    classroom = classroom if classroom is not None else repo.basic.get_classroom(db)
    child = child if child is not None else repo.basic.get_child(db, seg.child_id)
    seg_days = effective_leave_days(db, seg, workdays, child)
    eff_start = seg_days[0] if seg_days else seg.start_date
    eff_end = seg_days[-1] if seg_days else seg.end_date
    payload = build_note_payload(
        classroom.name if classroom else "",
        child.code if child else "", child.name if child else "",
        seg.code, seg.receiver_teacher, seg.reason,
        eff_start if seg.scope == "full" else seg.start_date,
        eff_end if seg.scope == "full" else seg.end_date,
        seg.scope, len(seg_days), seg.content_version,
    )
    # 落款保持整段原始首日前一自然日；纸面区间端点与有效天数保持一致
    payload["sign_date"] = cal.fmt_date(cal.natural_day_before(seg.start_date))
    return payload


def _paper_fingerprint(payload: dict) -> str:
    """纸面内容指纹：忽略 content_version，只看真正呈现在纸面上的字段。"""
    paper = {k: v for k, v in payload.items() if k != "content_version"}
    return json.dumps(paper, sort_keys=True, ensure_ascii=False)


def capture_paper_fingerprints(db: Session) -> dict[str, str]:
    """园历变更前调用：返回 {segment_uid: 纸面指纹} 快照（键用不可复用 UID，抗 id 复用）。

    供 finance_service.update_calendar_day 在修改 CalendarDay 前捕获：
        paper_before = leave_service.capture_paper_fingerprints(db)
    """
    result = {}
    for s in repo.leaves.active_segments(db):
        uid = _ensure_segment_uid(s, db)
        result[uid] = _paper_fingerprint(_paper_payload(db, s))
    return result


def bump_changed_calendar_notes(db: Session, before: dict[str, str],
                                operator: str = "林老师", reason: str = "园历调整") -> list[str]:
    """园历变更并 flush 后调用：仅真实纸面指纹变化的活跃假段升版一次，返回升版段编号列表。

    无关日期修改、重复设置相同 is_workday、仅天数以外属性不变的园历修改都不会升版。
    调用位置（主线程接入 finance_service.update_calendar_day）：
        cd 修改并 db.flush() 之后、计算/记录退费差额前后均可：
        leave_service.bump_changed_calendar_notes(db, paper_before, operator, detail)
    """
    changed = []
    for s in repo.leaves.active_segments(db):
        uid = s.segment_uid
        if not uid or uid not in before:
            continue
        if _paper_fingerprint(_paper_payload(db, s)) != before[uid]:
            changed.append(s)
    if changed:
        bump_paper_versions(db, changed, operator, reason)
    return [s.code for s in changed]


_CALENDAR_MERGE_ENTITY = "leave_calendar_merge"


def _load_calendar_merge_members(db: Session, code: str) -> list[dict] | None:
    """读取 code 当前仍生效的连续归并组成段记录（含各原段行 id 与分界范围）；已解除或无记录返回 None。"""
    row = db.scalar(
        select(AuditLog).where(
            AuditLog.entity == _CALENDAR_MERGE_ENTITY, AuditLog.entity_id == code,
        ).order_by(AuditLog.id.desc()).limit(1)
    )
    if row is None:
        return None
    try:
        data = json.loads(row.after_json or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("active_merge") is False:
        return None
    raw_members = data.get("members")
    if not isinstance(raw_members, list) or len(raw_members) < 2:
        return None
    members = []
    for m in raw_members:
        if not isinstance(m, dict) or not m.get("start") or not m.get("end"):
            return None
        members.append({
            "row_id": m.get("row_id", m.get("id")),
            "code": m.get("code"),
            "start": m["start"],
            "end": m["end"],
        })
    return sorted(members, key=lambda m: (m["start"], m["row_id"] or 0))


def _self_member(seg: LeaveSegment) -> dict:
    return {"row_id": seg.id, "code": seg.code,
            "start": cal.fmt_date(seg.start_date), "end": cal.fmt_date(seg.end_date)}


def _group_members_or_self(db: Session, seg: LeaveSegment) -> list[dict]:
    return _load_calendar_merge_members(db, seg.code) or [_self_member(seg)]


def _save_calendar_merge(db: Session, target: LeaveSegment, members: list[dict],
                         operator: str, action: str, active: bool = True) -> None:
    _audit(db, _CALENDAR_MERGE_ENTITY, target.code, action, "",
           {"active_merge": active, "target_code": target.code,
            "members": members if active else []}, operator)


def _clear_calendar_merge(db: Session, seg: LeaveSegment, operator: str, action: str) -> None:
    if _load_calendar_merge_members(db, seg.code) is not None:
        _save_calendar_merge(db, seg, [], operator, action, active=False)


def _member_span(member: dict) -> tuple[date, date]:
    return cal.safe_parse_date(member["start"]), cal.safe_parse_date(member["end"])


def _normalize_member_spans(members: list[dict]) -> list[dict]:
    """归并重叠或自然日相邻的组成段分界。

    相邻工作日按天补录属于同一连续请假，不能拆成多张各扣首日的假条；
    隔着休园日/周末的独立申请保留分界，供园历恢复时按实际出勤拆分。
    """
    ordered = sorted(members, key=lambda m: (m["start"], m.get("row_id") or 0))
    result: list[dict] = []
    for m in ordered:
        st, en = _member_span(m)
        if result:
            prev = result[-1]
            _, pen = _member_span(prev)
            if (st - pen).days <= 1:
                prev["end"] = cal.fmt_date(max(pen, en))
                if not prev.get("row_id") and m.get("row_id") is not None:
                    prev["row_id"], prev["code"] = m.get("row_id"), m.get("code")
                elif not prev.get("code") and m.get("code"):
                    prev["code"] = m.get("code")
                continue
        result.append({"row_id": m.get("row_id"), "code": m.get("code"),
                       "start": cal.fmt_date(st), "end": cal.fmt_date(en)})
    return result


def _collect_group_members(db: Session, segments: list[LeaveSegment]) -> list[dict]:
    """汇总多段所属归并组成员，去除重复行并规范化相邻分界。"""
    combined: list[dict] = []
    for s in segments:
        combined.extend(_group_members_or_self(db, s))
    dedup: list[dict] = []
    seen_ids: set[int] = set()
    for m in sorted(combined, key=lambda x: (x["start"], x.get("row_id") or 0)):
        rid = m.get("row_id")
        if rid is not None and rid in seen_ids:
            continue
        if rid is not None:
            seen_ids.add(rid)
        dedup.append(dict(m))
    return _normalize_member_spans(dedup)


def _restore_reopened_calendar_merges(db: Session, workdays: list[date], operator: str) -> set[int]:
    """桥接休园日重新成为工作日时，按最新考勤事实、当前包络/假别及组成段分界恢复分段。

    不使用旧快照直接覆盖后续更正：末段右端取当前目标包络末端（保留续假），逐段仅保留当前仍具有
    对应假别考勤事实（或无考勤记录的未来计划）的工作日，按开放工作日边界分组后重挂原段行。
    """
    touched: set[int] = set()
    active_full = sorted(
        [s for s in repo.leaves.active_segments(db) if s.scope == "full"],
        key=lambda s: (s.child_id, s.start_date, s.id),
    )
    for a in active_full:
        members = _load_calendar_merge_members(db, a.code)
        if not members:
            continue
        eff_type = a.leave_type
        spans = [(cal.safe_parse_date(m["start"]), cal.safe_parse_date(m["end"])) for m in members]
        lo = min(st for st, _ in spans)
        hi = max(en for _, en in spans)
        bridge_workdays = [
            wd for wd in workdays
            if lo <= wd <= max(hi, a.end_date)
            and not any(st <= wd <= en for st, en in spans)
        ]
        if not bridge_workdays:
            continue

        # 计算每个组成段当前仍有效的连续工作日组（剔除已恢复出勤/改为他假的日期）
        runs_with_src: list[tuple[int | None, date, date]] = []
        for idx, m in enumerate(members):
            st = cal.safe_parse_date(m["start"])
            en = cal.safe_parse_date(m["end"])
            if idx == 0 and a.start_date > st:
                st = a.start_date
            if idx == len(members) - 1:
                en = a.end_date  # 末段右端以当前组包络末端为准（保留归并后的续假/截断）
            wds = cal.working_days_in_range(workdays, st, en) if st <= en else []
            kept: list[date] = []
            for wd in wds:
                rec = repo.basic.record_for(db, a.child_id, wd)
                if rec is None or eff_type in (rec.am_status, rec.pm_status):
                    kept.append(wd)
            runs: list[list[date]] = []
            for wd in kept:
                if runs and cal.adjacent_workday(workdays, runs[-1][-1], 1) == wd:
                    runs[-1].append(wd)
                else:
                    runs.append([wd])
            for run in runs:
                runs_with_src.append((m.get("row_id"), run[0], run[-1]))

        all_segs = repo.leaves.all_segments(db)
        group_rows = [a] + sorted(
            [s for s in all_segs if s.id != a.id and not s.active and s.merged_into == a.code],
            key=lambda s: (s.start_date, s.id),
        )
        pool_by_id = {r.id: r for r in group_rows}
        used_ids: set[int] = set()
        assigned: list[tuple[LeaveSegment, bool]] = []  # (row, 是否由非活跃恢复)

        for src_row_id, run_st, run_en in runs_with_src:
            row = None
            if src_row_id in pool_by_id and src_row_id not in used_ids:
                row = pool_by_id[src_row_id]
            else:
                unused = sorted(
                    [r for r in group_rows if r.id not in used_ids],
                    key=lambda r: (r.id == a.id, r.start_date, r.id),
                )
                if unused:
                    row = unused[0]
            if row is None:
                row = LeaveSegment(
                    code=_next_code(db), child_id=a.child_id, leave_type=eff_type,
                    reason=a.reason, start_date=run_st, end_date=run_en, scope="full",
                    receiver_teacher=a.receiver_teacher, segment_uid=str(uuid.uuid4()),
                    content_version=1, print_status="unprinted",
                )
                db.add(row)
                db.flush()
            was_inactive = not row.active
            old = {"start": cal.fmt_date(row.start_date), "end": cal.fmt_date(row.end_date),
                   "active": row.active, "leave_type": row.leave_type}
            row.start_date, row.end_date = run_st, run_en
            row.leave_type = eff_type
            row.scope = "full"
            row.active = True
            row.merged_into = ""
            row.updated_at = datetime.now()
            if was_inactive:
                row.content_version += 1
                if row.print_status == "printed":
                    row.print_status = "reprint_needed"
            _audit(db, "leave", row.code, "园历恢复拆分原段", old,
                   {"start": cal.fmt_date(run_st), "end": cal.fmt_date(run_en),
                    "active": True, "leave_type": eff_type, "split_from": a.code,
                    "bridge_workdays": [cal.fmt_date(bd) for bd in bridge_workdays]}, operator)
            used_ids.add(row.id)
            assigned.append((row, was_inactive))

        for r in group_rows:
            if r.id not in used_ids and r.id != a.id:
                r.active = False
                r.merged_into = ""
                r.updated_at = datetime.now()

        if eff_type == "sick":
            relink_codes = {a.code} | {m["code"] for m in members if m.get("code")}
            child_id = a.child_id
            for fu in repo.sickness.followups_for_child(db, child_id):
                if fu.segment_code in relink_codes and lo <= fu.date <= max(hi, a.end_date):
                    owner = next((row for row, _ in assigned if row.start_date <= fu.date <= row.end_date), None)
                    fu.segment_code = owner.code if owner is not None else ""
        _save_calendar_merge(db, a, [], operator, "园历归并解除", active=False)
        touched.add(a.child_id)
    if touched:
        db.flush()
    return touched


def reconcile_full_segments_for_calendar(db: Session, operator: str) -> None:
    """园历调整后的连续请假段重算：同假别全天段按休园桥接归并，桥接工作日重开时按最新事实分段。

    - 段的工作日口径始终按段包络 [start,end] × 当前园历工作日计算（与 _plan_statuses、07/08/10 一致）；
    - 归并只在纯休园桥接上发生，不跨过其它假别的有效请假段包络；
    - 被并入原段 active=False、merged_into 留痕不删除；桥接休园日恢复为工作日时恢复分段，再按新园历
      重新归并仍被休园桥接的部分；
    - 不删除原申请、更正记录或打印历史。版本号由调用方统一按纸面指纹变化处理。
    """
    db.flush()
    workdays = repo.basic.all_workdays(db)
    touched_children: set[int] = _restore_reopened_calendar_merges(db, workdays, operator)

    # 因休园/日历变化使同假别全天段之间不再隔未请假工作日：按现有规则归并
    for child in repo.basic.list_children(db, active_only=False):
        while True:
            merged_pair = False
            actives = sorted(
                [s for s in repo.leaves.active_segments(db, child.id) if s.scope == "full"],
                key=lambda s: (s.start_date, s.id),
            )
            for i, a in enumerate(actives):
                for b in actives[i + 1:]:
                    if a.leave_type != b.leave_type:
                        continue
                    da = cal.working_days_in_range(workdays, a.start_date, a.end_date)
                    db_days = cal.working_days_in_range(workdays, b.start_date, b.end_date)
                    if not cal.spans_connected(da, db_days, workdays):
                        continue
                    # 中间若夹有其它假别的有效请假段，不得把异类假段包络吞进本段
                    lo, hi = (a.end_date, b.start_date) if a.end_date <= b.start_date else (b.end_date, a.start_date)
                    swallows_other_type = any(
                        o.id not in (a.id, b.id) and o.leave_type != a.leave_type
                        and o.start_date < hi and o.end_date > lo
                        for o in actives
                    )
                    if swallows_other_type:
                        continue
                    members_before = _collect_group_members(db, [a, b])
                    before_a = {"code": a.code, "start": cal.fmt_date(a.start_date), "end": cal.fmt_date(a.end_date),
                                "days": len(da)}
                    a.start_date = min(a.start_date, b.start_date)
                    a.end_date = max(a.end_date, b.end_date)
                    b.active = False
                    b.merged_into = a.code
                    b.updated_at = datetime.now()
                    a.updated_at = datetime.now()
                    if b.print_status == "printed" and a.print_status != "printed":
                        a.print_status = "reprint_needed"
                    if a.leave_type == "sick":
                        for d_s in cal.working_days_in_range(workdays, b.start_date, b.end_date):
                            fu = repo.sickness.followup_on(db, child.id, d_s)
                            if fu is not None and fu.segment_code == b.code:
                                fu.segment_code = a.code
                    if len(members_before) >= 2:
                        _save_calendar_merge(db, a, members_before, operator, "园历归并成分", active=True)
                    else:
                        _clear_calendar_merge(db, a, operator, "园历归并解除")
                    _clear_calendar_merge(db, b, operator, "归并解除原分界")
                    db.flush()
                    _audit(db, "leave", b.code, "园历调整连续段归并", before_a,
                           {"merged_into": a.code, "start": cal.fmt_date(a.start_date),
                            "end": cal.fmt_date(a.end_date)}, operator)
                    touched_children.add(child.id)
                    merged_pair = True
                    break
                if merged_pair:
                    break
            if not merged_pair:
                break

    if touched_children:
        db.flush()
        from app.classroom.services import sickness_service
        for cid in touched_children:
            sickness_service.reconcile_child_followups(db, cid)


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
    db.expire_all()
    begin_write_transaction(db)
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


def _plan_upsert_merge_members(db: Session, merge: list[LeaveSegment],
                              start: date, end: date,
                              workdays: list[date]) -> list[dict] | None:
    """_upsert_full 发生归并时计算应记录的组成段分界；无变化或仅单一连续段返回 None。

    - 已有归并记录时保留内部原申请分界，仅把真正新增的工作日并入自然日相邻的首/末成员；
    - 按天补录的相邻日期属于同一连续请假，不拆成各扣首日的多张假条；
    - 隔着休园日等非工作日的独立登记保留分界，供园历恢复时按实际出勤拆分；
    - 返回空列表表示原分界规范化后只剩单一连续段，需要解除旧归并记录。
    """
    target = merge[0]
    existing = _load_calendar_merge_members(db, target.code)
    base = _collect_group_members(db, merge)
    covered: set[date] = set()
    for m in base:
        st, en = _member_span(m)
        covered.update(cal.working_days_in_range(workdays, st, en))
    seg_days = cal.working_days_in_range(workdays, start, end)
    new_days = [d for d in seg_days if d not in covered]
    if not new_days:
        if existing is not None and base != existing:
            return base if len(base) >= 2 else []
        return None
    # 同一次申请内被周末等非工作日隔开的工作日仍属连续一段，仅在与既有成员自然日相邻时并入
    runs: list[tuple[date, date]] = []
    for d in new_days:
        if runs and cal.adjacent_workday(workdays, runs[-1][1]) == d:
            runs[-1] = (runs[-1][0], d)
        else:
            runs.append((d, d))
    base.extend({"row_id": None, "code": None, "start": cal.fmt_date(st), "end": cal.fmt_date(en)}
                for st, en in runs)
    base = _normalize_member_spans(base)
    if len(base) < 2:
        return [] if existing is not None else None
    return base if (existing is None or base != existing) else None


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
    planned_members = _plan_upsert_merge_members(db, merge, start, end, workdays) if merge else None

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
            _clear_calendar_merge(db, s, operator, "合并解除原分界")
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
        if planned_members is not None:
            _save_calendar_merge(db, target, planned_members, operator, "登记合并组成段",
                                 active=bool(planned_members))
            db.flush()
    else:
        target = LeaveSegment(
            code=_next_code(db), child_id=child.id, leave_type=leave_type,
            reason=reason, start_date=seg_days[0], end_date=seg_days[-1],
            scope="full", receiver_teacher=receiver, segment_uid=str(uuid.uuid4()),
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
        sick_days = [d for d in (all_days if merge else seg_days)
                     if d <= focus or repo.basic.get_day_confirmation(db, d) is not None]
        if sick_days:
            sickness_service.ensure_followups(db, child.id, sick_days, target.code, reason)
        # 撤销/更正后重登：原有 corrected 行按实际考勤重开并重挂有效段
        _reopen_corrected_followups(
            db, child.id,
            cal.working_days_in_range(workdays, target.start_date, target.end_date), target.code,
            reason,
        )

    # 退费更正流水：按各自月份比较，重复提交零新增
    _log_month_diffs(db, before_amounts, "请假登记/续假调整", f"请假段 {target.code}", operator)
    return target


def _update_half_paper_fields(db: Session, target: LeaveSegment, reason: str,
                              receiver: str, operator: str) -> None:
    """半天（及半天落到已有全天段上的同类幂等登记）统一更新纸面字段：仅真变化才升版。"""
    reason_changed = bool(reason) and reason != target.reason
    receiver_changed = bool(receiver) and receiver != target.receiver_teacher
    if not (reason_changed or receiver_changed):
        return
    before_amounts = _snapshot_amounts(db, _months_of([target.start_date]))
    audit_before = {"reason": target.reason, "receiver": target.receiver_teacher}
    if reason_changed:
        target.reason = reason
    if receiver_changed:
        target.receiver_teacher = receiver
    target.content_version += 1
    if target.print_status == "printed":
        target.print_status = "reprint_needed"
    target.updated_at = datetime.now()
    _audit(db, "leave", target.code, "请假登记纸面调整", audit_before,
           {"reason": target.reason, "receiver": target.receiver_teacher, "operator": operator},
           operator)
    _log_month_diffs(db, before_amounts, "请假登记调整", f"请假段 {target.code}", operator)


def _upsert_half(db: Session, child, d: date, scope: str, leave_type: str,
                  reason: str, receiver: str, operator: str, workdays: list[date]) -> LeaveSegment:
    if d not in workdays:
        raise BizError(f"{cal.fmt_date(d)} 不是工作日")
    actives = repo.leaves.active_segments(db, child.id)

    # 该日已有整天段：同类幂等返回，异类需走更正
    covering = [s for s in actives if s.scope == "full" and s.start_date <= d <= s.end_date]
    for s in covering:
        if s.leave_type == leave_type:
            _update_half_paper_fields(db, s, reason, receiver, operator)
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
        _update_half_paper_fields(db, target, reason, receiver, operator)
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
        segment_uid=str(uuid.uuid4()),
    )
    db.add(target)
    db.flush()

    _sync_attendance(db, child.id, [d], scope, leave_type, operator, "半天请假登记")

    if leave_type == "sick" and (d <= _focus_date(db) or repo.basic.get_day_confirmation(db, d) is not None):
        sickness_service.ensure_followups(db, child.id, [d], target.code, reason)
    if leave_type == "sick":
        _reopen_corrected_followups(db, child.id, [d], target.code, reason)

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
    db.expire_all()
    begin_write_transaction(db)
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


def _segment_business_days(db: Session, seg: LeaveSegment, workdays: list[date] | None = None) -> list[date]:
    """假段业务占用日集合：当前园历工作日 + 因临时改休被移出 workdays 但已有本段考勤/病缺登记的日期。

    避免假段某日临时改休后，对该段更正/撤销遗漏该日，导致园历恢复时旧假别或已撤销病缺重现。
    """
    all_wd = workdays if workdays is not None else repo.basic.all_workdays(db)
    base = set(cal.working_days_in_range(all_wd, seg.start_date, seg.end_date))
    if seg.scope != "full":
        base.add(seg.start_date)
    else:
        from sqlalchemy import select as _select
        from app.classroom.models import CalendarDay

        cal_dates = set(db.scalars(_select(CalendarDay.date).where(
            CalendarDay.date >= seg.start_date, CalendarDay.date <= seg.end_date
        )).all())
        for r in db.scalars(_select(AttendanceRecord).where(
            AttendanceRecord.child_id == seg.child_id,
            AttendanceRecord.date >= seg.start_date,
            AttendanceRecord.date <= seg.end_date,
        )).all():
            if r.date in cal_dates and seg.leave_type in (r.am_status, r.pm_status):
                base.add(r.date)
        for fu in repo.sickness.followups_for_child(db, seg.child_id):
            if seg.start_date <= fu.date <= seg.end_date and fu.segment_code == seg.code:
                base.add(fu.date)
    return sorted(d for d in base if seg.start_date <= d <= seg.end_date)


def _check_change_type_conflicts(db: Session, seg: LeaveSegment, new_type: str,
                                 seg_days: list[date]) -> None:
    """改假别的时段冲突规则：同一时段重叠的异类假段不得并存；不同半天时段互不冲突。

    全天段与覆盖区间内异类半天冲突；半天段与覆盖当日的全天异类冲突或与同半天异类冲突；
    半天互补段（上午事/下午病）不冲突，也不会被自动合并为全天。
    """
    seg_day_set = set(seg_days)
    conflicts = []
    for s in repo.leaves.active_segments(db, seg.child_id):
        if s.id == seg.id or s.leave_type == new_type:
            continue
        s_days = cal.working_days_in_range(repo.basic.all_workdays(db), s.start_date, s.end_date)
        if s.scope != "full" and not s_days:
            s_days = [s.start_date] if seg.start_date <= s.start_date <= seg.end_date else []
        scope_overlap = (
            s.scope == seg.scope or s.scope == "full" or seg.scope == "full"
        )
        overlap = sorted(set(s_days) & seg_day_set)
        if overlap and scope_overlap:
            conflicts.append(f"{s.code}（{SCOPE_LABELS.get(s.scope, s.scope)}{TYPE_LABELS.get(s.leave_type, s.leave_type)}）")
    if conflicts:
        raise BizError("更正假别与已有假段的相同时段存在异类重叠：" + "、".join(conflicts) + "，请先处理冲突假段")


def _reconcile_followups_by_day_fact(db: Session, child_id: int, days: list[date]) -> None:
    """按更正后真实考勤逐日核对病缺行：仍有病缺（含另一半天）则保留/重开，无实际病缺才标 corrected。"""
    for d in sorted(set(days)):
        rec = repo.basic.record_for(db, child_id, d)
        has_sick = rec is not None and "sick" in (rec.am_status, rec.pm_status)
        fu = repo.sickness.followup_on(db, child_id, d)
        if has_sick:
            sickness_service.ensure_followups(db, child_id, [d])
        elif fu is not None and fu.status in ("tracking", "returned"):
            fu.status = "corrected"
    sickness_service.reconcile_child_followups(db, child_id)

def correct_segment(db: Session, segment_id: int, payload: dict, operator: str) -> dict:
    db.expire_all()
    begin_write_transaction(db)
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
    seg_days = _segment_business_days(db, seg, workdays)
    _check_change_type_conflicts(db, seg, new_type, seg_days)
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
    # 逐日按更正后的实际考勤事实核对病缺行：一个半天更正不得撤下仍存病缺的另一半天
    _reconcile_followups_by_day_fact(db, seg.child_id, seg_days)
    db.flush()
    # 与相邻同假别同时段段归并（按真实时段；时段不同或无相邻段时不归并并说明依据）
    merge = _merge_adjacent_after_change(db, seg, workdays, reason, operator)
    if new_type == "sick" or old_type == "sick":
        sickness_service.reconcile_child_followups(db, seg.child_id)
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
    combined_members = _collect_group_members(db, pool)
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
    if len(combined_members) >= 2:
        _save_calendar_merge(db, target, combined_members, operator, "更正改假别合并组成段", active=True)
    else:
        _clear_calendar_merge(db, target, operator, "更正改假别解除归并")
    for s in absorbed:
        _clear_calendar_merge(db, s, operator, "合并解除原分界")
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
    seg_days = _segment_business_days(db, seg, workdays)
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
        if rd not in set(cal.working_days_in_range(workdays, seg.start_date, seg.end_date)):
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
            rec_now = repo.basic.record_for(db, child.id, d)
            still_sick = rec_now is not None and "sick" in (rec_now.am_status, rec_now.pm_status)
            fu = repo.sickness.followup_on(db, child.id, d)
            if fu is not None and fu.status in ("tracking", "returned") and not still_sick:
                # 跟进中与已返园的行在当日已无实际病缺时撤下（保留联系历史可回看）；
                # 另一半天仍有病缺时保留该行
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
    # 更正可能拆出多张假条。分别裁剪原申请，不能丢掉剩余假条内部跨休园日的分界。
    members = _load_calendar_merge_members(db, seg.code)
    if members:
        for owner in [seg, *new_segments]:
            clipped = []
            if owner.active:
                for m in members:
                    st, en = _member_span(m)
                    st, en = max(st, owner.start_date), min(en, owner.end_date)
                    if st <= en:
                        clipped.append(dict(m, start=cal.fmt_date(st), end=cal.fmt_date(en)))
            if len(clipped) < 2:
                if owner is seg:
                    _save_calendar_merge(db, seg, [], operator, "更正解除归并", active=False)
                continue
            # 拆出的新段不再借用原组的行号，避免再次归并时按相同编号误去重。
            if owner is not seg:
                for part in clipped:
                    part.update(row_id=None, code=None)
                clipped[0].update(row_id=owner.id, code=owner.code)
            _save_calendar_merge(db, owner, clipped, operator, "更正后保留归并分界")
    seg.updated_at = datetime.now()
    db.flush()
    if seg.leave_type == "sick":
        sickness_service.reconcile_child_followups(db, child.id)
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
    valid_seg_days = [d for d in seg_days if repo.basic.child_valid_on(db, child, d)]
    r_days = cal.refundable_days(valid_seg_days, month_tuple)
    classroom = repo.basic.get_classroom(db)
    return {
        "id": s.id,
        "code": s.code,
        "segment_uid": s.segment_uid or "",
        "demo_epoch": classroom.demo_epoch if classroom else 1,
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
        "working_days": [cal.fmt_date(d) for d in valid_seg_days],
        "working_days_count": len(valid_seg_days),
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
    uid = _ensure_segment_uid(seg, db)
    payload = _paper_payload(db, seg)
    # 确认弹窗/预览绑定字段：假段实例身份 + 演示轮次 + 纸面版本 + 段 id
    payload["segment_id"] = seg.id
    payload["segment_uid"] = uid
    payload["demo_epoch"] = _current_demo_epoch(db)
    payload["print_status"] = seg.print_status
    payload["active"] = bool(seg.active)
    payload["merged_into"] = seg.merged_into or ""
    problems = _note_problems(seg, payload)
    payload["problems"] = problems
    payload["printable"] = bool(seg.active and not seg.merged_into and not problems)
    payload["print_history"] = [
        {"printed_at": p.printed_at.isoformat(sep=" ", timespec="seconds") if p.printed_at else "",
         "printed_by": p.printed_by, "pages": p.pages, "result": p.result,
         "content_version": p.content_version}
        for p in repo.leaves.print_records_for(db, seg.id)
    ]
    return payload


def confirm_print(db: Session, segment_id: int, pages: int, result: str,
                  operator: str, note: str = "", content_version: int | None = None,
                  segment_uid: str | None = None, demo_epoch: int | None = None) -> dict:
    """单张确认：必须同时绑定假段实例身份 segment_uid、演示轮次 demo_epoch 与纸面版本 content_version。

    - 任一绑定参数缺失：BizError 400，不写入任何历史或状态；
    - segment_uid 不属于当前数字 id 对应的段实例（如重置/合并后 id 复用）或演示轮次不一致：拒绝；
    - 段已撤销、合并或失效、不可打印（缺老师/原因/超长/缺落款）：拒绝；
    - content_version 过期：拒绝，最新版本仍留在待打队列，历史只存所确认版本对应的纸面快照；
    - 同一版本已确认成功：拒绝重复确认；失败确认与补打保留正常行为。
    """
    db.expire_all()
    begin_write_transaction(db)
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
    if content_version != seg.content_version:
        raise BizError(
            f"预览版本已过期（预览 v{content_version}，当前 v{seg.content_version}）："
            "请重新预览最新纸面内容后再确认；最新版本仍留在待打队列"
        )
    if not segment_uid or demo_epoch is None:
        raise BizError(
            "缺少单张确认身份绑定参数（segment_uid / demo_epoch）："
            "请重新打开请假条预览并携带预览返回的完整绑定信息再确认"
        )
    current_epoch = _current_demo_epoch(db)
    try:
        req_epoch = int(demo_epoch)
    except (TypeError, ValueError):
        raise BizError("演示轮次 demo_epoch 不合法，请重新预览") from None
    if req_epoch != current_epoch:
        raise BizError("演示轮次已变化（预览所属轮次已失效）：请重新预览当前演示轮次的假条后再确认")
    if not seg.active or seg.merged_into:
        raise BizError(f"请假段 {seg.code} 已撤销、合并或失效，不能确认打印")
    if not seg.segment_uid or segment_uid != seg.segment_uid:
        raise BizError("假段身份标识不匹配（可能已重置或复用编号）：旧确认不得作用于当前假条")
    paper = _paper_payload(db, seg)
    problems = _note_problems(seg, paper)
    if problems:
        raise BizError(f"请假条当前不可打印：{'、'.join(problems)}")
    history = repo.leaves.print_records_for(db, segment_id)
    for p in history:
        if p.content_version == content_version and p.result == "success":
            raise BizError("该版本请假条已确认打印成功，请勿重复确认；内容变更后可重新打印")
    db.add(PrintRecord(
        segment_id=segment_id, printed_by=operator, pages=pages, result=result,
        content_version=content_version, content_json=json.dumps(paper, ensure_ascii=False),
        note=note,
    ))
    seg.print_status = "printed" if result == "success" else "unprinted"
    db.flush()
    return {"ok": True, "content_version": seg.content_version,
            "print_status": seg.print_status, "segment_uid": seg.segment_uid}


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
        seg_days = effective_leave_days(db, s, workdays, child_by_id.get(s.child_id))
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
        notes.append(_paper_payload(db, s, workdays, classroom, child))
    return {"notes": notes, "pages": paginate_notes(notes)}


def _note_problems(seg: LeaveSegment, payload: dict) -> list[str]:
    """统一可打印性判定（与前端 print.ts 一致）：仅拦该条并提示，不擅填或静默截断。"""
    problems = []
    if not payload.get("teacher"):
        problems.append("缺少收条老师")
    reason = payload.get("reason") or ""
    if not reason.strip():
        problems.append("缺少请假原因")
    elif len(reason) > REASON_MAX:
        problems.append(
            f"请假原因过长（{len(reason)} 字 > {REASON_MAX} 字，会超出单张版面），"
            "请精简原因后重新打印"
        )
    if not payload.get("sign_date"):
        problems.append("缺少落款日期")
    if payload.get("days_count", 1) <= 0:
        problems.append("无有效在籍工作日")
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
        payload = _paper_payload(db, s, workdays, classroom, child)
        problems = _note_problems(s, payload)
        rows.append({
            "id": s.id,
            "segment_id": s.id,
            "segment_uid": s.segment_uid or "",
            "demo_epoch": classroom.demo_epoch if classroom else 1,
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
    """建立打印批次：先统一做可打印性校验，有效条目按队列确定顺序每页三张固化分页。

    预览、取消、导出均不记成功；资料不全或超长（>50 字）的条目仅拦该条并在
    skipped / excluded 中返回原因，绝不进入批次或分页。全部无效或 0 张时不建批（400）。
    """
    if not segment_ids:
        raise BizError("请至少选择一张请假条")
    seen: set[int] = set()
    selected_valid: dict[int, LeaveSegment] = {}
    skipped: list[dict] = []
    queue = print_queue(db, month)["rows"]
    queue_by_id = {row["id"]: row for row in queue}
    for sid in segment_ids:
        if sid in seen:
            continue  # 同一段同版本去重
        seen.add(sid)
        seg = repo.leaves.get_segment(db, sid)
        if seg is None or not seg.active or seg.merged_into:
            raise BizError(f"请假段 {sid} 不存在或已撤销/合并，不能作为新单")
        row = queue_by_id.get(sid)
        if row is None:
            # 不在当月待打队列（已印版本）时不入批次
            problems = ["当前版本已打印、不在有效待打队列或无有效在籍工作日"]
            skipped.append({"segment_id": sid, "code": seg.code,
                            "problems": problems, "reason": "、".join(problems)})
            continue
        # 建批前再次以统一 _note_problems 判定，避免依赖缓存队列状态
        payload = _paper_payload(db, seg)
        problems = _note_problems(seg, payload)
        if problems:
            skipped.append({"segment_id": sid, "code": seg.code,
                            "problems": problems, "reason": "、".join(problems)})
            continue
        selected_valid[sid] = seg

    # 按待打队列（名册顺序 + 开始日期）固定排序，前端传序不影响固化页清单
    chosen_segs = [selected_valid[row["id"]] for row in queue if row["id"] in selected_valid]

    if not chosen_segs:
        raise BizError("所选请假条均不可打印（未创建批次）：" +
                       "；".join(f"{s['code']}：{s['reason']}" for s in skipped))

    classroom = repo.basic.get_classroom(db)
    epoch = classroom.demo_epoch if classroom else 1
    workdays = repo.basic.all_workdays(db)
    page_notes = []
    for seg in chosen_segs:
        payload = _paper_payload(db, seg, workdays, classroom)
        uid = _ensure_segment_uid(seg, db)
        page_notes.append({
            "id": seg.id, "segment_id": seg.id, "segment_uid": uid,
            "code": seg.code, "content_version": seg.content_version,
            "demo_epoch": epoch, "payload": payload,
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
    excluded = list(skipped or [])
    return {
        "id": batch.id,
        "month": batch.month,
        "created_at": batch.created_at.isoformat(sep=" ", timespec="seconds") if batch.created_at else "",
        "created_by": batch.created_by,
        "status": batch.status,
        # 固化分页清单：预览、实际打印、确认、历史与补打均以此为准
        "pages": pages_data,
        "page_count": len(pages_data),
        "total_notes": sum(len(p.get("notes", [])) for p in pages_data),
        "skipped": excluded,
        "excluded": excluded,
        # 确认令牌：按页确认时必须原样携带（演示重置后旧令牌失效）
        "confirm_token": batch.confirm_token,
        "demo_epoch": batch.demo_epoch,
    }


def confirm_print_batch(db: Session, batch_id: int, results: list[dict], operator: str,
                        confirm_token: str = "") -> dict:
    """按页确认打印结果：事务级防重 + 固化页清单 + 版本/身份防串改（R10-07/R10-09/R10-10）。

    - 令牌缺失/不匹配、演示轮次不一致、旧库无令牌批次一律 400；
    - 页确认认领通过 print_batch_page_confirmations 唯一约束 + INSERT OR IGNORE 在数据库层原子完成，
      不依赖进程内存判断；并发同页同结果只有一个请求抢到（applied），另一个 200 且 applied=[]；
    - 抢到认领后持有 SQLite 写锁期间重读最新 pages_json（Core 直读），更新后用 Core UPDATE 落库，
      不会以旧会话快照覆盖其他页刚提交的确认结果；
    - 同一页允许先 failed 后 success；一旦成功，同批后续 success/failed 均跳过且不改状态；
    - 跨批次：已成功的版本不被迟到失败倒退（不重新入队）；不同批次合法打印历史均保留；
    - 批次打印历史写入建批时固化的 payload 快照，绝不拿当前新版内容冒充旧版。
    """
    batch = repo.leaves.get_batch(db, batch_id)  # 每次请求只读取一次（兼容测试栅栏）
    if batch is None:
        raise BizError("打印批次不存在（或已随演示空间重置作废）")
    if not batch.confirm_token:
        raise BizError("该打印批次缺少确认令牌（旧库批次或无令牌批次不可直接确认），请重新建立打印批次")
    if not confirm_token or confirm_token != batch.confirm_token:
        raise BizError(
            "批次确认令牌缺失或不匹配：该批次可能属于已重置的演示轮次，"
            "请重新建立打印批次后再确认"
        )
    current_epoch = _current_demo_epoch(db)
    if batch.demo_epoch != current_epoch:
        raise BizError("打印批次所属演示轮次已变化（已重置作废）：请重新建立打印批次后再确认")

    expected_token = batch.confirm_token
    expected_epoch = int(batch.demo_epoch) if batch.demo_epoch is not None else 1

    initial_pages = json.loads(batch.pages_json or "[]")
    if not initial_pages:
        raise BizError("该批次没有可确认的页")
    valid_page_nos = {int(p["page"]) for p in initial_pages}

    # 严格整体校验全部请求项（拒绝 bool/float/字符串/越界），任何非法项整单拒绝、零写入
    validated: list[tuple[int, str]] = []
    for r in results:
        if not isinstance(r, dict) or type(r.get("page")) is not int:  # type() 排除 bool 子类
            raise BizError("页码必须为合法正整数（不接受小数、布尔值或字符串）")
        page_no = r["page"]
        result = r.get("result")
        if page_no < 1 or page_no not in valid_page_nos:
            raise BizError(f"页码 {page_no} 不在该批次内")
        if result not in ("success", "failed"):
            raise BizError("打印结果必须为成功或部分失败")
        validated.append((page_no, result))

    applied, skipped = [], []
    final_pages, final_status = initial_pages, batch.status
    verified_lock_batch = False

    for page_no, result in validated:
        claimed = repo.leaves.claim_page_confirmation(db, batch_id, page_no, result, operator)
        if not verified_lock_batch:
            # 首次 claim 已在本事务内取得 SQLite 写锁；用 Core 查询复核批次代次、令牌与轮次未被重置替换
            row = db.execute(
                select(PrintBatch.confirm_token, PrintBatch.demo_epoch)
                .where(PrintBatch.id == batch_id)
            ).one_or_none()
            db_epoch = db.execute(
                select(Classroom.demo_epoch).order_by(Classroom.id).limit(1)
            ).scalar()
            current_epoch_db = int(db_epoch) if db_epoch is not None else 1
            if (row is None or row[0] != expected_token or row[0] != confirm_token
                    or row[1] != expected_epoch or current_epoch_db != expected_epoch):
                raise BizError(
                    "打印批次已重置或确认令牌已失效（批次编号可能被新批次复用）："
                    "本次旧确认已整体回滚，不能写入当前新批次，请重新建立打印批次"
                )
            verified_lock_batch = True
        # 无论是否抢到，都读取当前事务可见的最新 DB 页状态
        pages_data, status_now = repo.leaves.fresh_batch_state(db, batch_id)
        by_page = {int(p["page"]): p for p in pages_data}
        page = by_page[page_no]
        final_pages, final_status = pages_data, status_now

        already_done = (
            page.get("result") == "success"
            or (page.get("result") is not None and page.get("result") == result)
        )
        if not claimed or already_done:
            if claimed and already_done:
                # 例如并发/迟到的 failed 撞上已 success：撤回刚认领的行，不写记录、不改状态
                repo.leaves.release_page_confirmation(db, batch_id, page_no, result)
            skipped.append({"page": page_no, "result": page.get("result") or result})
            db.flush()
            continue

        page["result"] = result
        applied.append({"page": page_no, "result": result,
                        "notes": [n["code"] for n in page["notes"]]})
        for n in page["notes"]:
            seg = repo.leaves.get_segment(db, n["segment_id"])
            if seg is None:
                continue
            note_uid = n.get("segment_uid")
            if note_uid and seg.segment_uid != note_uid:
                # 页内固化的段实例身份与当前 id 不符（如旧库残留批次指向复用 id）：不写新段
                continue
            note_epoch = n.get("demo_epoch", expected_epoch)
            payload = n.get("payload") or {}
            version_same = (
                n["content_version"] == seg.content_version
                and note_epoch == current_epoch
                and expected_epoch == current_epoch
            )
            seg_child = repo.basic.get_child(db, seg.child_id)
            seg_has_effective_days = bool(effective_leave_days(db, seg, None, seg_child))
            # 先查既有成功历史再写本次记录（Session autoflush=False 下语义明确）
            already_success = any(
                p.result == "success" and p.content_version == n["content_version"]
                for p in repo.leaves.print_records_for(db, seg.id)
            )
            db.add(PrintRecord(
                segment_id=seg.id, printed_by=operator, pages=1,
                result=result, content_version=n["content_version"],
                content_json=json.dumps(payload, ensure_ascii=False, default=str),
                note=f"批次 #{batch_id} 第 {page_no} 页",
            ))
            if version_same and seg.active and not seg.merged_into and seg_has_effective_days:
                # 版本/身份未变：随结果更新当前版本状态；版本已变只留旧版物理记录，新版仍待打
                if result == "success" or not already_success:
                    seg.print_status = "printed" if result == "success" else "unprinted"

        final_status = "done" if all(p.get("result") is not None for p in pages_data) else "pending"
        repo.leaves.save_batch_pages(db, batch_id, pages_data, final_status)
        final_pages = pages_data
        db.flush()

    # 补打不增请假段或退费：批次确认只影响打印状态；响应附带最新固化页清单供前端同步
    return {"ok": True, "id": batch_id, "status": final_status,
            "applied": applied, "already_confirmed": skipped, "pages": final_pages}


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
