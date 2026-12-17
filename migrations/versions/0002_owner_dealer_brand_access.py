"""Add site-owner access, dealer access requests, and car brands.

Revision ID: 0002_owner_dealer_brand_access
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa


revision = "0002_owner_dealer_brand_access"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cars", sa.Column("brand", sa.String(80), nullable=True))
    op.execute("UPDATE cars SET brand = 'Maruti Suzuki' WHERE brand IS NULL")
    op.alter_column("cars", "brand", existing_type=sa.String(80), nullable=False)

    op.create_table(
        "dealer_access_requests",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("dealer_name", sa.String(160), nullable=False),
        sa.Column("area", sa.String(100), nullable=False),
        sa.Column("contact_name", sa.String(120), nullable=False),
        sa.Column("contact_phone", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_dealer_access_requests_status",
        ),
    )
    op.create_index(
        "ix_dealer_access_requests_status_created",
        "dealer_access_requests",
        ["status", "created_at"],
    )

    op.create_table(
        "owner_login_attempts",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("ip_address", sa.String(64), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_owner_login_attempts_ip_time",
        "owner_login_attempts",
        ["ip_address", "attempted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_owner_login_attempts_ip_time", table_name="owner_login_attempts")
    op.drop_table("owner_login_attempts")
    op.drop_index(
        "ix_dealer_access_requests_status_created",
        table_name="dealer_access_requests",
    )
    op.drop_table("dealer_access_requests")
    op.drop_column("cars", "brand")
