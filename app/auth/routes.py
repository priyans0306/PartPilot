from datetime import datetime, timedelta, timezone
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from app.models import AuditLog, Booking, Consent, Dealer, Notification, OwnerLoginAttempt, User, Vehicle, utcnow
from app.security import get_current_user, login_required
from app.services.otp import OtpError, normalize_phone, request_otp, verify_otp
from app.services.sms import OtpDeliveryError, send_otp

bp = Blueprint("auth", __name__)


def _redirect_for_role(user: User, next_url: str | None = None):
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    if user.role == "dealer_staff":
        return redirect(url_for("dealer.dashboard"))
    if user.role == "admin":
        return redirect(url_for("admin.dashboard"))
    return redirect(url_for("catalogue.home"))


def _deliver_login_otp(phone: str, code: str, expiry_minutes: int) -> None:
    if current_app.config.get("APP_ENV") != "production":
        return

    try:
        send_otp(
            phone,
            code,
            current_app.config["MSG91_AUTH_KEY"],
            current_app.config["MSG91_TEMPLATE_ID"],
            expiry_minutes,
        )
    except OtpDeliveryError as exc:
        current_app.logger.error("MSG91 OTP delivery failed: %s", exc)
        raise OtpError("Could not send a verification code right now. Please try again.") from exc


@bp.route("/auth/login", methods=["GET", "POST"])
def login():
    next_url = request.values.get("next", "")
    step = "phone"
    phone = request.form.get("phone", "")
    demo_otp = None

    if request.method == "POST":
        action = request.form.get("action", "request")
        if action == "request":
            try:
                norm_phone = normalize_phone(phone)
                existing_user = g.db.query(User).filter_by(phone=norm_phone).first()
                if existing_user and existing_user.role != "owner":
                    flash("Please use the sign-in page for your account type.")
                    return render_template(
                        "auth/login.html",
                        step=step,
                        phone=phone,
                        next_url=next_url,
                        demo_otp=demo_otp,
                        demo_users=[],
                    )
                norm_phone, code = request_otp(
                    g.db,
                    phone,
                    request.remote_addr or "127.0.0.1",
                    current_app.config["SECRET_KEY"],
                    expiry_minutes=current_app.config["OTP_EXPIRY_MINUTES"],
                    window_minutes=current_app.config["OTP_RATE_LIMIT_WINDOW_MINUTES"],
                    max_requests=current_app.config["OTP_RATE_LIMIT_MAX_REQUESTS"],
                )
                _deliver_login_otp(
                    norm_phone, code, current_app.config["OTP_EXPIRY_MINUTES"]
                )
                phone = norm_phone
                step = "verify"
                # In development/testing, surface code in UI without logging it
                if current_app.config.get("APP_ENV") in ("development", "testing"):
                    demo_otp = code
                flash("If this mobile number is valid, a 6-digit verification code has been sent.")
            except OtpError as e:
                flash(str(e))
        elif action == "verify":
            step = "verify"
            code = request.form.get("code", "")
            name = request.form.get("name", "")
            consent = request.form.get("consent") == "1"
            try:
                norm_phone = normalize_phone(phone)
                existing_user = g.db.query(User).filter_by(phone=norm_phone).first()
                if existing_user and existing_user.role != "owner":
                    raise OtpError("Please use the sign-in page for your account type.")
                user = verify_otp(
                    g.db,
                    phone,
                    code,
                    current_app.config["SECRET_KEY"],
                    name=name,
                    consent_accepted=consent,
                    max_attempts=current_app.config["OTP_MAX_ATTEMPTS"],
                )
                session["user_id"] = user.id
                return _redirect_for_role(user, next_url)
            except OtpError as e:
                flash(str(e))

    demo_users = []
    if current_app.config.get("APP_ENV") == "testing":
        demo_users = g.db.query(User).order_by(User.id).all()

    return render_template(
        "auth/login.html",
        step=step,
        phone=phone,
        next_url=next_url,
        demo_otp=demo_otp,
        demo_users=demo_users,
    )


@bp.post("/auth/demo-login")
def demo_login():
    if current_app.config.get("APP_ENV") != "testing":
        abort(404)
    uid = request.form.get("user_id", type=int)
    user = g.db.query(User).filter_by(id=uid).first()
    if user is None:
        abort(404)
    session["user_id"] = user.id
    return _redirect_for_role(user, request.form.get("next", ""))


def _active_dealer_staff(phone: str) -> User | None:
    try:
        normalized = normalize_phone(phone)
    except OtpError:
        return None
    user = g.db.query(User).filter_by(phone=normalized, role="dealer_staff").first()
    if user is None or user.dealer_id is None:
        return None
    dealer = g.db.query(Dealer).filter_by(id=user.dealer_id, is_active=True).first()
    return user if dealer is not None else None


@bp.route("/dealer/login", methods=["GET", "POST"])
def dealer_login():
    step = "phone"
    phone = request.form.get("phone", "")
    demo_otp = None

    if request.method == "POST":
        action = request.form.get("action", "request")
        if action == "request":
            staff = _active_dealer_staff(phone)
            if staff is None:
                flash("This mobile number is not linked to an active dealership account.")
            else:
                try:
                    phone, code = request_otp(
                        g.db,
                        phone,
                        request.remote_addr or "127.0.0.1",
                        current_app.config["SECRET_KEY"],
                        expiry_minutes=current_app.config["OTP_EXPIRY_MINUTES"],
                        window_minutes=current_app.config["OTP_RATE_LIMIT_WINDOW_MINUTES"],
                        max_requests=current_app.config["OTP_RATE_LIMIT_MAX_REQUESTS"],
                    )
                    _deliver_login_otp(
                        phone, code, current_app.config["OTP_EXPIRY_MINUTES"]
                    )
                    step = "verify"
                    if current_app.config.get("APP_ENV") in ("development", "testing"):
                        demo_otp = code
                    flash("If this number is linked to an active dealership, a code has been sent.")
                except OtpError as exc:
                    flash(str(exc))
        elif action == "verify":
            step = "verify"
            try:
                staff = _active_dealer_staff(phone)
                if staff is None:
                    raise OtpError("This mobile number is not linked to an active dealership account.")
                user = verify_otp(
                    g.db,
                    phone,
                    request.form.get("code", ""),
                    current_app.config["SECRET_KEY"],
                    max_attempts=current_app.config["OTP_MAX_ATTEMPTS"],
                )
                if user.id != staff.id:
                    raise OtpError("This mobile number is not linked to an active dealership account.")
                session.clear()
                session["user_id"] = user.id
                return redirect(url_for("dealer.dashboard"))
            except OtpError as exc:
                flash(str(exc))

    return render_template(
        "dealer/login.html",
        step=step,
        phone=phone,
        demo_otp=demo_otp,
    )


@bp.route("/admin/login", methods=["GET", "POST"])
def owner_login():
    if session.get("site_owner_authenticated"):
        return redirect(url_for("admin.dashboard"))
    if request.method == "POST":
        password = request.form.get("password", "")
        password_hash = current_app.config.get("OWNER_PASSWORD_HASH", "")
        ip_address = request.remote_addr or "127.0.0.1"
        cutoff = datetime.now(timezone.utc) - timedelta(
            minutes=current_app.config["OWNER_LOGIN_WINDOW_MINUTES"]
        )
        g.db.query(OwnerLoginAttempt).filter(
            OwnerLoginAttempt.attempted_at < cutoff
        ).delete(synchronize_session=False)
        attempts = (
            g.db.query(OwnerLoginAttempt)
            .filter(
                OwnerLoginAttempt.ip_address == ip_address,
                OwnerLoginAttempt.attempted_at >= cutoff,
            )
            .count()
        )
        if attempts >= current_app.config["OWNER_LOGIN_MAX_ATTEMPTS"]:
            flash("Too many failed sign-in attempts. Please wait and try again.")
        elif not password_hash:
            current_app.logger.error("Site owner login is disabled because OWNER_PASSWORD_HASH is unset.")
            flash("Owner access is not configured. Set OWNER_PASSWORD_HASH in .env.")
        elif not check_password_hash(password_hash, password):
            g.db.add(OwnerLoginAttempt(ip_address=ip_address, attempted_at=utcnow()))
            g.db.commit()
            flash("Incorrect password.")
        else:
            g.db.query(OwnerLoginAttempt).filter_by(ip_address=ip_address).delete()
            g.db.commit()
            session.clear()
            session["site_owner_authenticated"] = True
            return redirect(url_for("admin.dashboard"))

    return render_template("auth/owner_login.html")


@bp.post("/auth/logout")
def logout():
    session.pop("site_owner_authenticated", None)
    session.pop("user_id", None)
    session.pop("basket", None)
    return redirect(url_for("catalogue.home"))


@bp.route("/auth/account", methods=["GET", "POST"])
@login_required
def account():
    user = get_current_user()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "update":
            user.name = (request.form.get("name") or "").strip() or None
            g.db.commit()
            flash("Profile updated.")
            return redirect(url_for("auth.account"))
        if action == "delete" and user.role == "owner":
            active = (
                g.db.query(Booking)
                .filter(
                    Booking.owner_id == user.id,
                    Booking.status.in_(["requested", "confirmed", "parts_ready"]),
                )
                .count()
            )
            if active > 0:
                flash("Cancel active bookings before deleting your account.")
                return redirect(url_for("auth.account"))
            # Anonymise PII while preserving accounting/booking integrity
            user.name = "Deleted User"
            user.phone = f"deleted-{user.id}"
            g.db.query(Vehicle).filter_by(owner_id=user.id).delete()
            g.db.query(Notification).filter_by(user_id=user.id).delete()
            g.db.query(Consent).filter_by(user_id=user.id).delete()
            g.db.add(
                AuditLog(
                    actor_id=user.id,
                    action="account_deleted",
                    target_type="user",
                    target_id=str(user.id),
                )
            )
            g.db.commit()
            session.clear()
            flash("Your personal data has been deleted.")
            return redirect(url_for("catalogue.home"))
    consents = g.db.query(Consent).filter_by(user_id=user.id).all()
    return render_template("auth/account.html", user=user, consents=consents)


@bp.get("/privacy")
def privacy():
    return render_template("legal/privacy.html")


@bp.get("/terms")
def terms():
    return render_template("legal/terms.html")
