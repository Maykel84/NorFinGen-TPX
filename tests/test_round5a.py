"""Round 5a (operational realism): hours, S04 projects and project closing. No database."""
import collections
from datetime import date, timedelta

import pytest

from norfingen.generators.client_events import customer_end_date
from norfingen.generators.hours_generator import generate_daily_hours
from norfingen.generators.order_generator import generate_monthly_orders
from norfingen.seed.payroll import active_employees
from norfingen.seed.roster import (
    ALL_PROJECTS,
    PROJECTS,
    S04_LARGE_PROJECT_INVOICES,
    S04_PROJECTS,
    customer_by_number,
    numeric_id,
    product_for_service,
)
from norfingen.seed.workdays import is_hours_day, is_norwegian_public_holiday

PRODUCTIVE = {"BILLABLE", "CONTRACT"}
WORKED = PRODUCTIVE | {"INTERNAL"}


@pytest.fixture(scope="module")
def history():
    rows, day, end = [], date(2019, 1, 1), date(2026, 11, 30)
    while day <= end:
        ids = [numeric_id(e.number) for e in active_employees(day)]
        rows += generate_daily_hours(day.year, day.month, day.day, ids)
        day += timedelta(days=1)
    return rows


def test_norwegian_holidays_have_no_hours():
    assert is_norwegian_public_holiday(date(2026, 4, 3))  # Good Friday
    assert is_norwegian_public_holiday(date(2026, 5, 14))  # Ascension Day
    assert not is_hours_day(date(2026, 12, 25))
    assert is_hours_day(date(2026, 12, 21))
    assert generate_daily_hours(2026, 4, 3, list(range(1, 23))) == []


def test_absence_rows_carry_zero_hours(history):
    assert [r for r in history if r.activity_type.value not in WORKED and r.hours != 0] == []


def test_billable_is_only_s04_and_every_s04_project_is_exact(history):
    ids = {numeric_id(p.number): p for p in S04_PROJECTS}
    done = collections.defaultdict(float)
    for r in history:
        if r.activity_type.value == "BILLABLE":
            assert r.project_id in ids
            assert ids[r.project_id].start_date <= r.date <= ids[r.project_id].end_date
            done[r.project_id] += r.hours
    for pid, project in ids.items():
        assert round(done[pid], 1) == project.planned_hours, project.number


def test_s04_seeds_match_the_hourly_invoices():
    """The static list in the roster must be exactly what order_generator invoices (>= 50 h) up to the newest seeded invoice."""
    found = []
    for year in range(2019, 2027):
        for month in range(1, 13):
            for order in generate_monthly_orders(year, month):
                for line in order.orderLines:
                    if line.count >= 50 and line.product.id == numeric_id(product_for_service("S04").number):
                        found.append((order.customer.id, order.orderDate, float(line.count)))
    seeded = [(numeric_id(number), day, hours) for number, day, hours in S04_LARGE_PROJECT_INVOICES]
    assert sorted((c, str(d), h) for c, d, h in found) == sorted((c, str(d), h) for c, d, h in seeded)


def test_project_numbers_and_types():
    assert len(PROJECTS) == 56 and len(S04_PROJECTS) == 10
    assert len({p.number for p in ALL_PROJECTS}) == len(ALL_PROJECTS)
    assert all(p.project_type == "S04" and p.end_date and p.planned_hours for p in S04_PROJECTS)


def test_churned_and_bankrupt_customers_have_an_end_date():
    assert customer_end_date(customer_by_number("K03")) == date(2023, 4, 1)
    assert customer_end_date(customer_by_number("K12")) == date(2024, 11, 30)  # bankruptcy, no churn_date in the roster
    assert customer_end_date(customer_by_number("K01")) is None


def test_consultant_utilisation_and_full_year_of_e05(history):
    consultants = {numeric_id(e.number) for e in active_employees(date(2025, 12, 31)) if e.department_number in (2, 3)}
    year = [r for r in history if r.date.year == 2025 and r.employee_id in consultants]
    productive = sum(r.hours for r in year if r.activity_type.value in PRODUCTIVE)
    worked = sum(r.hours for r in year if r.activity_type.value in WORKED)
    assert 0.70 <= productive / worked <= 0.80
    assert sum(r.hours for r in year if r.employee_id == 5) > 1300


def test_salg_and_okonomi_work_full_days_all_internal(history):
    staff = {numeric_id(e.number) for e in active_employees(date(2025, 12, 31)) if e.department_number in (1, 4)}
    rows = [r for r in history if r.date.year == 2025 and r.employee_id in staff and r.hours > 0]
    assert {r.activity_type.value for r in rows} == {"INTERNAL"}
    assert {r.hours for r in rows} <= {7.5, 9.0}
    for employee in staff:
        worked = [r.hours for r in rows if r.employee_id == employee]
        assert 7.5 <= sum(worked) / len(worked) <= 8.0  # full days; fewer of them only because of absences
