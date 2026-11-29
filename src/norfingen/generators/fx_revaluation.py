"""Year-end revaluation of the foreign supplier liabilities - round 4, step 5.

On 31 December every foreign document (generators/fx.py) that is still unpaid is revalued from its booked NOK amount to the foreign amount at the closing
rate (the last Norges Bank rate up to and including that day). The difference per supplier moves the liability 2400, and the net difference lands on one
exchange account: a higher liability is a loss, Dr 8160; a lower one a gain, Cr 8060. The entry is REVERSED on the first working day of January with the
very same lines turned around, so a later payment compares with the ORIGINAL booked amount and 2400 clears to the cent (gl_checks T35).

    Valutaomregning 2026-12-31:   Dr 8160 X / Cr 2400 (per supplier) X          (X = the net increase of the liability)
    Reversering ... 2027-01-04:   the same lines with the opposite sign

The set of open documents is read by DATE (booked on or before 31 December, not paid by then), so re-running a day cannot change it. Pure builders.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from norfingen.generators.bank_transaction_generator import ACCOUNT_LEVERANDORGJELD
from norfingen.generators.fx import ACCOUNT_FX_GAIN, ACCOUNT_FX_LOSS, foreign_terms, revalued_nok
from norfingen.generators.voucher import Posting, Voucher, VoucherType, acct, assert_voucher_valid
from norfingen.models.base import TripletexRef
from norfingen.seed.workdays import next_working_day

REVALUATION_PREFIX = "Valutaomregning"
REVERSAL_PREFIX = "Reversering valutaomregning"


@dataclass(frozen=True)
class OpenForeignItem:
    supplier_id: int
    booking_date: date  # invoice date or accrual date: the day whose previous-day rate fixed the foreign amount
    gross_nok: float  # what is booked on 2400 for it


def revaluation_description(on_date: date) -> str:
    return f"{REVALUATION_PREFIX} {on_date.isoformat()}"


def reversal_date(year_end: date) -> date:
    return next_working_day(date(year_end.year + 1, 1, 1))


def reversal_description(year_end: date) -> str:
    return f"{REVERSAL_PREFIX} {year_end.isoformat()}"


def revaluation_voucher(on_date: date, open_items: list[OpenForeignItem]) -> Optional[Voucher]:
    """The year-end revaluation of the open foreign liabilities, None when there is nothing to revalue (or no difference at all)."""
    by_supplier: dict[int, float] = {}
    for item in open_items:
        terms = foreign_terms(item.supplier_id, item.gross_nok, item.booking_date)
        if terms is None:
            continue
        by_supplier[item.supplier_id] = round(by_supplier.get(item.supplier_id, 0.0) + revalued_nok(terms, on_date) - item.gross_nok, 2)
    postings = [Posting(date=on_date, account=acct(ACCOUNT_LEVERANDORGJELD), amount=-diff, supplier=TripletexRef(id=supplier_id))
                for supplier_id, diff in sorted(by_supplier.items()) if diff != 0]
    net = round(sum(diff for diff in by_supplier.values()), 2)
    if not postings:
        return None
    # the liability lines add up to -net; the exchange account takes +net: Dr 8160 when the liability grew, Cr 8060 when it shrank
    fx_posting = round(-sum(p.amount for p in postings), 2)
    if fx_posting == 0:
        return None
    postings.append(Posting(date=on_date, account=acct(ACCOUNT_FX_LOSS if fx_posting > 0 else ACCOUNT_FX_GAIN), amount=fx_posting))
    voucher = Voucher(date=on_date, description=revaluation_description(on_date), voucherType=VoucherType.ADJUSTMENT, postings=postings)
    assert_voucher_valid(voucher)
    return voucher


def reversal_voucher(year_end: date, original: Voucher) -> Voucher:
    """The first-working-day-of-January reversal of a revaluation voucher: the same lines, the opposite sign."""
    on_date = reversal_date(year_end)
    postings = [Posting(date=on_date, account=p.account, amount=round(-p.amount, 2), supplier=p.supplier) for p in original.postings]
    voucher = Voucher(date=on_date, description=reversal_description(year_end), voucherType=VoucherType.ADJUSTMENT, postings=postings)
    assert_voucher_valid(voucher)
    return voucher
