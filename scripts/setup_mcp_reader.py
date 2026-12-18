"""Creates the login-capable, read-only role `mcp_reader` for the public MCP server.

Unlike demo_reader / powerbi_reader / portal_reader this role is NOT a member of `analyst`: it gets an explicit allowlist of data tables
and views (the GRANT SELECT + RLS policy block at the end of `src/norfingen/db/schema.sql`), so it never sees api_keys, export_requests,
db_access_requests or generation_state, even if an RLS policy is ever added to them by mistake.

The password is generated randomly (32 characters) on EVERY run and printed ONLY to stdout. It is never written to a file, the repo or .env.
Re-running rotates the password and invalidates the previous one. Store it as a secret of the MCP service (e.g. `fly secrets set`).

Run (needs DATABASE_URL of the owner role, unset DATABASE_URL in the shell so that .env decides):
    python scripts/setup_mcp_reader.py
"""

import secrets
import string
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from norfingen.config import settings  # noqa: E402
from norfingen.db.repository import ensure_schema, get_connection  # noqa: E402

ROLE_NAME = "mcp_reader"
PASSWORD_LENGTH = 32
CONNECTION_LIMIT = 5
STATEMENT_TIMEOUT = "10s"
IDLE_IN_TRANSACTION_TIMEOUT = "30s"

PASSWORD_ALPHABET = string.ascii_letters + string.digits + "-_.~"


def generate_password(length: int = PASSWORD_LENGTH) -> str:
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


def setup_mcp_reader() -> str:
    password = generate_password()
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mcp_reader') THEN
                    CREATE ROLE mcp_reader WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                END IF;
            END
            $$;
            """
        )
        cur.execute(f"ALTER ROLE {ROLE_NAME} WITH PASSWORD %s", (password,))
        cur.execute(f"ALTER ROLE {ROLE_NAME} CONNECTION LIMIT {CONNECTION_LIMIT}")
        cur.execute(f"ALTER ROLE {ROLE_NAME} SET statement_timeout = '{STATEMENT_TIMEOUT}'")
        cur.execute(f"ALTER ROLE {ROLE_NAME} SET idle_in_transaction_session_timeout = '{IDLE_IN_TRANSACTION_TIMEOUT}'")
        cur.execute(f"ALTER ROLE {ROLE_NAME} SET default_transaction_read_only = on")
    conn.commit()
    # The role now exists: the conditional block in schema.sql grants it SELECT + policies (idempotent).
    ensure_schema()
    return password


def print_connection_details(password: str) -> None:
    parsed = urlparse(settings.DATABASE_URL)
    host = parsed.hostname or ""
    port = parsed.port or 5432
    dbname = (parsed.path or "/postgres").lstrip("/")
    admin_user = parsed.username or ""
    project_ref = admin_user.split(".", 1)[1] if "." in admin_user else None
    if "pooler" in host and project_ref:
        login_user = f"{ROLE_NAME}.{project_ref}"
        user_note = "(Supabase pooler format: <role>.<project_ref>)"
    else:
        login_user = ROLE_NAME
        user_note = ""

    print("\n" + "=" * 70)
    print("  MCP_READER CONNECTION DETAILS - copy to a password manager NOW")
    print("=" * 70)
    print(f"  Server (host:port) : {host}:{port}")
    print(f"  Database           : {dbname}")
    print(f"  Username           : {login_user} {user_note}")
    print(f"  Password           : {password}")
    print("=" * 70)
    print("  The password is not stored anywhere (not in the repo, not in .env).")
    print("  Re-running this script generates a NEW password and invalidates this one.")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    pwd = setup_mcp_reader()
    print(
        f"OK: role {ROLE_NAME} created/updated (LOGIN, CONNECTION LIMIT {CONNECTION_LIMIT}, statement_timeout={STATEMENT_TIMEOUT}, "
        f"default_transaction_read_only=on, explicit SELECT allowlist, not a member of analyst)"
    )
    print_connection_details(pwd)
