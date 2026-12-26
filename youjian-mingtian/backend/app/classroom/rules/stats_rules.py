"""考勤分类规则（纯函数）。"""
from __future__ import annotations

from app.classroom.rules.calendar_rules import ABSENT_STATUSES


def classify_child_day(am: str | None, pm: str | None, day_confirmed: bool) -> str:
    """按上午/下午状态归类为四类之一。

    - 无记录且当日已确认 → 视为全天出勤；
    - 无记录且当日未确认 → 待确认；
    - 半天缺勤 → 部分出勤；
    - 全天缺勤 → 全天缺勤。
    """
    if am is None and pm is None:
        return "full_present" if day_confirmed else "pending"
    statuses = [s for s in (am, pm) if s is not None]
    if any(s == "pending" for s in statuses):
        return "pending"
    absents = [s for s in statuses if s in ABSENT_STATUSES]
    if not absents:
        return "full_present"
    if len(absents) == len(statuses):
        return "full_absent"
    return "partial"


def has_sick(am: str | None, pm: str | None) -> bool:
    return "sick" in (am, pm)


def is_full_absent(am: str | None, pm: str | None) -> bool:
    return am in ABSENT_STATUSES and pm in ABSENT_STATUSES
