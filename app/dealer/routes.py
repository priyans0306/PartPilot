from datetime import date
import json
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from app import app_today
from app.models import (
    AuditLog,
    BayHour,
    Booking,
    Car,
    Dealer,
    DealerAccessRequest,
    DealerHoliday,
    DealerHour,
    Fitment,
    Part,
    PartOffer,
    Subscription,
    SUPPORTED_TIERS,
    User,
    utcnow,
)
from app.security import get_current_user, role_required
from app.services import booking as booking_svc, csv_import, holds as holds_svc
from app.services.otp import OtpError, normalize_phone
from app.services.subscriptions import MONTHLY_PRICE_INR, PACKAGE_MONTHS

bp = Blueprint("dealer", __name__, url_prefix="/dealer")


@bp.route("/request-access", methods=["GET", "POST"])
def request_access():
    subscription_months = 1
    if request.method == "POST":
        dealer_name = (request.form.get("dealer_name") or "").strip()
        area = (request.form.get("area") or "").strip()
        city = (request.form.get("city") or "").strip()
        state = (request.form.get("state") or "").strip()
        try:
            subscription_months = int(request.form.get("subscription_months", "1"))
        except ValueError:
            subscription_months = 0
        contact_name = (request.form.get("contact_name") or "").strip()
        raw_phone = (request.form.get("contact_phone") or "").strip()
        try:
            phone = normalize_phone(raw_phone)
        except OtpError as exc:
            flash(str(exc))
            return render_template(
                "dealer/access_request.html",
                package_months=PACKAGE_MONTHS,
                monthly_price_inr=MONTHLY_PRICE_INR,
                selected_months=subscription_months,
            )

        if not dealer_name or not area or not city or not state or not contact_name:
            flash("Dealership, area, city, state, and contact name are required.")
            return render_template(
                "dealer/access_request.html",
                package_months=PACKAGE_MONTHS,
                monthly_price_inr=MONTHLY_PRICE_INR,
                selected_months=subscription_months,
            )
        if subscription_months not in PACKAGE_MONTHS:
            flash("Choose one of the available subscription packages.")
            return render_template(
                "dealer/access_request.html",
                package_months=PACKAGE_MONTHS,
                monthly_price_inr=MONTHLY_PRICE_INR,
                selected_months=1,
            )
        if g.db.query(User).filter_by(phone=phone).first():
            flash("That mobile number is already linked to an account.")
            return render_template(
                "dealer/access_request.html",
                package_months=PACKAGE_MONTHS,
                monthly_price_inr=MONTHLY_PRICE_INR,
                selected_months=subscription_months,
            )
        if (
            g.db.query(DealerAccessRequest)
            .filter_by(contact_phone=phone, status="pending")
            .first()
        ):
            flash("A dealership access request for that number is already awaiting review.")
            return render_template(
                "dealer/access_request.html",
                package_months=PACKAGE_MONTHS,
                monthly_price_inr=MONTHLY_PRICE_INR,
                selected_months=subscription_months,
            )

        g.db.add(
            DealerAccessRequest(
                dealer_name=dealer_name,
                area=area,
                city=city,
                state=state,
                subscription_months=subscription_months,
                contact_name=contact_name,
                contact_phone=phone,
            )
        )
        g.db.commit()
        flash("Request submitted. The site owner must approve it before staff access is enabled.")
        return redirect(url_for("dealer.request_access"))

    return render_template(
        "dealer/access_request.html",
        package_months=PACKAGE_MONTHS,
        monthly_price_inr=4999,
        selected_months=subscription_months,
    )


@bp.get("/")
@role_required("dealer_staff")
def dashboard():
    user = get_current_user()
    dealer = g.db.query(Dealer).filter_by(id=user.dealer_id).first()
    subscription = (
        g.db.query(Subscription)
        .filter_by(dealer_id=user.dealer_id, active=True)
        .order_by(Subscription.id.desc())
        .first()
    )
    subscription_days_remaining = (
        (subscription.ends_on - app_today()).days
        if subscription and subscription.ends_on
        else None
    )

    raw_day = request.args.get("date")
    try:
        view_day = date.fromisoformat(raw_day) if raw_day else app_today()
    except ValueError:
        view_day = app_today()

    # All dealer queries strictly filter by user.dealer_id
    bookings = (
        g.db.query(Booking)
        .filter_by(dealer_id=user.dealer_id)
        .order_by(Booking.date.asc(), Booking.start_hour.asc(), Booking.id.desc())
        .all()
    )
    day_bay_hours = (
        g.db.query(BayHour)
        .filter_by(dealer_id=user.dealer_id, date=view_day)
        .all()
    )
    bay_map = {(bh.bay, bh.hour): bh.booking_id for bh in day_bay_hours}
    open_h, close_h, is_closed = booking_svc.dealer_day_window(g.db, user.dealer_id, view_day)

    low_thresh = current_app.config.get("LOW_STOCK_THRESHOLD", 3)
    stale_days = current_app.config.get("STALE_STOCK_DAYS", 2)
    low_stock = (
        g.db.query(PartOffer)
        .filter(
            PartOffer.dealer_id == user.dealer_id,
            PartOffer.on_hand <= low_thresh,
            PartOffer.tier.in_(SUPPORTED_TIERS),
        )
    )
    stale_offers = holds_svc.find_stale_offers(g.db, dealer_id=user.dealer_id, stale_days=stale_days)
    if dealer.brand:
        brand_part_ids = (
            g.db.query(Fitment.part_id)
            .join(Car, Car.id == Fitment.car_id)
            .filter(Car.brand == dealer.brand)
        )
        low_stock = low_stock.filter(PartOffer.part_id.in_(brand_part_ids))
        matching_part_ids = {row[0] for row in brand_part_ids.distinct().all()}
        stale_offers = [offer for offer in stale_offers if offer.part_id in matching_part_ids]
    else:
        low_stock = low_stock.filter(False)
        stale_offers = []
    low_stock = low_stock.order_by(PartOffer.on_hand.asc()).all()

    return render_template(
        "dealer/dashboard.html",
        dealer=dealer,
        subscription=subscription,
        subscription_days_remaining=subscription_days_remaining,
        bookings=bookings,
        view_day=view_day,
        bay_map=bay_map,
        open_h=open_h,
        close_h=close_h,
        is_closed=is_closed,
        low_stock=low_stock,
        stale_offers=stale_offers,
        stale_days=stale_days,
    )


@bp.post("/bookings/<int:booking_id>/status")
@role_required("dealer_staff")
def update_booking_status(booking_id: int):
    user = get_current_user()
    to_status = request.form.get("to_status", "")
    note = (request.form.get("note") or "").strip() or None
    try:
        booking_svc.transition_booking(
            g.db,
            booking_id,
            to_status,
            actor=user,
            note=note,
            fee_bps=current_app.config.get("DEFAULT_FEE_BPS", 200),
            hold_hours=current_app.config.get("HOLD_HOURS", 48),
        )
        flash(f"Booking #PP-{booking_id:04d} updated to {to_status.replace('_', ' ')}.")
    except booking_svc.BookingError as e:
        flash(str(e))
    return redirect(url_for("dealer.dashboard"))


@bp.route("/stock", methods=["GET", "POST"])
@role_required("dealer_staff")
def stock():
    user = get_current_user()
    dealer = g.db.query(Dealer).filter_by(id=user.dealer_id).first()
    brands = [row[0] for row in g.db.query(Car.brand).distinct().order_by(Car.brand).all()]

    if request.method == "POST":
        action = request.form.get("action", "update")
        if action == "brand":
            brand = (request.form.get("brand") or "").strip()
            if brand not in brands:
                flash("Choose a supported vehicle brand.")
                return redirect(url_for("dealer.stock"))
            dealer.brand = brand
            g.db.commit()
            flash(f"Dealership brand set to {brand}.")
            return redirect(url_for("dealer.stock"))

        if action == "add_existing_part":
            if not dealer.brand:
                flash("Select your dealership brand before adding parts.")
                return redirect(url_for("dealer.stock"))

            part_id = request.form.get("part_id", type=int)
            part = (
                g.db.query(Part)
                .join(Fitment, Fitment.part_id == Part.id)
                .join(Car, Car.id == Fitment.car_id)
                .filter(Part.id == part_id, Car.brand == dealer.brand)
                .first()
                if part_id
                else None
            )
            if part is None:
                flash(f"Choose a catalogue part compatible with {dealer.brand}.")
                return redirect(url_for("dealer.stock"))

            tier = (request.form.get("tier") or "").strip().lower()
            if tier not in SUPPORTED_TIERS:
                flash("Choose Genuine OEM or OES.")
                return redirect(url_for("dealer.stock"))
            try:
                price_paise = int(round(float(request.form.get("price_inr", "")) * 100))
                on_hand = int(request.form.get("on_hand", ""))
                incoming = int(request.form.get("incoming", "0"))
                arrival_days = int(request.form.get("arrival_days", "0"))
                if price_paise <= 0 or on_hand < 0 or incoming < 0 or arrival_days < 0:
                    raise ValueError
                if incoming > 0 and arrival_days <= 0:
                    raise ValueError("arrival days must be greater than zero when incoming stock is set.")
            except ValueError as exc:
                flash(f"Invalid part stock input: {exc}")
                return redirect(url_for("dealer.stock"))

            if (
                g.db.query(PartOffer)
                .filter_by(dealer_id=dealer.id, part_id=part.id, tier=tier)
                .first()
            ):
                flash("This part and tier already exist in your stock. Update them in the stock list.")
                return redirect(url_for("dealer.stock"))

            g.db.add(
                PartOffer(
                    dealer_id=dealer.id,
                    part_id=part.id,
                    tier=tier,
                    price_paise=price_paise,
                    on_hand=on_hand,
                    incoming=incoming,
                    arrival_days=arrival_days,
                    updated_at=utcnow(),
                )
            )
            g.db.add(
                AuditLog(
                    actor_id=user.id,
                    action="existing_catalogue_part_stocked",
                    target_type="part",
                    target_id=part.part_no,
                    details=json.dumps({"dealer_id": dealer.id, "tier": tier}),
                )
            )
            g.db.commit()
            flash(f"Added {part.part_no} ({tier.upper()}) to your dealership stock.")
            return redirect(url_for("dealer.stock"))

        if action == "add_part":
            if not dealer.brand:
                flash("Select your dealership brand before adding parts.")
                return redirect(url_for("dealer.stock"))

            part_no = (request.form.get("part_no") or "").strip().upper()
            name = (request.form.get("name") or "").strip()
            category = (request.form.get("category") or "").strip()
            tier = (request.form.get("tier") or "").strip().lower()
            labour_inr = request.form.get("labour_inr", default=0, type=int)
            car_ids = request.form.getlist("car_ids", type=int)
            compatible_cars = (
                g.db.query(Car)
                .filter(Car.id.in_(car_ids), Car.brand == dealer.brand)
                .all()
                if car_ids
                else []
            )
            if not part_no or not name or not category or labour_inr < 0:
                flash("Part number, part name, category, and a non-negative labour amount are required.")
                return redirect(url_for("dealer.stock"))
            if tier not in SUPPORTED_TIERS:
                flash("Choose Genuine OEM or OES.")
                return redirect(url_for("dealer.stock"))
            if not car_ids or len(compatible_cars) != len(set(car_ids)):
                flash(f"Select at least one {dealer.brand} model for the part fitment.")
                return redirect(url_for("dealer.stock"))

            try:
                price_paise = int(round(float(request.form.get("price_inr", "")) * 100))
                on_hand = int(request.form.get("on_hand", ""))
                incoming = int(request.form.get("incoming", "0"))
                arrival_days = int(request.form.get("arrival_days", "0"))
                if price_paise <= 0 or on_hand < 0 or incoming < 0 or arrival_days < 0:
                    raise ValueError
                if incoming > 0 and arrival_days <= 0:
                    raise ValueError("arrival days must be greater than zero when incoming stock is set.")
            except ValueError as exc:
                flash(f"Invalid part stock input: {exc}")
                return redirect(url_for("dealer.stock"))

            part = g.db.query(Part).filter_by(part_no=part_no).first()
            if part is not None:
                existing_offer = (
                    g.db.query(PartOffer)
                    .filter_by(dealer_id=dealer.id, part_id=part.id, tier=tier)
                    .first()
                )
                if existing_offer is not None:
                    flash("This part and tier already exist in your stock. Update them in the stock list.")
                    return redirect(url_for("dealer.stock"))
            else:
                part = Part(
                    part_no=part_no,
                    name=name,
                    category=category,
                    labour_paise=labour_inr * 100,
                )
                g.db.add(part)
                g.db.flush()

            existing_fitments = {
                row[0]
                for row in g.db.query(Fitment.car_id)
                .filter(Fitment.part_id == part.id, Fitment.car_id.in_([car.id for car in compatible_cars]))
                .all()
            }
            for car in compatible_cars:
                if car.id not in existing_fitments:
                    g.db.add(Fitment(car_id=car.id, part_id=part.id))

            offer = PartOffer(
                dealer_id=dealer.id,
                part_id=part.id,
                tier=tier,
                price_paise=price_paise,
                on_hand=on_hand,
                incoming=incoming,
                arrival_days=arrival_days,
                updated_at=utcnow(),
            )
            g.db.add(offer)
            g.db.add(
                AuditLog(
                    actor_id=user.id,
                    action="dealer_catalogue_part_added",
                    target_type="part",
                    target_id=part_no,
                    details=json.dumps(
                        {
                            "dealer_id": dealer.id,
                            "tier": tier,
                            "car_ids": [car.id for car in compatible_cars],
                        }
                    ),
                )
            )
            g.db.commit()
            flash(f"Added {part_no} to the shared catalogue and your {dealer.brand} stock.")
            return redirect(url_for("dealer.stock"))

        offer_id = request.form.get("offer_id", type=int)
        offer = (
            g.db.query(PartOffer)
            .filter_by(id=offer_id, dealer_id=user.dealer_id)
            .filter(PartOffer.tier.in_(SUPPORTED_TIERS))
            .first()
        )
        if offer is None:
            flash("Offer not found for your dealership.")
            return redirect(url_for("dealer.stock"))
        if not dealer.brand or not (
            g.db.query(Fitment)
            .join(Car, Car.id == Fitment.car_id)
            .filter(Fitment.part_id == offer.part_id, Car.brand == dealer.brand)
            .first()
        ):
            flash("That part is not assigned to your dealership brand.")
            return redirect(url_for("dealer.stock"))

        if action == "delay":
            new_days = request.form.get("arrival_days", type=int) or 0
            affected = booking_svc.report_offer_delay(
                g.db, offer.id, new_days, actor=user, today=app_today()
            )
            flash(f"Updated delay on {offer.part.name} ({offer.tier}); notified {len(affected)} booking(s).")
            return redirect(url_for("dealer.stock"))

        try:
            price_inr = float(request.form.get("price_inr", ""))
            on_hand = int(request.form.get("on_hand", ""))
            incoming = int(request.form.get("incoming", "0"))
            arrival_days = int(request.form.get("arrival_days", "0"))
            if price_inr <= 0 or on_hand < 0 or incoming < 0 or arrival_days < 0:
                raise ValueError
            if incoming > 0 and arrival_days <= 0:
                raise ValueError("arrival_days must be > 0 when incoming > 0.")
        except ValueError as e:
            flash(f"Invalid stock input: {e}")
            return redirect(url_for("dealer.stock"))

        offer.price_paise = int(round(price_inr * 100))
        offer.on_hand = on_hand
        offer.incoming = incoming
        offer.arrival_days = arrival_days
        offer.updated_at = utcnow()
        g.db.add(
            AuditLog(
                actor_id=user.id,
                action="manual_stock_update",
                target_type="part_offer",
                target_id=str(offer.id),
                details=json.dumps({"on_hand": on_hand, "incoming": incoming, "price_paise": offer.price_paise}),
            )
        )
        g.db.commit()
        flash(f"Updated {offer.part.name} ({offer.tier.upper()}).")
        return redirect(url_for("dealer.stock"))

    models = (
        g.db.query(Car).filter_by(brand=dealer.brand).order_by(Car.name).all()
        if dealer.brand
        else []
    )
    existing_parts = (
        g.db.query(Part)
        .join(Fitment, Fitment.part_id == Part.id)
        .join(Car, Car.id == Fitment.car_id)
        .filter(Car.brand == dealer.brand)
        .distinct()
        .order_by(Part.part_no)
        .all()
        if dealer.brand
        else []
    )
    offers_query = (
        g.db.query(PartOffer)
        .join(Fitment, Fitment.part_id == PartOffer.part_id)
        .join(Car, Car.id == Fitment.car_id)
        .filter(
            PartOffer.dealer_id == user.dealer_id,
            PartOffer.tier.in_(SUPPORTED_TIERS),
            Car.brand == dealer.brand,
        )
        .distinct()
        .order_by(PartOffer.part_id, PartOffer.tier)
    )
    offers = offers_query.all() if dealer.brand else []
    stale_days = current_app.config.get("STALE_STOCK_DAYS", 2)
    return render_template(
        "dealer/stock.html",
        dealer=dealer,
        brands=brands,
        models=models,
        existing_parts=existing_parts,
        offers=offers,
        stale_days=stale_days,
        is_stale=lambda dt: booking_svc.is_stale(dt, stale_days=stale_days),
    )


@bp.route("/csv", methods=["GET", "POST"])
@role_required("dealer_staff")
def csv_upload():
    user = get_current_user()
    dealer = g.db.query(Dealer).filter_by(id=user.dealer_id).first()
    result = None
    raw_csv_preview = ""

    if request.method == "POST":
        if not dealer.brand:
            flash("Select your dealership brand before importing stock.")
            return redirect(url_for("dealer.stock"))
        confirm_large = request.form.get("confirm_large") == "1"
        if confirm_large and request.form.get("pending_csv"):
            raw_bytes = request.form.get("pending_csv", "").encode("utf-8")
        else:
            f = request.files.get("file")
            if f is None or not f.filename or not f.filename.lower().endswith(".csv"):
                flash("Please choose a valid .csv file.")
                return render_template("dealer/csv_upload.html", dealer=dealer, result=None, raw_csv_preview="")
            raw_bytes = f.read()

        result = csv_import.parse_and_validate_csv(
            g.db,
            user.dealer_id,
            raw_bytes,
            max_bytes=current_app.config.get("MAX_CSV_BYTES", 1024 * 1024),
            brand=dealer.brand,
        )
        if result.ok:
            if result.warnings and not confirm_large:
                raw_csv_preview = raw_bytes.decode("utf-8-sig")
                return render_template(
                    "dealer/csv_upload.html",
                    dealer=dealer,
                    result=result,
                    raw_csv_preview=raw_csv_preview,
                    needs_confirm=True,
                )
            updated = csv_import.apply_csv_rows(g.db, user.dealer_id, result.valid_rows, user.id)
            flash(f"CSV imported cleanly: {updated} offer row(s) updated.")
            return redirect(url_for("dealer.stock"))

    return render_template("dealer/csv_upload.html", dealer=dealer, result=result, raw_csv_preview=raw_csv_preview)


@bp.route("/hours", methods=["GET", "POST"])
@role_required("dealer_staff")
def hours():
    user = get_current_user()
    dealer = g.db.query(Dealer).filter_by(id=user.dealer_id).first()

    if request.method == "POST":
        action = request.form.get("action", "hours")
        if action == "bays":
            bays = max(1, request.form.get("bays", 2, type=int))
            dealer.bays = bays
            g.db.commit()
            flash(f"Workshop bay count updated to {bays}.")
        elif action == "hours":
            for wd in range(7):
                open_h = max(6, min(20, request.form.get(f"open_{wd}", 9, type=int)))
                close_h = max(open_h + 1, min(22, request.form.get(f"close_{wd}", 17, type=int)))
                is_closed = request.form.get(f"closed_{wd}") == "1"
                dh = g.db.query(DealerHour).filter_by(dealer_id=user.dealer_id, weekday=wd).first()
                if dh is None:
                    dh = DealerHour(dealer_id=user.dealer_id, weekday=wd)
                    g.db.add(dh)
                dh.open_hour = open_h
                dh.close_hour = close_h
                dh.is_closed = is_closed
            g.db.commit()
            flash("Weekly workshop hours saved.")
        elif action == "add_holiday":
            try:
                h_day = date.fromisoformat(request.form.get("holiday_date", ""))
                reason = (request.form.get("reason") or "").strip() or "Closed"
                if not g.db.query(DealerHoliday).filter_by(dealer_id=user.dealer_id, date=h_day).first():
                    g.db.add(DealerHoliday(dealer_id=user.dealer_id, date=h_day, reason=reason))
                    g.db.commit()
                    flash(f"Added holiday on {h_day.isoformat()}.")
            except ValueError:
                flash("Enter a valid holiday date.")
        elif action == "del_holiday":
            hid = request.form.get("holiday_id", type=int)
            hol = g.db.query(DealerHoliday).filter_by(id=hid, dealer_id=user.dealer_id).first()
            if hol:
                g.db.delete(hol)
                g.db.commit()
                flash("Holiday removed.")
        return redirect(url_for("dealer.hours"))

    hours_rows = (
        g.db.query(DealerHour)
        .filter_by(dealer_id=user.dealer_id)
        .order_by(DealerHour.weekday)
        .all()
    )
    holidays = (
        g.db.query(DealerHoliday)
        .filter_by(dealer_id=user.dealer_id)
        .order_by(DealerHoliday.date)
        .all()
    )
    weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    return render_template(
        "dealer/hours.html",
        dealer=dealer,
        hours_rows=hours_rows,
        holidays=holidays,
        weekday_names=weekday_names,
    )
