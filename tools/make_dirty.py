#!/usr/bin/env python3
"""Profile `dirty` (round 4, step 4b): the clean data plus injected defects, with a ground-truth table of every one of them.

    PYTHONPATH=src python tools/make_dirty.py                      # from the local clean database (scripts/local_pg.sh url) into norfingen_dirty
    PYTHONPATH=src python tools/make_dirty.py --seed 4242 --export norfingen_export_dirty.xlsx

What it does, in this order:
  1. refuses anything but a LOCAL Postgres (the source and the target; production and the API are never touched);
  2. (re)creates the database `norfingen_dirty` as a copy of the clean local database (CREATE DATABASE ... TEMPLATE);
  3. injects the defects below, ~1-2 % of the records of each area, every random choice from ONE local `random.Random(seed)` over candidates sorted by id, so
     the same clean database and seed give the same dirty one;
  4. records EVERY defect in the table `dq_ground_truth` (what, where, the original and the dirty value, how it can be found, severity);
  5. exports the same sheets as the clean export plus `dq_ground_truth` to an Excel file (and a CSV of the ground truth).

The clean database is not modified. The dirty one is NOT expected to pass tools/verify.py: that is the point, and `dq_ground_truth.invariant` says which check
each defect broke on the reference run (seed 4242 on the 2026-11-27 data; empty = no check of the clean suite catches it, only its `detection` rule). Defect families: master data (customers, suppliers), purchase documents, general ledger, sales invoices and hours.
"""

from __future__ import annotations

import argparse
import csv
import os
import random
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from norfingen.seed.workdays import is_working_day, next_working_day  # noqa: E402

DIRTY_DB = "norfingen_dirty"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")

# a believable mis-posting always lands in ANOTHER department than the right account (generators/dimensions.py ACCOUNT_DEPARTMENT), so the department rule finds it too
SWAP_ACCOUNTS = {6800: 7420, 7420: 6800, 6410: 6800, 6540: 6600, 6600: 6540, 7000: 6900, 6900: 7000, 7350: 7420, 7790: 7000, 6700: 6410}

# how many records each defect touches (moderate profile, ~1-2 % of the records of the area)
COUNTS = {
    "customer_name_typo": 4, "customer_name_case": 3, "customer_duplicate_card": 3, "customer_postal_code": 3, "customer_city_mismatch": 3,
    "customer_number_duplicate": 2,
    "supplier_name_case": 2, "supplier_postal_code": 1, "supplier_org_missing": 2, "supplier_org_invalid": 2, "supplier_city_mismatch": 1,
    "purchase_duplicate": 12, "purchase_due_before_invoice": 10, "purchase_short_payment": 10, "purchase_orphan_payment": 8, "purchase_total_mismatch": 8,
    "gl_miscoded_account": 30, "gl_missing_vat": 20, "gl_weekend_posting": 15, "gl_unbalanced_ore": 20, "gl_unbalanced_nok": 8, "gl_sign_flip": 6, "gl_empty_voucher": 5,
    "sales_due_before_invoice": 25, "sales_terms_missing": 15, "sales_duplicate_invoice": 12, "sales_wrong_customer": 10,
    "hours_unrealistic": 40, "hours_before_project": 40, "hours_weekend": 30,
}


# ───────────────────────────────────────────── pure helpers (unit-tested)

def is_local(url: str) -> bool:
    return (urlparse(url).hostname or "") in LOCAL_HOSTS


def typo(rng: random.Random, text: str) -> str:
    """A believable typing error: two neighbouring letters swapped, or one letter dropped (never the first character, never a space)."""
    positions = [i for i in range(1, len(text) - 1) if text[i].isalpha() and text[i + 1].isalpha() and text[i] != text[i + 1]]
    if not positions:
        return text + "."
    i = rng.choice(positions)
    return text[:i] + text[i + 1] + text[i] + text[i + 2:] if rng.random() < 0.6 else text[:i] + text[i + 1:]


def previous_saturday(day: date) -> date:
    """The Saturday on or before `day` (a Saturday stays a Saturday)."""
    return day - timedelta(days=(day.weekday() - 5) % 7)


def case_variant(rng: random.Random, name: str) -> str:
    return rng.choice([name.upper(), name.lower(), name + " ", name.replace(" ", "  ", 1)])


def pick(rng: random.Random, candidates: list, n: int, used: set | None = None) -> list:
    """n distinct candidates (by their first element when they are tuples), none already in `used`, chosen from the id-sorted list; `used` is extended."""
    pool = [c for c in sorted(candidates) if (c[0] if isinstance(c, tuple) else c) not in (used or set())]
    chosen = rng.sample(pool, min(n, len(pool)))
    if used is not None:
        used.update(c[0] if isinstance(c, tuple) else c for c in chosen)
    return chosen


# ───────────────────────────────────────────── ground truth

class Truth:
    """Collects the rows of dq_ground_truth; defect ids DQ0001... are handed out in injection order."""

    def __init__(self, cur) -> None:
        self.cur, self.n = cur, 0
        cur.execute("""DROP TABLE IF EXISTS dq_ground_truth;
            CREATE TABLE dq_ground_truth (
                defect_id      TEXT PRIMARY KEY,
                family         TEXT NOT NULL,
                defect_type    TEXT NOT NULL,
                table_name     TEXT NOT NULL,
                record_id      TEXT NOT NULL,
                field          TEXT,
                original_value TEXT,
                dirty_value    TEXT,
                description    TEXT NOT NULL,
                detection      TEXT NOT NULL,
                severity       TEXT NOT NULL,
                invariant      TEXT
            )""")

    def add(self, family, defect_type, table, record_id, field, original, dirty, description, detection, severity, invariant=None) -> None:
        self.n += 1
        self.cur.execute(
            "INSERT INTO dq_ground_truth VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (f"DQ{self.n:04d}", family, defect_type, table, str(record_id), field, None if original is None else str(original),
             None if dirty is None else str(dirty), description, detection, severity, invariant))


def try_update(cur, sql: str, params: tuple) -> bool:
    """Runs an UPDATE under a savepoint; False (and nothing changed) when a unique constraint refuses it."""
    cur.execute("SAVEPOINT dirty_try")
    try:
        cur.execute(sql, params)
        cur.execute("RELEASE SAVEPOINT dirty_try")
        return True
    except psycopg2.errors.UniqueViolation:
        cur.execute("ROLLBACK TO SAVEPOINT dirty_try")
        return False


def columns_of(cur, table: str, skip: tuple[str, ...] = ("id",)) -> list[str]:
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s AND table_schema = 'public' ORDER BY ordinal_position", (table,))
    return [c for (c,) in cur.fetchall() if c not in skip]


def copy_postings(cur, from_voucher: int, to_voucher: int, new_date: date, sign: int = 1) -> None:
    cur.execute(
        """INSERT INTO postings (voucher_id, date, description, account_number, amount, currency, vat_type_id, vat_amount, customer_id, supplier_id,
                                 employee_id, department_id, project_id)
           SELECT %s, %s, description, account_number, amount * %s, currency, vat_type_id, vat_amount * %s, customer_id, supplier_id,
                  employee_id, department_id, project_id FROM postings WHERE voucher_id = %s ORDER BY id""",
        (to_voucher, new_date, sign, sign, from_voucher))


def new_voucher(cur, day: date, description: str, voucher_type: str) -> int:
    cur.execute("INSERT INTO vouchers (date, description, voucher_type) VALUES (%s,%s,%s) RETURNING id", (day, description, voucher_type))
    return cur.fetchone()[0]


# ───────────────────────────────────────────── family 1: master data

def master_data(cur, rng: random.Random, truth: Truth) -> None:
    f = "master_data"
    cur.execute("SELECT id, name, organization_number, postal_code, email, customer_number, city FROM customers ORDER BY id")
    customers = cur.fetchall()
    used: set = set()

    for cid, name, *_ in pick(rng, [(c[0], c[1]) for c in customers], COUNTS["customer_name_typo"], used):
        dirty = typo(rng, name)
        cur.execute("UPDATE customers SET name = %s WHERE id = %s", (dirty, cid))
        truth.add(f, "name_typo", "customers", cid, "name", name, dirty, "Typing error in the customer name",
                  "fuzzy match of the name against the customer's other documents / the invoice voucher descriptions", "low")
    for cid, name in pick(rng, [(c[0], c[1]) for c in customers], COUNTS["customer_name_case"], used):
        dirty = case_variant(rng, name)
        cur.execute("UPDATE customers SET name = %s WHERE id = %s", (dirty, cid))
        truth.add(f, "name_case_or_spacing", "customers", cid, "name", name, dirty, "Upper/lower case, trailing or doubled space in the customer name",
                  "name <> TRIM(REGEXP_REPLACE(name, '\\s+', ' ', 'g')) or name = UPPER(name)", "low")
    for cid, name in pick(rng, [(c[0], c[1]) for c in customers], COUNTS["customer_duplicate_card"], used):
        cur.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM customers")
        new_id = cur.fetchone()[0]
        variant = name.replace(" AS", " A/S") if name.endswith(" AS") else typo(rng, name)
        cols = columns_of(cur, "customers", skip=("id",))
        select = ", ".join("%s" if c in ("name", "customer_number") else c for c in cols)
        cur.execute(f"INSERT INTO customers (id, {', '.join(cols)}) SELECT %s, {select} FROM customers WHERE id = %s",
                    (new_id, variant, f"K{new_id:02d}", cid))
        truth.add(f, "duplicate_customer_card", "customers", new_id, "name", name, variant,
                  f"A second customer card ({new_id}) for the same company as customer {cid}: the same city and postal code, a variant of the name, no transactions",
                  "same postal_code + city with a near-identical name (fuzzy match), one card without any orders", "medium")
    for cid, postal in pick(rng, [(c[0], c[3]) for c in customers if c[3]], COUNTS["customer_postal_code"], used):
        dirty = rng.choice(["12", "0AB1", "123456", "O150", "15 0"])
        cur.execute("UPDATE customers SET postal_code = %s WHERE id = %s", (dirty, cid))
        truth.add(f, "invalid_postal_code", "customers", cid, "postal_code", postal, dirty, "A postal code that is not four digits",
                  "postal_code !~ '^[0-9]{4}$'", "low")
    cities = sorted({c[6] for c in customers if c[6]})
    for cid, city in pick(rng, [(c[0], c[6]) for c in customers if c[6]], COUNTS["customer_city_mismatch"], used):
        dirty = rng.choice([x for x in cities if x != city])
        cur.execute("UPDATE customers SET city = %s WHERE id = %s", (dirty, cid))
        truth.add(f, "city_does_not_match_postal_code", "customers", cid, "city", city, dirty, "The city does not belong to the postal code",
                  "the (postal_code, city) pair differs from the one used by every other customer with that postal code / the postal register", "low")
    for cid, number in pick(rng, [(c[0], c[5]) for c in customers], COUNTS["customer_number_duplicate"], used):
        dirty = rng.choice([c[5] for c in customers if c[5] != number])
        cur.execute("UPDATE customers SET customer_number = %s WHERE id = %s", (dirty, cid))
        truth.add(f, "duplicate_customer_number", "customers", cid, "customer_number", number, dirty, "Two customers share one customer number",
                  "GROUP BY customer_number HAVING COUNT(*) > 1", "high")

    cur.execute("SELECT id, name, postal_code, organization_number, city FROM suppliers ORDER BY id")
    suppliers = cur.fetchall()
    used = set()
    for sid, name in pick(rng, [(s[0], s[1]) for s in suppliers], COUNTS["supplier_name_case"], used):
        dirty = case_variant(rng, name)
        cur.execute("UPDATE suppliers SET name = %s WHERE id = %s", (dirty, sid))
        truth.add(f, "name_case_or_spacing", "suppliers", sid, "name", name, dirty, "Upper/lower case, trailing or doubled space in the supplier name",
                  "name <> TRIM(REGEXP_REPLACE(name, '\\s+', ' ', 'g')) or name = UPPER(name)", "low")
    for sid, postal in pick(rng, [(s[0], s[2]) for s in suppliers if s[2]], COUNTS["supplier_postal_code"], used):
        dirty = "9"
        cur.execute("UPDATE suppliers SET postal_code = %s WHERE id = %s", (dirty, sid))
        truth.add(f, "invalid_postal_code", "suppliers", sid, "postal_code", postal, dirty, "A postal code that is not four digits",
                  "postal_code !~ '^[0-9]{4}$'", "low")
    for sid, org in pick(rng, [(s[0], s[3]) for s in suppliers if s[3]], COUNTS["supplier_org_missing"], used):
        cur.execute("UPDATE suppliers SET organization_number = NULL WHERE id = %s", (sid,))
        truth.add(f, "missing_organization_number", "suppliers", sid, "organization_number", org, None, "A supplier company without an organisation number",
                  "organization_number IS NULL AND NOT is_private_individual", "medium")
    for sid, org in pick(rng, [(s[0], s[3]) for s in suppliers if s[3]], COUNTS["supplier_org_invalid"], used):
        dirty = org[:-1] if rng.random() < 0.5 else org + "0"
        cur.execute("UPDATE suppliers SET organization_number = %s WHERE id = %s", (dirty, sid))
        truth.add(f, "invalid_organization_number", "suppliers", sid, "organization_number", org, dirty, "An organisation number that is not nine digits",
                  "organization_number !~ '^[0-9]{9}$'", "medium")
    supplier_cities = sorted({s[4] for s in suppliers if s[4]})
    for sid, city in pick(rng, [(s[0], s[4]) for s in suppliers if s[4]], COUNTS["supplier_city_mismatch"], used):
        dirty = rng.choice([x for x in supplier_cities if x != city])
        cur.execute("UPDATE suppliers SET city = %s WHERE id = %s", (dirty, sid))
        truth.add(f, "city_does_not_match_postal_code", "suppliers", sid, "city", city, dirty, "The city does not belong to the postal code",
                  "the (postal_code, city) pair differs from the postal register", "low")


# ───────────────────────────────────────────── family 2: purchase documents

def purchase_documents(cur, rng: random.Random, truth: Truth) -> None:
    f = "purchase_documents"
    cols = columns_of(cur, "supplier_invoices", skip=("id",))
    cur.execute("""SELECT si.id, si.invoice_number, si.invoice_date, s.name, si.amount_currency
                   FROM supplier_invoices si JOIN suppliers s ON s.id = si.supplier_id
                   WHERE si.status = 'PAID' AND si.invoice_date < DATE '2026-09-01' ORDER BY si.id""")
    candidates = cur.fetchall()
    used: set = set()
    made = 0
    for inv_id, number, inv_date, supplier, amount in pick(rng, [(c[0], *c[1:]) for c in candidates], COUNTS["purchase_duplicate"] * 3, used):
        if made >= COUNTS["purchase_duplicate"]:
            break
        index = made
        cur.execute("SELECT id FROM vouchers WHERE description = %s AND voucher_type = 'INCOMING_INVOICE'", (f"{number} — {supplier}",))
        original = cur.fetchone()
        cur.execute("SELECT id, date, voucher_id, amount FROM bank_transactions WHERE supplier_invoice_id = %s AND transaction_type = 'OUTGOING'", (inv_id,))
        payment = cur.fetchone()
        if original is None or payment is None:
            continue
        made += 1
        new_number = f"{number}-K"
        select = ", ".join("%s" if c == "invoice_number" else ("'UNPAID'" if c == "status" else c) for c in cols)
        cur.execute(f"INSERT INTO supplier_invoices ({', '.join(cols)}) SELECT {select} FROM supplier_invoices WHERE id = %s RETURNING id", (new_number, inv_id))
        new_id = cur.fetchone()[0]
        voucher = new_voucher(cur, inv_date, f"{new_number} — {supplier}", "INCOMING_INVOICE")
        copy_postings(cur, original[0], voucher, inv_date)
        kind = ("storno", "open", "paid_twice")[index % 3]
        if kind == "storno":
            day = next_working_day(inv_date + timedelta(days=14))
            storno = new_voucher(cur, day, f"Storno {new_number} — {supplier}", "INCOMING_INVOICE")
            copy_postings(cur, voucher, storno, day, sign=-1)
            note = "the duplicate was booked and later reversed by a storno voucher, but the document stays UNPAID"
        elif kind == "paid_twice":
            pay_day = next_working_day(payment[1] + timedelta(days=3))
            pay_voucher = new_voucher(cur, pay_day, f"Utbetaling {new_number}", "BANK")
            copy_postings(cur, payment[2], pay_voucher, pay_day)
            bank_cols = columns_of(cur, "bank_transactions", skip=("id",))
            replaced = {"date": pay_day, "description": f"Utbetaling {new_number}", "supplier_invoice_id": new_id, "voucher_id": pay_voucher}
            select = ", ".join("%s" if c in replaced else c for c in bank_cols)
            cur.execute(f"INSERT INTO bank_transactions ({', '.join(bank_cols)}) SELECT {select} FROM bank_transactions WHERE id = %s",
                        [replaced[c] for c in bank_cols if c in replaced] + [payment[0]])
            cur.execute("UPDATE supplier_invoices SET status = 'PAID' WHERE id = %s", (new_id,))
            note = "the duplicate was PAID as well: the supplier was paid twice"
        else:
            note = "the duplicate is booked and still open (a second liability for the same invoice)"
        truth.add(f, f"duplicate_supplier_invoice_{kind}", "supplier_invoices", new_id, "invoice_number", number, new_number,
                  f"A duplicate of purchase invoice {number} ({amount} NOK) with the number {new_number}; {note}",
                  "same supplier_id + invoice_date + amount_currency on more than one invoice_number", "high", "T6, T8, T12, T24")

    cur.execute("SELECT id, invoice_date, payment_due_date FROM supplier_invoices WHERE payment_due_date IS NOT NULL ORDER BY id")
    rows = cur.fetchall()
    for inv_id, inv_date, due in pick(rng, rows, COUNTS["purchase_due_before_invoice"], used):
        dirty = inv_date - timedelta(days=rng.randint(3, 20))
        cur.execute("UPDATE supplier_invoices SET payment_due_date = %s WHERE id = %s", (dirty, inv_id))
        truth.add(f, "due_date_before_invoice_date", "supplier_invoices", inv_id, "payment_due_date", due, dirty, "A payment due date before the invoice date",
                  "payment_due_date < invoice_date", "medium")

    cur.execute("SELECT id, supplier_invoice_id, amount FROM bank_transactions WHERE transaction_type = 'OUTGOING' AND supplier_invoice_id IS NOT NULL ORDER BY id")
    payments = [p for p in cur.fetchall() if p[1] not in used]
    for pid, inv_id, amount in pick(rng, payments, COUNTS["purchase_short_payment"], used):
        dirty = (Decimal(amount) * Decimal(str(round(1 - rng.uniform(0.01, 0.15), 4)))).quantize(Decimal("0.01"))
        cur.execute("UPDATE bank_transactions SET amount = %s WHERE id = %s", (dirty, pid))
        truth.add(f, "payment_differs_from_invoice", "bank_transactions", pid, "amount", amount, dirty,
                  "The bank payment is smaller than the invoice it settles (the voucher still clears the whole invoice)",
                  "bank_transactions.amount <> supplier_invoices.amount_currency for a PAID invoice (not a foreign-currency one)", "high", "T31")
    payments = [p for p in payments if p[0] not in used]
    for pid, inv_id, amount in pick(rng, payments, COUNTS["purchase_orphan_payment"], used):
        cur.execute("UPDATE bank_transactions SET supplier_invoice_id = NULL WHERE id = %s", (pid,))
        truth.add(f, "payment_without_invoice", "bank_transactions", pid, "supplier_invoice_id", inv_id, None,
                  "An outgoing bank payment that is no longer linked to its purchase invoice", "OUTGOING bank row with no supplier_invoice_id / cogs_payable_id / salary / VAT link", "medium")
    cur.execute("SELECT id, amount_excluding_vat_currency FROM supplier_invoices WHERE amount_excluding_vat_currency IS NOT NULL ORDER BY id")
    for inv_id, net in pick(rng, cur.fetchall(), COUNTS["purchase_total_mismatch"], used):
        dirty = (Decimal(net) + Decimal(rng.choice([50, 125, 300, 500]))).quantize(Decimal("0.01"))
        cur.execute("UPDATE supplier_invoices SET amount_excluding_vat_currency = %s WHERE id = %s", (dirty, inv_id))
        truth.add(f, "net_plus_vat_not_gross", "supplier_invoices", inv_id, "amount_excluding_vat_currency", net, dirty,
                  "Net amount + VAT does not add up to the gross amount", "ABS(amount_excluding_vat_currency + vat_amount_currency - amount_currency) > 0.01", "medium")


# ───────────────────────────────────────────── family 3: general ledger

def general_ledger(cur, rng: random.Random, truth: Truth) -> None:
    f = "general_ledger"
    used_vouchers: set = set()

    cur.execute("""SELECT p.id, p.voucher_id, p.account_number FROM postings p JOIN vouchers v ON v.id = p.voucher_id
                   WHERE p.account_number = ANY(%s) AND v.voucher_type IN ('OPERATING_COST', 'INCOMING_INVOICE') ORDER BY p.id""", (list(SWAP_ACCOUNTS),))
    done = 0
    for pid, vid, account in pick(rng, [(p[0], p[1], p[2]) for p in cur.fetchall()], COUNTS["gl_miscoded_account"] * 3, None):
        if done >= COUNTS["gl_miscoded_account"]:
            break
        if vid in used_vouchers or not try_update(cur, "UPDATE postings SET account_number = %s WHERE id = %s", (SWAP_ACCOUNTS[account], pid)):
            continue
        used_vouchers.add(vid)
        done += 1
        truth.add(f, "miscoded_account", "postings", pid, "account_number", account, SWAP_ACCOUNTS[account],
                  f"A cost line booked to {SWAP_ACCOUNTS[account]} instead of {account} (the department still follows the original account)",
                  "department_id <> the account's department rule (generators/dimensions.py ACCOUNT_DEPARTMENT); the voucher description names the cost", "medium")

    cur.execute("""SELECT p.id, p.voucher_id, p.vat_type_id, p.vat_amount FROM postings p
                   WHERE p.vat_type_id IS NOT NULL AND p.account_number BETWEEN 4000 AND 7999 ORDER BY p.id""")
    for pid, vid, vat_type, vat in [r for r in pick(rng, cur.fetchall(), COUNTS["gl_missing_vat"] * 2, None) if r[1] not in used_vouchers][:COUNTS["gl_missing_vat"]]:
        used_vouchers.add(vid)
        cur.execute("UPDATE postings SET vat_type_id = NULL, vat_amount = NULL WHERE id = %s", (pid,))
        truth.add(f, "missing_vat_code", "postings", pid, "vat_type_id", vat_type, None, f"A cost line that lost its VAT code ({vat} NOK of VAT on the voucher)",
                  "an expense posting with a 2710 line in the same voucher but vat_type_id IS NULL", "medium", "T6, T14")

    cur.execute("""SELECT id, date FROM vouchers WHERE voucher_type = 'OPERATING_COST' AND EXTRACT(ISODOW FROM date) < 6
                   AND id NOT IN (SELECT voucher_id FROM cogs_payables) ORDER BY id""")
    done = 0
    for vid, day in pick(rng, [(r[0], r[1]) for r in cur.fetchall()], COUNTS["gl_weekend_posting"] * 3, None):
        if done >= COUNTS["gl_weekend_posting"]:
            break
        if vid in used_vouchers:
            continue
        saturday = previous_saturday(day)
        if not try_update(cur, "UPDATE vouchers SET date = %s WHERE id = %s", (saturday, vid)):
            continue
        cur.execute("UPDATE postings SET date = %s WHERE voucher_id = %s", (saturday, vid))
        used_vouchers.add(vid)
        done += 1
        truth.add(f, "weekend_posting", "vouchers", vid, "date", day, saturday, "An operating-cost voucher dated on a Saturday",
                  "EXTRACT(ISODOW FROM date) IN (6, 7) on a voucher type that is booked on working days", "low")

    cur.execute("""SELECT v.id, MAX(p.id), COUNT(*) FROM vouchers v JOIN postings p ON p.voucher_id = v.id
                   WHERE v.voucher_type IN ('OPERATING_COST', 'INCOMING_INVOICE', 'BANK') GROUP BY v.id HAVING COUNT(*) >= 2 ORDER BY v.id""")
    voucher_rows = [r for r in cur.fetchall() if r[0] not in used_vouchers]

    def unbalance(count, make_delta, defect_type, description, severity):
        for vid, last_posting, _ in pick(rng, voucher_rows, count, used_vouchers):
            cur.execute("SELECT amount FROM postings WHERE id = %s", (last_posting,))
            amount = cur.fetchone()[0]
            delta = make_delta()
            if not try_update(cur, "UPDATE postings SET amount = amount + %s WHERE id = %s", (delta, last_posting)):
                continue
            truth.add(f, defect_type, "postings", last_posting, "amount", amount, Decimal(amount) + delta, f"{description} (voucher {vid}, off by {delta} NOK)",
                      "SUM(amount) <> 0 per voucher", severity, "T1, T2, Q2")

    unbalance(COUNTS["gl_unbalanced_ore"], lambda: Decimal(rng.choice([-1, 1]) * rng.randint(1, 5)) / 100, "unbalanced_ore_rounding",
              "A voucher that does not balance by a few øre (a rounding difference)", "low")
    unbalance(COUNTS["gl_unbalanced_nok"], lambda: Decimal(rng.randint(1, 250)), "unbalanced_voucher", "A voucher that does not balance by whole kroner", "high")

    cur.execute("""SELECT p.id, p.voucher_id, p.amount FROM postings p WHERE p.account_number = 2710 ORDER BY p.id""")
    for pid, vid, amount in [r for r in pick(rng, cur.fetchall(), COUNTS["gl_sign_flip"] * 2, None) if r[1] not in used_vouchers][:COUNTS["gl_sign_flip"]]:
        used_vouchers.add(vid)
        cur.execute("UPDATE postings SET amount = -amount WHERE id = %s", (pid,))
        truth.add(f, "sign_flipped", "postings", pid, "amount", amount, -Decimal(amount), "An input-VAT line posted on the wrong side (debit instead of credit or the opposite)",
                  "SUM(amount) <> 0 per voucher, the imbalance is twice the VAT amount", "high", "T1, T2, Q2")

    for _ in range(COUNTS["gl_empty_voucher"]):
        day = date(2025, 1, 1) + timedelta(days=rng.randint(0, 330))
        day = day if is_working_day(day) else next_working_day(day)
        vid = new_voucher(cur, day, f"Korreksjon {day.isoformat()} (ingen linjer) {rng.randint(100, 999)}", "MANUAL")
        truth.add(f, "voucher_without_lines", "vouchers", vid, None, None, None, "A manual voucher that has no posting lines at all", "voucher with no rows in postings", "medium", "Q1")


# ───────────────────────────────────────────── family 4: sales invoices and hours

def sales_and_hours(cur, rng: random.Random, truth: Truth) -> None:
    f = "sales_and_hours"
    cur.execute("SELECT id, invoices_due_in FROM orders WHERE invoices_due_in IS NOT NULL ORDER BY id")
    orders = cur.fetchall()
    used: set = set()
    for oid, due in pick(rng, orders, COUNTS["sales_due_before_invoice"], used):
        dirty = -rng.randint(1, 10)
        cur.execute("UPDATE orders SET invoices_due_in = %s WHERE id = %s", (dirty, oid))
        truth.add(f, "due_before_invoice_date", "orders", oid, "invoices_due_in", due, dirty, "A negative payment term: the due date lies before the invoice date",
                  "invoices_due_in < 0", "medium", "T32")
    for oid, due in pick(rng, orders, COUNTS["sales_terms_missing"], used):
        cur.execute("UPDATE orders SET invoices_due_in = NULL, invoices_due_in_type = NULL WHERE id = %s", (oid,))
        truth.add(f, "missing_payment_terms", "orders", oid, "invoices_due_in", due, None, "An invoice without payment terms (no due date can be derived)",
                  "invoices_due_in IS NULL", "medium")

    cols = columns_of(cur, "orders", skip=("id",))
    line_cols = columns_of(cur, "order_lines", skip=("id", "order_id"))
    cur.execute("""SELECT o.id, o.customer_id, o.order_date, o.invoice_date, c.customer_number, c.name FROM orders o JOIN customers c ON c.id = o.customer_id
                   WHERE o.status = 'PAID' AND o.invoice_date < DATE '2026-09-01' AND o.id <= (SELECT MAX(id) FROM orders) ORDER BY o.id""")
    candidates = [r for r in cur.fetchall() if r[0] not in used]
    done = 0
    for oid, customer, order_date, invoice_date, number, name in pick(rng, [(c[0], *c[1:]) for c in candidates], COUNTS["sales_duplicate_invoice"] * 3, None):
        if done >= COUNTS["sales_duplicate_invoice"]:
            break
        cur.execute("SELECT id FROM vouchers WHERE description = %s AND voucher_type = 'OUTGOING_INVOICE'", (f"Faktura {number} {invoice_date.isoformat()} — {name}",))
        original = cur.fetchone()
        new_order_date, new_invoice_date = order_date + timedelta(days=1), invoice_date + timedelta(days=1)
        cur.execute("SELECT 1 FROM orders WHERE customer_id = %s AND order_date = %s", (customer, new_order_date))
        if original is None or cur.fetchone() is not None:
            continue
        replaced = {"order_date": new_order_date, "invoice_date": new_invoice_date, "delivery_date": new_invoice_date}
        select = ", ".join("%s" if c in replaced else ("'OPEN'" if c == "status" else c) for c in cols)
        cur.execute(f"INSERT INTO orders ({', '.join(cols)}) SELECT {select} FROM orders WHERE id = %s RETURNING id",
                    [replaced[c] for c in cols if c in replaced] + [oid])
        new_id = cur.fetchone()[0]
        cur.execute(f"INSERT INTO order_lines (order_id, {', '.join(line_cols)}) SELECT %s, {', '.join(line_cols)} FROM order_lines WHERE order_id = %s", (new_id, oid))
        voucher = new_voucher(cur, new_invoice_date, f"Faktura {number} {new_invoice_date.isoformat()} — {name}", "OUTGOING_INVOICE")
        copy_postings(cur, original[0], voucher, new_invoice_date)
        done += 1
        truth.add(f, "duplicate_sales_invoice", "orders", new_id, "invoice_date", invoice_date, new_invoice_date,
                  f"Order {oid} was invoiced a second time one day later (same customer, same lines, never paid and never credited)",
                  "same customer_id + the same order lines on two invoices a day apart", "high", "T19, T24, T26, REG_A, REG_B")

    cur.execute("SELECT id FROM customers WHERE id <= 50 ORDER BY id")
    customer_ids = [c for (c,) in cur.fetchall()]
    cur.execute("""SELECT p.id, p.customer_id FROM postings p JOIN vouchers v ON v.id = p.voucher_id
                   WHERE p.account_number = 1500 AND v.voucher_type = 'OUTGOING_INVOICE' AND p.customer_id IS NOT NULL ORDER BY p.id""")
    for pid, customer in pick(rng, cur.fetchall(), COUNTS["sales_wrong_customer"], None):
        dirty = rng.choice([c for c in customer_ids if c != customer])
        if not try_update(cur, "UPDATE postings SET customer_id = %s WHERE id = %s", (dirty, pid)):
            continue
        truth.add(f, "receivable_on_wrong_customer", "postings", pid, "customer_id", customer, dirty, "The receivable line of an invoice voucher carries another customer than the invoice",
                  "the 1500 posting's customer_id <> the customer in the voucher description / orders.customer_id", "high", "T38")

    cur.execute("SELECT id, hours FROM hour_entries WHERE hours BETWEEN 1 AND 8 ORDER BY id")
    for hid, hours in pick(rng, cur.fetchall(), COUNTS["hours_unrealistic"], None):
        dirty = Decimal(str(rng.choice([12.5, 14.0, 16.5, 18.0, 24.0])))
        cur.execute("UPDATE hour_entries SET hours = %s WHERE id = %s", (dirty, hid))
        truth.add(f, "unrealistic_hours", "hour_entries", hid, "hours", hours, dirty, "More hours booked on one day than a person can work",
                  "hours > 12 on one entry, or SUM(hours) per employee and day > 12", "medium")

    cur.execute("SELECT id, start_date FROM projects ORDER BY id")
    projects = cur.fetchall()
    cur.execute("SELECT id, date, project_id FROM hour_entries WHERE project_id IS NOT NULL AND date < DATE '2025-01-01' ORDER BY id")
    done = 0
    for hid, day, project in pick(rng, cur.fetchall(), COUNTS["hours_before_project"] * 3, None):
        if done >= COUNTS["hours_before_project"]:
            break
        later = [p for p, start in projects if start > day]
        if not later:
            continue
        dirty = rng.choice(later)
        if not try_update(cur, "UPDATE hour_entries SET project_id = %s WHERE id = %s", (dirty, hid)):
            continue
        done += 1
        truth.add(f, "hours_before_project_start", "hour_entries", hid, "project_id", project, dirty, f"Hours booked on project {dirty} before the project had started",
                  "hour_entries.date < projects.start_date", "medium")

    cur.execute("SELECT id, date FROM hour_entries WHERE EXTRACT(ISODOW FROM date) < 6 AND activity_type IN ('BILLABLE', 'CONTRACT', 'INTERNAL') ORDER BY id")
    done = 0
    for hid, day in pick(rng, cur.fetchall(), COUNTS["hours_weekend"] * 3, None):
        if done >= COUNTS["hours_weekend"]:
            break
        saturday = previous_saturday(day)
        if not try_update(cur, "UPDATE hour_entries SET date = %s WHERE id = %s", (saturday, hid)):
            continue
        done += 1
        truth.add(f, "hours_on_weekend", "hour_entries", hid, "date", day, saturday, "Hours logged on a Saturday", "EXTRACT(ISODOW FROM date) IN (6, 7)", "low")


# ───────────────────────────────────────────── database and export

def admin_url(url: str, database: str) -> str:
    parts = urlparse(url)
    return urlunparse(parts._replace(path=f"/{database}"))


def recreate_database(source_url: str, target: str) -> str:
    source = urlparse(source_url).path.lstrip("/")
    if source == target:
        raise SystemExit("refusing: the source and the target database are the same")
    admin = psycopg2.connect(admin_url(source_url, "postgres"))
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()", (target,))
        cur.execute(f'DROP DATABASE IF EXISTS "{target}"')
        cur.execute(f'CREATE DATABASE "{target}" TEMPLATE "{source}"')
    admin.close()
    return admin_url(source_url, target)


def inject(conn, seed: int) -> Truth:
    rng = random.Random(seed)
    cur = conn.cursor()
    truth = Truth(cur)
    master_data(cur, rng, truth)
    purchase_documents(cur, rng, truth)
    general_ledger(cur, rng, truth)
    sales_and_hours(cur, rng, truth)
    conn.commit()
    return truth


def excel_cell(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (int, float, date)):
        return value
    return str(value)


def export(conn, workbook_path: Path) -> None:
    import openpyxl

    from export_queries import QUERIES

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    cur = conn.cursor()
    sheets = {**QUERIES, "dq_ground_truth": "SELECT * FROM dq_ground_truth ORDER BY defect_id"}
    for name, sql in sheets.items():
        cur.execute(sql)
        ws = wb.create_sheet(name)
        ws.append([d[0] for d in cur.description])
        for row in cur.fetchall():
            ws.append([excel_cell(v) for v in row])
        print(f"  sheet {name}: {ws.max_row - 1} rows")
    wb.save(workbook_path)
    cur.execute("SELECT * FROM dq_ground_truth ORDER BY defect_id")
    with workbook_path.with_name("norfingen_dq_ground_truth.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([d[0] for d in cur.description])
        writer.writerows(cur.fetchall())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-url", default=os.environ.get("DIRTY_SOURCE_URL") or subprocess.check_output([str(ROOT / "scripts" / "local_pg.sh"), "url"]).decode().strip(),
                        help="the clean LOCAL database (default: scripts/local_pg.sh url)")
    parser.add_argument("--seed", type=int, default=4242)
    parser.add_argument("--export", default=str(ROOT / "norfingen_export_dirty.xlsx"), help="Excel file ('' = no export)")
    args = parser.parse_args()
    if not is_local(args.source_url):
        print("refusing: the source database is not local (production and the API are never touched)", file=sys.stderr)
        return 2
    url = recreate_database(args.source_url, DIRTY_DB)
    if not is_local(url):
        return 2
    conn = psycopg2.connect(url)
    truth = inject(conn, args.seed)
    cur = conn.cursor()
    cur.execute("SELECT family, COUNT(*) FROM dq_ground_truth GROUP BY 1 ORDER BY 1")
    for family, count in cur.fetchall():
        print(f"  {family:20} {count:4}")
    print(f"{truth.n} defects in {DIRTY_DB} (seed {args.seed})")
    if args.export:
        export(conn, Path(args.export))
        print(f"export -> {args.export}")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
