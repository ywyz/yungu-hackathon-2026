from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.classroom.db import Base


class LeaveSegment(Base):
    """一段连续请假。休息日不中断连续段；跨月仍属同一段。"""

    __tablename__ = "leave_segments"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id"))
    # sick 病假 / personal 事假 / other 其他缺勤
    leave_type: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, default="")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    # full 全天 / am 上午 / pm 下午
    scope: Mapped[str] = mapped_column(String(10), default="full")
    receiver_teacher: Mapped[str] = mapped_column(String(50), default="")
    # registered 已登记 / approved 已批准
    apply_status: Mapped[str] = mapped_column(String(20), default="registered")
    # unprinted 未打印 / printed 已打印 / reprint_needed 需重新打印
    print_status: Mapped[str] = mapped_column(String(20), default="unprinted")
    content_version: Mapped[int] = mapped_column(default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    merged_into: Mapped[str] = mapped_column(String(20), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class PrintRecord(Base):
    """请假条打印记录：保留每次打印时的内容快照（旧版本）。"""

    __tablename__ = "print_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    segment_id: Mapped[int] = mapped_column(ForeignKey("leave_segments.id"))
    printed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    printed_by: Mapped[str] = mapped_column(String(50), default="")
    pages: Mapped[int] = mapped_column(default=1)
    # success 打印成功 / failed 部分失败需补打
    result: Mapped[str] = mapped_column(String(20), default="success")
    content_version: Mapped[int] = mapped_column(default=1)
    content_json: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(String(200), default="")


class PrintBatch(Base):
    """打印批次：多选若干请假条一次打印，按页确认结果。

    pages_json 保存各页对应的段号、内容版本与快照；每页的确认结果也记录在内，
    重试同一页确认不重复记录。预览、取消、导出均不记成功。
    confirm_token 是建批时生成的随机令牌：确认必须携带同一令牌，
    演示空间重置后批次编号被复用时，旧确认（旧令牌/无令牌）会被拒绝。
    demo_epoch 记录建批时的演示轮次（重置自增），用于区分重置前后的批次。
    """

    __tablename__ = "print_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    created_by: Mapped[str] = mapped_column(String(50), default="")
    # [{page, result(null/success/failed), notes: [{segment_id, code, content_version, payload}]}]
    pages_json: Mapped[str] = mapped_column(Text, default="")
    # pending 批次进行中 / done 全部页已确认
    status: Mapped[str] = mapped_column(String(20), default="pending")
    confirm_token: Mapped[str] = mapped_column(String(64), default="")
    demo_epoch: Mapped[int] = mapped_column(default=1)
