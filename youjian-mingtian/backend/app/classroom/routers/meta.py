from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.db import get_db, get_write_db
from app.classroom.models import AttendanceRecord, Child, DayConfirmation, SicknessFollowup
from app.classroom.rules import calendar_rules as cal
from app.classroom.schemas.requests import ChildIn
from app.classroom.services import attendance_service, leave_service, overview_service, refund_service
from app.classroom.services.errors import BizError

router = APIRouter(tags=["meta"])


def _teacher(db: Session) -> str:
    classroom = repo.basic.get_classroom(db)
    return classroom.teacher_name if classroom else ""


@router.get("/meta")
def meta(request: Request, db: Session = Depends(get_db)):
    classroom = repo.basic.get_classroom(db)
    if classroom is None:
        raise BizError("尚未初始化演示数据")
    from app.classroom.db import visitor_id_of, visitor_mode_enabled
    return {
        "class_name": classroom.name,
        "teacher_name": classroom.teacher_name,
        "semester": classroom.semester,
        "school_year": classroom.school_year,
        "demo_focus_date": classroom.demo_focus_date,
        "months": attendance_service.available_months(db),
        "demo_notice": "虚构演示数据",
        # 多人演示模式（D1）：按访客隔离；单人模式两者为 false/空
        "visitor_mode": visitor_mode_enabled(),
        "visitor_id": visitor_id_of(request),
    }


@router.get("/overview")
def overview(date: str | None = None, db: Session = Depends(get_db)):
    from app.classroom.services import demo_service
    from app.classroom.rules.calendar_rules import safe_parse_date
    d = safe_parse_date(date, "查询日期") if date else demo_service.focus_date(db)
    return overview_service.overview(db, d)


@router.get("/children")
def children(db: Session = Depends(get_db)):
    classroom = repo.basic.get_classroom(db)
    name = classroom.name if classroom else ""
    rows = []
    for c in repo.basic.list_children(db, active_only=False):
        rows.append({
            "id": c.id, "code": c.code, "name": c.name, "gender": c.gender,
            "birth_date": cal.fmt_date(c.birth_date) if c.birth_date else "",
            "class_name": name,
            "enroll_date": cal.fmt_date(c.enroll_date) if c.enroll_date else "",
            "exit_date": cal.fmt_date(c.exit_date) if c.exit_date else "",
            "status": c.status,
            "guardian_name": c.guardian_name, "guardian_phone_alias": c.guardian_phone_alias,
            "payer_name": c.payer_name, "cardholder_alias": c.cardholder_alias,
            "payment_status": c.payment_status,
            "afterschool_enrolled": c.afterschool_enrolled, "afterschool_paid": c.afterschool_paid,
            "insurance_status": c.insurance_status,
            "refund_account_verified": c.refund_account_verified,
            "note": c.note,
        })
    return {"rows": rows}


def _parse_child_dates(payload: ChildIn, existing: Child | None) -> tuple:
    """入园与离园/转班日期解析与一致性校验。"""
    enroll = cal.safe_parse_date(payload.enroll_date, "入园日期") if payload.enroll_date else None
    if payload.exit_date:
        exit_d = cal.safe_parse_date(payload.exit_date, "离园/转班生效日期")
        if enroll and exit_d < enroll:
            raise BizError("离园/转班生效日期不能早于入园日期")
    else:
        exit_d = None
    if existing is not None and payload.enroll_date == "" and existing.enroll_date:
        enroll = existing.enroll_date  # 表单空串不覆盖已有入园日期
    return enroll, exit_d


def _fmt_dates(dates: list) -> str:
    ordered = sorted(set(dates))
    if len(ordered) <= 40:
        return "、".join(cal.fmt_date(d) for d in ordered)
    head = "、".join(cal.fmt_date(d) for d in ordered[:35])
    return f"{head} 等共 {len(ordered)} 天（最晚 {cal.fmt_date(ordered[-1])}）"


def _check_roster_date_conflicts(db: Session, child: Child, enroll, exit_d,
                                 old_enroll, old_exit) -> None:
    """追溯修改入园/离园日期：被新班籍区间排除的既有考勤、请假、病缺必须阻止。

    - 离园/转班生效日当天及之后均不属于原班有效班籍：已确认考勤在生效日当天即冲突；
      未确认日上的计划请假/例外仅延伸至生效日之后时冲突（生效日当天的草稿记录由下游按有效班籍排除，不删历史）；
    - 推迟入园日期时，原入园日至新入园日之间的既有记录不能静默排除；
      提前入园日期时，新入园日之前的既有记录同样属于冲突；
    - 生效日期未变化的旧库冲突允许继续保存其他字段（保留既有行为）。
    """
    if exit_d is not None and exit_d < (enroll or exit_d):
        raise BizError("离园/转班生效日期不能早于入园日期")

    pre_enroll_check = enroll is not None and enroll != old_enroll
    exit_check = exit_d is not None and exit_d != old_exit
    if not pre_enroll_check and not exit_check:
        return

    def before_new_enroll(d) -> bool:
        if not pre_enroll_check or d >= enroll:
            return False
        # 推迟入园只拦截本次新排除的日期；提前入园拦截所有仍早于入园日的记录
        return d >= old_enroll if (old_enroll is not None and enroll > old_enroll) else True

    confirmed_dates = {dc.date for dc in db.scalars(select(DayConfirmation))} if exit_check else set()

    def attendance_outside(d) -> bool:
        return before_new_enroll(d) or (exit_check and d >= exit_d and d in confirmed_dates)

    def segment_outside(d) -> bool:
        # 假段延伸至生效日之后（> exit_d）属于明确冲突；生效日当天的未确认计划段按班籍排除
        return before_new_enroll(d) or (exit_check and d > exit_d)

    workdays = repo.basic.all_workdays(db)
    rec_dates = [r.date for r in db.scalars(
        select(AttendanceRecord).where(AttendanceRecord.child_id == child.id)
    ) if attendance_outside(r.date)]
    seg_dates: list = []
    seg_codes: set[str] = set()
    for s in repo.leaves.active_segments(db, child.id):
        days = (cal.working_days_in_range(workdays, s.start_date, s.end_date)
                if s.scope == "full" else [s.start_date])
        hit = [d for d in days if segment_outside(d)]
        if hit:
            seg_dates.extend(hit)
            seg_codes.add(s.code)
    fu_dates = [f.date for f in db.scalars(
        select(SicknessFollowup).where(SicknessFollowup.child_id == child.id)
    ) if attendance_outside(f.date)]

    if not (rec_dates or seg_dates or fu_dates):
        return
    parts = []
    if rec_dates:
        parts.append(f"新班籍区间之外已有考勤记录日期：{_fmt_dates(rec_dates)}")
    if fu_dates:
        parts.append(f"病缺登记日期：{_fmt_dates(fu_dates)}")
    if seg_codes:
        parts.append(f"涉及请假段：{'、'.join(sorted(seg_codes))}（冲突日期 {_fmt_dates(seg_dates)}）")
    reasons = []
    if pre_enroll_check:
        reasons.append(f"入园日期 {cal.fmt_date(enroll)}")
    if exit_check:
        reasons.append(f"离园/转班生效日期 {cal.fmt_date(exit_d)}")
    raise BizError(
        f"{'、'.join(reasons)} 与历史记录冲突，不能直接保存："
        + "；".join(parts)
        + "。请先更正或撤销冲突日期的记录；历史不会被静默删除"
    )


@router.post("/children")
def create_child(payload: ChildIn, db: Session = Depends(get_db)):
    from app.classroom.models import Child
    classroom = repo.basic.get_classroom(db)
    code = payload.code.strip()
    if not code:
        existing = repo.basic.list_children(db, active_only=False)
        code = f"K{len(existing) + 1:02d}"
    if repo.basic.get_child_by_code(db, code):
        raise BizError(f"幼儿编号 {code} 已存在（编号是唯一标识，同名幼儿需使用不同编号）")
    enroll, exit_d = _parse_child_dates(payload, None)
    child = Child(
        code=code, name=payload.name, gender=payload.gender,
        birth_date=cal.safe_parse_date(payload.birth_date, "出生日期") if payload.birth_date else None,
        classroom_id=classroom.id if classroom else 1,
        enroll_date=enroll, exit_date=exit_d,
        status=payload.status, guardian_name=payload.guardian_name,
        guardian_phone_alias=payload.guardian_phone_alias, payer_name=payload.payer_name,
        cardholder_alias=payload.cardholder_alias, payment_status=payload.payment_status,
        afterschool_enrolled=payload.afterschool_enrolled, afterschool_paid=payload.afterschool_paid,
        insurance_status=payload.insurance_status,
        refund_account_verified=payload.refund_account_verified, note=payload.note,
    )
    db.add(child)
    db.flush()
    return {"ok": True, "id": child.id, "code": child.code}


@router.put("/children/{child_id}")
def update_child(child_id: int, payload: ChildIn, db: Session = Depends(get_write_db)):
    child = repo.basic.get_child(db, child_id)
    if child is None:
        raise BizError("幼儿不存在")
    if payload.code and payload.code != child.code:
        if repo.basic.get_child_by_code(db, payload.code):
            raise BizError(f"幼儿编号 {payload.code} 已存在")
    old_enroll = child.enroll_date
    old_exit = child.exit_date
    old_name = child.name
    old_status = child.status
    enroll, exit_d = _parse_child_dates(payload, child)
    # 班籍与历史冲突：明确列日期并阻止直接保存（在写入前校验，失败不落库）
    _check_roster_date_conflicts(db, child, enroll, exit_d, old_enroll, old_exit)
    roster_changed = (enroll != old_enroll or exit_d != old_exit or payload.status != old_status)
    # 追溯修改班籍若使已有有效晚托核定所在月份失去有效班籍交集：沿用冲突拦截机制，保护账表与流水一致
    if roster_changed and child.afterschool_enrolled:
        for m in [c.month for c in repo.finance.month_configs(db)]:
            a_exist = repo.finance.get_assessment(db, child.id, m)
            if refund_service.has_effective_assessment(a_exist) and not refund_service.afterschool_month_eligible(
                db, child, m, enroll_date=enroll, exit_date=exit_d, status=payload.status
            ):
                raise BizError(
                    f"班籍生效日期/状态调整会使 {m} 已核定的晚托记录脱离有效班籍区间，与已有财务核定冲突，不能直接保存；"
                    "请先更正或撤销该月晚托核定后再调整班籍（历史核定与流水不会被删除）"
                )
    afterschool_flags_changed = (
        payload.afterschool_enrolled != child.afterschool_enrolled
        or payload.afterschool_paid != child.afterschool_paid
    )
    months = [c.month for c in repo.finance.month_configs(db)] if (roster_changed or afterschool_flags_changed) else []
    before_amounts = {m: refund_service.child_amounts(db, m) for m in months}
    # 变更前逐段捕获纸面指纹（覆盖姓名与班籍变化引起的有效区间/天数变化）
    paper_before = {}
    for s in repo.leaves.active_segments(db, child.id):
        key = s.segment_uid or str(s.id)
        paper_before[key] = leave_service._paper_fingerprint(leave_service._paper_payload(db, s))
    if payload.code and payload.code != child.code:
        child.code = payload.code
    child.name = payload.name
    child.gender = payload.gender
    child.birth_date = cal.safe_parse_date(payload.birth_date, "出生日期") if payload.birth_date else None
    child.enroll_date, child.exit_date = enroll, exit_d
    child.status = payload.status
    child.guardian_name = payload.guardian_name
    child.guardian_phone_alias = payload.guardian_phone_alias
    child.payer_name = payload.payer_name
    child.cardholder_alias = payload.cardholder_alias
    child.payment_status = payload.payment_status
    child.afterschool_enrolled = payload.afterschool_enrolled
    child.afterschool_paid = payload.afterschool_paid
    child.insurance_status = payload.insurance_status
    child.refund_account_verified = payload.refund_account_verified
    child.note = payload.note
    db.flush()
    # 合法班籍或晚托报名/缴费状态变更若改变退费金额，逐月记录真实前后差额（不删除或清空旧流水）
    diff_reason = ("班籍变更" if roster_changed and not afterschool_flags_changed
                   else "晚托报名/缴费状态变更" if afterschool_flags_changed and not roster_changed
                   else "班籍及晚托状态变更")
    for m in months:
        after = refund_service.child_amounts(db, m)
        refund_service.log_refund_diffs(
            db, m, before_amounts[m], after, diff_reason,
            f"{child.code} 班籍/晚托缴费状态调整", _teacher(db) or "班主任",
        )
    # 纸面指纹（含姓名、有效区间与天数）仅真实变化才升版一次；已印内容变化自动转 reprint_needed
    changed_segs = []
    for s in repo.leaves.active_segments(db, child.id):
        key = s.segment_uid or str(s.id)
        if key in paper_before and leave_service._paper_fingerprint(leave_service._paper_payload(db, s)) != paper_before[key]:
            changed_segs.append(s)
    if changed_segs:
        parts = []
        if child.name != old_name:
            parts.append(f"名册修改姓名：{old_name} → {child.name}")
        if roster_changed:
            parts.append("班籍生效日期/在园状态调整")
        leave_service.bump_paper_versions(
            db, changed_segs, _teacher(db) or payload.guardian_name,
            "；".join(parts) or "名册纸面内容变更",
        )
    return {"ok": True}
