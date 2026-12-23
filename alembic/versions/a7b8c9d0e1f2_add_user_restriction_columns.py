"""add user account restriction columns for suspend and ban workflows

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-23 18:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "account_status",
            sa.String(length=20),
            nullable=False,
            server_default="active",
        ),
    )
    op.add_column("users", sa.Column("restriction_reason", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("restriction_days", sa.Integer(), nullable=True))
    op.add_column(
        "users", sa.Column("suspended_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "users", sa.Column("restricted_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "restricted_at")
    op.drop_column("users", "suspended_until")
    op.drop_column("users", "restriction_days")
    op.drop_column("users", "restriction_reason")
    op.drop_column("users", "account_status")
