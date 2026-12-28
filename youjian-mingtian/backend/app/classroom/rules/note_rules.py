"""请假条内容构建（纯函数）。A4 竖版每页三张。"""
from __future__ import annotations

from datetime import date

from app.classroom.rules.calendar_rules import fmt_date, natural_day_before

# 请假条版面原因长度上限（与前端 print.ts 的 REASON_MAX 一致）：超长须拦截，不静默截字
REASON_MAX = 50


def _cn(d: date) -> str:
    """教师习惯的日期表达：9月25日。"""
    return f"{d.month}月{d.day}日"


def build_note_payload(classroom_name: str, child_code: str, child_name: str,
                       segment_code: str, receiver_teacher: str, reason: str,
                       start_date, end_date, scope: str, seg_days_count: int,
                       content_version: int = 1) -> dict:
    """生成一张请假条的填充内容。

    - 天数显示完整请假天数，不扣除首日；半天请假显示 0.5 天并标明上午或下午；
    - 单独一天只写一个日期，不重复两次；
    - 落款日期 = 整段请假首日的前一个自然日；
    - 请假人签字处留空（由前端排版呈现）。
    """
    if scope == "full":
        days_text = str(seg_days_count)
        if start_date == end_date:
            range_text = _cn(start_date)
        else:
            range_text = f"{_cn(start_date)}至{_cn(end_date)}"
        scope_text = ""
    else:
        half = "上午" if scope == "am" else "下午"
        days_text = "0.5" if seg_days_count > 0 else "0"
        range_text = f"{_cn(start_date)}（{half}）"
        scope_text = half

    return {
        "segment_code": segment_code,
        "teacher": receiver_teacher,
        "class_name": classroom_name,
        "child_code": child_code,
        "child_name": child_name,
        "reason": reason,
        "days_text": days_text,
        "range_text": range_text,
        "scope_text": scope_text,
        "days_count": seg_days_count,
        "sign_date": fmt_date(natural_day_before(start_date)),
        "content_version": content_version,
    }


def paginate_notes(notes: list[dict], per_page: int = 3) -> list[list[dict]]:
    """按幼儿名册顺序及请假开始日期排列后分页，最后一页不足三张时留白。"""
    return [notes[i:i + per_page] for i in range(0, len(notes), per_page)]
