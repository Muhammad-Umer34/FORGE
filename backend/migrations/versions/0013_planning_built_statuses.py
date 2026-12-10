"""A request can be planning in the background, and a finished site is "built", no longer "planned" (D-400)

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-10
"""
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

OLD = ("processing", "needs_clarification", "awaiting_confirmation", "complete", "out_of_scope", "failed", "cancelled",
       "paused", "awaiting_plan_approval", "planned")
NEW = OLD + ("planning", "built")


def _check(statuses) -> None:
    op.execute("ALTER TABLE requests DROP CONSTRAINT ck_requests_status_known")
    allowed = ", ".join(f"'{s}'" for s in statuses)
    op.execute(f"ALTER TABLE requests ADD CONSTRAINT ck_requests_status_known CHECK (status IN ({allowed}))")


def upgrade() -> None:
    _check(NEW)


def downgrade() -> None:
    # older code knows neither: a built site goes back to "planned", a plan still being made is paused
    op.execute("UPDATE requests SET status = 'planned' WHERE status = 'built'")
    op.execute("UPDATE requests SET status = 'paused' WHERE status = 'planning'")
    _check(OLD)
