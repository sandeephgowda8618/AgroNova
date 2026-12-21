"""Dealer verification outcomes (RC-009).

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
    op.execute(sql_file(__file__, "0003_dealer_verifications.sql"))


def downgrade() -> None:
    op.execute("DROP TABLE dealer_verifications")
