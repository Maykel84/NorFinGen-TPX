"""Validation and serialisation helpers. Every user-supplied value is validated here and then passed to Postgres as a bind parameter.
SQL text is built only from string literals in queries.py; no user value is ever interpolated into SQL."""

import datetime as dt
import re
from decimal import Decimal
from typing import Any

MAX_ROWS = 200
DEFAULT_ROWS = 50
MAX_MONTH_SPAN = 120  # months a single call may cover

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_SEARCH_RE = re.compile(r"[^\w .,&'\-/]", re.UNICODE)


class InputError(ValueError):
    """Invalid tool argument; the message is safe and useful to show to the model."""


def month(value: str | None, name: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not _MONTH_RE.match(value):
        raise InputError(f"{name} must have the format YYYY-MM (for example 2025-03), got {value!r}.")
    return value


def date(value: str | None, name: str) -> dt.date | None:
    if value is None or value == "":
        return None
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise InputError(f"{name} must have the format YYYY-MM-DD (for example 2025-03-31), got {value!r}.") from None


def month_span(start: str | None, end: str | None) -> None:
    if start and end:
        if start > end:
            raise InputError(f"from ({start}) is after to ({end}).")
        months = (int(end[:4]) - int(start[:4])) * 12 + int(end[5:]) - int(start[5:]) + 1
        if months > MAX_MONTH_SPAN:
            raise InputError(f"The range covers {months} months; the maximum per call is {MAX_MONTH_SPAN}. Use a coarser granularity or split the range.")


def date_span(start: dt.date | None, end: dt.date | None) -> None:
    if start and end and start > end:
        raise InputError(f"from_date ({start}) is after to_date ({end}).")


def limit(value: int | None, default: int = DEFAULT_ROWS) -> int:
    if value is None:
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise InputError(f"limit must be an integer, got {value!r}.") from None
    if number < 1:
        raise InputError("limit must be at least 1.")
    return min(number, MAX_ROWS)


def choice(value: str | None, allowed: tuple[str, ...], name: str, default: str | None = None) -> str | None:
    if value is None or value == "":
        return default
    if value not in allowed:
        raise InputError(f"{name} must be one of: {', '.join(allowed)}; got {value!r}.")
    return value


def search_text(value: str | None, name: str = "search") -> str | None:
    """Free text for ILIKE: stripped of wildcard characters and limited in length."""
    if value is None or value.strip() == "":
        return None
    cleaned = _SEARCH_RE.sub("", value).strip()
    if not cleaned:
        raise InputError(f"{name} contains no usable characters.")
    return cleaned[:60]


def integer(value: int | None, name: str, minimum: int = 0, maximum: int = 10_000_000) -> int | None:
    if value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise InputError(f"{name} must be an integer, got {value!r}.") from None
    if not minimum <= number <= maximum:
        raise InputError(f"{name} must be between {minimum} and {maximum}.")
    return number


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def rows_to_dicts(records: list[Any]) -> list[dict[str, Any]]:
    return [{key: jsonable(val) for key, val in dict(rec).items()} for rec in records]
