"""请假段与园历的日历规则（纯函数）。"""
from __future__ import annotations

import re
from datetime import date, timedelta

from app.classroom.services.errors import BizError

# 视为缺勤的考勤状态
ABSENT_STATUSES = {"sick", "personal", "other"}
PRESENT = "present"
PENDING = "pending"


def parse_date(s: str) -> date:
    return date.fromisoformat(s)


def safe_parse_date(value, field: str = "日期") -> date:
    """无效/缺失日期返回 400 而不是 500。"""
    if not value or not isinstance(value, str):
        raise BizError(f"{field}不能为空")
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise BizError(f"{field}格式不正确，应为 YYYY-MM-DD（收到：{value}）")


def safe_parse_month(value, field: str = "月份") -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value or ""):
        raise BizError(f"{field}格式不正确，应为 YYYY-MM（收到：{value or '空'}）")
    return value


def fmt_date(d: date) -> str:
    return d.isoformat()


def working_days_in_range(workdays: list[date], start: date, end: date) -> list[date]:
    """workdays 已排序；返回区间内的工作日。"""
    return [d for d in workdays if start <= d <= end]


def adjacent_workday(workdays: list[date], d: date, direction: int = 1) -> date | None:
    """d 的下一个/上一个工作日（不含 d 本身）。"""
    if direction > 0:
        later = [w for w in workdays if w > d]
        return later[0] if later else None
    earlier = [w for w in workdays if w < d]
    return earlier[-1] if earlier else None


def spans_connected(days_a: list[date], days_b: list[date], workdays: list[date]) -> bool:
    """两个工作日集合是否重叠或直接相邻（中间没有工作日）。"""
    if not days_a or not days_b:
        return False
    if set(days_a) & set(days_b):
        return True
    return (
        adjacent_workday(workdays, days_a[-1]) == days_b[0]
        or adjacent_workday(workdays, days_b[-1]) == days_a[0]
    )


def refundable_days(seg_days: list[date], month: tuple[int, int] | None = None) -> list[date]:
    """扣除整段首日后的可计退日期；month 为空则不按月过滤。

    - 每一段连续整天请假只扣除第一个整天；
    - 跨月整段只扣除一次首日，剩余日期归属相应月份；
    - 空段或只有首日 → 返回空。
    """
    if not seg_days:
        return []
    first = seg_days[0]
    return [
        d for d in seg_days
        if d != first and (month is None or (d.year, d.month) == month)
    ]


def natural_day_before(d: date) -> date:
    """整段请假首日的前一个自然日（收条/落款日期）。"""
    return d - timedelta(days=1)


def month_of(d: date) -> tuple[int, int]:
    return (d.year, d.month)
