from flask import Blueprint, abort, current_app, g, jsonify, render_template, request, session
from sqlalchemy import func

from app.models import SUPPORTED_TIERS, Car, Dealer, Fitment, Part, PartOffer, Vehicle
from app.security import get_current_user
from app.services.booking import is_stale, stock_label
from app.services.location_data import get_india_cities, get_india_states

bp = Blueprint("catalogue", __name__)

TIER_LABELS = {
    "genuine": "Genuine OEM",
    "oes": "OES",
}


@bp.get("/")
def home():
    user = get_current_user()
    cars = (
        g.db.query(Car.id, Car.brand, Car.name, func.count(Fitment.part_id).label("part_count"))
        .outerjoin(Fitment, Fitment.car_id == Car.id)
        .group_by(Car.id, Car.brand, Car.name)
        .order_by(Car.brand, Car.name)
        .all()
    )
    brands = [
        row[0]
        for row in g.db.query(Car.brand).distinct().order_by(Car.brand).all()
    ]
    dealers = g.db.query(Dealer).filter_by(is_active=True).order_by(Dealer.id).all()
    location_states = set(get_india_states())
    location_states.update(
        row[0]
        for row in g.db.query(Dealer.state)
        .filter(Dealer.is_active.is_(True), Dealer.state.is_not(None))
        .distinct()
        .all()
    )
    vehicles = (
        g.db.query(Vehicle).filter_by(owner_id=user.id).all()
        if user and user.role == "owner"
        else []
    )
    return render_template(
        "catalogue/home.html",
        cars=cars,
        brands=brands,
        dealers=dealers,
        location_states=sorted(location_states),
        vehicles=vehicles,
    )


@bp.get("/locations/cities")
def location_cities():
    state = (request.args.get("state") or "").strip()
    if not state:
        return jsonify(cities=[])

    cities = set(get_india_cities(state))
    cities.update(
        row[0]
        for row in g.db.query(Dealer.city)
        .filter(
            Dealer.is_active.is_(True),
            Dealer.state == state,
            Dealer.city.is_not(None),
        )
        .distinct()
        .all()
    )
    return jsonify(cities=sorted(cities))


@bp.get("/parts")
def parts():
    raw_car = request.args.get("car")
    vehicle_id = request.args.get("vehicle_id", type=int)
    q = (request.args.get("q") or "").strip()
    location_state = (request.args.get("state") or "").strip()
    location_city = (request.args.get("city") or "").strip()
    tier_filter = (request.args.get("tier") or "all").lower()
    if tier_filter not in ("all", *SUPPORTED_TIERS):
        tier_filter = "all"

    selected_vehicle = None
    if vehicle_id:
        user = get_current_user()
        selected_vehicle = (
            g.db.query(Vehicle).filter_by(id=vehicle_id, owner_id=user.id).first()
            if user
            else None
        )

    if selected_vehicle is not None:
        car_id = selected_vehicle.car_id
    elif raw_car is None:
        car_id = (session.get("basket") or {}).get("car_id") or 1
    else:
        car_id = request.args.get("car", type=int)

    car = g.db.query(Car).filter_by(id=car_id).first()
    if car is None:
        abort(404)

    cars = g.db.query(Car).filter_by(brand=car.brand).order_by(Car.name).all()
    dealers_query = g.db.query(Dealer).filter_by(is_active=True)
    if location_state:
        dealers_query = dealers_query.filter(Dealer.state == location_state)
    if location_city:
        dealers_query = dealers_query.filter(Dealer.city == location_city)
    dealers = dealers_query.order_by(Dealer.id).all()
    location_states = set(get_india_states())
    location_states.update(
        row[0]
        for row in g.db.query(Dealer.state)
        .filter(Dealer.is_active.is_(True), Dealer.state.is_not(None))
        .distinct()
        .all()
    )
    stale_days = current_app.config.get("STALE_STOCK_DAYS", 2)

    parts_q = (
        g.db.query(Part)
        .join(Fitment, Fitment.part_id == Part.id)
        .filter(Fitment.car_id == car_id)
    )
    if q:
        like_q = f"%{q}%"
        parts_q = parts_q.filter((Part.name.ilike(like_q)) | (Part.part_no.ilike(like_q)))
    part_rows = parts_q.order_by(Part.category, Part.name).all()

    tier_order = {"genuine": 0, "oes": 1}
    categories = {}
    for p in part_rows:
        per_dealer = []
        for dl in dealers:
            offers_q = (
                g.db.query(PartOffer)
                .filter_by(dealer_id=dl.id, part_id=p.id)
                .filter(PartOffer.tier.in_(SUPPORTED_TIERS))
            )
            if tier_filter != "all":
                offers_q = offers_q.filter(PartOffer.tier == tier_filter)
            offers = sorted(offers_q.all(), key=lambda o: tier_order.get(o.tier, 9))

            # Calculate genuine price for price-gap comparison when multiple tiers exist
            genuine_offer = next((o for o in offers if o.tier == "genuine"), None)
            if genuine_offer is None:
                genuine_offer = (
                    g.db.query(PartOffer)
                    .filter_by(dealer_id=dl.id, part_id=p.id, tier="genuine")
                    .first()
                )
            genuine_paise = genuine_offer.price_paise if genuine_offer else None

            enriched = []
            for o in offers:
                kind, text = stock_label(o.on_hand, o.incoming, o.arrival_days)
                if kind == "in_stock":
                    text = f"{text} at {dl.area}"
                gap_paise = (
                    genuine_paise - o.price_paise
                    if genuine_paise and o.tier != "genuine" and genuine_paise > o.price_paise
                    else 0
                )
                enriched.append(
                    {
                        "offer": o,
                        "tier_label": TIER_LABELS.get(o.tier, o.tier.upper()),
                        "kind": kind,
                        "text": text,
                        "max_qty": o.on_hand + o.incoming,
                        "stale": is_stale(o.updated_at, stale_days=stale_days),
                        "gap_paise": gap_paise,
                    }
                )
            per_dealer.append({"dealer": dl, "offers": enriched})
        categories.setdefault(p.category, []).append({"part": p, "dealers": per_dealer})

    return render_template(
        "catalogue/parts.html",
        car=car,
        cars=cars,
        dealers=dealers,
        categories=categories,
        total_parts=len(part_rows),
        q=q,
        tier_filter=tier_filter,
        selected_vehicle=selected_vehicle,
        location_states=sorted(location_states),
        location_state=location_state,
        location_city=location_city,
    )
