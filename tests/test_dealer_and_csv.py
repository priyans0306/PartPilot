from datetime import date
import io

from app.models import AuditLog, Car, Dealer, Fitment, Part, PartOffer, User
from app.services import booking as booking_svc, csv_import
from tests.conftest import get_csrf, login_as


def test_dealer_isolation_blocks_cross_dealer_actions(client, db_session):
    today = date(2026, 12, 17)
    owner = db_session.query(User).filter_by(role="owner").first()
    wakad_offer = (
        db_session.query(PartOffer)
        .filter_by(dealer_id=2, part_id=1, tier="genuine")
        .first()
    )
    bk_wakad = booking_svc.book(
        db_session, 2, owner.id, [{"offer_id": wakad_offer.id, "qty": 1}],
        "Aarav", date(2026, 12, 18), 9, today=today,
    )

    # Log in as Baner staff (dealer_id=1, user_id=2)
    login_as(client, 2)
    dash = client.get("/dealer/").get_data(as_text=True)
    assert "Demo Motors Baner" in dash
    assert f"#PP-{bk_wakad.id:04d}" not in dash

    # Baner staff trying to confirm Wakad's booking is refused
    token = get_csrf(client, "/dealer/")
    resp = client.post(
        f"/dealer/bookings/{bk_wakad.id}/status",
        data={"csrf_token": token, "to_status": "confirmed"},
        follow_redirects=True,
    )
    assert "another dealership" in resp.get_data(as_text=True)
    db_session.refresh(bk_wakad)
    assert bk_wakad.status == "requested"

    # Baner staff trying to edit Wakad's offer is refused
    resp2 = client.post(
        "/dealer/stock",
        data={
            "csrf_token": token,
            "action": "update",
            "offer_id": wakad_offer.id,
            "price_inr": 999,
            "on_hand": 99,
            "incoming": 0,
            "arrival_days": 0,
        },
        follow_redirects=True,
    )
    assert "not found for your dealership" in resp2.get_data(as_text=True)
    db_session.refresh(wakad_offer)
    assert wakad_offer.on_hand == 1


def test_csv_validation_errors_and_atomic_apply(client, db_session):
    login_as(client, 2)  # Baner staff
    token = get_csrf(client, "/dealer/csv")

    bad_csv = (
        "part_no,tier,price_inr,on_hand,incoming,arrival_days\n"
        "UNKNOWN-99,genuine,1450,12,0,0\n"
        "BP-F-1001,badtier,1450,12,0,0\n"
        "BP-F-1001,aftermarket,900,12,0,0\n"
        "BT-4001,genuine,5200,0,5,0\n"
    ).encode("utf-8")

    resp = client.post(
        "/dealer/csv",
        data={"csrf_token": token, "file": (io.BytesIO(bad_csv), "bad.csv")},
        content_type="multipart/form-data",
    )
    html = resp.get_data(as_text=True)
    assert "Validation errors" in html
    assert "UNKNOWN-99" in html
    assert "tier must be genuine or oes" in html
    assert "arrival_days must be &gt; 0" in html

    # Valid CSV with >50% price jump triggers confirmation warning first
    warn_csv = (
        "part_no,tier,price_inr,on_hand,incoming,arrival_days\n"
        "BP-F-1001,genuine,3000,15,0,0\n"
    ).encode("utf-8")
    resp_warn = client.post(
        "/dealer/csv",
        data={"csrf_token": token, "file": (io.BytesIO(warn_csv), "warn.csv")},
        content_type="multipart/form-data",
    )
    whtml = resp_warn.get_data(as_text=True)
    assert "Large price changes detected" in whtml

    # Confirming large change applies update and writes audit_log
    resp_ok = client.post(
        "/dealer/csv",
        data={
            "csrf_token": token,
            "confirm_large": "1",
            "pending_csv": warn_csv.decode("utf-8"),
        },
        follow_redirects=True,
    )
    assert "CSV imported cleanly" in resp_ok.get_data(as_text=True)
    offer = db_session.query(PartOffer).filter_by(dealer_id=1, part_id=1, tier="genuine").first()
    assert offer.price_paise == 300000 and offer.on_hand == 15
    assert db_session.query(AuditLog).filter_by(action="csv_upload", target_id="1").count() == 1


def test_legacy_aftermarket_offers_are_hidden_and_not_editable(client, db_session):
    legacy_offer = PartOffer(
        dealer_id=1,
        part_id=1,
        tier="aftermarket",
        price_paise=100000,
        on_hand=5,
    )
    db_session.add(legacy_offer)
    db_session.commit()

    login_as(client, 1)
    catalogue = client.get("/parts?car=1").get_data(as_text=True)
    assert "Aftermarket" not in catalogue
    assert "aftermarket" not in catalogue.lower()

    login_as(client, 2)
    stock = client.get("/dealer/stock").get_data(as_text=True)
    assert "aftermarket" not in stock.lower()

    token = get_csrf(client, "/dealer/stock")
    response = client.post(
        "/dealer/stock",
        data={
            "csrf_token": token,
            "offer_id": legacy_offer.id,
            "price_inr": 1000,
            "on_hand": 20,
            "incoming": 0,
            "arrival_days": 0,
        },
        follow_redirects=True,
    )
    assert "Offer not found for your dealership." in response.get_data(as_text=True)
    db_session.refresh(legacy_offer)
    assert legacy_offer.on_hand == 5


def test_dealer_selects_single_brand_and_adds_shared_catalogue_part(client, db_session):
    login_as(client, 2)
    token = get_csrf(client, "/dealer/stock")
    response = client.post(
        "/dealer/stock",
        data={"csrf_token": token, "action": "brand", "brand": "Tata"},
        follow_redirects=True,
    )
    assert "Dealership brand set to Tata" in response.get_data(as_text=True)
    assert "Nexon" in response.get_data(as_text=True)
    assert "Maruti Suzuki Swift" not in response.get_data(as_text=True)

    tata_car = db_session.query(Car).filter_by(brand="Tata", name="Nexon").one()
    token = get_csrf(client, "/dealer/stock")
    added = client.post(
        "/dealer/stock",
        data={
            "csrf_token": token,
            "action": "add_part",
            "part_no": "TATA-TEST-001",
            "name": "Demo Tata brake pad",
            "category": "Brakes",
            "tier": "genuine",
            "price_inr": "1500",
            "labour_inr": "450",
            "on_hand": "4",
            "incoming": "0",
            "arrival_days": "0",
            "car_ids": [str(tata_car.id)],
        },
        follow_redirects=True,
    )
    assert "Added TATA-TEST-001 to the shared catalogue" in added.get_data(as_text=True)
    part = db_session.query(Part).filter_by(part_no="TATA-TEST-001").one()
    assert db_session.query(Fitment).filter_by(part_id=part.id, car_id=tata_car.id).count() == 1
    offer = db_session.query(PartOffer).filter_by(dealer_id=1, part_id=part.id, tier="genuine").one()
    assert offer.price_paise == 150000
    assert offer.on_hand == 4
    assert part.labour_paise == 45000

    shared_catalogue = client.get(f"/parts?car={tata_car.id}").get_data(as_text=True)
    assert "Demo Tata brake pad" in shared_catalogue


def test_dealer_can_stock_existing_compatible_catalogue_part(client, db_session):
    login_as(client, 2)
    token = get_csrf(client, "/dealer/stock")
    client.post(
        "/dealer/stock",
        data={"csrf_token": token, "action": "brand", "brand": "Tata"},
        follow_redirects=True,
    )
    part = db_session.query(Part).filter_by(part_no="BM-8001").one()
    token = get_csrf(client, "/dealer/stock")
    response = client.post(
        "/dealer/stock",
        data={
            "csrf_token": token,
            "action": "add_existing_part",
            "part_id": part.id,
            "tier": "oes",
            "price_inr": "2250",
            "on_hand": "6",
            "incoming": "2",
            "arrival_days": "3",
        },
        follow_redirects=True,
    )

    assert "Added BM-8001 (OES) to your dealership stock." in response.get_data(as_text=True)
    offer = db_session.query(PartOffer).filter_by(dealer_id=1, part_id=part.id, tier="oes").one()
    assert offer.price_paise == 225000
    assert offer.on_hand == 6
    assert offer.incoming == 2
    assert offer.arrival_days == 3
    assert db_session.query(Fitment).filter_by(part_id=part.id).count() > 0

    customer_page = client.get("/parts?car=9").get_data(as_text=True)
    assert "BM-8001" in customer_page
    assert "Demo Motors Baner" in customer_page
