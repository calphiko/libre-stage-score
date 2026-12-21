"""add magic link tables

Revision ID: 20261219_0010
Revises: 20261030_0009
Create Date: 2026-12-19
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "20261219_0010"
down_revision: Union[str, Sequence[str], None] = "20261030_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "magic_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jti", sa.String(length=36), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("creator_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recipient_name", sa.String(length=255), nullable=True),
        sa.Column("recipient_email", sa.String(length=512), nullable=True),
        sa.Column("recipient_comment", sa.Text(), nullable=True),
        if_not_exists=True,
    )
    op.create_index("ix_magic_links_jti", "magic_links", ["jti"], unique=True, if_not_exists=True)
    op.create_index("ix_magic_links_token_hash", "magic_links", ["token_hash"], unique=True, if_not_exists=True)

    op.create_table(
        "magic_link_song",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("magic_link_id", sa.Integer(), sa.ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False),
        sa.Column("song_id", sa.Integer(), sa.ForeignKey("songs.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("magic_link_id", "song_id", name="uq_magic_link_song"),
        if_not_exists=True,
    )
    op.create_table(
        "magic_link_collections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("magic_link_id", sa.Integer(), sa.ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False),
        sa.Column("collection_id", sa.Integer(), sa.ForeignKey("collections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("all_instruments", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("magic_link_id", "collection_id", name="uq_magic_link_collection"),
        if_not_exists=True,
    )
    op.create_table(
        "magic_link_collection_groups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("magic_link_collection_id", sa.Integer(), sa.ForeignKey("magic_link_collections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("group_id", sa.Integer(), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("magic_link_collection_id", "group_id", name="uq_magic_link_collection_group"),
        if_not_exists=True,
    )
    op.create_table(
        "magic_link_collection_instruments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("magic_link_collection_id", sa.Integer(), sa.ForeignKey("magic_link_collections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("magic_link_collection_id", "instrument_id", name="uq_magic_link_collection_instrument"),
        if_not_exists=True,
    )
    op.create_table(
        "magic_link_song_instrument",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("magic_link_id", sa.Integer(), sa.ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False),
        sa.Column("score_id", sa.Integer(), sa.ForeignKey("scores.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("magic_link_id", "score_id", name="uq_magic_link_score"),
        if_not_exists=True,
    )
    op.create_table(
        "magic_link_access",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("magic_link_id", sa.Integer(), sa.ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("score_id", sa.Integer(), sa.ForeignKey("scores.id", ondelete="SET NULL"), nullable=True),
        sa.Column("utc_day", sa.String(length=10), nullable=False),
        sa.Column("first_access_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_access_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("access_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("score_scope_key", sa.Integer(), nullable=False),
        sa.UniqueConstraint("magic_link_id", "event_type", "utc_day", "score_scope_key", name="uq_magic_link_access_scope"),
        if_not_exists=True,
    )
    op.create_index("ix_magic_link_access_utc_day", "magic_link_access", ["utc_day"], if_not_exists=True)
    op.create_table(
        "magic_link_document_operations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("magic_link_id", sa.Integer(), sa.ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False),
        sa.Column("score_id", sa.Integer(), sa.ForeignKey("scores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("operation_id", sa.String(length=36), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("succeeded_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("magic_link_id", "operation_id", name="uq_magic_link_document_operation"),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_table("magic_link_document_operations")
    op.drop_index("ix_magic_link_access_utc_day", table_name="magic_link_access")
    op.drop_table("magic_link_access")
    op.drop_table("magic_link_song_instrument")
    op.drop_table("magic_link_collection_instruments")
    op.drop_table("magic_link_collection_groups")
    op.drop_table("magic_link_collections")
    op.drop_table("magic_link_song")
    op.drop_index("ix_magic_links_token_hash", table_name="magic_links")
    op.drop_index("ix_magic_links_jti", table_name="magic_links")
    op.drop_table("magic_links")
