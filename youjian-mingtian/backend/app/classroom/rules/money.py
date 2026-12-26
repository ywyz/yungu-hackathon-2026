"""金额：一律使用整数「分」精确计算，禁止浮点财务运算。"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def to_cents(yuan) -> int:
    return int((Decimal(str(yuan)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def cents_str(cents: int) -> str:
    q = (Decimal(cents) / Decimal(100)).quantize(Decimal("0.01"))
    return f"{q:.2f}"


def ratio_cents(base_cents: int, ratio) -> int:
    """base × ratio，四舍五入到分。"""
    return int((Decimal(base_cents) * Decimal(str(ratio))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def div_round_half_up(total: int, divisor: int) -> int | None:
    """total / divisor 四舍五入取整（分），除数为 0 时返回 None（不可计算）。"""
    if divisor == 0:
        return None
    return int((Decimal(total) / Decimal(divisor)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def generic_threshold(ratio, workdays: int) -> int:
    """通用试算门槛：ratio × 当月工作日数，四舍五入。"""
    return int((Decimal(str(ratio)) * workdays).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
