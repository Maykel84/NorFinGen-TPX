"""In-memory fingerprint of everything the generators produce up to a fixed cutoff.

Used by test_golden_hash.py. No database, no I/O: pure generator output. The
point is to pin the *data* the generators emit for the whole history, so that a
refactor of the pipeline (ordering of calls, splitting a month into days, ...)
that silently changes a drawn value is caught immediately.

Why this works: every random draw in src/ comes from a local
`random.Random(<seed string/int>)`; there is no global stream. Two streams are
shared inside one unit of work (supplier invoices: one per month across all
suppliers; hours: one per day across all employees), so those units must always
be generated whole and then filtered - this fingerprint pins that contract.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta

from norfingen.generators.backfill import months_range
from norfingen.generators.hours_generator import generate_daily_hours, is_working_day
from norfingen.generators.opex_generator import cogs_payable_for, generate_monthly_opex
from norfingen.generators import fx as fx_mod
from norfingen.generators.credit_note import credit_note_for
from norfingen.generators.order_generator import generate_monthly_orders
from norfingen.generators.payment_schedule import payment_schedule
from norfingen.generators.write_off import estate_claim_amount, estate_dividend_date
from norfingen.generators import depreciation as depreciation_mod
from norfingen.generators import pension as pension_mod
from norfingen.generators.salary_generator import generate_monthly_salary
from norfingen.generators.sales_voucher import build_sales_voucher
from norfingen.generators.supplier_invoice_generator import generate_monthly_supplier_invoices
from norfingen.seed.payroll import active_employees, is_date_generatable, should_generate_monthly_salary
from norfingen.seed.roster import numeric_id

CUTOFF = date(2026, 9, 30)
START = date(2019, 1, 1)

# Phase 1 moved the payroll liabilities off the VAT accounts. The move is a bijection, so the
# ORIGINAL frozen salary hash can still be checked: map the new accounts back to the old ones and the
# amounts/dates/structure must hash exactly as before. That proves phase 1 changed account numbers
# and nothing else. (new -> old)
PHASE1_TO_LEGACY_ACCOUNTS = {2930: 2710, 2600: 2740, 2770: 2700, 2940: 2930}


def by_account(postings, remap=None) -> tuple:
    """(account, amount) per account of a voucher, in order of first appearance. Since round 4 step 6 an expense account can be booked as several
    lines (one per department/project); the older golden hashes pin the ACCOUNT TOTALS, which must not move (the split is pinned on its own)."""
    totals: dict[int, float] = {}
    for p in postings:
        number = remap.get(p.account.number, p.account.number) if remap else p.account.number
        totals[number] = round(totals.get(number, 0.0) + p.amount, 2)
    return tuple(totals.items())


def digest(rows) -> str:
    return hashlib.sha256("\n".join(sorted(json.dumps(r, default=str) for r in rows)).encode()).hexdigest()[:16]


def build(cutoff: date = CUTOFF) -> dict:
    orders, invoices, opex, opex_amounts, cogs_amounts, salary_v, salary_v_legacy, hours, sales_v, cogs, opex_net = ([] for _ in range(11))
    cogs_month_net: dict[tuple[str, int], float] = {}  # (month, account) -> net COGS, whoever the supplier is
    opex_non_cogs = []
    otp_v = []
    dim_rows = []  # round 4, step 6: payroll expense lines per (department, project)
    fx_rows = []  # round 4, step 5: the currency, rate and foreign amount of every Microsoft (USD) / Crayon (EUR) document
    credit_rows, schedule_rows, estate_rows = [], [], []  # round 4, step 4a: credit notes, payment schedules, claims in an estate
    asset_additions = []  # (date, cost) of the capitalised L05 invoices: the base of the depreciation
    gross = 0.0
    gl_revenue = 0.0
    for year, month in months_range(START, cutoff):
        for o in generate_monthly_orders(year, month):
            if is_date_generatable(o.orderDate, cutoff):
                orders.append((
                    o.customer.id, o.orderDate.isoformat(), o.status.value,
                    round(sum(l.amountExcludingVatCurrency for l in o.orderLines), 2),
                    round(sum(l.amountCurrency for l in o.orderLines), 2), len(o.orderLines),
                ))
                note = credit_note_for(o)
                if note is not None:
                    credit_rows.append((o.customer.id, o.invoiceDate.isoformat(), note.credit_date.isoformat(), note.net_amount,
                                        note.vat_amount, note.gross_amount, note.is_full, note.reason))
                schedule_rows.append((o.customer.id, o.invoiceDate.isoformat(),
                                      tuple((i.date.isoformat(), i.principal, i.interest) for i in payment_schedule(o))))
                if estate_claim_amount(o):
                    estate_rows.append((o.customer.id, o.invoiceDate.isoformat(), estate_claim_amount(o), estate_dividend_date(o).isoformat()))
                voucher = build_sales_voucher(o)  # phase 3
                sales_v.append((voucher.date.isoformat(), voucher.description,
                                tuple((p.account.number, p.amount) for p in voucher.postings)))
                gl_revenue += -sum(p.amount for p in voucher.postings if p.account.number == 3000)
        for i in generate_monthly_supplier_invoices(year, month):
            if is_date_generatable(i.invoiceDate, cutoff):
                invoices.append((i.invoiceNumber, i.invoiceDate.isoformat(), round(i.amountCurrency, 2)))
                terms = fx_mod.foreign_terms(i.supplier.id, round(i.amountCurrency, 2), i.invoiceDate)
                if terms is not None:
                    fx_rows.append(("invoice", i.supplier.id, i.invoiceDate.isoformat(), terms.currency, terms.rate, terms.amount))
                if i.invoiceNumber.startswith("L05-") and i.amountExcludingVatCurrency >= 30_000.0:
                    asset_additions.append((i.invoiceDate, round(i.amountExcludingVatCurrency, 2)))
        for v in generate_monthly_opex(year, month):
            if is_date_generatable(v.date, cutoff):
                opex.append((v.date.isoformat(), v.description, tuple((p.account.number, p.amount) for p in v.postings)))
                opex_amounts.append((v.description, tuple((p.account.number, p.amount) for p in v.postings)))
                # audit phase 2: the NET cost lines only (every debit except input VAT 2710) - VAT on COGS must not move them
                opex_net.append((v.description, tuple((p.account.number, p.amount) for p in v.postings
                                                       if p.amount > 0 and p.account.number != 2710)))
                payable = cogs_payable_for(v)  # phase 4
                if payable is not None:
                    terms = fx_mod.foreign_terms(payable.supplier_id, payable.amount_currency, payable.accrual_date)
                    if terms is not None:
                        fx_rows.append(("cogs", payable.supplier_id, payable.accrual_date.isoformat(), terms.currency, terms.rate, terms.amount))
                if payable is None:
                    opex_non_cogs.append((v.date.isoformat(), v.description, tuple((p.account.number, p.amount) for p in v.postings)))
                if payable is not None:
                    key = (v.date.strftime("%Y-%m"), payable.account_number)  # round 2, point 3: survives a split between suppliers
                    cogs_month_net[key] = round(cogs_month_net.get(key, 0.0) + payable.amount_excluding_vat_currency, 2)
                    cogs.append((payable.accrual_date.isoformat(), payable.payment_due_date.isoformat(),
                                 payable.account_number, payable.supplier_id, payable.amount_currency))
                    # frozen across phase 2: the NET amount, the very figure amount_currency held before VAT existed
                    cogs_amounts.append((payable.account_number, payable.supplier_id, payable.description,
                                         payable.amount_excluding_vat_currency))
        if should_generate_monthly_salary(year, month, cutoff):
            txn, vouchers = generate_monthly_salary(year, month)
            otp = pension_mod.otp_voucher(txn.date, pension_mod.otp_base(txn))  # round 4, step 2
            otp_split = pension_mod.otp_voucher(txn.date, pension_mod.otp_base(txn), pension_mod.otp_base_by_employee(txn))
            if otp_split is not None:
                dim_rows.extend((otp_split.date.isoformat(), p.account.number, p.department.id if p.department else None,
                                 p.project.id if p.project else None, p.amount) for p in otp_split.postings if p.account.number == 5420)
            if otp is not None:
                otp_v.append((otp.date.isoformat(), otp.description, by_account(otp.postings)))
            for v in vouchers:
                salary_v.append((v.date.isoformat(), v.description, by_account(v.postings)))
                salary_v_legacy.append((v.date.isoformat(), v.description, by_account(v.postings, PHASE1_TO_LEGACY_ACCOUNTS)))
                dim_rows.extend((v.date.isoformat(), p.account.number, p.department.id if p.department else None,
                                 p.project.id if p.project else None, p.amount) for p in v.postings if p.account.number in (5000, 5099, 5400))
            for payslip in txn.payslips:
                for spec in payslip.specifications:
                    if spec.wageType.id in (100, 260):  # Fast lønn + Feriepenger
                        gross += spec.amount

    depreciation_v = []  # round 4, step 2: one voucher a month on the last working day, from the additions above
    for year, month in months_range(START, cutoff):
        voucher = depreciation_mod.depreciation_voucher(depreciation_mod.last_working_day(year, month), asset_additions)
        if voucher is not None and voucher.date <= cutoff:
            depreciation_v.append((voucher.date.isoformat(), voucher.description,
                                   tuple((p.account.number, p.amount) for p in voucher.postings)))

    day = START
    while day <= cutoff:
        if is_working_day(day):
            ids = [numeric_id(e.number) for e in active_employees(day)]
            for e in generate_daily_hours(day.year, day.month, day.day, ids):
                hours.append((e.date.isoformat(), e.employee_id, e.project_id, e.activity_type.value, float(e.hours)))
        day += timedelta(days=1)

    return {
        "orders": (len(orders), digest(orders)),
        "supplier_invoices": (len(invoices), digest(invoices)),
        "opex_vouchers": (len(opex), digest(opex)),  # dates + descriptions + postings (re-pinned in phase 5)
        "opex_amounts": (len(opex_amounts), digest(opex_amounts)),  # descriptions + postings, NO dates (frozen)
        "cogs_payables": (len(cogs), digest(cogs)),  # phase 4: one per 4291/4292 accrual (dates included)
        "opex_net_amounts": (len(opex_net), digest(opex_net)),  # audit phase 2: net debits only, frozen across the VAT change
        "cogs_payable_amounts": (len(cogs_amounts), digest(cogs_amounts)),  # no dates (frozen)
        # round 2, point 3 (COGS split between several suppliers): the TOTAL net COGS per month and account, and every non-COGS
        # operating-cost voucher, are frozen - splitting may only change WHO is owed, never how much or what else is booked
        "cogs_month_net_totals": (len(cogs_month_net), digest(sorted(cogs_month_net.items()))),
        "opex_non_cogs": (len(opex_non_cogs), digest(opex_non_cogs)),
        "otp_vouchers": (len(otp_v), digest(otp_v)),  # round 4, step 2: 2 % of the gross pay, Dr 5420 / Cr 2950 (new, frozen)
        "fx_terms": (len(fx_rows), digest(fx_rows)),  # round 4, step 5: currency, Norges Bank rate and foreign amount per document (new, frozen)
        "credit_notes": (len(credit_rows), digest(credit_rows)),  # round 4, step 4a (new, frozen)
        "payment_schedules": (len(schedule_rows), digest(schedule_rows)),  # round 4, step 4a: every instalment, with interest (new, frozen)
        "estate_claims": (len(estate_rows), digest(estate_rows)),  # round 4, step 4a: write-offs that lodge a claim in an estate (new, frozen)
        "depreciation_vouchers": (len(depreciation_v), digest(depreciation_v)),  # round 4, step 2: Dr 6015 / Cr 1209 (new, frozen)
        "sales_vouchers": (len(sales_v), digest(sales_v)),  # phase 3: Dr 1500 / Cr 3000 / Cr 2700 per invoice
        "revenue_in_gl": round(gl_revenue, 2),
        "salary_vouchers": (len(salary_v_legacy), digest(salary_v_legacy)),  # accounts mapped back: the pre-phase-1 hash
        "salary_vouchers_phase1_accounts": (len(salary_v), digest(salary_v)),  # the real accounts (2930/2600/2770/2940)
        "payroll_dimensions": (len(dim_rows), digest(dim_rows)),  # round 4, step 6: 5000/5099/5400/5420 per department and project (new, frozen)
        "hour_entries": (len(hours), digest(hours)),
        "revenue_net": round(sum(o[3] for o in orders)),
        "payroll_gross": round(gross),
    }
