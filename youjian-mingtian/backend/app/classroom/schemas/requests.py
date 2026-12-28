"""API 请求模型（Pydantic）。"""
from __future__ import annotations

from pydantic import BaseModel, Field, StrictBool, StrictInt, field_validator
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
    # 必须携带发起预览时的纸面版本、段实例 UID 与演示轮次：缺少/过期一律 400（由服务层统一拒绝）
    content_version: int | None = None
    segment_uid: str | None = None
    demo_epoch: int | None = None
    operator: str = ""
    note: str = ""


class PrintBatchIn(BaseModel):
    month: str
    segment_ids: list[int]
    operator: str = ""


class BatchConfirmIn(BaseModel):
    # 页码类型与批次内合法性由服务层统一严格校验（type(page) is int），非法或混合非法整单 400 零写入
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
    # 可选目标身份绑定（前端弹窗快照携带；提供时必须与当前库中目标一致）
    child_id: int | None = None
    date: str = ""
    event_id: int | None = None
    demo_epoch: int | None = None


class EventReturnIn(BaseModel):
    # 可选业务目标身份：旧页面未携带时由不可复用 ID 保护，携带时必须一致
    child_id: int | None = None
    demo_epoch: int | None = None
    # 老师实际点击的原登记行身份与日期：携带时必须仍是当前有效病缺事实行
    followup_id: int | None = None
    date: str = ""


class AssessIn(BaseModel):
    # StrictInt/StrictBool：拒绝布尔、数字字符串、整值浮点等自动强转
    child_id: StrictInt = Field(ge=1)
    month: str
    # 负数由服务层按业务规则返回 400（保留既有错误文案），类型/布尔/浮点在此拒绝为 422
    count: StrictInt | None = None
    zero_confirmed: StrictBool = False
    operator: str = ""
    note: str = ""


class MonthConfigIn(BaseModel):
    # 各项金额与工作日为非负整数（分）；合法的 0 表示零工作日（不可计算，不是非法）
    meal_rate_cents: StrictInt | None = Field(default=None, ge=0)
    workdays: StrictInt | None = Field(default=None, ge=0)
    care_base_cents: StrictInt | None = Field(default=None, ge=0)
    afterschool_fee_cents: StrictInt | None = Field(default=None, ge=0)
    care_tiers: list[dict] | None = None
    rule_version: str | None = None
    operator: str = ""

    @field_validator("care_tiers")
    @classmethod
    def _validate_tiers(cls, value):
        if value is not None:
            from app.classroom.services import finance_service
            from app.classroom.services.errors import BizError
            try:
                finance_service._validate_care_tiers(value)
            except BizError as exc:
                raise ValueError(exc.message) from exc
        return value


class CalendarDayIn(BaseModel):
    date: str
    is_workday: StrictBool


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
