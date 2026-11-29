# Dashboard prompt, round 4 step 5 (generator changes of 2026-11-29: USD / EUR documents of two suppliers, exchange differences)

Paste everything below the line into a Claude Code session opened in the **dashboard repo** (not in the generator repo).

---

## Task

The NorFinGen generator and its production database were changed again on 2026-11-29 (already deployed, all history regenerated). Adapt the
Streamlit dashboard to it. Work in the order A → B → C and stop after each step so I can review. Do not run git commands, only propose
them (commit messages fully in English, no `Co-Authored-By` trailer). Never print the database URL or any token. Read-only access to the data
is enough; do not modify the generator or the database. Keep the existing style, the EN/PL/NO switch and dark mode working: every new text
must exist in all three languages.

## What changed in the data (facts, deployed and verified)

1. **Two suppliers now invoice in a foreign currency**: Microsoft Norge AS (supplier L01) in **USD** and Crayon Group AS (L10) in **EUR**. All other
   suppliers and every customer stay in NOK. **All NOK amounts, prices, margins and totals are unchanged** (EBIT margin by year is the same as
   before: -37.8 / 10.6 / 9.6 / 6.4 / 1.1 / 0.7 / 4.9 / 6.7 % for 2019-2026). Nothing was converted to USD or EUR in the P&L: the foreign amount
   is only a description of the document.
2. **New columns on the supplier documents** (appended, old columns keep name and type; `NULL` currency means NOK):
   - `Faktury_zakupu` / `supplier_invoices`: `currency`, `foreign_amount` (gross, in the currency), `exchange_rate` (NOK per 1 unit). 285 invoices are in
     USD (Microsoft), 475 in NOK.
   - `Zobowiazania_COGS` / `cogs_payables`: the same three columns plus `paid_amount_nok` (the NOK that really left the bank, NULL while unpaid).
     92 payables in USD (1.37 mln USD), 92 in EUR (0.56 mln EUR), 368 in NOK.
   - `exchange_rate` is the **Norges Bank rate of the last business day strictly before the booking day** ("the previous day's rate").
     `amount_currency` (the NOK gross booked) is still `foreign_amount × exchange_rate` to the cent of rounding.
3. **Payment is made in the foreign amount**, so the NOK that leaves the bank = `foreign_amount` × the rate of the day before the PAYMENT day. For such a
   document `bank_transactions.amount` (OUTGOING) is that NOK amount and can differ from the booked gross (`amount_currency`). The difference is the
   **realised exchange difference**, booked in the same bank voucher: account **8160 "Valutatap (disagio)"** (loss, debit) or **8060 "Valutagevinst
   (agio)"** (gain, credit), both FINANCIAL, below EBIT. Realised per year (NOK, rounded):

   | year | loss 8160 | gain 8060 |
   |---|---|---|
   | 2019 | 7 812 | 8 894 |
   | 2020 | 39 573 | 39 376 |
   | 2021 | 25 858 | 23 739 |
   | 2022 | 38 547 | 26 897 |
   | 2023 | 47 552 | 39 518 |
   | 2024 | 53 796 | 23 901 |
   | 2025 | 18 587 | 44 078 |
   | 2026 | 38 421 | 81 486 |

   These include the year-end revaluation below. `financial_result` in `v_pl_monthly` includes 8060/8160 (it is the sum of all FINANCIAL accounts).
4. **Year-end revaluation**: on 31 December every foreign liability still open is revalued to the closing rate. This is a voucher of type `ADJUSTMENT`
   with description `Valutaomregning <date>` (2400 per supplier against one 8160/8060 line), **reversed on the first working day of January** by
   `Reversering valutaomregning <date>` (the same lines with the opposite sign). 14 such vouchers exist (2019-2025; the first 2026 one comes on
   2026-12-31). A December month therefore shows an exchange effect that reverses in January: this is intended, not an error.
5. **New reference table `ref_currencies`** (`currency`, `rate_date`, `nok_per_unit`, `source`): the real Norges Bank daily spot rates for USD and EUR,
   business days only, from 2018-12-20, extended automatically by the daily job. Readable by the `analyst` role.
6. **Voucher numbers shifted again** (`voucher_number` = `vouchers.id`): 7 713 vouchers now (it was 7 699), the 14 new ones are inserted into the history.
   Anything that stores or links voucher numbers must be re-checked (as after the previous round).
7. **Not modelled**: foreign VAT / reverse charge. Input VAT on these invoices is still 25 % of the NOK net, as before.

## Step A: supplier ledger and purchases

1. List every query and page that reads `supplier_invoices`, `cogs_payables`, `Faktury_zakupu`, `Zobowiazania_COGS`, supplier lists, the Suppliers page
   and anything that shows a supplier amount. Show me the list first.
2. Keep every NOK figure as it is. Where a document of Microsoft or Crayon is shown (tables, drill-downs), add the currency, the foreign amount and the
   exchange rate (columns hidden for NOK documents, or shown as "-"). Translate the labels (EN/PL/NO).
3. Do not sum `foreign_amount` across currencies. Group by currency or leave it out of totals.
4. Check that the supplier balance (account 2400) still reconciles with the unpaid documents: **the 2400 balance equals the unpaid purchase invoices plus
   the unpaid COGS payables at their BOOKED NOK amount** (that holds except around 31 December, when the revaluation voucher temporarily moves 2400 by the
   exchange effect until the January reversal; if the dashboard reconciles at a 31 December date, say so in a note).
5. Check cash: payments to Microsoft/Crayon now differ slightly from the booked gross. If any chart treats an OUTGOING `amount` as equal to the document
   amount, it is no longer exactly true for these two suppliers. Bank balance minimum is now **829 588.52 NOK** (it was 832 794.09).

## Step B: financial result and exchange differences

1. `financial_result` now contains exchange gains and losses (8060/8160) besides interest (owner loan, default interest from step 4a). List where it is
   labelled "financial cost/expense" or coloured as always negative (it was already positive in 2025-26 after step 4a), and fix the labels.
2. Add a small section (Overview or Time Analysis, your choice; tell me where you put it): a bar chart of realised exchange gain and loss per year from
   `Postingi_GL` (accounts 8060 and 8160, sign: loss debit positive, gain credit negative), the net per year, and a footnote (translated): "Realised and
   year-end revaluation differences on USD (Microsoft) and EUR (Crayon) invoices, below EBIT; the revaluation of 31 December is reversed in January."
3. Make sure the year-end vouchers `Valutaomregning ...` / `Reversering valutaomregning ...` do not appear as an anomaly in any data-quality or
   "unusual vouchers" page, and that a voucher-type breakdown (ADJUSTMENT) still looks right.
4. Verify: EBIT margin by year as above (within 0.1 point; EBIT is unchanged); the yearly exchange table above (within 1 NOK).

## Step C: currency page / section "Foreign currency"

- KPI cards: number of USD / EUR documents (285 + 92 USD, 92 EUR), total foreign amount per currency (never added together), net realised difference
  (all years), and the latest rate from `ref_currencies` per currency.
- Chart: USD/NOK and EUR/NOK Norges Bank rate over time from `ref_currencies`, with the Microsoft/Crayon purchases per month on a secondary axis (or as
  markers), optional.
- Table of documents with currency, foreign amount, rate, rate date logic ("rate of the previous business day"), NOK booked, NOK paid, and the difference.
- Say in a footnote (translated) that prices stay in NOK, that the foreign amount is the booked NOK divided by the previous day's rate, that payment is
  made in the foreign amount at the previous day's rate, and that foreign VAT is not modelled.

## Definition of done

For each step: a short description of the change, a screenshot of every changed page (EN and one other language), and the proposed English commit message.
Reference values (data up to 2026-11-27; the daily job adds new days, so counts can be slightly higher when you check, the yearly figures for 2019-2025 do
not change): 7 713 vouchers contiguous from 1; 14 revaluation/reversal vouchers; cogs_payables USD 92 / EUR 92 / NOK 368; supplier_invoices USD 285 / NOK 475;
exchange loss/gain per year as in the table; EBIT margin by year unchanged; bank balance minimum 829 588.52 NOK; statuses of sales invoices unchanged from
step 4a (PAID 1875 / OPEN 51 / OVERDUE 10 / WRITTEN_OFF 8 / CREDITED 11).
