"""Districts outside Karnataka that host an in-scope market (RC-005).

Revision ID: 0003
Revises: 0002
"""
from agn_common.migrate import sql_file
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'; SET LOCAL statement_timeout = '60s'")  # AGN-DOC-09 migration rules
    op.execute(sql_file(__file__, "0003_market_districts.sql"))


def downgrade() -> None:
    op.execute("UPDATE profiles SET district_code = NULL WHERE district_code NOT LIKE 'KA-%'; "
               "DELETE FROM districts WHERE state_code <> 'KA';")
