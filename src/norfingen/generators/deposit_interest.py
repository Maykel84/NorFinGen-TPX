"""Round 5b (#12): interest on the company's bank deposit.

    Dr 1910 Bankinnskudd
    Cr 8040 Renteinntekt bank

Booked on the last working day of the month on the balance at the START of the month (so re-running a day cannot change the amount), at the
Norges Bank key policy rate minus the bank's margin of 0.5 percentage points, never below zero. The rate is a step table in code: the decisions
taken from data.norges-bank.no, series IR/B.KPRA.SD.R, fetched 2026-12-27. A later change of the rate is added as a new row.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Optional

from norfingen.generators.voucher import Posting, Voucher, VoucherType, acct, assert_voucher_valid
from norfingen.seed.payroll import last_working_day

ACCOUNT_DEPOSIT_INTEREST = 8040
ACCOUNT_BANK = 1910
BANK_MARGIN_PP = 0.5

POLICY_RATE_CHANGES: list[tuple[date, float]] = [
    (date(2019, 1, 1), 0.75), (date(2019, 3, 22), 1.0), (date(2019, 6, 21), 1.25), (date(2019, 9, 20), 1.5), (date(2020, 3, 16), 1.0),
    (date(2020, 3, 23), 0.25), (date(2020, 5, 8), 0.0), (date(2021, 9, 24), 0.25), (date(2021, 12, 17), 0.5), (date(2022, 3, 25), 0.75),
    (date(2022, 6, 24), 1.25), (date(2022, 8, 19), 1.75), (date(2022, 9, 23), 2.25), (date(2022, 11, 4), 2.5), (date(2022, 12, 16), 2.75),
    (date(2023, 3, 24), 3.0), (date(2023, 5, 5), 3.25), (date(2023, 6, 23), 3.75), (date(2023, 8, 18), 4.0), (date(2023, 9, 22), 4.25),
    (date(2023, 12, 15), 4.5), (date(2025, 6, 20), 4.25), (date(2025, 9, 19), 4.0), (date(2026, 5, 8), 4.25), (date(2026, 9, 25), 4.5),
]


def policy_rate(on: date) -> float:
    return [rate for start, rate in POLICY_RATE_CHANGES if start <= on][-1]


def deposit_interest(year: int, month: int, balance: float) -> float:
    """The month's interest on `balance`, day by day (actual/365)."""
    if balance <= 0:
        return 0.0
    days = calendar.monthrange(year, month)[1]
    rates = sum(max(policy_rate(date(year, month, d)) - BANK_MARGIN_PP, 0.0) for d in range(1, days + 1))
    return round(balance * rates / 100 / 365, 2)


def deposit_interest_voucher(on_date: date, balance_at_month_start: float) -> Optional[Voucher]:
    """None on any day but the last working day of the month, and when nothing is earned."""
    if on_date != last_working_day(on_date.year, on_date.month):
        return None
    amount = deposit_interest(on_date.year, on_date.month, balance_at_month_start)
    if amount <= 0:
        return None
    voucher = Voucher(
        date=on_date,
        description=f"Renteinntekt bankinnskudd {on_date.year}-{on_date.month:02d}",
        voucherType=VoucherType.BANK,
        postings=[Posting(date=on_date, account=acct(ACCOUNT_BANK), amount=amount),
                  Posting(date=on_date, account=acct(ACCOUNT_DEPOSIT_INTEREST), amount=-amount)],
    )
    assert_voucher_valid(voucher)
    return voucher


def month_opening_date(on_date: date) -> date:
    """The last day whose ledger counts towards the month's opening balance."""
    return date(on_date.year, on_date.month, 1) - timedelta(days=1)
