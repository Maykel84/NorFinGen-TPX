-- Definicje widokow w public, stan z 2026-12-16 (pg_get_viewdef, tylko odczyt). Zapis do wgladu, nie do uruchamiania.

-- ======================================================================
-- v_balance_monthly
-- reloptions: {security_invoker=true}
-- obj_description: NULL
CREATE VIEW public.v_balance_monthly AS
 WITH bounds AS (
         SELECT date_trunc('month'::text, min(vouchers.date)::timestamp with time zone)::date AS first_month,
            date_trunc('month'::text, max(vouchers.date)::timestamp with time zone)::date AS last_month
           FROM vouchers
        ), months AS (
         SELECT generate_series(bounds.first_month::timestamp with time zone, bounds.last_month::timestamp with time zone, '1 mon'::interval)::date AS month_start
           FROM bounds
        ), base AS (
         SELECT mo.month_start,
            sum(p.amount) FILTER (WHERE p.account_number = ANY (ARRAY[1200, 1209])) AS fixed_assets_net,
            sum(p.amount) FILTER (WHERE p.account_number = 1500) AS receivables,
            sum(p.amount) FILTER (WHERE p.account_number >= 1900 AND p.account_number <= 1999) AS cash,
            sum(p.amount) FILTER (WHERE p.account_number >= 1000 AND p.account_number <= 1999) AS total_assets,
            - sum(p.amount) FILTER (WHERE p.account_number >= 2200 AND p.account_number <= 2299) AS long_term_debt,
            - sum(p.amount) FILTER (WHERE p.account_number >= 2400 AND p.account_number <= 2499) AS trade_payables,
            - sum(p.amount) FILTER (WHERE p.account_number >= 2500 AND p.account_number <= 2599) AS tax_payable,
            - sum(p.amount) FILTER (WHERE p.account_number = ANY (ARRAY[2700, 2710, 2740])) AS vat_net,
            - sum(p.amount) FILTER (WHERE p.account_number >= 2600 AND p.account_number <= 2699 OR (p.account_number = ANY (ARRAY[2770, 2780, 2790])) OR p.account_number >= 2900 AND p.account_number <= 2999) AS payroll_and_pension,
            - sum(p.amount) FILTER (WHERE p.account_number >= 2100 AND p.account_number <= 2999) AS total_liabilities,
            - sum(p.amount) FILTER (WHERE p.account_number >= 2000 AND p.account_number <= 2099) AS share_capital,
            - sum(p.amount) FILTER (WHERE p.account_number >= 3000 AND p.account_number <= 8999 AND v.date < date_trunc('year'::text, mo.month_start::timestamp with time zone)) AS retained_earnings,
            - sum(p.amount) FILTER (WHERE p.account_number >= 3000 AND p.account_number <= 8999 AND v.date >= date_trunc('year'::text, mo.month_start::timestamp with time zone)) AS result_ytd
           FROM months mo
             JOIN vouchers v ON v.date < (mo.month_start + '1 mon'::interval)
             JOIN postings p ON p.voucher_id = v.id
          GROUP BY mo.month_start
        )
 SELECT to_char(month_start::timestamp with time zone, 'YYYY-MM'::text) AS month,
    round(COALESCE(fixed_assets_net, 0::numeric), 2) AS fixed_assets_net,
    round(COALESCE(receivables, 0::numeric), 2) AS receivables,
    round(COALESCE(cash, 0::numeric), 2) AS cash,
    round(COALESCE(total_assets, 0::numeric) - COALESCE(fixed_assets_net, 0::numeric) - COALESCE(receivables, 0::numeric) - COALESCE(cash, 0::numeric), 2) AS other_assets,
    round(COALESCE(total_assets, 0::numeric), 2) AS total_assets,
    round(COALESCE(long_term_debt, 0::numeric), 2) AS long_term_debt,
    round(COALESCE(trade_payables, 0::numeric), 2) AS trade_payables,
    round(COALESCE(tax_payable, 0::numeric), 2) AS tax_payable,
    round(COALESCE(vat_net, 0::numeric), 2) AS vat_net,
    round(COALESCE(payroll_and_pension, 0::numeric), 2) AS payroll_and_pension,
    round(COALESCE(total_liabilities, 0::numeric) - COALESCE(long_term_debt, 0::numeric) - COALESCE(trade_payables, 0::numeric) - COALESCE(tax_payable, 0::numeric) - COALESCE(vat_net, 0::numeric) - COALESCE(payroll_and_pension, 0::numeric), 2) AS other_liabilities,
    round(COALESCE(total_liabilities, 0::numeric), 2) AS total_liabilities,
    round(COALESCE(share_capital, 0::numeric), 2) AS share_capital,
    round(COALESCE(retained_earnings, 0::numeric), 2) AS retained_earnings,
    round(COALESCE(result_ytd, 0::numeric), 2) AS result_ytd,
    round(COALESCE(share_capital, 0::numeric) + COALESCE(retained_earnings, 0::numeric) + COALESCE(result_ytd, 0::numeric), 2) AS total_equity,
    round(COALESCE(total_assets, 0::numeric) - COALESCE(total_liabilities, 0::numeric) - COALESCE(share_capital, 0::numeric) - COALESCE(retained_earnings, 0::numeric) - COALESCE(result_ytd, 0::numeric), 2) AS balance_check,
    (month_start + '1 mon'::interval - '1 day'::interval)::date > GREATEST(( SELECT max(vouchers.date) AS max
           FROM vouchers), ( SELECT max(orders.order_date) AS max
           FROM orders)) AS is_partial
   FROM base
  ORDER BY month_start;

-- ======================================================================
-- v_budget_vs_actual
-- reloptions: {security_invoker=true}
-- obj_description: NULL
CREATE VIEW public.v_budget_vs_actual AS
 WITH actual AS (
         SELECT to_char(p.date::timestamp with time zone, 'YYYY-MM'::text) AS month,
            p.account_number,
            p.department_id,
            sum(p.amount) AS actual_amount
           FROM postings p
          WHERE p.account_number >= 3000 AND p.account_number <= 7999 AND p.department_id IS NOT NULL
          GROUP BY (to_char(p.date::timestamp with time zone, 'YYYY-MM'::text)), p.account_number, p.department_id
        ), planned AS (
         SELECT (budgets.year || '-'::text) || lpad(budgets.month::text, 2, '0'::text) AS month,
            budgets.account_number,
            budgets.department_id,
            budgets.amount AS budget_amount
           FROM budgets
        )
 SELECT COALESCE(pl.month, ac.month) AS month,
    COALESCE(pl.account_number, ac.account_number) AS account_number,
    a.name AS account_name,
    COALESCE(pl.department_id, ac.department_id) AS department_id,
    d.name AS department_name,
    COALESCE(pl.budget_amount, 0::numeric) AS budget_amount,
    COALESCE(ac.actual_amount, 0::numeric) AS actual_amount,
    COALESCE(ac.actual_amount, 0::numeric) - COALESCE(pl.budget_amount, 0::numeric) AS variance_amount,
        CASE
            WHEN COALESCE(pl.budget_amount, 0::numeric) = 0::numeric THEN NULL::numeric
            ELSE round((COALESCE(ac.actual_amount, 0::numeric) - pl.budget_amount) / abs(pl.budget_amount) * 100::numeric, 2)
        END AS variance_pct
   FROM planned pl
     FULL JOIN actual ac ON ac.month = pl.month AND ac.account_number = pl.account_number AND ac.department_id = pl.department_id
     JOIN accounts a ON a.number = COALESCE(pl.account_number, ac.account_number)
     JOIN departments d ON d.id = COALESCE(pl.department_id, ac.department_id);

-- ======================================================================
-- v_headcount_monthly
-- reloptions: {security_invoker=true}
-- obj_description: NULL
CREATE VIEW public.v_headcount_monthly AS
 SELECT to_char(date::timestamp with time zone, 'YYYY-MM'::text) AS month,
    count(DISTINCT employee_id) AS active_employees
   FROM hour_entries
  GROUP BY (to_char(date::timestamp with time zone, 'YYYY-MM'::text))
  ORDER BY (to_char(date::timestamp with time zone, 'YYYY-MM'::text));

-- ======================================================================
-- v_invoice_status
-- reloptions: {security_invoker=true}
-- obj_description: NULL
CREATE VIEW public.v_invoice_status AS
 SELECT o.id AS order_id,
    s.st AS invoice_status,
    s.st = 'OVERDUE'::text AS is_overdue,
    o.invoice_date + o.invoices_due_in AS payment_due_date,
        CASE
            WHEN o.write_off_voucher_id IS NULL AND m.open_amount <= 0.005 AND m.paid_amount > 0::numeric THEN m.last_payment_date
            ELSE NULL::date
        END AS paid_date,
    COALESCE(o.write_off_voucher_id IS NULL AND m.open_amount <= 0.005 AND m.paid_amount > 0::numeric AND m.last_payment_date > (o.invoice_date + o.invoices_due_in + 7), false) AS paid_late,
    o.write_off_voucher_id,
    o.status = 'WRITTEN_OFF'::text AND o.write_off_voucher_id IS NULL AS write_off_pending,
        CASE
            WHEN o.status = 'WRITTEN_OFF'::text AND o.write_off_voucher_id IS NULL THEN o.invoice_date + o.invoices_due_in + 120 +
            CASE EXTRACT(isodow FROM o.invoice_date + o.invoices_due_in + 120)
                WHEN 6 THEN 2
                WHEN 7 THEN 1
                ELSE 0
            END
            ELSE NULL::date
        END AS write_off_planned_date,
    m.gross_amount,
    m.credited_amount,
    m.paid_amount,
    m.interest_amount,
    m.written_off_amount,
    m.open_amount,
    o.write_off_voucher_id IS NULL AND m.paid_amount > 0::numeric AND m.open_amount > 0.005 AS is_partially_paid,
    m.first_payment_date
   FROM orders o
     CROSS JOIN LATERAL ( SELECT g.gross_amount,
            g.credited_amount,
            g.paid_amount,
            g.interest_amount,
            g.written_off_amount,
            round(g.gross_amount - g.credited_amount - g.paid_amount - g.written_off_amount, 2) AS open_amount,
            g.first_payment_date,
            g.last_payment_date
           FROM ( SELECT COALESCE(( SELECT sum(ol.amount_currency) AS sum
                           FROM order_lines ol
                          WHERE ol.order_id = o.id), 0::numeric) AS gross_amount,
                    COALESCE(( SELECT sum(cn.gross_amount) AS sum
                           FROM credit_notes cn
                          WHERE cn.order_id = o.id), 0::numeric) AS credited_amount,
                    COALESCE(( SELECT sum(b.amount - b.interest_amount) AS sum
                           FROM bank_transactions b
                          WHERE b.order_id = o.id AND b.transaction_type::text = 'INCOMING'::text), 0::numeric) AS paid_amount,
                    COALESCE(( SELECT sum(b.interest_amount) AS sum
                           FROM bank_transactions b
                          WHERE b.order_id = o.id AND b.transaction_type::text = 'INCOMING'::text), 0::numeric) AS interest_amount,
                    COALESCE(( SELECT - sum(p.amount)
                           FROM postings p
                          WHERE p.voucher_id = o.write_off_voucher_id AND p.account_number = 1500), 0::numeric) AS written_off_amount,
                    ( SELECT min(b.date) AS min
                           FROM bank_transactions b
                          WHERE b.order_id = o.id AND b.transaction_type::text = 'INCOMING'::text) AS first_payment_date,
                    ( SELECT max(b.date) AS max
                           FROM bank_transactions b
                          WHERE b.order_id = o.id AND b.transaction_type::text = 'INCOMING'::text) AS last_payment_date) g) m
     CROSS JOIN LATERAL ( SELECT
                CASE
                    WHEN o.write_off_voucher_id IS NOT NULL THEN 'WRITTEN_OFF'::text
                    WHEN m.open_amount <= 0.005 THEN
                    CASE
                        WHEN m.paid_amount > 0::numeric THEN 'PAID'::text
                        ELSE 'CREDITED'::text
                    END
                    WHEN (o.invoice_date + o.invoices_due_in +
                    CASE EXTRACT(isodow FROM o.invoice_date + o.invoices_due_in)
                        WHEN 6 THEN 2
                        WHEN 7 THEN 1
                        ELSE 0
                    END) < GREATEST(( SELECT max(vouchers.date) AS max
                       FROM vouchers), ( SELECT max(orders.order_date) AS max
                       FROM orders)) THEN 'OVERDUE'::text
                    ELSE 'OPEN'::text
                END AS st) s;

-- ======================================================================
-- v_pl_monthly
-- reloptions: {security_invoker=true}
-- obj_description: NULL
CREATE VIEW public.v_pl_monthly AS
 WITH invoiced AS (
         SELECT date_trunc('month'::text, o.order_date::timestamp with time zone) AS month_start,
            sum(ol.amount_excluding_vat_currency) AS invoiced
           FROM orders o
             JOIN order_lines ol ON ol.order_id = o.id
          GROUP BY (date_trunc('month'::text, o.order_date::timestamp with time zone))
        ), credited AS (
         SELECT date_trunc('month'::text, credit_notes.credit_date::timestamp with time zone) AS month_start,
            sum(credit_notes.net_amount) AS credited
           FROM credit_notes
          GROUP BY (date_trunc('month'::text, credit_notes.credit_date::timestamp with time zone))
        ), revenue_cte AS (
         SELECT COALESCE(i.month_start, c_1.month_start) AS month_start,
            COALESCE(i.invoiced, 0::numeric) - COALESCE(c_1.credited, 0::numeric) AS revenue,
            COALESCE(c_1.credited, 0::numeric) AS credited
           FROM invoiced i
             FULL JOIN credited c_1 ON i.month_start = c_1.month_start
        ), cost_cte AS (
         SELECT date_trunc('month'::text, v.date::timestamp with time zone) AS month_start,
            sum(p.amount) FILTER (WHERE p.account_number >= 5000 AND p.account_number <= 5999) AS labor_cost,
            sum(p.amount) FILTER (WHERE p.account_number >= 6000 AND p.account_number <= 7999) AS operating_cost,
            sum(p.amount) FILTER (WHERE p.account_number >= 4000 AND p.account_number <= 4999) AS cogs,
            sum(p.amount) FILTER (WHERE p.account_number >= 6000 AND p.account_number <= 6099) AS depreciation,
            sum(p.amount) FILTER (WHERE p.account_number >= 8000 AND p.account_number <= 8299) AS financial_cost,
            sum(p.amount) FILTER (WHERE p.account_number >= 8300 AND p.account_number <= 8399) AS tax_cost
           FROM vouchers v
             JOIN postings p ON p.voucher_id = v.id
          GROUP BY (date_trunc('month'::text, v.date::timestamp with time zone))
        )
 SELECT to_char(COALESCE(r.month_start, c.month_start), 'YYYY-MM'::text) AS month,
    round(COALESCE(r.revenue, 0::numeric), 2) AS revenue,
    round(COALESCE(c.labor_cost, 0::numeric), 2) AS labor_cost,
    round(COALESCE(c.operating_cost, 0::numeric), 2) AS operating_cost,
    round(COALESCE(c.cogs, 0::numeric), 2) AS cogs,
    round(COALESCE(r.revenue, 0::numeric) - COALESCE(c.labor_cost, 0::numeric) - COALESCE(c.operating_cost, 0::numeric) - COALESCE(c.cogs, 0::numeric), 2) AS operating_result,
    (COALESCE(r.month_start, c.month_start)::date + '1 mon'::interval - '1 day'::interval)::date > GREATEST(( SELECT max(vouchers.date) AS max
           FROM vouchers), ( SELECT max(orders.order_date) AS max
           FROM orders)) AS is_partial,
    round(COALESCE(c.depreciation, 0::numeric), 2) AS depreciation,
    round(COALESCE(r.revenue, 0::numeric) - COALESCE(c.labor_cost, 0::numeric) - COALESCE(c.operating_cost, 0::numeric) - COALESCE(c.cogs, 0::numeric) + COALESCE(c.depreciation, 0::numeric), 2) AS ebitda,
    round(- COALESCE(c.financial_cost, 0::numeric), 2) AS financial_result,
    round(COALESCE(c.tax_cost, 0::numeric), 2) AS tax,
    round(COALESCE(r.revenue, 0::numeric) - COALESCE(c.labor_cost, 0::numeric) - COALESCE(c.operating_cost, 0::numeric) - COALESCE(c.cogs, 0::numeric) - COALESCE(c.financial_cost, 0::numeric) - COALESCE(c.tax_cost, 0::numeric), 2) AS net_result,
    round(COALESCE(r.credited, 0::numeric), 2) AS credit_notes
   FROM revenue_cte r
     FULL JOIN cost_cte c ON r.month_start = c.month_start
  ORDER BY (to_char(COALESCE(r.month_start, c.month_start), 'YYYY-MM'::text));

-- ======================================================================
-- v_sales_flat
-- reloptions: {security_invoker=true}
-- obj_description: NULL
CREATE VIEW public.v_sales_flat AS
 SELECT o.id AS order_id,
    o.customer_id,
    o.order_date,
    o.invoice_date,
    c.name AS customer_name,
    c.customer_number,
    c.segment,
    c.city,
    c.postal_code,
    c.nace_code,
    c.nace_name,
    ol.count,
    ol.unit_price_excluding_vat_currency,
    ol.amount_excluding_vat_currency,
    ol.amount_currency AS amount_including_vat_currency
   FROM orders o
     JOIN customers c ON c.id = o.customer_id
     JOIN order_lines ol ON ol.order_id = o.id;
