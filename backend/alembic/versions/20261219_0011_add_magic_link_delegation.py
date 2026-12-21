"""add magic link delegation deduplication

Revision ID: 20261219_0011
Revises: 20261219_0010
Create Date: 2026-12-19
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "20261219_0011"
down_revision: Union[str, Sequence[str], None] = "20261219_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "magic_link_delegation_uses",
        sa.Column("jti", sa.String(length=64), primary_key=True),
        sa.Column("hub_id", sa.String(length=36), nullable=False),
        sa.Column("spoke_id", sa.String(length=36), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_table("magic_link_delegation_uses")
