import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")


def _resolve_database_url() -> str:
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    mysql_db = os.environ.get("MYSQL_DATABASE", "partpilot")
    user = quote_plus(os.environ.get("MYSQL_USER", "partpilot"))
    password = quote_plus(os.environ.get("MYSQL_PASSWORD", "partpilot"))
    host = os.environ.get("MYSQL_HOST", "127.0.0.1")
    port = os.environ.get("MYSQL_PORT", "3306")
    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{mysql_db}?charset=utf8mb4"


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-in-production")
    DATABASE_URL = _resolve_database_url()
    SQLALCHEMY_DATABASE_URI = DATABASE_URL
    OWNER_PASSWORD_HASH = os.environ.get("OWNER_PASSWORD_HASH", "")
    OWNER_LOGIN_MAX_ATTEMPTS = int(os.environ.get("OWNER_LOGIN_MAX_ATTEMPTS", "5"))
    OWNER_LOGIN_WINDOW_MINUTES = int(os.environ.get("OWNER_LOGIN_WINDOW_MINUTES", "15"))

    # Environment / demo flags
    APP_ENV = os.environ.get("APP_ENV", "development")
    SHOW_DEMO_BANNER = os.environ.get("SHOW_DEMO_BANNER", "1") == "1"
    DEMO_TODAY = os.environ.get("DEMO_TODAY")  # Optional ISO date for deterministic runs

    # Security & session cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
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
