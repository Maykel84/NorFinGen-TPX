"""Round 4, step 5: USD / EUR on the documents of Microsoft Norge (L01) and Crayon Group (L10), realised and year-end exchange differences.

Pure unit tests; the ledger side (T35) is checked on a regenerated database by tools/verify.py.
"""

from __future__ import annotations

from datetime import date, timedelta

from norfingen.generators import fx
from norfingen.generators.bank_transaction_generator import build_cogs_payment, build_outgoing_payment
from norfingen.generators.fx_revaluation import (
    OpenForeignItem,
    reversal_date,
    reversal_description,
    reversal_voucher,
    revaluation_description,
    revaluation_voucher,
)
from norfingen.generators.opex_generator import cogs_payable_for, generate_monthly_opex
from norfingen.generators.supplier_invoice_generator import generate_monthly_supplier_invoices
from norfingen.generators.voucher import VoucherType
from norfingen.seed.roster import numeric_id
from norfingen.seed.workdays import is_working_day

MICROSOFT, CRAYON, ATEA = numeric_id("L01"), numeric_id("L10"), numeric_id("L12")


# ───────────────────────────────────────────── the rate table

def test_the_bundled_rates_are_the_norges_bank_series():
    rows = fx.rates()
    assert rows[0][0] == date(2018, 12, 20) and rows[-1][0] >= date(2026, 11, 27) and len(rows) > 1900
    assert all(8.0 < usd < 12.0 and 9.0 < eur < 13.0 for _, usd, eur in rows)
    assert [d for d, _, _ in rows] == sorted({d for d, _, _ in rows})  # one row per business day, ascending
    assert dict((d, usd) for d, usd, _ in rows)[date(2026, 11, 27)] == 9.7518  # fetched from data.norges-bank.no on 2026-11-29


def test_the_rate_is_the_one_of_the_day_before():
    day = date(2024, 3, 12)  # a Tuesday
    rate, rate_date = fx.rate_before("USD", day)
    assert rate_date == date(2024, 3, 11)
    monday_rate, monday_date = fx.rate_before("EUR", date(2024, 3, 11))
    assert monday_date == date(2024, 3, 8)  # Monday -> Friday: the weekend has no rate
    assert fx.rate_before("USD", date(2018, 1, 1))[1] == fx.rates()[0][0]  # before the file: the first rate
    assert fx.rate_before("USD", date(2035, 1, 1))[1] == fx.rates()[-1][0]  # beyond the file: the last rate is held
    assert rate > 0 and monday_rate > 0


def test_only_microsoft_and_crayon_are_foreign():
    assert fx.FOREIGN_SUPPLIER_IDS == {MICROSOFT: "USD", CRAYON: "EUR"}
    assert fx.foreign_terms(ATEA, 1000.0, date(2024, 3, 12)) is None


def test_the_foreign_amount_times_the_rate_gives_the_booked_nok_back():
    for supplier, currency in ((MICROSOFT, "USD"), (CRAYON, "EUR")):
        terms = fx.foreign_terms(supplier, 123_456.78, date(2023, 6, 30))
        assert terms.currency == currency and terms.rate_date < date(2023, 6, 30)
        assert abs(terms.amount * terms.rate - 123_456.78) <= terms.rate * 0.005 + 1e-6


# ───────────────────────────────────────────── payments and exchange differences

def foreign_payables():
    for month in range(1, 13):
        for voucher in generate_monthly_opex(2024, month):
            payable = cogs_payable_for(voucher)
            if payable is not None and payable.supplier_id in fx.FOREIGN_SUPPLIER_IDS:
                yield payable.model_copy(update={"id": 1000 + month * 10 + payable.supplier_id})


def test_a_foreign_payable_is_paid_at_the_rate_of_the_payment_day_and_the_difference_is_booked():
    seen = {"gain": 0, "loss": 0}
    for payable in foreign_payables():
        transaction, voucher = build_cogs_payment(payable)
        terms = fx.foreign_terms(payable.supplier_id, payable.amount_currency, payable.accrual_date)
        paid = fx.settlement_nok(terms, transaction.date)
        by_account = {p.account.number: p.amount for p in voucher.postings}
        assert by_account[2400] == payable.amount_currency and by_account[1910] == -paid and transaction.amount == paid
        assert abs(sum(p.amount for p in voucher.postings)) < 0.005 and is_working_day(transaction.date)
        if paid > payable.amount_currency:
            assert by_account[8160] == round(paid - payable.amount_currency, 2) and 8060 not in by_account
            seen["loss"] += 1
        elif paid < payable.amount_currency:
            assert by_account[8060] == round(paid - payable.amount_currency, 2) and 8160 not in by_account
            seen["gain"] += 1
        else:
            assert 8060 not in by_account and 8160 not in by_account
    assert seen["gain"] > 0 and seen["loss"] > 0  # real rates move both ways within two months


def test_a_microsoft_purchase_invoice_is_paid_in_usd_too():
    invoices = [i for m in range(1, 13) for i in generate_monthly_supplier_invoices(2024, m) if i.supplier.id == MICROSOFT]
    assert invoices
    for invoice in invoices:
        transaction, voucher = build_outgoing_payment(invoice)
        terms = fx.foreign_terms(MICROSOFT, round(invoice.amountCurrency, 2), invoice.invoiceDate)
        assert transaction.amount == fx.settlement_nok(terms, transaction.date)
        assert {p.account.number for p in voucher.postings} <= {2400, 1910, 8060, 8160}
        assert next(p.amount for p in voucher.postings if p.account.number == 2400) == round(invoice.amountCurrency, 2)


def test_a_supplier_in_nok_is_paid_exactly_as_before():
    invoice = next(i for i in generate_monthly_supplier_invoices(2024, 3) if i.supplier.id not in fx.FOREIGN_SUPPLIER_IDS)
    transaction, voucher = build_outgoing_payment(invoice)
    assert transaction.amount == round(invoice.amountCurrency, 2) and {p.account.number for p in voucher.postings} == {2400, 1910}


# ───────────────────────────────────────────── year-end revaluation

def items():
    return [OpenForeignItem(MICROSOFT, date(2024, 11, 29), 500_000.0), OpenForeignItem(MICROSOFT, date(2024, 12, 2), 300_000.0),
            OpenForeignItem(CRAYON, date(2024, 12, 2), 200_000.0)]


def test_the_revaluation_moves_2400_per_supplier_and_the_difference_goes_to_one_fx_account():
    year_end = date(2024, 12, 31)
    voucher = revaluation_voucher(year_end, items())
    assert voucher.voucherType == VoucherType.ADJUSTMENT and voucher.description == revaluation_description(year_end)
    assert abs(sum(p.amount for p in voucher.postings)) < 0.005
    lines_2400 = {p.supplier.id: p.amount for p in voucher.postings if p.account.number == 2400}
    assert set(lines_2400) == {MICROSOFT, CRAYON}
    for supplier_id, amount in lines_2400.items():
        expected = sum(fx.revalued_nok(fx.foreign_terms(i.supplier_id, i.gross_nok, i.booking_date), year_end) - i.gross_nok
                       for i in items() if i.supplier_id == supplier_id)
        assert abs(amount + expected) < 0.011  # a liability that grew is a credit (negative)
    fx_lines = [p for p in voucher.postings if p.account.number in (8060, 8160)]
    assert len(fx_lines) == 1 and (fx_lines[0].account.number == 8160) == (fx_lines[0].amount > 0)


def test_the_reversal_turns_the_revaluation_around_on_the_first_working_day_of_january():
    year_end = date(2024, 12, 31)
    original = revaluation_voucher(year_end, items())
    back = reversal_voucher(year_end, original)
    assert back.date == reversal_date(year_end) == date(2025, 1, 1) and is_working_day(back.date)
    assert back.description == reversal_description(year_end)
    net = {}
    for p in (*original.postings, *back.postings):
        net[(p.account.number, p.supplier.id if p.supplier else None)] = round(net.get((p.account.number, p.supplier.id if p.supplier else None), 0.0) + p.amount, 2)
    assert all(v == 0.0 for v in net.values())


def test_nothing_open_nothing_to_revalue():
    assert revaluation_voucher(date(2024, 12, 31), []) is None
    assert revaluation_voucher(date(2024, 12, 31), [OpenForeignItem(ATEA, date(2024, 12, 2), 1000.0)]) is None
    assert reversal_date(date(2025, 12, 31)) == date(2026, 1, 1) + timedelta(days=0)


def test_accounts_and_schema():
    from norfingen.db import repository

    assert (8060, "Valutagevinst (agio)", "FINANCIAL_INCOME", None) in repository.ACCOUNTS_SEED
    assert (8160, "Valutatap (disagio)", "FINANCIAL_EXPENSE", None) in repository.ACCOUNTS_SEED
    sql = open(repository.__file__.replace("repository.py", "schema.sql"), encoding="utf-8").read()
    assert "CREATE TABLE IF NOT EXISTS ref_currencies" in sql and "ADD COLUMN IF NOT EXISTS foreign_amount" in sql
