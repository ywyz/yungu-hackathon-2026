"""虚构演示数据：一键重置与跨月演示场景。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.classroom.models import (
    AfterschoolAssessment,
    AttendanceRecord,
    AuditLog,
    CalendarDay,
    Child,
    Classroom,
    ContactLog,
    DayConfirmation,
    LeaveSegment,
    MonthConfig,
    PrintBatch,
    PrintRecord,
    RefundAdjustment,
    SicknessFollowup,
)
from app.classroom.models.leave import PrintBatchPageConfirmation
from app.classroom.rules import calendar_rules as cal
from app.classroom.services import leave_service, sickness_service
from app.classroom.services.errors import BizError

FIXTURE_PATH = Path(__file__).resolve().parents[4] / "fixtures" / "demo.json"


def _wipe(db: Session) -> None:
    # PrintBatch 及其页确认认领一并清理（P4/R10-10）：重置作废旧批次与认领，旧确认不能误标新假条
    for model in (ContactLog, SicknessFollowup, PrintBatchPageConfirmation, PrintBatch,
                  PrintRecord, LeaveSegment,
                  AttendanceRecord, DayConfirmation, RefundAdjustment, AfterschoolAssessment,
                  MonthConfig, AuditLog, CalendarDay, Child, Classroom):
        db.query(model).delete()
    db.flush()


def _load_calendar(db: Session, entries: list[dict]) -> None:
    for entry in entries:
        y, m = (int(x) for x in entry["month"].split("-"))
        closed = set(entry.get("closed", []))
        code_n = 0
        d = date(y, m, 1)
        while d.month == m:
            weekend = d.weekday() >= 5
            is_workday = (not weekend) and (d.isoformat() not in closed)
            code = ""
            if is_workday and entry.get("code_days"):
                code_n += 1
                code = f"{entry['code_days']}{code_n:02d}"
            note = ""
            if not is_workday:
                note = "休园日" if d.isoformat() in closed else ("周末" if weekend else "")
            db.add(CalendarDay(date=d, is_workday=is_workday, day_code=code, note=note))
            d += timedelta(days=1)
    db.flush()


def _business_table_counts(db: Session) -> dict[str, int]:
    """统计除 alembic_version 外全部实际业务表的行数（含 ORM 之外可能存在的业务表）。"""
    from sqlalchemy import text

    rows = db.execute(text(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
    )).fetchall()
    counts: dict[str, int] = {}
    for (table_name,) in rows:
        safe_t = str(table_name).replace('"', '""')
        counts[str(table_name)] = int(
            db.execute(text(f'SELECT COUNT(*) FROM "{safe_t}"')).scalar() or 0
        )
    return counts


def ensure_demo_seed(db: Session, label: str = "数据库") -> str:
    """仅当数据库所有业务表确实全空时才载入初始演示数据。

    - classrooms 已有行：直接视为已有空间，不 seed（返回 existing）；
    - classrooms 为空但任一业务表有残留记录：绝不调用 reset 覆盖，明确报错并保留现场；
    - 所有业务表全空（首次启动）：调用 demo_service.reset 载入演示数据（返回 seeded）。
    用户主动调用 POST /demo/reset 的显式重置行为不受本函数限制。
    """
    from sqlalchemy import text

    classroom_count = int(db.execute(
        text("SELECT COUNT(*) FROM classrooms")
    ).scalar() or 0)
    if classroom_count > 0:
        return "existing"
    nonempty = {t: n for t, n in _business_table_counts(db).items() if n > 0}
    if not nonempty:
        reset(db)
        db.flush()
        return "seeded"
    detail = "、".join(f"{t}({n}行)" for t, n in sorted(nonempty.items())[:8])
    raise RuntimeError(
        f"{label}缺少班级信息但仍有历史业务数据（{detail}），"
        "已完整保留原数据并停止自动初始化演示数据；请先核查恢复班级信息后再启动，禁止自动重置覆盖"
    )


def reset(db: Session) -> dict:
    from sqlalchemy import func

    # 演示轮次：重置前先取当前轮次，重建后自增（区分重置前后的批次与编号复用）
    prev_classroom = db.query(Classroom).first()
    prev_epoch = prev_classroom.demo_epoch if prev_classroom is not None else 1
    # 病缺登记 id 与事件 event_id 跨轮次高水位：重建后显式抬升，旧页面按数字 ID 提交也找不到旧目标
    prev_fu_max = int(db.query(func.max(SicknessFollowup.id)).scalar() or 0)
    prev_ev_max = int(db.query(func.max(SicknessFollowup.event_id)).scalar() or 0)
    _wipe(db)
    data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    classroom = Classroom(**data["classroom"])
    classroom.demo_epoch = prev_epoch + 1
    db.add(classroom)
    db.flush()

    _load_calendar(db, data["calendar"])

    for cfg in data["month_configs"]:
        db.add(MonthConfig(**cfg))
    db.flush()

    children: dict[str, Child] = {}
    for c in data["children"]:
        props = {k: v for k, v in c.items() if k not in ("birth_date", "enroll_date")}
        child = Child(
            classroom_id=classroom.id,
            birth_date=cal.parse_date(c["birth_date"]) if c.get("birth_date") else None,
            enroll_date=cal.parse_date(c["enroll_date"]) if c.get("enroll_date") else None,
            **props,
        )
        db.add(child)
        children[c["code"]] = child
    db.flush()

    segments = []
    for s in data["segments"]:
        seg = LeaveSegment(
            code=s["code"], child_id=children[s["child"]].id,
            leave_type=s["type"], reason=s["reason"],
            start_date=cal.parse_date(s["start"]), end_date=cal.parse_date(s["end"]),
            scope=s["scope"], receiver_teacher=classroom.teacher_name,
        )
        # segment_uid 由模型默认生成（uuid4），每轮重置生成全新实例身份
        db.add(seg)
        segments.append(seg)
    db.flush()

    workdays = [cd.date for cd in db.query(CalendarDay).filter(CalendarDay.is_workday.is_(True)).order_by(CalendarDay.date)]
    confirmed_through = cal.parse_date(data["confirmed_through"])

    # 已确认日期：全体出勤，段内日期按段同步缺勤
    for d in workdays:
        if d > confirmed_through:
            continue
        for code, child in children.items():
            am = pm = "present"
            for s in data["segments"]:
                if s["child"] != code:
                    continue
                if s["scope"] == "full" and cal.parse_date(s["start"]) <= d <= cal.parse_date(s["end"]):
                    am = pm = s["type"]
                elif s["scope"] != "full" and cal.parse_date(s["start"]) == d:
                    if s["scope"] == "am":
                        am = s["type"]
                    else:
                        pm = s["type"]
            db.add(AttendanceRecord(child_id=child.id, date=d, am_status=am, pm_status=pm))
        db.add(DayConfirmation(date=d, confirmed_at=datetime.now(), confirmed_by=classroom.teacher_name))

    # 未确认日期：仅登记例外（其余幼儿保持待确认）
    for ue in data["unconfirmed_exceptions"]:
        db.add(AttendanceRecord(
            child_id=children[ue["child"]].id, date=cal.parse_date(ue["date"]),
            am_status=ue["am"], pm_status=ue["pm"],
        ))

    # 病缺追踪登记行
    for s in data["segments"]:
        if s["type"] != "sick":
            continue
        child_id = children[s["child"]].id
        if s["scope"] == "full":
            dates = [d for d in workdays if cal.parse_date(s["start"]) <= d <= cal.parse_date(s["end"])]
        else:
            dates = [cal.parse_date(s["start"])]
        sickness_service.ensure_followups(db, child_id, dates, s["code"], s["reason"])

    for a in data["afterschool"]:
        db.add(AfterschoolAssessment(
            child_id=children[a["child"]].id, month=a["month"], count=a["count"],
            assessed_by=classroom.teacher_name,
        ))
    db.flush()

    # 种子的病缺行重编为高于上一轮最大值的 id / event_id（保持同事件分组一致）；
    # 此后新增的跟进按 max+1 生成，永不复用重置前页面持有的旧数字编号。
    seed_fus = db.query(SicknessFollowup).order_by(SicknessFollowup.id).all()
    ev_map: dict[int, int] = {}
    next_id = prev_fu_max + 1
    next_ev = prev_ev_max + 1
    for fu in seed_fus:
        fu.id = next_id
        next_id += 1
        if fu.event_id not in ev_map:
            ev_map[fu.event_id] = next_ev
            next_ev += 1
        fu.event_id = ev_map[fu.event_id]
    if seed_fus:
        db.flush()
    return {"ok": True, "children": len(children), "segments": len(segments)}


def focus_date(db: Session) -> date:
    classroom = db.query(Classroom).first()
    if classroom is None or not classroom.demo_focus_date:
        return date(2026, 9, 25)
    return cal.parse_date(classroom.demo_focus_date)


def confirm_rest(db: Session, operator: str) -> dict:
    from app.classroom.services import attendance_service
    return attendance_service.confirm_rest(db, focus_date(db), operator)


def extend_ding(db: Session, operator: str) -> dict:
    """演示操作：丁白天事假续假一天（至演示聚焦日）。"""
    target = cal.fmt_date(focus_date(db))
    seg = next(
        (s for s in db.query(LeaveSegment).filter(LeaveSegment.active.is_(True)).all()
         if s.code == "LS-0003"), None,
    )
    if seg is None:
        raise BizError("未找到丁的请假段，请先恢复初始演示数据")
    updated = leave_service.extend_segment(db, seg.id, target, operator)
    return {"ok": True, "segment_code": updated.code, "end_date": cal.fmt_date(updated.end_date)}


def assess_ding_15(db: Session, operator: str) -> dict:
    """演示操作：丁的晚托核定改为 15 次。"""
    from app.classroom.services import finance_service
    child = db.query(Child).filter(Child.code == "K04").first()
    if child is None:
        raise BizError("未找到幼儿丁，请先恢复初始演示数据")
    month = focus_date(db).strftime("%Y-%m")
    return finance_service.assess_afterschool(db, child.id, month, 15, False, operator, "演示：晚托核定改为15次")


def load_crossmonth(db: Session, operator: str) -> dict:
    """跨月演示：2026-10-29、10-30 与 11-02 为同一段请假（10-31、11-01 休园）。"""
    data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    cm = data["crossmonth_segment"]
    child = db.query(Child).filter(Child.code == cm["child"]).first()
    if child is None:
        raise BizError("未找到演示幼儿，请先恢复初始演示数据")
    classroom = db.query(Classroom).first()
    seg = leave_service.upsert_leave(
        db, child, cal.parse_date(cm["start"]), cal.parse_date(cm["end"]), "full",
        cm["type"], cm["reason"],
        classroom.teacher_name if classroom else operator, operator,
    )
    return {"ok": True, "segment_code": seg.code,
            "start_date": cal.fmt_date(seg.start_date), "end_date": cal.fmt_date(seg.end_date)}
