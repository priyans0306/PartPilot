"""Initial PartPilot production schema.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-17
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cars",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
    )
    op.create_table(
        "parts",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("part_no", sa.String(40), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("category", sa.String(80), nullable=False),
        sa.Column("labour_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("labour_paise >= 0", name="ck_parts_labour_nonneg"),
    )
    op.create_table(
        "fitment",
        sa.Column("car_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("cars.id"), primary_key=True),
        sa.Column("part_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("parts.id"), primary_key=True),
    )
    op.create_table(
        "dealers",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("area", sa.String(100), nullable=False),
        sa.Column("bays", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint("bays >= 1", name="ck_dealers_bays_min1"),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("phone", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=True),
        sa.Column("role", sa.String(20), nullable=False, server_default="owner"),
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('owner', 'dealer_staff', 'admin')", name="ck_users_role"),
    )
    op.create_table(
        "vehicles",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("owner_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("car_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("cars.id"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("variant", sa.String(80), nullable=True),
    )
    op.create_table(
        "part_offers",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), nullable=False),
        sa.Column("part_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("parts.id"), nullable=False),
        sa.Column("tier", sa.Enum("genuine", "oes", "aftermarket", name="tier"), nullable=False),
        sa.Column("price_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("on_hand", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("incoming", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("arrival_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("dealer_id", "part_id", "tier", name="uq_part_offers_dealer_part_tier"),
        sa.CheckConstraint("price_paise > 0", name="ck_part_offers_price_pos"),
        sa.CheckConstraint("on_hand >= 0", name="ck_part_offers_on_hand_nonneg"),
        sa.CheckConstraint("incoming >= 0", name="ck_part_offers_incoming_nonneg"),
        sa.CheckConstraint("arrival_days >= 0", name="ck_part_offers_arrival_nonneg"),
    )
    op.create_table(
        "bookings",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), nullable=False),
        sa.Column("owner_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("vehicle_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("vehicles.id"), nullable=True),
        sa.Column("customer_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("start_hour", sa.Integer(), nullable=False),
        sa.Column("hours", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.Enum("requested", "confirmed", "parts_ready", "completed", "cancelled", "no_show", name="booking_status"), nullable=False, server_default="requested"),
        sa.Column("hold_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delay_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "holds",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("booking_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("bookings.id"), nullable=False),
        sa.Column("offer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("part_offers.id"), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("price_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("labour_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False, server_default="0"),
        sa.Column("from_on_hand", sa.Integer(), nullable=False),
        sa.Column("from_incoming", sa.Integer(), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("qty > 0", name="ck_holds_qty_pos"),
    )
    op.create_table(
        "bay_hours",
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), primary_key=True),
        sa.Column("bay", sa.Integer(), primary_key=True),
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("hour", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("bookings.id"), nullable=False),
    )
    op.create_table(
        "status_history",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("booking_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("bookings.id"), nullable=False),
        sa.Column("from_status", sa.Enum("requested", "confirmed", "parts_ready", "completed", "cancelled", "no_show", name="booking_status"), nullable=True),
        sa.Column("to_status", sa.Enum("requested", "confirmed", "parts_ready", "completed", "cancelled", "no_show", name="booking_status"), nullable=False),
        sa.Column("changed_by", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_table(
        "dealer_hours",
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), primary_key=True),
        sa.Column("weekday", sa.Integer(), primary_key=True),
        sa.Column("open_hour", sa.Integer(), nullable=False, server_default="9"),
        sa.Column("close_hour", sa.Integer(), nullable=False, server_default="17"),
        sa.Column("is_closed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "dealer_holidays",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(160), nullable=True),
        sa.UniqueConstraint("dealer_id", "date", name="uq_dealer_holidays_date"),
    )
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), nullable=False),
        sa.Column("plan_name", sa.String(80), nullable=False),
        sa.Column("monthly_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "fees",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("booking_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("bookings.id"), nullable=False, unique=True),
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), nullable=False),
        sa.Column("parts_total_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("amount_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "invoices",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("dealer_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("dealers.id"), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("subscription_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("fees_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("total_paise", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="issued"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("dealer_id", "month", name="uq_invoices_dealer_month"),
    )
    op.create_table(
        "consents",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("purpose", sa.String(80), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("actor_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("target_type", sa.String(60), nullable=False),
        sa.Column("target_id", sa.String(80), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "otp_challenges",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("phone", sa.String(20), nullable=False, index=True),
        sa.Column("code_hash", sa.String(128), nullable=False),
        sa.Column("ip_address", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("booking_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("bookings.id"), nullable=True),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    for tbl in [
        "notifications",
        "otp_challenges",
        "audit_log",
        "consents",
        "invoices",
        "fees",
        "subscriptions",
        "dealer_holidays",
        "dealer_hours",
        "status_history",
        "bay_hours",
        "holds",
        "bookings",
        "part_offers",
        "vehicles",
        "users",
        "dealers",
        "fitment",
        "parts",
        "cars",
    ]:
        op.drop_table(tbl)
    sa.Enum(name="booking_status").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="tier").drop(op.get_bind(), checkfirst=True)
