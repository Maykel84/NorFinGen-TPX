# Project History

A phase-by-phase account of how NorFinGen evolved from a basic
Tripletex-schema generator into a fully calibrated, market-realistic
financial simulator with a live, daily-growing dataset.

## Foundation (v5.0–v5.1)

Service catalog (S01–S04), customer/service metadata in Supabase,
row-level security, per-service pricing.

## Cost realism (v5.2–v5.3)

Client base scaled 12→50, new cost categories (canteen, representation,
travel, equipment), Norwegian holiday-pay (feriepenger) audit and fix.

## Market recalibration (v5.5–v5.6)

Pricing and headcount recalibrated against real Norwegian IT services
companies (Brønnøysundregistrene public filings) — headcount reduced
38→17, a three-bucket cost model (labor, opex, COGS pass-through)
introduced to match real-market margins (5.5–9%, down from an initial
14–21%). Industry classification (NACE/SN2007) added for the company
and all customers.

## Data integrity fixes (v5.10)

Found and fixed two independent bugs: 21 orphaned employee records
left over from a prior headcount reduction, and a structural gap where
payroll never generated outgoing bank transactions.

## Variability layer (v5.11–v5.13)

A stochastic life-events engine — client-level events (temporary
hardship, expansion/reduction, bankruptcy, one-off projects),
company-level events (equipment purchases, unprofitable quarters,
supplier renegotiation), a historically-grounded COVID-2020 slowdown,
and a major deliberate incident: the permanent loss of a large,
long-tenured Enterprise client, whose multi-year margin impact was
accepted as a realistic structural outcome rather than artificially
offset.

## Data safety review (post-v5.13, unreleased)

Audited all 8 supplier names against the public Brønnøysundregistrene
registry — several already matched real, well-known Norwegian vendors
(Microsoft, Telenor), one typo was corrected against a real match, and
one fully fictional supplier was replaced with a recognizable brand.
Formalized the governing rule: suppliers may be real, named companies
(money flows *to* them); customers must always remain fictional (money
would flow *from* them, which would misattribute invented results to a
real company). A companion client-name audit was scoped for a future
session and has not yet been run.

## Accounting audit (2026-11-16)

A six-phase audit of the ledger model, applied in order and each verified against a full regeneration:
(1) the month still in progress is flagged (`is_partial` in `v_pl_monthly`), not pro-rated, and every yearly / trailing
KPI uses full months only; (2) pass-through COGS is booked net with 25 % input VAT (2710), the liability to the supplier
is the gross amount; (3) share capital of 500 000 NOK plus a 3.5 mln NOK owner loan (2290, 5 % p.a., 60 monthly
instalments from 2021-01, interest on 8150), which removed the negative bank balance of the early years; (4) receivables
that stay unpaid are written off 120 days after the due date on 7830 "Tap på krav" (net cost, VAT correction on 2700,
gross out of 1500), one voucher per order; (5) the invoice status is derived from what really happened (paid / open /
overdue / written off) instead of copied from the customer's modelled behaviour, and operating costs and VAT settlements
follow a realistic calendar; (6) typed Excel cells (real dates, booleans, text postal codes). The ledger checks grew from 13
to 20 SQL tests. The same pipeline still produces history, the daily cron and catch-up.

## Review round 2 (2026-11-17)

Found while reviewing the dashboard and the 15 November export: (1) an invoice must never read WRITTEN_OFF before the
write-off voucher exists. Order 1761 is bad debt whose write-off date is 2026-12-23; the raw `orders.status` (the generator's
intent) already said WRITTEN_OFF. The state is now derived in one place, the view `v_invoice_status` (with
`write_off_pending`), the exports read it, and a test (T22) ties every written-off invoice to its voucher to the cent;
(2) COGS payments skipped months (accrual + 30 days landed on the 1st of the month after next, so some months had no
payment and the next had two); the due date is now the last working day of the month after the accrual, exactly one
payment per supplier per month (T21); (3) COGS went to two suppliers only. It is now split between six real companies
(Microsoft, Crayon, SoftwareOne for licences; Ingram Micro, Atea, Proact for tools and hardware), the largest carrying
a third; amounts, margins and VAT rules did not move, which golden hashes of the monthly totals prove (T23 guards the
distribution). Two review notes need no change: interest on the owner loan (8150, 794 792 NOK) is deliberately outside the
operating result, and the architect without hours (E05) is the documented, deliberate exception. Ledger checks: 26.

## Review round 3 (2026-11-24)

The export of 24 November confirmed the round-2 fixes. What it found was a type problem in the Excel export only: a NULL was
written as an empty text cell, so id and date columns that contain blanks (`customer_id`, `supplier_id`, `paid_date`) mixed
text and numbers or dates. A NULL is now a truly empty cell and identifiers are whole numbers. The database types were right
all along, the postal codes were stored as text, and the fractional quantities are the deliberate consulting hours. One
check waits for a date: the write-off of order 1761 is planned for 2026-12-23 and must book on that day.

## Review round 4 (2026-11-25, in progress)

A completeness and realism round: what the generator still lacks compared with a real ERP / bookkeeping system (balance sheet,
depreciation, income tax, mandatory pension, currencies, analytical dimensions) and a controlled amount of the dirt real data
carries. Six steps, each with its own acceptance test, run in this order: (1) a verification script, (2) the missing
accounting structure, (3) natural variability in the clean data, (4) document-level dirt, (5) currencies, (6) dimensions.

Decisions taken on 2026-11-25, before any implementation:
- **D1, target margin:** recalibrate top-down (target EBIT margin 3-7 % with a +-2 point yearly spread, then the cost budget, then
  headcount), keeping the dip after the loss of the large client in 2023-24 and the recovery in 2025-26. Depreciation and pension
  take about 1-1.5 points off the margin, so without this 2024-25 would turn negative.
- **D2, dirt:** two profiles of the same seed: `clean` (default, for the dashboard and the invariants) and `dirty` (the same data
  plus injected anomalies with a ground-truth table `dq_ground_truth`). Production stays clean.
- **D3, currencies:** yes: EUR and USD supplier invoices with historical NOK rates, realised gains and losses (8060 / 8160) and
  period-end revaluation, rates in `ref_currencies`.
- **D4, tax:** yes: 22 % income tax with losses carried forward (the 2019 loss reduces 2020-21), no deferred tax.

Step 2 is done: the structure a real set of books has and the generator lacked. Fixed assets (account 1200) are depreciated
straight line over five years; 2 % mandatory pension (OTP) is accrued with every payroll and paid quarterly; 22 % income tax is booked
on 31 December with losses carried forward (the 2019 start-up loss covers 2020 and part of 2021) and paid in two equal instalments
on 15 February and 15 April; and a new sheet `Bilans_miesiecznie` gives the balance sheet at every month end, which balances to the
cent. The P&L gained depreciation, EBITDA, financial result, tax and net result. Pension and depreciation take the EBIT margin of
2024-25 to -0.5 % and -1.0 %, as anticipated in D1: the margin recalibration is the next step. Ledger checks: 37.

Step 3 is done, together with the margin recalibration of D1. The monthly revenue now breathes (usage-based Azure, project-driven
security work, a quiet July and December; zero-sum over a year, +0.003 % on the yearly total), the operating costs have spikes (annual
licences in January, the auditor in spring, marketing, repairs, a recruitment fee for every hire), raises are individual instead of a flat
3 %, and the team grows again after 2023 (five hires). The pass-through COGS got a volume discount that grows with the portfolio, which was
the real reason for the old "even slide": COGS had risen from 31 % to 56 % of revenue because it is a fixed rate per customer. The EBIT margin by
year is now -35.2 / 10.9 / 9.7 / 5.7 / 1.1 / 0.7 / 4.9 / 6.7 % (2019-2026) against the agreed target of -35 / 11 / 9.5 / 6 / 1.3 / 1.0 / 4.5 / 6.5 %,
3.7 % over the whole period (industry benchmark 4.2 %), with the dip of 2023-24 after the loss of the large client and the recovery
afterwards. The tool `tools/calibrate.py` computes that curve in memory in a second, which is how the levers were tuned. Departures, notice
periods and overtime, and the optional dividend, were left out. Ledger checks: 37.

Step 4 is split in two (decision of 2026-11-29): **4a** is what a real set of books contains whatever the data quality, so it lives in
the default profile `clean` and goes to production; **4b** is the dirt proper (duplicates, wrong postings, vouchers that do not balance,
dirty master data) with the ground-truth table `dq_ground_truth`, generated into a LOCAL database and an export file only, never into
production or the API (decision of the same day). Step 4a is done in code and checked locally: about 1.7 % of the invoices get a credit
note (a third of them full, the rest 10-60 %; dated 5 days after the invoice up to the day before the due date, so the customer pays the
reduced amount; revenue falls by about 1 % and the ledger and `PL_miesiecznie` are net of it), about 11 % of the invoices are now paid after
the due date (it was 1.7 %; 8-9 days late on average, a few chronic late payers among the customers), about 4 % are paid in two instalments with an open
balance in between, a payment 15+ days late carries default interest on the new account 8050 (a financial income, below EBIT), and 40 %
of the write-offs lodge a claim in the bankruptcy estate: only the lost part is written off and the estate pays a dividend 6-12 months
later. The view `v_invoice_status` now tracks the money per invoice (`credited_amount`, `paid_amount`, `open_amount` = the invoice's
share of the receivable) and has a new status `CREDITED`; two new sheets `Noty_kredytowe` and `Platnosci_klientow`. The credit notes take
about one point off the EBIT margin, so the COGS volume discount was nudged (0.975 in 2020-22, and slightly lower in 2023-26) to keep the
curve of D1: EBIT by year -37.8 / 10.6 / 9.6 / 6.4 / 1.1 / 0.7 / 4.9 / 6.7 % (2019, the start-up year, is left about 2.6 points lower).
Ledger checks: 42 (new: T30 credit notes, T31 receipts, T32 lateness 10-15 % and 5-10 days, T33 interest, T34 estate claims; T3-T5, T19,
T20 and T22 rewritten for notes, instalments and claims). Not modelled: a credit note after the payment (a refund), reminder fees,
interest on the instalment balance of an invoice that is credited.

Step 5 is done in code and checked locally (decision of 2026-11-29: prices stay in NOK, only the documents of two suppliers get a currency).
Microsoft Norge invoices in USD and Crayon in EUR, with the REAL Norges Bank daily rate of the business day before the booking day
(`ref_currencies`, 1997 days, 2018-12 to 2026-11); the NOK amounts, the margins and every total are unchanged. A foreign document is paid in the foreign amount at the
rate of the day before the payment day, and the difference to the booked amount is the realised exchange difference (8160 loss, 8060 gain, below EBIT; 8-81 tys. NOK a year each
way); at every 31 December the open foreign liabilities are revalued to the closing rate and the entry is reversed on the first working day of January. EBIT margins are untouched
(-37.8 / 10.6 / 9.6 / 6.4 / 1.1 / 0.7 / 4.9 / 6.7 %); tax and the bank balance move slightly (bank minimum 829 589). Ledger checks: 43 (new: T35 currencies; T8 knows the year-end
revaluation). Not modelled: foreign VAT / reverse charge.

Step 1 is done: `tools/verify.py`, a read-only script (it runs against production as safely as against a local database) that
prints PASS/FAIL for every ledger invariant (all of `tests/gl_checks.sql`) and for the data-quality fields of an ERP quality
report (vouchers without lines, unbalanced vouchers by count and by sum, invoices without lines, P&L = ledger in every month) and
writes `docs/verify_<date>.md`. On the data of 2026-11-24 it reports 31/31 PASS.

Step 6 is done in code and checked locally (decision of 2026-11-29): analytical dimensions and a budget. Every operating posting (accounts 3000-7999) carries a
department by an account rule (revenue Salg, delivery cost Leveranse/Teknologi, selling cost Salg, overhead on the administration centre Okonomi) and the payroll is booked
per department of the people paid; revenue carries the customer's project, and an employee's labour cost is spread over the projects they logged hours on (about 23 % of the
payroll). No amount moved (3036 account-month cells identical to production). A yearly budget (2020-2026, no 2019) is written on 1 January from the previous year and the roster and
compared with the ledger in `v_budget_vs_actual` / the sheet `Budzet_vs_wykonanie`. Ledger checks: 47 (new: T36 dimensions, T37 payroll by department, T38 project on revenue, T39 budget).

Step 4b is done (decision of 2026-11-29: the profile `dirty` goes to a local database and an export file only). `tools/make_dirty.py` copies the clean local database into
`norfingen_dirty` and injects 350 defects (master data, purchase documents, general ledger, sales invoices and hours; about 1-2 % per area; deterministic seed) and records every
one in the ground-truth table `dq_ground_truth` with the original and the dirty value, a detection rule and a severity. The clean data, production and the API are not touched;
`tools/verify.py` gives 47/47 on the clean source and 31/47 on the dirty copy by design. Output: `norfingen_export_dirty.xlsx` (same sheets plus `dq_ground_truth`) and a CSV of the truth.

## Current state

Latest tag `v5.13-faza7c-major-incidents`, with the data-safety audit
above merged on `main` but not yet tagged — 17 employees (flat since
Nov 2022), 50 customers, 13 suppliers (8 invoice suppliers + 5 COGS-only), daily-growing history from March
2019 to today. 2025 full-year margin 6.1%; 2023–2026 sit outside the
usual 5.5–9% safety band by deliberate, documented design (the major
Enterprise-client-loss incident above) rather than a calibration gap —
that band applies again, without exception, for any future change.
