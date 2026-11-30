"""Round 4, step 6: department and project on the operating ledger lines, and the annual budget.

Pure unit tests; the ledger side (T36-T39) is checked on a regenerated database by tools/verify.py.
"""

from __future__ import annotations

from datetime import date, timedelta

from norfingen.generators import dimensions as dims
from norfingen.generators.budget import FIRST_BUDGET_YEAR, REVENUE_GROWTH_PLAN, budget_rows, is_budget_day
from norfingen.generators.day_events import orders_dated
from norfingen.generators.pension import OTP_RATE, otp_base, otp_base_by_employee, otp_voucher
from norfingen.generators.salary_generator import generate_monthly_salary
from norfingen.generators.sales_voucher import build_sales_voucher
from norfingen.generators.voucher import Posting, Voucher, VoucherType, acct
from norfingen.seed.payroll import active_employees, calc_aga, calc_brutto_with_raises, calc_feriepenger_provision, first_working_day_of_month
from norfingen.seed.roster import EMPLOYEES, PROJECTS, numeric_id


# ───────────────────────────────────────────── cent-exact allocation

def test_allocation_adds_up_to_the_cent():
    for amount, weights in ((100.01, [1, 1, 1]), (-10.0, [3, 1]), (0.05, [1, 1, 1, 1]), (123456.78, [0.3, 7.7, 2.25, 11.0])):
        parts = dims.allocate_cents(amount, weights)
        assert round(sum(parts), 2) == round(amount, 2) and all(round(p, 2) == p for p in parts)
        assert all((p >= 0) == (amount >= 0) or p == 0 for p in parts)
    assert dims.allocate_cents(50.0, [0, 0]) == [50.0, 0.0] and dims.allocate_cents(1.0, []) == []


# ───────────────────────────────────────────── rules

def test_every_operating_account_of_the_generator_has_a_department_or_is_payroll():
    from norfingen.db import repository

    operating = {n for n, _, _, _ in repository.ACCOUNTS_SEED if dims.OPERATING_FROM <= n <= dims.OPERATING_TO}
    assert operating <= set(dims.ACCOUNT_DEPARTMENT) | set(dims.PAYROLL_ACCOUNTS) | {3100}, sorted(operating - set(dims.ACCOUNT_DEPARTMENT))
    assert set(dims.ACCOUNT_DEPARTMENT.values()) <= {1, 2, 3, 4}


def test_the_account_rule_fills_only_what_is_missing():
    voucher = Voucher(date=date(2024, 3, 4), description="t", voucherType=VoucherType.INCOMING_INVOICE, postings=[
        Posting(date=date(2024, 3, 4), account=acct(7420), amount=100.0),
        Posting(date=date(2024, 3, 4), account=acct(6300), amount=50.0, department=dims.ref(dims.DEPT_TEKNOLOGI)),
        Posting(date=date(2024, 3, 4), account=acct(2400), amount=-150.0),
    ])
    dims.apply_account_dimensions(voucher)
    by_account = {p.account.number: p.department.id if p.department else None for p in voucher.postings}
    assert by_account == {7420: dims.DEPT_SALG, 6300: dims.DEPT_TEKNOLOGI, 2400: None}


def test_the_project_starts_with_the_customer_and_is_the_customers_own():
    project = PROJECTS[0]
    assert dims.project_of_customer(project.customer_id, project.start_date) == project.customer_id
    assert dims.project_of_customer(project.customer_id, project.start_date - timedelta(days=1)) is None
    assert dims.project_of_customer(None, date(2024, 1, 1)) is None and dims.project_of_customer(9999, date(2024, 1, 1)) is None
    assert all(numeric_id(p.number) == p.customer_id for p in PROJECTS)  # the 1:1 mapping the hour entries rely on


def test_revenue_carries_the_customers_project_and_the_credit_note_the_same():
    order = next(o for d in (date(2024, 3, 1) + timedelta(days=i) for i in range(60)) for o in orders_dated(d))
    order = order.model_copy(update={"id": 1})
    line = next(p for p in build_sales_voucher(order).postings if p.account.number == 3000)
    assert line.department.id == dims.DEPT_SALG
    assert (line.project.id if line.project else None) == dims.project_of_customer(order.customer.id, order.invoiceDate)


# ───────────────────────────────────────────── payroll

def test_the_payroll_is_split_by_department_and_project_without_moving_a_grosz():
    for year, month in ((2022, 6), (2024, 3), (2025, 12)):
        _, vouchers = generate_monthly_salary(year, month)
        by_account: dict[int, float] = {}
        for voucher in vouchers:
            assert voucher.validate_balance()
            for p in voucher.postings:
                if p.account.number in dims.PAYROLL_ACCOUNTS:
                    assert p.department is not None and p.department.id in (1, 2, 3, 4)
                    if p.project is not None:
                        assert p.project.id in {pr.customer_id for pr in PROJECTS}
                    by_account[p.account.number] = round(by_account.get(p.account.number, 0.0) + p.amount, 2)
        # the departments of the people paid are all present, every line is a positive cost
        assert set(by_account) >= {5000, 5099, 5400}
        lines = [p for v in vouchers for p in v.postings if p.account.number in dims.PAYROLL_ACCOUNTS]
        assert all(p.amount > 0 for p in lines)
        assert {p.department.id for p in lines} == {e.department_number for e in active_employees(first_working_day_of_month(year, month))}


def test_hours_on_a_project_make_that_share_of_the_labour_cost_project_cost():
    year, month = 2024, 3
    hours = dims.month_project_hours(year, month)
    consultant = next(e for e, h in hours.items() if any(p is not None for p in h) and None in h)
    buckets = dict(dims.employee_buckets(consultant, year, month))
    total = sum(hours[consultant].values())
    for bucket, weight in buckets.items():
        assert bucket.department_id == dims.department_of_employee(consultant)
        assert abs(weight - hours[consultant][bucket.project_id]) < 1e-3 and weight <= total
    split = dims.bucket_amounts({consultant: 1000.0}, year, month)
    assert round(sum(split.values()), 2) == 1000.0


def test_the_pension_expense_is_split_too_and_totals_the_same():
    transaction, _ = generate_monthly_salary(2024, 3)
    plain = otp_voucher(transaction.date, otp_base(transaction))
    split = otp_voucher(transaction.date, otp_base(transaction), otp_base_by_employee(transaction))
    assert split.validate_balance() and len(split.postings) > len(plain.postings)
    expense = [p for p in split.postings if p.account.number == 5420]
    assert round(sum(p.amount for p in expense), 2) == plain.postings[0].amount == round(otp_base(transaction) * OTP_RATE, 2)
    assert all(p.department is not None for p in expense)


# ───────────────────────────────────────────── budget

def prior_year():
    """A small, hand-made ledger of the previous year: (month, account, department) -> amount in the ledger's sign."""
    prior = {}
    for month in range(1, 13):
        prior[(month, 3000, 1)] = -1_000_000.0
        prior[(month, 4292, 2)] = 300_000.0
        prior[(month, 6300, 4)] = 40_000.0
        prior[(month, 7420, 1)] = 5_000.0 if month != 3 else 20_000.0
        prior[(month, 7830, 4)] = 9_999.0  # never budgeted
        prior[(month, 5000, 2)] = 777.0  # payroll is budgeted from the roster, never from last year's line
    return prior


def amount(rows, month, account, department=None):
    return round(sum(r.amount for r in rows if r.month == month and r.account_number == account and (department is None or r.department_id == department)), 2)


def test_no_budget_for_the_founding_year_or_without_a_ledger_to_plan_from():
    assert FIRST_BUDGET_YEAR == 2020 and budget_rows(2019, prior_year()) == [] and budget_rows(2024, {}) == []
    assert is_budget_day(date(2024, 1, 1)) and not is_budget_day(date(2019, 1, 1)) and not is_budget_day(date(2024, 1, 2))


def test_revenue_and_delivery_cost_follow_the_planned_growth():
    rows = budget_rows(2024, prior_year())
    growth = 1 + REVENUE_GROWTH_PLAN[2024]
    assert amount(rows, 5, 3000, 1) == round(-12_000_000 * growth / 12, 2) < 0  # credit, Salg
    ratio = 300_000 * 12 / 12_000_000
    assert abs(amount(rows, 5, 4292, 2) - 12_000_000 * growth / 12 * ratio) < 0.02  # the cost keeps last year's share of revenue


def test_other_costs_repeat_last_years_month_plus_inflation_and_unforeseeable_ones_are_left_out():
    rows = budget_rows(2024, prior_year())
    assert amount(rows, 5, 6300, 4) == round(40_000 * 1.03, 2)
    assert amount(rows, 3, 7420, 1) == round(20_000 * 1.03, 2) and amount(rows, 4, 7420, 1) == round(5_000 * 1.03, 2)  # the March peak repeats
    assert not any(r.account_number == 7830 for r in rows)


def test_labour_is_budgeted_from_the_roster_not_from_last_years_ledger():
    rows = budget_rows(2024, prior_year())
    month = 5
    people = active_employees(first_working_day_of_month(2024, month))
    for department in (1, 2, 3, 4):
        group = [e for e in people if e.department_number == department]
        gross = sum(calc_brutto_with_raises(e, 2024, month, raise_rate=0.03) for e in group)
        assert abs(amount(rows, month, 5000, department) - gross) < 0.02
        assert abs(amount(rows, month, 5420, department) - gross * OTP_RATE) < 0.02
        provision = sum(calc_feriepenger_provision(calc_brutto_with_raises(e, 2024, month, raise_rate=0.03)) for e in group)
        assert abs(amount(rows, month, 5099, department) - provision) < 0.02
        aga = sum(calc_aga(calc_brutto_with_raises(e, 2024, month, raise_rate=0.03)) + calc_aga(calc_feriepenger_provision(calc_brutto_with_raises(e, 2024, month, raise_rate=0.03))) for e in group)
        assert abs(amount(rows, month, 5400, department) - aga) < 0.02
    assert 777.0 not in {r.amount for r in rows}


def test_the_budget_is_deterministic_and_covers_every_month():
    assert budget_rows(2025, prior_year()) == budget_rows(2025, prior_year())
    rows = budget_rows(2025, prior_year())
    assert {r.month for r in rows} == set(range(1, 13)) and {r.year for r in rows} == {2025}
    assert all(3000 <= r.account_number <= 7999 and r.department_id in (1, 2, 3, 4) for r in rows)
    assert {e.department_number for e in EMPLOYEES} <= {1, 2, 3, 4}


def test_schema_has_the_dimension_column_the_dedupe_index_and_the_budget_objects():
    from norfingen.db import repository

    sql = open(repository.__file__.replace("repository.py", "schema.sql"), encoding="utf-8").read()
    assert "ADD COLUMN IF NOT EXISTS project_id INTEGER REFERENCES projects(id)" in sql
    assert "CREATE UNIQUE INDEX IF NOT EXISTS postings_dedupe" in sql and "COALESCE(department_id, 0), COALESCE(project_id, 0)" in sql
    assert "CREATE TABLE IF NOT EXISTS budgets" in sql and "CREATE OR REPLACE VIEW v_budget_vs_actual" in sql
    assert "ON CONFLICT (voucher_id, account_number, amount, COALESCE(department_id, 0), COALESCE(project_id, 0))" in open(repository.__file__, encoding="utf-8").read()


def test_the_project_seed_overwrites_stale_rows_so_reference_data_follows_the_roster():
    """Production kept nine projects of the pre-phase-4 roster because the seed used DO NOTHING; T38 caught it (project of another customer)."""
    import inspect

    from norfingen.db import repository

    source = inspect.getsource(repository.seed_projects)
    assert "ON CONFLICT (number) DO UPDATE SET" in source and "ON CONFLICT (number) DO NOTHING" not in source
    assert "customer_id = EXCLUDED.customer_id" in source and "start_date = EXCLUDED.start_date" in source
