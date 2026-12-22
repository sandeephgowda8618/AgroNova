"""Weather, soil and crop statistics beside the prices (RC-038).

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
    op.execute(sql_file(__file__, "0003_covariates.sql"))


def downgrade() -> None:
    op.execute("DROP TABLE crop_statistics; DROP TABLE soil_profiles; DROP TABLE weather_daily;")
