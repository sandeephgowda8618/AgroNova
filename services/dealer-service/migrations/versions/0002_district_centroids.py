"""District centroids from the profile catalogue (Q-DLR-002).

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
    op.execute(sql_file(__file__, "0002_district_centroids.sql"))


def downgrade() -> None:
    op.execute("DELETE FROM district_centroids WHERE NOT EXISTS "
               "(SELECT 1 FROM dealers d WHERE d.district_code = district_centroids.district_code)")
