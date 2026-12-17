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
- `DEMO_TODAY`: optional ISO date override (e.g. `2026-12-17`) for deterministic rehearsals
- `SHOW_DEMO_BANNER`: `1` on staging/demo, `0` in production

## Run Tests

```bash
python -m pytest -v
```
