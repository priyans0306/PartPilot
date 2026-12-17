import pytest

from config import _resolve_database_url, validate_production_config


def test_database_url_defaults_to_mysql(monkeypatch):
    for variable in (
        "DATABASE_URL",
        "MYSQL_DATABASE",
        "MYSQL_USER",
        "MYSQL_PASSWORD",
        "MYSQL_HOST",
        "MYSQL_PORT",
        "MYSQL_URL",
    ):
        monkeypatch.delenv(variable, raising=False)

    assert _resolve_database_url() == (
        "mysql+pymysql://partpilot:partpilot@127.0.0.1:3306/partpilot?charset=utf8mb4"
    )


def test_mysql_url_escapes_credentials_and_database_url_overrides(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("MYSQL_DATABASE", "parts")
    monkeypatch.setenv("MYSQL_USER", "pilot@example.com")
    monkeypatch.setenv("MYSQL_PASSWORD", "p@ss word")
    monkeypatch.setenv("MYSQL_HOST", "db.example")
    monkeypatch.setenv("MYSQL_PORT", "3307")

    assert _resolve_database_url() == (
        "mysql+pymysql://pilot%40example.com:p%40ss+word@db.example:3307/parts?charset=utf8mb4"
    )

    monkeypatch.setenv("DATABASE_URL", "sqlite:///override.db")
    assert _resolve_database_url() == "sqlite:///override.db"


def test_railway_mysql_url_uses_pymysql_driver(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("MYSQL_URL", "mysql://user:password@mysql.railway.internal:3306/app")

    assert _resolve_database_url() == (
        "mysql+pymysql://user:password@mysql.railway.internal:3306/app"
    )


def test_production_config_rejects_local_database():
    config = {
        "APP_ENV": "production",
        "SECRET_KEY": "s" * 48,
        "OWNER_PASSWORD_HASH": "scrypt:hash",
        "SESSION_COOKIE_SECURE": True,
        "SHOW_DEMO_BANNER": False,
        "MSG91_AUTH_KEY": "auth",
        "MSG91_TEMPLATE_ID": "template",
        "SQLALCHEMY_DATABASE_URI": (
            "mysql+pymysql://user:password@127.0.0.1:3306/partpilot"
        ),
    }

    with pytest.raises(RuntimeError, match="non-local MySQL"):
        validate_production_config(config)


def test_production_config_accepts_railway_database():
    config = {
        "APP_ENV": "production",
        "SECRET_KEY": "s" * 48,
        "OWNER_PASSWORD_HASH": "scrypt:hash",
        "SESSION_COOKIE_SECURE": True,
        "SHOW_DEMO_BANNER": False,
        "MSG91_AUTH_KEY": "auth",
        "MSG91_TEMPLATE_ID": "template",
        "SQLALCHEMY_DATABASE_URI": (
            "mysql+pymysql://user:password@mysql.railway.internal:3306/partpilot"
        ),
    }

    validate_production_config(config)
