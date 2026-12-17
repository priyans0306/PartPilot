from getpass import getpass
import hashlib
import hmac
import secrets
import string


def generate_password_hash(password: str) -> str:
    salt = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(16))
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=32768,
        r=8,
        p=1,
        dklen=64,
        maxmem=128 * 1024 * 1024,
    ).hex()
    return f"scrypt:32768:8:1${salt}${digest}"


def main() -> None:
    password = getpass("New site-owner password (12+ characters): ")
    confirmation = getpass("Confirm site-owner password: ")
    if len(password) < 12:
        raise SystemExit("Password must be at least 12 characters.")
    if not hmac.compare_digest(
        password.encode("utf-8"), confirmation.encode("utf-8")
    ):
        raise SystemExit("Passwords do not match.")
    print("Add this line to your ignored .env file, then restart the app:")
    print(f"OWNER_PASSWORD_HASH={generate_password_hash(password)}")


if __name__ == "__main__":
    main()
