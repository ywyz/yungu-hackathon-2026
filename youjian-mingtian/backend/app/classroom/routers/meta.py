from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.db import get_db
from app.classroom.rules import calendar_rules as cal
from app.classroom.schemas.requests import ChildIn
from app.classroom.services import attendance_service, overview_service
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
    enroll = cal.parse_date(payload.enroll_date) if payload.enroll_date else None
    if payload.exit_date:
        exit_d = cal.safe_parse_date(payload.exit_date, "离园/转班生效日期")
        if enroll and exit_d < enroll:
            raise BizError("离园/转班生效日期不能早于入园日期")
    else:
        exit_d = None
    if existing is not None and payload.enroll_date == "" and existing.enroll_date:
        enroll = existing.enroll_date  # 表单空串不覆盖已有入园日期
    return enroll, exit_d


def _check_exit_date_conflicts(db: Session, child: Child, exit_d, old_exit) -> None:
    """追溯设置离园/转班生效日期：生效日之后的历史记录属于班籍冲突。

    明确列出冲突日期并阻止直接保存（不静默删历史）；
    生效日当日及之前的既有记录保留为历史。
    """
    from sqlalchemy import select as _select

    from app.classroom.models import AttendanceRecord
    if exit_d is None:
        return
    if old_exit is not None and old_exit == exit_d:
        return  # 生效日期未变更
    rec_dates = sorted({
        r.date for r in db.scalars(
            _select(AttendanceRecord)
            .where(AttendanceRecord.child_id == child.id, AttendanceRecord.date > exit_d)
        )
    })
    seg_over = [s for s in repo.leaves.active_segments(db, child.id) if s.end_date > exit_d]
    if not rec_dates and not seg_over:
        return
    parts = []
    if rec_dates:
        shown = "、".join(cal.fmt_date(d) for d in rec_dates[:5])
        more = f" 等 {len(rec_dates)} 天" if len(rec_dates) > 5 else ""
        parts.append(f"生效日期之后已有考勤记录：{shown}{more}")
    if seg_over:
        segs = "、".join(f"{s.code}（至 {cal.fmt_date(s.end_date)}）" for s in seg_over[:5])
        parts.append(f"生效日期之后仍有请假段：{segs}")
    raise BizError(
        f"离园/转班生效日期 {cal.fmt_date(exit_d)} 与历史记录冲突，不能直接保存："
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
        birth_date=cal.parse_date(payload.birth_date) if payload.birth_date else None,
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
def update_child(child_id: int, payload: ChildIn, db: Session = Depends(get_db)):
    child = repo.basic.get_child(db, child_id)
    if child is None:
        raise BizError("幼儿不存在")
    if payload.code and payload.code != child.code:
        if repo.basic.get_child_by_code(db, payload.code):
            raise BizError(f"幼儿编号 {payload.code} 已存在")
        child.code = payload.code
    old_exit = child.exit_date
    old_name = child.name
    enroll, exit_d = _parse_child_dates(payload, child)
    # 班籍与历史冲突：明确列日期并阻止直接保存（在写入前校验，失败不落库）
    _check_exit_date_conflicts(db, child, exit_d, old_exit)
    child.name = payload.name
    child.gender = payload.gender
    child.birth_date = cal.parse_date(payload.birth_date) if payload.birth_date else None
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
    # 姓名是请假条纸面内容：变化即升版（新版本待打）；重复保存同名不升版（P3）
    if child.name != old_name:
        from app.classroom.services import leave_service
        leave_service.bump_paper_versions(
            db, repo.leaves.active_segments(db, child.id),
            _teacher(db) or payload.guardian_name, f"名册修改姓名：{old_name} → {child.name}",
        )
    return {"ok": True}
