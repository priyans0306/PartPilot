"""Add dealer city and state for customer location filtering.

Revision ID: 0004_dealer_city_state
Revises: 0003_dealer_brand
"""
from alembic import op
import sqlalchemy as sa


revision = "0004_dealer_city_state"
down_revision = "0003_dealer_brand"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dealers", sa.Column("city", sa.String(100), nullable=True))
    op.add_column("dealers", sa.Column("state", sa.String(100), nullable=True))
    op.add_column("dealer_access_requests", sa.Column("city", sa.String(100), nullable=True))
    op.add_column("dealer_access_requests", sa.Column("state", sa.String(100), nullable=True))
    op.execute(
        "UPDATE dealers SET city = 'Pune', state = 'Maharashtra' "
        "WHERE name LIKE 'Demo Motors%' AND city IS NULL AND state IS NULL"
    )


def downgrade() -> None:
    op.drop_column("dealer_access_requests", "state")
    op.drop_column("dealer_access_requests", "city")
    op.drop_column("dealers", "state")
    op.drop_column("dealers", "city")
