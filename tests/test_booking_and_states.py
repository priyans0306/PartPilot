from datetime import date, datetime, timedelta, timezone
import pytest

from app.models import BayHour, DealerHoliday, Fee, PartOffer, User
from app.services import booking as booking_svc, holds as holds_svc


def test_stock_labels_and_dates(db_session):
    assert booking_svc.stock_label(4, 0, 0)[0] == "in_stock"
    assert booking_svc.stock_label(3, 0, 0)[0] == "low"
    assert booking_svc.stock_label(0, 2, 3)[0] == "arriving"
    assert booking_svc.stock_label(0, 0, 0)[0] == "out"

    # Battery at Baner (3 days from Thu 17 Dec -> Sun 20 Dec closed -> Mon 21 Dec)
    assert booking_svc.earliest_date(
        [{"qty": 1, "on_hand": 0, "arrival_days": 3}],
        date(2026, 12, 17),
        db=db_session,
        dealer_id=1,
    ) == date(2026, 12, 21)

    # Holiday on 2026-12-21 pushes earliest date to Tue 22 Dec
    db_session.add(DealerHoliday(dealer_id=1, date=date(2026, 12, 21), reason="Maintenance"))
    db_session.commit()
    assert booking_svc.earliest_date(
        [{"qty": 1, "on_hand": 0, "arrival_days": 3}],
        date(2026, 12, 17),
        db=db_session,
        dealer_id=1,
    ) == date(2026, 12, 22)


def test_last_item_lock_and_bay_saturation(db_session):
    today = date(2026, 12, 17)
    owner = db_session.query(User).filter_by(role="owner").first()
    wiper_baner = (
        db_session.query(PartOffer)
        .filter_by(dealer_id=1, part_id=5, tier="genuine")
        .first()
    )
    assert wiper_baner.on_hand == 1

    bk = booking_svc.book(
        db_session, 1, owner.id, [{"offer_id": wiper_baner.id, "qty": 1}],
        "Aarav", date(2026, 12, 18), 9, today=today,
    )
    assert bk.status == "requested"
    db_session.refresh(wiper_baner)
    assert wiper_baner.on_hand == 0

    with pytest.raises(booking_svc.BookingError, match="Not enough stock"):
        booking_svc.book(
            db_session, 1, owner.id, [{"offer_id": wiper_baner.id, "qty": 1}],
            "Vikram", date(2026, 12, 18), 10, today=today,
        )

    # Two bays at Baner: booking 2 jobs at 11:00 fills all bays for 11:00
    pads_baner = (
        db_session.query(PartOffer)
        .filter_by(dealer_id=1, part_id=1, tier="genuine")
        .first()
    )
    booking_svc.book(
        db_session, 1, owner.id, [{"offer_id": pads_baner.id, "qty": 1}],
        "U1", date(2026, 12, 18), 11, today=today,
    )
    booking_svc.book(
        db_session, 1, owner.id, [{"offer_id": pads_baner.id, "qty": 1}],
        "U2", date(2026, 12, 18), 11, today=today,
    )
    assert 11 not in booking_svc.free_starts(db_session, 1, date(2026, 12, 18))
    with pytest.raises(booking_svc.BookingError, match="just taken"):
        booking_svc.book(
            db_session, 1, owner.id, [{"offer_id": pads_baner.id, "qty": 1}],
            "U3", date(2026, 12, 18), 11, today=today,
        )


def test_booking_state_machine_fee_and_cancel_release(db_session):
    today = date(2026, 12, 17)
    owner = db_session.query(User).filter_by(role="owner").first()
    baner_staff = db_session.query(User).filter_by(dealer_id=1, role="dealer_staff").first()
    clutch = (
        db_session.query(PartOffer)
        .filter_by(dealer_id=1, part_id=14, tier="genuine")
        .first()
    )
    # 3 clutch plates at Baner: 2 on_hand + 1 from incoming (arrival 3 days -> Mon 21 Dec)
    bk = booking_svc.book(
        db_session, 1, owner.id, [{"offer_id": clutch.id, "qty": 3}],
        "Aarav", date(2026, 12, 21), 10, today=today,
    )
    db_session.refresh(clutch)
    assert clutch.on_hand == 0 and clutch.incoming == 1

    # Invalid direct jump requested -> completed must fail
    with pytest.raises(booking_svc.BookingError, match="Cannot transition"):
        booking_svc.transition_booking(db_session, bk.id, "completed", baner_staff)

    # Cancel restores stock and releases bay_hours
    booking_svc.transition_booking(db_session, bk.id, "cancelled", owner)
    db_session.refresh(clutch)
    assert clutch.on_hand == 2 and clutch.incoming == 2
    assert db_session.query(BayHour).filter_by(booking_id=bk.id).count() == 0

    # Book again and complete full happy path -> fee created
    bk2 = booking_svc.book(
        db_session, 1, owner.id, [{"offer_id": clutch.id, "qty": 1}],
        "Aarav", date(2026, 12, 18), 10, today=today,
    )
    booking_svc.transition_booking(db_session, bk2.id, "confirmed", baner_staff)
    booking_svc.transition_booking(db_session, bk2.id, "parts_ready", baner_staff)
    booking_svc.transition_booking(db_session, bk2.id, "completed", baner_staff, fee_bps=200)
    fee = db_session.query(Fee).filter_by(booking_id=bk2.id).first()
    assert fee is not None
    assert fee.amount_paise == int(round(clutch.price_paise * 200 / 10000))


def test_hold_expiration_worker_and_delay_reschedule(db_session):
    today = date(2026, 12, 17)
    owner = db_session.query(User).filter_by(role="owner").first()
    baner_staff = db_session.query(User).filter_by(dealer_id=1, role="dealer_staff").first()
    battery = (
        db_session.query(PartOffer)
        .filter_by(dealer_id=1, part_id=4, tier="genuine")
        .first()
    )

    bk = booking_svc.book(
        db_session, 1, owner.id, [{"offer_id": battery.id, "qty": 1}],
        "Aarav", date(2026, 12, 21), 10, today=today,
    )
    # Dealer reports delay from 3 days to 6 days (17 + 6 = 23 Dec)
    affected = booking_svc.report_offer_delay(db_session, battery.id, 6, baner_staff, today=today)
    assert len(affected) == 1
    assert "delayed" in affected[0].delay_note.lower()

    # Reschedule to valid new date 2026-12-23
    booking_svc.reschedule_booking(db_session, bk.id, date(2026, 12, 23), 12, owner, today=today)
    assert bk.date == date(2026, 12, 23) and bk.start_hour == 12

    # Confirm and simulate hold expiry -> worker releases hold
    booking_svc.transition_booking(db_session, bk.id, "confirmed", baner_staff)
    bk.hold_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.commit()

    released = holds_svc.release_expired_holds(db_session)
    assert bk.id in released
    db_session.refresh(bk)
    assert bk.status == "no_show"
    db_session.refresh(battery)
    assert battery.incoming == 6
