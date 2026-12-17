from config import _resolve_database_url


def test_database_url_defaults_to_mysql(monkeypatch):
    for variable in (
        "DATABASE_URL",
        "MYSQL_DATABASE",
        "MYSQL_USER",
        "MYSQL_PASSWORD",
        "MYSQL_HOST",
        "MYSQL_PORT",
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
