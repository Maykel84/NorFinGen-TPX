"""Round 5b: unit pricing (#6), invoicing days (#7), churn with replacements (D4), deposit interest (#12)."""

from datetime import date

from norfingen.generators.deposit_interest import deposit_interest, deposit_interest_voucher, policy_rate
from norfingen.generators.invoice_dates import draw_date, last_invoice_day, subscription_invoice_date
from norfingen.generators.order_generator import generate_monthly_orders
from norfingen.seed.roster import CUSTOMERS, CUSTOMER_PRICE_MULTIPLIER, SERVICE_UNIT, customer_by_id, customer_by_number
from norfingen.seed.workdays import is_hours_day

MONTHS = [(y, m) for y in range(2019, 2027) for m in range(1, 13)]


def test_every_departure_added_in_round_5b_has_a_replacement_from_the_next_day():
    replacements = [c for c in CUSTOMERS if c.price_like]
    assert len(replacements) == 6
    for new in replacements:
        old = customer_by_number(new.price_like)
        assert (new.segment, new.payment_terms) == (old.segment, old.payment_terms)
        assert (new.onboarding_date - old.churn_date).days == 1
        assert CUSTOMER_PRICE_MULTIPLIER[new.number] == CUSTOMER_PRICE_MULTIPLIER[old.number]
    assert all(c.churn_reason for c in CUSTOMERS if c.churn_date)


def test_no_invoice_after_the_departure():
    for year, month in MONTHS:
        for order in generate_monthly_orders(year, month):
            churn = customer_by_id(order.customer.id).churn_date
            assert churn is None or order.orderDate <= churn


def test_subscription_lines_are_whole_units_with_one_price_per_year():
    prices: dict[tuple, set] = {}
    for year, month in MONTHS:
        for order in generate_monthly_orders(year, month):
            for line in order.orderLines:
                code = {1: "S01", 2: "S02", 7: "S03", 4: "S02"}.get(line.product.id)
                if code is None:
                    continue
                assert SERVICE_UNIT[code] != "PER_HOUR"
                assert line.count == int(line.count) >= 1
                prices.setdefault((order.customer.id, line.product.id, year), set()).add(line.unitPriceExcludingVatCurrency)
    assert prices and all(len(p) == 1 for p in prices.values())


def test_invoicing_days():
    assert subscription_invoice_date(customer_by_number("K01"), 2024, 1) == date(2024, 1, 2)
    assert last_invoice_day(2026, 1) == date(2026, 1, 30)
    for year, month in MONTHS:
        for order in generate_monthly_orders(year, month):
            customer = customer_by_id(order.customer.id)
            assert is_hours_day(order.orderDate) or order.orderDate == customer.churn_date
            # the random fate of the invoice is seeded by the date it had before round 5b
            assert draw_date(customer.number, order.orderDate).month == month


def test_no_two_orders_of_a_customer_on_one_date():
    for year, month in MONTHS:
        keys = [(o.customer.id, o.orderDate) for o in generate_monthly_orders(year, month)]
        assert len(keys) == len(set(keys))


def test_deposit_interest():
    assert policy_rate(date(2021, 1, 1)) == 0.0 and policy_rate(date(2024, 6, 1)) == 4.5
    assert deposit_interest(2021, 3, 5_000_000) == 0.0  # policy rate 0: the margin does not make the interest negative
    assert deposit_interest(2024, 3, 5_000_000) == round(5_000_000 * 4.0 / 100 * 31 / 365, 2)
    assert deposit_interest(2024, 3, -100.0) == 0.0
    assert deposit_interest_voucher(date(2024, 3, 15), 5_000_000) is None  # not the last working day
    voucher = deposit_interest_voucher(date(2024, 3, 29), 5_000_000) or deposit_interest_voucher(date(2024, 3, 31), 5_000_000)
    assert voucher is not None and {p.account.number for p in voucher.postings} == {1910, 8040}
