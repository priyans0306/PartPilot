import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

load_dotenv(Path(__file__).resolve().parent / ".env")


def _normalize_database_url(database_url: str) -> str:
    if database_url.startswith("mysql://"):
        return "mysql+pymysql://" + database_url[len("mysql://") :]
    return database_url


def _resolve_database_url() -> str:
    database_url = os.environ.get("DATABASE_URL") or os.environ.get("MYSQL_URL")
    if database_url:
        return _normalize_database_url(database_url)

    mysql_db = os.environ.get("MYSQL_DATABASE", "partpilot")
    user = quote_plus(os.environ.get("MYSQL_USER", "partpilot"))
    password = quote_plus(os.environ.get("MYSQL_PASSWORD", "partpilot"))
    host = os.environ.get("MYSQL_HOST", "127.0.0.1")
    port = os.environ.get("MYSQL_PORT", "3306")
    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{mysql_db}?charset=utf8mb4"


def validate_production_config(config) -> None:
    if config.get("APP_ENV") != "production":
        return

    secret_key = config.get("SECRET_KEY")
    if not secret_key or secret_key == "dev-only-change-in-production" or len(secret_key) < 32:
        raise RuntimeError("Production requires a SECRET_KEY with at least 32 characters.")
    if not config.get("OWNER_PASSWORD_HASH"):
        raise RuntimeError("Production requires OWNER_PASSWORD_HASH.")
    if not config.get("SESSION_COOKIE_SECURE"):
        raise RuntimeError("Production requires SESSION_COOKIE_SECURE=1.")
    if config.get("SHOW_DEMO_BANNER"):
        raise RuntimeError("Production requires SHOW_DEMO_BANNER=0.")
    if not config.get("MSG91_AUTH_KEY") or not config.get("MSG91_TEMPLATE_ID"):
        raise RuntimeError("Production requires MSG91_AUTH_KEY and MSG91_TEMPLATE_ID.")
    if not 1 <= config.get("OTP_EXPIRY_MINUTES", 5) <= 10080:
        raise RuntimeError("Production OTP_EXPIRY_MINUTES must be between 1 and 10080.")

    database_url = make_url(config["SQLALCHEMY_DATABASE_URI"])
    if database_url.get_backend_name() != "mysql" or database_url.host in (
        None,
        "localhost",
        "127.0.0.1",
    ):
        raise RuntimeError("Production requires a reachable, non-local MySQL database.")


class Config:
    APP_ENV = os.environ.get(
        "APP_ENV",
        "production" if os.environ.get("RAILWAY_ENVIRONMENT") else "development",
    )
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-in-production")
    DATABASE_URL = _resolve_database_url()
    SQLALCHEMY_DATABASE_URI = DATABASE_URL
    OWNER_PASSWORD_HASH = os.environ.get("OWNER_PASSWORD_HASH", "")
    MSG91_AUTH_KEY = os.environ.get("MSG91_AUTH_KEY", "")
    MSG91_TEMPLATE_ID = os.environ.get("MSG91_TEMPLATE_ID", "")
    OWNER_LOGIN_MAX_ATTEMPTS = int(os.environ.get("OWNER_LOGIN_MAX_ATTEMPTS", "5"))
    OWNER_LOGIN_WINDOW_MINUTES = int(os.environ.get("OWNER_LOGIN_WINDOW_MINUTES", "15"))

    # Environment / demo flags
    SHOW_DEMO_BANNER = os.environ.get(
        "SHOW_DEMO_BANNER", "0" if APP_ENV == "production" else "1"
    ) == "1"
    DEMO_TODAY = os.environ.get("DEMO_TODAY")  # Optional ISO date for deterministic runs

    # Security & session cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get(
        "SESSION_COOKIE_SECURE", "1" if APP_ENV == "production" else "0"
    ) == "1"
    WTF_CSRF_ENABLED = os.environ.get("WTF_CSRF_ENABLED", "1") == "1"

    # Domain rules
    HOLD_HOURS = int(os.environ.get("HOLD_HOURS", "48"))
    STALE_STOCK_DAYS = int(os.environ.get("STALE_STOCK_DAYS", "2"))
    LOW_STOCK_THRESHOLD = int(os.environ.get("LOW_STOCK_THRESHOLD", "3"))
    OTP_EXPIRY_MINUTES = int(os.environ.get("OTP_EXPIRY_MINUTES", "5"))
    OTP_MAX_ATTEMPTS = int(os.environ.get("OTP_MAX_ATTEMPTS", "5"))
    OTP_RATE_LIMIT_WINDOW_MINUTES = int(os.environ.get("OTP_RATE_LIMIT_WINDOW_MINUTES", "15"))
    OTP_RATE_LIMIT_MAX_REQUESTS = int(os.environ.get("OTP_RATE_LIMIT_MAX_REQUESTS", "5"))
    DEFAULT_FEE_BPS = int(os.environ.get("DEFAULT_FEE_BPS", "200"))  # 2.00% on parts sold
    MAX_CSV_BYTES = int(os.environ.get("MAX_CSV_BYTES", str(1024 * 1024)))  # 1 MB


class TestConfig(Config):
    TESTING = True
    APP_ENV = "testing"
    SESSION_COOKIE_SECURE = False
