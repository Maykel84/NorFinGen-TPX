"""Analytical dimensions - round 4, step 6: department and project on the operating ledger lines.

NO amount changes in this step: every account keeps its monthly total to the cent. What changes is that each operating line (accounts 3000-7999) says
WHICH DEPARTMENT it belongs to, and that revenue and labour cost can also say which PROJECT. Everything here is a pure function (no randomness, nothing
read from a database), so a re-run of a day produces the same lines.

Department rules (the departments of the roster: 1 Salg, 2 Leveranse, 3 Teknologi, 4 Okonomi):

  * Revenue 3000/3100 and the credit notes against it stay on Salg (the selling unit, the department of the order since the start).
  * Labour 5000/5099/5400/5420 follows the EMPLOYEE: the payroll is booked per department of the people paid (generators/salary_generator.py, pension.py).
  * Delivery costs: 4290 and 4292 (equipment and tools of the support service) on Leveranse, 4291 (Microsoft/Azure resale) on Teknologi.
  * Technology costs: 6410 software licences and 6540 equipment on Teknologi.
  * Selling costs: 7000 travel, 7320 advertising and 7420 representation on Salg.
  * Overhead is booked on Okonomi (the administration cost centre): rent, repairs, external services, office, telephone, canteen, insurance, depreciation,
    other operating cost and the loss on receivables.
  * Below the operating result (8xxx financial items, 8300 tax) and the balance sheet there is no department.

Project rules:

  * Revenue of a customer (3000/3100 and its credit notes) carries the customer's project (PRJ = customer, 1:1) once the customer has been onboarded, i.e.
    from the project's start date; earlier invoices have no project.
  * Labour cost of an employee is spread over the projects they logged hours on in that month, in proportion to the hours; the hours on no project
    (internal work, sickness, leave) leave that share of the cost without a project. The same shares are used for salary, holiday-pay provision, employer
    tax and pension, so a project's labour cost is complete.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Iterable, Optional

from norfingen.generators.voucher import Posting, Voucher, acct
from norfingen.models.base import TripletexRef
from norfingen.seed.payroll import active_employees
from norfingen.seed.roster import EMPLOYEES, PROJECTS, numeric_id

DEPT_SALG, DEPT_LEVERANSE, DEPT_TEKNOLOGI, DEPT_OKONOMI = 1, 2, 3, 4

OPERATING_FROM, OPERATING_TO = 3000, 7999  # accounts that carry a department

ACCOUNT_DEPARTMENT: dict[int, int] = {
    3000: DEPT_SALG, 3100: DEPT_SALG,
    4290: DEPT_LEVERANSE, 4291: DEPT_TEKNOLOGI, 4292: DEPT_LEVERANSE,
    5900: DEPT_OKONOMI,
    6015: DEPT_OKONOMI, 6300: DEPT_OKONOMI, 6410: DEPT_TEKNOLOGI, 6540: DEPT_TEKNOLOGI, 6600: DEPT_OKONOMI, 6700: DEPT_OKONOMI,
    6800: DEPT_OKONOMI, 6900: DEPT_OKONOMI,
    7000: DEPT_SALG, 7320: DEPT_SALG, 7350: DEPT_OKONOMI, 7420: DEPT_SALG, 7500: DEPT_OKONOMI, 7790: DEPT_OKONOMI, 7830: DEPT_OKONOMI,
}
PAYROLL_ACCOUNTS = (5000, 5099, 5400, 5420)  # booked per employee, not by an account rule

_DEPARTMENT_OF_EMPLOYEE: dict[int, int] = {numeric_id(e.number): e.department_number for e in EMPLOYEES}
_PROJECT_START: dict[int, date] = {p.customer_id: p.start_date for p in PROJECTS}  # PRJ id == customer id


def is_operating(account_number: int) -> bool:
    return OPERATING_FROM <= account_number <= OPERATING_TO


def department_of_account(account_number: int) -> Optional[int]:
    return ACCOUNT_DEPARTMENT.get(account_number)


def department_of_employee(employee_id: int) -> int:
    return _DEPARTMENT_OF_EMPLOYEE[employee_id]


def project_of_customer(customer_id: Optional[int], on_date: date) -> Optional[int]:
    """The project of a customer on a date: the 1:1 project from its start date, None before it (or for an unknown customer)."""
    start = _PROJECT_START.get(customer_id) if customer_id is not None else None
    return customer_id if start is not None and on_date >= start else None


def revenue_project(order) -> Optional[TripletexRef]:
    """The project on the revenue line of an invoice (and of the credit note against it): the customer's project as it stood on the INVOICE date, so a
    credit note reverses the very line it corrects."""
    return ref(project_of_customer(order.customer.id if order.customer else None, order.invoiceDate))


def ref(identifier: Optional[int]) -> Optional[TripletexRef]:
    return TripletexRef(id=identifier) if identifier is not None else None


def apply_account_dimensions(voucher: Voucher) -> Voucher:
    """Fills the department of every operating line that has none, from the account rule. Lines that already carry one (revenue, payroll) are kept."""
    for posting in voucher.postings:
        number = posting.account.number
        if posting.department is None and number in ACCOUNT_DEPARTMENT:
            posting.department = ref(ACCOUNT_DEPARTMENT[number])
    return voucher


# ───────────────────────────────────────────── cent-exact allocation

def allocate_cents(amount: float, weights: list[float]) -> list[float]:
    """Splits `amount` into len(weights) parts proportional to the weights, in whole øre, summing to the amount EXACTLY (largest remainder).
    All weights zero (or none) puts everything on the first part."""
    total_cents = round(amount * 100)
    if not weights:
        return []
    weight_sum = sum(weights)
    if weight_sum <= 0:
        parts = [total_cents] + [0] * (len(weights) - 1)
        return [p / 100 for p in parts]
    sign = -1 if total_cents < 0 else 1
    magnitude = abs(total_cents)
    exact = [magnitude * w / weight_sum for w in weights]
    parts = [int(x) for x in exact]
    remainder = magnitude - sum(parts)
    order = sorted(range(len(weights)), key=lambda i: (-(exact[i] - parts[i]), i))
    for i in order[:remainder]:
        parts[i] += 1
    return [sign * p / 100 for p in parts]


# ───────────────────────────────────────────── labour cost: department and project shares per employee

@dataclass(frozen=True)
class Bucket:
    department_id: int
    project_id: Optional[int]


@lru_cache(maxsize=128)
def month_project_hours(year: int, month: int) -> dict[int, dict[Optional[int], float]]:
    """employee id -> {project id or None: hours} of the month, from the same deterministic hour generator that fills hour_entries."""
    from calendar import monthrange

    from norfingen.generators.hours_generator import generate_daily_hours

    result: dict[int, dict[Optional[int], float]] = {}
    for day in range(1, monthrange(year, month)[1] + 1):
        active_ids = [numeric_id(e.number) for e in active_employees(date(year, month, day))]
        for entry in generate_daily_hours(year, month, day, active_ids):
            if entry.hours <= 0:
                continue
            by_project = result.setdefault(entry.employee_id, {})
            by_project[entry.project_id] = by_project.get(entry.project_id, 0.0) + entry.hours
    return result


def employee_buckets(employee_id: int, year: int, month: int) -> list[tuple[Bucket, float]]:
    """(department, project) buckets of an employee's month with their weights. Hours on a project go to that project; the rest (and everything for
    people who log no hours at all) has no project. Sorted, so the output is stable."""
    department = department_of_employee(employee_id)
    hours = month_project_hours(year, month).get(employee_id)
    if not hours:
        return [(Bucket(department, None), 1.0)]
    return [(Bucket(department, project), round(h, 4))
            for project, h in sorted(hours.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))]


def bucket_amounts(per_employee: dict[int, float], year: int, month: int) -> dict[Bucket, float]:
    """Spreads each employee's amount over their buckets (cent-exact) and sums per bucket."""
    out: dict[Bucket, float] = {}
    for employee_id, amount in sorted(per_employee.items()):
        buckets = employee_buckets(employee_id, year, month)
        for (bucket, _), part in zip(buckets, allocate_cents(round(amount, 2), [w for _, w in buckets])):
            out[bucket] = round(out.get(bucket, 0.0) + part, 2)
    return out


def bucket_postings(on_date: date, account_number: int, per_employee: dict[int, float], total: float, year: int, month: int,
                    sign: int = 1, description: Optional[str] = None) -> list[Posting]:
    """The postings of one payroll account split by department and project. They add up to `total` EXACTLY (any difference to the sum of the per-employee
    parts, which can only be a few øre of float noise, goes onto the largest bucket), so the voucher balances as before."""
    amounts = bucket_amounts(per_employee, year, month)
    amounts = {b: a for b, a in amounts.items() if round(a, 2) != 0}
    if not amounts:
        return []
    drift = round(total - sum(amounts.values()), 2)
    if drift:
        biggest = max(amounts, key=lambda b: (abs(amounts[b]), -b.department_id))
        amounts[biggest] = round(amounts[biggest] + drift, 2)
    return [Posting(date=on_date, account=acct(account_number), amount=round(sign * amount, 2), description=description,
                    department=ref(bucket.department_id), project=ref(bucket.project_id))
            for bucket, amount in sorted(amounts.items(), key=lambda kv: (kv[0].department_id, kv[0].project_id is None, kv[0].project_id or 0))
            if round(amount, 2) != 0]


def payroll_bases(payslips: Iterable, wage_types: tuple[int, ...]) -> dict[int, float]:
    """employee id -> sum of the given wage types on their payslip (what a rate such as the 2 % pension is calculated on)."""
    out: dict[int, float] = {}
    for payslip in payslips:
        amount = sum(spec.amount for spec in payslip.specifications if spec.wageType.id in wage_types)
        if amount:
            out[payslip.employee.id] = out.get(payslip.employee.id, 0.0) + amount
    return out
