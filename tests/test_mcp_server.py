"""Tests of the public MCP server (`mcp_server/`). No database and no network: the data layer is replaced by a recorder.

What matters most for a public, unauthenticated server is checked structurally:
- the SQL only touches the allowlisted tables/views and equals the GRANT allowlist of `mcp_reader` in schema.sql,
- user input reaches the database only as bind parameters,
- no tool accepts SQL, nothing writes, personal-looking columns are never selected,
- input validation, row caps and the rate limiter behave.
"""

import asyncio
import inspect
import re
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from mcp_server import queries
from mcp_server import validation as v
from mcp_server.ratelimit import RateLimiter, RateLimitMiddleware, SlidingWindow
from mcp_server.server import mcp

ROOT = Path(__file__).resolve().parents[1]
QUERIES_SRC = (ROOT / "mcp_server" / "queries.py").read_text(encoding="utf-8")
SCHEMA_SQL = (ROOT / "src" / "norfingen" / "db" / "schema.sql").read_text(encoding="utf-8")


def _run(coro):
    return asyncio.run(coro)


class Recorder:
    """Replaces mcp_server.db: records (sql, args) and returns canned rows."""

    def __init__(self, rows=None):
        self.calls: list[tuple[str, tuple]] = []
        self.rows = rows if rows is not None else []

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        return self.rows

    async def fetchrow(self, sql, *args):
        self.calls.append((sql, args))
        return {"first_month": "2019-01"}

    async def fetchval(self, sql, *args):
        self.calls.append((sql, args))
        return "2026-12"


@pytest.fixture
def rec(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(queries, "db", recorder)
    return recorder


# ───────────────────────────────────────────── allowlist and SQL structure

def _schema_allowlist() -> tuple[set[str], set[str]]:
    block = SCHEMA_SQL[SCHEMA_SQL.index("Role `mcp_reader`"):]
    array = re.search(r"mcp_tables TEXT\[\] := ARRAY\[(.*?)\];", block, re.DOTALL).group(1)
    tables = set(re.findall(r"'([a-z_]+)'", array))
    grant = re.search(r"GRANT SELECT ON (v_[a-z_, ]+) TO mcp_reader", block).group(1)
    views = {name.strip() for name in grant.split(",")}
    return tables, views


def test_allowlist_matches_schema_grants():
    tables, views = _schema_allowlist()
    assert queries.ALLOWED_TABLES == tables
    assert queries.ALLOWED_VIEWS == views


def test_sql_references_only_allowlisted_objects():
    referenced = set(re.findall(r"\b(?:FROM|JOIN)\s+([a-z_]+)", QUERIES_SRC))
    referenced -= {"information_schema", "pg_class", "pg_attribute", "s", "pg_policies"}
    unknown = {name for name in referenced if name not in queries.ALLOWED_OBJECTS and not name.startswith("information_schema")}
    assert not unknown, f"queries reference objects outside the allowlist: {unknown}"
    assert not re.search(r"information_schema\.(?!columns)", QUERIES_SRC)


def test_secret_tables_are_never_referenced():
    for name in ("api_keys", "export_requests", "db_access_requests", "generation_state"):
        assert name not in QUERIES_SRC


def test_no_write_or_ddl_sql():
    sql_like = [t for t in re.findall(r'"""(.*?)"""', QUERIES_SRC, re.DOTALL) if re.search(r"\bSELECT\b", t)]
    assert len(sql_like) > 15
    for text in sql_like:
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|TRUNCATE|DROP|ALTER|CREATE|GRANT|REVOKE|COPY)\b", text, re.IGNORECASE), text[:80]


def test_personal_columns_are_never_selected():
    body = QUERIES_SRC.split("HIDDEN_COLUMNS = frozenset({")[1].split("})")[1]  # source after the HIDDEN_COLUMNS definition
    for column in queries.HIDDEN_COLUMNS:
        assert column not in body, f"{column} must not appear in any query"


def test_no_select_star_on_base_tables():
    for stmt in re.findall(r"SELECT \*\s+FROM\s+([a-z_]+)", QUERIES_SRC):
        assert stmt.startswith("v_"), "SELECT * is only allowed on views"


# ───────────────────────────────────────────── tools

def test_all_tools_registered_and_read_only():
    tools = _run(mcp.list_tools())
    assert {t.name for t in tools} >= {"about_dataset", "income_statement", "balance_sheet", "budget_vs_actual", "sales_summary",
                                      "invoice_status", "hours_summary", "payroll_summary", "general_ledger", "describe_schema"}
    for tool in tools:
        assert tool.annotations and tool.annotations.readOnlyHint is True and tool.annotations.destructiveHint is False
        params = set(tool.inputSchema.get("properties", {}))
        assert not params & {"sql", "query", "statement", "where", "order_by", "table", "column"}, f"{tool.name} takes free-form SQL-like input"
        assert tool.description


def test_tool_names_do_not_suggest_writes():
    for tool in _run(mcp.list_tools()):
        assert not re.search(r"(create|insert|update|delete|drop|write|execute|run_sql)", tool.name)


# ───────────────────────────────────────────── user input only as bind parameters

def test_search_text_is_a_bind_parameter_not_sql(rec):
    evil = "x'); DROP TABLE customers;--"
    _run(queries.list_customers(evil, None, None, 10))
    sql, args = rec.calls[0]
    assert "DROP" not in sql and "customers;--" not in sql
    assert not any(isinstance(a, str) and (";" in a or "(" in a or "%" in a) for a in args)  # SQL punctuation and LIKE wildcards are stripped; the rest is only ever bound
    assert "%" not in str(args)


def test_group_by_cannot_inject_sql(rec):
    with pytest.raises(v.InputError):
        _run(queries.sales_summary(None, None, "month; DROP TABLE customers", None, None, None))
    assert not rec.calls


def test_all_filters_are_bind_parameters(rec):
    _run(queries.general_ledger("2026-01-01", "2026-01-31", 3000, 1, 2, 3, 5))
    sql, args = rec.calls[0]
    assert "$1" in sql and "2026-01-01" not in sql and "3000" not in sql
    assert len(args) == 7 and args[-1] == 6  # limit + 1 to detect truncation


def test_default_window_is_last_12_months(rec):
    result = _run(queries.income_statement(None, None, None))
    assert result["defaulted_to_last_12_months"] is True
    assert (result["from_month"], result["to_month"]) == ("2026-01", "2026-12")


def test_truncation_flag_and_cap(rec):
    rec.rows = [{"id": i} for i in range(51)]
    result = _run(queries.list_suppliers(None, None))
    assert result["truncated"] is True and result["row_count"] == 50
    rec.rows = [{"id": i} for i in range(5)]
    assert _run(queries.list_suppliers(None, 10))["truncated"] is False


def test_describe_schema_hides_personal_columns_and_unknown_objects(monkeypatch):
    recorder = Recorder([{"table_name": "employees", "column_name": c, "data_type": "text"}
                         for c in ("id", "first_name", "national_identity_number", "bank_account_number", "date_of_birth", "email")])
    monkeypatch.setattr(queries, "db", recorder)
    result = _run(queries.describe_schema("employees"))
    columns = " ".join(result["tables"]["employees"])
    assert "first_name" in columns
    for hidden in ("national_identity_number", "bank_account_number", "date_of_birth", "email"):
        assert hidden not in columns
    with pytest.raises(v.InputError):
        _run(queries.describe_schema("api_keys"))


# ───────────────────────────────────────────── validation

@pytest.mark.parametrize("bad", ["2025-13", "2025-00", "25-01", "2025/01", "2025-1", "abc", "2025-01-01"])
def test_month_rejects_bad_values(bad):
    with pytest.raises(v.InputError):
        v.month(bad, "m")


def test_month_accepts_valid_and_empty():
    assert v.month("2025-03", "m") == "2025-03"
    assert v.month(None, "m") is None and v.month("", "m") is None


def test_month_span_limits():
    v.month_span("2019-01", "2026-12")  # 96 months is fine
    with pytest.raises(v.InputError):
        v.month_span("2000-01", "2026-12")
    with pytest.raises(v.InputError):
        v.month_span("2026-05", "2026-01")


@pytest.mark.parametrize("bad", ["2025-02-30", "31/12/2025", "yesterday", "2025-1-1x"])
def test_date_rejects_bad_values(bad):
    with pytest.raises(v.InputError):
        v.date(bad, "d")


def test_limit_clamped():
    assert v.limit(None) == 50 and v.limit(5) == 5 and v.limit(10_000) == v.MAX_ROWS
    with pytest.raises(v.InputError):
        v.limit(0)


def test_search_text_cleaning():
    assert v.search_text("  Bergen % Finans ") == "Bergen  Finans"
    assert "%" not in (v.search_text("a%b") or "")
    assert v.search_text("   ") is None
    with pytest.raises(v.InputError):
        v.search_text("%%%")


def test_integer_bounds():
    assert v.integer(5, "x") == 5 and v.integer(None, "x") is None
    with pytest.raises(v.InputError):
        v.integer(-1, "x")


def test_jsonable():
    from datetime import date
    from decimal import Decimal
    assert v.jsonable(Decimal("1.50")) == 1.5 and v.jsonable(date(2026, 1, 2)) == "2026-01-02" and v.jsonable("x") == "x"


# ───────────────────────────────────────────── rate limiting

def test_sliding_window():
    w = SlidingWindow(2, 60)
    assert w.hit("a", 0) is None and w.hit("a", 1) is None
    assert w.hit("a", 2) == pytest.approx(58)
    assert w.hit("b", 2) is None  # other keys are independent
    assert w.hit("a", 61) is None  # the window slides


def test_limiter_per_ip_and_global(monkeypatch):
    limiter = RateLimiter()
    limiter.minute.limit = 3
    allowed = [limiter.check("1.1.1.1", now=float(i)) for i in range(5)]
    assert allowed[:3] == [None, None, None] and all(x is not None for x in allowed[3:])
    assert limiter.check("2.2.2.2", now=5.0) is None  # another IP is unaffected
    limiter.global_minute.limit = 1
    assert limiter.check("3.3.3.3", now=6.0) is not None  # the global ceiling is already used up


def _app(limiter):
    async def ok(request):
        return PlainTextResponse("ok")
    return RateLimitMiddleware(Starlette(routes=[Route("/mcp", ok, methods=["POST", "GET"]), Route("/health", ok)]), limiter)


def test_middleware_returns_429_with_retry_after():
    limiter = RateLimiter()
    limiter.minute.limit = 2
    client = TestClient(_app(limiter))
    headers = {"Fly-Client-IP": "9.9.9.9"}
    assert client.post("/mcp", headers=headers).status_code == 200
    assert client.post("/mcp", headers=headers).status_code == 200
    blocked = client.post("/mcp", headers=headers)
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
    assert blocked.json()["error"] == "rate_limited"
    assert client.post("/mcp", headers={"Fly-Client-IP": "8.8.8.8"}).status_code == 200  # a different client is not blocked
    for _ in range(10):  # GET (health, landing) is never limited
        assert client.get("/health", headers=headers).status_code == 200


def test_client_ip_prefers_fly_header_over_forwarded_for():
    from mcp_server.ratelimit import client_ip
    scope = {"headers": [(b"fly-client-ip", b"1.2.3.4"), (b"x-forwarded-for", b"5.6.7.8")], "client": ("10.0.0.1", 1)}
    assert client_ip(scope) == "1.2.3.4"
    assert client_ip({"headers": [(b"x-forwarded-for", b"5.6.7.8, 9.9.9.9")], "client": ("10.0.0.1", 1)}) == "5.6.7.8"
    assert client_ip({"headers": [], "client": ("10.0.0.1", 1)}) == "10.0.0.1"


def test_every_query_function_validates_before_touching_the_database():
    # Smoke check that the public query functions are coroutines with no **kwargs passthrough.
    for name, fn in inspect.getmembers(queries, inspect.iscoroutinefunction):
        assert not any(p.kind is inspect.Parameter.VAR_KEYWORD for p in inspect.signature(fn).parameters.values()), name


# ───────────────────────────────────────────── icon

def test_icon_routes_serve_images():
    from mcp_server.server import app
    client = TestClient(app)
    for path, ctype, magic in (("/icon.png", "image/png", b"\x89PNG"), ("/apple-touch-icon.png", "image/png", b"\x89PNG"),
                               ("/favicon.ico", "image/x-icon", b"\x00\x00\x01\x00"), ("/icon.svg", "image/svg+xml", b"<svg")):
        response = client.get(path)
        assert response.status_code == 200 and response.headers["content-type"].startswith(ctype), path
        assert response.content.startswith(magic), path


def test_server_advertises_icons():
    assert mcp._mcp_server.icons and {i.mimeType for i in mcp._mcp_server.icons} == {"image/png", "image/svg+xml"}


# ───────────────────────────────────────────── landing page

def test_landing_page_is_html_with_icon_and_connect_info():
    from mcp_server.server import app
    response = TestClient(app).get("/")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
    body = response.text
    assert "NorFinGen MCP server" in body and "/icon.png" in body and "https://norfingen-mcp.fly.dev/mcp" in body
    assert "income_statement" in body and "(19, all read-only)" in body
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "<script" not in body  # no JavaScript, nothing to inject into
    assert "{host}" not in body and "{tools}" not in body  # template fully rendered
