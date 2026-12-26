"""班级设置：月度配置（费率/工作日/分档）、晚托核定、园历。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.models import MonthConfig
from app.classroom.rules.calendar_rules import fmt_date
from app.classroom.services import refund_service
from app.classroom.services.errors import BizError


def _calendar_workdays(db: Session, month: str) -> int | None:
    y, m = (int(x) for x in month.split("-"))
    days = repo.basic.month_calendar_days(db, y, m)
    return sum(1 for cd in days if cd.is_workday) if days else None


def assess_afterschool(db: Session, child_id: int, month: str, count: int | None,
                       zero_confirmed: bool, operator: str, note: str = "") -> dict:
    child = repo.basic.get_child(db, child_id)
    if child is None:
        raise BizError("幼儿不存在")
    if not child.afterschool_enrolled or not child.afterschool_paid:
        raise BizError("该幼儿未参加晚托或未缴费，无需核定")
    cfg = repo.finance.month_config(db, month)
    if cfg is None:
        raise BizError(f"缺少 {month} 的月度配置")
    if cfg.workdays <= 0:
        raise BizError(f"{month} 配置工作日数为 0，晚托退费不能核定，请先核对月度配置")
    calendar_count = _calendar_workdays(db, month)
    if calendar_count is not None and calendar_count != cfg.workdays:
        raise BizError(
            f"{month} 园历 {calendar_count} 个工作日与配置 {cfg.workdays} 天不符，"
            "请先核对月度配置或园历（核准前不静默选用其一）"
        )
    if zero_confirmed and (count or 0) > 0:
        raise BizError("确认零次与正数次数冲突，请只保留其一")
    if count is None and not zero_confirmed:
        raise BizError("核定次数不能为空；确为 0 次请勾选「确认零次」，空值不得当作核零")
    if count is not None:
        if count < 0:
            raise BizError("核定次数不能为负数")
        if count > cfg.workdays:
            raise BizError(f"核定次数 {count} 超过当月工作日 {cfg.workdays} 天")

    before = refund_service.child_amounts(db, month)
    a = repo.finance.get_assessment(db, child_id, month)
    if a is None:
        from app.classroom.models import AfterschoolAssessment
        a = AfterschoolAssessment(child_id=child_id, month=month)
        db.add(a)
    a.count = 0 if zero_confirmed else (count or 0)
    a.zero_confirmed = zero_confirmed
    a.assessed_by = operator
    a.assessed_at = datetime.now()
    a.note = note
    db.flush()
    after = refund_service.child_amounts(db, month)
    refund_service.log_refund_diffs(db, month, before, after, "晚托核定更新", note or "老师修改晚托请假核定次数", operator)
    return {"ok": True, "child_id": child_id, "month": month,
            "count": a.count, "zero_confirmed": a.zero_confirmed}


def get_month_config(db: Session, month: str) -> dict:
    cfg = repo.finance.month_config(db, month)
    if cfg is None:
        raise BizError(f"缺少 {month} 的月度配置")
    return {
        "month": cfg.month, "meal_rate_cents": cfg.meal_rate_cents, "workdays": cfg.workdays,
        "care_base_cents": cfg.care_base_cents, "afterschool_fee_cents": cfg.afterschool_fee_cents,
        "care_tiers": cfg.care_tiers or [], "rule_version": cfg.rule_version,
    }


def _validate_care_tiers(tiers) -> None:
    """保教费分档结构校验：比例 (0,1]、天数 1-31 或 None（全月档，至多一个）。"""
    if not isinstance(tiers, list) or not tiers:
        raise BizError("保教费分档不能为空，至少需要一个档位")
    if len(tiers) > 6:
        raise BizError("保教费分档过多（至多 6 档）")
    seen_ratio: set[float] = set()
    full_month_count = 0
    for t in tiers:
        if not isinstance(t, dict) or "ratio" not in t or "min_days" not in t:
            raise BizError(f"保教费分档格式不正确，应含 ratio 与 min_days（收到：{t!r}）")
        ratio = t.get("ratio")
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)):
            raise BizError(f"分档比例必须为数字（收到：{ratio!r}）")
        if not (0 < float(ratio) <= 1):
            raise BizError(f"分档比例必须在 0 到 100% 之间（收到：{ratio}）")
        if float(ratio) in seen_ratio:
            raise BizError(f"分档比例重复：{ratio}")
        seen_ratio.add(float(ratio))
        min_days = t.get("min_days")
        if min_days is None:
            full_month_count += 1
            if full_month_count > 1:
                raise BizError("全月档（min_days 为空）只能有一个")
            continue
        if isinstance(min_days, bool) or not isinstance(min_days, int):
            raise BizError(f"分档最低天数必须为整数（收到：{min_days!r}）")
        if not (1 <= min_days <= 31):
            raise BizError(f"分档最低天数必须在 1 到 31 天之间（收到：{min_days}）")


def update_month_config(db: Session, month: str, payload: dict, operator: str) -> dict:
    # 校验先于任何改动：负费率、负工作日、非法类型与无效分档一律拒绝，原配置与流水不动
    if "care_tiers" in payload and payload["care_tiers"] is not None:
        _validate_care_tiers(payload["care_tiers"])
    cfg = repo.finance.month_config(db, month)
    if cfg is None:
        cfg = MonthConfig(month=month, care_tiers=[])
        db.add(cfg)
    before = refund_service.child_amounts(db, month) if repo.finance.month_config(db, month) else {}

    changed = []
    if "meal_rate_cents" in payload and payload["meal_rate_cents"] != cfg.meal_rate_cents:
        changed.append(f"伙食费日单价 {cfg.meal_rate_cents}→{payload['meal_rate_cents']}")
        cfg.meal_rate_cents = int(payload["meal_rate_cents"])
    if "care_base_cents" in payload and payload["care_base_cents"] != cfg.care_base_cents:
        changed.append(f"保教费月基数 {cfg.care_base_cents}→{payload['care_base_cents']}")
        cfg.care_base_cents = int(payload["care_base_cents"])
    if "afterschool_fee_cents" in payload and payload["afterschool_fee_cents"] != cfg.afterschool_fee_cents:
        changed.append(f"晚托月费 {cfg.afterschool_fee_cents}→{payload['afterschool_fee_cents']}")
        cfg.afterschool_fee_cents = int(payload["afterschool_fee_cents"])
    if "workdays" in payload and payload["workdays"] != cfg.workdays:
        changed.append(f"当月工作日 {cfg.workdays}→{payload['workdays']}")
        cfg.workdays = int(payload["workdays"])
    if "care_tiers" in payload and payload["care_tiers"] != (cfg.care_tiers or []):
        changed.append("保教费分档调整")
        cfg.care_tiers = payload["care_tiers"]
    if "rule_version" in payload and payload["rule_version"]:
        cfg.rule_version = str(payload["rule_version"])
    db.flush()

    # 改小工作日数后复查已存核定次数：超出的列出冲突（不覆盖教师核定值）
    assessment_conflicts = _assessment_conflicts(db, month)

    after = refund_service.child_amounts(db, month)
    refund_service.log_refund_diffs(db, month, before, after, "月度财务配置调整", "；".join(changed), operator)
    return {"ok": True, "month": month, "changed": changed,
            "assessment_conflicts": assessment_conflicts}


def _assessment_conflicts(db: Session, month: str) -> list[str]:
    cfg = repo.finance.month_config(db, month)
    if cfg is None or cfg.workdays <= 0:
        return []
    conflicts = []
    for a in repo.finance.assessments_for(db, month):
        if a.zero_confirmed or a.count is None:
            continue
        if a.count > cfg.workdays:
            child = repo.basic.get_child(db, a.child_id)
            code = child.code if child else str(a.child_id)
            conflicts.append(
                f"{code} 已核定 {a.count} 次超过当月工作日 {cfg.workdays} 天，请复核"
            )
    return conflicts


def _months_affected_by_calendar_day(db: Session, d) -> set[str]:
    """园历某日变动可能影响的所有月份：该日所在月 + 跨该日的请假段所属的全部月份。"""
    months = {fmt_date(d)[:7]}
    for s in repo.leaves.active_segments(db):
        if s.start_date <= d <= s.end_date:
            seg_days = [wd for wd in repo.basic.all_workdays(db)
                        if s.start_date <= wd <= s.end_date]
            months |= {fmt_date(wd)[:7] for wd in seg_days}
    return months


def update_calendar_day(db: Session, day_str: str, is_workday: bool, operator: str = "林老师") -> dict:
    from app.classroom.models import CalendarDay
    from app.classroom.rules.calendar_rules import safe_parse_date
    d = safe_parse_date(day_str, "园历日期")
    # 调整前先取所有受影响月份快照（跨月段不能只看修改日期所在月），再改园历，之后逐月比较记录依据和差额
    affected = _months_affected_by_calendar_day(db, d)
    before_by_month = {m: refund_service.child_amounts(db, m) for m in sorted(affected)}
    cd = db.scalar(__import__("sqlalchemy").select(CalendarDay).where(CalendarDay.date == d))
    if cd is None:
        cd = CalendarDay(date=d, is_workday=is_workday)
        db.add(cd)
    else:
        cd.is_workday = is_workday
    db.flush()

    detail = f"{fmt_date(d)} 改为{'工作日' if is_workday else '休园日'}"
    for m, before in before_by_month.items():
        after = refund_service.child_amounts(db, m)
        refund_service.log_refund_diffs(db, m, before, after, "园历调整", detail, operator)

    # 提示园历与配置工作日的冲突（如 18 与 19 天），核准前不静默选用其一
    conflicts = []
    for m in sorted(affected):
        cfg_m = repo.finance.month_config(db, m)
        calendar_count = _calendar_workdays(db, m)
        if cfg_m is not None and calendar_count is not None and calendar_count != cfg_m.workdays:
            conflicts.append({"month": m, "calendar": calendar_count, "config": cfg_m.workdays})
    cfg = repo.finance.month_config(db, fmt_date(d)[:7])
    calendar_count = _calendar_workdays(db, fmt_date(d)[:7])
    conflict = None
    if cfg is not None and calendar_count is not None and calendar_count != cfg.workdays:
        conflict = {"calendar": calendar_count, "config": cfg.workdays}
    return {"ok": True, "date": day_str, "is_workday": is_workday,
            "calendar_conflict": conflict,
            "affected_months": sorted(affected),
            "month_conflicts": conflicts}
