"""三类退费计算规则（纯函数，可脱离数据库与界面单独测试）。

- 伙食费：每段连续整天请假只扣除首日，半天不计。
- 保教费：按本月实际整天不在园的工作日数分档，与伙食费天数互不混用。
- 晚托：100 元/月 × 老师核定的请假次数 ÷ 当月工作日数，每人每月最后四舍五入到分。
"""
from __future__ import annotations

from app.classroom.rules.money import div_round_half_up, generic_threshold, ratio_cents


def meal_refund_cents(days: int, rate_cents: int) -> int:
    """伙食费退费金额 = 核定退费天数 × 当月伙食费日单价。"""
    return days * rate_cents


def match_care_tier(days_count: int, tiers: list[dict], workdays: int) -> dict:
    """按整天缺勤工作日数匹配保教费退费档位。

    tiers 形如 [{"ratio": 0.5, "min_days": 10}, {"ratio": 0.8, "min_days": 15},
    {"ratio": 1.0, "min_days": None}]，min_days=None 表示全月。
    不足最低档 → 不退。同时比对财务表门槛与通用试算门槛，冲突时返回 conflict。
    """
    normalized = []
    full_month = False
    for t in sorted(tiers, key=lambda t: (t.get("min_days") is None, t.get("min_days") or 0)):
        m = t.get("min_days")
        if m is None:
            m = workdays  # 全月档位
            full_month = True
        normalized.append({"ratio": t["ratio"], "min_days": m})

    selected = None
    selected_full_month = False
    for t in normalized:
        if days_count >= t["min_days"]:
            selected = t
        else:
            break
    if selected is not None and full_month and selected["min_days"] == workdays:
        selected_full_month = True  # 命中的是全月档（须核实整月实际不在园）

    conflicts = []
    for t in normalized:
        generic = generic_threshold(t["ratio"], workdays)
        if generic != t["min_days"]:
            conflicts.append({
                "ratio": t["ratio"],
                "finance_min_days": t["min_days"],
                "generic_min_days": generic,
            })

    return {
        "ratio": selected["ratio"] if selected else 0,
        "matched": selected is not None,
        "min_days": selected["min_days"] if selected else None,
        "full_month": selected_full_month,
        "conflicts": conflicts,
        "conflict": bool(conflicts),
    }


def care_refund_cents(base_cents: int, ratio) -> int:
    """保教费退费 = 月基数 × 档位比例，四舍五入到分。"""
    return ratio_cents(base_cents, ratio)


def afterschool_refund_cents(fee_cents: int, count: int, workdays: int) -> int | None:
    """晚托退费：整月最后一步四舍五入到分；工作日为 0 → None（不可计算）。"""
    if workdays <= 0:
        return None
    return div_round_half_up(fee_cents * count, workdays)
