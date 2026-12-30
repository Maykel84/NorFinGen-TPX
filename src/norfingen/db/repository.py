"""Persistence layer — psycopg2 + Supabase Postgres.

save_all(data) is the main function used as persist_fn in
generators/backfill.py (see run_backfill.py / run_daily.py). It accepts an
Order, SupplierInvoice, SalaryTransaction, or Voucher instance (everything
backfill.py actually emits) — or an equivalent dict (e.g. from
.model_dump()), to stay compatible with the save_all(data: dict) signature
from the task. Every save is idempotent: INSERT ... ON CONFLICT DO NOTHING
on a natural business key (e.g. invoice_number, (customer_id, order_date),
(year, month), (date, description)) — running run_backfill.py / run_daily.py
repeatedly for the same date range does not create duplicates.

seed_reference_data() populates the Layer 1 tables (departments, employees,
employments, customers, suppliers, accounts, vat_types, products) from
norfingen.seed.roster — this is reference data, never emitted by the
Layer 2/3 generators, so it needs to be loaded once at the start
(run_backfill.py and run_daily() always call it, idempotently, in case the
database is empty).
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Optional, Union

import psycopg2

logger = logging.getLogger("norfingen.repository")

from norfingen.config import settings
from norfingen.generators.dimensions import apply_account_dimensions
from norfingen.generators.bank_transaction_generator import OVERDUE_PAYMENT_DELAY_DAYS
from norfingen.generators.voucher import Voucher, VoucherType
from norfingen.models.bank_transaction import BankTransaction, BankTransactionType
from norfingen.models.cogs_payable import CogsPayable, CogsPayableStatus
from norfingen.models.vat_settlement import VatSettlement, VatSettlementStatus
from norfingen.models.base import TripletexRef
from norfingen.models.hours import HourEntry
from norfingen.models.order import Order, OrderLine, OrderStatus
from norfingen.models.salary import SalaryTransaction
from norfingen.models.supplier_invoice import SupplierInvoice
from norfingen.seed.roster import (
    CUSTOMER_NACE,
    CUSTOMER_PRICE_MULTIPLIER,
    CUSTOMERS,
    DEPARTMENTS,
    EMPLOYEES,
    NORWEGIAN_POSTAL_CODES,
    SERVICE_UNIT,
    list_unit_price,
    reference_users,
    PRODUCTS,
    SERVICES,
    SUPPLIER_ADDRESSES,
    ALL_SUPPLIERS,
    numeric_id,
)

MAX_PAYMENT_TERMS_DAYS = 45  # the longest payment_terms in roster.CUSTOMERS (K03/K08)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# The NS 4102 chart of accounts and MVA (VAT) codes are not emitted by any
# generator — this is fixed reference data. Source: docs/norfingen_warstwa1_schemas.html.
# (number, name, type, vat_type_id)
ACCOUNTS_SEED: list[tuple[int, str, str, Optional[int]]] = [
    (1200, "Maskiner og anlegg", "ASSETS", None),
    # Round 4, step 2 (2026-11-25): the structure a real set of books has and the generator lacked. The numbers follow
    # NS 4102 as commonly used (Tripletex-style charts) but were NOT confirmed against a source in this project - they are
    # constants of ONE place (generators/depreciation.py, pension.py, income_tax.py), easy to renumber.
    (1209, "Akkumulerte avskrivninger maskiner og anlegg", "ASSETS", None),
    (1500, "Kundefordringer", "ASSETS", None),
    (1910, "Bankinnskudd, driftskonto", "ASSETS", None),
    (1940, "Bankinnskudd, skattetrekkskonto", "ASSETS", None),
    (2000, "Aksjekapital", "EQUITY_AND_LIABILITY", None),
    (2290, "Annen langsiktig gjeld (lån fra eier)", "EQUITY_AND_LIABILITY", None),
    (2400, "Leverandørgjeld", "EQUITY_AND_LIABILITY", None),
    (2500, "Betalbar skatt", "EQUITY_AND_LIABILITY", None),
    # Phase 1 (docs/SPEC_poprawki_ksiegowe.md) - the 27xx/29xx liabilities follow NS 4102. Until
    # then the payroll liabilities sat on the VAT accounts (2700/2710/2740) and the VAT account
    # (2770) was named after VAT; both are renamed here and payroll moves to its own accounts:
    #   2600 Forskuddstrekk (withheld tax)      2930 Skyldig lønn (net pay owed)
    #   2770 Skyldig AGA (one account: the AGA on the feriepenger provision is NOT split off to 2780 -
    #        a deliberate simplification, see README)       2940 Skyldige feriepenger (the provision)
    # 2700/2710/2740 are the VAT accounts: outgoing / incoming VAT and the settlement account.
    (2600, "Forskuddstrekk", "EQUITY_AND_LIABILITY", None),
    (2700, "Utgående merverdiavgift", "EQUITY_AND_LIABILITY", None),
    (2710, "Inngående merverdiavgift", "EQUITY_AND_LIABILITY", None),
    (2740, "Oppgjørskonto merverdiavgift", "EQUITY_AND_LIABILITY", None),
    (2770, "Skyldig arbeidsgiveravgift", "EQUITY_AND_LIABILITY", None),
    (2930, "Skyldig lønn", "EQUITY_AND_LIABILITY", None),
    (2940, "Skyldige feriepenger", "EQUITY_AND_LIABILITY", None),
    (2950, "Skyldig pensjonspremie (OTP)", "EQUITY_AND_LIABILITY", None),
    (3000, "Salgsinntekter, IT-tjenester", "OPERATING_INCOME", 3),
    (3100, "Lisensintekter", "OPERATING_INCOME", 3),
    (5000, "Lønn, fast", "OPERATING_EXPENSE", None),
    # 2026-09-21 correction — feriepenger is accrued monthly (12% of normal
    # gross), not conjured up in June: DR 5099 / CR 2940 every month, drawn
    # down (DR 2940) instead of hitting 5000 again when actually paid out in
    # June (see seed/payroll.py::calc_feriepenger_provision).
    (5099, "Avsetning feriepenger", "OPERATING_EXPENSE", None),
    (5400, "Arbeidsgiveravgift", "OPERATING_EXPENSE", None),
    (5420, "Innskuddspensjon (OTP)", "OPERATING_EXPENSE", None),
    (5900, "Annen personalkostnad", "OPERATING_EXPENSE", None),
    (6015, "Avskrivning på maskiner og anlegg", "OPERATING_EXPENSE", None),
    (6300, "Husleie og leie av lokaler", "OPERATING_EXPENSE", 1),
    # Round 4, step 3: costs with spikes (generators/opex_extras.py): repairs and marketing. Numbers as commonly used in NS 4102
    # charts, not confirmed against a source (like the round 4 step 2 accounts).
    (6600, "Reparasjon og vedlikehold", "OPERATING_EXPENSE", 1),
    (7320, "Reklamekostnad", "OPERATING_EXPENSE", 1),
    (6410, "Lisenser og programvare", "OPERATING_EXPENSE", 1),
    (6540, "Inventar og utstyr", "OPERATING_EXPENSE", 1),
    (6700, "Fremmed tjeneste", "OPERATING_EXPENSE", 1),
    (6800, "Kontorkostnader", "OPERATING_EXPENSE", 1),
    (6900, "Telefon og internett", "OPERATING_EXPENSE", 1),
    (7000, "Reisekostnader", "OPERATING_EXPENSE", 1),
    (7500, "Forsikringspremier", "OPERATING_EXPENSE", 1),
    # Phase 3 — new cost categories (no VAT, a direct cash cost).
    (4290, "Driftsmateriell for kundeleveranse", "OPERATING_EXPENSE", None),
    (7350, "Kantinetilskudd", "OPERATING_EXPENSE", None),
    (7420, "Representasjon", "OPERATING_EXPENSE", None),
    # Phase 6 — S02 COGS pass-through (replaces the flat Azure cost from Phase 2).
    (4291, "Videresalgskostnad Microsoft/Azure", "OPERATING_EXPENSE", None),
    # Phase 6 — S01 COGS pass-through (RMM/PSA tools, ticketing licenses,
    # EDR/antivirus resold to customers, spare hardware — see roster.calc_s01_cogs_monthly).
    (4292, "Driftskostnad Managed IT Support (RMM/EDR/verktøy)", "OPERATING_EXPENSE", None),
    # Phase 7, Task 3c — UNPROFITABLE_QUARTER: a one-off opex cost
    # (company_events.ACCOUNT_UNEXPECTED_COST), booked via
    # _simple_cost_voucher (no VAT, like 7350/7420) — hence vat_type_id=None.
    (7790, "Annen driftskostnad", "OPERATING_EXPENSE", None),
    # Audit 2026-11-16, phase 4: the loss on a written-off receivable (NS 4102 7830; 7770 is bank and card fees).
    (7830, "Tap på krav", "OPERATING_EXPENSE", None),
    # Audit 2026-11-16, phase 3: interest on the owner loan - a financial cost, outside the 4000-7999 operating result.
    (8150, "Annen rentekostnad", "FINANCIAL_EXPENSE", None),
    # Round 4, step 4a: default interest paid by customers who pay 15+ days late - a financial income, below EBIT.
    (8050, "Annen renteinntekt", "FINANCIAL_INCOME", None),
    # Round 5b, #12: interest on the bank deposit (generators/deposit_interest.py).
    (8040, "Renteinntekt bankinnskudd", "FINANCIAL_INCOME", None),
    # Round 4, step 5: realised and unrealised exchange differences on the USD / EUR supplier documents, below EBIT.
    (8060, "Valutagevinst (agio)", "FINANCIAL_INCOME", None),
    (8160, "Valutatap (disagio)", "FINANCIAL_EXPENSE", None),
    # Round 4, step 2: income tax (22 %), a tax cost BELOW the financial result - outside the 4000-7999 operating result.
    (8300, "Skattekostnad på ordinært resultat", "TAX_EXPENSE", None),
]

# (id, name, number, percentage, vat_code) — id matches the TripletexRef(id=...)
# used in the code (SALES_VAT_TYPE_REF=3, PURCHASE_VAT_TYPE_REF=1).
VAT_TYPES_SEED: list[tuple[int, str, Optional[str], float, str]] = [
    (0, "Utenfor MVA-loven", "0", 0.0, "0"),
    (1, "Inngående MVA, høy sats", "1", 25.0, "1"),
    (3, "Utgående MVA, høy sats", "3", 25.0, "3"),
    (6, "Fritatt / eksport", "6", 0.0, "6"),
]

NORWAY_COUNTRY_ID = 161
NOK_CURRENCY_ID = 1

_conn = None


def get_connection():
    """Lazily creates and caches a single psycopg2 connection — the backfill
    does hundreds/thousands of small inserts, so opening a new connection
    per object would be too costly."""
    global _conn
    if _conn is None or _conn.closed:
        if not settings.DATABASE_URL:
            raise RuntimeError("DATABASE_URL is not set in the environment (.env)")
        _conn = psycopg2.connect(settings.DATABASE_URL)
    return _conn


def close_connection() -> None:
    global _conn
    if _conn is not None and not _conn.closed:
        _conn.close()
    _conn = None


def terminate_stale_sessions(min_idle_seconds: int = 60) -> int:
    """Kills 'idle in transaction' sessions (other than the current one) —
    leftovers from dropped connections (network/machine sleep during the
    backfill). Such a session holds an open transaction with an
    uncommitted INSERT and blocks further inserts into the same
    table/index until the server detects the dead peer via TCP keepalive —
    which can take a very long time and shows up as a "statement timeout"
    on retry over a brand-new connection. Called in run_backfill_daily's
    retry loop after hitting an error. Returns the number of killed
    sessions."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT pid FROM pg_stat_activity
               WHERE datname = current_database()
                 AND state = 'idle in transaction'
                 AND pid <> pg_backend_pid()
                 AND now() - state_change > (%s || ' seconds')::interval""",
            (min_idle_seconds,),
        )
        pids = [row[0] for row in cur.fetchall()]
        for pid in pids:
            cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
    conn.commit()
    return len(pids)


def ensure_schema() -> None:
    """Executes db/schema.sql (16x CREATE TABLE IF NOT EXISTS) — safe to call
    repeatedly, idempotent."""
    sql = SCHEMA_PATH.read_text()
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def _prune_orphaned_employees(cur) -> list[int]:
    """Removes rows from employees/employments whose ID has dropped out of
    the current roster.EMPLOYEES — without this, INSERT ... ON CONFLICT DO
    NOTHING (below) adds new employees but never removes old ones when the
    roster shrinks (exactly what happened in Phase 6: 38->17, while TRUNCATE
    deliberately skips reference tables like employees/customers — see
    SESSION_HANDOFF.md, the "orphaned employees rows" incident).

    Safe by construction: employee_id on payslips/postings/hour_entries has
    no ON DELETE CASCADE (a plain REFERENCES) — if some orphaned ID ever did
    have real transactional data, Postgres will reject the DELETE with an FK
    violation instead of silently wiping the data."""
    current_ids = {numeric_id(e.number) for e in EMPLOYEES}
    cur.execute("SELECT id FROM employees")
    db_ids = {row[0] for row in cur.fetchall()}
    orphaned = sorted(db_ids - current_ids)
    if orphaned:
        cur.execute("DELETE FROM employments WHERE employee_id = ANY(%s)", (orphaned,))
        cur.execute("DELETE FROM employees WHERE id = ANY(%s)", (orphaned,))
    return orphaned


def seed_reference_data(as_of: Optional[date] = None) -> None:
    """Populates the Layer 1 reference tables from norfingen.seed.roster +
    the static chart of accounts/MVA codes. Idempotent (ON CONFLICT DO
    NOTHING) — safe to call on every run_backfill.py / run_daily() start."""
    seed_services()  # BEFORE products — products.service_code has an FK to services(code)

    conn = get_connection()
    with conn.cursor() as cur:
        orphaned = _prune_orphaned_employees(cur)
        if orphaned:
            logger.info("seed_reference_data: removed %d orphaned employees rows: %s", len(orphaned), orphaned)

        for d in DEPARTMENTS:
            cur.execute(
                "INSERT INTO departments (id, name, number) VALUES (%s, %s, %s) "
                "ON CONFLICT (id) DO NOTHING",
                (d.number, d.name, str(d.number)),
            )

        for vat_type in VAT_TYPES_SEED:
            cur.execute(
                "INSERT INTO vat_types (id, name, number, percentage, vat_code) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                vat_type,
            )

        # DO UPDATE, not DO NOTHING: the seed is the source of truth for the chart of accounts, so a
        # renamed account (phase 1: 2700/2710/2740/2770/2930 changed meaning) reaches an existing
        # database on the next run instead of keeping its old name forever.
        for account in ACCOUNTS_SEED:
            cur.execute(
                "INSERT INTO accounts (number, name, type, vat_type_id) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (number) DO UPDATE "
                "SET name = EXCLUDED.name, type = EXCLUDED.type, vat_type_id = EXCLUDED.vat_type_id",
                account,
            )

        for product in PRODUCTS:
            cur.execute(
                """INSERT INTO products (id, name, number, sales_price, vat_type_id, currency_id, service_code)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET
                       name = EXCLUDED.name,
                       number = EXCLUDED.number,
                       sales_price = EXCLUDED.sales_price,
                       service_code = EXCLUDED.service_code""",
                (numeric_id(product.number), product.name, product.number, product.default_price, 3,
                 NOK_CURRENCY_ID, product.service_code),
            )

        for employee in EMPLOYEES:
            emp_id = numeric_id(employee.number)
            cur.execute(
                "INSERT INTO employees (id, first_name, last_name, employee_number, department_id) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (emp_id, employee.first_name, employee.last_name, employee.number, employee.department_number),
            )
            cur.execute(
                "INSERT INTO employments (employee_id, start_date, employment_type, remuneration_type, "
                "weekly_working_hours, percentage, payroll_tax_zone) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                # round 5a: DO UPDATE of start_date. DO NOTHING left the founders at the old single founding date 2019-01-02 (and E17 at
                # 2022-10-15) after the roster spread them over 2019-01..04 - hours and payslips followed the roster, employments did not.
                "ON CONFLICT (employee_id) DO UPDATE SET start_date = EXCLUDED.start_date",
                (emp_id, employee.start_date, "ORDINARY", "FIXED_SALARY", 37.5, 100.0, "ZONE_1"),
            )

        reference_day = as_of
        if reference_day is None:  # like seed_projects: the newest ledger date, never the wall clock
            cur.execute("SELECT MAX(date) FROM vouchers")
            row = cur.fetchone()
            reference_day = row[0] if row and isinstance(row[0], date) else date.min
        for customer in CUSTOMERS:
            nace = CUSTOMER_NACE[customer.number]
            postal_code = NORWEGIAN_POSTAL_CODES[customer.city]
            cur.execute(
                """INSERT INTO customers
                       (id, name, customer_number, city, country_id, currency_id,
                        onboarding_date, churn_date, segment, price_multiplier,
                        nace_code, nace_name, postal_code, churn_reason, users_count)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET
                       onboarding_date = EXCLUDED.onboarding_date,
                       churn_date = EXCLUDED.churn_date,
                       segment = EXCLUDED.segment,
                       price_multiplier = EXCLUDED.price_multiplier,
                       nace_code = EXCLUDED.nace_code,
                       nace_name = EXCLUDED.nace_name,
                       postal_code = EXCLUDED.postal_code,
                       churn_reason = EXCLUDED.churn_reason,
                       users_count = EXCLUDED.users_count""",
                (
                    numeric_id(customer.number), customer.name, customer.number, customer.city,
                    NORWAY_COUNTRY_ID, NOK_CURRENCY_ID,
                    customer.onboarding_date, customer.churn_date, customer.segment,
                    CUSTOMER_PRICE_MULTIPLIER[customer.number],
                    nace.code, nace.name, postal_code,
                    # round 5b: the reason only once the departure has happened; the number of users as of the day being generated
                    customer.churn_reason if customer.churn_date and customer.churn_date <= reference_day else None,
                    round(reference_users(customer, max(reference_day, customer.onboarding_date).year)) if customer.order_pattern != "D" else None,
                ),
            )

        for supplier in ALL_SUPPLIERS:
            cur.execute(
                """INSERT INTO suppliers (id, name, supplier_number, country_id, currency_id, organization_number,
                                          postal_code, city)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET
                       name = EXCLUDED.name,
                       organization_number = EXCLUDED.organization_number,
                       postal_code = EXCLUDED.postal_code,
                       city = EXCLUDED.city""",
                (numeric_id(supplier.number), supplier.name, supplier.number, NORWAY_COUNTRY_ID, NOK_CURRENCY_ID,
                 supplier.real_org_number, SUPPLIER_ADDRESSES[supplier.number][0], SUPPLIER_ADDRESSES[supplier.number][1]),
            )

    conn.commit()
    seed_projects(as_of)
    seed_currencies()


def seed_currencies() -> None:
    """ref_currencies: the Norges Bank daily USD and EUR rates of seed/fx_rates_nok.csv (round 4, step 5). Idempotent."""
    from psycopg2.extras import execute_values

    from norfingen.generators import fx

    rows = [(currency, d, rate) for d, usd, eur in fx.rates() for currency, rate in (("USD", usd), ("EUR", eur))]
    conn = get_connection()
    with conn.cursor() as cur:
        execute_values(cur, "INSERT INTO ref_currencies (currency, rate_date, nok_per_unit) VALUES %s ON CONFLICT DO NOTHING", rows, page_size=2000)
    conn.commit()


def seed_projects(as_of: Optional[date] = None) -> None:
    """Populates the projects table from norfingen.seed.roster.ALL_PROJECTS (50 subscription projects + the S04 projects).
    Idempotent. ON CONFLICT DO UPDATE (not DO NOTHING), like seed_services: the roster is the source of truth (phase 4 changed the project list,
    and DO NOTHING left old rows in production, gl_checks T38).

    Round 5a: status and end_date. A subscription project is ACTIVE without an end date while its customer is served; from the customer's last
    day (churn_date, or the end of the month of a BANKRUPTCY event, client_events.customer_end_date) it is CLOSED with that end_date. A future
    departure does not close anything yet: `as_of` - the last day being generated; by default the newest ledger date - decides. S04 projects carry their own window and status (COMPLETED)."""
    from norfingen.generators.client_events import customer_end_date
    from norfingen.seed.roster import ALL_PROJECTS, customer_by_number

    conn = get_connection()
    with conn.cursor() as cur:
        if as_of is None:
            cur.execute("SELECT MAX(date) FROM vouchers")
            row = cur.fetchone()
            as_of = row[0] if row and isinstance(row[0], date) else date.min
        for project in ALL_PROJECTS:
            end_date, status = project.end_date, project.status
            if project.project_type == "SUBSCRIPTION":
                customer_end = customer_end_date(customer_by_number(f"K{project.customer_id:02d}"))
                if customer_end is not None and customer_end <= as_of:
                    end_date, status = customer_end, "CLOSED"
            cur.execute(
                "INSERT INTO projects (id, number, name, customer_id, start_date, end_date, status, project_type) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (number) DO UPDATE SET "
                "name = EXCLUDED.name, customer_id = EXCLUDED.customer_id, start_date = EXCLUDED.start_date, "
                "end_date = EXCLUDED.end_date, status = EXCLUDED.status, project_type = EXCLUDED.project_type",
                (numeric_id(project.number), project.number, project.name, project.customer_id, project.start_date,
                 end_date, status, project.project_type),
            )
    conn.commit()


def seed_services() -> None:
    """Populates the services table from norfingen.seed.roster.SERVICES
    (Phase 1). ON CONFLICT DO UPDATE (not DO NOTHING) — the service catalog
    is metadata that should reflect the current state of roster.py on every
    seed, not just the first one."""
    conn = get_connection()
    with conn.cursor() as cur:
        for service in SERVICES:
            cur.execute(
                """INSERT INTO services
                       (code, name, description, billing_model, availability,
                        base_price_enterprise, base_price_mid, base_price_smb,
                        unit, unit_price_enterprise, unit_price_mid, unit_price_smb)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (code) DO UPDATE SET
                       name = EXCLUDED.name,
                       description = EXCLUDED.description,
                       billing_model = EXCLUDED.billing_model,
                       availability = EXCLUDED.availability,
                       base_price_enterprise = EXCLUDED.base_price_enterprise,
                       base_price_mid = EXCLUDED.base_price_mid,
                       base_price_smb = EXCLUDED.base_price_smb,
                       unit = EXCLUDED.unit,
                       unit_price_enterprise = EXCLUDED.unit_price_enterprise,
                       unit_price_mid = EXCLUDED.unit_price_mid,
                       unit_price_smb = EXCLUDED.unit_price_smb""",
                (
                    service.code, service.name, service.description,
                    service.billing_model.value, service.availability.value,
                    service.base_price_enterprise, service.base_price_mid, service.base_price_smb,
                    SERVICE_UNIT[service.code],
                    *(list_unit_price(service, segment) for segment in ("Enterprise", "Mid-market", "SMB")),
                ),
            )
    conn.commit()


def month_already_generated(year: int, month: int) -> bool:
    """Checks whether orders for a given month already exist in the
    database — lets run_daily() skip generation, instead of relying solely
    on ON CONFLICT DO NOTHING (correct, but generates and discards the
    whole month for nothing)."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM orders WHERE EXTRACT(year FROM order_date) = %s "
            "AND EXTRACT(month FROM order_date) = %s",
            (year, month),
        )
        count = cur.fetchone()[0]
    return count > 0


def _upsert_get_id(cur, insert_sql: str, insert_params: tuple, select_sql: str, select_params: tuple) -> int:
    """INSERT ... ON CONFLICT DO NOTHING RETURNING id; on a conflict (no row
    returned), fetches the existing id via select_sql. This pattern is
    needed because ON CONFLICT DO NOTHING returns no row when nothing was
    inserted."""
    cur.execute(insert_sql, insert_params)
    row = cur.fetchone()
    if row is not None:
        return row[0]
    cur.execute(select_sql, select_params)
    row = cur.fetchone()
    return row[0]


def _ref_id(ref) -> Optional[int]:
    return ref.id if ref is not None else None


def _save_order(cur, order: Order) -> None:
    order_id = _upsert_get_id(
        cur,
        """INSERT INTO orders
               (customer_id, order_date, delivery_date, invoice_date, invoices_due_in,
                invoices_due_in_type, department_id, currency_id, is_prioritize_vat, comment,
                our_contact_id, status)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (customer_id, order_date) DO NOTHING
           RETURNING id""",
        (
            order.customer.id,
            order.orderDate,
            order.deliveryDate,
            order.invoiceDate,
            order.invoicesDueIn,
            order.invoicesDueInType.value,
            _ref_id(order.department),
            _ref_id(order.currency),
            order.isPrioritizeVat,
            order.comment,
            _ref_id(order.ourContact),
            order.status.value,
        ),
        "SELECT id FROM orders WHERE customer_id = %s AND order_date = %s",
        (order.customer.id, order.orderDate),
    )

    for line in order.orderLines:
        cur.execute(
            """INSERT INTO order_lines
                   (order_id, product_id, count, unit_price_excluding_vat_currency, vat_type_id,
                    discount, amount_excluding_vat_currency, amount_currency)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (order_id, product_id) DO NOTHING""",
            (
                order_id,
                _ref_id(line.product),
                line.count,
                line.unitPriceExcludingVatCurrency,
                _ref_id(line.vatType),
                line.discount,
                line.amountExcludingVatCurrency,
                line.amountCurrency,
            ),
        )


def _save_supplier_invoice(cur, invoice: SupplierInvoice) -> None:
    cur.execute(
        """INSERT INTO supplier_invoices
               (invoice_number, supplier_id, invoice_date, received_date, payment_due_date,
                amount_currency, amount_excluding_vat_currency, vat_amount_currency, currency_id,
                account_number, vat_type_id, comment, status, currency, foreign_amount, exchange_rate, rate_date)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (invoice_number) DO NOTHING""",
        (
            invoice.invoiceNumber,
            invoice.supplier.id,
            invoice.invoiceDate,
            invoice.receivedDate,
            invoice.paymentDueDate,
            invoice.amountCurrency,
            invoice.amountExcludingVatCurrency,
            invoice.vatAmountCurrency,
            _ref_id(invoice.currency),
            _ref_id(invoice.account),
            _ref_id(invoice.vatType),
            invoice.comment,
            invoice.status.value,
            *_foreign_columns(invoice.supplier.id, invoice.amountCurrency, invoice.invoiceDate),
        ),
    )


def _save_salary_transaction(cur, transaction: SalaryTransaction) -> int:
    transaction_id = _upsert_get_id(
        cur,
        """INSERT INTO salary_transactions (date, year, month, status)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (year, month) DO NOTHING
           RETURNING id""",
        (transaction.date, transaction.year, transaction.month, transaction.status.value),
        "SELECT id FROM salary_transactions WHERE year = %s AND month = %s",
        (transaction.year, transaction.month),
    )

    for payslip in transaction.payslips:
        payslip_id = _upsert_get_id(
            cur,
            """INSERT INTO payslips (transaction_id, employee_id, date, amount)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (transaction_id, employee_id) DO NOTHING
               RETURNING id""",
            (transaction_id, payslip.employee.id, payslip.date, payslip.amount),
            "SELECT id FROM payslips WHERE transaction_id = %s AND employee_id = %s",
            (transaction_id, payslip.employee.id),
        )

        for spec in payslip.specifications:
            cur.execute(
                """INSERT INTO salary_specifications (payslip_id, wage_type_id, description, amount)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (payslip_id, wage_type_id) DO NOTHING""",
                (payslip_id, spec.wageType.id, spec.description, spec.amount),
            )

    return transaction_id


def _save_voucher(cur, voucher: Voucher) -> int:
    voucher_id = _upsert_get_id(
        cur,
        """INSERT INTO vouchers (date, description, voucher_type)
           VALUES (%s, %s, %s)
           ON CONFLICT (date, description) DO NOTHING
           RETURNING id""",
        (voucher.date, voucher.description, voucher.voucherType.value),
        "SELECT id FROM vouchers WHERE date = %s AND description = %s",
        (voucher.date, voucher.description),
    )

    apply_account_dimensions(voucher)  # round 4, step 6: the department of every operating line that has none yet
    for posting in voucher.postings:
        cur.execute(
            """INSERT INTO postings
                   (voucher_id, date, description, account_number, amount, currency,
                    vat_type_id, vat_amount, customer_id, supplier_id, employee_id, department_id, project_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (voucher_id, account_number, amount, COALESCE(department_id, 0), COALESCE(project_id, 0)) DO NOTHING""",
            (
                voucher_id,
                posting.date,
                posting.description,
                posting.account.number,
                posting.amount,
                posting.currency,
                _ref_id(posting.vatType),
                posting.vatAmount,
                _ref_id(posting.customer),
                _ref_id(posting.supplier),
                _ref_id(posting.employee),
                _ref_id(posting.department),
                _ref_id(posting.project),
            ),
        )

    return voucher_id


def _model_from_dict(data: dict):
    """Reconstructs a Pydantic model from a dict (e.g. .model_dump()) based
    on characteristic fields — lets save_all() accept a dict per the
    save_all(data: dict) signature from the task, not just live model
    instances."""
    if "voucherType" in data:
        return Voucher.model_validate(data)
    if "orderLines" in data:
        return Order.model_validate(data)
    if "invoiceNumber" in data:
        return SupplierInvoice.model_validate(data)
    if "payslips" in data:
        return SalaryTransaction.model_validate(data)
    raise ValueError(f"save_all: cannot recognize the data type from keys {sorted(data)}")


def save_all(data: Union[Order, SupplierInvoice, SalaryTransaction, Voucher, dict]) -> None:
    """Idempotent save of a single object generated by the Layer 2/3
    generators, to Supabase. Used as persist_fn in generators/backfill.py —
    the backfill calls it once per Order/SupplierInvoice/SalaryTransaction/
    Voucher, along with its children (orderLines/payslips+specifications/postings)."""
    if isinstance(data, dict):
        data = _model_from_dict(data)

    conn = get_connection()
    with conn.cursor() as cur:
        if isinstance(data, Order):
            _save_order(cur, data)
        elif isinstance(data, SupplierInvoice):
            _save_supplier_invoice(cur, data)
        elif isinstance(data, SalaryTransaction):
            _save_salary_transaction(cur, data)
        elif isinstance(data, Voucher):
            _save_voucher(cur, data)
        else:
            raise TypeError(f"save_all: unsupported type {type(data)!r}")
    conn.commit()


def save_orders(orders: list[Order]) -> None:
    """Saves a list of Order (e.g. from generate_daily_orders) — a thin
    wrapper over save_all() for multiple objects at once, as in run_daily.py."""
    for order in orders:
        save_all(order)


def _save_bank_transaction(cur, transaction: BankTransaction, voucher_id: Optional[int]) -> None:
    cur.execute(
        """INSERT INTO bank_transactions
               (date, amount, transaction_type, description, customer_id, supplier_id,
                order_id, supplier_invoice_id, salary_transaction_id, cogs_payable_id, vat_settlement_id,
                account_from, account_to, voucher_id, interest_amount)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT DO NOTHING""",
        (
            transaction.date,
            transaction.amount,
            transaction.transaction_type.value,
            transaction.description,
            transaction.customer_id,
            transaction.supplier_id,
            transaction.order_id,
            transaction.supplier_invoice_id,
            transaction.salary_transaction_id,
            transaction.cogs_payable_id,
            transaction.vat_settlement_id,
            transaction.account_from,
            transaction.account_to,
            voucher_id,
            transaction.interest_amount,
        ),
    )


def save_bank_transactions(transactions: list[tuple[BankTransaction, Voucher]]) -> None:
    """Saves (BankTransaction, Voucher) pairs from
    generate_daily_bank_transactions. For OUTGOING payments, marks the
    linked supplier_invoice as PAID — so get_unpaid_supplier_invoices()
    won't return it again the next day (without this the status would stay
    stuck at UNPAID/the generator's heuristic)."""
    conn = get_connection()
    with conn.cursor() as cur:
        for transaction, voucher in transactions:
            voucher_id = _save_voucher(cur, voucher)
            _save_bank_transaction(cur, transaction, voucher_id)
            if transaction.transaction_type == BankTransactionType.OUTGOING and transaction.supplier_invoice_id is not None:
                cur.execute(
                    "UPDATE supplier_invoices SET status = 'PAID' WHERE id = %s",
                    (transaction.supplier_invoice_id,),
                )
            if transaction.transaction_type == BankTransactionType.OUTGOING and transaction.cogs_payable_id is not None:
                cur.execute(
                    "UPDATE cogs_payables SET status = 'PAID' WHERE id = %s",
                    (transaction.cogs_payable_id,),
                )
            if transaction.vat_settlement_id is not None:  # a payment OR a refund: either way the term is closed
                cur.execute(
                    "UPDATE vat_settlements SET status = 'PAID' WHERE id = %s",
                    (transaction.vat_settlement_id,),
                )
    conn.commit()


def _save_hour_entry(cur, entry: HourEntry) -> None:
    # ON CONFLICT with no column list (not "ON CONFLICT (date, employee_id,
    # project_id, activity_type)") deliberately — this catches a violation
    # of EITHER of the two unique indexes on this table: the full UNIQUE
    # (project_id NOT NULL, BILLABLE) and the partial
    # hour_entries_unique_null_project (project_id IS NULL, INTERNAL/SICK).
    # A named conflict target would only catch the first of these — exactly
    # this gap caused the 2026-09-04 incident (duplicate INTERNAL/SICK rows
    # from two independent run_daily() runs for the same day, see
    # schema.sql and docs/SESSION_HANDOFF.md).
    cur.execute(
        """INSERT INTO hour_entries (date, employee_id, project_id, activity_type, hours, description)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT DO NOTHING""",
        (entry.date, entry.employee_id, entry.project_id, entry.activity_type.value, entry.hours, entry.description),
    )


def save_hour_entries(entries: list[HourEntry]) -> None:
    conn = get_connection()
    with conn.cursor() as cur:
        for entry in entries:
            _save_hour_entry(cur, entry)
    conn.commit()


def _foreign_columns(supplier_id: int, gross: float, booking_date: date) -> tuple:
    """(currency, foreign_amount, exchange_rate, rate_date) of a document of a foreign supplier, all NULL for NOK (round 4, step 5)."""
    from norfingen.generators.fx import foreign_terms

    terms = foreign_terms(supplier_id, round(gross, 2), booking_date)
    return (terms.currency, terms.amount, terms.rate, terms.rate_date) if terms is not None else (None, None, None, None)


def save_cogs_accrual(voucher: Voucher, payable: CogsPayable) -> None:
    """Saves a COGS accrual voucher together with its payable (phase 4) in one transaction - a voucher whose
    liability never becomes payable is exactly the gap this table closes. Idempotent: the voucher is unique on
    (date, description) and the payable on voucher_id."""
    conn = get_connection()
    with conn.cursor() as cur:
        voucher_id = _save_voucher(cur, voucher)
        cur.execute(
            """INSERT INTO cogs_payables
                   (voucher_id, supplier_id, account_number, accrual_date, payment_due_date,
                    description, amount_excluding_vat_currency, vat_amount_currency, amount_currency, status,
                    currency, foreign_amount, exchange_rate, rate_date)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (voucher_id) DO NOTHING""",
            (voucher_id, payable.supplier_id, payable.account_number, payable.accrual_date,
             payable.payment_due_date, payable.description, payable.amount_excluding_vat_currency,
             payable.vat_amount_currency, payable.amount_currency, payable.status.value,
             *_foreign_columns(payable.supplier_id, payable.amount_currency, payable.accrual_date)),
        )
    conn.commit()


def get_unpaid_cogs_payables(as_of: date, lookback_days: Optional[int] = None) -> list[CogsPayable]:
    """UNPAID COGS payables whose due date falls in [as_of - lookback_days, as_of] - the same window and the same
    contract as get_unpaid_supplier_invoices(): save_bank_transactions() flips the status once the payment is booked,
    so a payable, once processed, never shows up again. (The default window is resolved here, not in the
    signature: the constant it uses is defined further down the module.)"""
    if lookback_days is None:
        lookback_days = MAX_PAYMENT_TERMS_DAYS + PAYMENT_WEEKEND_SHIFT_MARGIN_DAYS
    conn = get_connection()
    start = as_of - timedelta(days=lookback_days)
    with conn.cursor() as cur:
        cur.execute(
            """SELECT id, accrual_date, payment_due_date, account_number, supplier_id, description,
                      amount_excluding_vat_currency, vat_amount_currency, amount_currency
               FROM cogs_payables
               WHERE status = 'UNPAID' AND payment_due_date BETWEEN %s AND %s ORDER BY id""",
            (start, as_of),
        )
        rows = cur.fetchall()
    conn.commit()
    return [
        CogsPayable(
            id=pid, accrual_date=accrual_date, payment_due_date=due, account_number=account,
            supplier_id=supplier_id, description=description, amount_excluding_vat_currency=float(net),
            vat_amount_currency=float(vat), amount_currency=float(amount), status=CogsPayableStatus.UNPAID,
        )
        for pid, accrual_date, due, account, supplier_id, description, net, vat, amount in rows
    ]


def get_vat_period_totals(period_start: date, period_end: date) -> tuple[float, float]:
    """(output VAT, input VAT) booked in the ledger in [period_start, period_end], both positive: the credit turnover of
    2700 and the debit turnover of 2710. The settlement vouchers themselves are left out, so the figures are the same
    before and after a term has been settled (re-running a day cannot change them)."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT COALESCE(SUM(CASE WHEN p.account_number = 2700 THEN -p.amount END), 0),
                      COALESCE(SUM(CASE WHEN p.account_number = 2710 THEN p.amount END), 0)
               FROM postings p JOIN vouchers v ON v.id = p.voucher_id
               WHERE p.account_number IN (2700, 2710) AND v.date BETWEEN %s AND %s
                 AND NOT EXISTS (SELECT 1 FROM vat_settlements s WHERE s.voucher_id = v.id)""",
            (period_start, period_end),
        )
        output_vat, input_vat = cur.fetchone()
    conn.commit()
    return round(float(output_vat), 2), round(float(input_vat), 2)


def get_open_foreign_items(as_of: date) -> list:
    """The foreign-currency supplier documents (generators/fx.py) booked on or before `as_of` and not yet paid ON that day: purchase invoices and COGS
    payables of Microsoft (USD) and Crayon (EUR). Decided by DATE (a payment after `as_of` does not count), so the answer for a past day never
    changes. Input of the year-end revaluation (round 4, step 5)."""
    from norfingen.generators.fx import FOREIGN_SUPPLIER_IDS
    from norfingen.generators.fx_revaluation import OpenForeignItem

    suppliers = list(FOREIGN_SUPPLIER_IDS)
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT cp.supplier_id, cp.accrual_date, cp.amount_currency
               FROM cogs_payables cp
               LEFT JOIN bank_transactions b ON b.cogs_payable_id = cp.id AND b.transaction_type = 'OUTGOING'
               WHERE cp.supplier_id = ANY(%s) AND cp.accrual_date <= %s AND (b.date IS NULL OR b.date > %s)
               UNION ALL
               SELECT si.supplier_id, si.invoice_date, si.amount_currency
               FROM supplier_invoices si
               LEFT JOIN bank_transactions b ON b.supplier_invoice_id = si.id AND b.transaction_type = 'OUTGOING'
               WHERE si.supplier_id = ANY(%s) AND si.invoice_date <= %s AND (b.date IS NULL OR b.date > %s)
               ORDER BY 1, 2""",
            (suppliers, as_of, as_of, suppliers, as_of, as_of),
        )
        rows = cur.fetchall()
    conn.commit()
    return [OpenForeignItem(supplier_id=r[0], booking_date=r[1], gross_nok=float(r[2])) for r in rows]


def get_voucher_by_description(on_date: date, description: str) -> Optional[Voucher]:
    """A booked voucher (with its postings) by its natural key (date, description), or None - what a reversal entry is built from."""
    from norfingen.generators.voucher import Posting, acct

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT id, voucher_type FROM vouchers WHERE date = %s AND description = %s", (on_date, description))
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return None
        cur.execute("SELECT account_number, amount, supplier_id FROM postings WHERE voucher_id = %s ORDER BY id", (row[0],))
        lines = cur.fetchall()
    conn.commit()
    return Voucher(
        date=on_date, description=description, voucherType=VoucherType(row[1]),
        postings=[Posting(date=on_date, account=acct(a), amount=float(amount),
                          supplier=TripletexRef(id=sid) if sid is not None else None) for a, amount, sid in lines],
    )


def get_asset_additions(up_to: date) -> list[tuple[date, float]]:
    """(date, cost) of every addition to the fixed asset account 1200 booked on or before `up_to`: the debit postings of the
    capitalised purchase invoices. Depreciation is a pure function of this list and of the month (generators/depreciation.py)."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT v.date, p.amount FROM postings p JOIN vouchers v ON v.id = p.voucher_id
               WHERE p.account_number = 1200 AND p.amount > 0 AND v.date <= %s ORDER BY v.date, p.id""",
            (up_to,),
        )
        rows = [(d, round(float(a), 2)) for d, a in cur.fetchall()]
    conn.commit()
    return rows


def get_dimension_actuals(year: int) -> dict[tuple[int, int, int], float]:
    """The operating ledger (accounts 3000-7999) of one calendar year by (month, account, department), in the ledger's sign. Lines without a
    department are left out. The input of generators/budget.py on 1 January of the next year."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT EXTRACT(MONTH FROM date)::int, account_number, department_id, SUM(amount)
               FROM postings
               WHERE date >= %s AND date < %s AND account_number BETWEEN 3000 AND 7999 AND department_id IS NOT NULL
               GROUP BY 1, 2, 3""",
            (date(year, 1, 1), date(year + 1, 1, 1)),
        )
        rows = {(m, a, d): round(float(x), 2) for m, a, d, x in cur.fetchall()}
    conn.commit()
    return rows


def save_budget(rows) -> int:
    """Writes a year's budget. Idempotent and never revised: an existing (year, month, account, department) row is left as it is."""
    conn = get_connection()
    count = 0
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                """INSERT INTO budgets (year, month, account_number, department_id, amount) VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (year, month, account_number, department_id) DO NOTHING""",
                (row.year, row.month, row.account_number, row.department_id, row.amount),
            )
            count += cur.rowcount
    conn.commit()
    return count


def get_credit_total(account_number: int, start: date, end: date) -> float:
    """Credit turnover (positive) of one account in [start, end]. Used for the quarterly pension payment: what was ACCRUED in
    the quarter, which does not change when the payment itself is booked (so re-running a day cannot change the amount)."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT COALESCE(SUM(-p.amount), 0) FROM postings p JOIN vouchers v ON v.id = p.voucher_id
               WHERE p.account_number = %s AND p.amount < 0 AND v.date BETWEEN %s AND %s""",
            (account_number, start, end),
        )
        total = cur.fetchone()[0]
    conn.commit()
    return round(float(total), 2)


def get_account_balance(account_number: int, up_to: date) -> float:
    """Debit-positive balance of one account at the end of `up_to`."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT COALESCE(SUM(p.amount), 0) FROM postings p JOIN vouchers v ON v.id = p.voucher_id
               WHERE p.account_number = %s AND v.date <= %s""",
            (account_number, up_to),
        )
        total = cur.fetchone()[0]
    conn.commit()
    return round(float(total), 2)


def get_results_before_tax_by_year(up_to: date) -> dict[int, float]:
    """Result before income tax per calendar year (accounts 3000-8299, so the tax cost 83xx itself is left out): profit
    positive, loss negative. The input of generators/income_tax.py (tax for a year and the loss carried forward)."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT EXTRACT(YEAR FROM v.date)::int, COALESCE(SUM(-p.amount), 0)
               FROM postings p JOIN vouchers v ON v.id = p.voucher_id
               WHERE p.account_number BETWEEN 3000 AND 8299 AND v.date <= %s GROUP BY 1 ORDER BY 1""",
            (up_to,),
        )
        rows = {int(year): round(float(result), 2) for year, result in cur.fetchall()}
    conn.commit()
    return rows


def save_vat_settlement(voucher: Voucher, settlement: VatSettlement) -> None:
    """Saves the settlement voucher together with its VatSettlement in one transaction. Idempotent: the voucher is
    unique on (date, description), the settlement on voucher_id (and on (period_year, term))."""
    conn = get_connection()
    with conn.cursor() as cur:
        voucher_id = _save_voucher(cur, voucher)
        cur.execute(
            """INSERT INTO vat_settlements
                   (voucher_id, period_year, term, period_start, period_end, payment_date,
                    output_vat, input_vat, balance, status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (voucher_id, settlement.period_year, settlement.term, settlement.period_start, settlement.period_end,
             settlement.payment_date, settlement.output_vat, settlement.input_vat, settlement.balance,
             settlement.status.value),
        )
    conn.commit()


def get_unpaid_vat_settlements(as_of: date, lookback_days: int = 14) -> list[VatSettlement]:
    """UNPAID settlements whose payment date falls in [as_of - lookback_days, as_of] - the same contract as
    get_unpaid_cogs_payables(): the payment flips the status, so a settlement never shows up twice."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT id, period_year, term, period_start, period_end, payment_date, output_vat, input_vat, balance
               FROM vat_settlements
               WHERE status = 'UNPAID' AND payment_date BETWEEN %s AND %s ORDER BY id""",
            (as_of - timedelta(days=lookback_days), as_of),
        )
        rows = cur.fetchall()
    conn.commit()
    return [
        VatSettlement(
            id=sid, period_year=year, term=term, period_start=start, period_end=end, payment_date=pay,
            output_vat=float(out), input_vat=float(inp), balance=float(balance), status=VatSettlementStatus.UNPAID,
        )
        for sid, year, term, start, end, pay, out, inp, balance in rows
    ]


DAILY_PIPELINE_WATERMARK = "daily_pipeline"


def get_watermark(key: str = DAILY_PIPELINE_WATERMARK) -> Optional[date]:
    """The last calendar day the daily pipeline has fully processed (every
    event of that day committed), or None if it never ran. run_daily's
    catch-up processes (watermark, today]."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT value_date FROM generation_state WHERE key = %s", (key,))
        row = cur.fetchone()
    conn.commit()
    return row[0] if row else None


def set_watermark(value: date, key: str = DAILY_PIPELINE_WATERMARK) -> None:
    """Advances the watermark. GREATEST makes it monotonic: a slow or retried
    run that finishes late can never move it backwards."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO generation_state (key, value_date, updated_at)
               VALUES (%s, %s, now())
               ON CONFLICT (key) DO UPDATE
                   SET value_date = GREATEST(generation_state.value_date, EXCLUDED.value_date),
                       updated_at = now()""",
            (key, value),
        )
    conn.commit()


def latest_hour_entry_date(on_or_before: date) -> Optional[date]:
    """Fallback starting point for a database that predates generation_state:
    hours are written every working day, so their latest date is the best
    available evidence of how far the daily pipeline got."""
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT max(date) FROM hour_entries WHERE date <= %s", (on_or_before,))
        row = cur.fetchone()
    conn.commit()
    return row[0] if row else None


def save_salary(transaction: SalaryTransaction, vouchers: list[Voucher]) -> int:
    """Saves a SalaryTransaction (+payslips+specifications) and its matching
    Vouchers (payroll, AGA, possibly feriepenger) — the pair returned by
    generate_monthly_salary(). Returns the real (from the database)
    `salary_transactions.id` — Step 2: needed by the caller (run_daily.py)
    to build `generate_payroll_bank_transaction()`, whose
    `salary_transaction_id` FK requires a real ID, not `None` from a
    freshly generated object. Calls `_save_salary_transaction()` directly
    instead of going through `save_all()` precisely to get that returned ID
    (save_all() has a uniform `persist_fn(obj) -> None` signature used as a
    callback in backfill.py, it can't return different types depending on
    the class of `data`)."""
    conn = get_connection()
    with conn.cursor() as cur:
        transaction_id = _save_salary_transaction(cur, transaction)
    conn.commit()
    for voucher in vouchers:
        save_all(voucher)
    return transaction_id


# A payment due on Sat/Sun is booked on the following Monday (seed.workdays.next_working_day),
# so the look-back window must reach 2 days further back than the raw due date; 3 for margin.
PAYMENT_WEEKEND_SHIFT_MARGIN_DAYS = 3
ORDER_PAYMENT_LOOKBACK_DAYS = (
    MAX_PAYMENT_TERMS_DAYS + OVERDUE_PAYMENT_DELAY_DAYS + PAYMENT_WEEKEND_SHIFT_MARGIN_DAYS
)  # OVERDUE pays +90 days later; a late payer in two instalments needs at most 45 + 45 + 21 + weekends (payment_schedule)


def get_orders_for_payment_window(as_of: date, lookback_days: int = ORDER_PAYMENT_LOOKBACK_DAYS) -> list[Order]:
    """Reconstructs Order (+orderLines) from the database, issued in the
    window [as_of-lookback_days, as_of]. The window covers the longest
    payment_terms in roster.CUSTOMERS (45 days) + the OVERDUE payment delay
    (90 days) — otherwise delayed invoices would never be matched to their
    (later) payment date. generate_daily_bank_transactions() only matches
    orders whose computed payment date == as_of anyway (and skips
    WRITTEN_OFF), so reprocessing the same window the next day is harmless
    (ON CONFLICT DO NOTHING in save_bank_transactions)."""
    conn = get_connection()
    start = as_of - timedelta(days=lookback_days)
    with conn.cursor() as cur:
        cur.execute(
            """SELECT id, customer_id, order_date, delivery_date, invoice_date,
                      invoices_due_in, department_id, comment, status
               FROM orders WHERE invoice_date BETWEEN %s AND %s ORDER BY id""",
            (start, as_of),
        )
        order_rows = cur.fetchall()

    return _orders_with_lines(order_rows)


def _orders_with_lines(order_rows: list) -> list[Order]:
    """Reconstructs Order (+orderLines) from `orders` rows (id, customer_id, order_date, delivery_date, invoice_date,
    invoices_due_in, department_id, comment, status). Shared by the payment window and the write-off lookup, so both
    see exactly the amounts the sales voucher booked."""
    conn = get_connection()
    with conn.cursor() as cur:
        order_ids = [row[0] for row in order_rows]
        lines_by_order: dict[int, list] = {}
        if order_ids:
            cur.execute(
                """SELECT order_id, product_id, count, unit_price_excluding_vat_currency,
                          vat_type_id, discount, amount_currency
                   FROM order_lines WHERE order_id = ANY(%s)""",
                (order_ids,),
            )
            for row in cur.fetchall():
                lines_by_order.setdefault(row[0], []).append(row)

    orders: list[Order] = []
    for oid, customer_id, order_date, delivery_date, invoice_date, invoices_due_in, department_id, comment, status in order_rows:
        order_lines = [
            OrderLine(
                product=TripletexRef(id=l_product_id) if l_product_id is not None else None,
                count=float(l_count) if l_count is not None else 1.0,
                unitPriceExcludingVatCurrency=float(l_price) if l_price is not None else 0.0,
                vatType=TripletexRef(id=l_vat_type_id) if l_vat_type_id is not None else None,
                discount=float(l_discount) if l_discount is not None else 0.0,
            )
            for (_, l_product_id, l_count, l_price, l_vat_type_id, l_discount, _gross) in lines_by_order.get(oid, [])
        ]
        # Exact stored gross: summed as Decimal straight from the database,
        # never recomputed from price x count in Python (see generators/money.py).
        stored_lines = lines_by_order.get(oid, [])
        stored_gross = (
            float(sum((Decimal(str(row[6])) for row in stored_lines), Decimal("0")))
            if stored_lines and all(row[6] is not None for row in stored_lines) else None
        )
        orders.append(Order(
            id=oid,
            customer=TripletexRef(id=customer_id),
            orderDate=order_date,
            deliveryDate=delivery_date,
            invoiceDate=invoice_date,
            invoicesDueIn=invoices_due_in or 30,
            department=TripletexRef(id=department_id) if department_id is not None else None,
            comment=comment,
            status=OrderStatus(status) if status else OrderStatus.PAID,
            orderLines=order_lines,
            storedGrossAmountCurrency=stored_gross,
        ))
    return orders




def save_write_off(voucher: Voucher, order_id: int) -> None:
    """Saves the write-off voucher of an order (phase 4) and links it to the order (phase 5): that link is what turns the
    invoice status in the exports into WRITTEN_OFF. One transaction; re-running the day changes nothing."""
    conn = get_connection()
    with conn.cursor() as cur:
        voucher_id = _save_voucher(cur, voucher)
        cur.execute("UPDATE orders SET write_off_voucher_id = %s WHERE id = %s", (voucher_id, order_id))
    conn.commit()


def get_estate_claim_orders(on_date: date) -> list[Order]:
    """Written-off orders whose bankruptcy estate pays its dividend on `on_date` (round 4, step 4a). The SQL window is generous
    (the dividend comes 180-365 days after a write-off 120 days past the due date, +/- weekend shifts); the exact day is decided in
    Python by write_off.estate_dividend_date(), the one definition. A re-run changes nothing: the payment is unique on (date, order)."""
    from norfingen.generators.write_off import estate_dividend_date

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT id, customer_id, order_date, delivery_date, invoice_date,
                      invoices_due_in, department_id, comment, status
               FROM orders
               WHERE status = 'WRITTEN_OFF' AND write_off_voucher_id IS NOT NULL
                 AND invoice_date BETWEEN %s AND %s
               ORDER BY id""",
            (on_date - timedelta(days=MAX_PAYMENT_TERMS_DAYS + 120 + 365 + 10), on_date - timedelta(days=120 + 180)),
        )
        rows = cur.fetchall()
    conn.commit()
    return [o for o in _orders_with_lines(rows) if estate_dividend_date(o) == on_date]


def save_credit_note(voucher: Voucher, note, order_id: int) -> None:
    """Saves a credit note (round 4, step 4a): its CREDIT_NOTE voucher and the credit_notes row linking it to the invoice.
    One transaction; at most one credit note per order (UNIQUE order_id), so re-running the day changes nothing."""
    conn = get_connection()
    with conn.cursor() as cur:
        voucher_id = _save_voucher(cur, voucher)
        cur.execute(
            """INSERT INTO credit_notes
                   (order_id, customer_id, credit_date, net_amount, vat_amount, gross_amount, is_full, reason, voucher_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (order_id) DO NOTHING""",
            (order_id, note.customer_id, note.credit_date, note.net_amount, note.vat_amount, note.gross_amount,
             note.is_full, note.reason, voucher_id),
        )
    conn.commit()


def get_orders_to_write_off(on_date: date) -> list[Order]:
    """WRITTEN_OFF orders whose write-off date (due date + WRITE_OFF_AFTER_DAYS, moved to a working day) is `on_date`.

    The SQL window is a margin around the unshifted date (a holiday block moves it by a few days); the exact day is
    decided in Python by write_off_date(), the one definition. Re-running a day is harmless: the voucher is unique on
    (date, description)."""
    from norfingen.generators.write_off import WRITE_OFF_AFTER_DAYS, write_off_date

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT id, customer_id, order_date, delivery_date, invoice_date,
                      invoices_due_in, department_id, comment, status
               FROM orders
               WHERE status = 'WRITTEN_OFF'
                 AND invoice_date + invoices_due_in + %s BETWEEN %s AND %s
               ORDER BY id""",
            (WRITE_OFF_AFTER_DAYS, on_date - timedelta(days=10), on_date),
        )
        rows = cur.fetchall()
    conn.commit()
    return [o for o in _orders_with_lines(rows) if write_off_date(o.invoiceDate, o.invoicesDueIn) == on_date]


def get_unpaid_supplier_invoices(
    as_of: date, lookback_days: int = MAX_PAYMENT_TERMS_DAYS + PAYMENT_WEEKEND_SHIFT_MARGIN_DAYS,
) -> list[SupplierInvoice]:
    """Reconstructs SupplierInvoice rows with status UNPAID whose
    payment_due_date falls in the window [as_of-lookback_days, as_of]. The
    status switches to PAID in save_bank_transactions() once the payment is
    booked — an invoice, once processed, won't show up here again."""
    conn = get_connection()
    start = as_of - timedelta(days=lookback_days)
    with conn.cursor() as cur:
        cur.execute(
            """SELECT id, invoice_number, supplier_id, invoice_date, received_date,
                      payment_due_date, amount_currency, account_number, comment
               FROM supplier_invoices
               WHERE status = 'UNPAID' AND payment_due_date BETWEEN %s AND %s ORDER BY id""",
            (start, as_of),
        )
        rows = cur.fetchall()

    invoices: list[SupplierInvoice] = []
    for iid, invoice_number, supplier_id, invoice_date, received_date, payment_due_date, amount_currency, account_number, comment in rows:
        invoices.append(SupplierInvoice(
            id=iid,
            invoiceNumber=invoice_number,
            supplier=TripletexRef(id=supplier_id),
            invoiceDate=invoice_date,
            receivedDate=received_date,
            paymentDueDate=payment_due_date,
            amountCurrency=float(amount_currency),
            account=TripletexRef(id=account_number) if account_number is not None else None,
            comment=comment,
        ))
    return invoices
