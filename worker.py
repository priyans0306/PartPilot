"""Background worker for PartPilot scheduled maintenance tasks."""
from config import Config
from app.db import make_engine, make_session_factory
from app.services.holds import find_stale_offers, release_expired_holds


def run_once(database_url: str | None = None, stale_days: int = Config.STALE_STOCK_DAYS) -> dict:
    """Run one cycle of hold expiration and stale-stock checks."""
    engine = make_engine(database_url or Config.DATABASE_URL)
    Session = make_session_factory(engine)
    with Session() as db:
        released = release_expired_holds(db)
        stale = find_stale_offers(db, stale_days=stale_days)
        summary = {
            "released_bookings": released,
            "stale_offers_count": len(stale),
        }
    engine.dispose()
    return summary


if __name__ == "__main__":
    result = run_once()
    print(
        f"Worker completed: {len(result['released_bookings'])} expired hold(s) released, "
        f"{result['stale_offers_count']} stale offer(s) flagged."
    )
