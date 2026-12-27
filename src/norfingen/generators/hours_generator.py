"""HourEntry — daily timesheet generator (Layer 2/3, Tier 4).

Logs hours for EVERY active employee. (Until round 5a E05, the System Architect, was deliberately excluded from all hour tracking
- NON_BILLABLE_OVERRIDES = {5}; round 5a removed that exception: E05 is a Teknologi consultant like the others, with one difference kept
on purpose - he is not a candidate for the long-term leave events of leave_events.py, so nobody else's leave moved.)
Round 5a also: no hours on Norwegian public holidays (seed.workdays.is_hours_day), the support work is CONTRACT (subscription work, productive
but not billed by the hour; it was BILLABLE), BILLABLE is only the S04 hourly projects (S04_PROJECTS: hours = the invoiced quantity), and part
of the time on a customer's project is non-billable INTERNAL time ON the project (review, escalation). Department-dependent model:
  - Leveranse/Teknologi (billable — see is_billable_employee): the Phase 6
    ticketing/project model below.
  - Salg (generate_salg_daily_hours): irregular, episodic — only logs on
    ~40% of working days, when there's an actual customer-facing activity.
  - Okonomi (generate_okonomi_daily_hours): regular full days, with a
    month-end closing spike.
All four departments also carry the same absence types (SICK, VACATION,
PARENTAL_LEAVE, WELFARE_LEAVE, FLEX_LEAVE, CHILD_CARE_LEAVE — see
leave_events.py/vacation.py/flex_leave.py), checked before any
department-specific logic runs.

Phase 6, Tasks 3/4 — replaces the "one customer per day" pattern (Phase 4)
with two department-dependent models, because in a small (17-person) team
serving 48 active customers, one consultant physically MUST service
multiple customers per day:
  - Leveranse (support, all customers) — a ticketing model
    (generate_daily_support_hours): several customers per day, short hour
    blocks proportional to segment (TICKET_AVG_HOURS).
  - Teknologi (projects/implementations) — a customer lifecycle model
    (client_lifecycle_phase): a full day at the customer during the
    ONBOARDING phase (the first weeks after onboarding_date), otherwise
    dispersed maintenance across several customers in the MAINTENANCE phase.

This change is PURELY about hour_entries realism — it has no effect on
revenue (order_generator) or payroll (salary_generator, independent of
hours), so it does not change the result of the offline margin sanity-check
(see SESSION_HANDOFF.md, Phase 6) — confirmed again for the "all
departments + absence types" extension (see SESSION_HANDOFF.md's safety-net
note for the measured before/after BILLABLE-hours comparison).

The customer-consultant portfolio is still assigned by
assign_customers_to_consultants(), rotating every ~15 months (see
_rotation_id) — now called separately for the Leveranse pool (all
customers) and the Teknologi pool (only customers in the MAINTENANCE phase,
customers in ONBOARDING have a dedicated team, see
select_active_onboarding_clients)."""

from __future__ import annotations

import calendar
import math
import random
from datetime import date, timedelta
from functools import lru_cache

from norfingen.generators.client_events import event_aware_is_customer_active, hardship_ticket_multiplier_for
from norfingen.generators.company_events import unprofitable_quarter_ticket_multiplier
from norfingen.generators.flex_leave import is_child_care_leave_day, is_flex_leave_day
from norfingen.generators.leave_events import active_leave_period
from norfingen.generators.macro_shock import apply_macro_shock_multiplier
from norfingen.generators.seasonality import fellesferie_activity_multiplier
from norfingen.generators.vacation import is_vacation_day
from norfingen.models.hours import ActivityType, HourEntry
from norfingen.seed.payroll import active_employees
from norfingen.seed.roster import (
    CustomerSeed,
    EmployeeSeed,
    SEGMENT_HOURS_PER_MONTH,
    UTILIZATION_TARGET,
    HOURS_PER_YEAR_PER_CONSULTANT,
    S04_PROJECTS,
    ProjectSeed,
    active_customers,
    employee_by_id,
    numeric_id,
    project_for_customer,
)
from norfingen.seed.workdays import is_hours_day, is_working_day

BILLABLE_DEPARTMENTS = {2, 3}  # Leveranse, Teknologi
NON_BILLABLE_OVERRIDES: frozenset[int] = frozenset()  # round 5a: empty. Was {5} (E05 System Architect, excluded from ALL hour tracking)
SALG_DEPARTMENT = 1
LEVERANSE_DEPARTMENT = 2
TEKNOLOGI_DEPARTMENT = 3
OKONOMI_DEPARTMENT = 4

FULL_WORKDAY_HOURS = 7.5
SICK_PROBABILITY = 0.05  # short, self-certified single-day sick leave

OKONOMI_MONTH_END_HOURS = 9.0
OKONOMI_MONTH_END_WORKING_DAYS = 3  # the last N working days of the month

LEAVE_DESCRIPTIONS = {
    ActivityType.SICK: "Sykefravær",
    ActivityType.VACATION: "Ferie",
    ActivityType.PARENTAL_LEAVE: "Foreldrepermisjon",
    ActivityType.WELFARE_LEAVE: "Velferdspermisjon",
    ActivityType.FLEX_LEAVE: "Avspasering",
    ActivityType.CHILD_CARE_LEAVE: "Omsorgsdager (sykt barn)",
}

BASE_YEAR = 2019
ROTATION_PERIOD_QUARTERS = 5  # ~15 months (the 12-18 range from the task)

MAX_CONSULTANT_CAPACITY_HOURS = HOURS_PER_YEAR_PER_CONSULTANT / 12 * UTILIZATION_TARGET

# Phase 6, Task 3 — Leveranse ticketing model: a consultant serves several
# customers per day instead of one. Average ticket duration increases with
# segment (Enterprise: more complex incidents/infrastructure).
TICKET_AVG_HOURS: dict[str, float] = {
    "Enterprise": 1.2,
    "Mid-market": 0.9,
    "SMB": 0.6,
}
# Round 5a: customer-facing hours per present consultant per day (CONTRACT + non-billable time on the project). The 5.5-7.0 h range was the
# design target before, but the loop ran out of tickets first (<= 5 customers x ~1 h) and only ~3.3 h were logged, a 40 % utilisation. The
# loop now tops the day up to the target (see generate_daily_support_hours); the range moved up a little to land the utilisation at 70-80 %.
TICKET_TARGET_BILLABLE_MIN = 5.8
TICKET_TARGET_BILLABLE_MAX = 7.2
TOP_UP_STEP_HOURS = 0.25
TOP_UP_MAX_HOURS_PER_CUSTOMER = 3.0
PROJECT_NONBILLABLE_SHARE = 0.15  # of the hours on a customer's project: review / escalation / downtime, INTERNAL with the project_id
S04_MAX_DAILY_BILLABLE = 6.0  # an S04 project day above this is shared between two or more consultants
S04_PROJECT_NONBILLABLE_SHARE = 0.15  # extra INTERNAL time on the project on top of the invoiced hours (scoping, handover)
TICKET_CLIENTS_PER_DAY_MIN = 2
TICKET_CLIENTS_PER_DAY_MAX = 5

# Phase 6, Task 4 — customer lifecycle for Teknologi: a full day at the
# customer during implementation (ONBOARDING), then dispersed maintenance
# (MAINTENANCE). CONCURRENT_ONBOARDING_CAPACITY=1 — the small (2-person)
# Teknologi team runs one active implementation project at a time, not
# several in parallel.
ONBOARDING_DURATION_WEEKS: dict[str, int] = {
    "Enterprise": 6,
    "Mid-market": 4,
    "SMB": 2,
}
DEVELOPERS_PER_ONBOARDING: dict[str, int] = {
    "Enterprise": 2,
    "Mid-market": 1,
    "SMB": 1,
}
CONCURRENT_ONBOARDING_CAPACITY = 1


def is_month_end_closing_period(d: date) -> bool:
    """Whether `d` is one of the last OKONOMI_MONTH_END_WORKING_DAYS working
    days of its month (regnskapsavslutning — month-end close)."""
    if not is_working_day(d):
        return False
    last_day_of_month = calendar.monthrange(d.year, d.month)[1]
    working_days = [
        day for day in range(1, last_day_of_month + 1)
        if is_working_day(date(d.year, d.month, day))
    ]
    return d.day in working_days[-OKONOMI_MONTH_END_WORKING_DAYS:]


def is_billable_employee(employee_id: int) -> bool:
    """Whether an employee logs billable hours — Leveranse/Teknologi
    department, minus explicit exceptions (NON_BILLABLE_OVERRIDES). Replaces
    the static BILLABLE_EMPLOYEES list from before Phase 4 — now works for
    any number of employees (E17+ is automatically billable, since they're
    in these departments)."""
    if employee_id in NON_BILLABLE_OVERRIDES:
        return False
    employee = employee_by_id(employee_id)
    return employee.department_number in BILLABLE_DEPARTMENTS


def _rotation_id(year: int, month: int) -> int:
    """Identifier of the customer-consultant portfolio rotation period
    (~15 months, see the module-level docstring, Task 5c) — changes every
    ROTATION_PERIOD_QUARTERS quarters, NOT every month. A deliberate
    deviation from the task's pseudocode (which reseeded the rng fresh EVERY
    month — contradicting the "rotate every 12-18 months" requirement, since
    that would give a completely new assignment every month instead of a
    stable portfolio with periodic rotation)."""
    quarter_index = (year - BASE_YEAR) * 4 + (month - 1) // 3
    return quarter_index // ROTATION_PERIOD_QUARTERS


def assign_customers_to_consultants(
    customers: list[CustomerSeed],
    billable_employees: list[EmployeeSeed],
    year: int,
    month: int,
) -> dict[int, list[CustomerSeed]]:
    """Assigns customers to consultants so that the sum of hours per
    consultant doesn't exceed available capacity
    (roster.SEGMENT_HOURS_PER_MONTH, MAX_CONSULTANT_CAPACITY_HOURS).
    Deterministic — seeded from the rotation period (see _rotation_id), not
    from the exact (year, month), so the portfolio stays stable for ~15
    months instead of changing every month (Task 5c)."""
    rng = random.Random(f"consultant-assignment-{_rotation_id(year, month)}")
    sorted_customers = sorted(customers, key=lambda c: SEGMENT_HOURS_PER_MONTH[c.segment], reverse=True)
    shuffled_employees = list(billable_employees)
    rng.shuffle(shuffled_employees)

    assignment: dict[int, list[CustomerSeed]] = {int(e.number[1:]): [] for e in shuffled_employees}
    employee_load: dict[int, float] = {int(e.number[1:]): 0.0 for e in shuffled_employees}

    for customer in sorted_customers:
        hours_needed = SEGMENT_HOURS_PER_MONTH[customer.segment]
        available = [
            e for e in shuffled_employees
            if employee_load[int(e.number[1:])] + hours_needed <= MAX_CONSULTANT_CAPACITY_HOURS
        ]
        if not available:
            continue  # no free capacity — customer unserved this month (shouldn't happen, see roster.can_onboard_new_customer)
        chosen = min(available, key=lambda e: employee_load[int(e.number[1:])])
        chosen_id = int(chosen.number[1:])
        assignment[chosen_id].append(customer)
        employee_load[chosen_id] += hours_needed

    return assignment


def client_lifecycle_phase(customer: CustomerSeed, on_date: date) -> str:
    """Phase 6, Task 4 — the customer's lifecycle phase from Teknologi's
    perspective: "ONBOARDING" for ONBOARDING_DURATION_WEEKS[segment] weeks
    from onboarding_date (a full day at the customer), then "MAINTENANCE"
    (dispersed maintenance). Does not model a separate STABILIZATION phase —
    a deliberate simplification, since the task doesn't give it a concrete
    duration (unlike ONBOARDING)."""
    onboarding_end = customer.onboarding_date + timedelta(weeks=ONBOARDING_DURATION_WEEKS[customer.segment])
    if customer.onboarding_date <= on_date < onboarding_end:
        return "ONBOARDING"
    return "MAINTENANCE"


def select_active_onboarding_clients(customers: list[CustomerSeed], on_date: date) -> list[CustomerSeed]:
    """Customers currently in implementation, capped at
    CONCURRENT_ONBOARDING_CAPACITY (the earliest onboarded take priority —
    deterministic, no randomness) — the small Teknologi team runs one
    implementation project at a time, even if several customers happen to be
    in their onboarding window simultaneously by the calendar."""
    onboarding_now = [c for c in customers if client_lifecycle_phase(c, on_date) == "ONBOARDING"]
    onboarding_now.sort(key=lambda c: c.onboarding_date)
    return onboarding_now[:CONCURRENT_ONBOARDING_CAPACITY]


def _project_entries(customer: CustomerSeed, hours: float, on_date: date, employee_id: int) -> list[HourEntry]:
    """The hours of one consultant on one customer's subscription project in a day: CONTRACT, plus (for blocks of an hour or more)
    PROJECT_NONBILLABLE_SHARE of it as INTERNAL time ON the project (review, escalation)."""
    project = project_for_customer(customer)
    non_billable = round(hours * PROJECT_NONBILLABLE_SHARE * 4) / 4 if hours >= 1.0 else 0.0
    entries = [HourEntry(
        date=on_date, employee_id=employee_id, project_id=project.customer_id,
        activity_type=ActivityType.CONTRACT, hours=round(hours - non_billable, 2),
        description=f"Support — {customer.name}",
    )]
    if non_billable > 0:
        entries.append(HourEntry(
            date=on_date, employee_id=employee_id, project_id=project.customer_id,
            activity_type=ActivityType.INTERNAL, hours=non_billable,
            description=f"Gjennomgang / eskalering — {customer.name}",
        ))
    return entries


def generate_daily_support_hours(
    employee_id: int,
    assigned_customers: list[CustomerSeed],
    on_date: date,
    rng: random.Random,
    reserved_hours: float = 0.0,
) -> list[HourEntry]:
    """Phase 6, Task 3 — the ticketing model: a consultant serves several
    (TICKET_CLIENTS_PER_DAY_MIN..MAX) customers from their portfolio per day,
    instead of one 6-7.5h block at a single customer (Phase 4). Used both for
    Leveranse (support for all customers) and for Teknologi in the MAINTENANCE
    phase (dispersed maintenance) — see the module-level docstring.

    Round 5a: the work is CONTRACT (subscription work) on the customer's project, with part of it as INTERNAL time on that project
    (_project_entries); the day is topped up to its target (5.8-7.2 h x the activity multiplier) in steps of a quarter of an hour over the
    customers served today (not the ones in a hardship), at most TOP_UP_MAX_HOURS_PER_CUSTOMER each - the loop alone stopped at ~3.3 h. What
    is left of the 7.5 h is generic INTERNAL time (meetings, administration). `reserved_hours` are taken by an S04 project that day."""
    available = round(FULL_WORKDAY_HOURS - reserved_hours, 2)
    if available <= 0:
        return []
    if not assigned_customers:
        return [HourEntry(
            date=on_date, employee_id=employee_id,
            activity_type=ActivityType.INTERNAL,
            hours=available,
            description="Interne møter / administrasjon (no assigned customer)",
        )]

    # Phase 7, Tasks 1a/3c — fellesferie (July, ~50%) and UNPROFITABLE_QUARTER
    # (company-wide, 0.85-0.95, whole quarter) reduce ticket volume; the multiplier
    # scales both the day's target and the number of customers served (the binding
    # ceiling, see the FIX note in the git history of Task 4). Phase 7b, Task 1b —
    # MACRO_SHOCK (COVID_2020, March-June 2020) stacks on top (apply_macro_shock_multiplier).
    activity_multiplier = fellesferie_activity_multiplier(on_date.month) * unprofitable_quarter_ticket_multiplier(on_date.year, on_date.month)
    activity_multiplier = apply_macro_shock_multiplier(on_date.year, on_date.month, activity_multiplier)
    target = min(rng.uniform(TICKET_TARGET_BILLABLE_MIN, TICKET_TARGET_BILLABLE_MAX) * activity_multiplier, available)
    n_clients_today = min(len(assigned_customers), rng.randint(TICKET_CLIENTS_PER_DAY_MIN, TICKET_CLIENTS_PER_DAY_MAX))
    n_clients_today = max(1, round(n_clients_today * activity_multiplier))
    todays_clients = rng.sample(assigned_customers, n_clients_today)

    blocks: list[list] = []  # [customer, hours, hardship?]
    total_hours = 0.0
    for customer in todays_clients:
        if total_hours >= target:
            break
        avg_hours = TICKET_AVG_HOURS[customer.segment]
        hours = round(rng.uniform(avg_hours * 0.6, avg_hours * 1.6) * 4) / 4  # rounded to 0.25h
        # Phase 7, Task 2c — TEMPORARY_HARDSHIP: reduces THIS customer's ticket volume by 40-60%.
        hardship = hardship_ticket_multiplier_for(customer.number, on_date)
        hours = round(hours * hardship * 4) / 4
        hours = min(hours, round(target - total_hours, 2))
        if hours < 0.25:
            continue
        blocks.append([customer, hours, hardship < 1.0])
        total_hours += hours

    topup = [b for b in blocks if not b[2]]
    while topup and round(target - total_hours, 2) >= TOP_UP_STEP_HOURS:
        for block in list(topup):
            if round(target - total_hours, 2) < TOP_UP_STEP_HOURS:
                break
            if block[1] + TOP_UP_STEP_HOURS > TOP_UP_MAX_HOURS_PER_CUSTOMER:
                topup.remove(block)
                continue
            block[1] += TOP_UP_STEP_HOURS
            total_hours += TOP_UP_STEP_HOURS

    entries: list[HourEntry] = []
    for customer, hours, _ in blocks:
        entries.extend(_project_entries(customer, hours, on_date, employee_id))

    internal_hours = round(available - total_hours, 2)
    if internal_hours > 0:
        entries.append(HourEntry(
            date=on_date, employee_id=employee_id,
            activity_type=ActivityType.INTERNAL,
            hours=internal_hours,
            description="Interne møter / administrasjon",
        ))

    return entries


def _planned_absence(employee_id: int, on_date: date) -> bool:
    """Long-term leave, vacation, flex or child-care day: every absence that does not depend on the day's random draw."""
    return (active_leave_period(employee_id, on_date) is not None or is_vacation_day(employee_id, on_date)
            or is_flex_leave_day(employee_id, on_date) or is_child_care_leave_day(employee_id, on_date))


@lru_cache(maxsize=None)
def _s04_schedule(project_number: str) -> dict[date, float]:
    """Billable hours of a whole S04 project per day: its planned (= invoiced) hours spread evenly over the hour days of its window, in tenths
    of an hour by cumulative rounding, so the days add up to the planned hours EXACTLY."""
    project = next(p for p in S04_PROJECTS if p.number == project_number)
    days = []
    day = project.start_date
    while day <= project.end_date:
        # a day counts only if somebody can work on it: at Easter, in July and in early January the whole team is on holiday / flex /
        # child-care days at once (the planned absences are pure functions of the employee and the day; a sick day is a coin flip, not counted)
        billable = [numeric_id(e.number) for e in active_employees(day) if e.department_number in BILLABLE_DEPARTMENTS]
        if is_hours_day(day) and any(not _planned_absence(emp_id, day) for emp_id in billable):
            days.append(day)
        day += timedelta(days=1)
    units = round(project.planned_hours * 10)
    schedule, previous = {}, 0
    for k, day in enumerate(days, start=1):
        cumulative = round(units * k / len(days))
        schedule[day] = (cumulative - previous) / 10
        previous = cumulative
    return schedule


def s04_day_hours(project: ProjectSeed, on_date: date) -> float:
    """The billable hours of the S04 project on a day (0 outside its window and on non-hour days)."""
    return _s04_schedule(project.number).get(on_date, 0.0)


def _rotated(ids: list[int], offset: int) -> list[int]:
    return [ids[(offset + i) % len(ids)] for i in range(len(ids))] if ids else []


def _s04_entries(project: ProjectSeed, project_index: int, on_date: date, primary: list[int], secondary: list[int],
                 last_resort: list[int]) -> list[HourEntry]:
    """BILLABLE hours on an S04 project for the day, shared between as many consultants as S04_MAX_DAILY_BILLABLE needs: the Teknologi consultants
    who are free (`primary`) first, then the other free consultants (`secondary`), then the developers of the running onboarding
    (`last_resort`, their onboarding day gets shorter); the rotation starts at a different person each day. Each consultant also gets S04_PROJECT_NONBILLABLE_SHARE extra INTERNAL time on the project."""
    total = s04_day_hours(project, on_date)
    pool = [eid for group in (primary, secondary, last_resort) for eid in _rotated(group, on_date.toordinal() + project_index)]
    if total <= 0 or not pool:
        return []
    n_workers = min(len(pool), max(1, math.ceil(total / S04_MAX_DAILY_BILLABLE)))
    chosen = pool[:n_workers]
    units = round(total * 10)
    entries: list[HourEntry] = []
    for i, employee_id in enumerate(chosen):
        share = (units // n_workers + (1 if i < units % n_workers else 0)) / 10
        if share <= 0:
            continue
        project_id = numeric_id(project.number)
        entries.append(HourEntry(
            date=on_date, employee_id=employee_id, project_id=project_id, activity_type=ActivityType.BILLABLE, hours=share,
            description=f"Prosjektarbeid (S04) — {project.number}",
        ))
        extra = round(share * S04_PROJECT_NONBILLABLE_SHARE, 1)
        if extra > 0:
            entries.append(HourEntry(
                date=on_date, employee_id=employee_id, project_id=project_id, activity_type=ActivityType.INTERNAL, hours=extra,
                description=f"Prosjektstyring / overlevering (S04) — {project.number}",
            ))
    return entries


def generate_salg_daily_hours(employee_id: int, on_date: date, rng: random.Random) -> list[HourEntry]:
    """Sales works a full day, all of it INTERNAL (round 5b item #10, done with 5a). order_generator.py has no dependency on hour_entries,
    so this can't affect revenue."""
    # The two draws of the old irregular model are kept on purpose: the day's random stream is shared, so dropping them would
    # move the hours of every consultant (and with them the project split of the labour postings).
    if rng.random() <= 0.4:
        rng.uniform(1.5, 4.0)
    return [HourEntry(
        date=on_date, employee_id=employee_id,
        activity_type=ActivityType.INTERNAL,
        hours=FULL_WORKDAY_HOURS,
        description="Salg — kundemøte / tilbud",
    )]


def generate_okonomi_daily_hours(employee_id: int, on_date: date, rng: random.Random) -> list[HourEntry]:
    """Finance works a full day, all of it INTERNAL, with longer days in the last few working days of the month (month-end close)."""
    rng.random()  # the one draw of the old model, kept for the same reason as in generate_salg_daily_hours
    hours = OKONOMI_MONTH_END_HOURS if is_month_end_closing_period(on_date) else FULL_WORKDAY_HOURS
    return [HourEntry(
        date=on_date, employee_id=employee_id,
        activity_type=ActivityType.INTERNAL,
        hours=hours,
        description="Økonomi — driftsoppgaver",
    )]


def generate_daily_hours(year: int, month: int, day: int, active_employee_ids: list[int]) -> list[HourEntry]:
    """Generates hour entries for a specific working day, for every active
    employee (round 5a: E05 too; NON_BILLABLE_OVERRIDES is empty).

    Logic, in order, for each eligible employee:
    1. leave_events.active_leave_period — a precomputed long-term SICK,
       PARENTAL_LEAVE, or WELFARE_LEAVE block. If inside one, that's the
       whole day (a single 0h entry), nothing else below applies.
    2. vacation.is_vacation_day — one of this employee's (up to) 25
       VACATION days for the year. Same shape as #1.
    3. flex_leave.is_flex_leave_day — one of this employee's (up to) 12
       FLEX_LEAVE days for the year. Same shape as #1.
    4. flex_leave.is_child_care_leave_day — one of this employee's (up to)
       10 CHILD_CARE_LEAVE days for the year. Same shape as #1.
    5. ~5% chance of a short, self-certified SICK day.
    6. Department-specific generation for whoever's left (not absent today):
       - Leveranse: the ticketing model (generate_daily_support_hours) over
         a portfolio covering all active customers.
       - Teknologi: a full day (7.5h billable) at a customer in active
         onboarding (DEVELOPERS_PER_ONBOARDING determines which consultants
         are assigned), otherwise the ticketing model over the portfolio of
         customers in the MAINTENANCE phase.
       - Salg: generate_salg_daily_hours (irregular, ~40% of days).
       - Okonomi: generate_okonomi_daily_hours (regular, month-end spike).

    The Leveranse/Teknologi customer-consultant PORTFOLIO ASSIGNMENT
    (assign_customers_to_consultants) deliberately uses the full billable
    roster, NOT filtered by who happens to be absent today — filtering it
    daily would reshuffle a stable, ~15-month rotation every time one
    consultant takes a single sick day (see _rotation_id/Task 5c). Absent
    billable employees are just skipped in the final emission loop instead.

    Deterministic per year+month+day (a local random.Random)."""
    d = date(year, month, day)
    if not is_hours_day(d):  # round 5a: Mon-Fri and not a Norwegian public holiday
        return []

    entries: list[HourEntry] = []
    rng = random.Random(year * 10000 + month * 100 + day)

    eligible_ids = [eid for eid in active_employee_ids if eid not in NON_BILLABLE_OVERRIDES]
    if not eligible_ids:
        return []

    billable_ids = [eid for eid in eligible_ids if is_billable_employee(eid)]
    billable_employees = [employee_by_id(eid) for eid in billable_ids]
    # Phase 7, Task 2c — active_customers() only knows the static churn_date;
    # we additionally apply event_aware_is_customer_active, so a customer
    # that went through BANKRUPTCY (client_events) disappears from the
    # support portfolio starting next month, same as with order_generator.
    customers = [c for c in active_customers(d) if event_aware_is_customer_active(c, d)]

    leveranse_employees = [e for e in billable_employees if e.department_number == LEVERANSE_DEPARTMENT]
    teknologi_employees = [e for e in billable_employees if e.department_number == TEKNOLOGI_DEPARTMENT]

    active_onboarding = select_active_onboarding_clients(customers, d)
    onboarding_employee_ids: set[int] = set()
    if active_onboarding and teknologi_employees:
        onboarding_client = active_onboarding[0]
        n_devs = min(DEVELOPERS_PER_ONBOARDING[onboarding_client.segment], len(teknologi_employees))
        assigned_devs = sorted(teknologi_employees, key=lambda e: e.number)[:n_devs]
        onboarding_employee_ids = {int(e.number[1:]) for e in assigned_devs}

    # Round 5a: the S04 projects (BILLABLE = the hours of the hourly invoices) are staffed FIRST and only from the planned absences, so that a
    # random sick day can not make invoiced hours disappear (whoever is on the project that day does not draw a sick day).
    s04_entries: list[HourEntry] = []
    reserved: dict[int, float] = {}
    planned_present = [eid for eid in billable_ids if not _planned_absence(eid, d)]
    for index, s04_project in enumerate(S04_PROJECTS):
        if not s04_project.start_date <= d <= s04_project.end_date:
            continue
        free = [eid for eid in planned_present if eid not in reserved] or planned_present
        last_resort = sorted(eid for eid in free if eid in onboarding_employee_ids)
        primary = sorted(eid for eid in free if eid not in onboarding_employee_ids
                         and employee_by_id(eid).department_number == TEKNOLOGI_DEPARTMENT)
        secondary = sorted(eid for eid in free if eid not in onboarding_employee_ids and eid not in primary)
        for entry in _s04_entries(s04_project, index, d, primary, secondary, last_resort):
            s04_entries.append(entry)
            reserved[entry.employee_id] = round(reserved.get(entry.employee_id, 0.0) + entry.hours, 2)

    absent_ids: set[int] = set()
    for emp_id in eligible_ids:
        leave = active_leave_period(emp_id, d)
        if leave is not None:
            entries.append(HourEntry(
                date=d, employee_id=emp_id,
                activity_type=leave.activity_type,
                hours=0.0,
                description=LEAVE_DESCRIPTIONS[leave.activity_type],
            ))
            absent_ids.add(emp_id)
            continue

        if is_vacation_day(emp_id, d):
            entries.append(HourEntry(
                date=d, employee_id=emp_id,
                activity_type=ActivityType.VACATION,
                hours=0.0,
                description=LEAVE_DESCRIPTIONS[ActivityType.VACATION],
            ))
            absent_ids.add(emp_id)
            continue

        if is_flex_leave_day(emp_id, d):
            entries.append(HourEntry(
                date=d, employee_id=emp_id,
                activity_type=ActivityType.FLEX_LEAVE,
                hours=0.0,
                description=LEAVE_DESCRIPTIONS[ActivityType.FLEX_LEAVE],
            ))
            absent_ids.add(emp_id)
            continue

        if is_child_care_leave_day(emp_id, d):
            entries.append(HourEntry(
                date=d, employee_id=emp_id,
                activity_type=ActivityType.CHILD_CARE_LEAVE,
                hours=0.0,
                description=LEAVE_DESCRIPTIONS[ActivityType.CHILD_CARE_LEAVE],
            ))
            absent_ids.add(emp_id)
            continue

        sick = rng.random() < SICK_PROBABILITY  # always drawn, so the random stream does not depend on the staffing
        if sick and emp_id not in reserved:
            entries.append(HourEntry(
                date=d, employee_id=emp_id,
                activity_type=ActivityType.SICK,
                hours=0.0,
                description=LEAVE_DESCRIPTIONS[ActivityType.SICK],
            ))
            absent_ids.add(emp_id)

    present_ids = [eid for eid in eligible_ids if eid not in absent_ids]

    for emp_id in present_ids:
        department = employee_by_id(emp_id).department_number
        if department == SALG_DEPARTMENT:
            entries.extend(generate_salg_daily_hours(emp_id, d, rng))
        elif department == OKONOMI_DEPARTMENT:
            entries.extend(generate_okonomi_daily_hours(emp_id, d, rng))

    if not billable_ids:
        return entries

    entries.extend(s04_entries)
    support_assignment = assign_customers_to_consultants(customers, leveranse_employees, year, month)
    maintenance_customers = [c for c in customers if client_lifecycle_phase(c, d) == "MAINTENANCE"]
    maintenance_assignment = assign_customers_to_consultants(maintenance_customers, teknologi_employees, year, month)

    for emp_id in billable_ids:
        if emp_id in absent_ids:
            continue

        employee = employee_by_id(emp_id)

        if employee.department_number == LEVERANSE_DEPARTMENT:
            entries.extend(generate_daily_support_hours(emp_id, support_assignment.get(emp_id, []), d, rng, reserved.get(emp_id, 0.0)))
        elif emp_id in onboarding_employee_ids:
            onboarding_client = active_onboarding[0]
            project = project_for_customer(onboarding_client)
            onboarding_hours = round(FULL_WORKDAY_HOURS - reserved.get(emp_id, 0.0), 2)
            if onboarding_hours > 0:
                entries.append(HourEntry(
                    date=d, employee_id=emp_id,
                    project_id=project.customer_id,
                    activity_type=ActivityType.CONTRACT,
                    hours=onboarding_hours,
                    description=f"Prosjektarbeid (onboarding) — {project.number}",
                ))
        else:
            entries.extend(generate_daily_support_hours(emp_id, maintenance_assignment.get(emp_id, []), d, rng, reserved.get(emp_id, 0.0)))

    return entries
