import csv
import io
import json

from app.models import SUPPORTED_TIERS, AuditLog, Car, Fitment, Part, PartOffer, utcnow

VALID_TIERS = set(SUPPORTED_TIERS)
REQUIRED_COLUMNS = {"part_no", "tier", "price_inr", "on_hand"}


class CsvValidationResult:
    def __init__(self, valid_rows: list[dict], errors: list[dict], warnings: list[str]):
        self.valid_rows = valid_rows
        self.errors = errors
        self.warnings = warnings

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0


def parse_and_validate_csv(
    db,
    dealer_id: int,
    raw_bytes: bytes,
    max_bytes: int = 1024 * 1024,
    brand: str | None = None,
) -> CsvValidationResult:
    """Validate an uploaded dealer stock CSV atomically and return row-by-row errors and warnings."""
    if not raw_bytes:
        return CsvValidationResult([], [{"row": 0, "column": "file", "reason": "CSV file is empty."}], [])
    if len(raw_bytes) > max_bytes:
        return CsvValidationResult(
            [],
            [{"row": 0, "column": "file", "reason": f"File exceeds {max_bytes // 1024} KB limit."}],
            [],
        )

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return CsvValidationResult(
            [], [{"row": 0, "column": "file", "reason": "File must be UTF-8 encoded CSV."}], []
        )

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return CsvValidationResult(
            [], [{"row": 0, "column": "header", "reason": "Missing CSV header row."}], []
        )

    headers = {h.strip() for h in reader.fieldnames if h}
    missing = REQUIRED_COLUMNS - headers
    if missing:
        return CsvValidationResult(
            [],
            [{"row": 1, "column": ",".join(sorted(missing)), "reason": "Missing required column(s)."}],
            [],
        )

    parts_by_no = {p.part_no.upper(): p for p in db.query(Part).all()}
    brand_part_ids = None
    if brand:
        brand_part_ids = {
            row[0]
            for row in db.query(Fitment.part_id)
            .join(Car, Car.id == Fitment.car_id)
            .filter(Car.brand == brand)
            .distinct()
            .all()
        }
    existing_offers = {
        (o.part_id, o.tier): o
        for o in db.query(PartOffer).filter_by(dealer_id=dealer_id).all()
    }

    valid_rows = []
    errors = []
    warnings = []
    seen_keys = set()

    for idx, raw_row in enumerate(reader, start=2):
        row = {(k or "").strip(): (v or "").strip() for k, v in raw_row.items()}
        part_no = row.get("part_no", "").upper()
        tier = row.get("tier", "").lower()

        part = parts_by_no.get(part_no)
        if not part_no or part is None:
            errors.append({"row": idx, "column": "part_no", "reason": f"Unknown part_no '{part_no}'."})
            continue
        if brand_part_ids is not None and part.id not in brand_part_ids:
            errors.append(
                {
                    "row": idx,
                    "column": "part_no",
                    "reason": f"Part '{part_no}' is not fit for any {brand} model.",
                }
            )
            continue

        if tier not in VALID_TIERS:
            errors.append(
                {"row": idx, "column": "tier", "reason": "tier must be genuine or oes."}
            )
            continue

        if (part.id, tier) in seen_keys:
            errors.append(
                {"row": idx, "column": "part_no", "reason": f"Duplicate ({part_no}, {tier}) in CSV."}
            )
            continue
        seen_keys.add((part.id, tier))

        try:
            price_inr = float(row.get("price_inr", ""))
            if price_inr <= 0:
                raise ValueError
            price_paise = int(round(price_inr * 100))
        except ValueError:
            errors.append({"row": idx, "column": "price_inr", "reason": "price_inr must be a number > 0."})
            continue

        try:
            on_hand = int(row.get("on_hand", ""))
            if on_hand < 0:
                raise ValueError
        except ValueError:
            errors.append({"row": idx, "column": "on_hand", "reason": "on_hand must be a whole number >= 0."})
            continue

        incoming_raw = row.get("incoming", "")
        try:
            incoming = int(incoming_raw) if incoming_raw != "" else 0
            if incoming < 0:
                raise ValueError
        except ValueError:
            errors.append({"row": idx, "column": "incoming", "reason": "incoming must be a whole number >= 0."})
            continue

        arrival_raw = row.get("arrival_days", "")
        try:
            arrival_days = int(arrival_raw) if arrival_raw != "" else 0
            if arrival_days < 0:
                raise ValueError
        except ValueError:
            errors.append(
                {"row": idx, "column": "arrival_days", "reason": "arrival_days must be a whole number >= 0."}
            )
            continue

        if incoming > 0 and arrival_days <= 0:
            errors.append(
                {
                    "row": idx,
                    "column": "arrival_days",
                    "reason": "arrival_days must be > 0 when incoming > 0.",
                }
            )
            continue

        prev = existing_offers.get((part.id, tier))
        if prev is not None and prev.price_paise > 0:
            ratio = abs(price_paise - prev.price_paise) / prev.price_paise
            if ratio > 0.5:
                warnings.append(
                    f"Row {idx} ({part.part_no} {tier}): price changes by {ratio * 100:.0f}% "
                    f"(₹{prev.price_paise // 100} → ₹{price_paise // 100})."
                )

        valid_rows.append(
            {
                "part_id": part.id,
                "part_no": part.part_no,
                "tier": tier,
                "price_paise": price_paise,
                "on_hand": on_hand,
                "incoming": incoming,
                "arrival_days": arrival_days,
            }
        )

    if not valid_rows and not errors:
        errors.append({"row": 0, "column": "file", "reason": "CSV contains no data rows."})

    return CsvValidationResult(valid_rows, errors, warnings)


def apply_csv_rows(db, dealer_id: int, valid_rows: list[dict], actor_id: int) -> int:
    """Apply validated CSV rows atomically (all-or-nothing) and append an audit_log entry."""
    now = utcnow()
    for r in valid_rows:
        offer = (
            db.query(PartOffer)
            .filter_by(dealer_id=dealer_id, part_id=r["part_id"], tier=r["tier"])
            .first()
        )
        if offer is None:
            offer = PartOffer(
                dealer_id=dealer_id,
                part_id=r["part_id"],
                tier=r["tier"],
                price_paise=r["price_paise"],
                on_hand=r["on_hand"],
                incoming=r["incoming"],
                arrival_days=r["arrival_days"],
                updated_at=now,
            )
            db.add(offer)
        else:
            offer.price_paise = r["price_paise"]
            offer.on_hand = r["on_hand"]
            offer.incoming = r["incoming"]
            offer.arrival_days = r["arrival_days"]
            offer.updated_at = now

    db.add(
        AuditLog(
            actor_id=actor_id,
            action="csv_upload",
            target_type="dealer",
            target_id=str(dealer_id),
            details=json.dumps({"rows_updated": len(valid_rows)}),
        )
    )
    db.commit()
    return len(valid_rows)
