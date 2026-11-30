# Dashboard prompt, round 4 step 4b (the profile `dirty`: a data-quality lab on top of an export with injected defects)

Paste everything below the line into a Claude Code session opened in the **dashboard repo** (not in the generator repo).

---

## Task

The NorFinGen generator has a second profile, `dirty`: the same data as production plus **350 injected defects**, with a ground-truth table that
lists every one of them. It lives only in a local database and in an Excel export (`norfingen_export_dirty.xlsx`), **never in production or the API**, so
the dashboard cannot read it from the database. Build a "Data quality" page that works on an **uploaded file**: it finds defects with rules, compares
what it found with the ground truth and shows how the defects distort the numbers. Work in the order A → B → C → D and stop after each step so I can
review. Do not run git commands, only propose them (commit messages fully in English, no `Co-Authored-By` trailer). Never print the database URL or any
token. Do not touch the production queries of the existing pages, and do not commit the dirty export (it stays a local file that I upload). Keep the existing
style, the EN/PL/NO switch and dark mode working: every new text must exist in all three languages.

## What the file contains (facts, verified on the reference run: seed 4242, data up to 2026-11-27)

1. `norfingen_export_dirty.xlsx` has the **same sheets as the clean export** (`PL_miesiecznie`, `Bilans_miesiecznie`, `Faktury_sprzedazy`, `Noty_kredytowe`,
   `Platnosci_klientow`, `Faktury_zakupu`, `Zobowiazania_COGS`, `Rozliczenia_MVA`, `Payroll_miesiecznie`, `Payroll_per_pracownik`, `Postingi_GL`,
   `Budzet_vs_wykonanie`) **plus the sheet `dq_ground_truth`** (350 rows). A clean export has no such sheet: the page must still run the detectors on it (they
   should find nothing) and say that there is no ground truth to compare with.
2. `dq_ground_truth` columns: `defect_id` (DQ0001...), `family` (master_data / purchase_documents / general_ledger / sales_and_hours), `defect_type`,
   `table_name`, `record_id`, `field`, `original_value`, `dirty_value`, `description`, `detection` (a rule that finds it), `severity` (low / medium / high),
   `invariant` (the checks of the clean ledger suite that it breaks; empty = none does).
3. **Counts**: master data 26, purchase documents 48, general ledger 104, sales invoices and hours 172 (350 in all). By type:

   | defect_type (injected) | where it can be seen in the export | rule | expected hits |
   |---|---|---|---|
   | unbalanced voucher (`unbalanced_ore_rounding` 20, `unbalanced_voucher` 8, `sign_flipped` 6) | `Postingi_GL` | per `voucher_number`: `abs(sum(amount)) > 0.004`; classify by size: <= 0.05, up to 250, above 250 (a sign flip: twice the VAT) | 34 vouchers (20 / 8 / 6) |
   | `weekend_posting` | `Postingi_GL` | `voucher_type = OPERATING_COST` dated Saturday or Sunday (those vouchers are booked on working days) | 15 vouchers |
   | `missing_vat_code` | `Postingi_GL` | expense line (accounts 4000-7999) with an empty `vat_amount` in a voucher that has a 2710 line | 20 lines |
   | `miscoded_account` | `Postingi_GL` | line of an `OPERATING_COST` / `INCOMING_INVOICE` voucher whose `department_id` differs from the department rule of its account (table below) | 30 lines |
   | `duplicate_supplier_invoice_*` (open 4, paid twice 4, storno 4) | `Faktury_zakupu`, `Postingi_GL` | same `supplier_id` + `invoice_date` + `amount_currency` under more than one `invoice_number`; classify with the vouchers: a `Storno <number> - ...` voucher = reversed, two `Utbetaling` vouchers = paid twice | 12 groups |
   | `due_date_before_invoice_date` (purchase) | `Faktury_zakupu` | `payment_due_date < invoice_date` | 10 |
   | `net_plus_vat_not_gross` | `Faktury_zakupu` | `abs(net + vat - gross) > 0.01` | 8 |
   | `due_before_invoice_date` (sales) | `Faktury_sprzedazy` | `payment_due_date < invoice_date` (one row per invoice line: count distinct `order_id`) | 25 invoices |
   | `missing_payment_terms` | `Faktury_sprzedazy` | `payment_due_date` empty | 15 invoices |
   | `duplicate_sales_invoice` | `Faktury_sprzedazy` | same `customer_id` and the same set of line amounts on two invoices one day apart, the later one never paid or credited | about 12 pairs (the file has 1967 distinct invoices, 12 more than the 1955 real ones) |
   | `name_typo`, `name_case_or_spacing` (customers) | `Faktury_sprzedazy` + `Postingi_GL` | the sales voucher text `Faktura <customer_number> <date> - <name>` holds the original name: flag a customer whose `customer_name` differs from it (typo, case, double or trailing space) | 7 customers (4 + 3) |
   | `invalid_postal_code` (customers) | `Faktury_sprzedazy` | `postal_code` not matching `^[0-9]{4}$` | 3 customers |
   | `duplicate_customer_number` | `Faktury_sprzedazy` | one `customer_number` on two `customer_id` | 2 numbers |
   | `receivable_on_wrong_customer` | `Postingi_GL` + `Faktury_sprzedazy` | the 1500 line of an `OUTGOING_INVOICE` voucher carries a `customer_id` other than the customer in the voucher text | 10 lines (**trap**: the naive match by `customer_number` gives 57, because the 2 customers with a duplicated number then look wrong on all their invoices; resolve it or show the false positives) |
   | `city_does_not_match_postal_code` (customers 3) | `Faktury_sprzedazy` | needs a postal register (Bring); without one it cannot be decided | optional |
   | **Not visible in the export at all** | - | `duplicate_customer_card` 3 (a card with no orders), supplier organisation number missing / invalid 4 and supplier city 1 (not exported), `payment_differs_from_invoice` 10 and `payment_without_invoice` 8 (bank table not exported), `voucher_without_lines` 5 (no vouchers sheet), all `hours_*` 110 (hours not exported), supplier name / postal code 3 (those suppliers have no purchase invoices) | about 150 of the 350 |

   So about **200 of the 350 defects are findable from the export alone**; the page must say plainly that the rest need the database, and list them from the
   ground truth under "Not detectable from this export".
4. **Department rule** (needed for `miscoded_account`; departments: 1 Salg, 2 Leveranse, 3 Teknologi, 4 Okonomi): 3000/3100 → 1; 4290, 4292 → 2; 4291, 6410,
   6540 → 3; 7000, 7320, 7420 → 1; 5900, 6015, 6300, 6600, 6700, 6800, 6900, 7350, 7500, 7790, 7830 → 4. (Payroll lines 5000/5099/5400/5420 follow the
   employee, so they are not part of the rule.) The injected mis-postings always move a line to an account of ANOTHER department, so the rule sees all 30.
5. **The dirty data breaks the clean ledger checks on purpose** (31 of 47 pass on the reference run: T1, T2, T6, T8, T12, T14, T19, T24, T26, T31, T32,
   T38, REG_A, REG_B, Q1 = 5 vouchers without lines, Q2 = 34 unbalanced vouchers). Nothing here is a bug of the generator or of the dashboard.

## Step A: page "Data quality" and the upload

1. List where the current navigation, data loading and caching are done, and tell me where the new page fits (a new tab or a section under Operations).
   Show me the plan first.
2. Upload widget for the dirty export (and later an optional second one for a clean export, step D). Read it once per file (cached by file hash), never write it
   anywhere. Validate that the expected sheets and columns exist and say clearly what is missing instead of failing.
3. Overview of the ground truth when present: KPI cards (defects, per family, per severity), a table of defect types with counts, an explorer (filter by
   family / type / severity / table) showing `original_value`, `dirty_value`, `description` and `detection`.
4. Verify: 350 defects, families 26 / 48 / 104 / 172, the types and counts above.

## Step B: detector library

1. Implement the rules of the table above as small, separately testable functions (input: the sheets, output: the flagged records with the keys needed to
   compare them with the ground truth). Show them on the page: one expander per rule with its description, the number of hits and the hit table.
2. Do not use `invoice_number` suffixes, descriptions of the ground truth or any other leak to find defects; use only the rules.
3. Verify against the expected hits column; for `duplicate_sales_invoice` tell me the number you get and why.

## Step C: scoring against the ground truth

1. For each defect type: injected, findable from the export, found, **precision and recall**, with the lists of missed and of false-positive records. An
   overall precision and recall for the findable defects, and a bar chart per family. Map a hit to a ground-truth row by `table_name` + `record_id` (or, where the
   export has no such id, by the keys in the record: `voucher_number`, `invoice_number`, `order_id`, `customer_id`).
2. A section "Not detectable from this export" listing those defect types and counts, with a one-line reason each, and the clean-suite check each would
   have broken (`invariant`).
3. Verify: the 34 unbalanced vouchers and the 15 weekend vouchers must be found at 100 % recall and 100 % precision; report the others.

## Step D: effect on the numbers

1. Optional second upload: the clean export. Then show a **KPI drift** table, dirty against clean: revenue, operating result (EBIT), receivables, payables (2400),
   number of invoices and vouchers, bank balance, per year, with the absolute and percentage difference, and a list of the months that differ most. If no clean
   file is uploaded, show the dirty KPIs alone and say what the comparison needs.
2. Show how each family bends the numbers (duplicate sales invoices add revenue and receivables, duplicate purchase invoices add payables, unbalanced vouchers
   break the balance sheet in the months of the voucher, and so on) with a short translated explanation next to each.

## Definition of done

For each step: a short description of the change, a screenshot of every changed page (EN and one other language), the unit tests of the detectors, and the
proposed English commit message. Reference values (the export of the reference run, seed 4242, data up to 2026-11-27): 350 defects (26 / 48 / 104 / 172); about
200 findable from the export; unbalanced vouchers 34 (20 + 8 + 6); weekend vouchers 15; missing VAT 20; mis-posted lines 30; duplicate purchase invoices 12; purchase due
before invoice 10; net + VAT <> gross 8; sales due before invoice 25; missing terms 15; customers with a changed name 7; invalid postal code 3 customers; shared customer
number 2; 1967 distinct sales invoices; 31 of 47 clean-suite checks pass.
