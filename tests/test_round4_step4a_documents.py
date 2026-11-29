"""Round 4, step 4a (profile `clean`): credit notes, instalments, realistic lateness and default interest on sales invoices.

Pure unit tests (no database): the decisions are functions of the invoice, so the statistics can be checked on the generated
history. The database side (v_invoice_status, T19-T20, T30-T33) is covered by tools/verify.py on a regenerated database.
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta
from functools import lru_cache

from norfingen.db import repository
from norfingen.generators.bank_transaction_generator import (
    build_estate_dividend,
    build_incoming_payment,
    build_instalment_payment,
    generate_daily_bank_transactions,
)
from norfingen.generators.credit_note import (
    CREDIT_NOTE_PROBABILITY,
    MIN_DAYS_AFTER_INVOICE,
    build_credit_note_voucher,
    credit_note_for,
)
from norfingen.generators.order_generator import generate_monthly_orders
from norfingen.generators.payment_schedule import (
    INTEREST_AFTER_DAYS,
    MAX_SCHEDULE_SPAN_DAYS,
    amount_still_owed,
    default_interest,
    is_chronic_late_payer,
    late_delay_days,
    payment_schedule,
)
from norfingen.generators.sales_voucher import order_gross_amount, order_net_amount
from norfingen.generators.voucher import VoucherType
from norfingen.generators.write_off import (
    ESTATE_DIVIDEND_MAX_DAYS,
    ESTATE_DIVIDEND_MIN_DAYS,
    build_write_off_voucher,
    estate_claim_amount,
    estate_dividend_date,
    estate_recovery_share,
    write_off_date,
)
from norfingen.models.order import OrderStatus
from norfingen.seed.roster import customer_by_id
from norfingen.seed.workdays import is_working_day, next_working_day


@lru_cache(maxsize=1)
def history():
    """Every order 2019-01 .. 2026-10 as generated (ids are None - the decisions do not need them)."""
    orders = []
    for year in range(2019, 2027):
        for month in range(1, 13):
            if (year, month) > (2026, 10):
                break
            orders.extend(generate_monthly_orders(year, month))
    return orders


def with_id(order, order_id=1):
    return order.model_copy(update={"id": order_id})


# ───────────────────────────────────────────── credit notes

def test_credit_note_share_is_within_the_specification():
    orders = [o for o in history() if o.status != OrderStatus.WRITTEN_OFF]
    notes = [credit_note_for(o) for o in orders]
    share = sum(n is not None for n in notes) / len(orders)
    assert 0.010 <= share <= 0.030, share
    assert abs(CREDIT_NOTE_PROBABILITY - 0.017) < 1e-9


def test_credit_notes_are_full_or_partial_and_never_exceed_the_invoice():
    seen_full = seen_partial = 0
    for order in history():
        note = credit_note_for(order)
        if note is None:
            continue
        gross, net = order_gross_amount(order), order_net_amount(order)
        assert note.gross_amount <= gross + 0.005 and note.net_amount <= net + 0.005
        assert abs(note.gross_amount - note.net_amount - note.vat_amount) < 0.005
        if note.is_full:
            seen_full += 1
            assert abs(note.gross_amount - gross) < 0.005 and abs(note.net_amount - net) < 0.005
        else:
            seen_partial += 1
            assert note.gross_amount < gross
    assert seen_full > 0 and seen_partial > seen_full  # partial ones dominate


def test_credit_note_dates_precede_the_payment_and_follow_the_invoice():
    next_month = total = 0
    for order in history():
        note = credit_note_for(order)
        if note is None:
            continue
        total += 1
        assert is_working_day(note.credit_date)
        assert note.credit_date >= order.invoiceDate + timedelta(days=MIN_DAYS_AFTER_INVOICE)
        schedule = payment_schedule(order)
        if schedule:
            assert note.credit_date <= schedule[0].date
        next_month += note.credit_date.month != order.invoiceDate.month
    assert total > 20 and next_month > 0  # a part of the credit notes falls into the month after the invoice


def test_a_written_off_invoice_is_never_credited_and_the_decision_is_deterministic():
    for order in history():
        if order.status == OrderStatus.WRITTEN_OFF:
            assert credit_note_for(order) is None
    first = [credit_note_for(o) for o in history()[:300]]
    assert first == [credit_note_for(o) for o in history()[:300]]


def test_credit_note_voucher_is_balanced_and_reverses_the_sales_voucher():
    order = next(o for o in history() if credit_note_for(o) is not None and credit_note_for(o).vat_amount)
    note = credit_note_for(order)
    voucher = build_credit_note_voucher(with_id(order, 77), note)
    assert voucher.voucherType == VoucherType.CREDIT_NOTE and voucher.date == note.credit_date
    by_account = {p.account.number: p.amount for p in voucher.postings}
    assert by_account == {3000: note.net_amount, 2700: note.vat_amount, 1500: -note.gross_amount}
    assert abs(sum(p.amount for p in voucher.postings)) < 0.005
    assert "(ordre 77)" in voucher.description
    assert [p.customer.id for p in voucher.postings if p.account.number == 1500] == [order.customer.id]


# ───────────────────────────────────────────── payment schedule

def test_every_instalment_sums_to_what_is_owed_to_the_cent():
    for order in history():
        schedule = payment_schedule(order)
        if order.status == OrderStatus.WRITTEN_OFF:
            assert schedule == []
            continue
        owed = amount_still_owed(order)
        if owed <= 0.005:
            assert schedule == []  # fully credited: nothing is paid
            continue
        assert abs(sum(i.principal for i in schedule) - owed) < 0.005, order.invoiceDate
        assert all(i.principal > 0 and i.interest >= 0 for i in schedule)
        assert [i.date for i in schedule] == sorted(i.date for i in schedule)
        assert all(is_working_day(i.date) for i in schedule)


def test_lateness_matches_the_specification():
    paid = [o for o in history() if o.status == OrderStatus.PAID and payment_schedule(o)]
    delays = []
    for order in paid:
        due = next_working_day(order.invoiceDate + timedelta(days=order.invoicesDueIn))
        delays.append((payment_schedule(order)[-1].date - due).days)
    late = [d for d in delays if d > 0]
    share = len(late) / len(paid)
    assert 0.10 <= share <= 0.15, share  # spec: 10-15 % pay after the due date (it used to be 1.7 %)
    assert 5.0 <= statistics.mean(late) <= 10.0, statistics.mean(late)  # spec: 5-10 days on average


def test_chronic_late_payers_exist_and_are_a_minority():
    chronic = [n for n in range(1, 51) if is_chronic_late_payer(f"K{n:02d}")]
    assert 3 <= len(chronic) <= 15
    probe = date(2022, 1, 3)
    assert all(late_delay_days(f"K{n:02d}", probe + timedelta(days=d)) <= 45 for n in range(1, 51) for d in range(0, 40))


def test_about_four_percent_of_invoices_are_paid_in_two_instalments():
    paying = [o for o in history() if payment_schedule(o)]
    two = [o for o in paying if len(payment_schedule(o)) == 2]
    assert 0.02 <= len(two) / len(paying) <= 0.07
    for order in two:
        first, second = payment_schedule(order)
        owed = amount_still_owed(order)
        assert 0.29 * owed <= first.principal <= 0.71 * owed  # 30-70 % first, the balance stays open in between
        assert 7 <= (second.date - first.date).days <= 21 + 4
        assert order.status != OrderStatus.OVERDUE


def test_the_deliberate_bad_payer_keeps_its_90_days_and_pays_in_one_go():
    overdue = [o for o in history() if o.status == OrderStatus.OVERDUE and payment_schedule(o)]
    assert overdue
    for order in overdue:
        schedule = payment_schedule(order)
        assert len(schedule) == 1
        assert schedule[0].date == next_working_day(order.invoiceDate + timedelta(days=order.invoicesDueIn + 90))
        assert schedule[0].interest > 0  # 90 days late: reminded, so default interest is charged


def test_default_interest_starts_at_fifteen_days_late():
    assert default_interest(100_000.0, INTEREST_AFTER_DAYS - 1, date(2024, 6, 1)) == 0.0
    assert default_interest(100_000.0, INTEREST_AFTER_DAYS, date(2024, 6, 1)) == round(100_000 * 0.125 * 15 / 365, 2)
    assert default_interest(100_000.0, 30, date(2030, 1, 1)) > 0  # years beyond the table use the last rate
    for order in history():
        for instalment in payment_schedule(order):
            due = order.invoiceDate + timedelta(days=order.invoicesDueIn)
            assert (instalment.interest > 0) == ((instalment.date - due).days >= INTEREST_AFTER_DAYS)


def test_no_schedule_runs_longer_than_the_payment_lookback_window():
    longest = max((payment_schedule(o)[-1].date - o.invoiceDate).days for o in history() if payment_schedule(o))
    assert longest <= MAX_SCHEDULE_SPAN_DAYS + 45
    assert repository.ORDER_PAYMENT_LOOKBACK_DAYS >= longest


# ───────────────────────────────────────────── the bank side

def test_instalment_payment_books_principal_and_interest_and_balances():
    order = next(o for o in history() if payment_schedule(o) and payment_schedule(o)[0].interest > 0)
    instalment = payment_schedule(order)[0]
    transaction, voucher = build_instalment_payment(with_id(order, 5), instalment)
    by_account = {p.account.number: p.amount for p in voucher.postings}
    assert by_account == {1910: instalment.amount, 1500: -instalment.principal, 8050: -instalment.interest}
    assert abs(sum(p.amount for p in voucher.postings)) < 0.005
    assert transaction.amount == instalment.amount and transaction.interest_amount == instalment.interest
    assert voucher.voucherType == VoucherType.BANK and transaction.order_id == 5


def test_a_payment_without_interest_has_no_8050_line():
    order = next(o for o in history() if payment_schedule(o) and payment_schedule(o)[0].interest == 0)
    _, voucher = build_incoming_payment(order)
    assert sorted(p.account.number for p in voucher.postings) == [1500, 1910]


def test_the_daily_generator_pays_every_instalment_on_its_own_day():
    order = next(o for o in history() if len(payment_schedule(o)) == 2)
    first, second = payment_schedule(order)
    for instalment in (first, second):
        results = generate_daily_bank_transactions(instalment.date.year, instalment.date.month, instalment.date.day, [order], [])
        assert len(results) == 1 and results[0][0].amount == instalment.amount
    quiet = first.date + timedelta(days=1)
    if quiet != second.date:
        assert generate_daily_bank_transactions(quiet.year, quiet.month, quiet.day, [order], []) == []


def test_a_fully_credited_invoice_is_never_paid():
    full = next(o for o in history() if (n := credit_note_for(o)) is not None and n.is_full)
    assert payment_schedule(full) == [] and build_incoming_payment(full) is None
    assert customer_by_id(full.customer.id) is not None


# ───────────────────────────────────────────── bankruptcy: a claim in the estate

def written_off_copies():
    """Every historical invoice as if it were bad debt - enough samples to check the shares (the real history has only ~10)."""
    return [with_id(o, i + 1).model_copy(update={"status": OrderStatus.WRITTEN_OFF}) for i, o in enumerate(history())]


def test_about_forty_percent_of_write_offs_are_claims_in_an_estate():
    shares = [estate_recovery_share(o) for o in written_off_copies()]
    claims = [x for x in shares if x]
    assert 0.33 <= len(claims) / len(shares) <= 0.47
    assert all(0.05 <= x <= 0.25 for x in claims)
    assert all(estate_recovery_share(o) == 0.0 for o in history() if o.status != OrderStatus.WRITTEN_OFF)


def test_a_claim_in_an_estate_leaves_the_claim_on_the_receivable_and_the_loss_is_the_rest():
    checked = 0
    for order in written_off_copies():
        share = estate_recovery_share(order)
        voucher = build_write_off_voucher(order)
        by_account = {p.account.number: p.amount for p in voucher.postings}
        gross, claim = order_gross_amount(order), estate_claim_amount(order)
        assert abs(sum(by_account.values())) < 0.005
        assert abs(-by_account[1500] - (gross - claim)) < 0.005  # only the lost part clears the receivable
        if share:
            checked += 1
            assert 0 < claim < gross and abs(claim - gross * share) < 0.01
            assert abs(by_account[7830] - order_net_amount(order) * (1 - share)) < 0.01
        else:
            assert claim == 0.0 and abs(-by_account[1500] - gross) < 0.005
    assert checked > 100


def test_the_dividend_comes_six_to_twelve_months_after_the_write_off_and_clears_the_claim():
    for order in written_off_copies()[:400]:
        if not estate_recovery_share(order):
            assert estate_dividend_date(order) is None
            continue
        wo = write_off_date(order.invoiceDate, order.invoicesDueIn)
        paid_on = estate_dividend_date(order)
        assert is_working_day(paid_on)
        assert ESTATE_DIVIDEND_MIN_DAYS <= (paid_on - wo).days <= ESTATE_DIVIDEND_MAX_DAYS + 2
        transaction, voucher = build_estate_dividend(order)
        assert transaction.amount == estate_claim_amount(order) and transaction.interest_amount == 0.0
        assert {p.account.number: p.amount for p in voucher.postings} == {1910: transaction.amount, 1500: -transaction.amount}
        assert transaction.date == voucher.date == paid_on


def test_the_daily_generator_pays_the_dividend_on_its_day_only():
    order = next(o for o in written_off_copies() if estate_recovery_share(o))
    day = estate_dividend_date(order)
    on_day = generate_daily_bank_transactions(day.year, day.month, day.day, [], [], estate_claims=[order])
    assert len(on_day) == 1 and on_day[0][0].order_id == order.id
    other = day + timedelta(days=1)
    assert generate_daily_bank_transactions(other.year, other.month, other.day, [], [], estate_claims=[order]) == []


# ───────────────────────────────────────────── schema and exports

def test_schema_has_credit_notes_interest_and_the_extended_invoice_view():
    sql = (repository.__file__ and open(repository.__file__.replace("repository.py", "schema.sql"), encoding="utf-8").read())
    assert "CREATE TABLE IF NOT EXISTS credit_notes" in sql and "order_id     INTEGER NOT NULL UNIQUE REFERENCES orders" in sql
    assert "ADD COLUMN IF NOT EXISTS interest_amount" in sql
    view = sql[sql.index("CREATE OR REPLACE VIEW v_invoice_status"):]
    for column in ("open_amount", "credited_amount", "paid_amount", "interest_amount", "is_partially_paid", "first_payment_date", "'CREDITED'"):
        assert column in view, column
    assert "credit_notes" in sql[sql.index("CREATE OR REPLACE VIEW v_pl_monthly"):sql.index("CREATE OR REPLACE VIEW v_balance_monthly")]


def test_account_8050_is_seeded_as_financial_income():
    assert (8050, "Annen renteinntekt", "FINANCIAL_INCOME", None) in repository.ACCOUNTS_SEED
