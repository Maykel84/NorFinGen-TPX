"""NorFinGen MCP server (Streamable HTTP, stateless, read-only).

Run locally:
    MCP_READER_DATABASE_URL=postgresql://... uvicorn mcp_server.server:app --port 8080
Connect an MCP client to http://localhost:8080/mcp
"""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from html import escape
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import Icon, ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from mcp_server import db, queries
from mcp_server.ratelimit import RateLimitMiddleware
from mcp_server.validation import InputError

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("norfingen.mcp")

PUBLIC_HOST = os.environ.get("MCP_PUBLIC_HOST", "norfingen-mcp.fly.dev")
MAX_CONCURRENT_QUERIES = 3
QUEUE_TIMEOUT_SECONDS = 10

INSTRUCTIONS = """\
NorFinGen is a synthetic but realistic accounting dataset: a fictitious Norwegian IT consultancy, 2019 to today, double-entry ledger,
invoices, payroll, hours, projects and budgets. All amounts are NOK. The data grows daily; the latest month is partial.
Call about_dataset first. Use the high-level tools (income_statement, balance_sheet, budget_vs_actual, sales_summary, invoice_status,
hours_summary, payroll_summary, headcount) for analysis, list_* tools to find ids, and account_balances / general_ledger for bookkeeping detail.
Months are YYYY-MM, dates are YYYY-MM-DD. Results are capped; narrow the filters if a result says it was truncated.
"""

_STATIC = Path(__file__).resolve().parent / "static"
_ASSETS = {  # URL path -> (file, content type)
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/icon.png": ("icon.png", "image/png"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
}

mcp = FastMCP(
    "NorFinGen",
    instructions=INSTRUCTIONS,
    website_url="https://github.com/Maykel84/NorFinGen-TPX",
    icons=[
        Icon(src=f"https://{PUBLIC_HOST}/icon.png", mimeType="image/png", sizes=["256x256"]),
        Icon(src=f"https://{PUBLIC_HOST}/icon.svg", mimeType="image/svg+xml", sizes=["any"]),
    ],
    stateless_http=True,
    json_response=True,
    max_request_body_size=64 * 1024,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[PUBLIC_HOST, f"{PUBLIC_HOST}:*", "localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"],
        allowed_origins=[],
    ),
)

_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
_slots = asyncio.Semaphore(MAX_CONCURRENT_QUERIES)

Month = Annotated[str | None, Field(description="Month as YYYY-MM, e.g. 2025-03. Omit for the default window.")]
Day = Annotated[str | None, Field(description="Date as YYYY-MM-DD, e.g. 2025-03-31.")]
Rows = Annotated[int | None, Field(description="Maximum rows to return (default 50, maximum 200).")]
Gran = Annotated[str | None, Field(description="Aggregation level: month (default), quarter or year.")]


def tool(fn: Callable[..., Awaitable[dict[str, Any]]]):
    """Register fn as a read-only tool, translating input errors to messages for the model and hiding internal errors."""

    async def guarded(**kwargs: Any) -> dict[str, Any]:
        try:
            async with asyncio.timeout(QUEUE_TIMEOUT_SECONDS + 10):
                await asyncio.wait_for(_slots.acquire(), QUEUE_TIMEOUT_SECONDS)
                try:
                    return await fn(**kwargs)
                finally:
                    _slots.release()
        except InputError as exc:
            raise ValueError(str(exc)) from None
        except TimeoutError:
            raise RuntimeError("The server is busy or the query took too long. Try again with narrower filters.") from None
        except Exception:
            log.exception("tool %s failed", fn.__name__)
            raise RuntimeError("The database query failed. Try again with narrower filters; if it keeps failing the service may be down.") from None

    guarded.__name__ = fn.__name__
    guarded.__doc__ = fn.__doc__
    guarded.__signature__ = __import__("inspect").signature(fn)  # type: ignore[attr-defined]
    guarded.__annotations__ = dict(fn.__annotations__)
    return mcp.tool(annotations=_READ_ONLY)(guarded)


@tool
async def about_dataset() -> dict[str, Any]:
    """Describe the dataset (what company, which period, conventions), row counts and how to use the other tools. Call this first."""
    return await queries.about_dataset()


@tool
async def describe_schema(object_name: Annotated[str | None, Field(description="A table or view name; omit for all.")] = None) -> dict[str, Any]:
    """List the tables and views with their columns and types (personal-looking columns are hidden)."""
    return await queries.describe_schema(object_name)


@tool
async def income_statement(from_month: Month = None, to_month: Month = None, granularity: Gran = None) -> dict[str, Any]:
    """Profit and loss: revenue, cogs, labor and operating cost, operating result, EBITDA, financial result, tax and net result
    per month, quarter or year. Defaults to the last 12 months. Costs are positive numbers; the latest month is partial."""
    return await queries.income_statement(from_month, to_month, granularity)


@tool
async def balance_sheet(from_month: Month = None, to_month: Month = None) -> dict[str, Any]:
    """Month-end balance sheet: fixed assets, receivables, cash, liabilities, equity, result YTD. Defaults to the last 12 months."""
    return await queries.balance_sheet(from_month, to_month)


@tool
async def budget_vs_actual(
    from_month: Month = None, to_month: Month = None,
    group_by: Annotated[str | None, Field(description="month (default), quarter, year, department or account.")] = None,
    department_id: Annotated[int | None, Field(description="Filter by department id (see list_departments).")] = None,
    account_number: Annotated[int | None, Field(description="Filter by account number (see account_balances).")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Budget versus actual per month, quarter, year, department or account, with variance amount and percent. Defaults to the last 12 months."""
    return await queries.budget_vs_actual(from_month, to_month, group_by, department_id, account_number, limit)


@tool
async def account_balances(
    from_date: Day = None, to_date: Day = None,
    account_from: Annotated[int | None, Field(description="First account number, e.g. 3000 for revenue.")] = None,
    account_to: Annotated[int | None, Field(description="Last account number.")] = None,
    department_id: Annotated[int | None, Field(description="Filter by department id.")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Trial balance: debit, credit and net amount per ledger account for a date range and account range."""
    return await queries.account_balances(from_date, to_date, account_from, account_to, department_id, limit)


@tool
async def general_ledger(
    from_date: Day = None, to_date: Day = None,
    account_number: Annotated[int | None, Field(description="Exact account number.")] = None,
    department_id: Annotated[int | None, Field(description="Department id.")] = None,
    project_id: Annotated[int | None, Field(description="Project id (see list_projects).")] = None,
    customer_id: Annotated[int | None, Field(description="Customer id (see list_customers).")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Individual ledger postings (newest first) with voucher, account, amount and dimensions. Use filters; results are capped."""
    return await queries.general_ledger(from_date, to_date, account_number, department_id, project_id, customer_id, limit)


@tool
async def sales_summary(
    from_date: Day = None, to_date: Day = None,
    group_by: Annotated[str | None, Field(description="month (default), quarter, year, customer, segment, city or industry.")] = None,
    segment: Annotated[str | None, Field(description="Enterprise, Mid-market or SMB.")] = None,
    customer_id: Annotated[int | None, Field(description="Customer id.")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Invoiced sales (net and gross, NOK) by invoice date, grouped by period, customer, segment, city or industry."""
    return await queries.sales_summary(from_date, to_date, group_by, segment, customer_id, limit)


@tool
async def invoice_status(
    status: Annotated[str | None, Field(description="OPEN, OVERDUE, PAID, CREDITED or WRITTEN_OFF.")] = None,
    customer_id: Annotated[int | None, Field(description="Customer id.")] = None,
    overdue_only: Annotated[bool | None, Field(description="Only overdue invoices.")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Receivables: totals by invoice status plus the invoices themselves (largest open amount first), with due dates, payments, credits and write-offs."""
    return await queries.invoice_status(status, customer_id, overdue_only, limit)


@tool
async def headcount(from_month: Month = None, to_month: Month = None) -> dict[str, Any]:
    """Active employees per month. Defaults to the last 12 months."""
    return await queries.headcount(from_month, to_month)


@tool
async def hours_summary(
    from_date: Day = None, to_date: Day = None,
    group_by: Annotated[str | None, Field(description="month (default), project, employee, activity or department.")] = None,
    project_id: Annotated[int | None, Field(description="Project id.")] = None,
    employee_id: Annotated[int | None, Field(description="Employee id.")] = None,
    activity_type: Annotated[str | None, Field(description="BILLABLE, CONTRACT, INTERNAL, VACATION, SICK, CHILD_CARE_LEAVE, FLEX_LEAVE, PARENTAL_LEAVE or WELFARE_LEAVE.")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Registered hours (total, billable and contract) grouped by month, project, employee, activity or department."""
    return await queries.hours_summary(from_date, to_date, group_by, project_id, employee_id, activity_type, limit)


@tool
async def payroll_summary(from_month: Month = None, to_month: Month = None, granularity: Gran = None) -> dict[str, Any]:
    """Payslip totals and number of employees paid per month, quarter or year (no individual salaries). Defaults to the last 12 months."""
    return await queries.payroll_summary(from_month, to_month, granularity)


@tool
async def list_customers(
    search: Annotated[str | None, Field(description="Part of a name, customer number or industry.")] = None,
    segment: Annotated[str | None, Field(description="Enterprise, Mid-market or SMB.")] = None,
    active_only: Annotated[bool | None, Field(description="Only active customers.")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Find customers and their ids (name, segment, city, industry, onboarding and churn dates)."""
    return await queries.list_customers(search, segment, active_only, limit)


@tool
async def list_suppliers(search: Annotated[str | None, Field(description="Part of a supplier name.")] = None, limit: Rows = None) -> dict[str, Any]:
    """Find suppliers and their ids."""
    return await queries.list_suppliers(search, limit)


@tool
async def list_projects(
    search: Annotated[str | None, Field(description="Part of a project name or number.")] = None,
    customer_id: Annotated[int | None, Field(description="Customer id.")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Find projects and their ids, with customer, dates and total and billable hours."""
    return await queries.list_projects(search, customer_id, limit)


@tool
async def list_employees(
    department_id: Annotated[int | None, Field(description="Department id.")] = None,
    active_only: Annotated[bool | None, Field(description="Only currently employed.")] = None,
    limit: Rows = None,
) -> dict[str, Any]:
    """Find employees and their ids (synthetic names, department, employment type and dates; no personal identifiers)."""
    return await queries.list_employees(department_id, active_only, limit)


@tool
async def list_departments() -> dict[str, Any]:
    """List departments with ids and employee counts."""
    return await queries.list_departments()


@tool
async def product_catalog() -> dict[str, Any]:
    """The company's products (with sales prices) and consulting services (billing model, base prices per customer size)."""
    return await queries.product_catalog()


@tool
async def exchange_rates(
    currency: Annotated[str | None, Field(description="EUR or USD; omit for both.")] = None,
    from_date: Day = None, to_date: Day = None, limit: Rows = None,
) -> dict[str, Any]:
    """Daily NOK exchange rates for EUR and USD (Norges Bank), newest first."""
    return await queries.exchange_rates(currency, from_date, to_date, limit)


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    """Liveness only (used by the Fly health check): the process is up. Does not touch the database."""
    return JSONResponse({"status": "ok"})


@mcp.custom_route("/health/db", methods=["GET"])
async def health_db(request: Request) -> JSONResponse:
    """Deep check: can the server run a query as mcp_reader? Logs the error class and message (never the connection string)."""
    try:
        await asyncio.wait_for(db.fetchval("SELECT 1"), 5)
        return JSONResponse({"status": "ok", "database": "ok"})
    except Exception as exc:  # noqa: BLE001 - report any failure without details to the caller
        log.warning("database health check failed: %s: %s", type(exc).__name__, str(exc)[:200])
        return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)


def _asset_route(filename: str, content_type: str):
    data = (_STATIC / filename).read_bytes()

    async def serve(request: Request) -> Response:
        return Response(data, media_type=content_type, headers={"Cache-Control": "public, max-age=86400"})

    return serve


for _path, (_file, _type) in _ASSETS.items():
    mcp.custom_route(_path, methods=["GET"])(_asset_route(_file, _type))


_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>NorFinGen MCP server</title>
<link rel="icon" href="/favicon.ico" sizes="any"><link rel="icon" href="/icon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="description" content="Public read-only MCP server over a live, synthetic Norwegian IT company ledger. Connect it to Claude, ChatGPT or Cursor.">
<style>
:root{{color-scheme:light dark;--bg:#f6f8fa;--card:#fff;--text:#14232e;--muted:#5b6b77;--line:#dbe3e9;--accent:#0b3d5c;--code:#eef3f6}}
@media(prefers-color-scheme:dark){{:root{{--bg:#0e1a22;--card:#14232e;--text:#e8eff3;--muted:#93a5b1;--line:#243645;--accent:#5fd4c4;--code:#0e1a22}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:16px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}
main{{max-width:760px;margin:0 auto;padding:40px 20px 64px}}
header{{display:flex;gap:18px;align-items:center;margin-bottom:8px}}header img{{width:72px;height:72px;border-radius:16px}}
h1{{margin:0;font-size:1.9rem}}.tag{{margin:2px 0 0;color:var(--muted)}}
section{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px 22px;margin-top:18px}}
h2{{margin:0 0 10px;font-size:1.1rem;color:var(--accent)}}p{{margin:8px 0}}
pre,code{{font:13.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace}}pre{{background:var(--code);border:1px solid var(--line);border-radius:8px;padding:10px 12px;overflow-x:auto;margin:8px 0}}
code{{background:var(--code);padding:1px 5px;border-radius:5px}}pre code{{background:none;padding:0}}
ul{{margin:6px 0;padding-left:20px}}li{{margin:3px 0}}a{{color:var(--accent)}}.muted{{color:var(--muted);font-size:.92rem}}
.tools{{columns:2;column-gap:28px}}@media(max-width:560px){{.tools{{columns:1}}}}
</style></head><body><main>
<header><img src="/icon.png" alt="NorFinGen icon" width="72" height="72"><div><h1>NorFinGen MCP server</h1>
<p class="tag">Ask your AI assistant about a live, synthetic company ledger.</p></div></header>
<section><h2>What this is</h2>
<p>A public, <strong>read-only</strong> <a href="https://modelcontextprotocol.io">Model Context Protocol</a> server over the NorFinGen database:
the books of a fictitious Norwegian IT consultancy, March 2019 to today, in NOK. Double-entry ledger, invoices, payroll, hours, projects and budgets.
The data is synthetic and grows daily. No sign-in, no key.</p></section>
<section><h2>Connect it</h2>
<p>Server URL (Streamable HTTP, no authentication):</p><pre><code>https://{host}/mcp</code></pre>
<ul>
<li><strong>Claude.ai / Claude Desktop:</strong> Settings &rarr; Connectors &rarr; Add custom connector, paste the URL.</li>
<li><strong>Claude Code:</strong> <code>claude mcp add --transport http norfingen https://{host}/mcp</code></li>
<li><strong>ChatGPT:</strong> add a custom MCP connector with the URL, authentication &ldquo;none&rdquo; (menu names and plan availability change).</li>
<li><strong>Cursor:</strong> Settings &rarr; MCP &rarr; add a streamable-http server with the URL.</li>
<li><strong>stdio-only clients:</strong> <code>npx mcp-remote https://{host}/mcp</code></li>
</ul>
<p class="muted">Opening <code>/mcp</code> in a browser shows a protocol error; it is meant for MCP clients. Then try: &ldquo;Compare revenue and operating result per quarter for 2025.&rdquo;</p></section>
<section><h2>Tools ({count}, all read-only)</h2><ul class="tools">{tools}</ul>
<p class="muted">There is no free-form SQL. Results are capped at 200 rows. Personal-looking columns are never exposed.</p></section>
<section><h2>More</h2><ul>
<li><a href="https://github.com/Maykel84/NorFinGen-TPX">Source code and docs</a> (see <code>docs/MCP_SERVER.md</code>)</li>
<li><a href="https://norfingen-analytics.streamlit.app/">Live analytics report</a></li>
<li><a href="https://norfingen-api.fly.dev/docs">REST API</a> and <a href="https://norfingen-api.fly.dev/portal">self-service portal</a></li>
<li><a href="/health/db">Service status</a></li></ul></section>
</main></body></html>
"""

_PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "public, max-age=300",
}


@mcp.custom_route("/", methods=["GET"])
async def landing(request: Request) -> HTMLResponse:
    tools = await mcp.list_tools()
    items = "".join(f"<li><code>{escape(t.name)}</code></li>" for t in tools)
    body = _PAGE.format(host=escape(PUBLIC_HOST), count=len(tools), tools=items)
    return HTMLResponse(body, headers=_PAGE_HEADERS)


app = RateLimitMiddleware(mcp.streamable_http_app())
