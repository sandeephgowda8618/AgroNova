"""Initial schema generated from AGN-DOC-09 (migrations/sql/0001_initial.sql).

Revision ID: 0001
Revises:
"""
from agn_common.migrate import drop_all_sql, sql_file
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'; SET LOCAL statement_timeout = '60s'")  # AGN-DOC-09 migration rules
    op.execute(sql_file(__file__, "0001_initial.sql"))


def downgrade() -> None:
    op.execute(drop_all_sql())
