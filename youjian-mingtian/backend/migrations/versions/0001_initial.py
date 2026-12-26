"""初始数据库结构

Revision ID: 0001
Revises:
Create Date: 2026-12-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "classrooms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("teacher_name", sa.String(50), nullable=False),
        sa.Column("semester", sa.String(50), nullable=False),
        sa.Column("school_year", sa.String(20), nullable=False),
        sa.Column("demo_focus_date", sa.String(10), nullable=False),
    )
    op.create_table(
        "children",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("gender", sa.String(4), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column("classroom_id", sa.Integer(), sa.ForeignKey("classrooms.id"), nullable=False),
        sa.Column("enroll_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("guardian_name", sa.String(50), nullable=False),
        sa.Column("guardian_phone_alias", sa.String(50), nullable=False),
        sa.Column("payer_name", sa.String(50), nullable=False),
        sa.Column("cardholder_alias", sa.String(50), nullable=False),
        sa.Column("payment_status", sa.String(20), nullable=False),
        sa.Column("afterschool_enrolled", sa.Boolean(), nullable=False),
        sa.Column("afterschool_paid", sa.Boolean(), nullable=False),
        sa.Column("insurance_status", sa.String(20), nullable=False),
        sa.Column("refund_account_verified", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
    )
    op.create_table(
        "calendar_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("date", sa.Date(), nullable=False, unique=True),
        sa.Column("is_workday", sa.Boolean(), nullable=False),
        sa.Column("day_code", sa.String(10), nullable=False),
        sa.Column("note", sa.String(100), nullable=False),
    )
    op.create_table(
        "day_confirmations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("date", sa.Date(), nullable=False, unique=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=False),
        sa.Column("confirmed_by", sa.String(50), nullable=False),
    )
    op.create_table(
        "attendance_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("am_status", sa.String(20), nullable=False),
        sa.Column("pm_status", sa.String(20), nullable=False),
        sa.UniqueConstraint("child_id", "date", name="uq_attendance_child_date"),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("entity", sa.String(30), nullable=False),
        sa.Column("entity_id", sa.String(30), nullable=False),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("before_json", sa.Text(), nullable=False),
        sa.Column("after_json", sa.Text(), nullable=False),
        sa.Column("operator", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "leave_segments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(20), nullable=False, unique=True),
        sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id"), nullable=False),
        sa.Column("leave_type", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("scope", sa.String(10), nullable=False),
        sa.Column("receiver_teacher", sa.String(50), nullable=False),
        sa.Column("apply_status", sa.String(20), nullable=False),
        sa.Column("print_status", sa.String(20), nullable=False),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("merged_into", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "print_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("segment_id", sa.Integer(), sa.ForeignKey("leave_segments.id"), nullable=False),
        sa.Column("printed_at", sa.DateTime(), nullable=False),
        sa.Column("printed_by", sa.String(50), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("content_json", sa.Text(), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
    )
    op.create_table(
        "sickness_followups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(100), nullable=False),
        sa.Column("medical_status", sa.String(20), nullable=False),
        sa.Column("current_condition", sa.String(200), nullable=False),
        sa.Column("parent_name", sa.String(50), nullable=False),
        sa.Column("caller_teacher", sa.String(50), nullable=False),
        sa.Column("remark", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("segment_code", sa.String(20), nullable=False),
        sa.UniqueConstraint("child_id", "date", name="uq_followup_child_date"),
    )
    op.create_table(
        "contact_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("followup_id", sa.Integer(), sa.ForeignKey("sickness_followups.id"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("teacher", sa.String(50), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("parent_name", sa.String(50), nullable=False),
        sa.Column("feedback", sa.String(300), nullable=False),
        sa.Column("medical_status", sa.String(20), nullable=False),
        sa.Column("next_reminder", sa.Date(), nullable=True),
        sa.Column("note", sa.String(300), nullable=False),
    )
    op.create_table(
        "month_configs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("month", sa.String(7), nullable=False, unique=True),
        sa.Column("meal_rate_cents", sa.Integer(), nullable=False),
        sa.Column("workdays", sa.Integer(), nullable=False),
        sa.Column("care_base_cents", sa.Integer(), nullable=False),
        sa.Column("afterschool_fee_cents", sa.Integer(), nullable=False),
        sa.Column("care_tiers", sa.JSON(), nullable=False),
        sa.Column("rule_version", sa.String(20), nullable=False),
    )
    op.create_table(
        "afterschool_assessments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id"), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("zero_confirmed", sa.Boolean(), nullable=False),
        sa.Column("assessed_at", sa.DateTime(), nullable=False),
        sa.Column("assessed_by", sa.String(50), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
        sa.UniqueConstraint("child_id", "month", name="uq_assessment_child_month"),
    )
    op.create_table(
        "refund_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("child_id", sa.Integer(), nullable=True),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("before_cents", sa.Integer(), nullable=False),
        sa.Column("after_cents", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("refund_adjustments")
    op.drop_table("afterschool_assessments")
    op.drop_table("month_configs")
    op.drop_table("contact_logs")
    op.drop_table("sickness_followups")
    op.drop_table("print_records")
    op.drop_table("leave_segments")
    op.drop_table("audit_logs")
    op.drop_table("attendance_records")
    op.drop_table("day_confirmations")
    op.drop_table("calendar_days")
    op.drop_table("children")
    op.drop_table("classrooms")
