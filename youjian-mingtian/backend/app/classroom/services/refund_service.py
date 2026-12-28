"""三类退费计算与月度汇总（伙食费 / 保教费 / 晚托）。"""
from __future__ import annotations

from datetime import date
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classroom import repositories as repo
from app.classroom.models import AuditLog, RefundAdjustment
from app.classroom.rules import refund_rules
from app.classroom.rules.calendar_rules import (
    fmt_date,
    refundable_days,
    working_days_in_range,
)
from app.classroom.rules.stats_rules import is_full_absent
from app.classroom.services.errors import BizError


def _label(value: str, mapping: dict, default: str = "") -> str:
    return mapping.get(value, default)


def _month_tuple(month: str) -> tuple[int, int]:
    y, m = month.split("-")
    return int(y), int(m)


def assessment_status_count(a) -> tuple[str, int | None]:
    """统一晚托核定有效状态：旧版遗留 count=0 且 zero_confirmed=False 视为未核定（不改原行）。"""
    if a is None:
        return "paid_unassessed", None
    if a.zero_confirmed:
        return "zero_confirmed", 0
    if a.count is not None and int(a.count) > 0:
        return "assessed", int(a.count)
    return "paid_unassessed", None


def has_effective_assessment(a) -> bool:
    status, _ = assessment_status_count(a)
    return status in ("assessed", "zero_confirmed")


_UNSET = object()


def afterschool_month_eligible(db: Session, child, month: str,
                               enroll_date=_UNSET, exit_date=_UNSET, status=_UNSET) -> bool:
    """幼儿在结算月份是否存在非空有效班籍交集（按生效日期，不做月中折算、不用核定反证资格）：

    - 未入园月份整月排除；本月 1 日或之前已离园/转班生效整月排除；
    - 入园与离园同日导致有效区间 [max(月初,入园), min(次月初,离园)) 为空 → 无交集，不属于；
    - 月中入园或月中离园：当月存在非空班籍区间即属当月（不制定折算规则）；
    - 已离园/转班但缺生效日期：只有当月已有真实考勤记录可作为归属依据时才视为有依据。
    """
    y, m = _month_tuple(month)
    start = date(y, m, 1)
    end = date(y + (m == 12), (m % 12) + 1, 1)
    enroll = child.enroll_date if enroll_date is _UNSET else enroll_date
    ex = child.exit_date if exit_date is _UNSET else exit_date
    st = child.status if status is _UNSET else status
    if enroll and enroll >= end:
        return False
    if st != "active":
        if ex:
            left_bound = max(start, enroll) if enroll else start
            right_bound = min(end, ex)
            return left_bound < right_bound
        # 缺生效日期：必须有当月既有考勤事实作为归属依据（晚托核定行不计入此依据）
        return any(repo.basic.record_for(db, child.id, d) is not None
                   for d in repo.basic.month_workdays(db, y, m))
    return True


def afterschool_participants(db: Session, month: str) -> list:
    """当月晚托退费清单参与名单：已报名且已缴费、当月有效班籍，且当月或班籍历史可归属的幼儿。"""
    y, m = _month_tuple(month)
    children_all = repo.basic.list_children(db, active_only=False)
    month_data_ids = {r.child_id for r in repo.basic.records_for_month(db, y, m)} | {
        a.child_id for a in repo.finance.assessments_for(db, month)
    }
    return [
        c for c in children_all
        if (c.status == "active" or c.id in month_data_ids or c.exit_date is not None)
        and c.afterschool_enrolled and c.afterschool_paid
        and afterschool_month_eligible(db, c, month)
    ]


def compute(db: Session, month: str) -> dict[str, Any]:
    y, m = _month_tuple(month)
    cfg = repo.finance.month_config(db, month)
    if cfg is None:
        raise BizError(f"缺少 {month} 的月度配置，请先在班级设置中添加")

    classroom = repo.basic.get_classroom(db)
    # 全量名册：历史假段按发生日解析归属，离园/转班幼儿的历史记录不丢失
    children_all = repo.basic.list_children(db, active_only=False)
    child_by_id = {c.id: c for c in children_all}
    workdays = repo.basic.month_workdays(db, y, m)
    # 段工作日需用全局工作日计算，避免跨月段丢失真实首日
    global_workdays = repo.basic.all_workdays(db)
    confirmed_dates = {dc.date for dc in repo.basic.confirmations_for_month(db, y, m)}
    records = repo.basic.records_for_month(db, y, m)
    rec_map = {(r.child_id, r.date): r for r in records}
    assessments = {a.child_id: a for a in repo.finance.assessments_for(db, month)}
    adjustments = repo.finance.adjustments_for(db, month)
    segments = repo.leaves.active_segments(db)

    # 本表参与行：在园幼儿，或当月有考勤/核定记录的离园幼儿（完整保留历史）
    month_data_child_ids = {r.child_id for r in records} | set(assessments)
    children = [c for c in children_all
                if c.status == "active" or c.id in month_data_child_ids]

    # 考勤未确认 → 白天考勤相关费用（伙食费/保教费）等待确认
    unconfirmed_workdays = [d for d in workdays if d not in confirmed_dates]

    # 园历与配置工作日不符 → 待核，不静默选用其一
    calendar_count = len(workdays)
    calendar_mismatch = calendar_count != cfg.workdays
    calendar_conflict = ({"calendar": calendar_count, "config": cfg.workdays}
                         if calendar_mismatch else None)

    # ── 伙食费：每段连续整天请假只扣除首日，半天不计；按幼儿汇总，段可展开 ──
    # 发生日不在有效班籍内（入园前/离园转班生效日后）的日期不计退
    seg_rows = []
    for s in sorted(segments, key=lambda s: (child_by_id[s.child_id].code, s.start_date, s.id)):
        if s.scope != "full":
            continue
        seg_child = child_by_id[s.child_id]
        seg_days = working_days_in_range(global_workdays, s.start_date, s.end_date)
        valid_seg_days = [d for d in seg_days if repo.basic.child_valid_on(db, seg_child, d)]
        r_days = refundable_days(valid_seg_days, (y, m))
        if not r_days:
            continue
        child = seg_child
        seg_rows.append({
            "child_id": s.child_id,
            "child_code": child.code,
            "child_name": child.name,
            "segment_code": s.code,
            "leave_type": s.leave_type,
            "reason": s.reason,
            "dates": [fmt_date(d) for d in r_days],
            "days": len(r_days),
            "rate_cents": cfg.meal_rate_cents,
            "amount_cents": refund_rules.meal_refund_cents(len(r_days), cfg.meal_rate_cents),
        })
    meal_by_child: dict[int, dict] = {}
    for r in seg_rows:
        agg = meal_by_child.setdefault(r["child_id"], {
            "child_id": r["child_id"], "child_code": r["child_code"], "child_name": r["child_name"],
            "payment_label": _label(child_by_id[r["child_id"]].payment_status,
                                     {"paid": "已缴费", "pending": "待核", "none": "未登记"}),
            "days": 0, "amount_cents": 0, "rate_cents": r["rate_cents"],
            "segments": [], "dates": [],
        })
        agg["days"] += r["days"]
        agg["amount_cents"] += r["amount_cents"]
        agg["segments"].append({
            "segment_code": r["segment_code"], "leave_type": r["leave_type"],
            "reason": r["reason"], "dates": r["dates"],
            "days": r["days"], "amount_cents": r["amount_cents"],
        })
        agg["dates"] += r["dates"]
    meal_rows = sorted(meal_by_child.values(), key=lambda r: r["child_code"])
    meal_total_days = sum(r["days"] for r in meal_rows)
    meal_total = sum(r["amount_cents"] for r in meal_rows)

    # ── 保教费：按本月实际整天不在园的工作日数分档 ──
    tier_info = refund_rules.match_care_tier(0, cfg.care_tiers or [], cfg.workdays)
    # 工作日为 0：不能做除法/分档，明确不可计算
    care_cannot_compute = cfg.workdays <= 0
    care_rows = []
    for c in children:
        absent_dates = [
            d for d in workdays
            if repo.basic.child_valid_on(db, c, d)
            and (r := rec_map.get((c.id, d))) is not None
            and is_full_absent(r.am_status, r.pm_status)
        ]
        days_count = len(absent_dates)
        matched = refund_rules.match_care_tier(days_count, cfg.care_tiers or [], cfg.workdays)
        # 全月 100% 档须核实整月实际不在园：缺勤天数不足园历工作日数时该档待核
        full_month_pending = bool(
            matched["matched"] and matched["full_month"] and days_count < calendar_count
        )
        # 金额语义：不可计算或全月待核 → None（未知）；不足最低档 → 确定的 0 元
        if care_cannot_compute or full_month_pending:
            amount = None
        elif matched["matched"]:
            amount = refund_rules.care_refund_cents(cfg.care_base_cents, matched["ratio"])
        else:
            amount = 0
        care_rows.append({
            "child_id": c.id,
            "child_code": c.code,
            "child_name": c.name,
            "absent_dates": [fmt_date(d) for d in absent_dates],
            "days": days_count,
            "ratio": matched["ratio"],
            "matched": matched["matched"],
            "min_days": matched["min_days"],
            "full_month": matched["full_month"],
            "full_month_pending": full_month_pending,
            "amount_cents": amount,
            "trace": {
                "原始考勤": [fmt_date(d) for d in absent_dates],
                "执行基数": cfg.care_base_cents,
                "规则版本": cfg.rule_version,
            },
        })
    care_total = sum(r["amount_cents"] for r in care_rows if r["amount_cents"] is not None)
    care_full_month_pending = any(r["full_month_pending"] for r in care_rows)

    # ── 晚托：100 元 × 核定次数 ÷ 当月工作日数，每人四舍五入到分后汇总 ──
    # 09 清单仅列符合条件者（已报名且已缴费），核验使用各自的中行核验状态
    account_labels = {"verified": "已核验", "pending": "待核", "unverified": "未核验"}
    afterschool_rows = []
    for c in afterschool_participants(db, month):
        a = assessments.get(c.id)
        status, count = assessment_status_count(a)
        amount = (
            refund_rules.afterschool_refund_cents(cfg.afterschool_fee_cents, count, cfg.workdays)
            if count is not None else None
        )
        over_workdays = bool(count is not None and count > cfg.workdays)
        if over_workdays:
            # 已存核定次数超过当月工作日：保留原次数待复核，金额未知，不封顶凑数
            amount = None
        afterschool_rows.append({
            "child_id": c.id,
            "child_code": c.code,
            "child_name": c.name,
            "enrolled": c.afterschool_enrolled,
            "paid": c.afterschool_paid,
            "status": status,
            "count": count,
            "amount_cents": amount,
            "workdays": cfg.workdays,
            "over_workdays": over_workdays,
            "account_status": c.refund_account_verified,
            "account_label": _label(c.refund_account_verified, account_labels, "未核验"),
            "trace": {
                "月费用": cfg.afterschool_fee_cents,
                "当月工作日": cfg.workdays,
                "规则版本": cfg.rule_version,
            },
        })
    afterschool_total = sum(r["amount_cents"] for r in afterschool_rows if r["amount_cents"] is not None)
    # 账表一致性兜底：存在有效核定但当前结算月份已无有效班籍交集（如直接落库的历史异常）→ 禁止定案、保留历史不删不改
    stranded_roster_assessment = any(
        has_effective_assessment(a)
        and child_by_id.get(cid) is not None
        and not afterschool_month_eligible(db, child_by_id[cid], month)
        for cid, a in assessments.items()
    )
    # 已有有效核定因报名/缴费开关退出当前 09 清单（暂不计入）：核定尚未核清，必须待核且禁止定案
    flag_exited_assessment = any(
        has_effective_assessment(a)
        and child_by_id.get(cid) is not None
        and (not child_by_id[cid].afterschool_enrolled or not child_by_id[cid].afterschool_paid)
        for cid, a in assessments.items()
    )
    # 金额未知：未核定（含已缴费未核定）或超次 → 合计待核
    amount_unknown = any(r["amount_cents"] is None for r in afterschool_rows)
    # 收款资料待核：金额保留，但阻止完整出表
    account_pending = any(r["account_status"] != "verified" for r in afterschool_rows)
    # 已存核定次数超过当月工作日 → 复查冲突（改小工作日数后仍可见）
    assessment_conflicts = [
        {"child_code": r["child_code"], "child_name": r["child_name"], "count": r["count"], "workdays": cfg.workdays}
        for r in afterschool_rows
        if r["count"] is not None and r["status"] == "assessed" and r["count"] > cfg.workdays
    ]

    child_summary: dict[int, dict[str, int | None]] = {}
    for c in children_all:
        child_summary[c.id] = {
            "meal": 0, "care": 0, "afterschool": None,
        }
    for r in meal_rows:
        child_summary[r["child_id"]]["meal"] += r["amount_cents"]
    for r in care_rows:
        child_summary[r["child_id"]]["care"] = r["amount_cents"]
    for r in afterschool_rows:
        child_summary[r["child_id"]]["afterschool"] = r["amount_cents"]

    adjustment_rows = []
    for adj in adjustments:
        child = child_by_id.get(adj.child_id) if adj.child_id else None
        adjustment_rows.append({
            "id": adj.id,
            "category": adj.category,
            "child_code": child.code if child else "",
            "child_name": child.name if child else "全班",
            "month": adj.month,
            "before_cents": adj.before_cents,
            "after_cents": adj.after_cents,
            "diff_cents": adj.after_cents - adj.before_cents,
            "reason": adj.reason,
            "detail": adj.detail,
            "operator": adj.operator,
            "rule_basis": adj.rule_basis or "",
            "created_at": adj.created_at.isoformat(sep=" ", timespec="seconds") if adj.created_at else "",
        })

    return {
        "month": month,
        "class_name": classroom.name if classroom else "",
        "teacher_name": classroom.teacher_name if classroom else "",
        "config": {
            "meal_rate_cents": cfg.meal_rate_cents,
            "workdays": cfg.workdays,
            "care_base_cents": cfg.care_base_cents,
            "afterschool_fee_cents": cfg.afterschool_fee_cents,
            "care_tiers": cfg.care_tiers or [],
            "rule_version": cfg.rule_version,
            "calendar_workdays": len(workdays),
        },
        "attendance_pending": bool(unconfirmed_workdays),
        "pending_dates": [fmt_date(d) for d in unconfirmed_workdays],
        "tier_conflict": tier_info["conflict"],
        "tier_conflicts": tier_info["conflicts"],
        # 分档冲突、园历与配置不符、保教费不可计算或全月待核试算均不得输出为完整定案
        "hold": bool(tier_info["conflict"] or calendar_mismatch
                     or care_cannot_compute or care_full_month_pending),
        "calendar_mismatch": calendar_mismatch,
        "calendar_conflict": calendar_conflict,
        "meal": {"rows": meal_rows, "total_days": meal_total_days, "total_cents": meal_total},
        "care": {
            "rows": care_rows,
            "total_cents": care_total,
            "cannot_compute": care_cannot_compute,
            "full_month_pending": care_full_month_pending,
            "calendar_mismatch": calendar_mismatch,
            "calendar_conflict": calendar_conflict,
        },
        "afterschool": {
            "rows": afterschool_rows,
            "total_cents": afterschool_total,
            "cannot_compute": cfg.workdays <= 0,
            "calendar_mismatch": calendar_mismatch,
            "calendar_conflict": calendar_conflict,
            # 工作日为 0、园历与配置不符、核定次数超次或次数未核（金额未知）→ 不出确定总额
            "total_pending": bool(
                cfg.workdays <= 0 or calendar_mismatch or amount_unknown or assessment_conflicts
                or stranded_roster_assessment or flag_exited_assessment
            ),
            "amount_unknown": amount_unknown,
            "account_pending": account_pending,
            "finalizable": not (account_pending or cfg.workdays <= 0 or calendar_mismatch
                                 or amount_unknown or assessment_conflicts or stranded_roster_assessment
                                 or flag_exited_assessment),
            "assessment_conflicts": assessment_conflicts,
        },
        "adjustments": adjustment_rows,
        "child_summary": child_summary,
    }


def child_amounts(db: Session, month: str) -> dict[int, dict[str, int | None]]:
    data = compute(db, month)
    return data["child_summary"]


RULE_BASIS = {
    "meal": "伙食费 = 核定天数 × 当月日单价",
    "care": "保教费 = 整天缺勤分档比例 × 月基数",
    "afterschool": "晚托 = 月费 × 核定次数 ÷ 当月工作日",
}


_BASELINE_ENTITY = "refund_baseline"
_CATEGORIES = ("meal", "care", "afterschool")


def _load_baseline_snapshot(db: Session, month: str) -> dict[int, dict[str, int]]:
    """从既有 audit_logs 表读取最近一份「最近明确有效金额」快照（无需新增列或迁移）。"""
    row = db.scalar(
        select(AuditLog)
        .where(AuditLog.entity == _BASELINE_ENTITY, AuditLog.entity_id == month)
        .order_by(AuditLog.id.desc())
        .limit(1)
    )
    if row is None:
        return {}
    try:
        raw = json.loads(row.after_json or "{}")
    except (TypeError, ValueError):
        return {}
    snapshot: dict[int, dict[str, int]] = {}
    if isinstance(raw, dict):
        for key, vals in raw.items():
            try:
                cid = int(key)
            except (TypeError, ValueError):
                continue
            if isinstance(vals, dict):
                snapshot[cid] = {
                    c: int(v) for c, v in vals.items()
                    if c in _CATEGORIES and isinstance(v, int) and not isinstance(v, bool)
                }
    return snapshot


def log_refund_diffs(db: Session, month: str, before: dict, after: dict,
                     reason: str, detail: str = "", operator: str = "",
                     initial_zero_keys: set[tuple[int, str]] | None = None) -> None:
    """记录退费更正流水：调整前后金额、差额、原因、操作者与规则依据（已办理退费不被覆盖）。

    None 表示未核定/暂不可算（金额未知），不是 0 元：
    - 本次调整前即可算（before 非空）时，直接以 before 为比较基数；
    - 此前已处待核（before 为 None）时，优先取最近有效金额基准快照或历史流水最后的 after_cents；
    - 仅明确属于首次有效核定（initial_zero_keys）且无任何历史基准时才以 0 为初始基数；
    - 旧库从待核恢复且确无历史基准时，不臆造 0 元差额，保存恢复后的有效金额作为后续比较基准；
    - 明确的 0 元也是有效金额，进入待核再恢复为 0 不产生虚假差额。
    比较基准快照与更正流水同事务写入 audit_logs / refund_adjustments。
    """
    cfg = repo.finance.month_config(db, month)
    rule_version = f"（规则版本 {cfg.rule_version}）" if cfg else ""
    stored_snapshot = _load_baseline_snapshot(db, month)
    known: dict[int, dict[str, int]] = {cid: dict(v) for cid, v in stored_snapshot.items()}
    legacy_after: dict[tuple[int, str], int | None] = {}

    def _last_logged_after(child_id: int, cat: str) -> int | None:
        key = (child_id, cat)
        if key not in legacy_after:
            legacy_after[key] = db.scalar(
                select(RefundAdjustment.after_cents)
                .where(RefundAdjustment.month == month,
                       RefundAdjustment.child_id == child_id,
                       RefundAdjustment.category == cat)
                .order_by(RefundAdjustment.id.desc())
                .limit(1)
            )
        return legacy_after[key]

    for child_id, after_vals in after.items():
        before_vals = before.get(child_id, {})
        known_child = known.setdefault(child_id, {})
        for cat in _CATEGORIES:
            a = after_vals.get(cat)
            b_now = before_vals.get(cat)
            if a is None:
                # 进入或维持待核：保留此前有效金额（若有），不写 0 差额流水
                if b_now is not None:
                    known_child[cat] = int(b_now)
                continue
            a_int = int(a)
            if b_now is not None:
                b = int(b_now)
            elif cat in known_child:
                b = known_child[cat]
            else:
                last_logged = _last_logged_after(child_id, cat)
                if last_logged is not None:
                    b = int(last_logged)
                elif (child_id, cat) in (initial_zero_keys or set()):
                    b = 0
                else:
                    # 缺少可信历史基准的旧库待核恢复：不假造 0→a 差额，以恢复值建立后续基准
                    known_child[cat] = a_int
                    continue
            if a_int != b:
                db.add(RefundAdjustment(
                    category=cat, child_id=child_id, month=month,
                    before_cents=int(b), after_cents=a_int,
                    reason=reason, detail=detail, operator=operator,
                    rule_basis=f"{RULE_BASIS.get(cat, cat)}{rule_version}",
                ))
            known_child[cat] = a_int

    cleaned = {str(cid): vals for cid, vals in known.items() if vals}
    normalized_stored = {str(cid): vals for cid, vals in stored_snapshot.items() if vals}
    if cleaned and cleaned != normalized_stored:
        db.add(AuditLog(
            entity=_BASELINE_ENTITY, entity_id=month,
            action="退费最近有效金额基准", before_json="",
            after_json=json.dumps(cleaned, ensure_ascii=False, sort_keys=True),
            operator=operator or "系统",
        ))
    db.flush()


def months_with_data(db: Session) -> list[str]:
    return [c.month for c in repo.finance.month_configs(db)]
