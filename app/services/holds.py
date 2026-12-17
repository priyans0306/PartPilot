from datetime import datetime, timezone

from app.models import SUPPORTED_TIERS, BayHour, Booking, PartOffer, StatusHistory, utcnow
from app.services import booking as booking_svc, notify


def release_expired_holds(db, now: datetime | None = None) -> list[int]:
    """Release holds and bay slots for confirmed/parts_ready bookings past hold_expires_at."""
    now = now or utcnow()
    expired = (
        db.query(Booking)
        .filter(
            Booking.status.in_(["confirmed", "parts_ready"]),
            Booking.hold_expires_at.is_not(None),
        )
        .all()
    )
    released_ids = []
    for bk in expired:
        exp = bk.hold_expires_at
        if exp is None:
            continue
        exp_utc = exp if exp.tzinfo is not None else exp.replace(tzinfo=timezone.utc)
        if exp_utc >= now:
            continue

        for hold in bk.holds:
            if hold.released_at is None:
                hold.offer.on_hand += hold.from_on_hand
                hold.offer.incoming += hold.from_incoming
                hold.released_at = now
        db.query(BayHour).filter_by(booking_id=bk.id).delete()
        from_status = bk.status
        bk.status = "no_show"
        db.add(
            StatusHistory(
                booking_id=bk.id,
                from_status=from_status,
                to_status="no_show",
                changed_by=None,
                note="Hold expired automatically after hold window.",
            )
        )
        notify.send_notification(
            db,
            bk.owner_id,
            f"Hold expired for booking #PP-{bk.id:04d}; stock and bay slot released.",
            booking_id=bk.id,
        )
        released_ids.append(bk.id)

    if released_ids:
        db.commit()
    return released_ids


def find_stale_offers(db, dealer_id: int | None = None, stale_days: int = 2, now: datetime | None = None) -> list[PartOffer]:
    """Return offers whose updated_at exceeds stale_days."""
    q = db.query(PartOffer).filter(PartOffer.tier.in_(SUPPORTED_TIERS))
    if dealer_id is not None:
        q = q.filter(PartOffer.dealer_id == dealer_id)
    offers = q.all()
    now = now or utcnow()
    return [o for o in offers if booking_svc.is_stale(o.updated_at, now=now, stale_days=stale_days)]
