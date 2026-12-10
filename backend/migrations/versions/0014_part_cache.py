"""The part cache: a model-written part that passed the gate, reused for the same spec with no model call (D-402)

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "part_cache",
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("files", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("key", name="pk_part_cache"),
    )


def downgrade() -> None:
    op.drop_table("part_cache")
