"""Add a selected vehicle brand to each dealership.

Revision ID: 0003_dealer_brand
Revises: 0002_owner_dealer_brand_access
"""
from alembic import op
import sqlalchemy as sa


revision = "0003_dealer_brand"
down_revision = "0002_owner_dealer_brand_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dealers", sa.Column("brand", sa.String(80), nullable=True))
    op.execute(
        "UPDATE dealers SET brand = 'Maruti Suzuki' "
        "WHERE name LIKE 'Demo Motors%' AND brand IS NULL"
    )


def downgrade() -> None:
    op.drop_column("dealers", "brand")
