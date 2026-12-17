from datetime import date
import json
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app import app_today
from app.models import (
    AuditLog,
    BayHour,
    Booking,
    Car,
    Consent,
    Dealer,
    DealerAccessRequest,
    DealerHour,
    DealerHoliday,
    Fee,
    Fitment,
    Hold,
    Invoice,
    Notification,
    OtpChallenge,
    Part,
    PartOffer,
    StatusHistory,
    Subscription,
    User,
    utcnow,
)
from app.security import get_current_user, role_required
from app.services import billing
from app.services.otp import OtpError, normalize_phone
from app.services.subscriptions import MONTHLY_PRICE_INR, PACKAGE_MONTHS, add_months

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _actor_id() -> int | None:
    actor = get_current_user()
    return actor.id if actor else None


@bp.get("/")
@role_required("admin")
def dashboard():
    dealers = g.db.query(Dealer).order_by(Dealer.id).all()
    dealer_requests = (
        g.db.query(DealerAccessRequest)
        .filter_by(status="pending")
        .order_by(DealerAccessRequest.created_at)
        .all()
    )
    staff = g.db.query(User).filter(User.role == "dealer_staff").order_by(User.id).all()
    cars = g.db.query(Car).order_by(Car.id).all()
    parts = g.db.query(Part).order_by(Part.category, Part.name).all()
    audits = g.db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(25).all()
    subscriptions = g.db.query(Subscription).order_by(Subscription.id.desc()).all()
    fees = g.db.query(Fee).order_by(Fee.created_at.desc()).limit(25).all()
    invoices = g.db.query(Invoice).order_by(Invoice.month.desc(), Invoice.dealer_id).all()
    current_month = app_today().strftime("%Y-%m")
    return render_template(
        "admin/dashboard.html",
        dealers=dealers,
        dealer_requests=dealer_requests,
        staff=staff,
        cars=cars,
        parts=parts,
        audits=audits,
        subscriptions=subscriptions,
        fees=fees,
        invoices=invoices,
        current_month=current_month,
    )


@bp.post("/dealers")
@role_required("admin")
def create_dealer():
    name = (request.form.get("name") or "").strip()
    area = (request.form.get("area") or "").strip()
    city = (request.form.get("city") or "").strip()
    state = (request.form.get("state") or "").strip()
    bays = max(1, request.form.get("bays", 2, type=int))
    staff_phone = (request.form.get("staff_phone") or "").strip()
    staff_name = (request.form.get("staff_name") or "").strip()
    monthly_inr = max(0, request.form.get("monthly_inr", 4999, type=int))
    subscription_months = request.form.get("subscription_months", 1, type=int)

    if not name or not area or not city or not state:
        flash("Dealer name, area, city, and state are required.")
        return redirect(url_for("admin.dashboard"))
    if subscription_months not in PACKAGE_MONTHS:
        flash("Choose one of the available subscription packages.")
        return redirect(url_for("admin.dashboard"))

    dealer = Dealer(name=name, area=area, city=city, state=state, bays=bays, is_active=True)
    g.db.add(dealer)
    g.db.flush()

    for wd in range(7):
        g.db.add(
            DealerHour(dealer_id=dealer.id, weekday=wd, open_hour=9, close_hour=17, is_closed=(wd == 6))
        )
    g.db.add(
        Subscription(
            dealer_id=dealer.id,
            plan_name=f"{subscription_months}-month package",
            monthly_paise=monthly_inr * 100,
            duration_months=subscription_months,
            starts_on=app_today(),
            ends_on=add_months(app_today(), subscription_months),
            active=True,
        )
    )

    if staff_phone:
        try:
            norm = normalize_phone(staff_phone)
            if not g.db.query(User).filter_by(phone=norm).first():
                g.db.add(
                    User(
                        phone=norm,
                        name=staff_name or f"{area} Advisor",
                        role="dealer_staff",
                        dealer_id=dealer.id,
                    )
                )
        except OtpError as e:
            flash(f"Dealer created, but staff phone invalid: {e}")

    g.db.add(
        AuditLog(
            actor_id=_actor_id(),
            action="dealer_onboarded",
            target_type="dealer",
            target_id=str(dealer.id),
            details=json.dumps({"name": name, "area": area, "city": city, "state": state, "bays": bays}),
        )
    )
    g.db.commit()
    flash(f"Onboarded {name} ({city}, {state}; {bays} bays).")
    return redirect(url_for("admin.dashboard"))


@bp.post("/dealers/<int:dealer_id>/location")
@role_required("admin")
def update_dealer_location(dealer_id: int):
    dealer = g.db.query(Dealer).filter_by(id=dealer_id).first()
    if dealer is None:
        return "Dealer not found.", 404

    area = (request.form.get("area") or "").strip()
    city = (request.form.get("city") or "").strip()
    state = (request.form.get("state") or "").strip()
    if not area or not city or not state:
        flash("Area, city, and state are required to save a dealership location.")
        return redirect(url_for("admin.dashboard"))
    if len(area) > 100 or len(city) > 100 or len(state) > 100:
        flash("Area, city, and state must be 100 characters or fewer.")
        return redirect(url_for("admin.dashboard"))

    dealer.area = area
    dealer.city = city
    dealer.state = state
    g.db.add(
        AuditLog(
            actor_id=_actor_id(),
            action="dealer_location_updated",
            target_type="dealer",
            target_id=str(dealer.id),
            details=json.dumps({"area": area, "city": city, "state": state}),
        )
    )
    g.db.commit()
    flash(f"Saved location for {dealer.name}.")
    return redirect(url_for("admin.dashboard"))


@bp.post("/dealer-requests/<int:request_id>/approve")
@role_required("admin")
def approve_dealer_request(request_id: int):
    access_request = g.db.query(DealerAccessRequest).filter_by(id=request_id).first()
    if access_request is None:
        return "Dealer request not found.", 404
    if access_request.status != "pending":
        flash("That dealer request has already been reviewed.")
        return redirect(url_for("admin.dashboard"))

    phone = normalize_phone(access_request.contact_phone)
    if g.db.query(User).filter_by(phone=phone).first():
        flash("That contact number is already linked to an account; update the request before approving.")
        return redirect(url_for("admin.dashboard"))

    subscription_months = access_request.subscription_months or 1
    if subscription_months not in PACKAGE_MONTHS:
        flash("This access request has an invalid subscription package; update or reject it.")
        return redirect(url_for("admin.dashboard"))

    dealer = Dealer(
        name=access_request.dealer_name,
        area=access_request.area,
        city=access_request.city,
        state=access_request.state,
        bays=2,
        is_active=True,
    )
    g.db.add(dealer)
    g.db.flush()
    for weekday in range(7):
        g.db.add(
            DealerHour(
                dealer_id=dealer.id,
                weekday=weekday,
                open_hour=9,
                close_hour=17,
                is_closed=(weekday == 6),
            )
        )
    g.db.add(
        Subscription(
            dealer_id=dealer.id,
            plan_name=f"{subscription_months}-month package",
            monthly_paise=MONTHLY_PRICE_INR * 100,
            duration_months=subscription_months,
            starts_on=app_today(),
            ends_on=add_months(app_today(), subscription_months),
            active=True,
        )
    )
    g.db.add(
        User(
            phone=phone,
            name=access_request.contact_name,
            role="dealer_staff",
            dealer_id=dealer.id,
        )
    )
    access_request.status = "approved"
    access_request.reviewed_at = utcnow()
    g.db.add(
        AuditLog(
            actor_id=_actor_id(),
            action="dealer_access_approved",
            target_type="dealer",
            target_id=str(dealer.id),
            details=json.dumps(
                {"name": dealer.name, "area": dealer.area, "city": dealer.city, "state": dealer.state}
            ),
        )
    )
    g.db.commit()
    flash(f"Approved {dealer.name}; staff can now sign in through the dealer portal.")
    return redirect(url_for("admin.dashboard"))


@bp.post("/dealer-requests/<int:request_id>/reject")
@role_required("admin")
def reject_dealer_request(request_id: int):
    access_request = g.db.query(DealerAccessRequest).filter_by(id=request_id).first()
    if access_request is None:
        return "Dealer request not found.", 404
    if access_request.status != "pending":
        flash("That dealer request has already been reviewed.")
        return redirect(url_for("admin.dashboard"))

    access_request.status = "rejected"
    access_request.reviewed_at = utcnow()
    g.db.add(
        AuditLog(
            actor_id=_actor_id(),
            action="dealer_access_rejected",
            target_type="dealer_access_request",
            target_id=str(access_request.id),
        )
    )
    g.db.commit()
    flash(f"Rejected access request from {access_request.dealer_name}.")
    return redirect(url_for("admin.dashboard"))


@bp.post("/dealers/<int:dealer_id>/active")
@role_required("admin")
def set_dealer_active(dealer_id: int):
    dealer = g.db.query(Dealer).filter_by(id=dealer_id).first()
    if dealer is None:
        return "Dealer not found.", 404
    is_active = request.form.get("is_active") == "1"
    dealer.is_active = is_active
    g.db.add(
        AuditLog(
            actor_id=_actor_id(),
            action="dealer_activated" if is_active else "dealer_deactivated",
            target_type="dealer",
            target_id=str(dealer.id),
        )
    )
    g.db.commit()
    flash(f"{dealer.name} is now {'active' if is_active else 'inactive'}.")
    return redirect(url_for("admin.dashboard"))


@bp.post("/dealers/<int:dealer_id>/subscription")
@role_required("admin")
def set_dealer_subscription(dealer_id: int):
    dealer = g.db.query(Dealer).filter_by(id=dealer_id).first()
    if dealer is None:
        return "Dealer not found.", 404
    duration_months = request.form.get("subscription_months", type=int)
    if duration_months not in PACKAGE_MONTHS:
        flash("Choose one of the available subscription packages.")
        return redirect(url_for("admin.dashboard"))

    start_date = app_today()
    for subscription in g.db.query(Subscription).filter_by(dealer_id=dealer.id, active=True).all():
        subscription.active = False
    g.db.add(
        Subscription(
            dealer_id=dealer.id,
            plan_name=f"{duration_months}-month package",
            monthly_paise=MONTHLY_PRICE_INR * 100,
            duration_months=duration_months,
            starts_on=start_date,
            ends_on=add_months(start_date, duration_months),
            active=True,
        )
    )
    g.db.add(
        AuditLog(
            actor_id=_actor_id(),
            action="dealer_subscription_started",
            target_type="dealer",
            target_id=str(dealer.id),
            details=json.dumps({"duration_months": duration_months}),
        )
    )
    g.db.commit()
    flash(f"Started a {duration_months}-month subscription for {dealer.name}.")
    return redirect(url_for("admin.dashboard"))


@bp.post("/dealers/<int:dealer_id>/remove")
@role_required("admin")
def remove_dealer(dealer_id: int):
    dealer = g.db.query(Dealer).filter_by(id=dealer_id).first()
    if dealer is None:
        return "Dealer not found.", 404
    dealer_name = dealer.name
    if request.form.get("confirm_name", "").strip() != dealer.name:
        flash("Type the exact dealership name to confirm permanent removal.")
        return redirect(url_for("admin.dashboard"))

    staff = g.db.query(User).filter_by(dealer_id=dealer.id, role="dealer_staff").all()
    staff_ids = [user.id for user in staff]
    staff_phones = [user.phone for user in staff]
    if staff_ids and (
        g.db.query(Booking)
        .filter(Booking.owner_id.in_(staff_ids), Booking.dealer_id != dealer.id)
        .first()
    ):
        flash(
            "Cannot remove this dealership yet: a staff account also owns bookings at another "
            "dealership. Resolve those bookings first."
        )
        return redirect(url_for("admin.dashboard"))
    booking_ids = [
        row[0] for row in g.db.query(Booking.id).filter_by(dealer_id=dealer.id).all()
    ]
    offer_ids = [
        row[0] for row in g.db.query(PartOffer.id).filter_by(dealer_id=dealer.id).all()
    ]

    if booking_ids:
        g.db.query(Hold).filter(Hold.booking_id.in_(booking_ids)).delete(synchronize_session=False)
        g.db.query(BayHour).filter(BayHour.booking_id.in_(booking_ids)).delete(synchronize_session=False)
        g.db.query(StatusHistory).filter(StatusHistory.booking_id.in_(booking_ids)).delete(
            synchronize_session=False
        )
        g.db.query(Fee).filter(Fee.booking_id.in_(booking_ids)).delete(synchronize_session=False)
        g.db.query(Notification).filter(Notification.booking_id.in_(booking_ids)).delete(
            synchronize_session=False
        )
        g.db.query(Booking).filter(Booking.id.in_(booking_ids)).delete(synchronize_session=False)

    if offer_ids:
        g.db.query(Hold).filter(Hold.offer_id.in_(offer_ids)).delete(synchronize_session=False)
        g.db.query(AuditLog).filter(
            AuditLog.target_type == "part_offer",
            AuditLog.target_id.in_([str(offer_id) for offer_id in offer_ids]),
        ).delete(synchronize_session=False)

    if staff_ids:
        g.db.query(StatusHistory).filter(StatusHistory.changed_by.in_(staff_ids)).update(
            {StatusHistory.changed_by: None}, synchronize_session=False
        )
        g.db.query(Notification).filter(Notification.user_id.in_(staff_ids)).delete(
            synchronize_session=False
        )
        g.db.query(Consent).filter(Consent.user_id.in_(staff_ids)).delete(synchronize_session=False)
        g.db.query(AuditLog).filter(AuditLog.actor_id.in_(staff_ids)).delete(synchronize_session=False)
    if staff_phones:
        g.db.query(OtpChallenge).filter(OtpChallenge.phone.in_(staff_phones)).delete(
            synchronize_session=False
        )

    if booking_ids:
        g.db.query(AuditLog).filter(
            AuditLog.target_type == "booking",
            AuditLog.target_id.in_([str(booking_id) for booking_id in booking_ids]),
        ).delete(synchronize_session=False)

    g.db.query(BayHour).filter_by(dealer_id=dealer.id).delete(synchronize_session=False)
    g.db.query(DealerHour).filter_by(dealer_id=dealer.id).delete(synchronize_session=False)
    g.db.query(DealerHoliday).filter_by(dealer_id=dealer.id).delete(synchronize_session=False)
    g.db.query(Fee).filter_by(dealer_id=dealer.id).delete(synchronize_session=False)
    g.db.query(Invoice).filter_by(dealer_id=dealer.id).delete(synchronize_session=False)
    g.db.query(Subscription).filter_by(dealer_id=dealer.id).delete(synchronize_session=False)
    g.db.query(PartOffer).filter_by(dealer_id=dealer.id).delete(synchronize_session=False)
    g.db.query(DealerAccessRequest).filter_by(
        dealer_name=dealer.name,
        area=dealer.area,
        city=dealer.city,
        state=dealer.state,
    ).delete(synchronize_session=False)
    g.db.query(AuditLog).filter(
        AuditLog.target_type == "dealer",
        AuditLog.target_id == str(dealer.id),
    ).delete(synchronize_session=False)

    for user in staff:
        g.db.delete(user)
    g.db.delete(dealer)
    g.db.commit()
    flash(f"Permanently removed {dealer_name} and its dealership records.")
    return redirect(url_for("admin.dashboard"))


@bp.post("/parts")
@role_required("admin")
def create_part():
    part_no = (request.form.get("part_no") or "").strip().upper()
    name = (request.form.get("name") or "").strip()
    category = (request.form.get("category") or "").strip() or "General"
    labour_inr = max(0, request.form.get("labour_inr", 0, type=int))
    car_ids = request.form.getlist("car_ids", type=int)

    if not part_no or not name:
        flash("Part number and name are required.")
        return redirect(url_for("admin.dashboard"))
    if g.db.query(Part).filter_by(part_no=part_no).first():
        flash(f"Part {part_no} already exists.")
        return redirect(url_for("admin.dashboard"))

    part = Part(part_no=part_no, name=name, category=category, labour_paise=labour_inr * 100)
    g.db.add(part)
    g.db.flush()
    for cid in car_ids:
        g.db.add(Fitment(car_id=cid, part_id=part.id))

    g.db.add(
        AuditLog(
            actor_id=_actor_id(),
            action="catalogue_part_added",
            target_type="part",
            target_id=str(part.id),
            details=json.dumps({"part_no": part_no, "name": name, "car_ids": car_ids}),
        )
    )
    g.db.commit()
    flash(f"Added part {part_no} · {name}.")
    return redirect(url_for("admin.dashboard"))


@bp.post("/billing/invoice")
@role_required("admin")
def generate_invoice():
    dealer_id = request.form.get("dealer_id", type=int)
    month = (request.form.get("month") or app_today().strftime("%Y-%m")).strip()
    dealer = g.db.query(Dealer).filter_by(id=dealer_id).first()
    if dealer is None:
        flash("Dealer not found.")
        return redirect(url_for("admin.dashboard"))

    inv = billing.generate_monthly_invoice(g.db, dealer_id, month)
    g.db.add(
        AuditLog(
            actor_id=_actor_id(),
            action="invoice_generated",
            target_type="dealer",
            target_id=str(dealer_id),
            details=json.dumps({"month": month, "total_paise": inv.total_paise}),
        )
    )
    g.db.commit()
    flash(f"Generated invoice for {dealer.name} ({month}).")
    return redirect(url_for("admin.dashboard"))
