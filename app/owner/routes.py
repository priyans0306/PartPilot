from datetime import date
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

from app import app_today
from app.models import SUPPORTED_TIERS, Booking, Car, Dealer, Notification, PartOffer, Vehicle
from app.security import get_current_user, login_required
from app.services import booking as booking_svc

bp = Blueprint("owner", __name__)


def _build_slots_context(
    b: dict,
    selected_date: str | None = None,
    selected_hour: int | None = None,
    customer_name: str = "",
):
    items = booking_svc.load_items(g.db, b["dealer_id"], b["lines"])
    booking_svc.check_items(items)
    dealer = g.db.query(Dealer).filter_by(id=b["dealer_id"]).first()
    first = booking_svc.earliest_date(items, app_today(), db=g.db, dealer_id=b["dealer_id"])
    days = [
        (d, booking_svc.free_starts(g.db, b["dealer_id"], d))
        for d in booking_svc.working_days(first, 7, db=g.db, dealer_id=b["dealer_id"])
    ]
    late = [i for i in items if i["qty"] > i["on_hand"]]

    if selected_date is None:
        for d, starts in days:
            if starts:
                selected_date = d.isoformat()
                selected_hour = starts[0]
                break

    user = get_current_user()
    vehicles = (
        g.db.query(Vehicle).filter_by(owner_id=user.id).all()
        if user and user.role == "owner"
        else []
    )
    if not customer_name and user and user.name:
        customer_name = user.name

    return {
        "dealer": dealer,
        "items": items,
        "first": first,
        "days": days,
        "late": late,
        "selected_date": selected_date,
        "selected_hour": selected_hour,
        "customer": customer_name,
        "vehicles": vehicles,
        "selected_vehicle_id": b.get("vehicle_id"),
    }


@bp.post("/basket/add")
def basket_add():
    car_id = request.form.get("car_id", type=int) or 1
    vehicle_id = request.form.get("vehicle_id", type=int)
    location_state = (request.form.get("state") or "").strip()
    location_city = (request.form.get("city") or "").strip()
    offer_id = request.form.get("offer_id", type=int)
    qty = max(1, request.form.get("qty", 1, type=int))

    offer = g.db.query(PartOffer).filter_by(id=offer_id).first()
    if offer is None or offer.tier not in SUPPORTED_TIERS:
        abort(404)

    new_dealer = offer.dealer
    part = offer.part
    available = offer.on_hand + offer.incoming
    if available < 1:
        flash(f"{part.name} ({offer.tier.upper()}) is out of stock at {new_dealer.name}.")
        return redirect(
            url_for("catalogue.parts", car=car_id, state=location_state, city=location_city)
        )

    b = session.get("basket")
    if b and b.get("lines") and b["dealer_id"] != offer.dealer_id and request.form.get("confirm") != "1":
        current_dealer = g.db.query(Dealer).filter_by(id=b["dealer_id"]).first()
        return render_template(
            "owner/switch_dealer.html",
            form=request.form,
            current_dealer=current_dealer,
            new_dealer=new_dealer,
            offer=offer,
            part=part,
            qty=min(qty, available),
            car_id=car_id,
        )

    if not b or b["dealer_id"] != offer.dealer_id:
        b = {"car_id": car_id, "vehicle_id": vehicle_id, "dealer_id": offer.dealer_id, "lines": []}
    else:
        b["car_id"] = car_id
        if vehicle_id:
            b["vehicle_id"] = vehicle_id

    for ln in b["lines"]:
        if ln["offer_id"] == offer.id:
            if ln["qty"] + qty > available:
                flash(
                    f"Only {available} unit(s) of {part.name} ({offer.tier.upper()}) available at {new_dealer.name}."
                )
                return redirect(
                    url_for(
                        "catalogue.parts",
                        car=b["car_id"],
                        state=location_state,
                        city=location_city,
                    )
                )
            ln["qty"] += qty
            break
    else:
        if qty > available:
            flash(
                f"Only {available} unit(s) of {part.name} ({offer.tier.upper()}) available at {new_dealer.name}."
            )
            return redirect(
                url_for(
                    "catalogue.parts",
                    car=b["car_id"],
                    state=location_state,
                    city=location_city,
                )
            )
        b["lines"].append({"offer_id": offer.id, "qty": qty})

    session["basket"] = b
    session["just_added"] = f"{part.name} [{offer.tier.upper()}] (×{qty})"
    return redirect(
        url_for("catalogue.parts", car=b["car_id"], state=location_state, city=location_city)
    )


@bp.post("/basket/update")
def basket_update():
    offer_id = request.form.get("offer_id", type=int)
    qty = request.form.get("qty", type=int)
    b = session.get("basket")
    if not b or not b.get("lines") or offer_id is None or qty is None:
        return redirect(url_for("owner.basket"))

    if qty <= 0:
        b["lines"] = [ln for ln in b["lines"] if ln["offer_id"] != offer_id]
        if b["lines"]:
            session["basket"] = b
        else:
            session.pop("basket", None)
        return redirect(url_for("owner.basket"))

    offer = (
        g.db.query(PartOffer)
        .filter_by(id=offer_id, dealer_id=b["dealer_id"])
        .filter(PartOffer.tier.in_(SUPPORTED_TIERS))
        .first()
    )
    if offer is None:
        return redirect(url_for("owner.basket"))

    available = offer.on_hand + offer.incoming
    if qty > available:
        flash(f"Only {available} unit(s) of {offer.part.name} available at this dealer.")
        return redirect(url_for("owner.basket"))

    for ln in b["lines"]:
        if ln["offer_id"] == offer_id:
            ln["qty"] = qty
            break
    session["basket"] = b
    return redirect(url_for("owner.basket"))


@bp.post("/basket/remove")
def basket_remove():
    offer_id = request.form.get("offer_id", type=int)
    b = session.get("basket")
    if b and b.get("lines"):
        b["lines"] = [ln for ln in b["lines"] if ln["offer_id"] != offer_id]
        if b["lines"]:
            session["basket"] = b
        else:
            session.pop("basket", None)
    return redirect(url_for("owner.basket"))


@bp.get("/basket")
def basket():
    b = session.get("basket")
    if not b or not b.get("lines"):
        return render_template("owner/basket.html", items=[], dealer=None, car=None)

    items = booking_svc.load_items(g.db, b["dealer_id"], b["lines"])
    dealer = g.db.query(Dealer).filter_by(id=b["dealer_id"]).first()
    car = g.db.query(Car).filter_by(id=b.get("car_id") or 1).first()

    parts_total = 0
    labour_total = 0
    for it in items:
        kind, text = booking_svc.stock_label(it["on_hand"], it["incoming"], it["arrival_days"])
        it["stock_kind"] = kind
        it["stock_text"] = text
        it["max_qty"] = it["on_hand"] + it["incoming"]
        it["line_part_paise"] = it["price_paise"] * it["qty"]
        it["line_labour_paise"] = it["labour_paise"] * it["qty"]
        parts_total += it["line_part_paise"]
        labour_total += it["line_labour_paise"]

    return render_template(
        "owner/basket.html",
        items=items,
        dealer=dealer,
        car=car,
        parts_total=parts_total,
        labour_total=labour_total,
        grand_total=parts_total + labour_total,
    )


@bp.get("/slots")
@login_required
def slots():
    b = session.get("basket")
    if not b or not b.get("lines"):
        flash("Your basket is empty.")
        return redirect(url_for("owner.basket"))
    try:
        ctx = _build_slots_context(b)
    except booking_svc.BookingError as e:
        flash(str(e))
        return redirect(url_for("owner.basket"))
    return render_template("owner/slots.html", **ctx)


@bp.post("/book")
@login_required
def book():
    b = session.get("basket")
    if not b or not b.get("lines"):
        flash("Your basket is empty.")
        return redirect(url_for("owner.basket"))

    user = get_current_user()
    raw_date = request.form.get("date", "")
    start_hour = request.form.get("start_hour", type=int)
    customer_name = (request.form.get("customer") or "").strip()
    vehicle_id = request.form.get("vehicle_id", type=int) or b.get("vehicle_id")

    if vehicle_id:
        veh = g.db.query(Vehicle).filter_by(id=vehicle_id, owner_id=user.id).first()
        if veh is None:
            vehicle_id = None

    try:
        day = date.fromisoformat(raw_date)
    except ValueError:
        flash("Please choose a valid fitting date.")
        ctx = _build_slots_context(b, customer_name=customer_name)
        return render_template("owner/slots.html", **ctx), 400

    try:
        bk = booking_svc.book(
            g.db,
            b["dealer_id"],
            user.id,
            b["lines"],
            customer_name,
            day,
            start_hour,
            vehicle_id=vehicle_id,
            today=app_today(),
        )
    except booking_svc.BookingError as e:
        flash(str(e))
        try:
            ctx = _build_slots_context(
                b,
                selected_date=raw_date,
                selected_hour=start_hour,
                customer_name=customer_name,
            )
        except booking_svc.BookingError as inner:
            flash(str(inner))
            return redirect(url_for("owner.basket"))
        return render_template("owner/slots.html", **ctx), 400

    if not user.name and customer_name:
        user.name = customer_name
        g.db.commit()

    session.pop("basket", None)
    return redirect(url_for("owner.confirmation", booking_id=bk.id))


@bp.get("/booking/<int:booking_id>")
@login_required
def confirmation(booking_id: int):
    user = get_current_user()
    bk = g.db.query(Booking).filter_by(id=booking_id).first()
    if bk is None:
        abort(404)
    if user.role == "owner" and bk.owner_id != user.id:
        abort(403)
    if user.role == "dealer_staff" and bk.dealer_id != user.dealer_id:
        abort(403)

    items = []
    grand_total = 0
    for h in bk.holds:
        line_total = (h.price_paise + h.labour_paise) * h.qty
        grand_total += line_total
        items.append(
            {
                "part_no": h.offer.part.part_no,
                "name": h.offer.part.name,
                "tier": h.offer.tier,
                "qty": h.qty,
                "line_total_paise": line_total,
                "released_at": h.released_at,
            }
        )

    return render_template(
        "owner/done.html",
        booking=bk,
        items=items,
        grand_total=grand_total,
        hold_hours=current_app.config.get("HOLD_HOURS", 48),
    )


@bp.get("/owner/bookings")
@login_required
def history():
    user = get_current_user()
    bookings = (
        g.db.query(Booking)
        .filter_by(owner_id=user.id)
        .order_by(Booking.created_at.desc())
        .all()
    )
    notifications = (
        g.db.query(Notification)
        .filter_by(user_id=user.id)
        .order_by(Notification.created_at.desc())
        .limit(15)
        .all()
    )
    return render_template("owner/history.html", bookings=bookings, notifications=notifications)


@bp.post("/owner/bookings/<int:booking_id>/cancel")
@login_required
def cancel_booking(booking_id: int):
    user = get_current_user()
    try:
        booking_svc.transition_booking(
            g.db,
            booking_id,
            "cancelled",
            actor=user,
            note="Cancelled by car owner.",
        )
        flash(f"Booking #PP-{booking_id:04d} cancelled and stock hold released.")
    except booking_svc.BookingError as e:
        flash(str(e))
    return redirect(url_for("owner.confirmation", booking_id=booking_id))


@bp.route("/owner/bookings/<int:booking_id>/reschedule", methods=["GET", "POST"])
@login_required
def reschedule(booking_id: int):
    user = get_current_user()
    bk = g.db.query(Booking).filter_by(id=booking_id).first()
    if bk is None:
        abort(404)
    if user.role == "owner" and bk.owner_id != user.id:
        abort(403)

    if request.method == "POST":
        raw_date = request.form.get("date", "")
        new_hour = request.form.get("start_hour", type=int)
        try:
            new_day = date.fromisoformat(raw_date)
            booking_svc.reschedule_booking(
                g.db, booking_id, new_day, new_hour, actor=user, today=app_today()
            )
            flash(f"Booking #PP-{booking_id:04d} rescheduled.")
            return redirect(url_for("owner.confirmation", booking_id=booking_id))
        except (ValueError, booking_svc.BookingError) as e:
            flash(str(e))

    items = [
        {
            "qty": h.qty,
            "on_hand": h.qty if h.from_incoming == 0 else h.from_on_hand,
            "arrival_days": h.offer.arrival_days,
        }
        for h in bk.holds
    ]
    first = booking_svc.earliest_date(items, app_today(), db=g.db, dealer_id=bk.dealer_id)
    days = [
        (d, booking_svc.free_starts(g.db, bk.dealer_id, d))
        for d in booking_svc.working_days(first, 7, db=g.db, dealer_id=bk.dealer_id)
    ]
    selected_date = None
    selected_hour = None
    for d, starts in days:
        if starts:
            selected_date = d.isoformat()
            selected_hour = starts[0]
            break

    return render_template(
        "owner/reschedule.html",
        booking=bk,
        first=first,
        days=days,
        selected_date=selected_date,
        selected_hour=selected_hour,
    )


@bp.route("/owner/vehicles", methods=["GET", "POST"])
@login_required
def vehicles():
    user = get_current_user()
    if request.method == "POST":
        action = request.form.get("action", "add")
        if action == "delete":
            vid = request.form.get("vehicle_id", type=int)
            veh = g.db.query(Vehicle).filter_by(id=vid, owner_id=user.id).first()
            if veh:
                g.db.delete(veh)
                g.db.commit()
                flash("Vehicle removed.")
        else:
            car_id = request.form.get("car_id", type=int)
            year = request.form.get("year", type=int)
            variant = (request.form.get("variant") or "").strip() or None
            if g.db.query(Car).filter_by(id=car_id).first():
                g.db.add(Vehicle(owner_id=user.id, car_id=car_id, year=year, variant=variant))
                g.db.commit()
                flash("Vehicle saved to your garage.")
        return redirect(url_for("owner.vehicles"))

    cars = g.db.query(Car).order_by(Car.id).all()
    saved = g.db.query(Vehicle).filter_by(owner_id=user.id).all()
    return render_template("owner/vehicles.html", cars=cars, vehicles=saved)
