import re
import pytest

from sqlalchemy.orm import sessionmaker

from app import create_app
from app.db import make_engine, make_session_factory
from config import TestConfig
from seed_demo import seed_database


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{(tmp_path / 'test_partpilot.db').as_posix()}"


@pytest.fixture
def app(db_url):
    seed_database(db_url, include_test_users=True)
    application = create_app(
        TestConfig,
        {
            "SQLALCHEMY_DATABASE_URI": db_url,
            "DATABASE_URL": db_url,
            "DEMO_TODAY": "2026-12-17",
            "SECRET_KEY": "test-secret-key",
        },
    )
    yield application
    application.extensions["engine"].dispose()


@pytest.fixture
def db_session(app):
    TestSession = sessionmaker(
        bind=app.extensions["engine"],
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    with TestSession() as s:
        yield s


@pytest.fixture
def client(app):
    with app.test_client() as c:
        yield c


def get_csrf(client, path="/auth/login") -> str:
    resp = client.get(path)
    html = resp.get_data(as_text=True)
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, f"CSRF token not found on {path}"
    return m.group(1)


def login_as(client, user_id: int):
    token = get_csrf(client, "/auth/login")
    return client.post(
        "/auth/demo-login",
        data={"csrf_token": token, "user_id": user_id},
        follow_redirects=True,
    )
