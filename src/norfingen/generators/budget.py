"""Annual budget by month, operating account and department - round 4, step 6 (budget against actual).

The budget of a year is written ONCE, on 1 January, from information that exists on that day: the previous year's ledger (by month, account and
department) and the roster (who is employed and what they are paid). It never looks at the year it describes, so the actuals deviate from it the way
real ones do. 2019 (the founding year) has no budget. A pure function: the previous year's actuals come in as an argument, nothing is read here.

Sign convention is the ledger's: cost positive (debit), revenue negative (credit); `v_budget_vs_actual` explains the variance.

What the plan assumes (management assumptions, `REVENUE_GROWTH_PLAN` and `OPEX_INFLATION` below; every year the plan was made without knowing the loss of a
customer, a hire that slips or a price change):

  * Revenue (3000, Salg): last year's net revenue x (1 + the planned growth of the year), spread evenly over the twelve months.
  * Delivery cost (4290/4291/4292): the planned revenue x last year's cost ratio of that account, spread evenly.
  * Labour (5000/5099/5400/5420 per department): every employee on the roster on the first working day of the month at their salary with a flat 3 %
    raise from July, holiday-pay provision 12 %, employer tax and 2 % pension on top, as the pay run will compute them but with no sickness and no
    individual raise; June is planned like any other month (the holiday-pay swap is not budgeted).
  * Other operating cost (6xxx/7xxx): the same month of last year x (1 + OPEX_INFLATION), department as booked last year (the account rule when there
    was none). Not budgeted: 7830 loss on receivables (unforeseeable) and 6015 depreciation of assets bought in the year.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from norfingen.generators.dimensions import ACCOUNT_DEPARTMENT, department_of_employee
from norfingen.generators.pension import OTP_RATE
from norfingen.seed.payroll import active_employees, calc_aga, calc_brutto_with_raises, calc_feriepenger_provision, first_working_day_of_month
from norfingen.seed.roster import numeric_id

FIRST_BUDGET_YEAR = 2020

# planned growth of net revenue over the previous year (what the management assumed on 1 January; the actual growth was 145 / 13 / 18 / 27 / 16 / 16 %)
REVENUE_GROWTH_PLAN: dict[int, float] = {2020: 1.30, 2021: 0.15, 2022: 0.20, 2023: 0.22, 2024: 0.18, 2025: 0.15, 2026: 0.14}
OPEX_INFLATION = 0.03
PLANNED_RAISE = 0.03

REVENUE_ACCOUNTS = (3000, 3100)
COGS_ACCOUNTS = (4290, 4291, 4292)
PAYROLL_ACCOUNTS = (5000, 5099, 5400, 5420)
NOT_BUDGETED = (7830, 6015, 5900)  # 5900 is not used by the generator


@dataclass(frozen=True)
class BudgetRow:
    year: int
    month: int
    account_number: int
    department_id: int
    amount: float


def _revenue_total(prior: dict[tuple[int, int, int], float]) -> float:
    return -sum(a for (_, account, _), a in prior.items() if account in REVENUE_ACCOUNTS)


def budget_rows(year: int, prior: dict[tuple[int, int, int], float]) -> list[BudgetRow]:
    """The budget of `year`. `prior` is the ledger of year-1 by (month, account, department) in the ledger's sign (see repository.get_dimension_actuals)."""
    if year < FIRST_BUDGET_YEAR or not prior:
        return []
    out: dict[tuple[int, int, int], float] = {}

    def add(month: int, account: int, department: int, amount: float) -> None:
        key = (month, account, department)
        out[key] = round(out.get(key, 0.0) + amount, 2)

    # revenue and the delivery cost that follows it
    prior_revenue = _revenue_total(prior)
    planned_revenue = prior_revenue * (1 + REVENUE_GROWTH_PLAN.get(year, 0.15))
    for month in range(1, 13):
        add(month, 3000, ACCOUNT_DEPARTMENT[3000], -planned_revenue / 12)
    if prior_revenue > 0:
        for account in COGS_ACCOUNTS:
            ratio = sum(a for (_, acc, _), a in prior.items() if acc == account) / prior_revenue
            for month in range(1, 13):
                add(month, account, ACCOUNT_DEPARTMENT[account], planned_revenue / 12 * ratio)

    # labour from the roster
    for month in range(1, 13):
        for employee in active_employees(first_working_day_of_month(year, month)):
            department = department_of_employee(numeric_id(employee.number))
            gross = calc_brutto_with_raises(employee, year, month, raise_rate=PLANNED_RAISE)
            provision = calc_feriepenger_provision(gross)
            add(month, 5000, department, gross)
            add(month, 5099, department, provision)
            add(month, 5400, department, calc_aga(gross) + calc_aga(provision))
            add(month, 5420, department, gross * OTP_RATE)

    # everything else: last year's same month plus inflation
    for (month, account, department), amount in prior.items():
        if account in REVENUE_ACCOUNTS or account in COGS_ACCOUNTS or account in PAYROLL_ACCOUNTS or account in NOT_BUDGETED:
            continue
        if 6000 <= account <= 7999:
            add(month, account, department, amount * (1 + OPEX_INFLATION))

    return [BudgetRow(year, m, a, d, v) for (m, a, d), v in sorted(out.items()) if v != 0]


def is_budget_day(target: date) -> bool:
    return (target.month, target.day) == (1, 1) and target.year >= FIRST_BUDGET_YEAR
