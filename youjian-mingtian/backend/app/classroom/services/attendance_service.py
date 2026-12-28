"""每日考勤服务：例外登记、一次确认其余幼儿出勤、月度视图。"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.db import begin_write_transaction
from app.classroom.models import AttendanceRecord, DayConfirmation
from app.classroom.rules import calendar_rules as cal
from app.classroom.rules.stats_rules import classify_child_day, has_sick
from app.classroom.services import leave_service, refund_service, sickness_service
from app.classroom.services.errors import BizError


def _enrolled_children(db: Session, d: date) -> list:
    """当日有效班籍：在园且已入园；离园/转班按生效日期；旧数据按既有记录保留。"""
    return repo.basic.roster_on(db, d)[0]


def _roster_pending_view(db: Session, children: list) -> list[dict]:
    return [{"child_code": c.code, "child_name": c.name,
             "note": "离园/转班生效日期待核，历史按既有记录保留"} for c in children]


def _plan_statuses(segments, d: date) -> tuple[str, str]:
    """按覆盖该日的请假段推定上午/下午状态（同一天至多一类假别）。"""
    am = pm = "present"
    for s in segments:
        if s.child_id is None:
            continue
        if s.start_date <= d <= s.end_date:
            if s.scope == "full":
                am = pm = s.leave_type
            elif s.scope == "am":
                am = s.leave_type
            else:
                pm = s.leave_type
    return am, pm


def day_view(db: Session, d: date) -> dict:
    classroom = repo.basic.get_classroom(db)
    workdays = repo.basic.all_workdays(db)
    is_workday = d in workdays
    cal_day = next((cd for cd in repo.basic.month_calendar_days(db, d.year, d.month) if cd.date == d), None)
    confirmation = repo.basic.get_day_confirmation(db, d)
    confirmed = confirmation is not None
    recs = {r.child_id: r for r in repo.basic.records_for_date(db, d)}
    children, legacy_pending = repo.basic.roster_on(db, d)

    counts = {"expected": 0, "full_present": 0, "partial": 0, "full_absent": 0, "pending": 0, "sick": 0}
    rows = []
    for c in children:
        r = recs.get(c.id)
        am, pm = (r.am_status, r.pm_status) if r else (None, None)
        if is_workday:
            category = classify_child_day(am, pm, confirmed)
            sick = has_sick(am, pm)
            counts["expected"] += 1
            counts[category] += 1
            if sick:
                counts["sick"] += 1
        else:
            # 休息日、休园日或非园历日期不计应到人数
            category, sick = "closed", False
        rows.append({
            "child_id": c.id, "child_code": c.code, "child_name": c.name, "gender": c.gender,
            "am": am, "pm": pm, "category": category, "sick": sick,
        })

    return {
        "date": cal.fmt_date(d),
        "day_code": cal_day.day_code if cal_day else "",
        "is_workday": is_workday,
        "day_note": (cal_day.note if cal_day else "") or ("" if is_workday else "非园历日期，请先核对"),
        "confirmed": confirmed,
        "confirmed_by": confirmation.confirmed_by if confirmation else "",
        "confirmed_at": confirmation.confirmed_at.isoformat(sep=" ", timespec="seconds") if confirmation else "",
        "class_name": classroom.name if classroom else "",
        "rows": rows,
        "counts": counts,
        # 旧库缺离园/转班生效日期：按既有记录保留历史并提示待核
        "roster_pending_children": _roster_pending_view(db, legacy_pending),
        "pending_children": [r["child_name"] for r in rows if r["category"] == "pending"],
        "unconfirmed_count": counts["pending"],
    }


def register_exception(db: Session, payload: dict, operator: str) -> dict:
    d = cal.safe_parse_date(payload.get("date"), "考勤日期")
    if d not in repo.basic.all_workdays(db):
        raise BizError(f"{cal.fmt_date(d)} 不是工作日，无需登记考勤")
    child = repo.basic.get_child(db, payload["child_id"])
    if child is None:
        raise BizError("幼儿不存在")
    # 统一按考勤实际发生日期判断有效班籍（与应到名单 roster_on / child_valid_on 一致）
    if not repo.basic.child_valid_on(db, child, d):
        if child.enroll_date and child.enroll_date > d:
            raise BizError(f"{cal.fmt_date(d)} 该幼儿尚未入园（入园日期 {cal.fmt_date(child.enroll_date)}）")
        raise BizError(
            f"{cal.fmt_date(d)} 不在该幼儿有效班籍内（离园/转班生效日期及之后按已有班籍规则排除）"
        )
    scope = payload.get("scope", "full")
    if scope not in ("full", "am", "pm"):
        raise BizError("考勤时段不合法")
    leave_type = payload.get("leave_type")
    if leave_type not in ("sick", "personal", "other"):
        raise BizError("缺勤类型不合法，待确认请使用「确认其余幼儿出勤」")
    reason = payload.get("reason", "")

    if leave_type == "sick":
        actives_on_day = [s for s in repo.leaves.active_segments(db, child.id)
                          if s.start_date <= d <= s.end_date]
        if not actives_on_day:
            # 无申请依据：仅登记实际病缺半天（另一半天保持待确认），不生成请假条
            month = d.strftime("%Y-%m")
            before = refund_service.child_amounts(db, month)
            rec = repo.basic.record_for(db, child.id, d)
            am, pm = (rec.am_status, rec.pm_status) if rec else (None, None)
            if scope == "full":
                am, pm = "sick", "sick"
            elif scope == "am":
                am = "sick"
                pm = pm if pm is not None else "pending"
            else:
                pm = "sick"
                am = am if am is not None else "pending"
            leave_service._set_attendance(db, child.id, d, am, pm, operator, "病缺登记（无申请依据）")
            # 未确认的未来预登记不提前派待办；但已确认的实际考勤日（即使晚于聚焦日）必须立即建立跟进
            confirmed = repo.basic.get_day_confirmation(db, d) is not None
            if d <= leave_service._focus_date(db) or confirmed:
                sickness_service.ensure_followups(db, child.id, [d], "", reason, explicit_reason=True)
                sickness_service.refresh_return_status(db, child.id)
            db.flush()
            # 原业务更新与流水同一事务：考勤变化引起的退费差额即时入账，重复提交不重复记账
            after = refund_service.child_amounts(db, month)
            refund_service.log_refund_diffs(
                db, month, before, after, "考勤例外登记（无申请依据病缺）",
                f"{cal.fmt_date(d)} {child.code} 登记实际病缺（不补请假条、不联动晚托）",
                operator,
            )
            db.flush()
            return {"segment_code": "", "day": day_view(db, d)}

    seg = leave_service.upsert_leave(
        db, child, d, d, scope, leave_type,
        reason, payload.get("receiver", ""), operator,
    )
    db.flush()
    return {"segment_code": seg.code, "day": day_view(db, d)}


def _ensure_confirmed_day_followups(db: Session, d: date, children: list) -> None:
    """按已确认日的实际病缺考勤补齐逐日跟进（幂等，不补造假条、不改晚托）。"""
    segments = repo.leaves.active_segments(db)
    for c in children:
        rec = repo.basic.record_for(db, c.id, d)
        if rec is None or "sick" not in (rec.am_status, rec.pm_status):
            continue
        covering = next((s for s in segments
                         if s.child_id == c.id and s.leave_type == "sick"
                         and s.start_date <= d <= s.end_date), None)
        sickness_service.ensure_followups(
            db, c.id, [d], covering.code if covering else "",
            covering.reason if covering else "")
    for c in children:
        sickness_service.refresh_return_status(db, c.id)


def confirm_rest(db: Session, d: date, operator: str) -> dict:
    # 写事务保护：在读取确认状态前获得 SQLite 写锁，覆盖考勤、确认、病缺跟进、退费差额与基准同事务提交
    db.expire_all()
    begin_write_transaction(db)
    if d not in repo.basic.all_workdays(db):
        raise BizError(f"{cal.fmt_date(d)} 不是工作日")
    if repo.basic.get_day_confirmation(db, d) is not None:
        # 重复点击/并发后到请求读到已确认：遵循 already_confirmed 语义且不重复生成流水
        _ensure_confirmed_day_followups(db, d, _enrolled_children(db, d))
        db.flush()
        return {"day": day_view(db, d), "already_confirmed": True}
    month = d.strftime("%Y-%m")
    before = refund_service.child_amounts(db, month)
    children = _enrolled_children(db, d)
    recs = {r.child_id: r for r in repo.basic.records_for_date(db, d)}
    segments = repo.leaves.active_segments(db)
    planned: dict[int, tuple[str, str]] = {}
    for c in children:
        if c.id in recs:
            continue
        am, pm = _plan_statuses([s for s in segments if s.child_id == c.id], d)
        planned[c.id] = (am, pm)
        db.add(AttendanceRecord(child_id=c.id, date=d, am_status=am, pm_status=pm))
    # 已登记例外的幼儿：其余待确认半天按出勤确认
    for rec in recs.values():
        if rec.child_id not in {c.id for c in children}:
            continue
        if rec.am_status in (None, "pending"):
            rec.am_status = "present"
        if rec.pm_status in (None, "pending"):
            rec.pm_status = "present"
    db.add(DayConfirmation(date=d, confirmed_at=datetime.now(), confirmed_by=operator))
    db.flush()
    # 确认到实际病缺（按计划落地或例外登记，含无申请依据）后生成逐日跟进；实际返园自动结束跟进
    _ensure_confirmed_day_followups(db, d, children)
    db.flush()
    after = refund_service.child_amounts(db, month)
    refund_service.log_refund_diffs(
        db, month, before, after, "考勤确认",
        f"{cal.fmt_date(d)} 确认其余幼儿出勤并核实实际病缺", operator or "林老师",
    )
    db.flush()
    return {"day": day_view(db, d), "already_confirmed": False}


def month_view(db: Session, month: str) -> dict:
    y, m = (int(x) for x in month.split("-"))
    cal_days = repo.basic.month_calendar_days(db, y, m)
    confirmed_dates = {dc.date for dc in repo.basic.confirmations_for_month(db, y, m)}
    records = repo.basic.records_for_month(db, y, m)
    rec_map = {(r.child_id, r.date): r for r in records}
    children = repo.basic.list_children(db, active_only=False)
    legacy_pending = {}
    days = []
    for cd in cal_days:
        d = cd.date
        if not cd.is_workday:
            days.append({"date": cal.fmt_date(d), "is_workday": False, "day_code": "", "note": cd.note,
                         "counts": None, "confirmed": False})
            continue
        confirmed = d in confirmed_dates
        counts = {"expected": 0, "full_present": 0, "partial": 0, "full_absent": 0, "pending": 0, "sick": 0}
        for c in children:
            # 按发生日有效班籍核算：入园前、离园/转班生效日后不计应到
            if not repo.basic.child_valid_on(db, c, d):
                continue
            if c.status != "active" and not c.exit_date:
                legacy_pending[c.code] = c  # 旧数据缺生效日期：按既有记录保留，提示待核
            r = rec_map.get((c.id, d))
            am, pm = (r.am_status, r.pm_status) if r else (None, None)
            category = classify_child_day(am, pm, confirmed)
            counts["expected"] += 1
            counts[category] += 1
            if has_sick(am, pm):
                counts["sick"] += 1
        days.append({"date": cal.fmt_date(d), "is_workday": True, "day_code": cd.day_code,
                     "note": cd.note, "counts": counts, "confirmed": confirmed})
    return {"month": month, "days": days,
            "roster_pending_children": _roster_pending_view(db, list(legacy_pending.values()))}


def child_month_detail(db: Session, child_id: int, month: str) -> dict:
    child = repo.basic.get_child(db, child_id)
    if child is None:
        raise BizError("幼儿不存在")
    y, m = (int(x) for x in month.split("-"))
    workdays = repo.basic.month_workdays(db, y, m)
    confirmed_dates = {dc.date for dc in repo.basic.confirmations_for_month(db, y, m)}
    recs = {(r.date): r for r in repo.basic.records_for_month(db, y, m) if r.child_id == child_id}
    rows = []
    present_days = absent_days = 0
    for d in workdays:
        if not repo.basic.child_valid_on(db, child, d):
            continue  # 发生日不在有效班籍内（入园前/离园转班生效日后）
        r = recs.get(d)
        am, pm = (r.am_status, r.pm_status) if r else (None, None)
        category = classify_child_day(am, pm, d in confirmed_dates)
        if category == "full_present":
            present_days += 1
        elif category == "full_absent":
            absent_days += 1
        rows.append({"date": cal.fmt_date(d), "am": am, "pm": pm, "category": category})
    segments = [leave_service.segment_view(db, s, month)
                for s in repo.leaves.active_segments(db, child_id)
                if any(d.year == y and d.month == m
                       for d in cal.working_days_in_range(repo.basic.all_workdays(db), s.start_date, s.end_date))]
    return {
        "child": {"id": child.id, "code": child.code, "name": child.name, "gender": child.gender},
        "month": month,
        "rows": rows,
        "present_days": present_days,
        "absent_days": absent_days,
        "segments": segments,
    }


def available_months(db: Session) -> list[str]:
    months = set()
    for cd in repo.basic.all_workdays(db):
        months.add(cd.strftime("%Y-%m"))
    for c in repo.finance.month_configs(db):
        months.add(c.month)
    return sorted(months)
