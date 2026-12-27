#!/usr/bin/env python3
"""NorFinGen verification: run it after EVERY regeneration (and any time you want to know that the data is sane).

Prints PASS/FAIL for every invariant of the ledger and for the data-quality fields a real ERP quality check looks at, and
writes the result to docs/verify_<date of the newest data>.md.

What it checks
  * all of tests/gl_checks.sql (T1..T29 + the REG_* regression pins): every voucher balances, account 3000 = sales invoices
    without VAT, the VAT sheet = accounts 2700/2710/2740, 2400 = unpaid purchase invoices + COGS payables, 1500 = open and
    overdue invoices, the bank (1910) never below zero, loan, write-offs, invoice status ...
  * Q1..Q5, the quality fields of an ERP data-quality report: vouchers without lines, unbalanced vouchers (count AND sum),
    invoices without lines, PL_miesiecznie (v_pl_monthly) = the general ledger in every month, account 3000 in total.

Round 5 added two layers on top (the report groups the results by layer):
  * layer 1 - ledger integrity (FAIL, exit code 1): everything above, plus Q6 (no posting without a voucher).
  * layer 2 - consistency between tables (FAIL, exit code 1): every active employee has hours and a payslip in every month of the
    employment, no hours / payslips outside the employment window, no invoices or hours after a customer's churn_date, the projects
    of a churned customer are CLOSED, no hours after a project's end_date, payslips reconcile with accounts 5000 / 2940 per year,
    v_headcount_monthly = the count from employments.
  * layer 3 - realism (WARN, never changes the exit code): utilisation, EBIT margin, hours per FTE, AGA, feriepenger, OTP, churn per
    segment, revenue per FTE, the share of account 4292, write-offs, duplicated names ("X | X").
"The newest data" for these checks is MAX(vouchers.date); the current month counts as an ordinary month.

READ-ONLY by construction: the session is `readonly=True`, nothing is created or written, so it can be pointed at the
production database as well as at a local one. The database comes from DATABASE_URL or from .env; the address itself is never
printed or written to the report (only "local" / "remote").

    python tools/verify.py                 # prints the table, writes docs/verify_<date>.md, exit code 1 if anything fails
    python tools/verify.py --no-report     # only print
    python tools/verify.py --out /tmp      # write the report elsewhere
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

import psycopg2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from export_queries import QUERIES  # noqa: E402
from run_gl_checks import _statements, _strip_order_by  # noqa: E402

# The export queries the SQL in gl_checks.sql was written against (table name -> export sheet).
EXPORT_TABLES = {
    "gl": "Postingi_GL",
    "sales": "Faktury_sprzedazy",
    "purch": "Faktury_zakupu",
    "cogs": "Zobowiazania_COGS",
    "vat": "Rozliczenia_MVA",
    "pay": "Payroll_per_pracownik",
    "bs": "Bilans_miesiecznie",
    "credits": "Noty_kredytowe",
    "receipts": "Platnosci_klientow",
}

# Data-quality checks beyond gl_checks.sql: (id, description, SQL returning the VIOLATIONS; no rows = PASS)
EXTRA_CHECKS: list[tuple[str, str, str]] = [
    ("Q1", "no voucher without lines",
     """SELECT 'Q1', v.id AS voucher_id FROM vouchers v LEFT JOIN postings p ON p.voucher_id = v.id
        WHERE p.id IS NULL"""),
    ("Q2", "no unbalanced voucher (count and sum of the imbalance both 0)",
     """SELECT 'Q2', voucher_id, ROUND(SUM(amount), 2) AS imbalance FROM postings
        GROUP BY voucher_id HAVING ABS(SUM(amount)) >= 0.005"""),
    ("Q3", "no sales invoice (order) without lines",
     """SELECT 'Q3', o.id AS order_id FROM orders o LEFT JOIN order_lines ol ON ol.order_id = o.id
        WHERE ol.id IS NULL"""),
    ("Q4", "PL_miesiecznie (v_pl_monthly) = the general ledger in every month: labour 5xxx, operating 6xxx-7xxx, COGS 4xxx",
     """WITH g AS (
            SELECT TO_CHAR(v.date, 'YYYY-MM') AS month,
                   COALESCE(SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 5000 AND 5999), 0) AS labor,
                   COALESCE(SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 6000 AND 7999), 0) AS opex,
                   COALESCE(SUM(p.amount) FILTER (WHERE p.account_number BETWEEN 4000 AND 4999), 0) AS cogs
            FROM vouchers v JOIN postings p ON p.voucher_id = v.id GROUP BY 1)
        SELECT 'Q4', pl.month, pl.labor_cost, g.labor, pl.operating_cost, g.opex, pl.cogs, g.cogs
        FROM v_pl_monthly pl LEFT JOIN g ON g.month = pl.month
        WHERE g.month IS NULL
           OR ABS(pl.labor_cost - ROUND(g.labor, 2)) > 0.02
           OR ABS(pl.operating_cost - ROUND(g.opex, 2)) > 0.02
           OR ABS(pl.cogs - ROUND(g.cogs, 2)) > 0.02"""),
    ("Q5", "account 3000 in total = sales invoices without VAT minus credit notes (to the cent)",
     """SELECT 'Q5', ROUND(-gl_total, 2) AS gl_3000, ROUND(sales_total, 2) AS invoices_minus_credit_notes
        FROM (SELECT (SELECT COALESCE(SUM(p.amount), 0) FROM postings p WHERE p.account_number = 3000) AS gl_total,
                     (SELECT COALESCE(SUM(amount_excluding_vat_currency), 0) FROM order_lines)
                     - (SELECT COALESCE(SUM(net_amount), 0) FROM credit_notes) AS sales_total) x
        WHERE ABS(-gl_total - sales_total) > 0.05"""),
]

EXTRA_CHECKS.append(
    ("Q6", "no posting without a voucher",
     """SELECT 'Q6', p.id AS posting_id FROM postings p LEFT JOIN vouchers v ON v.id = p.voucher_id WHERE v.id IS NULL"""))

# Months of employment per employee, up to the newest data. Shared by several layer 2 checks. DATE_TRUNC on ::timestamp (not timestamptz) so
# generate_series never shifts across a DST change.
_EMP_MONTHS = """WITH asof AS (SELECT MAX(date) AS d FROM vouchers),
em AS (
    SELECT e.id AS emp, e.employee_number AS num, g::date AS month_start
    FROM employees e
    JOIN employments m ON m.employee_id = e.id
    CROSS JOIN asof
    CROSS JOIN LATERAL generate_series(DATE_TRUNC('month', m.start_date::timestamp),
                                       DATE_TRUNC('month', LEAST(COALESCE(m.end_date, asof.d), asof.d)::timestamp), INTERVAL '1 month') AS g
)"""

# Layer 2: consistency between tables. Each SQL returns the VIOLATIONS (no rows = PASS).
LAYER2_CHECKS: list[tuple[str, str, str]] = [
    ("L2-01", "every employee has hours in every month of the employment (rows = employees with months without any hours)",
     _EMP_MONTHS + """
        SELECT 'L2-01', num, COUNT(*) AS months_without_hours, MIN(TO_CHAR(month_start, 'YYYY-MM')) AS first_month
        FROM em
        WHERE NOT EXISTS (SELECT 1 FROM hour_entries h WHERE h.employee_id = em.emp
                          AND h.date >= em.month_start AND h.date < em.month_start + INTERVAL '1 month')
        GROUP BY num ORDER BY num"""),
    ("L2-02", "every employee has a payslip in every month of the employment that has a payroll run",
     _EMP_MONTHS + """
        SELECT 'L2-02', num, COUNT(*) AS months_without_payslip, MIN(TO_CHAR(month_start, 'YYYY-MM')) AS first_month
        FROM em
        JOIN salary_transactions st ON st.year = EXTRACT(YEAR FROM em.month_start)::int AND st.month = EXTRACT(MONTH FROM em.month_start)::int
        WHERE NOT EXISTS (SELECT 1 FROM payslips ps WHERE ps.transaction_id = st.id AND ps.employee_id = em.emp)
        GROUP BY num ORDER BY num"""),
    ("L2-03", "no hours before the employment start or after its end",
     """SELECT 'L2-03', e.employee_number, COUNT(*) AS rows_outside, MIN(h.date), MAX(h.date)
        FROM hour_entries h JOIN employments m ON m.employee_id = h.employee_id JOIN employees e ON e.id = h.employee_id
        WHERE h.date < m.start_date OR h.date > COALESCE(m.end_date, DATE '9999-12-31')
        GROUP BY e.employee_number ORDER BY 2"""),
    ("L2-04", "no payslip before the employment start or after its end",
     """SELECT 'L2-04', e.employee_number, COUNT(*) AS payslips_outside, MIN(st.date), MAX(st.date)
        FROM payslips ps JOIN salary_transactions st ON st.id = ps.transaction_id
        JOIN employments m ON m.employee_id = ps.employee_id JOIN employees e ON e.id = ps.employee_id
        WHERE DATE_TRUNC('month', st.date) < DATE_TRUNC('month', m.start_date)
           OR DATE_TRUNC('month', st.date) > DATE_TRUNC('month', COALESCE(m.end_date, DATE '9999-12-31'))
        GROUP BY e.employee_number ORDER BY 2"""),
    ("L2-05", "no sales invoice dated after the customer's churn_date",
     """SELECT 'L2-05', c.id, c.name, c.churn_date, COUNT(*) AS invoices_after_churn
        FROM orders o JOIN customers c ON c.id = o.customer_id
        WHERE c.churn_date IS NOT NULL AND COALESCE(o.invoice_date, o.order_date) > c.churn_date
        GROUP BY c.id, c.name, c.churn_date ORDER BY c.id"""),
    ("L2-06", "no hours on a churned customer's project after the churn_date",
     """SELECT 'L2-06', p.number, c.churn_date, COUNT(*) AS hour_rows_after_churn
        FROM hour_entries h JOIN projects p ON p.id = h.project_id JOIN customers c ON c.id = p.customer_id
        WHERE c.churn_date IS NOT NULL AND h.date > c.churn_date
        GROUP BY p.number, c.churn_date ORDER BY p.number"""),
    ("L2-07", "the project of a churned customer is CLOSED with end_date <= churn_date",
     """SELECT 'L2-07', p.number, c.churn_date, p.status, p.end_date
        FROM projects p JOIN customers c ON c.id = p.customer_id
        WHERE c.churn_date IS NOT NULL AND c.churn_date <= (SELECT MAX(date) FROM vouchers)
          AND (p.status <> 'CLOSED' OR p.end_date IS NULL OR p.end_date > c.churn_date)
        ORDER BY p.number"""),
    ("L2-08", "no hours on a project after the project's end_date",
     """SELECT 'L2-08', p.number, p.end_date, COUNT(*) AS hour_rows_after_end
        FROM hour_entries h JOIN projects p ON p.id = h.project_id
        WHERE p.end_date IS NOT NULL AND h.date > p.end_date
        GROUP BY p.number, p.end_date ORDER BY p.number"""),
    ("L2-09", "payslips reconcile with the ledger per year: wage type 100 = account 5000, wage type 260 (feriepenger paid in June) = debits on 2940 (+-2 NOK rounding)",
     """WITH pay AS (
            SELECT EXTRACT(YEAR FROM st.date)::int AS y,
                   COALESCE(SUM(ss.amount) FILTER (WHERE ss.wage_type_id = 100), 0) AS w100,
                   COALESCE(SUM(ss.amount) FILTER (WHERE ss.wage_type_id = 260), 0) AS w260
            FROM salary_specifications ss JOIN payslips ps ON ps.id = ss.payslip_id
            JOIN salary_transactions st ON st.id = ps.transaction_id GROUP BY 1),
        gl AS (
            SELECT EXTRACT(YEAR FROM v.date)::int AS y,
                   COALESCE(SUM(p.amount) FILTER (WHERE p.account_number = 5000), 0) AS a5000,
                   COALESCE(SUM(p.amount) FILTER (WHERE p.account_number = 2940 AND p.amount > 0), 0) AS d2940
            FROM postings p JOIN vouchers v ON v.id = p.voucher_id GROUP BY 1)
        SELECT 'L2-09', COALESCE(pay.y, gl.y) AS year, pay.w100, gl.a5000, pay.w260, gl.d2940
        FROM pay FULL JOIN gl ON gl.y = pay.y
        WHERE ABS(COALESCE(pay.w100, 0) - COALESCE(gl.a5000, 0)) > 2 OR ABS(COALESCE(pay.w260, 0) - COALESCE(gl.d2940, 0)) > 2
        ORDER BY 2"""),
    ("L2-10", "v_headcount_monthly = the number of employments overlapping the month",
     """WITH asof AS (SELECT MAX(date) AS d FROM vouchers),
        months AS (SELECT g::date AS ms FROM asof,
                   generate_series(TIMESTAMP '2019-01-01', DATE_TRUNC('month', asof.d::timestamp), INTERVAL '1 month') g),
        expected AS (SELECT ms, (SELECT COUNT(*) FROM employments m
                                 WHERE m.start_date < ms + INTERVAL '1 month' AND COALESCE(m.end_date, DATE '9999-12-31') >= ms) AS n
                     FROM months)
        SELECT 'L2-10', TO_CHAR(ms, 'YYYY-MM') AS month, expected.n AS employments, COALESCE(v.active_employees, 0) AS in_view
        FROM expected LEFT JOIN v_headcount_monthly v ON v.month = TO_CHAR(ms, 'YYYY-MM')
        WHERE COALESCE(v.active_employees, 0) <> expected.n
        ORDER BY 2"""),
    ("L2-11", "absence rows (SICK, VACATION, leave days) carry 0 hours",
     """SELECT 'L2-11', activity_type, COUNT(*) AS rows_with_hours, SUM(hours) FROM hour_entries
        WHERE activity_type NOT IN ('BILLABLE', 'CONTRACT', 'INTERNAL') AND hours <> 0 GROUP BY activity_type ORDER BY 2"""),
    ("L2-12", "every hourly S04 invoice (>= 50 h) has an S04 project whose BILLABLE hours equal the invoiced quantity, and every S04 project has its invoice",
     """WITH inv AS (
            SELECT o.customer_id, TO_CHAR(o.order_date, 'YYYY-MM') AS month, SUM(ol.count) AS invoiced_hours
            FROM orders o JOIN order_lines ol ON ol.order_id = o.id JOIN products pr ON pr.id = ol.product_id
            WHERE pr.service_code = 'S04' AND ol.count >= 50 AND o.order_date <= (SELECT MAX(date) FROM vouchers) GROUP BY 1, 2),
        prj AS (
            SELECT p.id, p.number, p.customer_id, TO_CHAR(p.end_date + 1, 'YYYY-MM') AS month,
                   COALESCE((SELECT SUM(h.hours) FROM hour_entries h WHERE h.project_id = p.id AND h.activity_type = 'BILLABLE'), 0) AS billable_hours
            FROM projects p WHERE p.project_type = 'S04' AND p.end_date < (SELECT MAX(date) FROM vouchers))
        SELECT 'L2-12', COALESCE(prj.number, 'no project: customer ' || inv.customer_id), COALESCE(inv.month, prj.month) AS month,
               inv.invoiced_hours, prj.billable_hours
        FROM inv FULL JOIN prj ON prj.customer_id = inv.customer_id AND prj.month = inv.month
        WHERE inv.invoiced_hours IS NULL OR prj.number IS NULL OR ABS(inv.invoiced_hours - prj.billable_hours) > 0.05
        ORDER BY 3"""),
    ("L2-13", "BILLABLE hours only on S04 projects, CONTRACT hours only on subscription projects",
     """SELECT 'L2-13', h.activity_type, COALESCE(p.project_type, '(no project)') AS project_type, COUNT(*)
        FROM hour_entries h LEFT JOIN projects p ON p.id = h.project_id
        WHERE (h.activity_type = 'BILLABLE' AND p.project_type IS DISTINCT FROM 'S04')
           OR (h.activity_type = 'CONTRACT' AND p.project_type IS DISTINCT FROM 'SUBSCRIPTION')
        GROUP BY 2, 3 ORDER BY 2"""),
    ("L2-14", "v_revenue_by_service adds up to account 3000 in every month (+-1 NOK)",
     """WITH gl AS (SELECT TO_CHAR(v.date, 'YYYY-MM') AS month, -SUM(p.amount) AS revenue
                    FROM postings p JOIN vouchers v ON v.id = p.voucher_id WHERE p.account_number = 3000 GROUP BY 1),
        svc AS (SELECT month, SUM(revenue) AS revenue FROM v_revenue_by_service GROUP BY 1)
        SELECT 'L2-14', COALESCE(gl.month, svc.month), gl.revenue, svc.revenue
        FROM gl FULL JOIN svc ON svc.month = gl.month
        WHERE ABS(COALESCE(gl.revenue, 0) - COALESCE(svc.revenue, 0)) > 1 ORDER BY 2"""),
]

# Full calendar years only: the year of the newest data is excluded (it is still running).
_FULL_YEAR = "(SELECT EXTRACT(YEAR FROM MAX(date))::int FROM vouchers)"

# Layer 3: realism. WARN, never an error. Each SQL returns the values OUTSIDE the band (no rows = PASS).
LAYER3_CHECKS: list[tuple[str, str, str]] = [
    ("L3-01", "consultant utilisation (BILLABLE + CONTRACT) / (BILLABLE + CONTRACT + INTERNAL), Leveranse + Teknologi, 65-85 % per full year and the last 12 months",
     f"""WITH h AS (
            SELECT h.date, h.hours, h.activity_type FROM hour_entries h
            JOIN employees e ON e.id = h.employee_id JOIN departments d ON d.id = e.department_id
            WHERE d.name IN ('Leveranse', 'Teknologi')),
        t AS (
            SELECT EXTRACT(YEAR FROM date)::text AS period,
                   ROUND(100.0 * SUM(hours) FILTER (WHERE activity_type IN ('BILLABLE', 'CONTRACT'))
                         / NULLIF(SUM(hours) FILTER (WHERE activity_type IN ('BILLABLE', 'CONTRACT', 'INTERNAL')), 0), 1) AS utilisation_pct
            FROM h WHERE EXTRACT(YEAR FROM date) >= 2020 AND EXTRACT(YEAR FROM date) < {_FULL_YEAR} GROUP BY 1
            UNION ALL
            SELECT 'last 12 months',
                   ROUND(100.0 * SUM(hours) FILTER (WHERE activity_type IN ('BILLABLE', 'CONTRACT'))
                         / NULLIF(SUM(hours) FILTER (WHERE activity_type IN ('BILLABLE', 'CONTRACT', 'INTERNAL')), 0), 1)
            FROM h WHERE date > (SELECT MAX(date) FROM vouchers) - 365)
        SELECT 'L3-01', period, utilisation_pct FROM t WHERE utilisation_pct NOT BETWEEN 65 AND 85 ORDER BY 2"""),
    ("L3-02", "EBIT margin (operating_result / revenue) in the band 4-10 % per full year from 2020 (round 4 D1, NACE 62.200 benchmark 4.2 %)",
     """SELECT 'L3-02', year, margin_pct FROM (
            SELECT SUBSTRING(month, 1, 4) AS year, ROUND(100.0 * SUM(operating_result) / NULLIF(SUM(revenue), 0), 1) AS margin_pct
            FROM v_pl_monthly WHERE NOT is_partial AND month >= '2020-01' GROUP BY 1 HAVING COUNT(*) = 12) x
        WHERE margin_pct NOT BETWEEN 4 AND 10 ORDER BY 2"""),
    ("L3-03", ("hours per FTE-year between 1 300 and 1 650 over the last 12 months (or the employment window), absence days deducted: "
               "hours / days at work x 205 (a normal year); days at work = company hour days minus the employee's absence days (>= 20)"),
     """WITH asof AS (SELECT MAX(date) AS d FROM vouchers),
        w AS (SELECT e.id AS emp, e.employee_number AS num, GREATEST(m.start_date, asof.d - 364) AS ws, COALESCE(m.end_date, asof.d) AS we
              FROM employees e JOIN employments m ON m.employee_id = e.id CROSS JOIN asof
              WHERE COALESCE(m.end_date, asof.d) >= asof.d - 364),
        cal AS (SELECT DISTINCT date FROM hour_entries),
        x AS (SELECT w.num, COUNT(*) AS company_days,
                     COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM hour_entries a WHERE a.employee_id = w.emp AND a.date = cal.date
                                                    AND a.activity_type NOT IN ('BILLABLE', 'CONTRACT', 'INTERNAL'))) AS absence_days,
                     COALESCE(SUM((SELECT SUM(h.hours) FROM hour_entries h WHERE h.employee_id = w.emp AND h.date = cal.date)), 0) AS hours
              FROM w JOIN cal ON cal.date BETWEEN w.ws AND w.we GROUP BY w.num)
        SELECT 'L3-03', num, ROUND(hours * 205.0 / (company_days - absence_days), 0) AS hours_per_fte_year, absence_days
        FROM x WHERE company_days - absence_days >= 20 AND hours * 205.0 / (company_days - absence_days) NOT BETWEEN 1300 AND 1650
        ORDER BY num"""),
    ("L3-04", "employer's contribution (AGA, 5400) = 14.1 % +-0.3 pp of 5000 + 5099 per full year",
     f"""SELECT 'L3-04', y, pct FROM (
            SELECT EXTRACT(YEAR FROM v.date)::int AS y,
                   ROUND(100.0 * SUM(p.amount) FILTER (WHERE p.account_number = 5400)
                         / NULLIF(SUM(p.amount) FILTER (WHERE p.account_number IN (5000, 5099)), 0), 2) AS pct
            FROM postings p JOIN vouchers v ON v.id = p.voucher_id
            WHERE EXTRACT(YEAR FROM v.date) < {_FULL_YEAR} GROUP BY 1) x
        WHERE ABS(pct - 14.1) > 0.3 ORDER BY 2"""),
    ("L3-05", ("feriepenger provision (5099) / fixed pay (5000) between 12.0 and 13.5 % per full year (code: FERIEPENGER_RATE = 12 %; "
               "the 11.9 % in the round 5 brief matches neither 5099/5000 ~ 13.0 % nor 5099/(5000+5099) ~ 11.5 %)"),
     f"""SELECT 'L3-05', y, pct FROM (
            SELECT EXTRACT(YEAR FROM v.date)::int AS y,
                   ROUND(100.0 * SUM(p.amount) FILTER (WHERE p.account_number = 5099)
                         / NULLIF(SUM(p.amount) FILTER (WHERE p.account_number = 5000), 0), 2) AS pct
            FROM postings p JOIN vouchers v ON v.id = p.voucher_id
            WHERE EXTRACT(YEAR FROM v.date) >= 2020 AND EXTRACT(YEAR FROM v.date) < {_FULL_YEAR} GROUP BY 1) x
        WHERE pct NOT BETWEEN 12.0 AND 13.5 ORDER BY 2"""),
    ("L3-06", "OTP (5420) = 2.00 % +-0.05 pp of the gross pay (wage types 100 + 260) per full year (code: OTP_RATE = 0.02; the round 5 brief says 2.25 %)",
     f"""WITH pay AS (SELECT EXTRACT(YEAR FROM st.date)::int AS y, SUM(ss.amount) AS gross
                     FROM salary_specifications ss JOIN payslips ps ON ps.id = ss.payslip_id
                     JOIN salary_transactions st ON st.id = ps.transaction_id WHERE ss.wage_type_id IN (100, 260) GROUP BY 1),
             otp AS (SELECT EXTRACT(YEAR FROM v.date)::int AS y, SUM(p.amount) AS amt
                     FROM postings p JOIN vouchers v ON v.id = p.voucher_id WHERE p.account_number = 5420 GROUP BY 1)
        SELECT 'L3-06', pay.y, ROUND(100.0 * otp.amt / pay.gross, 3) AS pct
        FROM pay JOIN otp ON otp.y = pay.y
        WHERE pay.y < {_FULL_YEAR} AND ABS(100.0 * otp.amt / pay.gross - 2.0) > 0.05 ORDER BY 2"""),
    ("L3-07", "annual churn per segment (pooled over the full years 2021+) within half to double of the target: SMB 10 %, Mid-market 5 %, Enterprise 2.5 %",
     f"""WITH yrs AS (SELECT g AS y FROM generate_series(2021, {_FULL_YEAR} - 1) g),
        base AS (
            SELECT c.segment,
                   COUNT(*) FILTER (WHERE COALESCE(c.onboarding_date, DATE '2019-01-01') < MAKE_DATE(y.y, 1, 1)
                                    AND (c.churn_date IS NULL OR c.churn_date >= MAKE_DATE(y.y, 1, 1))) AS active_at_start,
                   COUNT(*) FILTER (WHERE c.churn_date BETWEEN MAKE_DATE(y.y, 1, 1) AND MAKE_DATE(y.y, 12, 31)) AS churned
            FROM customers c CROSS JOIN yrs y WHERE c.segment IS NOT NULL GROUP BY c.segment, y.y),
        pooled AS (SELECT segment, SUM(churned) AS churned, SUM(active_at_start) AS active_years,
                          ROUND(100.0 * SUM(churned) / NULLIF(SUM(active_at_start), 0), 1) AS churn_pct,
                          CASE segment WHEN 'SMB' THEN 10 WHEN 'Mid-market' THEN 5 ELSE 2.5 END AS target
                   FROM base GROUP BY segment)
        SELECT 'L3-07', segment, churned, active_years, churn_pct, target FROM pooled
        WHERE churn_pct IS NULL OR churn_pct < target / 2 OR churn_pct > target * 2 ORDER BY 2"""),
    ("L3-08", "revenue per FTE between 1.5 and 2.5 M NOK per full year from 2021 (FTE = average number of employments per month)",
     f"""WITH rev AS (SELECT SUBSTRING(month, 1, 4)::int AS y, SUM(revenue) AS r FROM v_pl_monthly WHERE NOT is_partial GROUP BY 1 HAVING COUNT(*) = 12),
        fte AS (SELECT y, AVG(n) AS a FROM (
                    SELECT EXTRACT(YEAR FROM ms)::int AS y,
                           (SELECT COUNT(*) FROM employments m WHERE m.start_date < ms + INTERVAL '1 month'
                              AND COALESCE(m.end_date, DATE '9999-12-31') >= ms) AS n
                    FROM generate_series(TIMESTAMP '2019-01-01', TIMESTAMP '2030-12-01', INTERVAL '1 month') ms) z GROUP BY 1)
        SELECT 'L3-08', rev.y, ROUND(rev.r / fte.a) AS revenue_per_fte, ROUND(fte.a, 1) AS avg_fte
        FROM rev JOIN fte ON fte.y = rev.y
        WHERE rev.y >= 2021 AND rev.y < {_FULL_YEAR} AND rev.r / fte.a NOT BETWEEN 1500000 AND 2500000 ORDER BY 2"""),
    ("L3-09", ("account 4292 (RMM/EDR tools resale) below 15 % of revenue per full year. ACCEPTED WARNING (decision D2, round 5): the amounts stay; "
               "4292 is tool / licence resale (Ingram Micro, Atea, Proact) at 21-29 % of revenue, moving part of it to 6700 would not change EBIT"),
     f"""WITH c AS (SELECT EXTRACT(YEAR FROM v.date)::int AS y, SUM(p.amount) AS a
                   FROM postings p JOIN vouchers v ON v.id = p.voucher_id WHERE p.account_number = 4292 GROUP BY 1),
             r AS (SELECT SUBSTRING(month, 1, 4)::int AS y, SUM(revenue) AS rev FROM v_pl_monthly WHERE NOT is_partial GROUP BY 1 HAVING COUNT(*) = 12)
        SELECT 'L3-09', r.y, ROUND(100.0 * c.a / r.rev, 1) AS share_pct, ROUND(c.a) AS cost_4292
        FROM r JOIN c ON c.y = r.y WHERE r.y < {_FULL_YEAR} AND 100.0 * c.a / r.rev > 15 ORDER BY 2"""),
    ("L3-10", "no duplicated name of the form 'X | X' in any text column (customers, suppliers, projects, vouchers, postings, orders, hours, supplier invoices)",
     """SELECT 'L3-10', src, val FROM (
            SELECT 'customers.name' AS src, name AS val FROM customers
            UNION ALL SELECT 'suppliers.name', name FROM suppliers
            UNION ALL SELECT 'projects.name', name FROM projects
            UNION ALL SELECT 'projects.description', description FROM projects
            UNION ALL SELECT 'vouchers.description', description FROM vouchers
            UNION ALL SELECT 'postings.description', description FROM postings
            UNION ALL SELECT 'orders.comment', comment FROM orders
            UNION ALL SELECT 'hour_entries.description', description FROM hour_entries
            UNION ALL SELECT 'supplier_invoices.comment', comment FROM supplier_invoices) t
        WHERE val ~ '(.+) \\| \\1' GROUP BY src, val ORDER BY 2, 3"""),
    ("L3-12", "a finished or running project with 200+ hours: productive (BILLABLE + CONTRACT) share of its hours between 70 and 95 %",
     """SELECT 'L3-12', p.number, ROUND(100.0 * SUM(h.hours) FILTER (WHERE h.activity_type IN ('BILLABLE', 'CONTRACT')) / NULLIF(SUM(h.hours), 0), 1) AS pct
        FROM projects p JOIN hour_entries h ON h.project_id = p.id
        GROUP BY p.number HAVING SUM(h.hours) >= 200
           AND 100.0 * SUM(h.hours) FILTER (WHERE h.activity_type IN ('BILLABLE', 'CONTRACT')) / NULLIF(SUM(h.hours), 0) NOT BETWEEN 70 AND 95
        ORDER BY 2"""),
    ("L3-11", "write-offs (orders WRITTEN_OFF, net) at most 1 % of the net sales of the invoice year",
     """SELECT 'L3-11', y, pct FROM (
            SELECT EXTRACT(YEAR FROM o.order_date)::int AS y,
                   ROUND(100.0 * SUM(ol.amount_excluding_vat_currency) FILTER (WHERE o.status = 'WRITTEN_OFF')
                         / NULLIF(SUM(ol.amount_excluding_vat_currency), 0), 2) AS pct
            FROM orders o JOIN order_lines ol ON ol.order_id = o.id GROUP BY 1) x
        WHERE pct > 1 ORDER BY 2"""),
]

METRICS: list[tuple[str, str]] = [
    ("vouchers", "SELECT COUNT(*) FROM vouchers"),
    ("postings", "SELECT COUNT(*) FROM postings"),
    ("orders (sales invoices)", "SELECT COUNT(*) FROM orders"),
    ("order_lines", "SELECT COUNT(*) FROM order_lines"),
    ("supplier_invoices", "SELECT COUNT(*) FROM supplier_invoices"),
    ("bank_transactions", "SELECT COUNT(*) FROM bank_transactions"),
    ("unbalanced vouchers (count)", "SELECT COUNT(*) FROM (SELECT 1 FROM postings GROUP BY voucher_id HAVING ABS(SUM(amount)) >= 0.005) x"),
    ("unbalanced vouchers (sum of imbalance)", "SELECT COALESCE(ROUND(SUM(ABS(s)), 2), 0) FROM (SELECT SUM(amount) AS s FROM postings GROUP BY voucher_id HAVING ABS(SUM(amount)) >= 0.005) x"),
    ("vouchers without lines", "SELECT COUNT(*) FROM vouchers v WHERE NOT EXISTS (SELECT 1 FROM postings p WHERE p.voucher_id = v.id)"),
    ("invoices without lines", "SELECT COUNT(*) FROM orders o WHERE NOT EXISTS (SELECT 1 FROM order_lines ol WHERE ol.order_id = o.id)"),
    ("newest voucher date", "SELECT MAX(date) FROM vouchers"),
    ("generation watermark", "SELECT MAX(value_date) FROM generation_state"),
]


@dataclass
class Result:
    check_id: str
    description: str
    status: str  # PASS | FAIL | WARN | ERROR   (WARN only for layer 3)
    rows: int
    sample: list = field(default_factory=list)
    layer: int = 1


def connection_url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        from dotenv import dotenv_values

        url = dotenv_values(ROOT / ".env").get("DATABASE_URL", "") or ""
    if not url:
        sys.exit("set DATABASE_URL (or put it in .env)")
    return url


def host_kind(url: str) -> str:
    return "local" if urlparse(url).hostname in ("127.0.0.1", "localhost", "::1") else "remote"


def descriptions(sql_text: str) -> dict[str, str]:
    """First comment line that names each check in gl_checks.sql: `-- T1: ...` / `-- T14 (audit ...): ...` / `-- REG_A: ...`."""
    out: dict[str, str] = {}
    for m in re.finditer(r"^--\s*(T\d+|REG_[A-Z])\b[^:\n]*:?\s*(.*)$", sql_text, flags=re.MULTILINE):
        out.setdefault(m.group(1), m.group(2).strip().rstrip("."))
    return out


def with_export_tables(sql: str) -> str:
    """gl_checks.sql reads the export sheets as tables gl / sales / purch / cogs / vat / pay. A read-only session cannot
    create views, so the export queries are put in front of the statement as CTEs (unused ones are never executed). A CTE the
    statement defines itself (T21 has its own `pay`) is left alone: its own definition wins."""
    body = sql.strip()
    own = set(re.findall(r"(?:\bWITH|,)\s*(\w+)\s+AS\s*\(", body, flags=re.IGNORECASE))
    ctes = ", ".join(f"{name} AS ({_strip_order_by(QUERIES[sheet])})" for name, sheet in EXPORT_TABLES.items() if name not in own)
    if not ctes:
        return body
    if body.upper().startswith("WITH"):
        return f"WITH {ctes}, {body[4:].lstrip()}"
    return f"WITH {ctes} {body}"


def run_check(cur, check_id: str, description: str, sql: str, layer: int = 1) -> Result:
    """Layer 1 and 2 report FAIL, layer 3 reports WARN; both list up to five of the offending rows."""
    try:
        cur.execute(sql)
        rows = cur.fetchall()
        bad = "WARN" if layer == 3 else "FAIL"
        return Result(check_id, description, "PASS" if not rows else bad, len(rows), rows[:5], layer)
    except psycopg2.Error as exc:
        return Result(check_id, description, "ERROR", 0, [str(exc).splitlines()[0]], layer)


def run_all(conn) -> tuple[list[Result], list[tuple[str, object]]]:
    cur = conn.cursor()
    sql_text = (ROOT / "tests" / "gl_checks.sql").read_text(encoding="utf-8")
    described = descriptions(sql_text)
    results = [
        run_check(cur, test_id, described.get(test_id, ""), with_export_tables(sql))
        for test_id, sql in _statements(sql_text)
    ]
    results += [run_check(cur, cid, desc, sql) for cid, desc, sql in EXTRA_CHECKS]
    results += [run_check(cur, cid, desc, sql, layer=2) for cid, desc, sql in LAYER2_CHECKS]
    results += [run_check(cur, cid, desc, sql, layer=3) for cid, desc, sql in LAYER3_CHECKS]
    metrics = []
    for name, sql in METRICS:
        try:
            cur.execute(sql)
            metrics.append((name, cur.fetchone()[0]))
        except psycopg2.Error as exc:
            conn.rollback()
            metrics.append((name, f"n/a ({str(exc).splitlines()[0]})"))
    return results, metrics


LAYER_TITLES = {1: "Layer 1 - ledger integrity (FAIL = error)", 2: "Layer 2 - consistency between tables (FAIL = error)",
                3: "Layer 3 - realism (WARN = look at it, not an error)"}


def summary_line(results: list[Result]) -> str:
    parts = []
    for layer in (1, 2, 3):
        layer_results = [r for r in results if r.layer == layer]
        ok = sum(r.status == "PASS" for r in layer_results)
        parts.append(f"layer {layer}: {ok}/{len(layer_results)} PASS")
    return ", ".join(parts)


def render_table(results: list[Result]) -> str:
    lines = []
    for layer in (1, 2, 3):
        lines.append(f"\n== {LAYER_TITLES[layer]}")
        lines.append(f"{'check':6} {'result':6} {'rows':>5}  description / detail")
        for r in (x for x in results if x.layer == layer):
            detail = r.description if r.status == "PASS" else f"{r.description}  {str(r.sample)[:200]}"
            lines.append(f"{r.check_id:6} {r.status:6} {r.rows:>5}  {detail}")
    lines.append(f"\n{summary_line(results)}")
    return "\n".join(lines)


def render_markdown(results: list[Result], metrics: list[tuple[str, object]], data_date: object, kind: str) -> str:
    failed = [r for r in results if r.status in ("FAIL", "ERROR")]
    warned = [r for r in results if r.status == "WARN"]
    out = [
        f"# Verification of {data_date}",
        "",
        f"- Newest data: **{data_date}**; database: **{kind}**; run: {datetime.now().strftime('%Y-%m-%d %H:%M')} (`tools/verify.py`, read-only).",
        f"- Result: {summary_line(results)}. **{len(failed)} error(s)** (layers 1-2), **{len(warned)} warning(s)** (layer 3).",
    ]
    for layer in (1, 2, 3):
        out += ["", f"## {LAYER_TITLES[layer]}", "", "| check | result | rows | what it proves |", "|---|---|---|---|"]
        for r in (x for x in results if x.layer == layer):
            out.append(f"| {r.check_id} | {r.status} | {r.rows} | {(r.description or '').replace('|', '/')} |")
    bad = failed + warned
    if bad:
        out += ["", "## Not passing", ""]
        for r in bad:
            out.append(f"- **{r.check_id}** ({r.status}, {r.rows} row(s)): `{str(r.sample)[:400]}`")
    out += ["", "## Data-quality fields", "", "| field | value |", "|---|---|"]
    out += [f"| {name} | {value} |" for name, value in metrics]
    return "\n".join(out) + "\n"


def exit_code(results: list[Result]) -> int:
    """Layers 1 and 2 decide the exit code; layer 3 (WARN) never does. An ERROR (the SQL itself failed) always does."""
    return 0 if all(r.status in ("PASS", "WARN") for r in results) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--no-report", action="store_true", help="only print, do not write docs/verify_<date>.md")
    parser.add_argument("--out", type=Path, default=ROOT / "docs", help="directory for the report (default: docs/)")
    args = parser.parse_args(argv)

    url = connection_url()
    conn = psycopg2.connect(url, connect_timeout=15)
    conn.set_session(readonly=True, autocommit=True)  # READ ONLY: this tool never writes
    results, metrics = run_all(conn)
    conn.close()

    print(f"database: {host_kind(url)}  (address not shown)")
    print(render_table(results))
    data_date = next((v for n, v in metrics if n == "newest voucher date"), None) or date.today()
    if not args.no_report:
        args.out.mkdir(parents=True, exist_ok=True)
        path = args.out / f"verify_{data_date}.md"
        path.write_text(render_markdown(results, metrics, data_date, host_kind(url)), encoding="utf-8")
        print(f"report: {path}")
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
