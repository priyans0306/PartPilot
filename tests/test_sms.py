import json
from urllib.parse import parse_qs, urlsplit

import pytest

from app.services.sms import OtpDeliveryError, send_otp


class FakeResponse:
    status = 200

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.body


def test_send_otp_uses_msg91_otp_template(monkeypatch):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse(b'{"type":"success"}')

    monkeypatch.setattr("app.services.sms.urlopen", fake_urlopen)

    send_otp("9876543210", "123456", "test-auth-key", "test-template", 5)

    request = captured["request"]
    parsed_url = urlsplit(request.full_url)
    assert f"{parsed_url.scheme}://{parsed_url.netloc}{parsed_url.path}" == (
        "https://control.msg91.com/api/v5/otp"
    )
    assert parse_qs(parsed_url.query) == {
        "template_id": ["test-template"],
        "mobile": ["919876543210"],
        "otp": ["123456"],
        "otp_length": ["6"],
        "otp_expiry": ["5"],
        "realTimeResponse": ["1"],
    }
    assert request.headers["Authkey"] == "test-auth-key"
    assert captured["timeout"] == 10
    assert json.loads(request.data) == {}


def test_send_otp_surfaces_msg91_rejection(monkeypatch):
    monkeypatch.setattr(
        "app.services.sms.urlopen",
        lambda *_args, **_kwargs: FakeResponse(b'{"type":"error"}'),
    )

    with pytest.raises(OtpDeliveryError, match="rejected"):
        send_otp("9876543210", "123456", "test-auth-key", "test-template", 5)
