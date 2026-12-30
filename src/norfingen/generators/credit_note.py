"""Credit notes (kreditnota) against sales invoices - round 4, step 4a (profile `clean`: a real business event).

About 2 % of the invoices are corrected by a credit note: a price adjustment, an invoicing error, a credit for downtime. A
full credit note cancels the invoice, a partial one reduces it. Both are dated BEFORE the customer pays (5 days after the
invoice up to the day before the due date; a part falls into the month after the invoice), so the customer simply pays the
reduced amount - no refund flows are needed.

    Dr 3000 Salgsinntekt         net     (revenue falls; the department dimension of the invoice)
    Dr 2700 Utgaaende mva        VAT     (the output VAT of the credited part is reclaimed)
    Cr 1500 Kundefordringer      gross   (customer dimension: the receivable of that customer clears)

Like every other generator decision it is a PURE function of the invoice's identity (customer + invoice date): the daily
pipeline, a re-run of a day and the payment schedule all reach the same answer without any state. A WRITTEN_OFF invoice is
never credited (the customer does not pay it anyway, and the write-off already clears it).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from norfingen.generators.invoice_dates import draw_date
from norfingen.generators.dimensions import revenue_project
from norfingen.generators.sales_voucher import (
    ACCOUNT_OUTPUT_VAT,
    ACCOUNT_RECEIVABLES,
    ACCOUNT_SALES_REVENUE,
    order_gross_amount,
    order_net_amount,
)
from norfingen.generators.voucher import Posting, Voucher, VoucherType, acct, assert_voucher_valid
from norfingen.models.order import SALES_VAT_RATE, Order, OrderStatus
from norfingen.models.product import SALES_VAT_TYPE_REF
from norfingen.seed.roster import customer_by_id
from norfingen.seed.workdays import next_working_day

CREDIT_NOTE_PROBABILITY = 0.017  # of all invoices that are not bad debt (spec: 1.5-2.5 %; Enterprise invoices are large, so ~1 % of the revenue)
FULL_CREDIT_SHARE = 0.35  # of the credit notes: the whole invoice is cancelled
PARTIAL_SHARE_MIN = 0.10  # a partial credit note takes back 10-60 % of the net amount
PARTIAL_SHARE_MAX = 0.60
MIN_DAYS_AFTER_INVOICE = 5

REASONS = (
    "Prisjustering",
    "Feilfakturering",
    "Kreditt for nedetid (SLA)",
    "Redusert omfang",
    "Dobbeltfakturering",
)


@dataclass(frozen=True)
class CreditNote:
    customer_id: int
    invoice_date: date
    credit_date: date
    net_amount: float
    vat_amount: float
    gross_amount: float
    is_full: bool
    reason: str


def credit_note_for(order: Order) -> Optional[CreditNote]:
    """The credit note of this invoice, or None. Deterministic per (customer, invoice date)."""
    if order.invoiceDate is None or order.status == OrderStatus.WRITTEN_OFF:
        return None
    customer = customer_by_id(order.customer.id)
    rng = random.Random(f"credit-note-{customer.number}-{draw_date(customer.number, order.invoiceDate).isoformat()}")
    if rng.random() >= CREDIT_NOTE_PROBABILITY:
        return None
    is_full = rng.random() < FULL_CREDIT_SHARE
    share = 1.0 if is_full else round(rng.uniform(PARTIAL_SHARE_MIN, PARTIAL_SHARE_MAX), 2)
    last_offset = max(MIN_DAYS_AFTER_INVOICE + 1, order.invoicesDueIn - 1)
    credit_date = next_working_day(order.invoiceDate + timedelta(days=rng.randint(MIN_DAYS_AFTER_INVOICE, last_offset)))
    reason = rng.choice(REASONS)

    invoice_net, invoice_gross = order_net_amount(order), order_gross_amount(order)
    if is_full:
        net, gross = invoice_net, invoice_gross  # to the cent what the sales voucher booked
    else:
        net = round(invoice_net * share, 2)
        gross = round(net * (1 + SALES_VAT_RATE), 2)
    return CreditNote(
        customer_id=order.customer.id,
        invoice_date=order.invoiceDate,
        credit_date=credit_date,
        net_amount=net,
        vat_amount=round(gross - net, 2),
        gross_amount=gross,
        is_full=is_full,
        reason=reason,
    )


def build_credit_note_voucher(order: Order, note: CreditNote) -> Voucher:
    """The CREDIT_NOTE voucher: the sales voucher turned around, for the credited part."""
    assert order.id is not None, "build_credit_note_voucher: order.id must be a real ID from the database"
    customer = customer_by_id(note.customer_id)
    day = note.credit_date
    postings = [
        Posting(
            date=day, account=acct(ACCOUNT_SALES_REVENUE), amount=note.net_amount, department=order.department,
            project=revenue_project(order),
            vatType=SALES_VAT_TYPE_REF if note.vat_amount else None, vatAmount=-note.vat_amount or None,
        ),
    ]
    if note.vat_amount:
        postings.append(Posting(date=day, account=acct(ACCOUNT_OUTPUT_VAT), amount=note.vat_amount, vatType=SALES_VAT_TYPE_REF))
    postings.append(Posting(date=day, account=acct(ACCOUNT_RECEIVABLES), amount=-note.gross_amount, customer=order.customer))
    voucher = Voucher(
        date=day,
        description=(f"Kreditnota {customer.number} faktura {note.invoice_date.isoformat()} (ordre {order.id}) — "
                     f"{customer.name} — {note.reason}"),
        voucherType=VoucherType.CREDIT_NOTE,
        postings=postings,
    )
    assert_voucher_valid(voucher)
    return voucher
