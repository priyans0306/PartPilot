"""Add selectable dealership subscription package terms.

Revision ID: 0005_subscription_packages
Revises: 0004_dealer_city_state
"""
from alembic import op
import sqlalchemy as sa


revision = "0005_subscription_packages"
down_revision = "0004_dealer_city_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "subscriptions",
        sa.Column("duration_months", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_check_constraint(
        "ck_subscriptions_duration_months",
        "subscriptions",
        "duration_months IN (1, 4, 6, 12)",
    )
    op.add_column(
        "dealer_access_requests",
        sa.Column("subscription_months", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("dealer_access_requests", "subscription_months")
    op.drop_constraint("ck_subscriptions_duration_months", "subscriptions", type_="check")
    op.drop_column("subscriptions", "duration_months")
