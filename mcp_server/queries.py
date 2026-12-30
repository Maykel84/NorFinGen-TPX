"""Query layer: one async function per MCP tool.

Rules this module follows (checked by tests/test_mcp_server.py):
- SQL text consists of string literals only; user input reaches Postgres exclusively as bind parameters ($1, $2, ...).
  Values that pick a column or an expression (group_by, granularity) come from the fixed dictionaries below, never from the input.
- Only the tables and views in ALLOWED_OBJECTS are referenced (the same allowlist as the `mcp_reader` GRANT block in schema.sql).
- Personal-looking columns (national_identity_number, bank_account_number, date_of_birth, e-mail, phone, street address) are never selected.
- Every result is capped (MAX_ROWS) and says when it was truncated.
"""

from typing import Any

from mcp_server import db
from mcp_server import validation as v

ALLOWED_TABLES = frozenset({
    "accounts", "bank_transactions", "budgets", "cogs_payables", "credit_notes", "customers", "departments", "employees", "employments",
    "hour_entries", "order_lines", "orders", "payslips", "postings", "products", "projects", "ref_currencies", "salary_specifications",
    "salary_transactions", "services", "supplier_invoices", "suppliers", "vat_settlements", "vat_types", "vouchers",
})
ALLOWED_VIEWS = frozenset({
    "v_sales_flat", "v_pl_monthly", "v_invoice_status", "v_balance_monthly", "v_headcount_monthly", "v_budget_vs_actual",
})
ALLOWED_OBJECTS = ALLOWED_TABLES | ALLOWED_VIEWS

# Columns that must never leave the server, even though mcp_reader can technically read them.
HIDDEN_COLUMNS = frozenset({
    "national_identity_number", "bank_account_number", "date_of_birth", "email", "phone_number", "address_line1", "postal_code",
    "allow_information_registration",
})

PERIOD_SQL = {
    "month": "{col}",
    "quarter": "substr({col}, 1, 4) || '-Q' || (((substr({col}, 6, 2)::int) - 1) / 3 + 1)::text",
    "year": "substr({col}, 1, 4)",
}
GRANULARITIES = tuple(PERIOD_SQL)


def _period(granularity: str | None, col: str = "month") -> str:
    return PERIOD_SQL[v.choice(granularity, GRANULARITIES, "granularity", "month")].format(col=col)


def _wrap(rows: list[Any], limit: int, **extra: Any) -> dict[str, Any]:
    truncated = len(rows) > limit
    data = v.rows_to_dicts(rows[:limit])
    result: dict[str, Any] = {"row_count": len(data), "truncated": truncated, "rows": data}
    if truncated:
        result["note"] = f"Result capped at {limit} rows; narrow the filters to see the rest."
    result.update(extra)
    return result


async def _default_month_window(view: str, start: str | None, end: str | None, months: int = 12) -> tuple[str | None, str | None, bool]:
    """With no range given, return the latest `months` months of `view` (a fixed view name from the code, not user input)."""
    if start or end:
        return start, end, False
    latest = await db.fetchval(f"SELECT max(month) FROM {view}")
    if not latest:
        return None, None, False
    year, mon = int(latest[:4]), int(latest[5:])
    index = year * 12 + (mon - 1) - (months - 1)
    return f"{index // 12:04d}-{index % 12 + 1:02d}", latest, True


# ───────────────────────────────────────────────────────────────── overview and schema

async def about_dataset() -> dict[str, Any]:
    row = await db.fetchrow(
        """
        SELECT
          (SELECT min(month) FROM v_pl_monthly) AS first_month,
          (SELECT max(month) FROM v_pl_monthly) AS last_month,
          (SELECT count(*) FROM customers) AS customers,
          (SELECT count(*) FROM suppliers) AS suppliers,
          (SELECT count(*) FROM employees) AS employees,
          (SELECT count(*) FROM projects) AS projects,
          (SELECT count(*) FROM orders) AS orders,
          (SELECT count(*) FROM vouchers) AS vouchers,
          (SELECT count(*) FROM postings) AS postings,
          (SELECT count(*) FROM hour_entries) AS hour_entries,
          (SELECT max(date) FROM postings) AS latest_posting_date
        """
    )
    return {
        "company": ("Fictitious Norwegian IT consultancy (synthetic data). The company, its employees and its customers are fictitious; some supplier names are "
                    "those of real companies, but every amount and transaction is invented. Chart of accounts, VAT and payroll follow Norwegian practice."),
        "activity_types": ("BILLABLE = hours billed by the hour (S04 projects); CONTRACT = work inside a subscription (productive, not billed by the hour); "
                           "INTERNAL = non-productive time; utilisation = (BILLABLE + CONTRACT) / (BILLABLE + CONTRACT + INTERNAL). Absence rows have 0 hours."),
        "currency": "NOK (all amounts)",
        "coverage": v.rows_to_dicts([row])[0],
        "refresh": "The database grows every day; the latest month is partial (see is_partial / includes_partial_month).",
        "sign_convention": "In v_pl_monthly costs are positive numbers: operating_result = revenue - labor_cost - operating_cost - cogs.",
        "how_to_use": [
            "Start with income_statement, balance_sheet or budget_vs_actual for the big picture.",
            "Use sales_summary, invoice_status, hours_summary and payroll_summary to drill into drivers.",
            "Use list_* tools to find ids (customers, projects, employees, departments), then filter other tools by them.",
            "Use account_balances and general_ledger for bookkeeping detail; describe_schema lists every table and column.",
        ],
        "limits": f"Each result is capped at {v.MAX_ROWS} rows. The server is read-only and cannot run arbitrary SQL.",
    }


async def describe_schema(object_name: str | None = None) -> dict[str, Any]:
    if object_name is not None:
        object_name = object_name.strip()
        if object_name not in ALLOWED_OBJECTS:
            raise v.InputError(f"Unknown object {object_name!r}. Available: {', '.join(sorted(ALLOWED_OBJECTS))}.")
    records = await db.fetch(
        """
        SELECT table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = ANY($1::text[])
        ORDER BY table_name, ordinal_position
        """,
        [object_name] if object_name else sorted(ALLOWED_OBJECTS),
    )
    objects: dict[str, list[str]] = {}
    for rec in records:
        if rec["column_name"] in HIDDEN_COLUMNS:
            continue
        objects.setdefault(rec["table_name"], []).append(f"{rec['column_name']} ({rec['data_type']})")
    return {
        "views": {k: val for k, val in objects.items() if k in ALLOWED_VIEWS},
        "tables": {k: val for k, val in objects.items() if k in ALLOWED_TABLES},
        "note": "Columns holding personal-looking data are hidden. Use the tools, not raw SQL: the server does not accept SQL.",
    }


# ───────────────────────────────────────────────────────────────── financial statements

async def income_statement(from_month: str | None, to_month: str | None, granularity: str | None) -> dict[str, Any]:
    start, end = v.month(from_month, "from_month"), v.month(to_month, "to_month")
    v.month_span(start, end)
    start, end, defaulted = await _default_month_window("v_pl_monthly", start, end)
    period = _period(granularity)
    rows = await db.fetch(
        f"""
        SELECT {period} AS period,
               SUM(revenue) AS revenue, SUM(credit_notes) AS credit_notes, SUM(cogs) AS cogs, SUM(labor_cost) AS labor_cost,
               SUM(operating_cost) AS operating_cost, SUM(operating_result) AS operating_result, SUM(depreciation) AS depreciation,
               SUM(ebitda) AS ebitda, SUM(financial_result) AS financial_result, SUM(tax) AS tax, SUM(net_result) AS net_result,
               bool_or(is_partial) AS includes_partial_month
        FROM v_pl_monthly
        WHERE ($1::text IS NULL OR month >= $1) AND ($2::text IS NULL OR month <= $2)
        GROUP BY 1 ORDER BY 1 LIMIT $3
        """,
        start, end, v.MAX_ROWS + 1,
    )
    return _wrap(rows, v.MAX_ROWS, from_month=start, to_month=end, defaulted_to_last_12_months=defaulted)


async def balance_sheet(from_month: str | None, to_month: str | None) -> dict[str, Any]:
    start, end = v.month(from_month, "from_month"), v.month(to_month, "to_month")
    v.month_span(start, end)
    start, end, defaulted = await _default_month_window("v_balance_monthly", start, end)
    rows = await db.fetch(
        """
        SELECT * FROM v_balance_monthly
        WHERE ($1::text IS NULL OR month >= $1) AND ($2::text IS NULL OR month <= $2)
        ORDER BY month LIMIT $3
        """,
        start, end, v.MAX_ROWS + 1,
    )
    return _wrap(rows, v.MAX_ROWS, from_month=start, to_month=end, defaulted_to_last_12_months=defaulted,
                 note_balance="Month-end balances. balance_check should be 0 (assets = liabilities + equity).")


async def budget_vs_actual(from_month: str | None, to_month: str | None, group_by: str | None,
                           department_id: int | None, account_number: int | None, limit: int | None) -> dict[str, Any]:
    start, end = v.month(from_month, "from_month"), v.month(to_month, "to_month")
    v.month_span(start, end)
    start, end, defaulted = await _default_month_window("v_budget_vs_actual", start, end)
    key = v.choice(group_by, ("month", "quarter", "year", "department", "account"), "group_by", "month")
    group_sql = {
        "month": ("month", "month"),
        "quarter": (PERIOD_SQL["quarter"].format(col="month"), "period"),
        "year": (PERIOD_SQL["year"].format(col="month"), "period"),
        "department": ("department_name", "department"),
        "account": ("account_number::text || ' ' || account_name", "account"),
    }[key]
    n = v.limit(limit)
    rows = await db.fetch(
        f"""
        SELECT {group_sql[0]} AS {group_sql[1]}, SUM(budget_amount) AS budget_amount, SUM(actual_amount) AS actual_amount,
               SUM(actual_amount) - SUM(budget_amount) AS variance_amount,
               CASE WHEN SUM(budget_amount) = 0 THEN NULL ELSE ROUND((SUM(actual_amount) - SUM(budget_amount)) / ABS(SUM(budget_amount)) * 100, 2) END AS variance_pct
        FROM v_budget_vs_actual
        WHERE ($1::text IS NULL OR month >= $1) AND ($2::text IS NULL OR month <= $2)
          AND ($3::int IS NULL OR department_id = $3) AND ($4::int IS NULL OR account_number = $4)
        GROUP BY 1 ORDER BY 1 LIMIT $5
        """,
        start, end, v.integer(department_id, "department_id"), v.integer(account_number, "account_number"), n + 1,
    )
    return _wrap(rows, n, from_month=start, to_month=end, defaulted_to_last_12_months=defaulted,
                 note_sign="Ledger sign: income is negative (credit), costs are positive (debit). Grouped totals net income against costs, so a negative total is a profit. Compare actual_amount with budget_amount on the same row.")


async def account_balances(from_date: str | None, to_date: str | None, account_from: int | None, account_to: int | None,
                           department_id: int | None, limit: int | None) -> dict[str, Any]:
    start, end = v.date(from_date, "from_date"), v.date(to_date, "to_date")
    v.date_span(start, end)
    n = v.limit(limit)
    rows = await db.fetch(
        """
        SELECT p.account_number, a.name AS account_name, a.type AS account_type, COUNT(*) AS postings,
               SUM(CASE WHEN p.amount > 0 THEN p.amount ELSE 0 END) AS debit, SUM(CASE WHEN p.amount < 0 THEN -p.amount ELSE 0 END) AS credit,
               SUM(p.amount) AS net_amount
        FROM postings p JOIN accounts a ON a.number = p.account_number
        WHERE ($1::date IS NULL OR p.date >= $1) AND ($2::date IS NULL OR p.date <= $2)
          AND ($3::int IS NULL OR p.account_number >= $3) AND ($4::int IS NULL OR p.account_number <= $4)
          AND ($5::int IS NULL OR p.department_id = $5)
        GROUP BY p.account_number, a.name, a.type ORDER BY p.account_number LIMIT $6
        """,
        start, end, v.integer(account_from, "account_from"), v.integer(account_to, "account_to"), v.integer(department_id, "department_id"), n + 1,
    )
    return _wrap(rows, n, note_sign="net_amount > 0 is a net debit, < 0 a net credit (double-entry ledger, NOK).")


async def general_ledger(from_date: str | None, to_date: str | None, account_number: int | None, department_id: int | None,
                         project_id: int | None, customer_id: int | None, limit: int | None) -> dict[str, Any]:
    start, end = v.date(from_date, "from_date"), v.date(to_date, "to_date")
    v.date_span(start, end)
    n = v.limit(limit)
    rows = await db.fetch(
        """
        SELECT p.date, p.voucher_id, vo.voucher_type, p.account_number, a.name AS account_name, p.description, p.amount, p.vat_amount,
               p.department_id, p.project_id, p.customer_id, p.supplier_id
        FROM postings p JOIN vouchers vo ON vo.id = p.voucher_id JOIN accounts a ON a.number = p.account_number
        WHERE ($1::date IS NULL OR p.date >= $1) AND ($2::date IS NULL OR p.date <= $2)
          AND ($3::int IS NULL OR p.account_number = $3) AND ($4::int IS NULL OR p.department_id = $4)
          AND ($5::int IS NULL OR p.project_id = $5) AND ($6::int IS NULL OR p.customer_id = $6)
        ORDER BY p.date DESC, p.id DESC LIMIT $7
        """,
        start, end, v.integer(account_number, "account_number"), v.integer(department_id, "department_id"),
        v.integer(project_id, "project_id"), v.integer(customer_id, "customer_id"), n + 1,
    )
    return _wrap(rows, n, note="Newest first. amount > 0 is a debit, < 0 a credit.")


# ───────────────────────────────────────────────────────────────── sales, invoices, receivables

_SALES_GROUPS = {
    "customer": "customer_name", "segment": "segment", "city": "city", "industry": "nace_name",
    "month": "to_char(invoice_date, 'YYYY-MM')", "quarter": "to_char(invoice_date, 'YYYY') || '-Q' || to_char(invoice_date, 'Q')",
    "year": "to_char(invoice_date, 'YYYY')",
}


async def sales_summary(from_date: str | None, to_date: str | None, group_by: str | None, segment: str | None,
                        customer_id: int | None, limit: int | None) -> dict[str, Any]:
    start, end = v.date(from_date, "from_date"), v.date(to_date, "to_date")
    v.date_span(start, end)
    key = v.choice(group_by, tuple(_SALES_GROUPS), "group_by", "month")
    seg = v.choice(segment, ("Enterprise", "Mid-market", "SMB"), "segment")
    n = v.limit(limit)
    time_series = key in ("month", "quarter", "year")
    order = "1" if time_series else "net_sales DESC"
    rows = await db.fetch(
        f"""
        SELECT {_SALES_GROUPS[key]} AS {key}, COUNT(DISTINCT order_id) AS invoices, COUNT(DISTINCT customer_id) AS customers,
               SUM(amount_excluding_vat_currency) AS net_sales, SUM(amount_including_vat_currency) AS gross_sales
        FROM v_sales_flat
        WHERE invoice_date IS NOT NULL AND ($1::date IS NULL OR invoice_date >= $1) AND ($2::date IS NULL OR invoice_date <= $2)
          AND ($3::text IS NULL OR segment = $3) AND ($4::int IS NULL OR customer_id = $4)
        GROUP BY 1 ORDER BY {order} LIMIT $5
        """,
        start, end, seg, v.integer(customer_id, "customer_id"), n + 1,
    )
    return _wrap(rows, n, note="Amounts in NOK, by invoice date; excluding credit notes (see income_statement.credit_notes).")


async def invoice_status(status: str | None, customer_id: int | None, overdue_only: bool | None, limit: int | None) -> dict[str, Any]:
    st = v.choice(status, ("OPEN", "OVERDUE", "PAID", "CREDITED", "WRITTEN_OFF"), "status")
    n = v.limit(limit)
    summary = await db.fetch(
        """
        SELECT s.invoice_status AS status, COUNT(*) AS invoices, SUM(s.gross_amount) AS gross_amount, SUM(s.open_amount) AS open_amount,
               SUM(s.written_off_amount) AS written_off_amount
        FROM v_invoice_status s JOIN orders o ON o.id = s.order_id
        WHERE ($1::int IS NULL OR o.customer_id = $1) GROUP BY 1 ORDER BY 1
        """,
        v.integer(customer_id, "customer_id"),
    )
    rows = await db.fetch(
        """
        SELECT s.order_id, c.name AS customer, o.customer_id, o.invoice_date, s.payment_due_date, s.invoice_status AS status, s.is_overdue,
               s.gross_amount, s.paid_amount, s.credited_amount, s.written_off_amount, s.open_amount, s.paid_date, s.paid_late
        FROM v_invoice_status s JOIN orders o ON o.id = s.order_id JOIN customers c ON c.id = o.customer_id
        WHERE ($1::text IS NULL OR s.invoice_status = $1) AND ($2::int IS NULL OR o.customer_id = $2) AND (NOT $3::boolean OR s.is_overdue)
        ORDER BY s.open_amount DESC, o.invoice_date DESC LIMIT $4
        """,
        st, v.integer(customer_id, "customer_id"), bool(overdue_only), n + 1,
    )
    return _wrap(rows, n, summary_by_status=v.rows_to_dicts(summary))


# ───────────────────────────────────────────────────────────────── people, time, payroll

async def headcount(from_month: str | None, to_month: str | None) -> dict[str, Any]:
    start, end = v.month(from_month, "from_month"), v.month(to_month, "to_month")
    v.month_span(start, end)
    start, end, defaulted = await _default_month_window("v_headcount_monthly", start, end)
    rows = await db.fetch(
        """
        SELECT month, active_employees FROM v_headcount_monthly
        WHERE ($1::text IS NULL OR month >= $1) AND ($2::text IS NULL OR month <= $2) ORDER BY month LIMIT $3
        """,
        start, end, v.MAX_ROWS + 1,
    )
    return _wrap(rows, v.MAX_ROWS, from_month=start, to_month=end, defaulted_to_last_12_months=defaulted)


_HOURS_GROUPS = {
    "project": "COALESCE(pr.number || ' ' || pr.name, '(no project)')",
    "employee": "e.first_name || ' ' || e.last_name",
    "activity": "h.activity_type",
    "department": "COALESCE(d.name, '(none)')",
    "month": "to_char(h.date, 'YYYY-MM')",
}


async def hours_summary(from_date: str | None, to_date: str | None, group_by: str | None, project_id: int | None,
                        employee_id: int | None, activity_type: str | None, limit: int | None) -> dict[str, Any]:
    start, end = v.date(from_date, "from_date"), v.date(to_date, "to_date")
    v.date_span(start, end)
    key = v.choice(group_by, tuple(_HOURS_GROUPS), "group_by", "month")
    activity = v.choice(activity_type, ("BILLABLE", "CONTRACT", "INTERNAL", "VACATION", "SICK", "CHILD_CARE_LEAVE", "FLEX_LEAVE", "PARENTAL_LEAVE", "WELFARE_LEAVE"), "activity_type")
    n = v.limit(limit)
    order = "1" if key == "month" else "hours DESC"
    rows = await db.fetch(
        f"""
        SELECT {_HOURS_GROUPS[key]} AS {key}, SUM(h.hours) AS hours, COALESCE(SUM(h.hours) FILTER (WHERE h.activity_type = 'BILLABLE'), 0) AS billable_hours,
               COALESCE(SUM(h.hours) FILTER (WHERE h.activity_type = 'CONTRACT'), 0) AS contract_hours,
               COUNT(DISTINCT h.employee_id) AS employees
        FROM hour_entries h JOIN employees e ON e.id = h.employee_id LEFT JOIN projects pr ON pr.id = h.project_id
             LEFT JOIN departments d ON d.id = e.department_id
        WHERE ($1::date IS NULL OR h.date >= $1) AND ($2::date IS NULL OR h.date <= $2) AND ($3::int IS NULL OR h.project_id = $3)
          AND ($4::int IS NULL OR h.employee_id = $4) AND ($5::text IS NULL OR h.activity_type = $5)
        GROUP BY 1 ORDER BY {order} LIMIT $6
        """,
        start, end, v.integer(project_id, "project_id"), v.integer(employee_id, "employee_id"), activity, n + 1,
    )
    return _wrap(rows, n)


async def payroll_summary(from_month: str | None, to_month: str | None, granularity: str | None) -> dict[str, Any]:
    start, end = v.month(from_month, "from_month"), v.month(to_month, "to_month")
    v.month_span(start, end)
    if not (start or end):
        latest = await db.fetchval("SELECT to_char(max(date), 'YYYY-MM') FROM salary_transactions")
        if latest:
            index = int(latest[:4]) * 12 + int(latest[5:]) - 1 - 11
            start, end = f"{index // 12:04d}-{index % 12 + 1:02d}", latest
    period = _period(granularity, "ym")
    rows = await db.fetch(
        f"""
        SELECT {period} AS period, COUNT(DISTINCT employee_id) AS employees_paid, SUM(amount) AS payslip_amount_total
        FROM (SELECT to_char(date, 'YYYY-MM') AS ym, employee_id, amount FROM payslips) s
        WHERE ($1::text IS NULL OR ym >= $1) AND ($2::text IS NULL OR ym <= $2)
        GROUP BY 1 ORDER BY 1 LIMIT $3
        """,
        start, end, v.MAX_ROWS + 1,
    )
    return _wrap(rows, v.MAX_ROWS, from_month=start, to_month=end,
                 note="Aggregated per period; individual salaries are not exposed. For employer costs see income_statement.labor_cost.")


# ───────────────────────────────────────────────────────────────── master data

async def list_customers(search: str | None, segment: str | None, active_only: bool | None, limit: int | None) -> dict[str, Any]:
    text = v.search_text(search)
    seg = v.choice(segment, ("Enterprise", "Mid-market", "SMB"), "segment")
    n = v.limit(limit)
    rows = await db.fetch(
        """
        SELECT id, customer_number, name, organization_number, segment, city, nace_code, nace_name, onboarding_date, churn_date, churn_reason, users_count,
               (churn_date IS NULL AND NOT is_inactive) AS is_active
        FROM customers
        WHERE ($1::text IS NULL OR name ILIKE '%' || $1 || '%' OR customer_number = $1 OR nace_name ILIKE '%' || $1 || '%')
          AND ($2::text IS NULL OR segment = $2) AND (NOT $3::boolean OR (churn_date IS NULL AND NOT is_inactive))
        ORDER BY name LIMIT $4
        """,
        text, seg, bool(active_only), n + 1,
    )
    return _wrap(rows, n)


async def list_suppliers(search: str | None, limit: int | None) -> dict[str, Any]:
    text = v.search_text(search)
    n = v.limit(limit)
    rows = await db.fetch(
        """
        SELECT id, supplier_number, name, organization_number, city, is_wholesaler, is_inactive FROM suppliers
        WHERE ($1::text IS NULL OR name ILIKE '%' || $1 || '%') ORDER BY name LIMIT $2
        """,
        text, n + 1,
    )
    return _wrap(rows, n)


async def list_projects(search: str | None, customer_id: int | None, limit: int | None) -> dict[str, Any]:
    text = v.search_text(search)
    n = v.limit(limit)
    rows = await db.fetch(
        """
        SELECT pr.id, pr.number, pr.name, pr.project_type, pr.status, pr.customer_id, c.name AS customer, pr.start_date, pr.end_date,
               COALESCE(SUM(h.hours), 0) AS total_hours, COALESCE(SUM(h.hours) FILTER (WHERE h.activity_type = 'BILLABLE'), 0) AS billable_hours,
               COALESCE(SUM(h.hours) FILTER (WHERE h.activity_type = 'CONTRACT'), 0) AS contract_hours
        FROM projects pr JOIN customers c ON c.id = pr.customer_id LEFT JOIN hour_entries h ON h.project_id = pr.id
        WHERE ($1::text IS NULL OR pr.name ILIKE '%' || $1 || '%' OR pr.number = $1) AND ($2::int IS NULL OR pr.customer_id = $2)
        GROUP BY pr.id, c.name ORDER BY pr.start_date DESC, pr.id LIMIT $3
        """,
        text, v.integer(customer_id, "customer_id"), n + 1,
    )
    return _wrap(rows, n)


async def list_employees(department_id: int | None, active_only: bool | None, limit: int | None) -> dict[str, Any]:
    n = v.limit(limit)
    rows = await db.fetch(
        """
        SELECT e.id, e.employee_number, e.first_name, e.last_name, e.department_id, d.name AS department, em.employment_type,
               em.start_date, em.end_date, em.percentage AS employment_percentage
        FROM employees e LEFT JOIN departments d ON d.id = e.department_id LEFT JOIN employments em ON em.employee_id = e.id
        WHERE ($1::int IS NULL OR e.department_id = $1) AND (NOT $2::boolean OR em.end_date IS NULL OR em.end_date >= CURRENT_DATE)
        ORDER BY e.last_name, e.first_name LIMIT $3
        """,
        v.integer(department_id, "department_id"), bool(active_only), n + 1,
    )
    return _wrap(rows, n, note="Names are synthetic. Personal identifiers, bank accounts and birth dates are not exposed.")


async def list_departments() -> dict[str, Any]:
    rows = await db.fetch(
        """
        SELECT d.id, d.number, d.name, d.is_inactive, COUNT(e.id) AS employees FROM departments d LEFT JOIN employees e ON e.department_id = d.id
        GROUP BY d.id ORDER BY d.number
        """
    )
    return _wrap(rows, v.MAX_ROWS)


async def product_catalog() -> dict[str, Any]:
    products = await db.fetch(
        "SELECT id, number, name, description, sales_price, is_inactive, service_code FROM products ORDER BY number"
    )
    services = await db.fetch(
        "SELECT code, name, description, billing_model, availability, base_price_enterprise, base_price_mid, base_price_smb, unit, unit_price_enterprise, unit_price_mid, unit_price_smb FROM services ORDER BY code"
    )
    return {"products": v.rows_to_dicts(products), "services": v.rows_to_dicts(services)}


async def exchange_rates(currency: str | None, from_date: str | None, to_date: str | None, limit: int | None) -> dict[str, Any]:
    cur = v.choice((currency or "").upper() or None, ("EUR", "USD"), "currency")
    start, end = v.date(from_date, "from_date"), v.date(to_date, "to_date")
    v.date_span(start, end)
    n = v.limit(limit, 30)
    rows = await db.fetch(
        """
        SELECT currency, rate_date, nok_per_unit, source FROM ref_currencies
        WHERE ($1::text IS NULL OR currency = $1) AND ($2::date IS NULL OR rate_date >= $2) AND ($3::date IS NULL OR rate_date <= $3)
        ORDER BY rate_date DESC, currency LIMIT $4
        """,
        cur, start, end, n + 1,
    )
    return _wrap(rows, n, note="Newest first. nok_per_unit = NOK per 1 unit of the foreign currency.")
