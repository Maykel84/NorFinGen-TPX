# NorFinGen — Data Dictionary

Description of all 22 tables in the Supabase schema (`src/norfingen/db/schema.sql`). Default currency: **NOK**. All tables have RLS enabled (Phase 1) — access from `run_backfill.py`/`run_daily.py` goes through the `postgres` role (bypasses RLS), read-only access through the `analyst` role.

**The ledger now holds the sales side too (accounting phase 3, `docs/SPEC_poprawki_ksiegowe.md`).** In real Tripletex `Order.invoiceDate` automatically creates a sales Voucher; NorFinGen does not call the API, so until phase 3 that Voucher did not exist locally and `vouchers`/`postings` held only costs and customer payments (account 1500 stood at -185 mln NOK). Now every invoice books `Dr 1500 Kundefordringer (gross) / Cr 3000 Salgsinntekt (net) / Cr 2700 Utgående merverdiavgift (VAT)` on its invoice date - a voucher of type `OUTGOING_INVOICE`, weekends included. Revenue is still read from `orders`/`order_lines` in the BI views and in `PL_miesiecznie` (the cost side sums only accounts 4000-7999, so nothing is counted twice); the ledger's Cr 3000 equals that revenue in every month, to the grosz, and that equality is a test (gl_checks T4), not a coincidence.

---

## Company industry profile (NACE/SN2007 addendum)

Norway classifies companies per SN2007 (Standard for næringsgruppering), aligned with the EU's NACE Rev.2 — every company registered in Brønnøysundregistrene has an assigned industry code (næringskode).

**The company's primary code**: `roster.COMPANY_NACE_CODE` = **62.020** "Konsulentvirksomhet tilknyttet informasjonsteknologi og forvaltning og drift av it-systemer" — explicitly covers both IT consulting/management (S02, S04) and systems operations/support (S01, S03), so it fits the whole service portfolio at once, not just one part of it. Real-world equivalent from the same segment: **Garnes Data AS** (the Phase 6 margin benchmark, registered under the related 62.030 "Forvaltning og drift av IT-systemer" — closer to pure S01/operations).

**Secondary code**: none (`COMPANY_NACE_SECONDARY_CODE = None`). The task anticipated adding 70.220 "Bedriftsrådgivning og annen administrativ rådgivning" if S04 (consulting) exceeds 20% of revenue — verified with a SQL query on the live database (`order_lines` JOIN `products.service_code`, 2025-2026): S04 is **1.9%** of revenue, far below the threshold (the S04 price was cut in Phase 6 to 950 NOK/h). Threshold not crossed, secondary code skipped.

Customer codes: see the `customers` section below (`roster.CUSTOMER_NACE`).

---

## Layer 1 — dimensions / reference data

### departments
| Column | Type | Description |
|---|---|---|
| id | INTEGER (PK) | Department number, 1-4 |
| name | TEXT | Salg / Leveranse / Teknologi / Økonomi |
| number | TEXT | Text code = `id` |
| is_inactive | BOOLEAN | Always `false` — no department deactivation logic |

Business meaning: the company's organizational structure, used to assign employees and (optionally) cost postings. Limitation: static, doesn't change over time even though the company grows from 1 to 17 people.

### employees
| Column | Type | Description |
|---|---|---|
| id | INTEGER (PK) | 1-22, matches `numeric_id("E01")..("E22")` (Phase 6 shrank this from 1-38 to 1-17; round 4, step 3 added E18-E22 — see below) |
| first_name / last_name | TEXT | First / last name |
| employee_number | TEXT | Code "E01"-"E22" |
| department_id | INTEGER (FK) | → departments.id |
| bank_account_number, national_identity_number, date_of_birth | TEXT/DATE | Never populated (NULL) — placeholder for future extensions |
| allow_information_registration | BOOLEAN | Always `true`, no business meaning in the generator |

Business meaning: the company's staff. **The hire date is in `employments.start_date`, not here**. The founding cohort (E01-E06) is spread over 4 months, 2019-01→2019-04 (not a single day) — see `employments`.

**Phase 6 (REPLACES Phase 4) — the team was cut from 38 to 17 people (E18-E38 removed)**: calibration against real market data (Brønnøysundregistrene, 4 Norwegian IT companies — see `SESSION_HANDOFF.md`) showed that comparable IT drift/support firms (Garnes Data AS: 17 employees, ~48-59M NOK revenue, 5.4% margin) serve a large customer portfolio with a small team, because most of the servicing cost is a materials cost (COGS pass-through, see `accounts` 4291/4292), not a headcount cost. E17 (Vegard Lien, Leveranse, 2022-10-03) remains the only post-merger addition — further team growth (Phase 4: E18-E38, 22 hires through 2026-03) was removed entirely.

**Round 4, step 3 (2026-11-25, decision D1) — the team grows again after 2023: E18-E22 (phase `scaling2`).** Headcount had been flat at 17 for four years while the portfolio doubled (16 → 46 customers) and labour fell from 50 % to 36 % of revenue. The five hires carry that revenue top-down from the margin target: E18 (IT Consultant, 2024-03-01), E19 (Developer, 2025-06-02), E20 (IT Specialist, 2026-03-02), E21 (Senior IT Consultant, 2026-06-01), E22 (Developer, 2026-09-01) — all in the billable departments Leveranse / Teknologi, each starting on the first working day of its month and costing a recruitment fee (20 % of the first annual salary, in the month before) in `generators/opex_extras.py`. 22 employees on the roster, all of them log hours (since round 5a; E05 used to be excluded). **Raises** are individual since the same round: each July every employee gets 1-5 % (`payroll.individual_raise_rate`, a local `random.Random` per employee and year, mean 3.0 %, so the payroll as a whole is the same as with the flat 3 % it replaced); `calc_brutto_with_raises(..., raise_rate=0.03)` still gives the flat result. Not modelled, on purpose: departures, notice periods and overtime.

**Phase 5 — all `start_date` values snapped to the first working day of the month** (`payroll.first_working_day_of_month()`) — eliminates the need to prorate "how many days in a partial month"; the first month of employment is always a full month of work. Several pairs of employees (E02/E03, E04/E05 in the founding cohort; a few pairs from Phase 4) now have an identical `start_date` as a result of this snapping — the staggering is now expressed by the start MONTH, not the day within the month. **Bugfix**: `generate_monthly_salary()`/`brutto_earned_in_year()` compared employee activity against the calendar day 1 (`date(year, month, 1)`), which wrongly excluded from pay an employee whose first working day fell on the 2nd/3rd of the month (because the 1st was a weekend) — fixed by comparing against `first_working_day_of_month()`.

### employments
| Column | Type | Description |
|---|---|---|
| employee_id | INTEGER (FK, UNIQUE) | → employees.id — one record per employee |
| start_date | DATE | Hire date — the reference point for `active_employees()`, raises (every July, individual 1-5 %, mean 3 %), and feriepenger |
| end_date | DATE | Always NULL — no employee-departure model |
| employment_type, remuneration_type | TEXT | Always "ORDINARY" / "FIXED_SALARY" |
| weekly_working_hours, percentage | NUMERIC | Always 37.5h / 100% — no part-time |
| payroll_tax_zone | TEXT | Always "ZONE_1" (Oslo) |

Limitation: no employee departures (staff turnover) — once hired, an employee stays active forever.

### customers
| Column | Type | Description |
|---|---|---|
| id | INTEGER (PK) | 1-50, `numeric_id("K01")..("K50")` (Phase 4: +38, K13-K50) |
| name | TEXT | Customer company name |
| customer_number | TEXT | Code "K01"-"K50" |
| city | TEXT | Headquarters city |
| **segment** | VARCHAR(20) | Enterprise / Mid-market / SMB (Phase 1) — target 15/18/17 (Phase 4) |
| **onboarding_date** | DATE | Start-of-relationship date — the customer generates no orders before this date (the "realistic company start" phase). Phase 4: spread across 2023-2026 + the merger cohort (2022-09-01, 4 customers, the same date as the employee merger) |
| **churn_date** | DATE | End-of-relationship date, NULL = still active. K09 (2024-11-30) and K15 (2025-10-31, Phase 4) — both SMB |
| **price_multiplier** | NUMERIC(5,4) | Individual price multiplier ±8% (0.92-1.08), deterministic per customer — simulates the outcome of B2B negotiations |
| **nace_code** | VARCHAR(10) | The customer's SN2007/NACE industry code (NACE addendum) — format "XX.XXX" |
| **nace_name** | VARCHAR(200) | Industry name per SN2007 (in Norwegian) |
| **postal_code** | TEXT | Postal code (postnummer) based on `city` — real Posten/Bring codes (`roster.NORWEGIAN_POSTAL_CODES`), an export fix, format "XXXX" |
| organization_number, email, phone_number, address_line1 | TEXT | Never populated (NULL) |
| is_private_individual | BOOLEAN | Always `false` |
| country_id, currency_id | INTEGER | Always 161 (Norway) / 1 (NOK) |
| invoices_due_in, invoices_due_in_type | INTEGER/TEXT | Columns exist, but the actual payment term per order is in `orders.invoices_due_in` (per-order, not per-customer) |

**Bolded columns are Phase 1 additions (+ the NACE addendum for `nace_code`/`nace_name`, + the export fix for `postal_code`)** — populated by `seed_reference_data()`/`scripts/migrate_customer_metadata.py`. `postal_code` as a column **already existed in the original schema** (`schema.sql`), it was just never populated — the export fix (2026-07) added its population, not the column itself. Limitation: only 2 customers have churned (deliberately low, a realistic rate, not a full portfolio-turnover model).

**Addendum — NACE/SN2007 industry codes** (`roster.CUSTOMER_NACE`, a dict `customer_number -> NaceCode(code, name)`, not a separate field on `CustomerSeed` — analogous to `CUSTOMER_PRICE_MULTIPLIER`, so as not to change the constructor signature in 50 places). The code is matched to the customer's actual company name (e.g. "Nordkraft Energi AS" → 35.140 Handel med elektrisitet, "Halden Design AS" → 74.100 Spesialisert designvirksomhet), not random — 18 different sectors among 50 customers. A purely descriptive addendum, **does not affect revenue/costs/margin**, requires no transactional backfill.

**Phase 4 — two pricing cohorts** (`roster.get_service_price_table()`/`service_by_code_for_customer()`): customers onboarded before `CUSTOMER_PRICING_COHORT_CUTOFF` (2023-01-01, covers K01-K12 + the 2022-09 merger cohort) pay `LEGACY_SERVICES` prices (Phase 2), customers from that date on pay `SCALE_SERVICES` (below, ~2.2x lower). Reason: one global price list for all 50 customers across the entire 2019-2026 history was retroactively breaking margin — a price cut for new customers also lowered old customers' revenue in the years when they were the sole revenue base. See `services` below and `SESSION_HANDOFF.md` (Phase 4) for the full rationale.

### suppliers
| Column | Type | Description |
|---|---|---|
| id | INTEGER (PK) | 1-13, `numeric_id("L01")..("L13")` (L09-L13 are COGS-only suppliers) |
| name | TEXT | Supplier name |
| supplier_number | TEXT | Code "L01"-"L13" |
| organization_number | TEXT | The real organisation number where the supplier is a confirmed real company (`SupplierSeed.real_org_number`); NULL for L05 and L07 |
| **postal_code, city** | TEXT | Registered office from `roster.SUPPLIER_ADDRESSES` (accounting phase 6) - static data, see below |
| email, phone_number, address_line1, bank_account_number | TEXT | Never populated (NULL) |
| is_private_individual, is_wholesaler, show_products | BOOLEAN | Always `false` |
| country_id, currency_id | INTEGER | Always 161 / 1 |

Business meaning: 8 cost suppliers (Microsoft, Telenor, Reitan, Statsbygg, Sandvik, Thommessen, Avis, Gjensidige) — each with its own invoicing rhythm and amount variance (higher for Avis in Q1/Q3, Sandvik seasonality).

**Accounting phase 4 - L09 Ingram Micro AS** (org.nr 961425905, a real distributor, verified against data.brreg.no) is the supplier the COGS account 4292 (RMM/EDR/ticketing tools and spare hardware, resold to customers) is owed to; 4291 (Microsoft/Azure resale) is owed to L01. L09 never issues an invoice and is never renegotiated, so it is kept OUT of `roster.SUPPLIERS` (which the invoice generator and the SUPPLIER_RENEGOTIATION draw iterate - a ninth entry there would shift the draw and the whole price history) and lives in `roster.COGS_SUPPLIERS`; `roster.ALL_SUPPLIERS` is what is seeded and looked up.

**Round 2, point 3 (review 2026-11-17) - COGS is owed to six suppliers, not two.** The two COGS accounts used to be owed to one supplier each (L01 / L09), i.e. ~92 mln NOK to two companies. Now each account has three (`roster.COGS_SUPPLIER_SHARES`; all real companies, names and org.nrs re-checked against data.brreg.no on 2026-11-17, see `docs/DATA_SAFETY.md`): **4291** (Microsoft/Azure resale) - L01 Microsoft Norge AS 55 %, L10 Crayon Group AS 25 %, L11 SoftwareOne AS 20 %; **4292** (RMM/EDR/tools and hardware) - L09 Ingram Micro AS 45 %, L12 Atea AS 35 %, L13 Proact IT Norge AS 20 %. The shares are the base: `opex_generator.split_cogs` adds a deterministic +-8 % spread per month and gives the last supplier the remainder, so the parts add up to the account's monthly net to the cent. **Only WHO is owed changes**: the total net COGS per month and account and every non-COGS cost are frozen by golden hashes (`cogs_month_net_totals`, `opex_non_cogs`); the largest supplier (Ingram Micro) carries ~33 % of the COGS. Each supplier gets its own accrual voucher per month (3 per account), each with its own 25 % VAT, so the monthly input VAT can differ from before by a few øre of rounding.

**`postal_code` and `city` (accounting phase 6)** come from `roster.SUPPLIER_ADDRESSES`, **static data in the repository - the generator never calls any API**. For the seven suppliers with a confirmed real organisation number the postnummer/poststed is the `forretningsadresse` fetched once on 2026-11-01 from data.brreg.no (source `brreg`): L01 0194 Oslo, L02 1360 Fornebu, L03 0661 Oslo, L04 0155 Oslo, L06 0251 Oslo, L08 0191 Oslo, L09 0667 Oslo. The two suppliers without a registry match carry an **illustrative** code, not a registry value (source `illustrative`): L05 Sandvik IT Solutions AS (fictional) 5003 Bergen, L07 Avis Norge AS (not matched) 0150 Oslo. The column reaches `Faktury_zakupu.postal_code` in the export (before phase 6 it was empty in 100% of rows; `gl_checks.sql` T11).

### vat_types
| Column | Type | Description |
|---|---|---|
| id | INTEGER (PK) | 0 / 1 / 3 / 6 |
| name | TEXT | Rate description in Norwegian |
| number | TEXT | Text code = `id` |
| percentage | NUMERIC(5,2) | Rate % — 25.0 for sales/purchases, 0.0 for exempt |
| vat_code | TEXT | "0"/"1"/"3"/"6" — the Tripletex code |

Business meaning: a fixed dictionary of VAT rates (the only rate actually used in the generators is 25%, codes "1" purchase / "3" sales).

### accounts
| Column | Type | Description |
|---|---|---|
| number | INTEGER (PK) | Account number per NS 4102 (the Norwegian chart of accounts), e.g. 5000, 6410 |
| name | TEXT | Account name in Norwegian |
| type | TEXT | ASSETS / EQUITY_AND_LIABILITY / OPERATING_INCOME / OPERATING_EXPENSE |
| vat_type_id | INTEGER (FK) | → vat_types.id, only for revenue/cost accounts with VAT |

Audit 2026-11-16, phase 3 added **2290** (owner loan) and **8150** (interest), phase 4 **7830** (loss on receivables), 36 accounts in all; `accounts.type` has a new value `FINANCIAL_EXPENSE`. Business meaning: a 33-entry chart of accounts (the earlier count of 29 was stale: 31 before accounting phase 1, which added 2600 and 2940) used by every `postings.account_number`. **Accounts 3000/3100 (revenue) exist in this dictionary, but never have any postings** — see the limitation at the top of this document.

**Accounting phase 1 (`docs/SPEC_poprawki_ksiegowe.md`) - the 26xx/27xx/29xx liabilities follow NS 4102.** Until then the payroll liabilities sat on the VAT accounts and the VAT account carried the wrong name. Now:

| Account | Name | Used for |
|---|---|---|
| 2600 | Forskuddstrekk | tax withheld from pay (Cr in the payroll voucher, Dr when paid to Skatteetaten) |
| 2700 | Utgående merverdiavgift | output VAT on sales (phases 2-3) |
| 2710 | Inngående merverdiavgift | input VAT on purchase invoices (phase 2) |
| 2740 | Oppgjørskonto merverdiavgift | VAT settlement per two-month term (phase 5) |
| 2770 | Skyldig arbeidsgiveravgift | employer's contribution - **one** account, also for the AGA on the feriepenger provision (no 2780: splitting it would need a release mechanism for 2780 in June; a deliberate simplification) |
| 2930 | Skyldig lønn | net pay owed to employees |
| 2940 | Skyldige feriepenger | the monthly provision (Cr), drawn down in June (Dr) |

Before: net pay 2710, tax 2740, AGA 2700, provision/drawdown 2930. The move is a pure renumbering (a bijection): the payroll postings of the whole history equal the previous ones once mapped back, and the golden hash proves it. `seed_reference_data()` now UPDATEs account names (`ON CONFLICT DO UPDATE`), so a rename reaches an existing database; the 2600 and 2940 rows are inserted.

**Phase 3 — 3 new cost accounts** (`generators/opex_generator.py`), all without VAT (`vat_type_id=NULL`) — cash costs booked directly (DR cost / CR 1910), without an intermediate `SupplierInvoice`:
- **4290** "Driftsmateriell for kundeleveranse" — COGS (NS4102 class 4, not 6xxx/7xxx like the rest of operating costs): a one-off piece of implementation equipment (routers/servers) at Enterprise/Mid-market customer onboarding, 45-90k NOK (Enterprise) / 15-35k NOK (Mid-market). Since the current 12 customers onboarded 2019-2022, this cost occurs almost exclusively in the historical years.
- **7350** "Kantinetilskudd" — a canteen subsidy, 820 NOK/employee/month (fixed, no inflation — company policy).
- **7420** "Representasjon" — representation costs per active customer: 1,000 NOK/month (Enterprise) / 400 NOK/month (Mid-market), with +3%/year inflation. SMB generates no cost (a purely transactional relationship). A `tax_deductible_pct` flag (the limited tax deductibility of representation costs in Norway) was **not implemented** — the task explicitly allowed this to be skipped, left as a code comment for the future.

Mileage (quarterly customer visits) and conference trips (2-3x/year, random) are booked to the **existing account 7000** "Reisekostnader" — the same account as L07 Avis (a cost supplier from an earlier phase), because it's logically the same NS4102 category (travel costs), not a separate new number. L07 Avis remains unchanged (there was no service/transport "mix" to split out — L07 is purely car rental).

**Phase 6 — 2 new COGS accounts** (`generators/opex_generator.py`, pattern `_cogs_accrual_voucher`: DR cost / CR 2400 Leverandørgjeld — a liability owed to a supplier, not an immediate cash payment like the Phase 3 accounts), scaling monthly with the customer portfolio:
- **4291** "Videresalgskostnad Microsoft/Azure" — S02 pass-through, Enterprise+Mid customers only (`roster.calc_azure_cogs_monthly`): 22,000/11,500 NOK/month (2019 base year, xnumber of customers, +inflation). Replaces the flat "Azure hosting" line (35,000 NOK/month) removed from `supplier_invoices` L01 (see below).
- **4292** "Driftskostnad Managed IT Support (RMM/EDR/verktøy)" — S01 pass-through, ALL active customers regardless of segment (`roster.calc_s01_cogs_monthly`): 53,000/26,500/13,300 NOK/month (Enterprise/Mid/SMB, weight 4:2:1). Added after an offline sanity-check showed that S02-only COGS cannot physically close the gap between real revenue (~52M NOK in 2026, not the assumed ~35M) and the headcount~17/margin 7% target — S02 generates only ~13M NOK/year of revenue, too small a base. Anchored to Garnes Data AS (IT drift/support, real opex+COGS/revenue = 61.6%) — target `(traditional_opex + cogs_s02 + cogs_s01) / revenue ≈ 58-62%`. See `roster.py` (the comment on `calc_s01_cogs_monthly`) and `SESSION_HANDOFF.md` (Phase 6) for the full derivation.

**Round 4, step 2 (2026-11-25) - the structure a real set of books has: 6 new accounts, `accounts.type` has a new value `TAX_EXPENSE`.** The numbers follow NS 4102 as commonly used (Tripletex-style charts) but were not confirmed against a source in this project; they are constants of one place each (`generators/depreciation.py`, `pension.py`, `income_tax.py`), so a renumbering is a one-line change.

| Account | Name | Used for |
|---|---|---|
| 1209 | Akkumulerte avskrivninger maskiner og anlegg | the credit side of the depreciation; net book value = 1200 + 1209 |
| 2500 | Betalbar skatt | income tax payable: the provision on 31 December (Cr), paid in two instalments (Dr) |
| 2950 | Skyldig pensjonspremie (OTP) | mandatory pension owed: accrued with every payroll (Cr), paid quarterly (Dr) |
| 5420 | Innskuddspensjon (OTP) | the pension cost, 2 % of the gross pay (in 5000-5999, so in `labor_cost`) |
| 6015 | Avskrivning på maskiner og anlegg | the depreciation cost (in 6000-7999, so in `operating_cost`: `operating_result` is EBIT) |
| 8050 | Annen renteinntekt | round 4, step 4a: default interest paid by customers who pay 15+ days late (account type `FINANCIAL_INCOME`, a new value); in `financial_result`, below EBIT |
| 8060 | Valutagevinst (agio) | round 4, step 5: exchange gain, realised on payment of a USD / EUR supplier document or from the year-end revaluation (`FINANCIAL_INCOME`) |
| 8160 | Valutatap (disagio) | the matching exchange loss (`FINANCIAL_EXPENSE`); both in `financial_result`, below EBIT |
| 8300 | Skattekostnad på ordinært resultat | income tax cost, below the financial result |

Booked by three new pure generators (no RNG, a function of the ledger and the calendar), wired into `run_daily.process_day` after the loan step: **depreciation** (`depreciation.py`): straight line over 60 months from the month of purchase of every capitalised addition to 1200, one `ADJUSTMENT` voucher on the last working day of the month (`Dr 6015 / Cr 1209`); a purchase after that day starts a month later; the 60th charge takes the cent remainder, so an asset ends at exactly zero. **OTP** (`pension.py`): `Dr 5420 / Cr 2950` = 2 % of the gross pay (wage types 100 + 260) on the payroll day, and a quarterly `BANK` voucher (`Dr 2950 / Cr 1910`) on the 15th of January / April / July / October (moved to a working day) for what was accrued in the quarter; simplifications: the legal minimum 2 % only, no 1 G floor / 12 G cap, no employer's tax on the premium. **Income tax** (`income_tax.py`, decision D4): on 31 December `Dr 8300 / Cr 2500` = 22 % x max(0, result before tax - loss carried forward), the result being the ledger result of accounts 3000-8299 and the loss carried forward every earlier loss not yet used (the 2019 loss covers 2020 and part of 2021); two EQUAL instalments (`Dr 2500 / Cr 1910`) on 15 February and 15 April of the next year, moved to a working day ([Skatteetaten: "to like terminer, 15. februar og 15. april i året etter inntektsåret"](https://www.skatteetaten.no/bedrift-og-organisasjon/utenlandsk/betale-og-endre-forskuddsskatt/forskuddsskatt-as/)); no deferred tax, the result before tax is the taxable income. All three vouchers types use the new `ADJUSTMENT` voucher type (the payments are `BANK`). The amounts of all payments come from the accrual or the year's tax, never from a balance, so re-running a day cannot change them.

**Round 4, step 3 (2026-11-25) — 2 more accounts for the costs with spikes** (`generators/opex_extras.py`), both with input VAT 25 % (vat type 1) and, like the step 2 accounts, with numbers that were not confirmed against a source: **6600** "Reparasjon og vedlikehold" (equipment repairs) and **7320** "Reklamekostnad" (marketing and events). The other spike items use existing accounts: annual licences 6410, audit and recruitment 6700. They are cash purchases (`Dr cost + Dr 2710 / Cr 1910`, voucher type `OPERATING_COST`), so gl_checks T6 now counts the VAT of every `OPERATING_COST` posting that is not a COGS accrual, not only 4290.

### products
| Column | Type | Description |
|---|---|---|
| id | INTEGER (PK) | 1-7, `numeric_id("P01")..("P07")` (P07 added in Phase 2) |
| name | TEXT | Product name |
| number | TEXT | Code "P01"-"P07" |
| sales_price | NUMERIC(14,2) | 2019 base price (NOK/month), historical/informational. **No longer used to compute the invoice price** for P01/P04/P06/P07 as of Phase 2 (see below) — NULL for P06/P07 |
| vat_type_id | INTEGER (FK) | Always 3 (sales 25%) |
| currency_id | INTEGER | Always 1 (NOK) |
| is_inactive | BOOLEAN | Always `false` |
| **service_code** | VARCHAR(10) (FK → services.code) | P01-P03→S01, P04-P05→S02, P06→S04, **P07→S03 (Phase 2)** |

Business meaning: 7 sales products — P01-P03 IT Support (per segment), P04-P05 licenses (Enterprise/Mid-market), P06 consulting, **P07 (Phase 2) Cybersecurity**. Prices cut ~17% relative to the original assumptions (2026-07) to close the operating margin down to 15-25%.

**Phase 2 — change in the source of truth for price**: `order_generator.build_order_lines()` computes the line price directly from `services.base_price_{segment}` (not from `products.sales_price`) — one canonical product per service (`roster.product_for_service()`: P01→S01, P04→S02, P07→S03, P06→S04) referenced independently of the customer's segment, purely for FK/label purposes on the Tripletex invoice. P02/P03/P05 remain in the catalog (backward compatibility/tests), but **are no longer used to generate order lines** — replaced by segment-based bundling (see `services`, `order_lines`).

---

## Phase 1 — service catalog

### services
| Column | Type | Description |
|---|---|---|
| code | VARCHAR(10) (PK) | S01-S04 |
| name | VARCHAR(200) | Service name |
| description | TEXT | Business description |
| billing_model | VARCHAR(20) | SUBSCRIPTION (monthly) / HOURLY (billed hourly) |
| availability | VARCHAR(30) | ALL / ENTERPRISE_MID / ENTERPRISE_ONLY — which segment can buy it |
| base_price_enterprise / base_price_mid / base_price_smb | NUMERIC(12,2) | 2019 base price: NOK/month for SUBSCRIPTION, NOK/h for HOURLY. NULL = the service isn't available for that segment |

Business meaning: a product catalog independent of per-customer pricing (that's set by `customers.price_multiplier`). **Phase 2**: every service now has a reference product (`products.service_code`) and real per-segment bundling (`roster.get_customer_services()` — Enterprise S01+S02+S03, Mid-market S01+S02, SMB S01) — S03 (Cybersecurity) generates revenue for every Enterprise customer from the moment they onboard (product P07).

**Phase 4 limitation**: this table contains ONLY `LEGACY_SERVICES` (Phase 2 prices: S01 133k/84.5k/49k NOK/month, S02 59k/37.5k, S03 44k) — the PK is `code`, one price per service, so `SCALE_SERVICES` (cut prices for customers onboarded from 2023-01-01: S01 60k/24k/6k, S02 25k/10k, S03 18k) **exists only in Python code** (`roster.SCALE_SERVICES`), with no representation in this table. SQL queries computing revenue per service (`order_lines JOIN products`) are correct (the price actually invoiced is in `order_lines.unit_price_excluding_vat_currency`), but queries reading `services.base_price_*` directly will only show the legacy price list, not the actual price list for newer customers.

---

## Layer 2 — source documents

### orders
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| customer_id | INTEGER (FK) | → customers.id |
| order_date, invoice_date | DATE | Usually identical — the sales invoice issue date (`customer.invoice_day`) |
| delivery_date | DATE | Last day of the billing month |
| invoices_due_in | INTEGER | Days until due date (`customer.payment_terms`: 14/30/45) |
| invoices_due_in_type | TEXT | Always "DAYS" |
| department_id | INTEGER (FK) | Always 1 (Salg) |
| our_contact_id | INTEGER | Always E01's id (Erik Strand, Sales Manager) |
| comment | TEXT | Description "Månedlig faktura — {month} {year}" |
| **status** | TEXT | PAID (default) / OVERDUE (~1.6% of orders, +90 days delayed) / WRITTEN_OFF (~0.4%, never paid — bad debt) |

Business meaning: **sales invoice (revenue)**. Amount = the sum of `order_lines.amount_currency`. Currency: NOK. Limitation: `status` is decided **once, deterministically, when the order is created** (not based on actual elapsed time) — deliberate, so the backfill is fully reproducible.

**Phase 3 - the ledger side and the deliberate traps.** Each order has its `OUTGOING_INVOICE` voucher (see `vouchers`). The `Faktury_sprzedazy` export carries four columns that mark behaviour modelled ON PURPOSE, so a reconciliation that finds it has found a feature, not an error:

| Column | Meaning |
|---|---|
| `invoice_status` | **Derived from what really happened** (audit 2026-11-16, phase 5; extended in round 4, step 4a), not the customer's modelled behaviour (`orders.status`, which still drives the generator): `PAID` = nothing is open any more (`paid_date` = the day of the last instalment), `OPEN` = something is open and the bank day of the due date has not passed, `OVERDUE` = something is open and the due date (moved to a working day) has passed, `WRITTEN_OFF` = the write-off voucher is booked (`orders.write_off_voucher_id`), **`CREDITED`** (new) = a full credit note cancelled the invoice, nothing was paid. "Today" is the newest generated date |
| `is_overdue` | true while the invoice is `OVERDUE` (open and past due) |
| `paid_late` | true when the payment came more than 7 days after the due date (the model's late payers pay +90 days; weekend and holiday shifts are a few days and do not count) |

**Types in the export (audit 2026-11-16, phase 6).** The database types are right: `DATE` for dates, `TEXT` for postal codes, `INTEGER` for ids, `NUMERIC` for amounts and `count`. The Excel export writes dates as real date cells (`yyyy-mm-dd`), postal codes as text (format `@`, so `0194` keeps its zero), numbers as numbers and flags as booleans. The CSV export carries no types: read `postal_code` as text. `customer_id` / `supplier_id` in `Postingi_GL` are integers with empty cells; pandas turns such a column into `float64` on its own (use `dtype="Int64"`). `order_lines.count` is fractional only for product P06 (extra consulting hours, 0.1 h resolution); every other product is billed with `count = 1.00`. **Round 3 (export of 2026-11-24):** a NULL used to be written to xlsx as an empty STRING, a text cell, so `customer_id` / `supplier_id` in `Postingi_GL` (12 522 / 11 660 blanks) and the date columns with blanks (`paid_date`) were mixed-type columns for BI tools; now a NULL is a truly empty cell, and `customer_id`, `supplier_id` and `voucher_number` carry the whole-number format `0`. The database was never wrong. The leading zeros that go missing in 341 sales and 633 purchase rows are lost by the CSV reader (pandas `read_csv`, Excel double-click), not by the files: read `postal_code` as text (`dtype={"postal_code": str}`), or use the xlsx, where it is a text cell.
| `payment_due_date` | `invoice_date + invoices_due_in` (normal due date, before any OVERDUE delay) |
| `paid_date` | the day the invoice was SETTLED (the last customer payment, `bank_transactions` INCOMING); NULL = something is still open, or the invoice was credited / written off |
| `credited_amount`, `paid_amount`, `interest_amount`, `open_amount` | (round 4, step 4a; order level, repeated on every line of the invoice) gross credited by the credit note; principal paid (without default interest); default interest paid on top (account 8050); `gross - credited - paid - written off` = this invoice's share of the receivable 1500, to the cent |
| `is_partially_paid`, `first_payment_date` | true while an invoice with a payment still has an open balance (paid in instalments); the date of the first payment |

The receivable (account 1500) is the sum of the gross of every invoice with no `paid_date` - exactly, to the grosz. On 2026-11-01 that is 7.32 mln NOK: 5.11 mln of invoices whose due date is still ahead, 0.45 mln OVERDUE (payment still in the future) and 1.75 mln WRITTEN_OFF (bad debt). Since the audit of 2026-11-16 (phase 4) a WRITTEN_OFF invoice stays on 1500 only until its write-off voucher, 120 days after the due date (`Dr 7830 net + Dr 2700 VAT / Cr 1500 gross`); the sentence above describes the balance before that voucher. The model is 98% on time / 1.6% OVERDUE / 0.4% WRITTEN_OFF; the 70/25/5 split once proposed in the specification was withdrawn (it was a wrong inference from the weekend bug).

### order_lines
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| order_id | INTEGER (FK, CASCADE) | → orders.id |
| product_id | INTEGER (FK) | → products.id |
| count | NUMERIC(10,2) | Always 1.0 |
| unit_price_excluding_vat_currency | NUMERIC(14,2) | Unit price in NOK, after inflation (+3%/year) and the customer's multiplier (±8%) |
| discount | NUMERIC(5,4) | Always 0 — no discounts |
| amount_excluding_vat_currency | NUMERIC(14,2) | = count x price x (1-discount). **This field is what counts toward revenue in the P&L** |
| amount_currency | NUMERIC(14,2) | Gross amount (+25% VAT) |
| vat_type_id | INTEGER (FK) | Always 3 (sales 25%) |

Business meaning: a single sales invoice line item. **Phase 2**: one line per service the customer buys based on segment (Enterprise 3 lines S01+S02+S03, Mid-market 2 lines S01+S02, SMB 1 line S01) — replaced the old count-by-`order_pattern`-letter logic (A=1/B=2/C=1). `order_lines` has no `product_service_code` column of its own — a line's service code is derived by joining `product_id → products.service_code` (see `products`, `services`).

### supplier_invoices
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| invoice_number | TEXT (UNIQUE) | Format "{L0x}-{year}-{number}" |
| supplier_id | INTEGER (FK) | → suppliers.id |
| invoice_date, received_date | DATE | Usually identical |
| payment_due_date | DATE | invoice_date + 30 days |
| amount_currency | NUMERIC(14,2) | Gross amount in NOK |
| amount_excluding_vat_currency, vat_amount_currency | NUMERIC(14,2) | Net / VAT (25%) |
| account_number | INTEGER (FK) | Cost account (6xxx) or capitalization account (1200, for L05 >= 30,000 NOK) |
| **status** | TEXT | UNPAID / PAID — flipped to PAID automatically once the matching `bank_transactions` row (OUTGOING) is booked |

Business meaning: **purchase invoice (cost)**. **Phase 0.5b - the status follows the ledger.** Every invoice is created `UNPAID` and becomes `PAID` only when its OUTGOING bank payment is booked (`repository.save_bank_transactions`), on the due date moved to the next working day. The old rule ("due date older than 45 days -> PAID", read from the clock) made the output depend on when the generator ran and left ~700 invoices PAID with no payment behind them, which `scripts/fix_outgoing_transactions.py` had to repair by hand after every reset - that script is deleted. Invoices whose due date is still ahead stay `UNPAID` (8 on 2026-10-31).

**Phase 2 — L01 (Microsoft Norge) split into several invoices/month** (not 1 flat 85,000 NOK line) — `supplier_invoice_generator.MICROSOFT_COST_LINES`: M365 E3 licenses, Visual Studio/developer tools, CSP/Premier support. 2019 base total = 18,100 NOK/month, with +3%/year inflation (`apply_annual_inflation`, unlike L02-L08, which stay flat). L01's `invoice_number` has an extra `-{1..3}` suffix (e.g. `L01-2024-01-1`).

**Phase 6 — "Azure hosting" (the 4th line item, a flat 35,000 NOK/month) REMOVED from here**, replaced by a COGS pass-through scaling with the number of S02 customers (account 4291, see `accounts` above) — a resale cost, not a fixed operating cost.

### salary_transactions
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| date | DATE | The last working day of the month (payout date) |
| year, month | INTEGER | Natural key (UNIQUE together) |
| status | TEXT | Always "OPEN" — no period-closing logic |

Business meaning: the header of one payroll run (month). One record/month, 91 records total (2019-01 → 2026-07).

### payslips
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| transaction_id | INTEGER (FK, CASCADE) | → salary_transactions.id |
| employee_id | INTEGER (FK) | → employees.id |
| date | DATE | Payout date (= salary_transactions.date) |
| amount | NUMERIC(14,2) | **Net** pay in NOK — gross minus skattetrekk. Higher than usual in June (feriepenger is untaxed) |

Business meaning: one employee's payslip for a given month. Limitation: `amount` is net, not gross — for cost analysis (P&L), use `salary_specifications` or postings on account 5000, not this column.

### salary_specifications
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| payslip_id | INTEGER (FK, CASCADE) | → payslips.id |
| wage_type_id | INTEGER | Component type: Fast lønn / Skattetrekk / Feriepenger |
| description | TEXT | Description in Norwegian |
| amount | NUMERIC(14,2) | NOK, positive for salary/feriepenger, **negative** for skattetrekk (a deduction) |

Business meaning: the breakdown of a payslip into its components. In June: normally just "Feriepenger" (base salary = 0, replaced by feriepenger); for employees with less than a full year of tenure — "Fast lønn" (the top-up) + "Feriepenger" + "Skattetrekk" on the top-up.

---

## Layer 3 — ledger

### vouchers
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| date | DATE | Booking date |
| description | TEXT | Description (natural key together with `date`, UNIQUE) |
| voucher_type | TEXT | INCOMING_INVOICE / SALARY / BANK / MANUAL / OPERATING_COST / ADJUSTMENT (round 4: depreciation, income tax, pension accrual) / CREDIT_NOTE (round 4, step 4a: a credit note against a sales invoice, `Dr 3000 / Dr 2700 / Cr 1500`). `OUTGOING_INVOICE` (a sales invoice, accounting phase 3) replaces the old `INVOICE`, which was defined but never used and has been removed |

Business meaning: the header of an accounting entry. Since accounting phase 3 it holds the **sales side as well**: one `OUTGOING_INVOICE` voucher per invoice (`Dr 1500 / Cr 3000 / Cr 2700`, description `Faktura K01 2026-10-03 — <customer>`, unique per customer and day), next to purchase invoices, payroll, bank movements (customer payments Dr 1910 / Cr 1500, supplier and payroll payments), operating costs / COGS and the founding capital. `OPERATING_COST` (Phase 3, `generators/opex_generator.py`) — cash costs with no matching source document (unlike `INCOMING_INVOICE`, which always has a `SupplierInvoice`).

### postings
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| voucher_id | INTEGER (FK, CASCADE) | → vouchers.id |
| account_number | INTEGER (FK) | → accounts.number |
| amount | NUMERIC(14,2) | **+ = debit, - = credit**. The postings of a voucher sum to **exactly zero, to the cent** (`validate_balance()`, tolerance half a cent). VAT is a posting of its own, not an exception to the balance |
| vat_amount | NUMERIC(14,2) | Information only: the VAT contained in a cost / revenue line. It is **not** part of the balance, and summing it double-counts - the VAT is its own posting (Dr 2710 on a purchase invoice, Cr 2700 on a sale) |
| customer_id / supplier_id / employee_id / department_id | INTEGER (FK) | Analytical dimensions — populated depending on the posting type (e.g. customer_id for account 1500; employee_id is never populated today and is dropped from the GL export) |
| project_id | INTEGER (FK) | → projects.id. **Round 4, step 6.** Revenue 3000 of a customer whose project has started (and the credit note against it), and the labour cost 5000 / 5099 / 5400 / 5420 in proportion to the hours the employee logged on projects that month. NULL everywhere else. `department_id` is now set on **every operating line (accounts 3000-7999)** and on no other (see "Analytical dimensions" below). The uniqueness of a line is `(voucher_id, account_number, amount, department_id, project_id)` (NULL counted as 0), because a split can produce two lines of the same account and amount. |

**Accounting phase 2 - input VAT is its own posting.** Every purchase-invoice voucher (`INCOMING_INVOICE`) is now `Dr cost (net) + Dr 2710 Inngående merverdiavgift (VAT) / Cr 2400 Leverandørgjeld (gross)`. The VAT line is gross - net, both already rounded to the cent, so the voucher balances exactly by construction. A zero-VAT invoice gets no 2710 line. Before this the voucher was `Dr cost (net) / Cr 2400 (gross)` with the VAT only in `vat_amount`: it was out of balance by exactly its VAT, `validate_balance()` excused that, and the ledger as a whole was out of balance by the sum of input VAT (3.77 mln NOK). Cost lines and the 2400 credit are unchanged (the purchase-invoice vouchers without the 2710 line are identical to the previous ones, posting by posting), so no P&L figure moved. The sum of Dr 2710 equals the sum of `supplier_invoices.vat_amount_currency` to the grosz.

Business meaning: a single line of an accounting entry (DR/CR). For cost analysis: filter `account_number BETWEEN 5000 AND 5999` (payroll) or `BETWEEN 6000 AND 7999` (operating costs).

---

## Tier 4 — bank / projects / timesheet

### bank_transactions
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| date | DATE | The actual cash-flow date (not the invoice date!) |
| amount | NUMERIC(12,2) | NOK, always positive. A customer receipt: principal + default interest |
| **interest_amount** | NUMERIC(12,2) | Round 4, step 4a: the default interest (`Cr 8050`) a late customer paid on top of the invoice; 0 for every other row. The part that clears the receivable is `amount - interest_amount` |
| transaction_type | VARCHAR(20) | INCOMING (customer pays) / OUTGOING (company pays a supplier or payroll) |
| customer_id / supplier_id | INTEGER (FK) | Populated depending on direction |
| order_id / supplier_invoice_id | INTEGER (FK) | The linked source document |
| **salary_transaction_id** | INTEGER (FK) | → salary_transactions.id — populated for OUTGOING rows that are payroll payouts (addendum: "Fix: orphaned records + payroll OUTGOING") |
| **vat_settlement_id** | INTEGER (FK) | → vat_settlements.id — populated for the payment (OUTGOING) or refund (INCOMING) of a VAT term (accounting phase 5); UNIQUE with `(date, transaction_type)` where not NULL |
| **cogs_payable_id** | INTEGER (FK) | → cogs_payables.id — populated for OUTGOING rows that pay a COGS pass-through liability (accounting phase 4); UNIQUE with `(date, transaction_type)` where not NULL |
| account_from, account_to | INTEGER | GL accounts: INCOMING 1500→1910, OUTGOING (supplier) 1910→2400, OUTGOING (payroll) 1910→2930 |
| voucher_id | INTEGER (FK) | → vouchers.id (of type BANK) |

Business meaning: the actual movement on the bank account, time-shifted relative to the invoice by `payment_terms` (customer) or 30 days (supplier), +90 days for OVERDUE orders, never for WRITTEN_OFF. **Round 4, step 4a: an invoice can have several INCOMING rows** (paid in two instalments, about 4 % of the invoices; UNIQUE is per date), a late payment carries `interest_amount`, and a bankruptcy estate's dividend on a written-off invoice is an INCOMING row on a WRITTEN_OFF order (see `credit_notes` below and `Platnosci_klientow`). Payroll is paid the same day as the payroll run (`salary_transaction.date` = the last working day of the month) — no delay like invoices have.

**Phase 0.5a - two rules that changed the data** (see `docs/SPEC_poprawki_ksiegowe.md`):
- *Working days only.* A payment (customer or supplier) whose due date falls on a Saturday or Sunday is booked on the following Monday (`seed/workdays.next_working_day`; holidays are not modelled - README backlog). Before this, such payments were never generated at all: the daily loop visited working days only and matched the exact date, so 525 invoices (74.3 mln NOK gross, ~30% of the invoiced amount) had no payment. Invoices themselves keep their own date, weekends included.
- *Amount = what is stored.* An INCOMING payment equals `SUM(order_lines.amount_currency)` read back from the database, not a Python recomputation (which differed by 0.01-0.02 NOK on 445 orders because Postgres and Python round `.xx5` differently - `generators/money.py`). **Correction made in phase 3:** the helper that predicts the stored cent (`pg_round2`) was first written to match the `float8 -> numeric` cast and validated against that cast; but psycopg2 writes a float as a numeric *literal* (`repr`, up to 17 digits), which Postgres rounds differently on values like `52733.024999999994` (stored `.02`, the cast would give `.03`). 137 gross amounts (-1.37 NOK) were affected - found because the receivable 1500 missed the unpaid invoices by exactly that. `pg_round2` now follows the write path and is tested against a real Postgres through the same INSERT (18 050 values; the old version disagreed on 2 444).

**A fixed inaccuracy (in a previous version of this document)**: it used to say "the INCOMING/OUTGOING asymmetry is an artifact of the order features were implemented in" — **that was an incomplete explanation**. The real cause: `bank_transaction_generator.py` had logic ONLY for `Order` (INCOMING) and `SupplierInvoice` (OUTGOING) since Tier 2 — **payroll (the single largest cost line item) never generated any bank transaction at all**. Detected via the mismatch between the published report and the database (1264 INCOMING/187.6M vs 719 OUTGOING/17.5M — physically impossible at costs on the order of 30M+/year). Fixed: `generate_payroll_bank_transaction()` (one aggregated transaction/month: net pay+skattetrekk+AGA, a deliberate simplification — in reality skattetrekk/AGA are remitted to Skatteetaten with a delay, not the same day, but that was beyond the scope of this fix) + a one-time migration `scripts/archive/fix_missing_payroll_transactions.py` (91 missing). After the fix: 810 OUTGOING (107.6M) vs 1267 INCOMING (188.3M) — still unequal (the company is profitable, that's expected), but no longer a structural gap.

### hour_entries
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| date | DATE | A working day (Mon-Fri) |
| employee_id | INTEGER (FK) | every employee logs hours, inside the employment window |
| project_id | INTEGER (FK) | the project for BILLABLE, CONTRACT and non-billable project time; NULL for other internal time and absences |
| activity_type | VARCHAR(20) | BILLABLE / CONTRACT / INTERNAL / SICK / VACATION / PARENTAL_LEAVE / WELFARE_LEAVE / FLEX_LEAVE / CHILD_CARE_LEAVE |
| hours | NUMERIC(4,1) | Leveranse/Teknologi: 7.5 on a worked day, 0 on an absence row. Salg: 7.5 (INTERNAL). Okonomi: 7.5, 9 at month end (INTERNAL) |

Business meaning: employee time tracking, not just consultant timesheets. **Generates no accounting postings at all** — purely operational data (no effect on the P&L, independent of `salary_generator`). **Salary treatment differs by absence type**: SICK, PARENTAL_LEAVE, WELFARE_LEAVE, FLEX_LEAVE, and CHILD_CARE_LEAVE are all paid at full ordinary salary (the employer pays and reclaims sykepenger/foreldrepenger/omsorgspenger from NAV) — matching "any other day". **VACATION is the one exception**: it is *not* paid via ordinary monthly salary — it's covered by feriepenger (holiday pay), which this project already models independently as the June salary swap (`seed/payroll.py::calc_june_salary` — the entire normal June salary is replaced by accrued feriepenger). That mechanism has no dependency on which specific calendar days are marked `VACATION` in `hour_entries` — the two systems just happen to both be "about vacation" without being wired together, which is fine since `salary_generator` never reads `hour_entries` at all. CONTRACT hours go only to customers who are onboarded and have not churned or gone bankrupt.

**All departments log hours (`hours_generator.py`)**: Leveranse/Teknologi use the Phase 6 billable/ticketing model below. **Salg** and **Okonomi** work full days, all of it `INTERNAL`: 7.5 h a day, Okonomi 9 h on the last 3 working days of the month (month-end close). Revenue does not depend on `hour_entries`. **E05** (System Architect, Teknologi) logs hours like everyone else since round 5a.

**Absence types, all four departments (`generators/leave_events.py` + `generators/vacation.py` + `generators/flex_leave.py`)**: checked in this order for every employee (except E05), each day — the first match wins and no department-specific hours are logged that day:
1. **SICK (long)** / **PARENTAL_LEAVE** / **WELFARE_LEAVE** — long-absence periods, `leave_events.employee_leave_periods()`.
2. **VACATION** — a hard 25 working days/year.
3. **FLEX_LEAVE** — 12 days/year, `flex_leave.employee_flex_leave_days()`.
4. **CHILD_CARE_LEAVE** — 10 days/year, `flex_leave.employee_child_care_leave_days()`.
5. A short, self-certified SICK day — ~5% per-day chance, independent of the above.

Details:
- **VACATION** — a hard 25 working days/year (Norwegian statutory minimum, prorated for a mid-year hire), placed with a realistic shape: a ~15-day contiguous "fellesferie" block in July, shorter 2-4 day clusters around Easter (computed via the standard computus algorithm) and Christmas, the remainder scattered through the year (`vacation.employee_vacation_days`, memoized per `(employee_id, year)`). If an employee's year is mostly consumed by a long SICK/PARENTAL_LEAVE block, fewer than 25 days end up actually placed — there's nowhere left to put them; accepted, not worked around further.
- **SICK (long)** — a small, once-per-tenure chance (12%) of a longer, certified block (~3-12 weeks), independent of the short daily 5% roll.
- **PARENTAL_LEAVE** — Norwegian-style `foreldrepermisjon`, up to **52 weeks total per event**, split into a **primary block** (20-39 weeks) at one employee, plus a separate **"fedrekvote" (father's quota) block** (~12-14 weeks, ~3 months) at a **different, randomly chosen employee**, starting the day after the primary block ends. Rolled independently **every year** an employee is active (6%/year for the primary trigger, ~1 case/year across a 17-person team), with a 2-year cooldown after a triggered *primary* event (the received father's-quota block is exempt from that employee's own cooldown — it isn't their event). Deliberately **not gender-assigned** — `EmployeeSeed` has no gender field, so both roles are picked symmetrically; the "different employee" stands in for a second parent without asserting any family relationship between two of these 17 fictional people (`leave_events._father_quota_assignments()`, a company-wide pass, not a per-employee one, since it writes into someone else's periods).
- **WELFARE_LEAVE** — short (1-3 days), occasional (15%/year), no cooldown (unlike parental leave, it can recur).
- **FLEX_LEAVE** ("dager til avspasering") — a hard 12 days/year, taken in blocks of at most 3 consecutive working days, with a mandatory 16-day gap before the next block (`flex_leave.employee_flex_leave_days`).
- **CHILD_CARE_LEAVE** ("omsorgsdager", sick-child care) — a hard 10 days/year, blocks of at most 2 days, no mandated gap (a sick child doesn't wait 16 days for the next one) — though blocks are still kept at least 1 day apart so they can never silently merge into a longer run than the 2-day cap implies.

All of these are precomputed deterministically per `employee_id` (`employee_leave_periods()` / `employee_vacation_days()` / `employee_flex_leave_days()` / `employee_child_care_leave_days()`, memoized like `client_events.py`/`company_events.py` — pure functions, no "today" input, safe across the backfill's separate OS processes) and, while active, replace that whole day with a single 0h entry of the matching type — no BILLABLE/INTERNAL/Salg/Okonomi hours logged for that employee that day.

**Safety check performed before backfilling this change** (per the task's own threshold): total annual BILLABLE hours for Leveranse/Teknologi, 2025, computed offline — **9603.1h before this change (long SICK/parental leave only) vs 9018.6h after (adding VACATION + the yearly-rolled PARENTAL_LEAVE + WELFARE_LEAVE) — a 6.09% drop, well under the 15% stop threshold.** No change to revenue logic (order_generator) or payroll (salary_generator) — see `test_payroll_unaffected_by_hours_changes`/`test_salary_generator_module_does_not_import_hours_at_all` in `tests/test_salary_generator.py`.

**A fixed idempotency bug (the 2026-09-04 incident, see `SESSION_HANDOFF.md`)**: `UNIQUE(date, employee_id, project_id, activity_type)` **never protected INTERNAL/SICK rows** (`project_id` is always `NULL` — Postgres treats `NULL <> NULL`, so two identical such rows don't violate this UNIQUE). Two overlapping `run_daily()` runs for the same day (the backfill + probably `daily.yml`) actually duplicated 12 entries in the live database — BILLABLE rows (`project_id NOT NULL`) deduplicated correctly, INTERNAL/SICK didn't. Fixed: a partial index `hour_entries_unique_null_project ON hour_entries (date, employee_id, activity_type) WHERE project_id IS NULL` (`schema.sql`) + `repository._save_hour_entry` changed from a named `ON CONFLICT (...)` to `ON CONFLICT DO NOTHING` with no column list (catches both indexes).

**Phase 6 — two daily models by department** (`hours_generator.py`, replacing the "one customer per day" pattern from Phase 4 — purely data realism, no effect on revenue/payroll):
- **Leveranse (support)** — a ticketing model (`generate_daily_support_hours`): a consultant serves 2-5 customers per day, short hour blocks proportional to segment (`TICKET_AVG_HOURS`), the billable total aims for a random target of 5.5-7.0h.
- **Teknologi (projects)** — a customer lifecycle (`client_lifecycle_phase`): a full day (7.5h) at a customer in the ONBOARDING phase (the first 2-6 weeks from `onboarding_date`, depending on segment), dispersed maintenance (like the ticketing model) for customers in the MAINTENANCE phase otherwise. The small Teknologi team (2 billable staff) runs one active implementation project at a time (`CONCURRENT_ONBOARDING_CAPACITY=1`).

### projects
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | 1-59; subscription projects 1-50, `numeric_id("PRJ001")..("PRJ050")`, S04 projects 51-59 (Phase 4: 1:1 with `customers`, not 8 manually maintained entries) |
| number | VARCHAR(20) (UNIQUE) | "PRJ001"-"PRJ050" — the same number as the matching `customer_id`; "PRJ051"-"PRJ059" S04 projects |
| customer_id | INTEGER (FK) | → customers.id (1:1, exactly one project per customer) |
| start_date | DATE | **Phase 4**: = `customers.onboarding_date` (fixed a previously misleading limitation — before Phase 4 it was always 2026-01-01/03-01, the date the catalog record was created, not the relationship start date) |
| end_date | DATE | subscription: the churn date (or end of the bankruptcy month) once passed, else NULL; S04: the last day of the project |
| status | VARCHAR(20) | subscription: ACTIVE / CLOSED; S04: COMPLETED |
| project_type | VARCHAR(20) | SUBSCRIPTION (PRJ001-PRJ050) / S04 (PRJ051-PRJ059) |

Business meaning: a container for consultant hours per customer — used exclusively by `hour_entries.project_id`, has no direct relationship to invoicing (`orders`). **Phase 4**: expanded from 8 (only some customers, manually picked) to 50 (all of them, including SMB, which previously had no project at all) — needed for dynamic consultant assignment (`hours_generator.assign_customers_to_consultants`), replacing the static `EMPLOYEE_PROJECT_MAP` from before this phase.

**Round 5a — activity types, S04 projects, holidays.**

| activity_type | Meaning | Productive |
|---|---|---|
| BILLABLE | billed by the hour: S04 projects only; the sum per project equals the invoiced quantity | yes |
| CONTRACT | work inside a subscription (support, maintenance, onboarding): productive, not billed by the hour | yes |
| INTERNAL | non-productive time, with or without a project | no |
| SICK, VACATION, PARENTAL_LEAVE, WELFARE_LEAVE, FLEX_LEAVE, CHILD_CARE_LEAVE | absence, always 0 hours | not counted |

**Utilisation** = (BILLABLE + CONTRACT) / (BILLABLE + CONTRACT + INTERNAL), Leveranse + Teknologi. Do not compute it from BILLABLE alone. It is about 71 % in 2025-2026 and 58-62 % in 2020-2022 (small portfolio), which `tools/verify.py` reports as a warning (L3-01). About 15 % extra non-billable time is logged on a project next to each block of project work.

No hours on weekends or Norwegian public holidays (`seed/workdays.is_hours_day`); invoice, payment and payroll dates do not use the holiday calendar. The nine S04 projects are listed in `seed/roster.py` from the large hourly invoices up to 2026-11; a later large S04 invoice needs a new entry (check L2-12 fails until then).

**Payroll reconciliation and June.** Feriepenger is paid in June **instead of** the salary (a deliberate assumption): a June payslip has wage type 260 only, no wage type 100 and no tax deduction line (net = gross, tax 0 — a simplification). Per year: wage type 100 on payslips = account 5000; wage type 260 = debits on account 2940. Account 5099 is the accrual of the holiday pay and is not part of either identity.

**Revenue by service.** Account 3000 is not split. The view `v_revenue_by_service (month, service_code, revenue)` takes invoice lines by service (S01-S04) minus credit notes; its monthly total equals account 3000.

### generation_state
| Column | Type | Description |
|---|---|---|
| key | TEXT (PK) | Pipeline name; today only `daily_pipeline` |
| value_date | DATE | The last calendar day the daily pipeline processed completely (the watermark) |
| updated_at | TIMESTAMPTZ | Last time it moved |

Business meaning: internal bookkeeping (phase 0.5a), not business data. `run_daily` processes every calendar day in `(watermark, today]` and moves the watermark only after a day is fully committed, so a day the cron missed (every weekend: the workflow runs Mon-Fri) is caught up on the next run instead of being lost. The watermark only moves forward (`GREATEST` on upsert). RLS is on with no policy: the read-only roles see nothing. `run_backfill.py --mode daily` sets it to its end date.

### Analytical dimensions (round 4, step 6)

Decision of 2026-11-29: department on the whole operating result, project on revenue and on labour, a yearly budget, the whole history 2019-2026. **No amount changed**: every account keeps its monthly total to the cent (verified against the production ledger before the step: 3036 account-month cells, 0 differences); only the lines were split and labelled.

| Account(s) | Department |
|---|---|
| 3000 / 3100 revenue (and the credit notes against it) | 1 Salg (the selling unit, as the order's department has always been) |
| 5000 / 5099 / 5400 / 5420 labour | the department of the employee paid (one line per department, and per project) |
| 4290, 4292 delivery cost of the support service | 2 Leveranse |
| 4291 Microsoft/Azure resale, 6410 software licences, 6540 equipment | 3 Teknologi |
| 7000 travel, 7320 advertising, 7420 representation | 1 Salg |
| 5900, 6015 depreciation, 6300 rent, 6600, 6700 external services, 6800 office, 6900 telephone, 7350 canteen, 7500 insurance, 7790, 7830 loss on receivables | 4 Okonomi (administration cost centre) |
| 8xxx financial items, 8300 tax, balance sheet | none |

**Project.** The revenue line of an invoice carries the project of its customer (PRJ = customer, 1:1) when the project has started on the invoice date; the credit note carries the same project as the invoice line it corrects. Labour: an employee's month is spread over the projects they logged hours on in proportion to the hours; the hours on no project (internal work, sickness, leave) leave that share without a project (about 23 % of the payroll carries a project). The same shares serve salary, holiday-pay provision, employer tax and pension, so a project's labour cost is complete.

### budgets / v_budget_vs_actual
`budgets (year, month, account_number, department_id, amount)`: the annual budget of the operating result, **in the ledger's sign** (cost positive, revenue negative), 2369 rows for 2020-2026; there is **no budget for 2019** (founding year). It is written once on 1 January (`generators/budget.py`) from the previous year's ledger and the roster, never from the year it describes, and is never revised. Assumptions: revenue = last year x (1 + the planned growth: 2020 +130 %, then +15 / +20 / +22 / +18 / +15 / +14 %) spread evenly; delivery cost = planned revenue x last year's cost ratio; labour = the roster on the first working day of the month with a flat 3 % raise from July (no sickness, June planned like any month); other 6xxx/7xxx cost = the same month last year + 3 %; **not budgeted**: 7830 loss on receivables, 6015 depreciation.

`v_budget_vs_actual` (also the sheet `Budzet_vs_wykonanie`): `month` (YYYY-MM), `account_number`, `account_name`, `department_id`, `department_name`, `budget_amount`, `actual_amount`, `variance_amount` (= actual - budget; for a cost positive means an overspend, for revenue negative means more than planned), `variance_pct`. A row exists where there is a budget or an actual; `variance_pct` is NULL without a budget. Revenue against budget by year: 17.49 vs 16.41 mln (2020), 19.80 vs 20.11, 23.30 vs 23.75, 29.66 vs 28.43, 34.40 vs 35.00, 39.80 vs 39.55 mln (2025).

### Profile `dirty` and `dq_ground_truth` (round 4, step 4b)

Decision of 2026-11-29 (D2): the clean data is the default (production, API, dashboard, all invariants); a second profile, `dirty`, is **the same data plus injected defects**, generated into a **local** Postgres database and an export file only, never into production or the API. `tools/make_dirty.py` copies the clean local database into `norfingen_dirty`, injects 350 defects (about 1-2 % of the records of each area, one `random.Random(4242)`, so the same source and seed give the same result, byte for byte in the ground truth) and writes `norfingen_export_dirty.xlsx` (the same sheets as the clean export plus the sheet `dq_ground_truth`) and `norfingen_dq_ground_truth.csv` (both git-ignored). The clean database is not modified.

`dq_ground_truth` (only in the dirty database): `defect_id` (DQ0001...), `family`, `defect_type`, `table_name`, `record_id`, `field`, `original_value`, `dirty_value`, `description`, `detection` (a rule that finds it), `severity` (low / medium / high), `invariant` (the checks of the clean suite that it broke on the reference run; empty = none catches it, only the `detection` rule does).

| Family | Defect types (count) |
|---|---|
| master data (26) | name typo (4), upper/lower case or spacing in a customer (3) or supplier (2) name, duplicate customer card with a name variant and no transactions (3), invalid postal code (4), city not matching the postal code (4), duplicate customer number (2), supplier organisation number missing (2) or not nine digits (2) |
| purchase documents (48) | duplicate supplier invoice with the number suffix `-K` (12): 4 left open, 4 **paid twice**, 4 reversed by a storno voucher but still UNPAID; due date before the invoice date (10); bank payment smaller than the invoice (10); payment no longer linked to its invoice (8); net + VAT <> gross (8) |
| general ledger (104) | cost booked to the wrong account (30, the department still follows the original), VAT code lost (20), operating-cost voucher dated on a Saturday (15), voucher unbalanced by øre (20) or by whole kroner (8), input-VAT line with the wrong sign (6), manual voucher without lines (5) |
| sales invoices and hours (172) | negative payment term (25), missing payment terms (15), invoice issued twice a day apart and never paid (12), receivable line on another customer (10), more than 12 hours in one entry (40), hours on a project before it started (40), hours on a Saturday (30) |

The source data has no customer organisation numbers or e-mails and no supplier bank accounts, so defects of those kinds are not injected. On the reference run `tools/verify.py` gives **47/47 on the clean database and 31/47 on the dirty one** (T1, T2, T6, T8, T12, T14, T19, T24, T26, T31, T32, T38, REG_A, REG_B, Q1 = 5 vouchers without lines, Q2 = 34 unbalanced vouchers); that is the intent, not a regression.

### ref_currencies
Round 4, step 5 (decision D3, narrowed 2026-11-29). Norges Bank's daily spot rate, NOK per 1 unit: `currency` (USD / EUR), `rate_date` (business day), `nok_per_unit`, `source`. 1997 days each, 2018-12-20 .. 2026-11-27, **real data** (data.norges-bank.no, dataset EXR, 14:15 CET), bundled as `src/norfingen/seed/fx_rates_nok.csv`; beyond the end of the file the last rate is held (extend it with `tools/update_fx_rates.py`).

**Foreign suppliers.** Microsoft Norge AS (L01) invoices in **USD**, Crayon Group AS (L10) in **EUR**, both their purchase invoices and their COGS accruals; everyone else stays in NOK. The prices and every amount in NOK are UNCHANGED (margins, COGS and totals did not move): a foreign document only carries `currency`, `foreign_amount` (gross, in that currency) and `exchange_rate` (the Norges Bank rate of the business day BEFORE the booking day, `rate_date`) on `supplier_invoices` and `cogs_payables` (NULL = NOK); `foreign_amount x exchange_rate` = the booked gross to half a cent of the currency. **Payment:** the bank moves the foreign amount at the rate of the day before the PAYMENT day (`bank_transactions.amount` is that NOK, `paid_amount_nok` in the sheet); 2400 is cleared by what was booked and the difference is the realised exchange difference: a loss `Dr 8160`, a gain `Cr 8060` (in the same BANK voucher). **Year end:** on 31 December the foreign documents still open are revalued to the closing rate (`ADJUSTMENT` voucher `Valutaomregning <date>`: 2400 per supplier against one of 8160 / 8060) and the entry is reversed on the first working day of January (`Reversering valutaomregning <date>`). Not modelled: foreign VAT / reverse charge (the input VAT stays the 25 % of the NOK net, as before), foreign bank accounts, hedging. `Zobowiazania_COGS` gained `currency`, `foreign_amount`, `exchange_rate`, `paid_amount_nok`; `Faktury_zakupu` gained `currency`, `foreign_amount`, `exchange_rate`.

### credit_notes
Round 4, step 4a (profile `clean`: a real business event, not a defect). One row per credit note against a sales invoice (at most one per order).

| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| order_id | INTEGER (FK, UNIQUE) | → orders.id, the invoice that is corrected |
| customer_id | INTEGER (FK) | → customers.id |
| credit_date | DATE | Working day, 5 days after the invoice up to the day before its due date; about 40 % fall in the month after the invoice |
| net_amount, vat_amount, gross_amount | NUMERIC(14,2) | Positive amounts of the credited part |
| is_full | BOOLEAN | The whole invoice is cancelled (about a third of the notes); otherwise 10-60 % of the net amount |
| reason | TEXT | Prisjustering / Feilfakturering / Kreditt for nedetid (SLA) / Redusert omfang / Dobbeltfakturering |
| voucher_id | INTEGER (FK) | → vouchers.id, type `CREDIT_NOTE`: `Dr 3000 net / Dr 2700 VAT / Cr 1500 gross` |

Business meaning: 1.7 % of the invoices (spec 1.5-2.5 %, about 1 % of the revenue) are credited BEFORE the customer pays, so the customer pays the reduced amount (a full note: nothing). Revenue in the ledger and in `PL_miesiecznie` is net of the notes, in the month of the credit date; the invoice itself (`orders`, `Faktury_sprzedazy`) stays untouched. The decision is a pure function of the invoice (`generators/credit_note.py`), a written-off invoice is never credited. A credit note AFTER the payment (a refund or a credit balance) is not modelled.

**What else changed with it (same step).** *Lateness:* about 11 % of the invoices are paid after the due date (it was 1.7 %), 8-9 days late on average (1-45 days; 15 % of the customers are chronic late payers); a payment 15 or more days late pays default interest (forsinkelsesrente, a rounded rate table per year, `Cr 8050 Annen renteinntekt`, below EBIT). *Instalments:* about 4 % of the invoices are paid in two parts (30-70 % first, the rest 7-21 days later). *Bankruptcy:* 40 % of the write-offs lodge a claim in the estate (`fordring i konkursbo`): the write-off voucher covers only the part that will not be paid (5-25 % of the gross stays on 1500) and the estate pays that part as a dividend 6-12 months later. `PL_miesiecznie` / `v_pl_monthly` got the appended column `credit_notes`. The whole schedule is `generators/payment_schedule.py`; every decision is deterministic per invoice and pinned by the golden hash components `credit_notes`, `payment_schedules` and `estate_claims`.

### cogs_payables
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| voucher_id | INTEGER (FK, UNIQUE, CASCADE) | → vouchers.id - the accrual voucher (`Dr 4291|4292 / Cr 2400`); one payable per accrual |
| supplier_id | INTEGER (FK) | → suppliers.id - one of the three suppliers of the account (`roster.COGS_SUPPLIER_SHARES`, round 2); the same supplier sits on the 4291/4292, 2710 and 2400 postings |
| account_number | INTEGER (FK) | 4291 or 4292 - the cost account that was debited |
| accrual_date | DATE | The accrual voucher's date |
| payment_due_date | DATE | the LAST WORKING DAY OF THE MONTH AFTER THE ACCRUAL (`opex_generator.cogs_payment_due_date`, round 2 point 1); already a working day, so the payment is booked on it. Exactly one payment per supplier per month (gl_checks T21). The old `accrual + 30 days` skipped months (a 30/31 accrual fell due on the 1st of the month after next) |
| description | TEXT | The accrual voucher's description (e.g. `Videresalgskostnad Microsoft/Azure oktober 2026`) |
| amount_excluding_vat_currency | NUMERIC(14,2) | NOK, the NET cost on 4291 / 4292 (audit 2026-11-16, phase 2); unchanged from before the VAT existed |
| vat_amount_currency | NUMERIC(14,2) | NOK, 25 % input VAT booked on 2710 (`expected_vat_amount(net)`) |
| amount_currency | NUMERIC(14,2) | NOK, **GROSS** (net + VAT) since phase 2; equals the credit on 2400 to the cent and the bank payment |
| status | TEXT | `UNPAID` / `PAID` - flipped to PAID only by the booked payment (a `bank_transactions` row with `cogs_payable_id`) |

Business meaning (accounting phase 4, `docs/SPEC_poprawki_ksiegowe.md`, variant B): the monthly COGS pass-through cost is booked as an accrual (`Dr 4291|4292 / Cr 2400 Leverandørgjeld`) but, unlike a purchase invoice, has no `supplier_invoices` row behind it - so it could never be paid, and 88 mln NOK stayed on 2400 for good. This table makes each accrual a payable: a due date, an amount, a status. It is paid exactly like a purchase invoice (`Dr 2400 / Cr 1910` on the due date; since round 2 the due date is the last working day of the month after the accrual, so one payment per supplier per month; no late-payment model for suppliers), and `save_bank_transactions` flips the status.

The supplier ledger therefore reconciles as: **balance of 2400 = -(UNPAID purchase invoices + UNPAID COGS payables)**, to the cent. On 2026-11-01: 4 935 621,86 = 268 988,46 + 4 666 633,40 (the October and November accruals, both still open). The `Zobowiazania_COGS` export sheet lists the payables with `status` as the open/paid flag and `paid_date`; `gl_checks.sql` T8 adds them to the expected balance. Giving COGS real purchase invoices instead (variant A) is on the README backlog.

RLS on, read-only policy for `analyst`, like every other table.

### vat_settlements
| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| voucher_id | INTEGER (FK, UNIQUE, CASCADE) | → vouchers.id - the settlement voucher (MANUAL, `MVA-oppgjør termin N YYYY (måned–måned)`) dated on the last day of the term |
| period_year, term | INTEGER | The year and the term 1..6 (jan-feb, mar-apr, may-jun, jul-aug, sep-oct, nov-dec); UNIQUE together |
| period_start, period_end | DATE | First and last calendar day of the term |
| payment_date | DATE | The due date moved to the next working day: term 1 → 10 Apr, 2 → 10 Jun, 3 → 31 Aug, 4 → 10 Oct, 5 → 10 Dec, 6 → 10 Feb of the NEXT year |
| output_vat | NUMERIC(14,2) | Credit turnover of 2700 in the term (read from the ledger, settlement vouchers excluded), positive |
| input_vat | NUMERIC(14,2) | Debit turnover of 2710 in the term, positive |
| balance | NUMERIC(14,2) | `output_vat - input_vat`: > 0 is paid to the tax authority, < 0 is refunded (the company's very first term, jan-feb 2019, is a refund: costs, no sales yet) |
| status | TEXT | `UNPAID` until the booked bank transaction (`bank_transactions.vat_settlement_id`) flips it to `PAID`; a term whose balance is exactly 0 is `PAID` from the start |

Business meaning (accounting phase 5): before it, 2700 and 2710 only ever grew (53 mln NOK output VAT, 3.8 mln input VAT) and nothing was settled with the tax authority. Now, as in Tripletex, each term is closed in two steps. **Last day of the term** (30 Apr for mar-apr): `Dr 2700 output / Cr 2710 input / Cr 2740 difference` (Dr 2740 for a refund) - 2700 and 2710 are back to zero for that term. **Payment date** (10 Jun): `Dr 2740 / Cr 1910` (refund: `Dr 1910 / Cr 2740`). The balance of 2740 is therefore exactly the sum of the settlements still `UNPAID` (on 2026-11-01: 1 928 491,64 = term 2026-T5, due 10 Dec 2026); 2700/2710 hold only the term in progress. The totals are read from the ledger, not recomputed from invoices. Export sheet `Rozliczenia_MVA`; `gl_checks.sql` T12 (2700/2710 = 0 after the term) and T13 (2740 = 0 per term after its payment date).

RLS on, read-only policy for `analyst`, like every other table.

---

## Phase 7 — the random life-events layer

A deterministically random layer of business events, added so the data stops looking too smooth/linear between the checkpoints from previous phases. **This is not ML** — it's a probability space with assigned probabilities, rolled via `random.Random(string)` (never `hash()`), so it's deterministic: the same seed = the same result on every repeated backfill. Adds no new column/table in Supabase — the whole layer lives in the generators (Python) layer, affecting already-existing tables (`orders`, `order_lines`, `supplier_invoices`, `vouchers`, `hour_entries`) exactly like any other generator mechanism.

**Architecture — a pure, memoized state function, not a mutable ledger.** The Phase 7 prompt (Task 2d) assumed "in-memory state, a single sequential backfill run is enough." Checked and found **not accurate** for this repo: the backfill is in practice TWO separate processes run one after the other (`run_backfill.py --mode monthly`, then `--mode daily`), and `--mode daily` and the live cron (`run_daily.py`, `.github/workflows/daily.yml`) share the same function, called once per process/day. No mutable state object passed in from outside would survive between them. Instead: `customer_event_state_asof(customer_number, year, month)` / `company_event_state_asof(year, month)` — pure functions, recursively advancing month by month from the starting point (the customer's onboarding / the company's 2019-01 founding), cached via `functools.lru_cache`. They give an identical result regardless of which process/call asks for them — a stronger version of the same determinism requirement, not a violation of it. See `SESSION_HANDOFF.md` Phase 7 for the full rationale.

### Client-level events (`src/norfingen/generators/client_events.py`)

The `CLIENT_LIFE_EVENTS` catalog (5 codes), rolled every month per active subscription customer (patterns A/B/C — **K06, the only pattern-D/consulting customer with no fixed service bundle, is deliberately excluded**, see the file):

| Code | Segments | Probability/month | Effect |
|---|---|---|---|
| `OFFER_EXPANSION` | Mid-market, SMB | 0.4% | Permanently adds service S04 (the only one with `availability=ALL` — S02/S03 have segment restrictions that would break pricing, see below) |
| `OFFER_REDUCTION` | Enterprise, Mid-market | 0.3% | Permanently removes one service (never S01) |
| `TEMPORARY_HARDSHIP` | all | 0.4% | 2-4 months: 40-60% reduction of THIS customer's support ticket volume + a raised bad-debt threshold (x5, 2%→10%) |
| `BANKRUPTCY` | SMB | 0.08% | Permanent churn starting next month; the trigger month's final invoice is forced to `WRITTEN_OFF` |
| `ONE_OFF_LARGE_PROJECT` | Enterprise, Mid-market | 0.5% | An extra S04 order, 80-200h at the hourly rate (vs. the standard 20-50k NOK flat fee from Phase 2's `should_generate_extra_consulting`) |

A customer has at most one "big" event at a time — while a `TEMPORARY_HARDSHIP` window is active, nothing new is rolled; `OFFER_EXPANSION`/`OFFER_REDUCTION` are permanent (applied once, never rolled again).

**A bug found and fixed during implementation**: the original expansion map (SMB→S02, Mid-market→S03) violated the already-existing `Service.availability` constraints (S02=`ENTERPRISE_MID`, S03=`ENTERPRISE_ONLY`) — the missing price for SMB/Mid-market caused a `TypeError`. Both segments now expand into S04.

**One source since phase 0.5b.** The revenue/cost effects live in `generate_monthly_orders`/`generate_monthly_opex`, and the live cron now uses those very functions (`generators/day_events.py` generates the month whole and each day takes its slice), instead of a separate, poorer `generate_daily_orders` that only respected BANKRUPTCY. Before this, a cron-built month silently lacked extra consulting, large projects, hardship/macro-shock bad-debt effects and all operating costs (October 2026: +4 extra-consulting orders and the whole cost side were missing).

### Company-level events (`src/norfingen/generators/company_events.py`)

The `COMPANY_LIFE_EVENTS` catalog (3 codes), rolled once a year (`roll_company_events` — for the whole company, not per customer):

| Code | Probability/year | Effect |
|---|---|---|
| `EQUIPMENT_INVESTMENT` | 35% | A one-off L05 Sandvik invoice, 80-250k NOK (always > the 30k capitalization threshold → account 1200), independent of L05's regular schedule (3-5x/year) |
| `UNPROFITABLE_QUARTER` | 25% | Real transactions across the whole quarter: a 0.85-0.95x reduction in ticket volume (company-wide, multiplies with fellesferie) + a one-off opex cost (account 7790 "Annen driftskostnad", new, 40-120k NOK — an amount chosen independently, the task only gave a `magnitude_range` for the volume) |
| `SUPPLIER_RENEGOTIATION` | 30% | A permanent cost change for one of L01-L08 (randomly chosen), -15%..+10%, starting the rolled month; successive renegotiations of the same supplier compound |

### Norwegian B2B seasonality (`src/norfingen/generators/seasonality.py`)

Pure multipliers with no randomness: `fellesferie_activity_multiplier` (July x0.5 of ticket volume), `q4_budget_flush_multiplier` (November/December x1.4 of the extra-consulting threshold for Enterprise/Mid-market), `january_new_initiative_boost` — **written, but deliberately not wired up** (there's no discrete "new S02 project" mechanism in the code analogous to extra-consulting).

### Log of actually-rolled events

`scripts/log_life_events.py` — generates `docs/faza7_life_events_log.csv` (purely reporting, doesn't touch the database) with the full list of client- and company-level events along with their details (amounts, the rolled service, the supplier). Re-run it after any change to this layer's calibration.

### A known bug found and fixed (Task 4)

`test_fellesferie_reduces_july_ticket_volume` (Task 4's regression tests, run against the full `generate_daily_hours` pipeline, not an isolated call with a manually shared seed) showed that July had MORE tickets than June — the opposite of intended. Cause: the seasonal multipliers scaled only `target_billable`, which in practice is almost never the binding constraint of the loop in `generate_daily_support_hours` (the actual ceiling is `n_clients_today`, max 5 customers x ~1h ≈ 5h, already below the unreduced 5.5-7h target). Fixed: the multiplier now also scales `n_clients_today`.

---

## Read-only access (BI / Power BI, Step 2)

Two roles, layered:

- **`analyst`** (`NOLOGIN`) — purely technical, defines the target privilege set: `GRANT SELECT ON ALL TABLES IN SCHEMA public` (**22/22 tables with an active RLS policy `USING (true)`** — see "Security audit" below, previously 6 reference tables had no RLS at all) + `ALTER DEFAULT PRIVILEGES` (future tables automatically readable, no manual GRANT needed on each migration).
- **`powerbi_reader`** (`LOGIN`, `CONNECTION LIMIT 3`) — the real role for actually logging in from Power BI (or any other BI tool). Inherits the full set of `analyst`'s privileges/policies via `GRANT analyst TO powerbi_reader` — nothing is duplicated. Created/rotated by `scripts/setup_powerbi_reader.py` (password generated randomly on every run, printed ONLY to stdout, never lands in the repo/`.env`).
- **`demo_reader`** (`LOGIN`, `CONNECTION LIMIT 2`, `statement_timeout=10s`) — publicly available test access (`docs/API_ACCESS.md`). A separate role from `powerbi_reader` (independent rotation/revocation), but the same `analyst` inheritance mechanism. **Since 2026-09-04 this is also the role the REST API service (`api/`) connects as** — the only role used by `api/db.py` for data queries, never `service_role`/`postgres`.
- **`api_key_manager`** (`LOGIN`, `CONNECTION LIMIT 5`, `statement_timeout=10s`, 2026-09-04) — does NOT inherit `analyst`, has no access to any table besides `api_keys`/`export_requests` (`GRANT SELECT, INSERT, UPDATE` on `api_keys`, `GRANT SELECT, INSERT` on `export_requests`). Used by `api/auth.py` (key validation + rate limiting), `api/routers/keys.py` (self-service key generation — `INSERT` added in the self-service portal session), and `api/routers/export.py` (the `export_requests` counter). See `scripts/setup_api_backend.py`.

**Connection string for Power BI Desktop** (Get Data → PostgreSQL database): host/port/dbname from `DATABASE_URL`, but **the username must be in the Supabase pooler format** `powerbi_reader.<project_ref>` (not just `powerbi_reader`) — `scripts/setup_powerbi_reader.py` prints the ready, correct username. `Encrypt connection` (SSL) is required.

Verified working (not just configured): connecting as `powerbi_reader`/`demo_reader` correctly **reads** RLS and reference tables, and correctly **rejects** a write attempt (`INSERT` → `InsufficientPrivilege: permission denied for table orders`).

### Security audit (2026-09-04) — two gaps found and fixed

A full, purely diagnostic audit of roles/RLS/views/API keys (a separate session) found two gaps, both fixed immediately in the next session:

1. **6 reference tables with no RLS** (`accounts`, `departments`, `employments`, `products`, `salary_specifications`, `vat_types`) — this was a deliberate Step 2 decision (catalog data, not per-row), but combined with gap #2 below it constituted a real write risk. **Fixed**: RLS enabled on all 6, policy `analyst_read_only FOR SELECT TO analyst USING (true)` — identical to the other 14. **Now 20/20 tables have RLS.**
2. **The default Supabase roles `anon`/`authenticated` had full CRUD privileges** (`INSERT`/`UPDATE`/`DELETE`/`TRUNCATE`, not just `SELECT`) on all tables — an automatic `ALTER DEFAULT PRIVILEGES` granted by Supabase at project creation, never deliberately revoked. For the 14 tables with RLS this was mostly a theoretical problem (RLS denies roles outside a policy by default), but for the 6 tables without RLS (before fix #1) it was a **real, open write/delete vector** for anyone holding a public Supabase `anon` key (PostgREST is automatically exposed on every project, regardless of whether the code uses it). **Fixed**: `REVOKE ALL ON ALL TABLES/SEQUENCES/FUNCTIONS IN SCHEMA public FROM anon, authenticated` + an analogous `ALTER DEFAULT PRIVILEGES REVOKE`, so future tables don't automatically inherit this either. This project doesn't use (and never has used) Supabase API keys in its code (only a direct Postgres connection via `DATABASE_URL`) — `anon`/`authenticated` had no legitimate reason for any privileges here.

Verified after the fix: `run_daily.py` still saves correctly (the `postgres` role has `rolbypassrls=true`, owns all the tables — RLS doesn't apply to it), `demo_reader`/`powerbi_reader` still read correctly (through `analyst`), `anon`/`authenticated` (tested via `SET ROLE`, since both are `NOLOGIN` — only reachable through the PostgREST layer) now get `permission denied` on every `SELECT`/`INSERT` attempt, on any table. 233/233 tests unchanged.

### BI views (Step 2, Task 2)

Three flat views (`CREATE OR REPLACE VIEW ... WITH (security_invoker = true)`, PG15+/Supabase PG17) — Power BI gets ready-made tables instead of writing JOINs on every report:

| View | Source | Note |
|---|---|---|
| `v_sales_flat` | `orders` JOIN `customers` JOIN `order_lines` | `amount_including_vat_currency` is an **alias** of the `order_lines.amount_currency` column (not a rename — see below) |
| `v_pl_monthly` | `orders`/`order_lines` (revenue, less `credit_notes`) FULL OUTER JOIN `vouchers`/`postings` (costs) | Round 4, step 2: five columns appended after `is_partial`: `depreciation` (60xx, already INSIDE `operating_cost`, so `operating_result` is EBIT), `ebitda` (= `operating_result` + `depreciation`), `financial_result` (8000-8299: income positive, cost negative), `tax` (83xx, positive), `net_result` (= `operating_result` + `financial_result` - `tax`). The same pattern as `export_queries.PL_miesiecznie`. Column `is_partial` (BOOLEAN, also in the `PL_miesiecznie` sheet and in `/pl/monthly`) is true for the month that is not over yet, i.e. whose last day is after the newest generated date. Payroll and COGS are booked at month end (as in Tripletex), so that month shows revenue without its costs; trailing-12M, YTD and yearly KPIs (`/pl/yearly`, `/pl/trailing-12m`) leave it out. The raw row stays in the data Round 4, step 4a: `revenue` is now NET of credit notes (in the month of the credit date), and one column is appended after `net_result`: `credit_notes` (the net amount credited in the month) |
| `v_invoice_status` | `orders` + scalar sub-queries on `order_lines`, `credit_notes`, `bank_transactions`, the write-off voucher | Round 2, point 1: ONE row per sales invoice, the single source of truth for its state: `invoice_status` (`WRITTEN_OFF` only when the write-off voucher is booked, `PAID` when a payment is booked, `OVERDUE`, `OPEN`), `is_overdue`, `payment_due_date`, `paid_date`, `paid_late`, `write_off_voucher_id`, plus `write_off_pending` / `write_off_planned_date` for an invoice the generator already treats as bad debt but whose voucher is not booked yet (it stays OVERDUE until that day - never "written off without a voucher"; e.g. order 1761 until 2026-12-23). `orders.status` is the generator's internal intent, NOT the invoice state - read it only through this view. `Faktury_sprzedazy` (Excel + API) joins this view. "Today" is the newest generated date Round 4, step 4a: new status `CREDITED`; `PAID` means nothing is open (the last instalment); appended columns `gross_amount`, `credited_amount`, `paid_amount`, `interest_amount`, `written_off_amount`, `open_amount` (= the invoice's share of 1500), `is_partially_paid`, `first_payment_date` |
| `v_balance_monthly` | `vouchers` JOIN `postings`, cumulative | Round 4, step 2: the balance sheet at the END of every month, since the first voucher. Assets (1xxx: `fixed_assets_net` = 1200 + 1209, `receivables`, `cash`, `other_assets`) = liabilities (21xx-29xx: `long_term_debt`, `trade_payables`, `tax_payable`, `vat_net`, `payroll_and_pension`, `other_liabilities`) + equity (`share_capital` + `retained_earnings` = the results of the EARLIER calendar years, nothing is closed in the ledger + `result_ytd`). `balance_check` = assets - liabilities - equity, ZERO in every month (gl_checks T24). `is_partial` marks the month in progress: payroll and COGS are booked at month end, so its equity and cash are not final. Export sheet `Bilans_miesiecznie` |
| `v_headcount_monthly` | `hour_entries` | Counts distinct employees logging hours that month. Used to undercount by excluding Salg/Økonomi (billable-only tracking) — **fixed as a side effect of the "realistic hours model" feature**: all departments now log hours, so this tracks the true headcount minus E05 (the one permanent exception), once the backfill for that change has run |

All three: `GRANT SELECT ... TO analyst` (inherited by `powerbi_reader`).

**Two deliberate deviations from the prompt's SQL sketch** (not copied blindly):
1. `v_pl_monthly` computes `revenue` from `orders`/`order_lines`, **not** from `postings` (`account_number BETWEEN 3000 AND 3999`, as the sketch suggested) — these postings never exist in this database (verified: 0 rows), see the header of this document. Copying the sketch verbatim would give a view that always returns `revenue = NULL`.
2. `v_sales_flat.amount_including_vat_currency` is an alias, not a physical rename of `order_lines.amount_currency` — "Basket 1" (renaming the column to match the real Tripletex API) was only **proposed**, never explicitly accepted or carried out in the generators/tests. The view gives the correct name in BI right now without a risky change to the physical schema.

**`security_invoker = true`** on all three — without this, a view by default reads its source tables with the privileges of the *view's owner* (`postgres`, which bypasses RLS), not the role actually querying it. Today the policies are `USING (true)` so this doesn't change the visible data, but it prevents a view from silently bypassing RLS if someone ever adds an actually-filtering policy.

### `api_keys` (2026-09-04, REST API service infrastructure)

| Column | Type | Description |
|---|---|---|
| id | SERIAL (PK) | |
| key_hash | TEXT (UNIQUE) | `sha256(raw_key)` — the raw key never lands in the database, only on stdout once at generation time (`api/scripts/generate_api_key.py`) |
| owner_label | TEXT | Description/owner of the key (e.g. "demo-curl-test") |
| rate_limit_per_hour | INT | Requests/hour limit, default 100, configurable per key |
| revoked | BOOLEAN | Revokes a key without deleting the row (audit trail) |
| request_count_this_window / window_start | INT / TIMESTAMPTZ | The rate-limit counter, updated atomically in `api/auth.py` (`SELECT ... FOR UPDATE`) — an extension beyond the prompt's sketch (which only had `last_used_at`), so the limit survives a service restart without holding state in process memory |
| last_used_at | TIMESTAMPTZ | The key's last use |
| requester_label | TEXT | Self-service portal (Task 1, `api/routers/keys.py`) — exactly what the user typed into the form; deliberately duplicates `owner_label`, so self-service keys could one day be distinguished from manual ones without guessing from the label's content |
| self_service | BOOLEAN | `true` for keys generated via `POST /api/v1/keys/request`, `false`/`NULL` for manually issued keys (`api/scripts/generate_api_key.py`) |
| created_from_ip | TEXT | The requester's IP at generation time — the only identifying data collected (deliberately **no email address**), used solely for the 3 keys/IP/day limit |

RLS enabled, **with no policy for `analyst`/`demo_reader`/`powerbi_reader`** — deliberately invisible to read-only data consumers, only `api_key_manager` (policy `api_key_manager_access FOR ALL USING (true)`) and `postgres` (RLS bypass). Since the self-service portal, `api_key_manager` can also `INSERT` new keys (`POST /api/v1/keys/request`) — `api/scripts/generate_api_key.py` (manual issuance) still connects as the owner, independently. Not counted among the 20 domain tables tallied elsewhere in this document.

### `export_requests` (self-service portal, export on demand)

The rate-limit counter for `GET /api/v1/export/{format}` (1 export/5 min/IP) — a deliberately separate, minimal table (`id`, `ip`, `created_at`) rather than extending `api_keys`'s semantics, since export doesn't require an API key at all. Handled by the same `api_key_manager` role (`GRANT SELECT, INSERT`), RLS enabled, a policy analogous to `api_keys` (only `api_key_manager`/`postgres`).

## Known overall limitations

1. ~~**No revenue postings** (accounts 3000/3100)~~ — **fixed in accounting phase 3**: every invoice is booked (`OUTGOING_INVOICE`). All revenue is booked on **3000**; account 3100 (Lisensintekter) exists in the chart but stays unused - the specification books revenue on 3000 and no figure would change by splitting off licences. Revenue in the BI views still comes from `orders`/`order_lines`, deliberately (see the header).
2. ~~`bank_transactions` requires manual re-repair after every `TRUNCATE`~~ — **fixed in phase 0.5b**: supplier payments are produced by the same day-by-day pipeline as everything else, so a reset is `TRUNCATE ... RESTART IDENTITY` + `python run_backfill.py`, nothing to repair by hand (`scripts/fix_outgoing_transactions.py` is deleted).
3. **Phase 1 metadata** (`customers.segment/onboarding_date/churn_date/price_multiplier`, `services`, `products.service_code`) previously existed **only in Python** (`roster.py`) — it's now also in Supabase, but historical queries/dashboards written before Phase 1 may have omitted it.
4. **`projects.start_date` = `customers.onboarding_date` since Phase 4** (before Phase 4 it was independent, a static 2026-01-01/03-01 — a limitation that has been FIXED, kept in the history as an example of an earlier design mistake).
5. **RLS enabled with no write policies of its own** — only `postgres` (RLS bypass) can write; the `analyst` role has pure read (SELECT) on **20/20 tables with active RLS** (see "Read-only access" below — until 2026-09-04, 6 reference tables had no RLS at all, fixed in that day's security audit). **Step 2 (2026-07) fixed a Phase 1 gap**: RLS policies alone weren't enough for reading — the base `GRANT SELECT` was missing, so `analyst` (and `powerbi_reader`, which inherits from it) would get "permission denied" on every query despite having correct policies.
6. **No staff turnover** (round 4, step 3 added five HIRES in 2024-26, but still no departures, notice periods or overtime) (`employments.end_date` always NULL) and **low customer churn** (K09, K15 — both SMB) — the model is deliberately simple, not a full portfolio-dynamics simulation.
7. **The `services` table shows only `LEGACY_SERVICES`** (Phase 4) — `SCALE_SERVICES` (prices for customers onboarded from 2023-01-01) exists only in Python code, not in Supabase. See the `services` and `customers` sections above.
8. **Extra-consulting (S04 beyond K06) doesn't run in `run_daily.py`'s daily mode** — `should_generate_extra_consulting`/K06-style consulting only run in `generate_monthly_orders` (historical backfill), not in the daily production rhythm. See `SESSION_HANDOFF.md` (Phase 2).
9. **E17's salary (950,000 NOK/year)** was set under the pressure of Phase 4's payroll-budget calibration (top-down from the margin target) — **not from an analysis of real Norwegian salary levels**, left unchanged in Phase 6 (headcount, not the rate, was that correction's lever). A candidate for revision if someone further calibrates the model against real-world pay rates.
10. **Retry/reconnect exists for the backfill** (`run_backfill_daily()`, `terminate_stale_sessions()`) **but the process itself does not survive an actual computer shutdown/sleep, nor a hung (not fail-fast) network connection** — in that case the process hangs with no error logged (observed in Phase 6: `ps` showed the process alive, but with no CPU-time growth and no new database rows for >30 min) and has to be killed manually, then the backfill resumed from the last processed day (`SELECT MAX(date) FROM hour_entries`) — check whether a process is alive by **actual progress in the database**, not just whether the process still exists.
11. **Phase 6 — the GitHub Actions `daily.yml` (cron 3x/day on `main`) writes to the SAME production Supabase database** — during this phase's backfill, the cron fired using old (pre-Phase-6, 38-person) code and inserted tainted `hour_entries`/`bank_transactions` for the current day AFTER `TRUNCATE`, before the problem was noticed. The workflow was manually disabled in the GitHub UI for the duration of the backfill — **it must not be re-enabled until AFTER the Phase 6 commit is pushed to `main`**, otherwise it will fire with the old code again. Every future data reset must first pause this workflow.
12. **`TRUNCATE` deliberately skips reference tables** (`employees`/`employments`, `customers`, `suppliers` — the same pattern as Phase 6) **— a FIXED discovery**: `seed_reference_data()` with `ON CONFLICT DO NOTHING` adds new employees as `roster.EMPLOYEES` grows, but never removed old ones as it shrinks. Result: 21 orphaned records (E18-E38) survived in `employees`/`employments` from Phase 4, even though Phase 6 correctly reduced headcount to 17 in ALL transactional tables (`hour_entries`/`payslips` — verified, always clean). Only detected via a mismatch with the published BI report (headcount 38 instead of 17). Fixed with a targeted `DELETE` + `_prune_orphaned_employees()` in `repository.py` (called at the start of every `seed_reference_data()` — automatically removes orphaned records, safe by construction thanks to the lack of `ON DELETE CASCADE` on the `employee_id` FK, so real transactional data can never be silently deleted). **General takeaway**: any future change to the size of `roster.EMPLOYEES`/`CUSTOMERS`/`SUPPLIERS` carries the same risk unless an analogous pruning function also exists for those tables (today it only exists for `employees`).


## Round 5b (2026-12-27)

**Unit pricing (#6).** A subscription invoice line (S01-S03) is `count` x `unit_price_excluding_vat_currency`: the number of users (S01, S02,
`PER_USER_MONTH`) or devices (S03, `PER_DEVICE_MONTH`, 1.4 per user) times the price per unit. The unit price is fixed for a customer and a year;
the quantity carries the customer's growth (2 % a year) and the monthly usage variation. S04 stays `PER_HOUR`. New columns: `customers.users_count`
(usual number of users as of the newest generated day), `services.unit` and `services.unit_price_enterprise / _mid / _smb` (catalog price per unit,
base year 2019, `base_price_*` divided by a typical quantity). A customer's own unit price differs from the catalog one (size, price multiplier,
inflation, price cohort). `base_price_*` is unchanged.

**Invoicing days (#7).** Subscriptions: the first working day of the month (of the relationship, in the first month), never after the churn date.
S04 hourly work and the consulting customer: the last working day. Two S04 invoices of one customer in one month: the smaller one goes out a
working day earlier. Holidays are skipped. Payment terms are unchanged (14 / 30 / 45 days). Which month a customer is invoiced in, and the random
fate of the invoice (bad debt, lateness, credit note, estate dividend), are still decided by the old invoice day (`generators/invoice_dates.py`).

**Churn (D4).** Six more departures (K02, K04, K05, K07, K25, K46), each replaced the next day by a new fictitious customer of the same segment
on the same price terms (K101-K106), so revenue and margin do not move. `customers.churn_reason` is filled once the departure has happened.

**Deposit interest (#12).** Account 8040 "Renteinntekt bankinnskudd" (`FINANCIAL_INCOME`): on the last working day of the month, on the bank
balance at the start of the month, at the Norges Bank key policy rate minus 0.5 pp (never below zero). Below EBIT, taxed at 22 %. Account 8050
remains the default interest paid by late customers.
