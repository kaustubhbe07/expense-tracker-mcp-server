import calendar
from datetime import date, datetime, timedelta

VALID_FREQUENCIES = ("daily", "weekly", "monthly", "yearly")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def today_str() -> str:
    return date.today().isoformat()


def current_month_str() -> str:
    return date.today().strftime("%Y-%m")


def validate_user_id(user_id: str) -> str:
    clean = user_id.strip()
    if not clean:
        raise ValueError("user_id cannot be empty.")
    if len(clean) > 128:
        raise ValueError("user_id cannot exceed 128 characters.")
    return clean


def validate_date(value: str) -> str:
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d").date()
        return parsed.isoformat()
    except ValueError as exc:
        raise ValueError(f"Invalid date '{value}'. Expected YYYY-MM-DD.") from exc


def validate_month(value: str) -> str:
    v = value.strip()
    if v == "default":
        return v
    try:
        datetime.strptime(v, "%Y-%m")
        return v
    except ValueError as exc:
        raise ValueError(f"Invalid month '{value}'. Expected YYYY-MM or 'default'.") from exc


def month_bounds(month_str: str) -> tuple[str, str]:
    """Return inclusive (start_date, end_date) for a YYYY-MM string."""
    year, month = map(int, month_str.split("-"))
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last_day:02d}"


def previous_month_str(month_str: str) -> str:
    year, month = map(int, month_str.split("-"))
    if month == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{month - 1:02d}"


def validate_amount(amount: float) -> float:
    val = float(amount)
    if val <= 0:
        raise ValueError(f"Amount must be greater than 0, got {amount}.")
    return round(val, 2)


def validate_frequency(frequency: str) -> str:
    clean = frequency.strip().lower()
    if clean not in VALID_FREQUENCIES:
        raise ValueError(f"Invalid frequency '{frequency}'. Must be one of {VALID_FREQUENCIES}.")
    return clean


def advance_date(date_str: str, frequency: str) -> str:
    """Advance a YYYY-MM-DD date by one frequency interval."""
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    if frequency == "daily":
        return (d + timedelta(days=1)).isoformat()
    if frequency == "weekly":
        return (d + timedelta(weeks=1)).isoformat()
    if frequency == "monthly":
        month = d.month + 1
        year = d.year
        if month > 12:
            month = 1
            year += 1
        day = min(d.day, calendar.monthrange(year, month)[1])
        return date(year, month, day).isoformat()
    if frequency == "yearly":
        year = d.year + 1
        day = min(d.day, calendar.monthrange(year, d.month)[1])
        return date(year, d.month, day).isoformat()
    raise ValueError(f"Unsupported frequency '{frequency}'. Must be one of {VALID_FREQUENCIES}.")
