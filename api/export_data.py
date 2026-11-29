"""Generowanie eksportu CSV/Excel NA ŻĄDANIE (Zadanie 3) — bez trwałego
magazynu plików, bez migawki dobowej. Każde wywołanie czyta na świeżo z
`demo_reader` (ten sam read-only pool co reszta `api/routers/*.py`) i buduje
plik w pamięci.

Świadomie NIE reużywa `export_csv.py`/`export_excel.py`/`export_queries.py`
z korzenia repo: te skrypty łączą się jako właściciel bazy (`DATABASE_URL`,
psycopg2, `%s`-style params) i piszą na dysk lokalny — żaden z tych dwóch
faktów nie pasuje do usługi `api/` (kontener Fly.io ma wyłącznie
`DEMO_READER_DATABASE_URL`/`API_KEY_MANAGER_DATABASE_URL`, nigdy dostęp
właściciela — zob. `api/db.py`). Zapytania SQL poniżej są tym samym
zestawieniem co `export_queries.QUERIES`, przepisanym na `asyncpg`
($1/$2 placeholders) i rozszerzonym o filtr zakresu dat.

CSV: `demo_reader`/`export_queries` produkuje SIEDEM różnie ukształtowanych
zestawień (P&L miesięczny, faktury sprzedaży, faktury zakupu, zobowiązania
COGS, payroll miesięczny, payroll per pracownik, postingi GL) — tak jak lokalny
`export_csv.py` od zawsze zapisuje je jako osobne pliki, a nie jeden
spłaszczony CSV (nie dają się sensownie połączyć w jedną tabelę bez utraty
struktury). `/export/csv` zwraca więc ZIP tych CSV — świadome
odstępstwo od szkicu w prompcie (który zakładał pojedynczy plik .csv),
udokumentowane w docs/SESSION_HANDOFF.md. `/export/excel` zwraca dokładnie
to samo jako jeden wieloarkuszowy .xlsx (bez tego kompromisu — Excel
naturalnie obsługuje wiele arkuszy w jednym pliku).
"""

import csv
import io
from decimal import Decimal
import zipfile
from datetime import date, datetime

import openpyxl

from api.db import data_pool

# Nazwy kolumn per zestawienie - potrzebne jako nagłówek nawet gdy zapytanie
# nie zwróci żadnego wiersza (pusty wynik asyncpg nie niesie metadanych
# kolumn tak jak psycopg2's cur.description).
_COLUMNS: dict[str, list[str]] = {
    "PL_miesiecznie": [
        "month", "revenue", "labor_cost", "operating_cost", "cogs", "operating_result", "is_partial",
        "depreciation", "ebitda", "financial_result", "tax", "net_result", "credit_notes",
    ],
    "Bilans_miesiecznie": [
        "month", "fixed_assets_net", "receivables", "cash", "other_assets", "total_assets", "long_term_debt",
        "trade_payables", "tax_payable", "vat_net", "payroll_and_pension", "other_liabilities", "total_liabilities",
        "share_capital", "retained_earnings", "result_ytd", "total_equity", "balance_check", "is_partial",
    ],
    "Faktury_sprzedazy": [
        "order_id", "customer_id", "order_date", "invoice_date", "customer_name",
        "customer_number", "city", "postal_code", "count",
        "unit_price_excluding_vat_currency", "amount_excluding_vat_currency", "amount_currency",
        "invoice_status", "is_overdue", "payment_due_date", "paid_date", "paid_late",
        "credited_amount", "paid_amount", "interest_amount", "open_amount", "is_partially_paid", "first_payment_date",
    ],
    "Noty_kredytowe": [
        "credit_note_id", "order_id", "customer_id", "customer_number", "customer_name", "invoice_date", "credit_date",
        "net_amount", "vat_amount", "gross_amount", "is_full", "reason", "voucher_number",
    ],
    "Platnosci_klientow": [
        "payment_id", "date", "order_id", "customer_id", "amount", "interest_amount", "principal_amount", "voucher_number",
    ],
    "Faktury_zakupu": [
        "invoice_number", "supplier_id", "invoice_date", "payment_due_date",
        "supplier_name", "postal_code", "amount_excluding_vat_currency",
        "vat_amount_currency", "amount_currency", "status", "currency", "foreign_amount", "exchange_rate",
    ],
    "Zobowiazania_COGS": [
        "payable_id", "accrual_date", "payment_due_date", "account_number", "supplier_id",
        "supplier_name", "description", "amount_excluding_vat_currency", "vat_amount_currency", "amount_currency",
        "status", "paid_date", "currency", "foreign_amount", "exchange_rate", "paid_amount_nok",
    ],
    "Rozliczenia_MVA": [
        "term", "period_start", "period_end", "output_vat", "input_vat", "balance",
        "payment_date", "status", "paid_date",
    ],
    "Payroll_miesiecznie": ["month", "date", "headcount", "total_net_payroll"],
    "Payroll_per_pracownik": [
        "date", "month", "employee_id", "employee_name", "department_name",
        "net_amount", "gross_amount", "tax_amount",
    ],
    "Postingi_GL": [
        "date", "voucher_number", "voucher_type", "description", "account_number", "amount",
        "vat_amount", "customer_id", "supplier_id", "department_id", "project_id",
    ],
    "Budzet_vs_wykonanie": [
        "month", "account_number", "account_name", "department_id", "department_name",
        "budget_amount", "actual_amount", "variance_amount", "variance_pct",
    ],
}


def _queries(date_from: date, date_to: date) -> dict[str, tuple[str, list]]:
    """Te same zestawienia co `export_queries.QUERIES`, zawężone do
    [date_from, date_to] na kolumnie daty właściwej dla danego źródła
    (order_date/invoice_date/v.date/st.date — jak w oryginale, filtr
    dopisany, reszta zapytania niezmieniona)."""
    params = [date_from, date_to]
    return {
        "PL_miesiecznie": (
            """
            WITH invoiced AS (
                SELECT DATE_TRUNC('month', o.order_date) AS month, SUM(ol.amount_excluding_vat_currency) AS invoiced
                FROM orders o JOIN order_lines ol ON ol.order_id = o.id
                WHERE o.order_date BETWEEN $1 AND $2
                GROUP BY 1
            ),
            credited AS (
                SELECT DATE_TRUNC('month', credit_date) AS month, SUM(net_amount) AS credited
                FROM credit_notes WHERE credit_date BETWEEN $1 AND $2 GROUP BY 1
            ),
            revenue_cte AS (
                SELECT COALESCE(i.month, c.month) AS month,
                       COALESCE(i.invoiced, 0) - COALESCE(c.credited, 0) AS revenue,
                       COALESCE(c.credited, 0) AS credited
                FROM invoiced i FULL OUTER JOIN credited c ON i.month = c.month
            ),
            cost_cte AS (
                SELECT DATE_TRUNC('month', v.date) AS month,
                       SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 5000 AND 5999) AS labor_cost,
                       SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 6000 AND 7999) AS operating_cost,
                       SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 4000 AND 4999) AS cogs,
                       SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 6000 AND 6099) AS depreciation,
                       SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 8000 AND 8299) AS financial_cost,
                       SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 8300 AND 8399) AS tax_cost
                FROM vouchers v JOIN postings p ON p.voucher_id = v.id
                WHERE v.date BETWEEN $1 AND $2
                GROUP BY 1
            )
            SELECT TO_CHAR(COALESCE(r.month, c.month), 'YYYY-MM')       AS month,
                   ROUND(COALESCE(r.revenue, 0))                        AS revenue,
                   ROUND(COALESCE(c.labor_cost, 0))                     AS labor_cost,
                   ROUND(COALESCE(c.operating_cost, 0))                 AS operating_cost,
                   ROUND(COALESCE(c.cogs, 0))                           AS cogs,
                   ROUND(COALESCE(r.revenue, 0)
                       - COALESCE(c.labor_cost, 0)
                       - COALESCE(c.operating_cost, 0)
                       - COALESCE(c.cogs, 0))                           AS operating_result,
                   ((COALESCE(r.month, c.month)::date + INTERVAL '1 month' - INTERVAL '1 day')::date
                       > GREATEST((SELECT MAX(date) FROM vouchers), (SELECT MAX(order_date) FROM orders))) AS is_partial,
                       ROUND(COALESCE(c.depreciation, 0))                   AS depreciation,
                       ROUND(COALESCE(r.revenue, 0)
                           - COALESCE(c.labor_cost, 0)
                           - COALESCE(c.operating_cost, 0)
                           - COALESCE(c.cogs, 0)
                           + COALESCE(c.depreciation, 0))                   AS ebitda,
                       ROUND(-COALESCE(c.financial_cost, 0))                AS financial_result,
                       ROUND(COALESCE(c.tax_cost, 0))                       AS tax,
                       ROUND(COALESCE(r.revenue, 0)
                           - COALESCE(c.labor_cost, 0)
                           - COALESCE(c.operating_cost, 0)
                           - COALESCE(c.cogs, 0)
                           - COALESCE(c.financial_cost, 0)
                           - COALESCE(c.tax_cost, 0))                       AS net_result,
                       ROUND(COALESCE(r.credited, 0))                       AS credit_notes
            FROM revenue_cte r FULL OUTER JOIN cost_cte c ON r.month = c.month
            ORDER BY 1
            """,
            params,
        ),
        "Bilans_miesiecznie": (
            """
            SELECT * FROM v_balance_monthly
            WHERE month BETWEEN TO_CHAR($1::date, 'YYYY-MM') AND TO_CHAR($2::date, 'YYYY-MM')
            ORDER BY month
            """,
            params,
        ),
        "Faktury_sprzedazy": (
            """
            SELECT o.id AS order_id, o.customer_id, o.order_date, o.invoice_date,
                   c.name AS customer_name, c.customer_number, c.city, c.postal_code,
                   ol.count,
                   ol.unit_price_excluding_vat_currency,
                   ol.amount_excluding_vat_currency,
                   ol.amount_currency,
                   s.invoice_status,
                   s.is_overdue,
                   s.payment_due_date,
                   s.paid_date,
                   s.paid_late,
                   s.credited_amount,
                   s.paid_amount,
                   s.interest_amount,
                   s.open_amount,
                   s.is_partially_paid,
                   s.first_payment_date
            FROM orders o
            JOIN customers c ON c.id = o.customer_id
            JOIN order_lines ol ON ol.order_id = o.id
            JOIN v_invoice_status s ON s.order_id = o.id
            WHERE o.order_date BETWEEN $1 AND $2
            ORDER BY o.order_date, o.id
            """,
            params,
        ),
        "Noty_kredytowe": (
            """
            SELECT cn.id AS credit_note_id, cn.order_id, cn.customer_id, c.customer_number, c.name AS customer_name,
                   o.invoice_date, cn.credit_date, cn.net_amount, cn.vat_amount, cn.gross_amount, cn.is_full, cn.reason,
                   cn.voucher_id AS voucher_number
            FROM credit_notes cn
            JOIN orders o ON o.id = cn.order_id
            JOIN customers c ON c.id = cn.customer_id
            WHERE cn.credit_date BETWEEN $1 AND $2
            ORDER BY cn.credit_date, cn.id
            """,
            params,
        ),
        "Platnosci_klientow": (
            """
            SELECT b.id AS payment_id, b.date, b.order_id, b.customer_id, b.amount, b.interest_amount,
                   b.amount - b.interest_amount AS principal_amount, b.voucher_id AS voucher_number
            FROM bank_transactions b
            WHERE b.transaction_type = 'INCOMING' AND b.date BETWEEN $1 AND $2
            ORDER BY b.date, b.id
            """,
            params,
        ),
        "Faktury_zakupu": (
            """
            SELECT si.invoice_number, si.supplier_id, si.invoice_date, si.payment_due_date,
                   s.name AS supplier_name, s.postal_code,
                   si.amount_excluding_vat_currency,
                   si.vat_amount_currency,
                   si.amount_currency,
                   si.status,
                   si.currency,
                   si.foreign_amount,
                   si.exchange_rate
            FROM supplier_invoices si
            JOIN suppliers s ON s.id = si.supplier_id
            WHERE si.invoice_date BETWEEN $1 AND $2
            ORDER BY si.invoice_date
            """,
            params,
        ),
        "Zobowiazania_COGS": (
            """
            SELECT cp.id AS payable_id, cp.accrual_date, cp.payment_due_date,
                   cp.account_number, cp.supplier_id, s.name AS supplier_name,
                   cp.description, cp.amount_excluding_vat_currency, cp.vat_amount_currency, cp.amount_currency, cp.status,
                   b.date AS paid_date,
                   cp.currency, cp.foreign_amount, cp.exchange_rate, b.amount AS paid_amount_nok
            FROM cogs_payables cp
            JOIN suppliers s ON s.id = cp.supplier_id
            LEFT JOIN bank_transactions b ON b.cogs_payable_id = cp.id AND b.transaction_type = 'OUTGOING'
            WHERE cp.accrual_date BETWEEN $1 AND $2
            ORDER BY cp.accrual_date, cp.id
            """,
            params,
        ),
        "Rozliczenia_MVA": (
            """
            SELECT vs.period_year || '-T' || vs.term AS term, vs.period_start, vs.period_end,
                   vs.output_vat, vs.input_vat, vs.balance, vs.payment_date, vs.status,
                   b.date AS paid_date
            FROM vat_settlements vs
            LEFT JOIN bank_transactions b ON b.vat_settlement_id = vs.id
            WHERE vs.period_end BETWEEN $1 AND $2
            ORDER BY vs.period_end
            """,
            params,
        ),
        "Payroll_miesiecznie": (
            """
            SELECT TO_CHAR(st.date, 'YYYY-MM') AS month,
                   st.date,
                   COUNT(ps.id)                AS headcount,
                   ROUND(SUM(ps.amount))       AS total_net_payroll
            FROM salary_transactions st
            JOIN payslips ps ON ps.transaction_id = st.id
            WHERE st.date BETWEEN $1 AND $2
            GROUP BY 1, 2 ORDER BY 1
            """,
            params,
        ),
        "Payroll_per_pracownik": (
            """
            SELECT st.date,
                   TO_CHAR(st.date, 'YYYY-MM') AS month,
                   ps.employee_id,
                   e.first_name || ' ' || e.last_name AS employee_name,
                   d.name AS department_name,
                   ps.amount AS net_amount,
                   COALESCE(gross.gross_amount, ps.amount) AS gross_amount,
                   COALESCE(tax.tax_amount, 0) AS tax_amount
            FROM salary_transactions st
            JOIN payslips ps ON ps.transaction_id = st.id
            JOIN employees e ON e.id = ps.employee_id
            LEFT JOIN departments d ON d.id = e.department_id
            LEFT JOIN (
                SELECT payslip_id, SUM(amount) AS gross_amount
                FROM salary_specifications
                WHERE wage_type_id IN (100, 260)
                GROUP BY payslip_id
            ) gross ON gross.payslip_id = ps.id
            LEFT JOIN (
                SELECT payslip_id, -SUM(amount) AS tax_amount
                FROM salary_specifications
                WHERE wage_type_id = 920
                GROUP BY payslip_id
            ) tax ON tax.payslip_id = ps.id
            WHERE st.date BETWEEN $1 AND $2
            ORDER BY st.date, ps.employee_id
            """,
            params,
        ),
        "Postingi_GL": (
            """
            SELECT v.date, v.id AS voucher_number, v.voucher_type, v.description,
                   p.account_number, p.amount,
                   p.vat_amount, p.customer_id, p.supplier_id,
                   p.department_id, p.project_id
            FROM vouchers v JOIN postings p ON p.voucher_id = v.id
            WHERE v.date BETWEEN $1 AND $2
            ORDER BY v.date, v.id
            """,
            params,
        ),
        "Budzet_vs_wykonanie": (
            """
            SELECT month, account_number, account_name, department_id, department_name,
                   budget_amount, actual_amount, variance_amount, variance_pct
            FROM v_budget_vs_actual
            WHERE month BETWEEN TO_CHAR($1::date, 'YYYY-MM') AND TO_CHAR($2::date, 'YYYY-MM')
            ORDER BY month, account_number, department_id
            """,
            params,
        ),
    }


async def _fetch_all(date_from: date, date_to: date) -> dict[str, tuple[list[str], list[list]]]:
    pool = data_pool()
    result: dict[str, tuple[list[str], list[list]]] = {}
    async with pool.acquire() as conn:
        for name, (sql, params) in _queries(date_from, date_to).items():
            rows = await conn.fetch(sql, *params)
            columns = list(rows[0].keys()) if rows else _COLUMNS[name]
            result[name] = (columns, [list(r.values()) for r in rows])
    return result


async def generate_csv_export_bytes(date_from: date, date_to: date) -> bytes:
    """ZIP zawierający jeden .csv per zestawienie (zob. docstring modułu)."""
    data = await _fetch_all(date_from, date_to)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, (columns, rows) in data.items():
            sub = io.StringIO()
            writer = csv.writer(sub)
            writer.writerow(columns)
            writer.writerows(rows)
            zf.writestr(f"{name}.csv", sub.getvalue())
    return buf.getvalue()


def _excel_cell(value):
    """Numbers stay numbers (Decimal -> float) so that Excel/BI infer a numeric column; before phase 6 every cell was
    written as text, which is why `count` (1.00 ... 194.60 hours) looked like an integer column. A NULL is an empty cell
    (round 3: it used to be an empty STRING, which made customer_id / supplier_id / paid_date mixed-type columns)."""
    if value is None:
        return None  # a truly EMPTY cell: "" is a text cell, which turned numeric / date columns with NULLs into mixed-type columns
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return str(value)
    if isinstance(value, date):
        return value  # a real Excel date (yyyy-mm-dd), not text: BI tools infer a date column (audit 2026-11-16, phase 6)
    if isinstance(value, (int, float)):
        return value
    return str(value)


def _format_decimal_columns(ws, columns):
    """`count` is a decimal quantity (hours): shown with two decimals even when the value is a whole 1."""
    if "count" in columns:
        letter = openpyxl.utils.get_column_letter(list(columns).index("count") + 1)
        for cell in ws[letter][1:]:
            cell.number_format = "0.00"
    # Identifiers are whole numbers (NULL = an empty cell): shown as 7, never 7.0, whatever a BI tool decides to do with blanks.
    for name in ("customer_id", "supplier_id", "voucher_number", "department_id", "project_id"):
        if name in columns:
            letter = openpyxl.utils.get_column_letter(list(columns).index(name) + 1)
            for cell in ws[letter][1:]:
                cell.number_format = "0"
    # Postal codes are TEXT: "0194" must keep its leading zero. The cell says so explicitly, so Excel never "fixes" it to 194.
    if "postal_code" in columns:
        letter = openpyxl.utils.get_column_letter(list(columns).index("postal_code") + 1)
        for cell in ws[letter][1:]:
            cell.number_format = "@"


async def generate_excel_export_bytes(date_from: date, date_to: date) -> bytes:
    """Jeden .xlsx, jeden arkusz per zestawienie — ten sam układ co
    lokalny `export_excel.py`."""
    data = await _fetch_all(date_from, date_to)
    wb = openpyxl.Workbook()
    first = True
    for name, (columns, rows) in data.items():
        ws = wb.active if first else wb.create_sheet(name)
        if first:
            ws.title = name
            first = False
        ws.append(columns)
        for row in rows:
            ws.append([_excel_cell(v) for v in row])
        _format_decimal_columns(ws, columns)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
