"""Series input fingerprints and the INCREMENTAL trigger (RC-039).

Revision ID: 0002
Revises: 0001
"""
from agn_common.migrate import sql_file
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'; SET LOCAL statement_timeout = '60s'")  # AGN-DOC-09 migration rules
    op.execute(sql_file(__file__, "0002_incremental.sql"))


def downgrade() -> None:
    op.execute("DROP TABLE series_inputs")  # an enum value cannot be dropped; INCREMENTAL stays unused
