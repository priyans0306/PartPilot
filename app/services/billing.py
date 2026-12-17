from sqlalchemy import func
from app.models import Booking, Fee, Invoice, Subscription


def record_completion_fee(db, booking: Booking, fee_bps: int = 200) -> Fee:
    """Idempotently record the per-booking parts fee when a booking completes."""
    existing = db.query(Fee).filter_by(booking_id=booking.id).first()
    if existing is not None:
        return existing
    parts_total = sum(h.price_paise * h.qty for h in booking.holds)
    amount = int(round(parts_total * fee_bps / 10000))
    fee = Fee(
        booking_id=booking.id,
        dealer_id=booking.dealer_id,
        parts_total_paise=parts_total,
        amount_paise=amount,
    )
    db.add(fee)
    return fee


def generate_monthly_invoice(db, dealer_id: int, month: str) -> Invoice:
    """Create or refresh the monthly invoice for a dealer (month format: YYYY-MM)."""
    sub = (
        db.query(Subscription)
        .filter_by(dealer_id=dealer_id, active=True)
        .order_by(Subscription.id.desc())
        .first()
    )
    sub_paise = sub.monthly_paise if sub else 0

    fees_rows = (
        db.query(Fee)
        .filter(Fee.dealer_id == dealer_id)
        .all()
    )
    fees_paise = sum(
        f.amount_paise for f in fees_rows if f.created_at.strftime("%Y-%m") == month
    )
    total_paise = sub_paise + fees_paise

    inv = db.query(Invoice).filter_by(dealer_id=dealer_id, month=month).first()
    if inv is None:
        inv = Invoice(
            dealer_id=dealer_id,
            month=month,
            subscription_paise=sub_paise,
            fees_paise=fees_paise,
            total_paise=total_paise,
            status="issued",
        )
        db.add(inv)
    else:
        inv.subscription_paise = sub_paise
        inv.fees_paise = fees_paise
        inv.total_paise = total_paise
    return inv
