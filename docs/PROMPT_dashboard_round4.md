# Dashboard prompt, round 4 (generator changes of 2026-11-27: depreciation, pension, income tax, balance sheet, margin recalibration)

Paste everything below the line into a Claude Code session opened in the **dashboard repo** (not in the generator repo).

---

## Task

The NorFinGen generator and its production database were changed on 2026-11-27 (already deployed, all history regenerated). Adapt the
Streamlit dashboard to it. Work in the order A → B → C → D and stop after each step so I can review. Do not run git commands, only
propose them (commit messages fully in English, no `Co-Authored-By` trailer). Never print the database URL or any token. Read-only access
to the data is enough; do not modify the generator or the database. Keep the existing style, the EN/PL/NO switch and dark mode working:
every new text must exist in all three languages.

## What changed in the data (facts, deployed and verified)

1. **View `v_pl_monthly` has five new columns, appended after `is_partial`:** `depreciation` (account 60xx), `ebitda`, `financial_result`
   (interest etc., income positive, cost negative), `tax` (income tax, positive) and `net_result`. **`operating_result` is now EBIT**: the
   depreciation sits INSIDE `operating_cost`, so nothing you already compute from the old columns breaks, but "profit" must be labelled
   (EBIT / operating result vs net result after financial items and tax). The REST API `/pl/monthly` returns the same new fields.
2. **New view `v_balance_monthly` and export sheet `Bilans_miesiecznie`: the balance sheet at the END of every month**, cumulative since the
   first voucher. Columns: `month`, `fixed_assets_net`, `receivables`, `cash`, `other_assets`, `total_assets`, `long_term_debt` (the owner loan),
   `trade_payables`, `tax_payable`, `vat_net`, `payroll_and_pension`, `other_liabilities`, `total_liabilities`, `share_capital`,
   `retained_earnings` (results of the EARLIER calendar years: nothing is closed in the ledger), `result_ytd` (current year to the month end),
   `total_equity`, `balance_check` (assets − liabilities − equity, **0.00 in every month**) and `is_partial` (the month in progress: payroll and COGS are
   booked at month end, so its equity and cash are not final; mark it like the other charts).
3. **New accounting entries** (all booked by the generator): fixed assets (account 1200) are depreciated over 5 years (`6015` / `1209`); a mandatory
   pension (OTP) of 2 % of gross pay is accrued with each payroll (`5420` is in `labor_cost`, liability `2950`) and paid quarterly; 22 % income tax is
   booked on 31 December (`8300` / `2500`) and paid in two equal instalments on 15 February and 15 April of the next year. The 2019 start-up loss is
   carried forward, so tax appears only from 2021 (2021: 178 k, 2022: 267 k, 2023: 53 k, 2024: 44 k, 2025: 424 k NOK).
4. **Margin recalibration:** EBIT margin by full year is now −35.2 / 10.9 / 9.7 / 5.7 / 1.1 / 0.7 / 4.9 / 6.7 % for 2019–2026 (3.7 % over the whole
   period; it used to slide evenly from 16 % to 0 %). COGS is 31 → 41 % of revenue (it was 31 → 56 %), a volume discount at the distributors.
5. **Monthly revenue is no longer almost linear:** usage-based Azure, project-driven security work and a quiet July and December; yearly revenue
   is unchanged. Operating costs have spikes (annual licences in January, audit in spring, marketing, repairs, recruitment fees).
6. **Team:** 22 employees on the roster (5 new: E18 IT Consultant 2024-03, E19 Developer 2025-06, E20 IT Specialist 2026-03, E21 Senior IT Consultant
   2026-06, E22 Developer 2026-09); 21 of them log hours (E05, the System Architect, never does: documented exception). Raises are individual (1–5 %).
7. **Voucher numbers changed again:** `voucher_number` equals `vouchers.id`, and new vouchers (depreciation, OTP, tax, extra costs) were inserted in
   the history. Anything that stores or links voucher numbers must be re-checked.
8. **Payments of tax, pension and the owner-loan instalments are `BANK` vouchers without a row in `bank_transactions`.** Any chart built from
   `bank_transactions` (Operations → Cash flow) therefore misses them.

## Step A: P&L pages (Overview, Time Analysis)

1. List every query that reads `v_pl_monthly` or computes profit. Show me the list first.
2. Decide and label **what "Profit" means**: on Overview show EBIT (`operating_result`) and, next to it, net result after financial items and tax
   (`net_result`); the margin KPI says which of the two it is. Use only full months (`WHERE NOT is_partial`).
3. Add to the monthly P&L chart the new series on demand: `depreciation`, `ebitda`, `financial_result`, `tax`, `net_result`. Keep the existing
   look; the month in progress keeps its grey band.
4. Verify: EBIT margin by year equals the values in item 4 above (within 0.1 point), tax by year equals item 3.

## Step B: new page "Balance sheet" (from `v_balance_monthly`)

- KPI cards for the latest FULL month: total assets, total equity, equity ratio (equity / assets), net debt (owner loan minus cash).
- Stacked area (or bars) of assets by type over time (`fixed_assets_net`, `receivables`, `cash`, `other_assets`) and a second chart of liabilities plus
  equity (`long_term_debt`, `trade_payables`, `tax_payable`, `vat_net`, `payroll_and_pension`, `other_liabilities`, `share_capital`,
  `retained_earnings`, `result_ytd`). Mark the month in progress (`is_partial`).
- A small "Balance check" line that shows `max(abs(balance_check))` over all months and the text "balanced" when it is 0.00.
- Explain in a footnote, translated: equity is negative at the start because of the start-up loss (financed by the owner loan); retained earnings
  are the results of earlier years because the ledger is not closed.
- Fixed assets net of depreciation: show the cost and the accumulated depreciation separately if easy (accounts 1200 and 1209 from the GL).

## Step C: cash flow and voucher numbers

1. **Rebuild Operations → Cash flow from the ledger instead of `bank_transactions`:** inflow and outflow of the bank account 1910 per month, so tax,
   pension and loan payments are included. SQL: `SELECT TO_CHAR(v.date,'YYYY-MM') AS month, SUM(p.amount) FILTER (WHERE p.amount > 0) AS inflow,
   -SUM(p.amount) FILTER (WHERE p.amount < 0) AS outflow FROM vouchers v JOIN postings p ON p.voucher_id = v.id WHERE p.account_number = 1910
   GROUP BY 1 ORDER BY 1`. The month in progress keeps its band. The bank balance (Liquidity) must not change.
2. Search for anything that uses `voucher_number` as a stable identifier (deep links, URL parameters, cached lookups) and clear or fix it, or tell me where
   it persists.

## Step D: staffing and the rest (optional, after A–C are reviewed)

- Staffing / Utilization: the five new employees appear automatically; check the charts still read well with 21 people who log hours and that the
  hire dates are visible (headcount over time as a step line).
- Receivables, VAT and COGS pages need no change, but check them once against the reference values below.
- Add to Time Analysis a short note that July and December are structurally quieter (seasonality), so a dip there is not an anomaly.

## Definition of done

For each step: a short description of the change, a screenshot of every changed page (EN and one other language), and the proposed English commit
message. Reference values (data up to 2026-11-24; the daily job adds new days, so counts can be a little higher when you check, the yearly figures
below for 2019–2025 do not change): EBIT margin by year as in item 4, tax by year as in item 3, 22 employees, `balance_check` 0.00 in every month, bank
balance minimum 832 794 NOK, written-off invoices 9 at most (the last one books on 2026-12-23), voucher numbers contiguous from 1.
