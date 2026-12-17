import re
from datetime import date
from werkzeug.security import generate_password_hash

from sqlalchemy import create_engine, select

from app.models import (
    AuditLog,
    BayHour,
    Booking,
    Car,
    Dealer,
    DealerAccessRequest,
    Fee,
    Hold,
    Invoice,
    Notification,
    PartOffer,
    StatusHistory,
    Subscription,
    User,
)
from tests.conftest import get_csrf, login_as
from seed_demo import seed_database


def test_csrf_required_on_post(client):
    resp = client.post("/basket/add", data={"offer_id": 1, "qty": 1})
    assert resp.status_code == 403


def test_health_endpoint_checks_database(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json == {"status": "ok"}


def test_otp_login_and_rate_limiting(client):
    token = get_csrf(client, "/auth/login")
    # Request OTP for a new owner phone
    r1 = client.post(
        "/auth/login",
        data={"csrf_token": token, "action": "request", "phone": "9999988888"},
    )
    html1 = r1.get_data(as_text=True)
    m = re.search(r"Dev/Test OTP:\s*<strong[^>]*>(\d{6})</strong>", html1)
    assert m, "Dev OTP should be displayed in test mode"
    code = m.group(1)

    # Wrong OTP fails
    r_bad = client.post(
        "/auth/login",
        data={
            "csrf_token": token,
            "action": "verify",
            "phone": "9999988888",
            "code": "000000",
            "consent": "1",
        },
    )
    assert "Incorrect code" in r_bad.get_data(as_text=True)

    # Correct OTP signs in and creates account
    r_ok = client.post(
        "/auth/login",
        data={
            "csrf_token": token,
            "action": "verify",
            "phone": "9999988888",
            "code": code,
            "name": "Priya Nair",
            "consent": "1",
        },
        follow_redirects=True,
    )
    assert r_ok.status_code == 200
    assert "Priya Nair" in r_ok.get_data(as_text=True)


def test_production_otp_uses_msg91_delivery(client, app, monkeypatch):
    app.config.update(
        APP_ENV="production",
        MSG91_AUTH_KEY="test-auth-key",
        MSG91_TEMPLATE_ID="test-template",
    )
    sent = {}

    def fake_send_otp(phone, code, auth_key, template_id, expiry_minutes):
        sent.update(
            phone=phone,
            code=code,
            auth_key=auth_key,
            template_id=template_id,
            expiry_minutes=expiry_minutes,
        )

    monkeypatch.setattr("app.auth.routes.send_otp", fake_send_otp)
    token = get_csrf(client, "/auth/login")
    response = client.post(
        "/auth/login",
        data={"csrf_token": token, "action": "request", "phone": "9999977777"},
    )

    assert response.status_code == 200
    assert sent["phone"] == "9999977777"
    assert len(sent["code"]) == 6
    assert sent["auth_key"] == "test-auth-key"
    assert sent["template_id"] == "test-template"
    assert sent["expiry_minutes"] == app.config["OTP_EXPIRY_MINUTES"]


def test_owner_search_tiers_cart_popup_and_booking_flow(client, db_session):
    login_as(client, 1)  # Owner Aarav
    token = get_csrf(client, "/parts?car=1")

    # Filter parts by search query and tier
    r_search = client.get("/parts?car=1&q=brake&tier=oes")
    shtml = r_search.get_data(as_text=True)
    assert "Front brake pads" in shtml
    assert "Save " in shtml  # price gap vs genuine

    # Add Genuine Front brake pads at Baner -> stays on /parts with floating cart popup
    pads_offer = db_session.query(PartOffer).filter_by(dealer_id=1, part_id=1, tier="genuine").first()
    r_add = client.post(
        "/basket/add",
        data={"csrf_token": token, "car_id": 1, "offer_id": pads_offer.id, "qty": 1},
        follow_redirects=True,
    )
    phtml = r_add.get_data(as_text=True)
    assert "1 item" in phtml
    assert "Added Front brake pads [GENUINE]" in phtml

    # Book on 2026-12-18 at 10:00
    r_book = client.post(
        "/book",
        data={"csrf_token": token, "date": "2026-12-18", "start_hour": "10", "customer": "Aarav Kulkarni"},
        follow_redirects=True,
    )
    bhtml = r_book.get_data(as_text=True)
    assert "Booking #PP-" in bhtml
    assert "Requested" in bhtml

    # Re-submitting /book does not create a second booking
    r_resub = client.post(
        "/book",
        data={"csrf_token": token, "date": "2026-12-18", "start_hour": "10", "customer": "Aarav Kulkarni"},
        follow_redirects=True,
    )
    assert "Your basket is empty." in r_resub.get_data(as_text=True)


def test_admin_onboarding_and_monthly_billing(client, db_session):
    login_as(client, 4)  # Admin
    token = get_csrf(client, "/admin/")

    # Onboard a new dealer
    resp = client.post(
        "/admin/dealers",
        data={
            "csrf_token": token,
            "name": "Demo Motors Kothrud",
            "area": "Kothrud",
            "city": "Pune",
            "state": "Maharashtra",
            "bays": 3,
            "monthly_inr": 5999,
            "staff_name": "Kiran Rao",
            "staff_phone": "9811122233",
        },
        follow_redirects=True,
    )
    assert "Onboarded Demo Motors Kothrud" in resp.get_data(as_text=True)
    onboarded = db_session.query(Dealer).filter_by(area="Kothrud").one()
    initial_subscription = (
        db_session.query(Subscription).filter_by(dealer_id=onboarded.id, active=True).one()
    )
    assert initial_subscription.duration_months == 1
    assert initial_subscription.ends_on == date(2027, 1, 17)

    renewal = client.post(
        f"/admin/dealers/{onboarded.id}/subscription",
        data={"csrf_token": token, "subscription_months": "12"},
        follow_redirects=True,
    )
    assert "Started a 12-month subscription" in renewal.get_data(as_text=True)
    db_session.refresh(initial_subscription)
    renewed = (
        db_session.query(Subscription).filter_by(dealer_id=onboarded.id, active=True).one()
    )
    assert not initial_subscription.active
    assert renewed.duration_months == 12
    assert renewed.ends_on == date(2027, 12, 17)

    # Generate monthly invoice for Baner
    r_inv = client.post(
        "/admin/billing/invoice",
        data={"csrf_token": token, "dealer_id": 1, "month": "2026-12"},
        follow_redirects=True,
    )
    assert "Generated invoice for Demo Motors Baner" in r_inv.get_data(as_text=True)
    inv = db_session.query(Invoice).filter_by(dealer_id=1, month="2026-12").first()
    assert inv is not None and inv.subscription_paise == 499900


def test_site_owner_password_portal(client, app):
    app.config["OWNER_PASSWORD_HASH"] = generate_password_hash("test-owner-password-123")
    token = get_csrf(client, "/admin/login")
    response = client.post(
        "/admin/login",
        data={"csrf_token": token, "password": "test-owner-password-123"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Dealership access requests" in response.get_data(as_text=True)
    assert 'class="car-fitment-grid"' in response.get_data(as_text=True)
    assert "Site owner" in response.get_data(as_text=True)


def test_home_has_cascading_brand_and_model_selects(client, db_session):
    response = client.get("/")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'id="car-brand"' in html
    assert 'id="car-model"' in html
    assert "Hyundai" in html
    assert "Tata" in html
    assert db_session.query(Car).count() == 22


def test_dealer_access_request_requires_owner_approval(client, db_session):
    token = get_csrf(client, "/dealer/request-access")
    response = client.post(
        "/dealer/request-access",
        data={
            "csrf_token": token,
            "dealer_name": "Test Motors",
            "area": "Baner",
            "city": "Pune",
            "state": "Maharashtra",
            "subscription_months": "4",
            "contact_name": "Test Advisor",
            "contact_phone": "9811122233",
        },
        follow_redirects=True,
    )
    assert "must approve" in response.get_data(as_text=True)
    request_row = (
        db_session.query(DealerAccessRequest).filter_by(contact_phone="9811122233").one()
    )
    assert request_row.status == "pending"
    assert db_session.query(Dealer).filter_by(name="Test Motors").first() is None

    login_as(client, 4)
    token = get_csrf(client, "/admin/")
    approved = client.post(
        f"/admin/dealer-requests/{request_row.id}/approve",
        data={"csrf_token": token},
        follow_redirects=True,
    )
    assert "Approved Test Motors" in approved.get_data(as_text=True)
    db_session.refresh(request_row)
    assert request_row.status == "approved"
    staff = db_session.query(User).filter_by(phone="9811122233", role="dealer_staff").one()
    assert staff.dealer.name == "Test Motors"
    assert staff.dealer.city == "Pune"
    assert staff.dealer.state == "Maharashtra"
    subscription = db_session.query(Subscription).filter_by(dealer_id=staff.dealer_id, active=True).one()
    assert subscription.duration_months == 4
    assert subscription.monthly_paise == 499900
    assert subscription.ends_on == date(2027, 4, 17)


def test_customer_and_dealer_login_autofill_sections_are_separate(client):
    customer_login = client.get("/auth/login").get_data(as_text=True)
    dealer_login = client.get("/dealer/login").get_data(as_text=True)
    owner_login = client.get("/admin/login").get_data(as_text=True)
    assert 'autocomplete="section-customer username"' in customer_login
    assert 'autocomplete="section-dealer username"' in dealer_login
    assert 'autocomplete="section-owner current-password"' in owner_login
    customer_token = get_csrf(client, "/auth/login")
    customer_verify = client.post(
        "/auth/login",
        data={"csrf_token": customer_token, "action": "request", "phone": "9876543210"},
    ).get_data(as_text=True)
    dealer_token = get_csrf(client, "/dealer/login")
    dealer_verify = client.post(
        "/dealer/login",
        data={"csrf_token": dealer_token, "action": "request", "phone": "9800000001"},
    ).get_data(as_text=True)
    assert 'autocomplete="one-time-code"' in customer_verify
    assert 'autocomplete="one-time-code"' in dealer_verify
    for package in ("1 month", "4 months", "6 months", "12 months", "₹19,996", "₹59,988"):
        assert package in dealer_login


def test_dealer_dashboard_reminds_seven_days_before_subscription_expiry(client, db_session):
    subscription = db_session.query(Subscription).filter_by(dealer_id=1, active=True).one()
    subscription.ends_on = date(2026, 12, 24)
    db_session.commit()

    login_as(client, 2)
    dashboard = client.get("/dealer/").get_data(as_text=True)
    assert "expires in 7 days" in dashboard
    assert "1 month" in dashboard


def test_catalogue_location_filters_active_dealerships(client, db_session):
    wakad = db_session.query(Dealer).filter_by(name="Demo Motors Wakad").one()
    wakad.city = "Mumbai"
    db_session.commit()

    response = client.get("/parts?car=1&state=Maharashtra&city=Pune")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Demo Motors Baner" in html
    assert "Demo Motors Wakad" not in html
    assert 'value="Maharashtra" selected' in html
    assert 'value="Pune" selected' in html

    home = client.get("/").get_data(as_text=True)
    assert 'value="Assam"' in home
    assert 'value="West Bengal"' in home
    cities = client.get("/locations/cities?state=Maharashtra").get_json()["cities"]
    assert "Mumbai" in cities
    assert "Pune" in cities


def test_owner_can_remove_dealership_and_clear_its_history(client, db_session):
    staff = db_session.query(User).filter_by(id=2).one()
    customer = db_session.query(User).filter_by(id=1).one()
    offer = db_session.query(PartOffer).filter_by(dealer_id=1, part_id=1, tier="genuine").one()
    booking = Booking(
        dealer_id=1,
        owner_id=customer.id,
        customer_name="Aarav Kulkarni",
        date=date(2026, 12, 25),
        start_hour=10,
        hours=1,
        status="requested",
    )
    db_session.add(booking)
    db_session.flush()
    db_session.add_all(
        [
            Hold(
                booking_id=booking.id,
                offer_id=offer.id,
                qty=1,
                price_paise=145000,
                labour_paise=60000,
                from_on_hand=1,
                from_incoming=0,
            ),
            BayHour(
                dealer_id=1,
                bay=1,
                date=booking.date,
                hour=booking.start_hour,
                booking_id=booking.id,
            ),
            StatusHistory(booking_id=booking.id, from_status=None, to_status="requested", changed_by=staff.id),
            Fee(
                booking_id=booking.id,
                dealer_id=1,
                parts_total_paise=145000,
                amount_paise=2900,
            ),
            Notification(user_id=customer.id, booking_id=booking.id, message="Booking created"),
            Notification(user_id=staff.id, message="Dealer notification"),
            AuditLog(
                actor_id=staff.id,
                action="test",
                target_type="dealer",
                target_id="1",
            ),
            Invoice(
                dealer_id=1,
                month="2026-12",
                subscription_paise=499900,
                fees_paise=2900,
                total_paise=502800,
            ),
        ]
    )
    db_session.commit()
    booking_id = booking.id

    login_as(client, 4)
    token = get_csrf(client, "/admin/")
    rejected = client.post(
        "/admin/dealers/1/remove",
        data={"csrf_token": token, "confirm_name": "not the dealership"},
        follow_redirects=True,
    )
    assert "Type the exact dealership name" in rejected.get_data(as_text=True)
    assert db_session.query(Dealer).filter_by(id=1).one()

    external_booking = Booking(
        dealer_id=2,
        owner_id=staff.id,
        customer_name="Staff test booking",
        date=date(2026, 12, 26),
        start_hour=10,
        hours=1,
        status="requested",
    )
    db_session.add(external_booking)
    db_session.commit()
    blocked = client.post(
        "/admin/dealers/1/remove",
        data={"csrf_token": token, "confirm_name": "Demo Motors Baner"},
        follow_redirects=True,
    )
    assert "staff account also owns bookings at another dealership" in blocked.get_data(as_text=True)
    assert db_session.query(Dealer).filter_by(id=1).one()
    db_session.delete(external_booking)
    db_session.commit()

    removed = client.post(
        "/admin/dealers/1/remove",
        data={"csrf_token": token, "confirm_name": "Demo Motors Baner"},
        follow_redirects=True,
    )
    assert "Permanently removed Demo Motors Baner" in removed.get_data(as_text=True)
    assert db_session.query(Dealer).filter_by(id=1).first() is None
    assert db_session.query(User).filter_by(id=staff.id).first() is None
    assert db_session.query(User).filter_by(id=customer.id).one()
    assert db_session.query(Booking).filter_by(id=booking_id).first() is None
    assert db_session.query(Hold).filter_by(booking_id=booking_id).count() == 0
    assert db_session.query(BayHour).filter_by(dealer_id=1).count() == 0
    assert db_session.query(StatusHistory).filter_by(booking_id=booking_id).count() == 0
    assert db_session.query(Fee).filter_by(dealer_id=1).count() == 0
    assert db_session.query(Notification).filter(Notification.user_id == staff.id).count() == 0
    assert db_session.query(Invoice).filter_by(dealer_id=1).count() == 0
    assert db_session.query(Subscription).filter_by(dealer_id=1).count() == 0
    assert db_session.query(PartOffer).filter_by(dealer_id=1).count() == 0


def test_dealer_staff_use_separate_portal_login(client):
    token = get_csrf(client, "/dealer/login")
    request_code = client.post(
        "/dealer/login",
        data={"csrf_token": token, "action": "request", "phone": "9800000001"},
    )
    match = re.search(
        r"Dev/Test OTP:\s*<strong[^>]*>(\d{6})</strong>",
        request_code.get_data(as_text=True),
    )
    assert match

    login_response = client.post(
        "/dealer/login",
        data={
            "csrf_token": token,
            "action": "verify",
            "phone": "9800000001",
            "code": match.group(1),
        },
        follow_redirects=True,
    )
    assert "Service Advisor Portal" in login_response.get_data(as_text=True)

    customer_token = get_csrf(client, "/auth/login")
    customer_login = client.post(
        "/auth/login",
        data={
            "csrf_token": customer_token,
            "action": "request",
            "phone": "9800000001",
        },
    )
    assert "sign-in page for your account type" in customer_login.get_data(as_text=True)


def test_demo_seed_keeps_only_dealer_staff_accounts(db_url):
    seed_database(db_url)
    engine = create_engine(db_url)
    try:
        with engine.connect() as connection:
            roles = connection.execute(select(User.role)).scalars().all()
            car_count = connection.execute(select(Car.id)).all()
            tiers = set(connection.execute(select(PartOffer.tier)).scalars().all())
        assert roles == ["dealer_staff", "dealer_staff"]
        assert len(car_count) == 22
        assert tiers <= {"genuine", "oes"}
    finally:
        engine.dispose()
