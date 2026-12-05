"""One row per model call, and cost totals per run, project and user (D-273)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-05
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

# No foreign keys on purpose: a call's cost stays when its request is cancelled or forgotten ("reply") and when its
# project or owner is deleted, so totals stay true (D-273).
CALL_COLUMNS = (
    sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
    sa.Column("request_id", sa.String(32), nullable=True),
    sa.Column("project_id", UUID(as_uuid=True), nullable=True),
    sa.Column("user_id", UUID(as_uuid=True), nullable=True),
    sa.Column("agent", sa.String(30), nullable=False),
    sa.Column("step", sa.String(60), nullable=True),
    sa.Column("task", sa.String(30), nullable=False),
    sa.Column("provider", sa.String(20), nullable=False),
    sa.Column("model", sa.String(100), nullable=False),
    sa.Column("model_used", sa.String(100), nullable=True),
    sa.Column("attempt", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
    sa.Column("is_fallback", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    sa.Column("input_tokens", sa.Integer(), nullable=True),          # null: the provider gave no count
    sa.Column("output_tokens", sa.Integer(), nullable=True),
    sa.Column("cached_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    sa.Column("cache_write_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    sa.Column("reasoning_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    sa.Column("cost_usd", sa.Numeric(14, 8), nullable=False, server_default=sa.text("0")),
    sa.Column("cost_source", sa.String(10), nullable=False),         # provider | estimate
    sa.Column("price_in", sa.Numeric(10, 4), nullable=True),         # USD per 1M tokens, as used for an estimate
    sa.Column("price_out", sa.Numeric(10, 4), nullable=True),
    sa.Column("price_cache_read", sa.Numeric(10, 4), nullable=True),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("error", sa.Text(), nullable=True),
    sa.Column("provider_call_id", sa.String(100), nullable=True),
    sa.Column("latency_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
    sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
)
STATUSES = ("ok", "invalid_output", "error", "refused", "budget_blocked")

RUN_COSTS = """
CREATE VIEW run_costs WITH (security_invoker = true) AS
SELECT c.request_id,
       c.project_id,
       c.user_id,
       COALESCE(r.status, 'removed')                                   AS request_status,
       count(*) FILTER (WHERE c.status <> 'budget_blocked')             AS calls,
       count(*) FILTER (WHERE c.status NOT IN ('ok', 'budget_blocked')) AS failed_calls,
       COALESCE(sum(c.input_tokens), 0)                                AS input_tokens,
       COALESCE(sum(c.output_tokens), 0)                               AS output_tokens,
       sum(c.cached_tokens)                                            AS cached_tokens,
       sum(c.cost_usd)                                                 AS cost_usd,
       array_agg(DISTINCT c.model)                                     AS models,
       array_agg(DISTINCT c.provider)                                  AS providers,
       min(c.started_at)                                               AS first_call_at,
       max(COALESCE(c.finished_at, c.started_at))                      AS last_call_at
FROM llm_calls c
LEFT JOIN requests r ON r.id = c.request_id
GROUP BY c.request_id, c.project_id, c.user_id, r.status
"""

PROJECT_COSTS = """
CREATE VIEW project_costs WITH (security_invoker = true) AS
SELECT rc.project_id,
       rc.user_id,
       p.name                                                           AS project_name,
       count(*)                                                         AS runs,
       sum(rc.calls)                                                    AS calls,
       sum(rc.input_tokens)                                             AS input_tokens,
       sum(rc.output_tokens)                                            AS output_tokens,
       sum(rc.cost_usd)                                                 AS cost_usd,
       COALESCE(sum(rc.cost_usd) FILTER (WHERE rc.request_status = 'complete'), 0)          AS complete_runs_cost_usd,
       COALESCE(sum(rc.cost_usd) FILTER (WHERE rc.request_status IN ('cancelled', 'failed')), 0)
                                                                        AS cancelled_or_failed_cost_usd,
       max(rc.last_call_at)                                             AS last_call_at
FROM run_costs rc
LEFT JOIN projects p ON p.id = rc.project_id
GROUP BY rc.project_id, rc.user_id, p.name
"""

USER_COSTS = """
CREATE VIEW user_costs WITH (security_invoker = true) AS
SELECT user_id,
       count(DISTINCT project_id)  AS projects,
       sum(runs)                   AS runs,
       sum(calls)                  AS calls,
       sum(input_tokens)           AS input_tokens,
       sum(output_tokens)          AS output_tokens,
       sum(cost_usd)               AS cost_usd,
       max(last_call_at)           AS last_call_at
FROM project_costs
GROUP BY user_id
"""

# Supabase grants its REST roles every new table and view in public; take that back (the roles exist only there)
REVOKE_SUPABASE_ROLES = """
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    REVOKE ALL ON llm_calls, run_costs, project_costs, user_costs FROM anon, authenticated;
  END IF;
END $$
"""


def upgrade() -> None:
    op.create_table(
        "llm_calls", *CALL_COLUMNS,
        sa.PrimaryKeyConstraint("id", name="pk_llm_calls"),
        sa.CheckConstraint(f"status IN ({', '.join(repr(s) for s in STATUSES)})", name="status_known"),
        sa.CheckConstraint("cost_source IN ('provider', 'estimate')", name="cost_source_known"),
    )
    op.create_index("ix_llm_calls_request_id", "llm_calls", ["request_id"])
    op.create_index("ix_llm_calls_project_id", "llm_calls", ["project_id"])
    op.create_index("ix_llm_calls_user_id", "llm_calls", ["user_id"])
    op.create_index("ix_llm_calls_started_at", "llm_calls", ["started_at"])
    op.execute("ALTER TABLE llm_calls ENABLE ROW LEVEL SECURITY")  # hidden from Supabase's REST API
    for view in (RUN_COSTS, PROJECT_COSTS, USER_COSTS):
        op.execute(view)
    # security_invoker: the views follow the table's row level security, so they stay hidden from the REST API too
    op.execute("REVOKE ALL ON run_costs, project_costs, user_costs FROM PUBLIC")
    op.execute(REVOKE_SUPABASE_ROLES)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS user_costs")
    op.execute("DROP VIEW IF EXISTS project_costs")
    op.execute("DROP VIEW IF EXISTS run_costs")
    op.drop_table("llm_calls")
