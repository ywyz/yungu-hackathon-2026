"""退费更正流水：规则依据（费用计算口径 + 规则版本）。

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("refund_adjustments",
                  sa.Column("rule_basis", sa.String(length=300), nullable=False,
                            server_default=""))


def downgrade() -> None:
    op.drop_column("refund_adjustments", "rule_basis")
