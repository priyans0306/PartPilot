import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from app.models import Consent, OtpChallenge, User, utcnow


class OtpError(Exception):
    """Raised when OTP request or verification fails rate limit or validation."""


def normalize_phone(raw: str) -> str:
    """Normalize an Indian 10-digit mobile number."""
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) != 10:
        raise OtpError("Enter a valid 10-digit mobile number.")
    return digits


def _hash_otp(phone: str, code: str, secret_key: str) -> str:
    msg = f"{phone}:{code}".encode("utf-8")
    return hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def request_otp(
    db,
    raw_phone: str,
    ip_address: str,
    secret_key: str,
    expiry_minutes: int = 5,
    window_minutes: int = 15,
    max_requests: int = 5,
) -> tuple[str, str]:
    """Create a short-lived OTP challenge with per-phone and per-IP rate limiting."""
    phone = normalize_phone(raw_phone)
    now = utcnow()
    cutoff = now - timedelta(minutes=window_minutes)

    recent_phone = (
        db.query(OtpChallenge)
        .filter(OtpChallenge.phone == phone, OtpChallenge.created_at >= cutoff)
        .count()
    )
    recent_ip = (
        db.query(OtpChallenge)
        .filter(OtpChallenge.ip_address == ip_address, OtpChallenge.created_at >= cutoff)
        .count()
    )
    if recent_phone >= max_requests or recent_ip >= max_requests * 2:
        raise OtpError("Too many OTP requests. Please wait a few minutes and try again.")

    code = f"{secrets.randbelow(1000000):06d}"
    challenge = OtpChallenge(
        phone=phone,
        code_hash=_hash_otp(phone, code, secret_key),
        ip_address=ip_address or "127.0.0.1",
        attempts=0,
        expires_at=now + timedelta(minutes=expiry_minutes),
    )
    db.add(challenge)
    db.commit()
    return phone, code


def verify_otp(
    db,
    raw_phone: str,
    code: str,
    secret_key: str,
    name: str | None = None,
    consent_accepted: bool = True,
    max_attempts: int = 5,
) -> User:
    """Verify OTP code, enforce attempt limit and expiry, and return/create User."""
    phone = normalize_phone(raw_phone)
    code = (code or "").strip()
    if not code:
        raise OtpError("Enter the 6-digit verification code.")

    challenge = (
        db.query(OtpChallenge)
        .filter(OtpChallenge.phone == phone, OtpChallenge.consumed_at.is_(None))
        .order_by(OtpChallenge.id.desc())
        .first()
    )
    if challenge is None:
        raise OtpError("Invalid or expired verification code.")

    now = utcnow()
    exp = challenge.expires_at
    exp_utc = exp if exp.tzinfo is not None else exp.replace(tzinfo=timezone.utc)
    if exp_utc < now:
        raise OtpError("Verification code expired. Please request a new one.")

    if challenge.attempts >= max_attempts:
        raise OtpError("Too many failed attempts. Please request a new verification code.")

    expected_hash = _hash_otp(phone, code, secret_key)
    if not hmac.compare_digest(challenge.code_hash, expected_hash):
        challenge.attempts += 1
        db.commit()
        remaining = max(0, max_attempts - challenge.attempts)
        if remaining == 0:
            raise OtpError("Too many failed attempts. Please request a new verification code.")
        raise OtpError(f"Incorrect code. {remaining} attempt(s) remaining.")

    challenge.consumed_at = now
    user = db.query(User).filter_by(phone=phone).first()
    if user is None:
        if not consent_accepted:
            raise OtpError("Please accept the privacy notice to create an account.")
        user = User(phone=phone, name=(name or "").strip() or None, role="owner")
        db.add(user)
        db.flush()
        db.add(Consent(user_id=user.id, purpose="booking_and_account", accepted=True))
    elif name and not user.name:
        user.name = name.strip()

    db.commit()
    return user
