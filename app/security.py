from functools import wraps
import secrets
from flask import abort, current_app, g, redirect, request, session, url_for
from app.models import Dealer, User


def get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def verify_csrf() -> None:
    if not current_app.config.get("WTF_CSRF_ENABLED", True):
        return
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("_csrf_token")
        provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not expected or not provided or not secrets.compare_digest(expected, provided):
            abort(403, description="Invalid or missing CSRF token.")


def get_current_user() -> User | None:
    uid = session.get("user_id")
    if not uid:
        return None
    if hasattr(g, "_current_user"):
        return g._current_user
    user = g.db.query(User).filter_by(id=uid).first()
    g._current_user = user
    return user


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if get_current_user() is None:
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return fn(*args, **kwargs)

    return wrapper


def role_required(*roles: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "admin" in roles and session.get("site_owner_authenticated"):
                return fn(*args, **kwargs)

            user = get_current_user()
            if user is None:
                if "admin" in roles:
                    login_endpoint = "auth.owner_login"
                elif "dealer_staff" in roles:
                    login_endpoint = "auth.dealer_login"
                else:
                    login_endpoint = "auth.login"
                return redirect(url_for(login_endpoint, next=request.full_path.rstrip("?")))
            if user.role not in roles:
                abort(403)
            if user.role == "dealer_staff":
                dealer = g.db.query(Dealer).filter_by(id=user.dealer_id).first()
                if dealer is None or not dealer.is_active:
                    abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator
