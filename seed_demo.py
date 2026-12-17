"""Standalone demo & staging fixture seeder (never auto-loaded in production)."""
from datetime import date, datetime, timedelta, timezone

from alembic import command
from alembic.config import Config as AlembicConfig

from config import Config
from app.db import make_engine, make_session_factory
from app.models import (
    Base,
    Car,
    Consent,
    Dealer,
    DealerHour,
    Fitment,
    Part,
    PartOffer,
    Subscription,
    User,
    Vehicle,
)

CARS = [
    (1, "Maruti Suzuki", "Swift"),
    (2, "Maruti Suzuki", "Baleno"),
    (3, "Maruti Suzuki", "WagonR"),
    (4, "Maruti Suzuki", "Brezza"),
    (5, "Maruti Suzuki", "Dzire"),
    (6, "Hyundai", "i20"),
    (7, "Hyundai", "Creta"),
    (8, "Hyundai", "Venue"),
    (9, "Tata", "Nexon"),
    (10, "Tata", "Punch"),
    (11, "Tata", "Tiago"),
    (12, "Honda", "City"),
    (13, "Honda", "Amaze"),
    (14, "Mahindra", "Thar"),
    (15, "Mahindra", "Scorpio N"),
    (16, "Mahindra", "XUV700"),
    (17, "Toyota", "Innova Crysta"),
    (18, "Toyota", "Fortuner"),
    (19, "Toyota", "Glanza"),
    (20, "Kia", "Sonet"),
    (21, "Kia", "Seltos"),
    (22, "Kia", "Carens"),
]

DEALERS = [
    (1, "Demo Motors Baner", "Baner", 2),
    (2, "Demo Motors Wakad", "Wakad", 2),
]

# (id, part_no, name, category, base_genuine_paise, labour_paise)
PARTS = [
    (1, "BP-F-1001", "Front brake pads", "Brakes", 145000, 60000),
    (2, "OF-2001", "Oil filter", "Filters", 18000, 15000),
    (3, "AF-3001", "Air filter", "Filters", 32000, 15000),
    (4, "BT-4001", "Battery", "Electrical", 520000, 30000),
    (5, "WB-5001", "Wiper blade set", "Body", 45000, 10000),
    (6, "HL-6001", "Headlamp assembly", "Electrical", 390000, 80000),
    (7, "BS-1002", "Rear brake shoes", "Brakes", 115000, 70000),
    (8, "CF-3002", "Cabin (AC) filter", "Filters", 42000, 10000),
    (9, "SP-7001", "Spark plug set", "Engine", 96000, 40000),
    (10, "FF-2002", "Fuel filter", "Filters", 54000, 35000),
    (11, "BM-8001", "Front bumper (primed)", "Body", 480000, 120000),
    (12, "SM-8002", "Side mirror, left", "Body", 165000, 35000),
    (13, "TL-6002", "Tail lamp, right", "Electrical", 210000, 40000),
    (14, "CL-9001", "Clutch plate set", "Transmission", 360000, 250000),
]

# Genuine stock baseline (dealer_id, part_id, on_hand, incoming, arrival_days)
GENUINE_STOCK = [
    (1, 1, 12, 0, 0), (2, 1, 2, 0, 0),
    (1, 2, 20, 0, 0), (2, 2, 15, 0, 0),
    (1, 3, 8, 0, 0), (2, 3, 0, 5, 2),
    (1, 4, 0, 6, 3), (2, 4, 4, 0, 0),
    (1, 5, 1, 0, 0), (2, 5, 6, 0, 0),
    (1, 6, 0, 0, 0), (2, 6, 0, 3, 5),
    (1, 7, 6, 0, 0), (2, 7, 3, 0, 0),
    (1, 8, 10, 0, 0), (2, 8, 0, 8, 1),
    (1, 9, 7, 0, 0), (2, 9, 2, 0, 0),
    (1, 10, 0, 4, 2), (2, 10, 5, 0, 0),
    (1, 11, 2, 0, 0), (2, 11, 0, 1, 4),
    (1, 12, 3, 0, 0), (2, 12, 0, 0, 0),
    (1, 13, 4, 0, 0), (2, 13, 1, 0, 0),
    (1, 14, 2, 2, 3), (2, 14, 0, 2, 3),
]

FITMENT = {
    1: [1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 14],
    2: [1, 2, 3, 4, 5, 6, 8, 9, 10, 12, 14],
    3: [1, 2, 3, 4, 7, 9, 10, 12, 13, 14],
}


def seed_database(database_url: str | None = None, include_test_users: bool = False) -> dict:
    """Reset schema and populate staging/demo fixtures."""
    url = database_url or Config.DATABASE_URL
    engine = make_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    # Stamp alembic head when using default DB
    if database_url is None:
        alembic_cfg = AlembicConfig("alembic.ini")
        alembic_cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.stamp(alembic_cfg, "head")

    Session = make_session_factory(engine)
    now = datetime.now(timezone.utc)
    stale_time = now - timedelta(days=3)

    with Session() as db:
        for cid, brand, name in CARS:
            db.add(Car(id=cid, brand=brand, name=name))
        for did, name, area, bays in DEALERS:
            db.add(
                Dealer(
                    id=did,
                    name=name,
                    area=area,
                    city="Pune",
                    state="Maharashtra",
                    brand="Maruti Suzuki",
                    bays=bays,
                    is_active=True,
                )
            )
            for wd in range(7):
                db.add(
                    DealerHour(
                        dealer_id=did,
                        weekday=wd,
                        open_hour=9,
                        close_hour=17,
                        is_closed=(wd == 6),
                    )
                )
            db.add(
                Subscription(
                    dealer_id=did,
                    plan_name="1-month package",
                    monthly_paise=499900,
                    duration_months=1,
                    starts_on=date(2026, 12, 1),
                    ends_on=date(2027, 1, 1),
                    active=True,
                )
            )

        part_price_map = {}
        for pid, part_no, name, category, price_paise, labour_paise in PARTS:
            db.add(Part(id=pid, part_no=part_no, name=name, category=category, labour_paise=labour_paise))
            part_price_map[pid] = price_paise

        for cid, pids in FITMENT.items():
            for pid in pids:
                db.add(Fitment(car_id=cid, part_id=pid))
        for cid, _, _ in CARS[3:]:
            for pid, *_ in PARTS:
                db.add(Fitment(car_id=cid, part_id=pid))

        for did, pid, on_hand, incoming, arrival_days in GENUINE_STOCK:
            base_price = part_price_map[pid]
            # Mark part 12 at Baner stale (>2 days) so freshness warnings can be demonstrated
            updated = stale_time if (did == 1 and pid == 12) else now
            db.add(
                PartOffer(
                    dealer_id=did,
                    part_id=pid,
                    tier="genuine",
                    price_paise=base_price,
                    on_hand=on_hand,
                    incoming=incoming,
                    arrival_days=arrival_days,
                    updated_at=updated,
                )
            )
            # Add OES offers for popular items so side-by-side tier comparison works
            if pid in (1, 2, 3, 4, 7, 9):
                db.add(
                    PartOffer(
                        dealer_id=did,
                        part_id=pid,
                        tier="oes",
                        price_paise=int(round(base_price * 0.82 / 100) * 100),
                        on_hand=max(on_hand, 4),
                        incoming=0,
                        arrival_days=0,
                        updated_at=now,
                    )
                )

        # Seed dealership staff; consumer/admin test users are opt-in only.
        staff_baner = User(id=2, phone="9800000001", name="Rohan Deshmukh (Baner)", role="dealer_staff", dealer_id=1)
        staff_wakad = User(id=3, phone="9800000002", name="Sneha Joshi (Wakad)", role="dealer_staff", dealer_id=2)
        db.add_all([staff_baner, staff_wakad])
        if include_test_users:
            owner = User(id=1, phone="9876543210", name="Aarav Kulkarni", role="owner", dealer_id=None)
            admin = User(id=4, phone="9800000099", name="PartPilot Test Admin", role="admin", dealer_id=None)
            db.add_all([owner, admin])
            db.flush()
            db.add(Vehicle(owner_id=owner.id, car_id=1, year=2022, variant="ZXi+ Petrol"))
            db.add(Vehicle(owner_id=owner.id, car_id=2, year=2023, variant="Alpha"))
            db.add(Consent(user_id=owner.id, purpose="booking_and_account", accepted=True))

        db.commit()

        counts = {
            "cars": db.query(Car).count(),
            "dealers": db.query(Dealer).count(),
            "parts": db.query(Part).count(),
            "offers": db.query(PartOffer).count(),
            "users": db.query(User).count(),
        }
    engine.dispose()
    return counts


if __name__ == "__main__":
    counts = seed_database()
    print(
        f"Seeded demo database: {counts['cars']} cars, {counts['dealers']} dealers, "
        f"{counts['parts']} parts, {counts['offers']} offers, {counts['users']} users."
    )
