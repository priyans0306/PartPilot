import os
from datetime import date, datetime, timezone
from flask import Flask, current_app, g, session
from sqlalchemy import text

from config import Config, validate_production_config
from app.db import make_engine, make_session_factory
from app.models import SUPPORTED_TIERS, Dealer, PartOffer
from app.security import get_csrf_token, get_current_user, verify_csrf


def app_today() -> date:
    v = current_app.config.get("DEMO_TODAY") or os.environ.get("DEMO_TODAY")
    return date.fromisoformat(v) if v else date.today()


def create_app(config_class=Config, config_overrides: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder="../templates",
        static_folder="../static",
    )
    app.config.from_object(config_class)
    if config_overrides:
        app.config.update(config_overrides)
    validate_production_config(app.config)

    engine = make_engine(app.config["SQLALCHEMY_DATABASE_URI"])
    session_factory = make_session_factory(engine)
    app.extensions["engine"] = engine
    app.extensions["session_factory"] = session_factory

    @app.before_request
    def _open_db_and_check_csrf():
        g.db = session_factory()
        verify_csrf()

    @app.teardown_appcontext
    def _close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()
        session_factory.remove()

    @app.template_filter("inr")
    def inr(paise: int) -> str:
        rupees, p = divmod(int(paise), 100)
        s = str(rupees)
        if len(s) > 3:
            head, tail, groups = s[:-3], s[-3:], []
            while len(head) > 2:
                groups.insert(0, head[-2:])
                head = head[:-2]
            if head:
                groups.insert(0, head)
            s = ",".join(groups + [tail])
        return "\u20b9" + s + (".%02d" % p if p else "")

    @app.template_filter("day_label")
    def day_label(val) -> str:
        d = date.fromisoformat(val) if isinstance(val, str) else val
        return d.strftime("%a %d %b %Y")

    @app.template_filter("day_short")
    def day_short(val) -> str:
        d = date.fromisoformat(val) if isinstance(val, str) else val
        return d.strftime("%a %d %b")

    @app.template_filter("hour_str")
    def hour_str(h: int) -> str:
        return f"{int(h):02d}:00"

    @app.template_filter("age_label")
    def age_label(dt: datetime | None) -> str:
        if dt is None:
            return "Unknown"
        now = datetime.now(timezone.utc)
        ts = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        diff = now - ts
        if diff.days >= 1:
            return f"{diff.days}d ago"
        hours = int(diff.total_seconds() // 3600)
        if hours >= 1:
            return f"{hours}h ago"
        mins = max(1, int(diff.total_seconds() // 60))
        return f"{mins}m ago"

    @app.get("/health")
    def health():
        g.db.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.context_processor
    def inject_globals():
        user = get_current_user()
        b = session.get("basket") or {}
        lines = b.get("lines") or []
        basket_count = sum(int(ln.get("qty", 0)) for ln in lines)
        cart_summary = None
        if basket_count > 0 and b.get("dealer_id"):
            dealer = g.db.query(Dealer).filter_by(id=b["dealer_id"]).first()
            total_paise = 0
            for ln in lines:
                offer = (
                    g.db.query(PartOffer)
                    .filter_by(id=ln.get("offer_id"))
                    .filter(PartOffer.tier.in_(SUPPORTED_TIERS))
                    .first()
                )
                if offer:
                    total_paise += offer.price_paise * int(ln.get("qty", 0))
            if dealer:
                cart_summary = {
                    "count": basket_count,
                    "dealer_name": dealer.name,
                    "dealer_area": dealer.area,
                    "total_paise": total_paise,
                }
        return {
            "csrf_token": get_csrf_token,
            "current_user": user,
            "is_site_owner": bool(session.get("site_owner_authenticated")),
            "basket_count": basket_count,
            "nav_car_id": b.get("car_id") or 1,
            "cart_summary": cart_summary,
            "just_added": session.pop("just_added", None),
            "show_demo_banner": app.config.get("SHOW_DEMO_BANNER", False),
            "is_dev_mode": app.config.get("APP_ENV") in ("development", "testing"),
        }

    from app.auth.routes import bp as auth_bp
    from app.catalogue.routes import bp as catalogue_bp
    from app.owner.routes import bp as owner_bp
    from app.dealer.routes import bp as dealer_bp
    from app.admin.routes import bp as admin_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(catalogue_bp)
    app.register_blueprint(owner_bp)
    app.register_blueprint(dealer_bp)
    app.register_blueprint(admin_bp)

    return app
