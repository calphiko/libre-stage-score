"""Add local SMTP settings.

Revision ID: 20261230_0013
Revises: 20261220_0012
"""

import sqlalchemy as sa
from alembic import op

revision = "20261230_0013"
down_revision = "20261220_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "email_settings" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "email_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("security", sa.String(16), nullable=False),
        sa.Column("username", sa.String(255), nullable=False),
        sa.Column("password", sa.Text(), nullable=False),
        sa.Column("sender", sa.String(512), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("email_settings")
