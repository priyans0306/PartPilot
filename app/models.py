from datetime import date, datetime, timezone
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


PK_INT = BigInteger().with_variant(Integer, "sqlite")

# Keep the legacy enum value readable for old records; new app workflows use SUPPORTED_TIERS.
TIER_ENUM = Enum("genuine", "oes", "aftermarket", name="tier")
SUPPORTED_TIERS = ("genuine", "oes")
BOOKING_STATUS_ENUM = Enum(
    "requested",
    "confirmed",
    "parts_ready",
    "completed",
    "cancelled",
    "no_show",
    name="booking_status",
)


class Base(DeclarativeBase):
    pass


class Car(Base):
    __tablename__ = "cars"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    brand: Mapped[str] = mapped_column(String(80), nullable=False, default="Maruti Suzuki")
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)

    fitments: Mapped[list["Fitment"]] = relationship(back_populates="car", cascade="all, delete-orphan")

    @property
    def display_name(self) -> str:
        return f"{self.brand} {self.name}"


class Part(Base):
    __tablename__ = "parts"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    part_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    labour_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (CheckConstraint("labour_paise >= 0", name="ck_parts_labour_nonneg"),)

    fitments: Mapped[list["Fitment"]] = relationship(back_populates="part", cascade="all, delete-orphan")
    offers: Mapped[list["PartOffer"]] = relationship(back_populates="part")


class Fitment(Base):
    __tablename__ = "fitment"

    car_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("cars.id"), primary_key=True)
    part_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("parts.id"), primary_key=True)

    car: Mapped["Car"] = relationship(back_populates="fitments")
    part: Mapped["Part"] = relationship(back_populates="fitments")


class Dealer(Base):
    __tablename__ = "dealers"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    area: Mapped[str] = mapped_column(String(100), nullable=False)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bays: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (CheckConstraint("bays >= 1", name="ck_dealers_bays_min1"),)

    offers: Mapped[list["PartOffer"]] = relationship(back_populates="dealer")
    hours: Mapped[list["DealerHour"]] = relationship(back_populates="dealer", cascade="all, delete-orphan")
    holidays: Mapped[list["DealerHoliday"]] = relationship(back_populates="dealer", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="owner")
    dealer_id: Mapped[int | None] = mapped_column(PK_INT, ForeignKey("dealers.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("role IN ('owner', 'dealer_staff', 'admin')", name="ck_users_role"),
    )

    dealer: Mapped["Dealer | None"] = relationship()
    vehicles: Mapped[list["Vehicle"]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class Vehicle(Base):
    __tablename__ = "vehicles"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    owner_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("users.id"), nullable=False)
    car_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("cars.id"), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    variant: Mapped[str | None] = mapped_column(String(80), nullable=True)

    owner: Mapped["User"] = relationship(back_populates="vehicles")
    car: Mapped["Car"] = relationship()


class PartOffer(Base):
    __tablename__ = "part_offers"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    dealer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("dealers.id"), nullable=False)
    part_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("parts.id"), nullable=False)
    tier: Mapped[str] = mapped_column(TIER_ENUM, nullable=False)
    price_paise: Mapped[int] = mapped_column(PK_INT, nullable=False)
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    incoming: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    arrival_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("dealer_id", "part_id", "tier", name="uq_part_offers_dealer_part_tier"),
        CheckConstraint("price_paise > 0", name="ck_part_offers_price_pos"),
        CheckConstraint("on_hand >= 0", name="ck_part_offers_on_hand_nonneg"),
        CheckConstraint("incoming >= 0", name="ck_part_offers_incoming_nonneg"),
        CheckConstraint("arrival_days >= 0", name="ck_part_offers_arrival_nonneg"),
    )

    dealer: Mapped["Dealer"] = relationship(back_populates="offers")
    part: Mapped["Part"] = relationship(back_populates="offers")


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    dealer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("dealers.id"), nullable=False)
    owner_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("users.id"), nullable=False)
    vehicle_id: Mapped[int | None] = mapped_column(PK_INT, ForeignKey("vehicles.id"), nullable=True)
    customer_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    date: Mapped[date] = mapped_column(Date, nullable=False)
    start_hour: Mapped[int] = mapped_column(Integer, nullable=False)
    hours: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(BOOKING_STATUS_ENUM, nullable=False, default="requested")
    hold_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delay_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    dealer: Mapped["Dealer"] = relationship()
    owner: Mapped["User"] = relationship()
    vehicle: Mapped["Vehicle | None"] = relationship()
    holds: Mapped[list["Hold"]] = relationship(back_populates="booking", cascade="all, delete-orphan")
    history: Mapped[list["StatusHistory"]] = relationship(
        back_populates="booking", order_by="StatusHistory.changed_at", cascade="all, delete-orphan"
    )


class Hold(Base):
    __tablename__ = "holds"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    booking_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("bookings.id"), nullable=False)
    offer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("part_offers.id"), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    price_paise: Mapped[int] = mapped_column(PK_INT, nullable=False)
    labour_paise: Mapped[int] = mapped_column(PK_INT, nullable=False, default=0)
    from_on_hand: Mapped[int] = mapped_column(Integer, nullable=False)
    from_incoming: Mapped[int] = mapped_column(Integer, nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (CheckConstraint("qty > 0", name="ck_holds_qty_pos"),)

    booking: Mapped["Booking"] = relationship(back_populates="holds")
    offer: Mapped["PartOffer"] = relationship()


class BayHour(Base):
    __tablename__ = "bay_hours"

    dealer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("dealers.id"), primary_key=True)
    bay: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    hour: Mapped[int] = mapped_column(Integer, primary_key=True)
    booking_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("bookings.id"), nullable=False)


class StatusHistory(Base):
    __tablename__ = "status_history"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    booking_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("bookings.id"), nullable=False)
    from_status: Mapped[str | None] = mapped_column(BOOKING_STATUS_ENUM, nullable=True)
    to_status: Mapped[str] = mapped_column(BOOKING_STATUS_ENUM, nullable=False)
    changed_by: Mapped[int | None] = mapped_column(PK_INT, ForeignKey("users.id"), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    booking: Mapped["Booking"] = relationship(back_populates="history")
    actor: Mapped["User | None"] = relationship()


class DealerHour(Base):
    __tablename__ = "dealer_hours"

    dealer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("dealers.id"), primary_key=True)
    weekday: Mapped[int] = mapped_column(Integer, primary_key=True)  # 0=Mon .. 6=Sun
    open_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=9)
    close_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=17)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    dealer: Mapped["Dealer"] = relationship(back_populates="hours")


class DealerHoliday(Base):
    __tablename__ = "dealer_holidays"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    dealer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("dealers.id"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(160), nullable=True)

    __table_args__ = (UniqueConstraint("dealer_id", "date", name="uq_dealer_holidays_date"),)

    dealer: Mapped["Dealer"] = relationship(back_populates="holidays")


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    dealer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("dealers.id"), nullable=False)
    plan_name: Mapped[str] = mapped_column(String(80), nullable=False, default="Pilot Standard")
    monthly_paise: Mapped[int] = mapped_column(PK_INT, nullable=False)
    duration_months: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        CheckConstraint("duration_months IN (1, 4, 6, 12)", name="ck_subscriptions_duration_months"),
    )

    dealer: Mapped["Dealer"] = relationship()


class Fee(Base):
    __tablename__ = "fees"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    booking_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("bookings.id"), nullable=False, unique=True)
    dealer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("dealers.id"), nullable=False)
    parts_total_paise: Mapped[int] = mapped_column(PK_INT, nullable=False)
    amount_paise: Mapped[int] = mapped_column(PK_INT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    dealer: Mapped["Dealer"] = relationship()
    booking: Mapped["Booking"] = relationship()


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    dealer_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("dealers.id"), nullable=False)
    month: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM
    subscription_paise: Mapped[int] = mapped_column(PK_INT, nullable=False)
    fees_paise: Mapped[int] = mapped_column(PK_INT, nullable=False)
    total_paise: Mapped[int] = mapped_column(PK_INT, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="issued")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (UniqueConstraint("dealer_id", "month", name="uq_invoices_dealer_month"),)

    dealer: Mapped["Dealer"] = relationship()


class Consent(Base):
    __tablename__ = "consents"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    user_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("users.id"), nullable=False)
    purpose: Mapped[str] = mapped_column(String(80), nullable=False)
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(PK_INT, ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(60), nullable=False)
    target_id: Mapped[str] = mapped_column(String(80), nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    actor: Mapped["User | None"] = relationship()


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, default="127.0.0.1")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    user_id: Mapped[int] = mapped_column(PK_INT, ForeignKey("users.id"), nullable=False)
    booking_id: Mapped[int | None] = mapped_column(PK_INT, ForeignKey("bookings.id"), nullable=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="sms")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DealerAccessRequest(Base):
    __tablename__ = "dealer_access_requests"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    dealer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    area: Mapped[str] = mapped_column(String(100), nullable=False)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    subscription_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    contact_name: Mapped[str] = mapped_column(String(120), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_dealer_access_requests_status",
        ),
        Index("ix_dealer_access_requests_status_created", "status", "created_at"),
    )


class OwnerLoginAttempt(Base):
    __tablename__ = "owner_login_attempts"

    id: Mapped[int] = mapped_column(PK_INT, primary_key=True)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (Index("ix_owner_login_attempts_ip_time", "ip_address", "attempted_at"),)
