"""退费与日历规则的纯函数测试（脱离数据库与界面）。"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.classroom.rules import calendar_rules as cal
from app.classroom.rules import refund_rules
from app.classroom.rules.money import div_round_half_up, ratio_cents
from app.classroom.rules.note_rules import build_note_payload, paginate_notes
from app.classroom.rules.refund_rules import afterschool_refund_cents, care_refund_cents, match_care_tier, meal_refund_cents


def test_meal_refund_deduction():
    assert meal_refund_cents(0, 1000) == 0
    assert meal_refund_cents(1, 1000) == 1000
    # 连续 2 天退 1 天、3 天退 2 天、5 天退 4 天
    for days, refund in ((1, 0), (2, 1), (3, 2), (5, 4)):
        seg = [date(2026, 9, 1 + i) for i in range(days)]
        assert len(cal.refundable_days(seg)) == refund
    # 一个月内先 2 天再 3 天：各扣首日，合计 3 天
    seg_a = [date(2026, 9, 1), date(2026, 9, 2)]
    seg_b = [date(2026, 9, 14), date(2026, 9, 15), date(2026, 9, 16)]
    total = len(cal.refundable_days(seg_a)) + len(cal.refundable_days(seg_b))
    assert total == 3


def test_cross_month_refund_attribution():
    workdays = [date(2026, 10, 29), date(2026, 10, 30), date(2026, 11, 2)]
    oct_days = cal.refundable_days(workdays, (2026, 10))
    nov_days = cal.refundable_days(workdays, (2026, 11))
    assert oct_days == [date(2026, 10, 30)]
    assert nov_days == [date(2026, 11, 2)]


def test_care_tier_matching():
    tiers = [{"ratio": 0.5, "min_days": 10}, {"ratio": 0.8, "min_days": 15}, {"ratio": 1.0, "min_days": None}]
    workdays = 19
    assert match_care_tier(9, tiers, workdays)["ratio"] == 0
    assert match_care_tier(10, tiers, workdays)["ratio"] == 0.5
    assert match_care_tier(14, tiers, workdays)["ratio"] == 0.5
    assert match_care_tier(15, tiers, workdays)["ratio"] == 0.8
    assert match_care_tier(18, tiers, workdays)["ratio"] == 0.8
    assert match_care_tier(19, tiers, workdays)["ratio"] == 1.0
    # 演示月配置与通用试算一致，不冲突
    assert match_care_tier(14, tiers, workdays)["conflict"] is False
    # 23 个工作日的月份：财务表 80% 门槛 19 天，通用试算 round(0.8×23)=18 → 冲突
    tiers_23 = [{"ratio": 0.8, "min_days": 19}, {"ratio": 1.0, "min_days": None}]
    matched = match_care_tier(19, tiers_23, 23)
    assert matched["conflict"] is True
    assert {"ratio": 0.8, "finance_min_days": 19, "generic_min_days": 18} in matched["conflicts"]
    assert care_refund_cents(57200, 0.5) == 28600
    assert care_refund_cents(57200, 0.8) == 45760


def test_afterschool_rounding():
    # 每人每月最后一步四舍五入到分
    assert afterschool_refund_cents(10000, 6, 19) == 3158    # 31.58
    assert afterschool_refund_cents(10000, 14, 19) == 7368   # 73.68
    assert afterschool_refund_cents(10000, 15, 19) == 7895  # 78.95
    # 工作日为零不能计算
    assert afterschool_refund_cents(10000, 5, 0) is None
    assert div_round_half_up(1, 0) is None
    assert ratio_cents(57200, 1.0) == 57200


def test_note_payload():
    payload = build_note_payload(
        "演示一班", "K04", "幼儿丁", "LS-0003", "林老师", "回乡探亲",
        date(2026, 9, 7), date(2026, 9, 24), "full", 14, 1,
    )
    assert payload["days_text"] == "14"
    assert payload["sign_date"] == "2026-09-06"
    half = build_note_payload(
        "演示一班", "K02", "幼儿乙", "LS-0004", "林老师", "身体不适",
        date(2026, 9, 25), date(2026, 9, 25), "pm", 1, 1,
    )
    assert half["days_text"] == "0.5"
    assert half["scope_text"] == "下午"


def test_note_pagination():
    notes = [{"i": i} for i in range(5)]
    pages = paginate_notes(notes)
    assert [len(p) for p in pages] == [3, 2]


def test_classify_child_day():
    from app.classroom.rules.stats_rules import classify_child_day
    assert classify_child_day("present", "present", True) == "full_present"
    assert classify_child_day("present", "sick", True) == "partial"
    assert classify_child_day("personal", "personal", True) == "full_absent"
    assert classify_child_day(None, None, False) == "pending"
    assert classify_child_day(None, None, True) == "full_present"
