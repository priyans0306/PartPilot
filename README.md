# PartPilot (Real Product Architecture)

**PartPilot** (*Know the part. Know the price. Book the bay.*) — car owners compare Genuine OEM and OES spare-part prices (incl. 18% GST) and live dealership stock, then reserve a workshop bay only when every part will be on the shelf.

## Architecture

- `app/`: Flask app factory + blueprints (`auth`, `catalogue`, `owner`, `dealer`, `admin`)
- `app/services/`: domain logic (`booking.py`, `holds.py`, `csv_import.py`, `otp.py`, `billing.py`, `notify.py`)
- `app/models.py` & `migrations/`: SQLAlchemy 2.0 models + Alembic migrations for MySQL
- `worker.py`: scheduled hold-expiration & stale-stock check runner
- `seed_demo.py`: standalone demo/staging fixture loader (never auto-loaded in production)

## Local Setup

```bash
python -m pip install -r requirements.txt
python -m alembic upgrade head
python seed_demo.py
python run.py
```

Open `http://127.0.0.1:5000`.

### MySQL Configuration

- Create a MySQL database named `partpilot` (or set `MYSQL_DATABASE` to an existing database), then configure the connection:

  - `MYSQL_HOST`: MySQL host (defaults to `127.0.0.1`)
  - `MYSQL_PORT`: MySQL port (defaults to `3306`)
  - `MYSQL_DATABASE`: database name (defaults to `partpilot`)
  - `MYSQL_USER` / `MYSQL_PASSWORD`: credentials (defaults to `partpilot` / `partpilot` for local development)
  - `DATABASE_URL`: optional full SQLAlchemy URL; when set, it overrides the `MYSQL_*` settings

The app and Alembic use `mysql+pymysql` with `utf8mb4`.
The project loads a root `.env` file automatically; environment variables already set by the operating system take precedence. URL-encode special characters in `DATABASE_URL` credentials (for example, `@` as `%40`).

### Deploy on Railway

1. Create a Railway project from this GitHub repository and add a MySQL service.
2. In the web service's Variables, set `MYSQL_URL` to a reference to the database service's `MYSQL_URL` (for example, `${{MySQL.MYSQL_URL}}`, replacing `MySQL` with the exact service name). The app converts Railway's `mysql://` URL to the PyMySQL driver URL it needs.
3. Configure these web-service variables:

   - `APP_ENV=production`
   - `SECRET_KEY`: generate a random value of at least 32 characters
   - `OWNER_PASSWORD_HASH`: generate locally with `python set_owner_password.py`
   - `SHOW_DEMO_BANNER=0`
   - `SESSION_COOKIE_SECURE=1`
   - `WTF_CSRF_ENABLED=1`
   - `MSG91_AUTH_KEY` and `MSG91_TEMPLATE_ID`: use your MSG91 auth key and approved OTP template ID

   Enter secrets directly in Railway, not in GitHub or this README. The MSG91 OTP template must be approved for India/DLT and contain MSG91's `##OTP##` variable. See the [MSG91 SendOTP API documentation](https://docs.msg91.com/otp/sendotp).
4. Set the web service's pre-deploy command to `python -m alembic upgrade head`. Use the included `Procfile` start command and set the service health-check path to `/health`.
5. Generate a public domain in the service's Networking settings.

A fresh Railway MySQL service starts with an empty database; migrations create tables but do not transfer local records or catalogue data. Import production data only from a reviewed backup. Do not run `seed_demo.py` in production because it resets the configured database and loads demo records.

### Portals and demo catalogue

- Customers use `/auth/login`; dealership staff use the separate `/dealer/login` portal.
- Dealerships can request access at `/dealer/request-access`. Requests include city/state and one of the 1-, 4-, 6-, or 12-month packages; the site owner reviews requests at `/admin/`.
- Packages use the default rate of ₹4,999 per month (₹4,999, ₹19,996, ₹29,994, or ₹59,988 per term). Dealers see their active plan and an in-app dashboard reminder during the final 7 days and after expiry. Owners can start or renew a package from the admin portal.
- Customers can filter active dealerships by state and city. Owners can update existing dealership locations in the admin portal.
- Location filters include India's states/UTs and cities, towns, and districts, not only places with a currently active dealership. The offline India location database is derived from [Countries States Cities Database](https://github.com/dr5hn/countries-states-cities-database), distributed under [ODbL 1.0](./app/data/ODbL-1.0.txt), and attributed as “Data by Countries States Cities Database.”
- Dealer staff can stock a compatible part already in the shared catalogue by part number, or add a new shared catalogue part. Prices and stock offers remain scoped to that dealership.
- Customer, dealer, and owner sign-in fields use separate browser autofill sections; credentials are not displayed across portals.
- Owner removal permanently deletes a dealership's staff, offers, bookings, and related history after the owner confirms the exact dealership name. Deactivation is available when records should be retained.
- Configure owner access by running `python set_owner_password.py` in a terminal and copying its generated `OWNER_PASSWORD_HASH` line into the ignored `.env` file. The raw password is never stored in the repository.
- Demo vehicle fitments and offer prices are illustrative only. Replace them with verified catalogue data before using them for real vehicle compatibility or pricing.
- `python seed_demo.py` resets the configured database and loads demo dealers, staff, cars, parts, and stock. It keeps only dealer staff demo accounts.

Tests use a temporary SQLite database; SQLite remains available by explicitly setting `DATABASE_URL`.

### Other Environment Variables

- `SECRET_KEY`: Flask session & OTP HMAC secret
- `APP_ENV`: `development` (enables dev OTP display & quick role switch) or `production`
- `MSG91_AUTH_KEY` / `MSG91_TEMPLATE_ID`: required in production to deliver OTP SMS
- `DEMO_TODAY`: optional ISO date override (e.g. `2026-12-17`) for deterministic rehearsals
- `SHOW_DEMO_BANNER`: `1` on staging/demo, `0` in production

## Run Tests

```bash
python -m pytest -v
```
