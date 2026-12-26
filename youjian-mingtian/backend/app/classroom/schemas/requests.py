"""API 请求模型（Pydantic）。"""
from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Literal


class ExceptionIn(BaseModel):
    child_id: int
    date: str
    scope: Literal["full", "am", "pm"] = "full"
    leave_type: Literal["sick", "personal", "other"]
    reason: str = ""
    receiver: str = ""


class ConfirmIn(BaseModel):
    date: str
    operator: str = ""


class SegmentIn(BaseModel):
    child_id: int
    start: str
    end: str = ""
    scope: Literal["full", "am", "pm"] = "full"
    leave_type: Literal["sick", "personal", "other"] = "personal"
    reason: str = ""
    receiver: str = ""


class ExtendIn(BaseModel):
    end_date: str
    operator: str = ""


class CorrectIn(BaseModel):
    # change_type 改假别 / early_return 提前返园 / restore_days 恢复出勤 / revoke 撤销
    action: Literal["change_type", "early_return", "restore_days", "revoke"]
    leave_type: Literal["sick", "personal", "other"] | None = None
    date: str = ""
    dates: list[str] = []
    reason: str = ""
    operator: str = ""


class PrintConfirmIn(BaseModel):
    pages: int = Field(default=1, ge=1)
    result: Literal["success", "failed"] = "success"
    # 必须携带发起预览时的纸面内容版本：缺少或过期一律拒绝（不按最新内容补造历史）
    content_version: int | None = None
    operator: str = ""
    note: str = ""


class PrintBatchIn(BaseModel):
    month: str
    segment_ids: list[int]
    operator: str = ""


class BatchConfirmIn(BaseModel):
    results: list[dict]
    # 建批时返回的确认令牌：令牌不匹配（或缺失）的旧请求一律拒绝
    confirm_token: str = ""
    operator: str = ""


class ContactIn(BaseModel):
    outcome: Literal["connected", "not_connected"]
    teacher: str = ""
    parent_name: str = ""
    medical_status: Literal["", "yes", "no"] = ""
    condition: str = ""
    next_reminder: str = ""
    note: str = ""
    # 客户端一次提交的唯一标识（防连点重复）
    submission_id: str = ""


class AssessIn(BaseModel):
    child_id: int
    month: str
    count: int | None = None
    zero_confirmed: bool = False
    operator: str = ""
    note: str = ""


class MonthConfigIn(BaseModel):
    # 各项金额与工作日为非负整数（分）；合法的 0 表示零工作日（不可计算，不是非法）
    meal_rate_cents: int | None = Field(default=None, ge=0)
    workdays: int | None = Field(default=None, ge=0)
    care_base_cents: int | None = Field(default=None, ge=0)
    afterschool_fee_cents: int | None = Field(default=None, ge=0)
    care_tiers: list[dict] | None = None
    rule_version: str | None = None
    operator: str = ""


class CalendarDayIn(BaseModel):
    date: str
    is_workday: bool


class ChildIn(BaseModel):
    code: str = ""
    name: str
    gender: str = ""
    birth_date: str = ""
    enroll_date: str = ""
    # 离园/转班生效日期（status 为 left/transferred 时用于发生日班籍判定）
    exit_date: str = ""
    status: str = "active"
    guardian_name: str = ""
    guardian_phone_alias: str = ""
    payer_name: str = ""
    cardholder_alias: str = ""
    payment_status: str = "none"
    afterschool_enrolled: bool = False
    afterschool_paid: bool = False
    insurance_status: str = "unregistered"
    refund_account_verified: str = "unverified"
    note: str = ""


class ClassroomIn(BaseModel):
    name: str
    teacher_name: str
    semester: str = ""
    school_year: str = ""
    demo_focus_date: str = ""
