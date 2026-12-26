"""打印批次确认令牌与演示轮次（P2/P4）。
Revision ID: 0007
Revises: 0006
Create Date: 2026-12-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("print_batches",
                  sa.Column("confirm_token", sa.String(length=64), nullable=False,
                            server_default=""))
    op.add_column("print_batches",
                  sa.Column("demo_epoch", sa.Integer(), nullable=False,
                            server_default="1"))
    op.add_column("classrooms",
                  sa.Column("demo_epoch", sa.Integer(), nullable=False,
                            server_default="1"))


def downgrade() -> None:
    op.drop_column("classrooms", "demo_epoch")
    op.drop_column("print_batches", "demo_epoch")
    op.drop_column("print_batches", "confirm_token")
