"""persist the upstream hub identity

Revision ID: 20261220_0012
Revises: 20261219_0011
"""

import sqlalchemy as sa
from alembic import op


revision = "20261220_0012"
down_revision = "20261219_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("node_identity")}
    if "hub_node_id" not in columns:
        op.add_column("node_identity", sa.Column("hub_node_id", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("node_identity", "hub_node_id")
