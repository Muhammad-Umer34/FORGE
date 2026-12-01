"""Owner pictures live in Supabase Storage; site_assets keeps the link (D-270)

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-30
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import BYTEA

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("site_assets", sa.Column("url", sa.Text(), nullable=True))       # the public link (1600 px)
    op.add_column("site_assets", sa.Column("path", sa.Text(), nullable=True))      # "<project>/<id>", all widths
    op.alter_column("site_assets", "bytes", existing_type=BYTEA(), nullable=True)  # older uploads keep their bytes


def downgrade() -> None:
    op.execute("DELETE FROM site_assets WHERE bytes IS NULL")
    op.alter_column("site_assets", "bytes", existing_type=BYTEA(), nullable=False)
    op.drop_column("site_assets", "path")
    op.drop_column("site_assets", "url")
