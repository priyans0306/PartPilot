import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

MSG91_OTP_ENDPOINT = "https://control.msg91.com/api/v5/otp"


class OtpDeliveryError(Exception):
    """Raised when MSG91 cannot accept an OTP SMS request."""


def send_otp(
    phone: str,
    code: str,
    auth_key: str,
    template_id: str,
    expiry_minutes: int,
) -> None:
    query = urlencode(
        {
            "template_id": template_id,
            "mobile": f"91{phone}",
            "otp": code,
            "otp_length": 6,
            "otp_expiry": expiry_minutes,
            "realTimeResponse": 1,
        }
    )
    request = Request(
        f"{MSG91_OTP_ENDPOINT}?{query}",
        data=json.dumps({}).encode("utf-8"),
        headers={
            "authkey": auth_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=10) as response:
            response_body = response.read().decode("utf-8")
            status = response.status
    except HTTPError as exc:
        raise OtpDeliveryError(f"MSG91 returned HTTP {exc.code}.") from exc
    except (TimeoutError, URLError) as exc:
        raise OtpDeliveryError("MSG91 could not be reached.") from exc
    except UnicodeDecodeError as exc:
        raise OtpDeliveryError("MSG91 returned an invalid response.") from exc

    if status < 200 or status >= 300:
        raise OtpDeliveryError(f"MSG91 returned HTTP {status}.")

    try:
        result = json.loads(response_body)
    except json.JSONDecodeError as exc:
        raise OtpDeliveryError("MSG91 returned an invalid response.") from exc

    response_type = result.get("type") if isinstance(result, dict) else None
    if not isinstance(response_type, str) or response_type.lower() != "success":
        raise OtpDeliveryError("MSG91 rejected the OTP request.")
