"""请假段不可复用身份与打印批次页确认原子认领表（R10-07/R10-10）。

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-27
"""
from __future__ import annotations

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    cols = [c["name"] for c in inspector.get_columns("leave_segments")]
    if "segment_uid" not in cols:
        op.add_column("leave_segments", sa.Column("segment_uid", sa.String(length=36), nullable=True))

    # 回填全部旧段且保证唯一：原有数据原列不变，旧段各自获得不可复用身份
    rows = bind.execute(sa.text("SELECT id, segment_uid FROM leave_segments ORDER BY id")).fetchall()
    used = {r[1] for r in rows if r[1]}
    for row_id, uid in rows:
        if uid:
            continue
        new_uid = str(uuid.uuid4())
        while new_uid in used:
            new_uid = str(uuid.uuid4())
        used.add(new_uid)
        bind.execute(
            sa.text("UPDATE leave_segments SET segment_uid = :uid WHERE id = :id"),
            {"uid": new_uid, "id": row_id},
        )

    idx_names = {idx["name"] for idx in sa.inspect(bind).get_indexes("leave_segments")}
    if "uq_leave_segments_segment_uid" not in idx_names:
        op.create_index("uq_leave_segments_segment_uid", "leave_segments",
                        ["segment_uid"], unique=True)

    tables = sa.inspect(bind).get_table_names()
    if "print_batch_page_confirmations" not in tables:
        op.create_table(
            "print_batch_page_confirmations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("batch_id", sa.Integer(), sa.ForeignKey("print_batches.id"), nullable=False),
            sa.Column("page", sa.Integer(), nullable=False),
            sa.Column("result", sa.String(length=20), nullable=False),
            sa.Column("operator", sa.String(length=50), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("batch_id", "page", "result",
                                name="uq_print_batch_page_result"),
        )
    idx_names = {idx["name"] for idx in sa.inspect(bind).get_indexes("print_batch_page_confirmations")}
    if "ix_print_batch_page_confirmations_batch" not in idx_names:
        op.create_index("ix_print_batch_page_confirmations_batch",
                        "print_batch_page_confirmations", ["batch_id"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()
    if "print_batch_page_confirmations" in tables:
        op.drop_table("print_batch_page_confirmations")
    idx_names = {idx["name"] for idx in sa.inspect(bind).get_indexes("leave_segments")}
    if "uq_leave_segments_segment_uid" in idx_names:
        op.drop_index("uq_leave_segments_segment_uid", table_name="leave_segments")
    cols = [c["name"] for c in sa.inspect(bind).get_columns("leave_segments")]
    if "segment_uid" in cols:
        op.drop_column("leave_segments", "segment_uid")
