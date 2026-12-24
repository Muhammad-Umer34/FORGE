"""The run log: every step, model call, tool call and check of an agentic run (D-481)

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "run_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("run_id", sa.String(32), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), nullable=True),
        sa.Column("project", sa.String(80), nullable=True),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("name", sa.String(60), nullable=False, server_default=""),
        sa.Column("ok", sa.Boolean(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("elapsed_s", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("payload", JSONB(), nullable=False, server_default="{}"),
        sa.PrimaryKeyConstraint("id", name="pk_run_events"),
    )
    op.create_index("ix_run_events_run_id_seq", "run_events", ["run_id", "seq"])
    op.create_index("ix_run_events_user_id", "run_events", ["user_id"])
    op.execute("ALTER TABLE run_events ENABLE ROW LEVEL SECURITY")     # like every table: only the API's own role reads it


def downgrade() -> None:
    op.drop_table("run_events")
