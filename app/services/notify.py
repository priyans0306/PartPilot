from app.models import Notification


def mask_phone(phone: str) -> str:
    """Return masked phone number safe for logs."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) <= 4:
        return "****"
    return "*" * (len(digits) - 4) + digits[-4:]


def send_notification(
    db,
    user_id: int,
    message: str,
    booking_id: int | None = None,
    channel: str = "sms",
) -> Notification:
    """Record an owner notification (never stores OTPs or secrets)."""
    notif = Notification(
        user_id=user_id,
        booking_id=booking_id,
        channel=channel,
        message=message,
    )
    db.add(notif)
    return notif
