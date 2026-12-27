"""Working-day calendar shared by the generators.

A working day is Monday-Friday. Norwegian public holidays (17 May, Easter,
Christmas, ...) are deliberately NOT modelled - a known simplification kept on
the README backlog ("holidays as days without bank payments"). Keeping this in
one place matters now that payments are shifted to the next working day.
"""

from __future__ import annotations

from datetime import date, timedelta


def is_working_day(d: date) -> bool:
    """Mon-Fri, without Norwegian holidays (simplified)."""
    return d.weekday() < 5


def next_working_day(d: date) -> date:
    """`d` itself if it is a working day, otherwise the following Monday.

    Used for events that the bank books on business days only: customer
    payments and supplier payments. Invoices are NOT shifted - they keep
    their own date, weekends included.
    """
    while not is_working_day(d):
        d += timedelta(days=1)
    return d


def previous_working_day(d: date) -> date:
    """`d` itself if it is a working day, otherwise the preceding Friday.

    For costs booked "by month end" or "mid-month": a weekend date moves BACK so the entry stays in its month."""
    while not is_working_day(d):
        d -= timedelta(days=1)
    return d


def _easter_sunday(year: int) -> date:
    """Gregorian Easter Sunday (anonymous / Meeus algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month = (h + el - 7 * m + 114) // 31
    day = (h + el - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def is_norwegian_public_holiday(d: date) -> bool:
    """New Year, Maundy Thursday, Good Friday, Easter Sunday/Monday, 1 May, 17 May, Ascension, Whit Sunday/Monday, Christmas Day, Boxing Day.

    Round 5a: used by the HOUR generator only (nobody logs hours on a public holiday). `is_working_day` stays Mon-Fri on purpose: it also
    dates bank payments, invoices and payroll, so changing it would move ledger dates (the known simplification, README backlog)."""
    if (d.month, d.day) in {(1, 1), (5, 1), (5, 17), (12, 25), (12, 26)}:
        return True
    return (d - _easter_sunday(d.year)).days in (-3, -2, 0, 1, 39, 49, 50)


def is_hours_day(d: date) -> bool:
    """A day on which people log hours: Mon-Fri and not a Norwegian public holiday."""
    return is_working_day(d) and not is_norwegian_public_holiday(d)
