# Dashboard prompt, round 4 step 6 (generator changes of 2026-11-29: departments, projects, budget against actual)

Paste everything below the line into a Claude Code session opened in the **dashboard repo** (not in the generator repo).

---

## Task

The NorFinGen generator and its production database were changed again on 2026-11-29 (already deployed, all history regenerated). Adapt the
Streamlit dashboard to it. Work in the order A → B → C → D and stop after each step so I can review. Do not run git commands, only propose
them (commit messages fully in English, no `Co-Authored-By` trailer). Never print the database URL or any token. Read-only access to the data
is enough; do not modify the generator or the database. Keep the existing style, the EN/PL/NO switch and dark mode working: every new text
must exist in all three languages.

## What changed in the data (facts, deployed and verified)

1. **No amount changed.** Every account keeps its monthly total to the cent, voucher numbers did **not** move, EBIT margin by year is the same as
   before (-37.8 / 10.6 / 9.6 / 6.4 / 1.1 / 0.7 / 4.9 / 6.7 % for 2019-2026). What changed is that ledger lines are now **split and labelled**: the
   number of rows in `postings` / `Postingi_GL` grew from about 20 000 to 31 556 (the payroll accounts are booked once per department and project).
   Anything that counts postings, or assumes one line per account per voucher, must be re-checked; sums by account are unaffected.
2. **Department on every operating line.** `Postingi_GL` has two new columns at the end: `department_id` and `project_id` (`postings.department_id`,
   `postings.project_id`). Departments (table `departments`): 1 Salg, 2 Leveranse, 3 Teknologi, 4 Økonomi. Every line of accounts 3000-7999 has a
   department; no other account has one (financial items 8xxx, tax 8300 and the balance sheet have none). The rule:
   - Revenue 3000 (and credit notes against it) → **1 Salg**.
   - Labour 5000 / 5099 / 5400 / 5420 → the department of the employee paid (one line per department and project).
   - 4290, 4292 → **2 Leveranse**; 4291, 6410, 6540 → **3 Teknologi**; 7000, 7320, 7420 → **1 Salg**.
   - Overhead (5900, 6015 depreciation, 6300 rent, 6600, 6700, 6800, 6900, 7350, 7500, 7790, 7830 loss on receivables) → **4 Økonomi** (the
     administration cost centre).
   So a department's result is `-SUM(amount)` over its operating lines: Salg is the only department with revenue, the others are cost centres. Reference
   for 2024 (result = -sum of the lines, in tys. NOK): Salg +31 599, Leveranse -20 184, Teknologi -7 129, Økonomi -4 057, total +230 (= EBIT).
3. **Project on revenue and labour.** `project_id` (= `projects.id`, 1:1 with the customer: PRJ = customer) is set on
   - the revenue line 3000 of an invoice when the customer's project has started on the invoice date, and on the credit note against it (the same
     project as the invoice): all 1 987 revenue lines have one, 50 projects;
   - the labour cost 5000 / 5099 / 5400 / 5420, in proportion to the hours the employee logged on projects that month (`hour_entries.project_id`); the
     hours on no project (internal work, sickness, leave) leave that share without a project. 23.3 % of the payroll carries a project (12 676 lines).
   So **project revenue = `-SUM(amount)` of account 3000 by `project_id`, project labour cost = `SUM(amount)` of 5000/5099/5400/5420 by `project_id`**,
   and a project margin (revenue - labour) is meaningful; other costs (COGS, overhead) are not allocated to projects.
4. **A yearly budget** (new table `budgets`, new view `v_budget_vs_actual`, new sheet `Budzet_vs_wykonanie`): by month, operating account (3000-7999)
   and department, **in the ledger's sign (cost positive, revenue negative)**, 2 369 rows for **2020-2026; there is no budget for 2019** (founding
   year). The view has `month` (YYYY-MM), `account_number`, `account_name`, `department_id`, `department_name`, `budget_amount`, `actual_amount`,
   `variance_amount` (= actual - budget) and `variance_pct` (NULL without a budget); 2 813 rows. Reading the variance: for a **cost** a positive
   variance is an overspend; for **revenue** (negative sign) a negative variance is more revenue than planned. It is written once on 1 January from the
   previous year's ledger and the roster, never revised. The plan: revenue = last year x (1 + planned growth 2020 +130 %, then +15 / +20 / +22 / +18 / +15 /
   +14 %) spread evenly; delivery cost = planned revenue x last year's cost ratio; labour from the roster (3 % raise from July, no sickness, June planned
   like any month); other 6xxx/7xxx = the same month last year + 3 %. **Not budgeted:** 7830 loss on receivables and 6015 depreciation (so they show a
   variance with a zero budget).
5. **Reference values, revenue budget against actual** (mln NOK, net revenue): 2020 16.41 vs 17.49, 2021 20.11 vs 19.80, 2022 23.75 vs 23.30, 2023 28.43
   vs 29.66, 2024 35.00 vs 34.40, 2025 39.55 vs 39.80. **Operating result budget vs actual** (-sum, mln): 2020 0.73 / 1.86, 2021 1.89 / 1.89, 2022 1.50 /
   1.48, 2023 0.09 / 0.34, 2024 1.75 / 0.23 (the loss of an enterprise client was not in the plan), 2025 1.02 / 1.96.
6. **Caveat on the current year.** The data ends on 2026-11-27 and month-end postings (payroll, COGS accrual, depreciation) of a month are booked on its
   last working day, so the running month is incomplete: compare budget and actual only for **closed months** (up to 2026-10), otherwise November looks
   like a huge underspend on costs. The 2026 budget is for the whole year; show year-to-date budget (months up to the last closed one), not the annual one.

## Step A: find and adapt what the new rows can break

1. List every query and page that reads `postings` / `Postingi_GL` (counts of lines, averages per line, top-N lines, drill-downs by voucher,
   payroll and headcount pages, salary by department). Show me the list first.
2. Sums by account or month are unchanged: confirm it for the main ones (P&L by account, labour cost, operating cost) against the previous numbers. Anything
   that took "the" 5000 line of a voucher, or counted payroll lines as "people" or "payslips", is now wrong: fix it (payroll lines are per department and
   project, not per person).
3. If the dashboard computes costs per department from `employees.department_id` + payslips, check it against the new `department_id` on the ledger lines
   (labour 5000 per department and month equals the "Fast lønn" of that department's payslips, to the cent); tell me which source you now use and why.
4. Verify: P&L totals and EBIT margin by year unchanged (within 0.1 point), number of vouchers 7 713 (+ the days added since), postings 31 556 at the
   reference date.

## Step B: department view (new page or section "Departments")

- Selector for year / period and department(s); KPI cards: revenue (Salg), delivery cost, labour cost, other cost and the **result per department** (the
  cost centres have a negative result by construction: say so in a translated footnote).
- Chart: cost per department by month or year, stacked by account group (labour 5xxx, delivery 4xxx, other 6xxx-7xxx); headcount and cost per head by
  department (labour cost / employees from `v_headcount_monthly` or the payroll data).
- Table: account x department for the selected period with the totals reconciling to the P&L.
- Verify: sum over departments = the P&L operating result of the period; per-department figures for 2024 as in item 2.

## Step C: budget against actual (new page "Budget")

- Data: `v_budget_vs_actual` (or the sheet `Budzet_vs_wykonanie`). Filters: year (2020-2026), department, account group; **no 2019**; only closed months for
  the year to date (item 6).
- KPI cards: revenue budget vs actual and variance %, cost budget vs actual, operating result budget vs actual with the sign rule of item 4 spelled out
  (colour: a cost above budget red, revenue above budget green; use `variance_amount` with the sign convention, do not flip it silently).
- Charts: monthly budget vs actual (lines or bars) for revenue and for total cost; a variance bar chart by account (top over- and underspends) and by
  department; a waterfall from the budgeted to the actual operating result for a chosen year (2024: budget 1.75 mln → actual 0.23 mln) with the largest
  account variances as steps.
- Table by account and department with budget, actual, variance, variance %; show `not budgeted` where the budget is 0 (7830, 6015).
- Footnote (translated): how the budget is made (previous year plus planned growth, roster-based labour, never revised, none for 2019) and that the plan did
  not anticipate one-off events (the enterprise client lost in 2023-24).
- Verify: yearly revenue budget/actual as in item 5 (within 0.01 mln); operating result per year as in item 5.

## Step D: projects (section on the Clients page or a new page "Projects")

- One row per project (50, named `IT-tjenester - <customer>`): customer, start date, revenue (3000 by `project_id`), project labour cost, **project margin**
  and margin %, hours logged on it (`hour_entries.project_id`), cost per hour vs revenue per hour. Cumulative revenue and margin over time for a chosen
  project; ranking of projects by margin; a note (translated) that only labour is allocated to a project, COGS and overhead are not.
- Check that the sum of project revenue = total revenue of the period, and that project labour cost = 23.3 % of the labour accounts overall (the rest has
  no project: internal work, sickness, leave).
- Where the dashboard already shows hours per project or per customer, reconcile hours with the labour cost shown here (cost follows hours).

## Definition of done

For each step: a short description of the change, a screenshot of every changed page (EN and one other language), and the proposed English commit message.
Reference values (data up to 2026-11-27; the daily job adds new days, so counts can be slightly higher when you check, the yearly figures for 2019-2025 do
not change): vouchers 7 713 contiguous from 1 (voucher numbers unchanged by this step); postings 31 556, of which 12 676 with a project; budgets 2 369 rows
(2020-2026), `v_budget_vs_actual` 2 813 rows; revenue and result budget vs actual as in items 2 and 5; EBIT margin by year unchanged; bank balance minimum
829 588.52 NOK; sales-invoice statuses unchanged (PAID 1875 / OPEN 51 / OVERDUE 10 / WRITTEN_OFF 8 / CREDITED 11).
