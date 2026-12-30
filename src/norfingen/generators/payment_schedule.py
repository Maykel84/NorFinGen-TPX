"""When and how much a customer pays for a sales invoice - round 4, step 4a (profile `clean`: real business behaviour).

Until round 4 every invoice was paid once, on time (+90 days for the few modelled bad payers). Now the schedule of one invoice is a
list of instalments, a PURE function of the invoice (customer, invoice date, amounts, intent status), so the daily pipeline, a re-run of
a day and the verification all see the same answer:

  * a credit note (generators/credit_note.py) reduces what is owed; a full one cancels the invoice (no payment at all);
  * ordinary lateness: customers differ. About 15 % of them are chronic late payers (30 % of their invoices are paid late),
    the rest pay late only now and then (4 %). A late payment is 1-45 days after the due date, 6 days on average;
  * about 4 % of the invoices are paid in two instalments (30-70 % first, the rest 7-21 days later), the balance stays open between;
  * a payment 15 or more days after the due date triggers a reminder and default interest (forsinkelsesrente) for the days late,
    booked on 8050 together with the payment;
  * the generator's "OVERDUE" intent (order.status, the deliberate bad payer) keeps its 90 days as before and is paid in one go.
A WRITTEN_OFF invoice has no schedule.

Interest rates are the Norwegian default-interest rate (forsinkelsesrente) per year, ROUNDED approximations - good enough for a simulation, not
an authoritative table.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta

from norfingen.generators.invoice_dates import draw_date
from norfingen.generators.credit_note import credit_note_for
from norfingen.generators.sales_voucher import order_gross_amount
from norfingen.models.order import Order, OrderStatus
from norfingen.seed.roster import customer_by_id
from norfingen.seed.workdays import next_working_day

OVERDUE_INTENT_DELAY_DAYS = 90  # the deliberate bad payer, as before round 4 (also bank_transaction_generator)

CHRONIC_PAYER_SHARE = 0.15  # of the customers
LATE_PROBABILITY_CHRONIC = 0.30
LATE_PROBABILITY_REGULAR = 0.04
LATE_DELAY_MEAN_EXTRA_DAYS = 5.0  # 1 + Exp(mean 5): ~6 days on average
LATE_DELAY_MAX_DAYS = 45

PARTIAL_PAYMENT_PROBABILITY = 0.04
PARTIAL_FIRST_SHARE_MIN = 0.30
PARTIAL_FIRST_SHARE_MAX = 0.70
PARTIAL_GAP_MIN_DAYS = 7
PARTIAL_GAP_MAX_DAYS = 21

INTEREST_AFTER_DAYS = 15  # a payment this many days past the due date (or more) has been reminded and carries interest
DEFAULT_INTEREST_RATE_BY_YEAR = {
    2019: 0.0850, 2020: 0.0800, 2021: 0.0800, 2022: 0.0875, 2023: 0.1150, 2024: 0.1250, 2025: 0.1225, 2026: 0.1200,
}

# The longest a schedule can run past the invoice date: 45 days of terms + 45 late + 21 between instalments + weekend shifts,
# or 45 + 90 for the deliberate bad payer. repository.ORDER_PAYMENT_LOOKBACK_DAYS must cover it (tests pin that).
MAX_SCHEDULE_SPAN_DAYS = 45 + OVERDUE_INTENT_DELAY_DAYS + 4


@dataclass(frozen=True)
class Instalment:
    date: date
    principal: float  # reduces the receivable (Cr 1500)
    interest: float  # default interest on top (Cr 8050), 0.0 for a payment that is not far enough past the due date

    @property
    def amount(self) -> float:
        return round(self.principal + self.interest, 2)


def is_chronic_late_payer(customer_number: str) -> bool:
    return random.Random(f"payer-profile-{customer_number}").random() < CHRONIC_PAYER_SHARE


def late_delay_days(customer_number: str, invoice_date: date) -> int:
    """0 for an invoice paid on its due date, otherwise 1-45 days late. Deterministic per (customer, invoice date)."""
    rng = random.Random(f"payment-delay-{customer_number}-{invoice_date.isoformat()}")
    probability = LATE_PROBABILITY_CHRONIC if is_chronic_late_payer(customer_number) else LATE_PROBABILITY_REGULAR
    if rng.random() >= probability:
        return 0
    return min(LATE_DELAY_MAX_DAYS, 1 + int(rng.expovariate(1 / LATE_DELAY_MEAN_EXTRA_DAYS)))


def default_interest(principal: float, days_late: int, on_date: date) -> float:
    """Default interest for a payment `days_late` days past the due date; 0 below INTEREST_AFTER_DAYS."""
    if days_late < INTEREST_AFTER_DAYS:
        return 0.0
    rate = DEFAULT_INTEREST_RATE_BY_YEAR.get(on_date.year, DEFAULT_INTEREST_RATE_BY_YEAR[max(DEFAULT_INTEREST_RATE_BY_YEAR)])
    return round(principal * rate * days_late / 365, 2)


def amount_still_owed(order: Order) -> float:
    """The invoice's gross amount minus its credit note (if any): what the customer actually has to pay."""
    note = credit_note_for(order)
    gross = order_gross_amount(order)
    return round(gross - note.gross_amount, 2) if note is not None else gross


def payment_schedule(order: Order) -> list[Instalment]:
    """The instalments of one invoice, oldest first; an empty list for a WRITTEN_OFF or fully credited invoice."""
    if order.invoiceDate is None or order.status == OrderStatus.WRITTEN_OFF:
        return []
    owed = amount_still_owed(order)
    if owed <= 0.005:
        return []
    customer = customer_by_id(order.customer.id)
    due = order.invoiceDate + timedelta(days=order.invoicesDueIn)

    if order.status == OrderStatus.OVERDUE:
        delay = OVERDUE_INTENT_DELAY_DAYS
    else:
        delay = late_delay_days(customer.number, draw_date(customer.number, order.invoiceDate))
    first_date = next_working_day(due + timedelta(days=delay))

    split = random.Random(f"partial-payment-{customer.number}-{draw_date(customer.number, order.invoiceDate).isoformat()}")
    if order.status != OrderStatus.OVERDUE and owed >= 1.0 and split.random() < PARTIAL_PAYMENT_PROBABILITY:
        first = round(owed * split.uniform(PARTIAL_FIRST_SHARE_MIN, PARTIAL_FIRST_SHARE_MAX), 2)
        second_date = next_working_day(first_date + timedelta(days=split.randint(PARTIAL_GAP_MIN_DAYS, PARTIAL_GAP_MAX_DAYS)))
        parts = [(first_date, first), (second_date, round(owed - first, 2))]
    else:
        parts = [(first_date, owed)]
    return [Instalment(on, principal, default_interest(principal, (on - due).days, on)) for on, principal in parts]
