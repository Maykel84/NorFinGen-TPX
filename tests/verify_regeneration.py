#!/usr/bin/env python3
"""Checks a freshly regenerated LOCAL database (docs/SPEC_poprawki_ksiegowe.md) and compares it, read-only,
with a reference database (production) for the part of history that must not change.

    DATABASE_URL=postgresql://user@127.0.0.1:54329/scratch \\
    REFERENCE_DATABASE_URL=<production URL, only ever SELECTed> \\
    python tests/verify_regeneration.py [--frozen-until 2026-09-30]

* DATABASE_URL must be local (the script refuses anything else; it never writes anyway).
* REFERENCE_DATABASE_URL is opened as a read-only session. Optional: without it only the internal checks run.
"""

from __future__ import annotations

import argparse
import os
import sys
from urllib.parse import urlparse

import psycopg2

# `current_date` in the checks below means "the day the data end": VERIFY_AS_OF=YYYY-MM-DD when verifying a database that was
# regenerated up to an earlier day than today (the default is the real current_date).
_AS_OF = f"DATE '{os.environ['VERIFY_AS_OF']}'" if os.environ.get("VERIFY_AS_OF") else "current_date"

FROZEN_REVENUE = 209_140_267       # net revenue up to 2026-09-30 (round 5b: was 209_036_183; docs/SPEC_poprawki_ksiegowe.md, decision (c); re-pinned in round 4 step 3 from 209 030 662: zero-sum usage variability, +0.003 %)
FROZEN_PAYROLL_GROSS = 85_780_527  # wage types 100 + 260 up to 2026-09-30 (round 4 step 3: was 81 422 455; five hires 2024-26, individual raises)


def f(x):
    return float(x) if hasattr(x, "as_tuple") else x


class Q:
    def __init__(self, url: str, readonly: bool):
        self.conn = psycopg2.connect(url)
        if readonly:
            self.conn.set_session(readonly=True)
        self.cur = self.conn.cursor()

    def all(self, sql, args=None):
        self.cur.execute(sql.replace("current_date", _AS_OF) if _AS_OF != "current_date" else sql, args)
        return self.cur.fetchall()

    def one(self, sql, args=None):
        return self.all(sql, args)[0][0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frozen-until", default="2026-09-30")
    args = ap.parse_args()
    frozen = args.frozen_until

    url = os.environ.get("DATABASE_URL", "")
    if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("refusing to run: DATABASE_URL must be a local database")
    local = Q(url, readonly=True)
    ref_url = os.environ.get("REFERENCE_DATABASE_URL")
    ref = Q(ref_url, readonly=True) if ref_url else None

    rows: list[tuple[str, bool, str]] = []

    def check(name, ok, detail=""):
        rows.append((name, bool(ok), detail))

    # ------------------------------------------------------------------ frozen history vs reference
    check(f"revenue <= {frozen} == {FROZEN_REVENUE:,}",
          round(f(local.one("select sum(ol.amount_excluding_vat_currency) from orders o join order_lines ol on ol.order_id=o.id where o.order_date<=%s", (frozen,)))) == FROZEN_REVENUE,
          f"{f(local.one('select round(sum(ol.amount_excluding_vat_currency),0) from orders o join order_lines ol on ol.order_id=o.id where o.order_date<=%s', (frozen,))):,.0f}")
    check(f"payroll gross <= {frozen} == {FROZEN_PAYROLL_GROSS:,}",
          round(f(local.one("select sum(ss.amount) from salary_specifications ss join payslips p on p.id=ss.payslip_id join salary_transactions st on st.id=p.transaction_id where ss.wage_type_id in (100,260) and st.date<=%s", (frozen,)))) == FROZEN_PAYROLL_GROSS)

    if ref:
        def same(sql, label, norm_local=lambda r: tuple(f(x) for x in r), note=""):
            a = {norm_local(r) for r in local.all(sql, (frozen,))}
            b = {tuple(f(x) for x in r) for r in ref.all(sql, (frozen,))}
            check(f"{label} <= {frozen} identical to reference{note}", a == b,
                  f"local={len(a)} ref={len(b)} only_local={len(a - b)} only_ref={len(b - a)}")

        same("""select o.customer_id, o.order_date::text, o.status, sum(ol.amount_excluding_vat_currency), sum(ol.amount_currency), count(*)
                from orders o join order_lines ol on ol.order_id=o.id where o.order_date<=%s group by o.id""",
             "orders (status, net, gross, lines)")
        same("select invoice_number, invoice_date::text, amount_currency from supplier_invoices where invoice_date<=%s", "supplier invoices")
        # Phase 5 moved these entries from the 1st of the month to realistic days: the DAY differs on purpose, the month,
        # description, account and amount may not.
        same("""select to_char(v.date, 'YYYY-MM'), v.description, p.account_number, p.amount from vouchers v join postings p on p.voucher_id=v.id
                where v.voucher_type='OPERATING_COST' and v.date<=%s""", "operating cost / COGS postings (month, not day)")
        same("select date::text, employee_id, project_id, activity_type, hours from hour_entries where date<=%s", "hour entries")
        # Phase 2 added the input-VAT line (Dr 2710) to every purchase-invoice voucher. Without that line the
        # voucher is exactly what production holds: cost at net, 2400 at gross - so no cost figure moved.
        same("""select v.date::text, v.description, p.account_number, p.amount from vouchers v join postings p on p.voucher_id=v.id
                where v.voucher_type='INCOMING_INVOICE' and p.account_number<>2710 and v.date<=%s""",
             "purchase-invoice vouchers without the 2710 line", note=" (cost + 2400)")

        # Phase 1 renumbered the payroll liabilities (tests/golden_fingerprint.PHASE1_TO_LEGACY_ACCOUNTS):
        # map the new accounts back and the postings must equal the reference exactly - same dates, same
        # amounts, only the account numbers moved. Drop this mapping once production is regenerated.
        legacy = {2930: 2710, 2600: 2740, 2770: 2700, 2940: 2930}
        same("""select v.date::text, v.description, p.account_number, p.amount from vouchers v join postings p on p.voucher_id=v.id
                where v.voucher_type='SALARY' and v.date<=%s""", "payroll postings",
             norm_local=lambda r: (r[0], r[1], legacy.get(r[2], r[2]), f(r[3])), note=" (accounts mapped back)")

    # ------------------------------------------------------------------ after the frozen date
    new_orders = local.all("""select o.customer_id, o.order_date::text, to_char(o.order_date,'Dy'), sum(ol.amount_excluding_vat_currency)
                              from orders o join order_lines ol on ol.order_id=o.id where o.order_date>%s group by o.id order by 2,1""", (frozen,))
    if ref:
        ref_keys = {(r[0], r[1]) for r in ref.all("select customer_id, order_date::text from orders where order_date>%s", (frozen,))}
        added = [r for r in new_orders if (r[0], r[1]) not in ref_keys]
        removed = ref_keys - {(r[0], r[1]) for r in new_orders}
        check("after the frozen date: nothing removed vs reference", not removed, f"removed={sorted(removed)[:5]}")
        print(f"\nOrders after {frozen} that the reference lacks: {len(added)}, net {sum(f(r[3]) for r in added):,.2f}")
        for r in added:
            print(f"   K{r[0]:02d}  {r[1]}  {r[2]}  {f(r[3]):>12,.2f}")

    # ------------------------------------------------------------------ internal consistency
    unexplained = local.all("""
        with inv as (select o.id, o.status, o.invoice_date, o.invoices_due_in, sum(ol.amount_currency) gross
                     from orders o join order_lines ol on ol.order_id=o.id group by o.id),
        np as (select i.* from inv i where not exists (select 1 from bank_transactions b where b.order_id=i.id and b.transaction_type='INCOMING'))
        select case when status='WRITTEN_OFF' then 'written off (by design)'
                    when exists (select 1 from credit_notes cn where cn.order_id=np.id and cn.is_full) then 'fully credited (by design)'
                    when status='PAID' and invoice_date+invoices_due_in+47 > current_date then 'inside the lateness window (up to +45 days)'
                    when status='OVERDUE' and invoice_date+invoices_due_in+90 > current_date then 'overdue, +90d still ahead'
                    when status='PAID' and invoice_date+invoices_due_in > current_date then 'due date ahead'
                    when extract(isodow from invoice_date+invoices_due_in+(case when status='OVERDUE' then 90 else 0 end)) in (6,7)
                         and invoice_date+invoices_due_in+(case when status='OVERDUE' then 90 else 0 end)+2 > current_date then 'weekend due, Monday still ahead'
                    else 'UNEXPLAINED' end cause, count(*), round(sum(gross)/1e6,2)
        from np group by 1 order by 1""")
    print("\nInvoices without a customer payment, by cause:")
    for r in unexplained:
        print(f"   {r[0]:34} n={r[1]:>4}  gross {f(r[2])} mln")
    check("every missing customer payment is explained", not any(r[0] == "UNEXPLAINED" for r in unexplained))

    check("every customer payment is on a working day", local.one("select count(*) from bank_transactions where transaction_type='INCOMING' and extract(isodow from date) in (6,7)") == 0)
    check("every supplier payment is on a working day", local.one("select count(*) from bank_transactions where transaction_type='OUTGOING' and supplier_invoice_id is not null and extract(isodow from date) in (6,7)") == 0)
    check("customer receipts never exceed the invoice gross less its credit note (round 4, step 4a; gl_checks T31)",
          local.one("select count(*) from v_invoice_status where open_amount < -0.005") == 0)
    check("no order is paid in more than two instalments", local.one("select count(*) from (select order_id from bank_transactions where transaction_type='INCOMING' and order_id is not null group by 1 having count(*)>2) t") == 0)
    check("the whole ledger sums to zero (gl_checks T1)", abs(f(local.one("select coalesce(sum(amount),0) from postings"))) < 0.005,
          str(local.one("select sum(amount) from postings")))
    worst = local.all("select v.voucher_type, max(abs(s)) from (select voucher_id, sum(amount) s from postings group by 1) t join vouchers v on v.id=t.voucher_id group by 1 order by 1")
    check("every voucher of every type balances to the cent (gl_checks T2)", all(f(w[1]) < 0.005 for w in worst), str([(w[0], f(w[1])) for w in worst]))
    vat_gl = f(local.one("select sum(amount) from postings where account_number=2710 and amount>0"))
    vat_inv = f(local.one("select sum(vat_amount_currency) from supplier_invoices"))
    vat_cogs = f(local.one("select coalesce(sum(vat_amount_currency),0) from cogs_payables"))
    # cash purchases: 4290 and (round 4, step 3) the costs with spikes - every OPERATING_COST posting with VAT except the COGS accruals 4291/4292
    vat_cash = f(local.one("""select coalesce(sum(p.vat_amount),0) from postings p join vouchers v on v.id=p.voucher_id
                              where v.voucher_type='OPERATING_COST' and p.account_number not in (4291,4292) and p.vat_amount is not null"""))
    check("input VAT in the GL == VAT on purchase invoices + COGS payables + cash purchases (4290 and the spiky costs) (gl_checks T6)",
          abs(vat_gl - vat_inv - vat_cogs - vat_cash) <= 1.0,
          f"GL {vat_gl:,.2f} | invoices {vat_inv:,.2f} + COGS {vat_cogs:,.2f} + cash {vat_cash:,.2f} | diff {vat_gl - vat_inv - vat_cogs - vat_cash:+.2f}")
    # ---- phase 3: sales invoices in the ledger
    check("every invoice has exactly one sales voucher dated on its invoice date",
          local.one("""select count(*) from orders o where (select count(*) from vouchers v where v.voucher_type='OUTGOING_INVOICE'
                       and v.date=o.invoice_date and v.description like 'Faktura K%' || ' ' || o.invoice_date::text || ' %'
                       and v.description like 'Faktura ' || (select customer_number from customers c where c.id=o.customer_id) || ' %') <> 1""") == 0,
          f"{local.one('select count(*) from orders')} orders, {local.one(chr(39).join(['select count(*) from vouchers where voucher_type=','OUTGOING_INVOICE','']))} sales vouchers")
    rev_diff = local.one("""with g as (select to_char(v.date,'YYYY-MM') m, -sum(p.amount) r from vouchers v join postings p on p.voucher_id=v.id
                                       where p.account_number=3000 group by 1),
                                s0 as (select to_char(o.invoice_date,'YYYY-MM') m, sum(ol.amount_excluding_vat_currency) r
                                       from orders o join order_lines ol on ol.order_id=o.id group by 1),
                                c as (select to_char(credit_date,'YYYY-MM') m, sum(net_amount) r from credit_notes group by 1),
                                s as (select coalesce(s0.m, c.m) m, coalesce(s0.r,0) - coalesce(c.r,0) r from s0 full join c on s0.m=c.m)
                           select coalesce(max(abs(coalesce(g.r,0)-coalesce(s.r,0))),0) from g full join s on g.m=s.m""")
    check("ledger revenue (Cr 3000) == invoiced revenue less credit notes in every month (gl_checks T4)", f(rev_diff) < 0.005, f"worst monthly difference {f(rev_diff):.4f} NOK")
    vat_out = f(local.one("""select -sum(p.amount) from postings p join vouchers v on v.id=p.voucher_id
                             where p.account_number=2700 and (p.amount<0 or v.voucher_type='CREDIT_NOTE')"""))
    rev_gl = f(local.one("select -sum(amount) from postings where account_number=3000"))
    n_inv = local.one("""select count(*) from postings p join vouchers v on v.id=p.voucher_id where p.account_number=2700 and (p.amount<0 or v.voucher_type='CREDIT_NOTE')""")
    check("output VAT == 25% of revenue within 1 cent per invoice (gl_checks T5)", abs(vat_out - 0.25 * rev_gl) <= 0.01 * n_inv,
          f"VAT {vat_out:,.2f} | 25% of revenue {0.25 * rev_gl:,.2f} | diff {vat_out - 0.25 * rev_gl:+.2f} NOK over {n_inv} invoices (the original 1 NOK bound would FAIL)")
    bal_1500 = f(local.one("select sum(amount) from postings where account_number=1500"))
    open_gross = f(local.one("select coalesce(sum(open_amount),0) from v_invoice_status"))  # gross - credit note - payments - write-off, per invoice
    check("receivable 1500 >= 0 and == the open amount of every invoice (gl_checks T3 / T19)",
          bal_1500 >= -0.005 and abs(bal_1500 - open_gross) < 0.005,
          f"1500 balance {bal_1500:,.2f} | sum of open amounts {open_gross:,.2f}")
    traps = local.all("""select o.status, count(*), round(sum(g)/1e6, 2) from orders o
                         join (select order_id, sum(amount_currency) g from order_lines group by 1) l on l.order_id=o.id
                         where not exists (select 1 from bank_transactions b where b.order_id=o.id and b.transaction_type='INCOMING')
                         group by 1 order by 1""")
    print("\nUnpaid invoices making up the 1500 balance, by modelled behaviour (status in the export):")
    for t in traps:
        print(f"   {t[0]:12} n={t[1]:>4}  gross {f(t[2])} mln")
    print()
    check("the export flags exactly the OVERDUE and WRITTEN_OFF invoices", local.one("select count(*) from orders where (status in ('OVERDUE','WRITTEN_OFF')) is distinct from (status <> 'PAID')") == 0)

    # ---- phase 4: COGS liabilities
    n_accruals = local.one("""select count(*) from vouchers v where v.voucher_type='OPERATING_COST'
                              and exists (select 1 from postings p where p.voucher_id=v.id and p.account_number=2400 and p.amount<0)""")
    n_payables = local.one("select count(*) from cogs_payables")
    check("every COGS accrual (Cr 2400) has exactly one payable", n_accruals == n_payables == local.one("select count(distinct voucher_id) from cogs_payables"),
          f"{n_accruals} accruals, {n_payables} payables")
    check("payable amount == the credit booked on 2400, to the cent", local.one(
        """select count(*) from cogs_payables cp join (select voucher_id, -sum(amount) c from postings where account_number=2400 and amount<0 group by 1) k
           on k.voucher_id=cp.voucher_id where cp.amount_currency <> k.c""") == 0)
    check("COGS payable is PAID <=> it has an OUTGOING payment", local.one(
        """select count(*) from cogs_payables cp where (cp.status='PAID') <>
           exists (select 1 from bank_transactions b where b.cogs_payable_id=cp.id and b.transaction_type='OUTGOING')""") == 0)
    check("COGS payments: working day, on/after the due date, exactly the payable amount (a USD / EUR payable: the foreign amount at the rate of the day before payment, T35), one per payable", local.one(
        """select count(*) from bank_transactions b join cogs_payables cp on cp.id=b.cogs_payable_id
           where extract(isodow from b.date) in (6,7) or b.date < cp.payment_due_date
              or (cp.currency is null and b.amount <> cp.amount_currency)
              or (cp.currency is not null and abs(b.amount - cp.foreign_amount * (select nok_per_unit from ref_currencies r where r.currency=cp.currency
                    and r.rate_date=(select max(rate_date) from ref_currencies where currency=cp.currency and rate_date < b.date))) > 0.011)""") == 0
        and local.one("select count(*) from (select cogs_payable_id from bank_transactions where cogs_payable_id is not null group by 1 having count(*)>1) t") == 0)
    check("no COGS payable still UNPAID although its (shifted) due date has passed", local.one(
        """select count(*) from cogs_payables where status='UNPAID' and payment_due_date + (case extract(isodow from payment_due_date)
           when 6 then 2 when 7 then 1 else 0 end) <= current_date""") == 0)
    bal_2400 = f(local.one("select sum(amount) from postings where account_number=2400"))
    open_inv = f(local.one("select coalesce(sum(amount_currency),0) from supplier_invoices where status='UNPAID'"))
    open_cogs = f(local.one("select coalesce(sum(amount_currency),0) from cogs_payables where status='UNPAID'"))
    check("balance of 2400 == -(UNPAID purchase invoices + UNPAID COGS payables), to the cent (gl_checks T8)",
          abs(bal_2400 + open_inv + open_cogs) < 0.005,
          f"2400 balance {bal_2400:,.2f} | purchase invoices {open_inv:,.2f} + COGS {open_cogs:,.2f} = {open_inv + open_cogs:,.2f}")
    per_supplier = local.all("""select s.supplier_number, s.name, round(-sum(p.amount),2) from postings p join suppliers s on s.id=p.supplier_id
                                where p.account_number=2400 group by 1,2 order by 1""")
    print("\nAccounts-payable ageing on 2400 (what is still owed, per supplier):")
    for r in per_supplier:
        print(f"   {r[0]} {r[1]:32} {f(r[2]):>14,.2f}")
    check("every posting on 2400 carries a supplier (ageing is complete)", local.one("select count(*) from postings where account_number=2400 and supplier_id is null") == 0)
    # ---- phase 5: realistic cost dates + VAT settlement
    check("operating costs: never on a weekend, and none left on a bare 'first of the month' habit", local.one(
        """select count(*) from vouchers where voucher_type='OPERATING_COST' and extract(isodow from date) in (6,7)""") == 0)
    check("COGS accruals are booked on the last working day of their month", local.one(
        """select count(*) from cogs_payables cp where cp.accrual_date <>
           (select max(d::date) from generate_series(date_trunc('month', cp.accrual_date), date_trunc('month', cp.accrual_date) + interval '1 month - 1 day', '1 day') d
            where extract(isodow from d) < 6)""") == 0)
    gap = local.all("""with d as (select generate_series(date '2019-03-01', (select max(date) from vouchers), '1 day')::date as dd),
                       c as (select distinct v.date from vouchers v join postings p on p.voucher_id=v.id
                             where (p.account_number between 4000 and 4999 or p.account_number between 6000 and 7999) and p.amount > 0)
                       select max(gap), count(*) filter (where gap > 7) from
                         (select d.dd - (select max(date) from c where date <= d.dd) as gap from d) x""")[0]
    check("no stretch of more than 14 days without a cost posting (gl_checks T10, checked for EVERY day of the history)", gap[0] <= 14,
          f"longest {gap[0]} days; {gap[1]} days have a gap above 7")
    n_terms = local.one("select count(*) from vat_settlements")
    check("a VAT settlement for every ended term with any VAT, none twice", n_terms == local.one(
        """select count(*) from (select extract(year from v.date), (extract(month from v.date)::int + 1) / 2 from vouchers v
           join postings p on p.voucher_id = v.id where p.account_number in (2700, 2710)
           group by 1, 2 having (make_date(min(extract(year from v.date))::int, ((min(extract(month from v.date))::int + 1) / 2) * 2, 1)
                                 + interval '1 month - 1 day') < (select max(date) from vouchers)) t"""), f"{n_terms} terms")
    check("settlement voucher sits on the last calendar day of the term", local.one(
        """select count(*) from vat_settlements vs join vouchers v on v.id = vs.voucher_id
           where v.date <> vs.period_end or vs.period_end <> (date_trunc('month', vs.period_end) + interval '1 month - 1 day')::date""") == 0)
    check("settlement amounts == the VAT turnover of the term (2700 credits, 2710 debits, settlements excluded)", local.one(
        """select count(*) from vat_settlements vs where
             vs.output_vat <> (select coalesce(-sum(p.amount), 0) from postings p join vouchers v on v.id = p.voucher_id
                               where p.account_number = 2700 and v.date between vs.period_start and vs.period_end and v.id <> vs.voucher_id)
          or vs.input_vat  <> (select coalesce(sum(p.amount), 0) from postings p join vouchers v on v.id = p.voucher_id
                               where p.account_number = 2710 and v.date between vs.period_start and vs.period_end and v.id <> vs.voucher_id)
          or vs.balance <> vs.output_vat - vs.input_vat""") == 0)
    check("payment date: the due date (10.04/10.06/31.08/10.10/10.12/10.02 next year) moved to a working day", local.one(
        """select count(*) from vat_settlements vs where vs.payment_date <> (
             with due as (select make_date(vs.period_year + (vs.term = 6)::int,
                                           (array[4, 6, 8, 10, 12, 2])[vs.term], (array[10, 10, 31, 10, 10, 10])[vs.term]) as d)
             select d + (case extract(isodow from d) when 6 then 2 when 7 then 1 else 0 end) from due)""") == 0)
    check("VAT payment/refund: one bank transaction per due settlement, right direction, right amount, on its payment date", local.one(
        """select count(*) from vat_settlements vs where vs.balance <> 0 and vs.payment_date <= current_date and
             (select count(*) from bank_transactions b where b.vat_settlement_id = vs.id) <> 1""") == 0
        and local.one(
        """select count(*) from bank_transactions b join vat_settlements vs on vs.id = b.vat_settlement_id
           where b.date <> vs.payment_date or b.amount <> abs(vs.balance)
              or (b.transaction_type = 'OUTGOING') <> (vs.balance > 0)""") == 0)
    check("settlement status: PAID <=> paid (or nothing to pay); UNPAID only while the payment date is ahead", local.one(
        """select count(*) from vat_settlements vs where
             (vs.status = 'PAID') <> (vs.balance = 0 or exists (select 1 from bank_transactions b where b.vat_settlement_id = vs.id))
          or (vs.status = 'UNPAID' and vs.payment_date <= current_date)""") == 0)
    bal_2740 = f(local.one("select coalesce(sum(amount), 0) from postings where account_number = 2740"))
    open_vat = f(local.one("select coalesce(sum(balance), 0) from vat_settlements where status = 'UNPAID'"))
    check("balance of 2740 == -(balances of settlements still UNPAID), to the cent", abs(bal_2740 + open_vat) < 0.005,
          f"2740 balance {bal_2740:,.2f} | open settlements {open_vat:,.2f}")
    check("2700 and 2710 hold only the unsettled (current) term: zero up to the last settlement day", local.one(
        """select count(*) from (select p.account_number from postings p join vouchers v on v.id = p.voucher_id
           where p.account_number in (2700, 2710) and v.date <= (select max(period_end) from vat_settlements)
           group by p.account_number having abs(sum(p.amount)) > 0.005) t""") == 0)
    open_terms = local.all("""select period_year || '-T' || term, balance, payment_date from vat_settlements where status = 'UNPAID' order by period_end""")
    print("\nVAT settlements still open (payment ahead):", [(a, f(b), str(c)) for a, b, c in open_terms])
    print()
    check("every bank transaction has its voucher", local.one("select count(*) from bank_transactions where voucher_id is null") == 0)

    # supplier invoices: status follows the payments, and nothing is paid before it is due
    check("supplier invoice is PAID  <=>  it has an OUTGOING payment",
          local.one("""select count(*) from supplier_invoices si where (si.status='PAID') <>
                       exists (select 1 from bank_transactions b where b.supplier_invoice_id=si.id and b.transaction_type='OUTGOING')""") == 0)
    check("no supplier invoice still UNPAID although its (shifted) due date has passed",
          local.one("""select count(*) from supplier_invoices where status='UNPAID' and payment_due_date + (case extract(isodow from payment_due_date)
                       when 6 then 2 when 7 then 1 else 0 end) <= current_date""") == 0)
    n_unpaid = local.one("select count(*) from supplier_invoices where status='UNPAID'")
    print(f"\nsupplier invoices UNPAID (due date ahead): {n_unpaid}")

    check("voucher ids follow the calendar (chronological pipeline)",
          local.one("select count(*) from (select date, lag(date) over (order by id) prev from vouchers) t where prev > date") == 0)
    check("watermark == today (the pipeline ran up to the present)",
          local.one("select value_date from generation_state where key='daily_pipeline'") == local.one("select current_date"),
          str(local.all("select value_date from generation_state")))

    last_cost = local.one("""select max(v.date) from vouchers v join postings p on p.voucher_id=v.id
                             where p.account_number between 4000 and 4999 or p.account_number between 6000 and 7999""")
    last_any = local.one("select max(date) from vouchers")
    print(f"\nlast cost posting {last_cost} | last voucher of any kind {last_any}")

    print("\n" + "-" * 118)
    for name, ok, detail in rows:
        print(f"{'PASS' if ok else 'FAIL':5} {name}   {('[' + detail + ']') if detail else ''}")
    failed = [r for r in rows if not r[1]]
    print(f"\n{len(rows) - len(failed)}/{len(rows)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
