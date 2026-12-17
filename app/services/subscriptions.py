from calendar import monthrange
from datetime import date


PACKAGE_MONTHS = (1, 4, 6, 12)
MONTHLY_PRICE_INR = 4999


def add_months(start: date, months: int) -> date:
    if months not in PACKAGE_MONTHS:
        raise ValueError(f"Unsupported subscription duration: {months}")
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, monthrange(year, month)[1])
    return date(year, month, day)
