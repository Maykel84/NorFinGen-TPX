from datetime import date, timedelta

from norfingen.generators.bank_transaction_generator import (
    OVERDUE_PAYMENT_DELAY_DAYS,
    build_incoming_payment,
    build_outgoing_payment,
    generate_daily_bank_transactions,
)
from norfingen.generators.credit_note import credit_note_for
from norfingen.generators.fx import FOREIGN_SUPPLIER_IDS
from norfingen.generators.order_generator import generate_monthly_orders
from norfingen.generators.payment_schedule import payment_schedule
from norfingen.generators.supplier_invoice_generator import generate_monthly_supplier_invoices
from norfingen.models.bank_transaction import BankTransactionType
from norfingen.generators.money import pg_round2
from norfingen.models.order import OrderStatus
from norfingen.seed.workdays import next_working_day
from norfingen.seed.roster import customer_by_number


def plain_order(customer_id: int, month: int = 1, year: int = 2024):
    """The first invoice of the customer in 2024-2025 that gets the plain single-payment treatment: no credit note, paid on its due
    date in one go (round 4, step 4a made lateness, instalments and credit notes part of the schedule; this test is about the amounts)."""
    for y, m in [(year, month)] + [(year + (n + month - 1) // 12, (n + month - 1) % 12 + 1) for n in range(1, 24)]:
        for order in generate_monthly_orders(y, m):
            if order.customer.id != customer_id or order.status != OrderStatus.PAID or credit_note_for(order) is not None:
                continue
            schedule = payment_schedule(order)
            if len(schedule) == 1 and schedule[0].interest == 0 \
                    and schedule[0].date == next_working_day(order.invoiceDate + timedelta(days=order.invoicesDueIn)):
                return order
    raise AssertionError("no plain order found")


def test_incoming_payment_matches_order_gross_amount():
    order = plain_order(1)  # K01, payment_terms=30
    # Gross = the per-line values rounded the way Postgres stores them (pg_round2),
    # so it equals SUM(order_lines.amount_currency) - not round(sum(unrounded lines)).
    expected_gross = round(sum(pg_round2(line.amountCurrency) for line in order.orderLines), 2)

    transaction, voucher = build_incoming_payment(order)

    assert transaction.transaction_type == BankTransactionType.INCOMING
    assert transaction.amount == expected_gross
    assert transaction.customer_id == 1
    assert transaction.account_from == 1500
    assert transaction.account_to == 1910
    assert transaction.date == next_working_day(order.invoiceDate + timedelta(days=30))

    assert voucher.validate_balance()
    dr = next(p for p in voucher.postings if p.account.number == 1910)
    cr = next(p for p in voucher.postings if p.account.number == 1500)
    assert dr.amount == expected_gross
    assert cr.amount == -expected_gross
    assert dr.customer.id == 1
    assert voucher.date == transaction.date


def test_outgoing_payment_matches_supplier_invoice_gross_amount():
    invoices = generate_monthly_supplier_invoices(2024, 1)
    # round 4, step 5: Microsoft (L01) is invoiced in USD and paid at another rate, so this test is about a supplier invoiced in NOK
    invoice = next(i for i in invoices if i.supplier.id not in FOREIGN_SUPPLIER_IDS)

    transaction, voucher = build_outgoing_payment(invoice)

    assert transaction.transaction_type == BankTransactionType.OUTGOING
    assert transaction.amount == round(invoice.amountCurrency, 2)
    assert transaction.supplier_id == invoice.supplier.id
    assert transaction.account_from == 1910
    assert transaction.account_to == 2400
    assert transaction.date == next_working_day(invoice.paymentDueDate)

    assert voucher.validate_balance()
    dr = next(p for p in voucher.postings if p.account.number == 2400)
    cr = next(p for p in voucher.postings if p.account.number == 1910)
    assert dr.amount == round(invoice.amountCurrency, 2)
    assert cr.amount == -round(invoice.amountCurrency, 2)
    assert dr.supplier.id == invoice.supplier.id


def test_written_off_order_never_generates_incoming_payment():
    orders = generate_monthly_orders(2024, 1)
    order = next(o for o in orders if o.customer.id == 1)
    written_off_order = order.model_copy(update={"status": OrderStatus.WRITTEN_OFF})

    assert build_incoming_payment(written_off_order) is None


def test_overdue_order_delays_payment_by_extra_days():
    order = plain_order(1)
    overdue_order = order.model_copy(update={"status": OrderStatus.OVERDUE})

    normal_date = order.invoiceDate + timedelta(days=30)
    transaction, voucher = build_incoming_payment(overdue_order)

    assert transaction.date == next_working_day(normal_date + timedelta(days=OVERDUE_PAYMENT_DELAY_DAYS))
    assert transaction.interest_amount > 0  # 90 days late: a reminder and default interest (8050)
    assert voucher.validate_balance()


def test_generate_daily_bank_transactions_skips_written_off_order():
    orders = generate_monthly_orders(2024, 1)
    order = next(o for o in orders if o.customer.id == 1)
    written_off_order = order.model_copy(update={"status": OrderStatus.WRITTEN_OFF})
    payment_date = next_working_day(order.invoiceDate + timedelta(days=30))

    results = generate_daily_bank_transactions(
        payment_date.year, payment_date.month, payment_date.day, [written_off_order], []
    )
    assert results == []


def test_all_incoming_payments_balance():
    # Faza 7, Zadanie 2 — od BANKRUPTCY (client_events) niektóre zamówienia
    # w 2024 mogą mieć status WRITTEN_OFF (K12, 2024-11); build_incoming_payment
    # zwraca None dla WRITTEN_OFF (bad debt sprzed Fazy 7 też mógł to robić,
    # po prostu żaden losowy WRITTEN_OFF nie trafił wcześniej akurat w 2024)
    # — pomijamy je tak samo jak generate_daily_bank_transactions, zob.
    # test_generate_daily_bank_transactions_skips_written_off_order wyżej.
    for month in range(1, 13):
        orders = generate_monthly_orders(2024, month)
        for order in orders:
            if order.status == OrderStatus.WRITTEN_OFF:
                assert build_incoming_payment(order) is None
                continue
            payment = build_incoming_payment(order)
            if payment is None:
                assert credit_note_for(order).is_full  # the only way a live invoice is not paid: a full credit note cancelled it
                continue
            assert payment[1].validate_balance()


def test_all_outgoing_payments_balance():
    for month in range(1, 13):
        invoices = generate_monthly_supplier_invoices(2024, month)
        for invoice in invoices:
            _, voucher = build_outgoing_payment(invoice)
            assert voucher.validate_balance()


def test_generate_daily_bank_transactions_incoming_on_payment_day():
    # K02: invoice_day=7, payment_terms=14 -> an on-time payment 14 days after the invoice (a plain order, see plain_order)
    k02 = customer_by_number("K02")
    order = plain_order(2)
    payment_day = next_working_day(order.invoiceDate + timedelta(days=k02.payment_terms))

    on_day = generate_daily_bank_transactions(payment_day.year, payment_day.month, payment_day.day, [order], [])
    assert len(on_day) == 1
    transaction, voucher = on_day[0]
    assert transaction.transaction_type == BankTransactionType.INCOMING
    assert transaction.customer_id == 2
    assert voucher.validate_balance()

    next_day = payment_day + timedelta(days=1)
    other_day = generate_daily_bank_transactions(next_day.year, next_day.month, next_day.day, [order], [])
    assert other_day == []


def test_generate_daily_bank_transactions_outgoing_on_due_date():
    invoices = generate_monthly_supplier_invoices(2024, 1)
    invoice = invoices[0]
    pay_day = next_working_day(invoice.paymentDueDate)

    on_day = generate_daily_bank_transactions(pay_day.year, pay_day.month, pay_day.day, [], [invoice])
    assert len(on_day) == 1
    transaction, voucher = on_day[0]
    assert transaction.transaction_type == BankTransactionType.OUTGOING
    assert transaction.supplier_id == invoice.supplier.id
    assert voucher.validate_balance()


def test_generate_daily_bank_transactions_combines_incoming_and_outgoing():
    k02 = customer_by_number("K02")
    orders = generate_monthly_orders(2024, 1)
    order = next(o for o in orders if o.customer.id == 2)
    payment_day = next_working_day(order.invoiceDate + timedelta(days=k02.payment_terms))

    invoices = generate_monthly_supplier_invoices(2024, 1)
    invoice = invoices[0].model_copy(update={"paymentDueDate": payment_day})

    results = generate_daily_bank_transactions(
        payment_day.year, payment_day.month, payment_day.day, [order], [invoice]
    )
    types = {t.transaction_type for t, _ in results}
    assert types == {BankTransactionType.INCOMING, BankTransactionType.OUTGOING}
