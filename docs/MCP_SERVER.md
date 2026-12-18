# NorFinGen MCP server

A public, read-only [Model Context Protocol](https://modelcontextprotocol.io) server over the live NorFinGen database. Anyone can attach it to an
AI assistant and ask questions about the (synthetic) books of the fictitious Norwegian IT company. No login, no key.

- Code: `mcp_server/` (Python, official `mcp` SDK, Streamable HTTP, stateless)
- Endpoint: `https://norfingen-mcp.fly.dev/mcp` (liveness: `/health`, database check: `/health/db`)
- Database role: `mcp_reader` (created by `scripts/setup_mcp_reader.py`, grants in `src/norfingen/db/schema.sql`)

## Connecting

Claude Code:

```bash
claude mcp add --transport http norfingen https://norfingen-mcp.fly.dev/mcp
```

Claude.ai / Claude Desktop: Settings → Connectors → Add custom connector → URL above (no authentication).

ChatGPT: Settings → Connectors → (enable developer mode if asked) → add a custom MCP connector → URL above, authentication "none". Plan availability and menu names change; check OpenAI's current MCP documentation.

Cursor: Settings → MCP → add a server of type "streamable http" with the URL above, or in `mcp.json`: `{"mcpServers": {"norfingen": {"url": "https://norfingen-mcp.fly.dev/mcp"}}}`.

Clients that only speak stdio (older Cursor/Claude Desktop configs): `npx mcp-remote https://norfingen-mcp.fly.dev/mcp`.

## Landing page and icon

Opening `https://norfingen-mcp.fly.dev/` in a browser shows a landing page (icon, description, connection instructions, tool list). It is static HTML without JavaScript, served with a strict Content-Security-Policy. It is for people; AI clients never show it.

The server advertises an icon in its MCP `initialize` response (`icons`: PNG and SVG) and serves `/favicon.ico`, `/icon.png`, `/icon.svg` and `/apple-touch-icon.png` from `mcp_server/static/`. Which client shows it, and where, is up to the client.

## Tools (19, all read-only)

| Area | Tools |
|---|---|
| Orientation | `about_dataset`, `describe_schema` |
| Financial statements | `income_statement`, `balance_sheet`, `budget_vs_actual`, `account_balances`, `general_ledger` |
| Sales and receivables | `sales_summary`, `invoice_status` |
| People and time | `headcount`, `hours_summary`, `payroll_summary` |
| Lookups (ids) | `list_customers`, `list_suppliers`, `list_projects`, `list_employees`, `list_departments`, `product_catalog`, `exchange_rates` |

There is deliberately no free-form SQL tool. Months are `YYYY-MM`, dates `YYYY-MM-DD`, amounts NOK. Results are capped at 200 rows and say when truncated.

## Security design (public and unauthenticated)

| Layer | Measure |
|---|---|
| Database role | `mcp_reader`: `SELECT` on an explicit allowlist of 25 tables and 6 views, RLS policies `mcp_reader_read`, no write grants, not a member of `analyst` (so no access to `api_keys`, `export_requests`, `db_access_requests`, `generation_state`), `CONNECTION LIMIT 5`, `statement_timeout 10s`, `default_transaction_read_only` |
| Application | No SQL accepted. Every argument is validated and passed as a bind parameter; column/expression choices come from fixed dictionaries. Personal-looking columns (national id, bank account, birth date, e-mail, phone, street address) are never selected |
| Abuse | Per IP: 150 requests/minute and 6000/day (generous, because hosted connectors share a few provider IPs); global 600/minute, which is the real protection of the database; 64 KB request body; max 3 concurrent queries; 8 s query timeout; DNS-rebinding protection (allowed Host header) |
| Infrastructure | Separate Fly app, unprivileged container user, secret only in `fly secrets`, machine stops when idle |

Known limits: rate limits live in process memory (one machine); the role can still create temporary tables (`PUBLIC` has `TEMP` on the database), which the server never does.

## Deploy (run by the maintainer)

```bash
fly apps create norfingen-mcp
fly secrets set MCP_READER_DATABASE_URL='postgresql://mcp_reader.<project_ref>:<password>@<pooler-host>:5432/postgres' --app norfingen-mcp
fly deploy --config fly.mcp.toml
```

The password comes from `scripts/setup_mcp_reader.py` (printed once). Rotating it means re-running the script and updating the secret.

## Local run

```bash
MCP_READER_DATABASE_URL=postgresql://... .local/venv/bin/python -m uvicorn mcp_server.server:app --port 8099
```

Tests: `python -m pytest tests/test_mcp_server.py` (offline, no database).
