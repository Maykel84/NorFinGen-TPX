"""Round 5b (#7): when an invoice is dated.

Subscriptions are invoiced in advance on the first working day of the month, hourly work (S04) on the last one. A working day here skips
Norwegian public holidays. Which MONTH a customer is invoiced in is unchanged: it is still decided by the customer's old invoice day (the
"draw date"), which also keeps seeding everything random about an invoice (bad debt, late payment, credit note, bankruptcy estate), so that
moving the dates did not reshuffle who pays late.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta

from norfingen.seed.roster import CustomerSeed, customer_by_number
from norfingen.seed.workdays import is_hours_day

OLD_EXTRA_CONSULTING_DAY = 25
OLD_LARGE_PROJECT_DAY = 26
OLD_CONSULTING_CUSTOMER_DAY = 1


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def working_day_on_or_after(day: date) -> date:
    while not is_hours_day(day):
        day += timedelta(days=1)
    return day


def working_day_on_or_before(day: date) -> date:
    while not is_hours_day(day):
        day -= timedelta(days=1)
    return day


def last_invoice_day(year: int, month: int) -> date:
    return working_day_on_or_before(_month_end(year, month))


def old_invoice_date(customer: CustomerSeed, year: int, month: int) -> date:
    return date(year, month, min(customer.invoice_day, calendar.monthrange(year, month)[1]))


def subscription_invoice_date(customer: CustomerSeed, year: int, month: int) -> date:
    """First working day of the month (of the relationship, in the onboarding month), never after the churn date or the month."""
    start = max(date(year, month, 1), customer.onboarding_date)
    day = min(working_day_on_or_after(start), _month_end(year, month))
    if customer.churn_date is not None:
        day = min(day, max(customer.churn_date, date(year, month, 1)))
    return day


def draw_date(customer_number: str, invoice_date: date) -> date:
    """The date that seeds the random fate of the invoice dated `invoice_date`: the date it had before round 5b. A date that is not one of the
    invoicing days (a hand-built order) is returned as it is."""
    from norfingen.generators.client_events import customer_event_state_asof

    customer = customer_by_number(customer_number)
    year, month = invoice_date.year, invoice_date.month
    if customer.invoice_day is not None and invoice_date == subscription_invoice_date(customer, year, month):
        return old_invoice_date(customer, year, month)
    last = last_invoice_day(year, month)
    if customer.order_pattern == "D":
        return date(year, month, OLD_CONSULTING_CUSTOMER_DAY) if invoice_date == last else invoice_date
    if invoice_date == last:
        large = customer_event_state_asof(customer_number, year, month).triggered_this_month == "ONE_OFF_LARGE_PROJECT"
        return date(year, month, OLD_LARGE_PROJECT_DAY if large else OLD_EXTRA_CONSULTING_DAY)
    if invoice_date == working_day_on_or_before(last - timedelta(days=1)):
        return date(year, month, OLD_EXTRA_CONSULTING_DAY)  # extra consulting beside a large project in the same month
    return invoice_date
