from datetime import date, datetime, timedelta, timezone
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import (
    BayHour,
    Booking,
    Dealer,
    DealerHoliday,
    DealerHour,
    Hold,
    Part,
    PartOffer,
    SUPPORTED_TIERS,
    StatusHistory,
    User,
    utcnow,
)
from app.services import billing, notify

OPEN_HOUR, CLOSE_HOUR, SLOT_HOURS = 9, 17, 1

ALLOWED_TRANSITIONS = {
    "requested": {"confirmed", "cancelled"},
    "confirmed": {"parts_ready", "cancelled", "no_show"},
    "parts_ready": {"completed", "cancelled", "no_show"},
    "completed": set(),
    "cancelled": set(),
    "no_show": set(),
}


class BookingError(Exception):
    """Raised when a booking or state transition violates stock, date, bay, or state rules."""


def stock_label(on_hand: int, incoming: int, arrival_days: int) -> tuple[str, str]:
    """Return (kind, label_text) for an offer's current stock."""
    if on_hand >= 4:
        return "in_stock", "%d in stock" % on_hand
    if on_hand >= 1:
        return "low", "Low stock: %d left" % on_hand
    if incoming > 0:
        return "arriving", "Arrives in %d day%s" % (arrival_days, "" if arrival_days == 1 else "s")
    return "out", "Out of stock"


def is_stale(updated_at: datetime | None, now: datetime | None = None, stale_days: int = 2) -> bool:
    if updated_at is None:
        return True
    now = now or utcnow()
    ts = updated_at if updated_at.tzinfo is not None else updated_at.replace(tzinfo=timezone.utc)
    return (now - ts) > timedelta(days=stale_days)


def dealer_day_window(db, dealer_id: int, day: date) -> tuple[int, int, bool]:
    """Return (open_hour, close_hour, is_closed) respecting DealerHoliday and DealerHour."""
    if db is not None and dealer_id is not None:
        hol = db.query(DealerHoliday).filter_by(dealer_id=dealer_id, date=day).first()
        if hol is not None:
            return OPEN_HOUR, CLOSE_HOUR, True
        dh = db.query(DealerHour).filter_by(dealer_id=dealer_id, weekday=day.weekday()).first()
        if dh is not None:
            return dh.open_hour, dh.close_hour, dh.is_closed
    return OPEN_HOUR, CLOSE_HOUR, day.weekday() == 6


def earliest_date(items: list[dict], today: date, db=None, dealer_id: int | None = None) -> date:
    """Return earliest open workshop date (>= tomorrow) when every item will be in stock."""
    wait = max([i["arrival_days"] for i in items if i["qty"] > i["on_hand"]], default=0)
    day = today + timedelta(days=max(wait, 1))
    for _ in range(60):
        _, _, is_closed = dealer_day_window(db, dealer_id, day)
        if not is_closed:
            return day
        day += timedelta(days=1)
    return day


def working_days(start: date, n: int = 7, db=None, dealer_id: int | None = None) -> list[date]:
    """Return the next n open workshop days starting from start."""
    days, day = [], start
    for _ in range(90):
        if len(days) >= n:
            break
        _, _, is_closed = dealer_day_window(db, dealer_id, day)
        if not is_closed:
            days.append(day)
        day += timedelta(days=1)
    return days


def _lock_offers(db, dealer_id: int, offer_ids: list[int]) -> dict[int, PartOffer]:
    """Lock offer rows in deterministic ascending id order to prevent deadlocks."""
    sorted_ids = sorted(set(offer_ids))
    q = (
        db.query(PartOffer)
        .filter(
            PartOffer.dealer_id == dealer_id,
            PartOffer.id.in_(sorted_ids),
            PartOffer.tier.in_(SUPPORTED_TIERS),
        )
        .order_by(PartOffer.id)
    )
    if db.bind is not None and db.bind.dialect.name in ("mysql", "postgresql"):
        q = q.with_for_update()
    offers = q.all()
    return {o.id: o for o in offers}


def load_items(db, dealer_id: int, lines: list[dict]) -> list[dict]:
    """Load current PartOffer + Part details for basket lines."""
    items = []
    for ln in lines:
        offer = (
            db.query(PartOffer)
            .filter(
                PartOffer.id == ln["offer_id"],
                PartOffer.dealer_id == dealer_id,
                PartOffer.tier.in_(SUPPORTED_TIERS),
            )
            .first()
        )
        if offer is None:
            raise BookingError("That part offer is not stocked at this dealer.")
        part = offer.part
        items.append(
            {
                "offer_id": offer.id,
                "part_id": part.id,
                "part_no": part.part_no,
                "name": part.name,
                "tier": offer.tier,
                "price_paise": offer.price_paise,
                "labour_paise": part.labour_paise,
                "on_hand": offer.on_hand,
                "incoming": offer.incoming,
                "arrival_days": offer.arrival_days,
                "updated_at": offer.updated_at,
                "qty": int(ln["qty"]),
            }
        )
    return items


def check_items(items: list[dict]) -> None:
    """Validate quantities against available stock."""
    for it in items:
        if it["qty"] < 1:
            raise BookingError("Quantity must be at least 1.")
        if it["on_hand"] + it["incoming"] < it["qty"]:
            raise BookingError("Not enough stock for %s (%s)." % (it["name"], it["tier"].upper()))


def busy_set(db, dealer_id: int, day: date) -> set[tuple[int, int]]:
    rows = db.query(BayHour).filter_by(dealer_id=dealer_id, date=day).all()
    return {(r.bay, r.hour) for r in rows}


def find_bay(busy: set[tuple[int, int]], bays: int, start: int, hours: int = SLOT_HOURS) -> int | None:
    for bay in range(1, bays + 1):
        if all((bay, h) not in busy for h in range(start, start + hours)):
            return bay
    return None


def free_starts(db, dealer_id: int, day: date, hours: int = SLOT_HOURS) -> list[int]:
    dealer = db.query(Dealer).filter_by(id=dealer_id).first()
    if dealer is None:
        raise BookingError("Unknown dealer.")
    open_h, close_h, is_closed = dealer_day_window(db, dealer_id, day)
    if is_closed:
        return []
    busy = busy_set(db, dealer_id, day)
    return [
        h
        for h in range(open_h, close_h - hours + 1)
        if find_bay(busy, dealer.bays, h, hours) is not None
    ]


def book(
    db,
    dealer_id: int,
    owner_id: int,
    lines: list[dict],
    customer_name: str | None,
    day: date,
    start_hour: int | None,
    vehicle_id: int | None = None,
    today: date | None = None,
) -> Booking:
    """Atomically lock offers, validate stock/date/bay, reserve stock holds, and create booking."""
    today = today or date.today()
    customer_name = (customer_name or "").strip()
    if not lines:
        raise BookingError("Your basket is empty.")
    if not customer_name:
        raise BookingError("Please enter your name.")
    if start_hour is None:
        raise BookingError("Please pick a fitting slot.")

    # On SQLite, take an immediate write lock before reading offers
    is_sqlite = db.bind is not None and db.bind.dialect.name == "sqlite"
    if is_sqlite and not db.in_transaction():
        db.execute(text("BEGIN IMMEDIATE"))

    try:
        offer_ids = [int(ln["offer_id"]) for ln in lines]
        locked = _lock_offers(db, dealer_id, offer_ids)
        items = []
        for ln in lines:
            oid = int(ln["offer_id"])
            offer = locked.get(oid)
            if offer is None:
                raise BookingError("That part offer is not stocked at this dealer.")
            items.append(
                {
                    "offer": offer,
                    "offer_id": offer.id,
                    "part_id": offer.part_id,
                    "name": offer.part.name,
                    "tier": offer.tier,
                    "price_paise": offer.price_paise,
                    "labour_paise": offer.part.labour_paise,
                    "on_hand": offer.on_hand,
                    "incoming": offer.incoming,
                    "arrival_days": offer.arrival_days,
                    "qty": int(ln["qty"]),
                }
            )

        check_items(items)

        min_day = earliest_date(items, today, db=db, dealer_id=dealer_id)
        open_h, close_h, is_closed = dealer_day_window(db, dealer_id, day)
        if is_closed or day < min_day:
            raise BookingError("That date is not available for these parts.")

        hours = SLOT_HOURS
        if start_hour < open_h or start_hour + hours > close_h:
            raise BookingError("That start time does not fit the workshop hours.")

        dealer = db.query(Dealer).filter_by(id=dealer_id).first()
        if dealer is None:
            raise BookingError("Unknown dealer.")
        bay = find_bay(busy_set(db, dealer_id, day), dealer.bays, start_hour, hours)
        if bay is None:
            raise BookingError("That time was just taken. Please pick another slot.")

        bk = Booking(
            dealer_id=dealer_id,
            owner_id=owner_id,
            vehicle_id=vehicle_id,
            customer_name=customer_name,
            date=day,
            start_hour=start_hour,
            hours=hours,
            status="requested",
        )
        db.add(bk)
        db.flush()

        for it in items:
            offer = it["offer"]
            from_hand = min(it["qty"], offer.on_hand)
            from_inc = it["qty"] - from_hand
            offer.on_hand -= from_hand
            offer.incoming -= from_inc
            db.add(
                Hold(
                    booking_id=bk.id,
                    offer_id=offer.id,
                    qty=it["qty"],
                    price_paise=offer.price_paise,
                    labour_paise=it["labour_paise"],
                    from_on_hand=from_hand,
                    from_incoming=from_inc,
                )
            )

        for h in range(start_hour, start_hour + hours):
            db.add(
                BayHour(
                    dealer_id=dealer_id,
                    bay=bay,
                    date=day,
                    hour=h,
                    booking_id=bk.id,
                )
            )

        db.add(
            StatusHistory(
                booking_id=bk.id,
                from_status=None,
                to_status="requested",
                changed_by=owner_id,
                note="Booking requested by owner; stock hold placed.",
            )
        )
        notify.send_notification(
            db,
            owner_id,
            f"Booking #PP-{bk.id:04d} requested at {dealer.name} for {day.isoformat()} at {start_hour:02d}:00.",
            booking_id=bk.id,
        )
        db.commit()
        return bk
    except IntegrityError as exc:
        db.rollback()
        raise BookingError("That time was just taken. Please pick another slot.") from exc
    except Exception:
        db.rollback()
        raise


def transition_booking(
    db,
    booking_id: int,
    to_status: str,
    actor: User,
    note: str | None = None,
    fee_bps: int = 200,
    hold_hours: int = 48,
) -> Booking:
    """Apply an allowed booking state transition with hold/bay/fee side effects."""
    bk = db.query(Booking).filter_by(id=booking_id).first()
    if bk is None:
        raise BookingError("Booking not found.")

    if actor.role == "dealer_staff" and actor.dealer_id != bk.dealer_id:
        raise BookingError("You do not have access to bookings at another dealership.")
    if actor.role == "owner" and (actor.id != bk.owner_id or to_status != "cancelled"):
        raise BookingError("Owners may only cancel their own bookings.")

    from_status = bk.status
    if to_status not in ALLOWED_TRANSITIONS.get(from_status, set()):
        raise BookingError(f"Cannot transition booking from '{from_status}' to '{to_status}'.")

    now = utcnow()
    bk.status = to_status

    if to_status == "confirmed":
        bk.hold_expires_at = now + timedelta(hours=hold_hours)
        notify.send_notification(
            db,
            bk.owner_id,
            f"Booking #PP-{bk.id:04d} confirmed by {bk.dealer.name}. Parts held for {hold_hours}h.",
            booking_id=bk.id,
        )
    elif to_status == "parts_ready":
        notify.send_notification(
            db,
            bk.owner_id,
            f"Parts are ready and set aside for booking #PP-{bk.id:04d} at {bk.dealer.name}.",
            booking_id=bk.id,
        )
    elif to_status == "completed":
        for hold in bk.holds:
            if hold.consumed_at is None:
                hold.consumed_at = now
        billing.record_completion_fee(db, bk, fee_bps=fee_bps)
        notify.send_notification(
            db,
            bk.owner_id,
            f"Booking #PP-{bk.id:04d} marked completed. Thank you for visiting {bk.dealer.name}.",
            booking_id=bk.id,
        )
    elif to_status in ("cancelled", "no_show"):
        offer_ids = [h.offer_id for h in bk.holds if h.released_at is None]
        locked = _lock_offers(db, bk.dealer_id, offer_ids) if offer_ids else {}
        for hold in bk.holds:
            if hold.released_at is None:
                offer = locked.get(hold.offer_id) or hold.offer
                offer.on_hand += hold.from_on_hand
                offer.incoming += hold.from_incoming
                hold.released_at = now
        db.query(BayHour).filter_by(booking_id=bk.id).delete()
        notify.send_notification(
            db,
            bk.owner_id,
            f"Booking #PP-{bk.id:04d} marked {to_status.replace('_', ' ')}. Stock hold released.",
            booking_id=bk.id,
        )

    db.add(
        StatusHistory(
            booking_id=bk.id,
            from_status=from_status,
            to_status=to_status,
            changed_by=actor.id,
            note=note,
        )
    )
    db.commit()
    return bk


def reschedule_booking(
    db,
    booking_id: int,
    new_day: date,
    new_start_hour: int,
    actor: User,
    today: date | None = None,
) -> Booking:
    """Move an active booking to a new valid stock-aware date and free bay slot."""
    today = today or date.today()
    bk = db.query(Booking).filter_by(id=booking_id).first()
    if bk is None:
        raise BookingError("Booking not found.")
    if actor.role == "owner" and actor.id != bk.owner_id:
        raise BookingError("You cannot reschedule another owner's booking.")
    if actor.role == "dealer_staff" and actor.dealer_id != bk.dealer_id:
        raise BookingError("You cannot reschedule another dealer's booking.")
    if bk.status not in ("requested", "confirmed", "parts_ready"):
        raise BookingError("Completed or closed bookings cannot be rescheduled.")

    items = [
        {
            "qty": h.qty,
            "on_hand": h.qty if h.from_incoming == 0 else h.from_on_hand,
            "arrival_days": h.offer.arrival_days,
        }
        for h in bk.holds
    ]
    min_day = earliest_date(items, today, db=db, dealer_id=bk.dealer_id)
    open_h, close_h, is_closed = dealer_day_window(db, bk.dealer_id, new_day)
    if is_closed or new_day < min_day:
        raise BookingError("Selected date is earlier than part arrival or workshop is closed.")
    if new_start_hour < open_h or new_start_hour + bk.hours > close_h:
        raise BookingError("Selected time is outside workshop hours.")

    db.query(BayHour).filter_by(booking_id=bk.id).delete()
    db.flush()
    bay = find_bay(busy_set(db, bk.dealer_id, new_day), bk.dealer.bays, new_start_hour, bk.hours)
    if bay is None:
        db.rollback()
        raise BookingError("That time slot is full. Please pick another slot.")

    old_slot = f"{bk.date.isoformat()} {bk.start_hour:02d}:00"
    bk.date = new_day
    bk.start_hour = new_start_hour
    bk.delay_note = None
    for h in range(new_start_hour, new_start_hour + bk.hours):
        db.add(
            BayHour(
                dealer_id=bk.dealer_id,
                bay=bay,
                date=new_day,
                hour=h,
                booking_id=bk.id,
            )
        )
    db.add(
        StatusHistory(
            booking_id=bk.id,
            from_status=bk.status,
            to_status=bk.status,
            changed_by=actor.id,
            note=f"Rescheduled from {old_slot} to {new_day.isoformat()} {new_start_hour:02d}:00.",
        )
    )
    notify.send_notification(
        db,
        bk.owner_id,
        f"Booking #PP-{bk.id:04d} rescheduled to {new_day.isoformat()} at {new_start_hour:02d}:00.",
        booking_id=bk.id,
    )
    db.commit()
    return bk


def report_offer_delay(
    db,
    offer_id: int,
    new_arrival_days: int,
    actor: User,
    today: date | None = None,
) -> list[Booking]:
    """Update arrival_days on an offer and notify active bookings affected by the delay."""
    today = today or date.today()
    offer = db.query(PartOffer).filter_by(id=offer_id).first()
    if offer is None:
        raise BookingError("Part offer not found.")
    if actor.role == "dealer_staff" and actor.dealer_id != offer.dealer_id:
        raise BookingError("You cannot update another dealership's offer.")

    offer.arrival_days = max(0, int(new_arrival_days))
    offer.updated_at = utcnow()
    new_earliest = earliest_date(
        [{"qty": 1, "on_hand": 0, "arrival_days": offer.arrival_days}],
        today,
        db=db,
        dealer_id=offer.dealer_id,
    )

    affected = []
    active_holds = (
        db.query(Hold)
        .join(Booking)
        .filter(
            Hold.offer_id == offer.id,
            Hold.released_at.is_(None),
            Hold.from_incoming > 0,
            Booking.status.in_(["requested", "confirmed", "parts_ready"]),
        )
        .all()
    )
    for hold in active_holds:
        bk = hold.booking
        if bk.date < new_earliest:
            bk.delay_note = (
                f"{offer.part.name} delayed (arrives in {offer.arrival_days} days; "
                f"new earliest date {new_earliest.isoformat()}). Reschedule or cancel for free."
            )
            notify.send_notification(db, bk.owner_id, bk.delay_note, booking_id=bk.id)
            affected.append(bk)

    db.commit()
    return affected
