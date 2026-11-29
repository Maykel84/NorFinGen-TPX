"""Foreign currency on supplier documents - round 4, step 5 (decision D3, narrowed on 2026-11-29).

The prices and amounts of the generator stay in NOK (margins, COGS and every total are untouched). What changes is how a supplier document
of a foreign supplier is described and paid:

  * Microsoft Norge AS (L01) invoices in USD, Crayon Group AS (L10) in EUR. Every document (purchase invoice or COGS accrual) of these two
    carries the currency, the rate and the amount in that currency: foreign = gross NOK / rate, where the rate is the NORGES BANK rate of the
    business day BEFORE the booking day (the last published rate strictly before it; "kurs z dnia poprzedniego"). The NOK amount booked is unchanged.
  * The invoice is PAID in the foreign amount, so the NOK that leaves the bank is foreign x the rate of the day before the PAYMENT day. The
    difference to what was booked is the realised exchange difference: a loss is Dr 8160, a gain Cr 8060 (both below EBIT).
  * At every 31 December the foreign liabilities still open are revalued to the closing rate (Dr/Cr 2400 against 8160/8060); the entry is reversed on
    the first working day of January, so the payment compares with the ORIGINAL booked amount. (generators/fx_revaluation.py)

The rates are real: `seed/fx_rates_nok.csv` is Norges Bank's daily spot (data.norges-bank.no, dataset EXR, 14:15 CET) from 2018-12-20 to 2026-11-27.
Beyond the end of the file the last rate is held (update it with tools/update_fx_rates.py). Pure functions: no randomness, nothing read from a database.
"""

from __future__ import annotations

import bisect
import csv
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional

from norfingen.seed.roster import numeric_id

RATES_FILE = Path(__file__).resolve().parents[1] / "seed" / "fx_rates_nok.csv"
CURRENCIES = ("USD", "EUR")

# supplier number -> invoice currency (everyone else is invoiced in NOK)
SUPPLIER_CURRENCY: dict[str, str] = {"L01": "USD", "L10": "EUR"}
FOREIGN_SUPPLIER_IDS: dict[int, str] = {numeric_id(number): currency for number, currency in SUPPLIER_CURRENCY.items()}

ACCOUNT_FX_GAIN = 8060  # Valutagevinst
ACCOUNT_FX_LOSS = 8160  # Valutatap


@dataclass(frozen=True)
class ForeignTerms:
    currency: str
    rate: float  # NOK per 1 unit of the currency, the Norges Bank rate of the day before the booking day
    amount: float  # the gross amount in the currency (rounded to the cent)
    rate_date: date  # the business day the rate is from


@lru_cache(maxsize=1)
def _table() -> tuple[list[date], dict[str, list[float]]]:
    dates: list[date] = []
    columns: dict[str, list[float]] = {c: [] for c in CURRENCIES}
    with RATES_FILE.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            dates.append(date.fromisoformat(row["date"]))
            for currency in CURRENCIES:
                columns[currency].append(float(row[currency]))
    return dates, columns


def rates() -> list[tuple[date, float, float]]:
    """(date, USD, EUR) rows of the bundled file - what ref_currencies is seeded from."""
    dates, columns = _table()
    return [(d, columns["USD"][i], columns["EUR"][i]) for i, d in enumerate(dates)]


def rate_before(currency: str, on_date: date) -> tuple[float, date]:
    """(rate, the day it is from): the last Norges Bank rate STRICTLY before `on_date`. Before the file starts, its first rate."""
    dates, columns = _table()
    index = bisect.bisect_left(dates, on_date) - 1
    index = max(index, 0)
    return columns[currency][index], dates[index]


def currency_of(supplier_id: int) -> Optional[str]:
    return FOREIGN_SUPPLIER_IDS.get(supplier_id)


def foreign_terms(supplier_id: int, gross_nok: float, booking_date: date) -> Optional[ForeignTerms]:
    """The foreign-currency description of a document of a foreign supplier; None for a supplier invoiced in NOK."""
    currency = currency_of(supplier_id)
    if currency is None:
        return None
    rate, rate_date = rate_before(currency, booking_date)
    return ForeignTerms(currency, rate, round(gross_nok / rate, 2), rate_date)


def settlement_nok(terms: ForeignTerms, payment_date: date) -> float:
    """What leaves the bank when the document is paid: the foreign amount at the rate of the day before the payment day."""
    rate, _ = rate_before(terms.currency, payment_date)
    return round(terms.amount * rate, 2)


def revalued_nok(terms: ForeignTerms, on_date: date) -> float:
    """The NOK value of the foreign liability at the closing rate of `on_date` (the last rate up to and INCLUDING that day)."""
    dates, columns = _table()
    index = max(bisect.bisect_right(dates, on_date) - 1, 0)
    return round(terms.amount * columns[terms.currency][index], 2)
