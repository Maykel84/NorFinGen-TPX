# Dashboard prompt, round 4 step 4a (generator changes of 2026-11-29: credit notes, instalments, lateness, default interest, bankruptcy claims)

Paste everything below the line into a Claude Code session opened in the **dashboard repo** (not in the generator repo).

---

## Task

The NorFinGen generator and its production database were changed on 2026-11-29 (already deployed, all history regenerated). Adapt the
Streamlit dashboard to it. Work in the order A → B → C → D and stop after each step so I can review. Do not run git commands, only
propose them (commit messages fully in English, no `Co-Authored-By` trailer). Never print the database URL or any token. Read-only access
to the data is enough; do not modify the generator or the database. Keep the existing style, the EN/PL/NO switch and dark mode working:
every new text must exist in all three languages.

## What changed in the data (facts, deployed and verified)

1. **Invoices can now be credited, paid in instalments, paid late with interest.** `v_invoice_status` (one row per invoice) was extended; the
   old columns keep their names and types, new ones are appended: `gross_amount`, `credited_amount`, `paid_amount` (principal, without
   interest), `interest_amount`, `written_off_amount`, `open_amount`, `is_partially_paid`, `first_payment_date`.
   - **`open_amount` = gross - credited - paid - written off = the invoice's share of the receivable (account 1500), to the cent.** The sum of
     `open_amount` over all invoices equals the ledger balance of 1500 (5 913 427.03 NOK on 2026-11-27).
   - New status **`CREDITED`**: a full credit note cancelled the invoice, nothing was paid, `open_amount` is 0. The statuses are now
     `PAID | OPEN | OVERDUE | WRITTEN_OFF | CREDITED`.
   - `PAID` now means "nothing is open any more": `paid_date` is the day of the LAST instalment. `paid_late` (settled more than 7 days after the due
     date) is unchanged in meaning. An invoice with a payment and a balance is OPEN/OVERDUE with `is_partially_paid = true` (only a few days at a
     time: the second instalment comes 7-21 days later).
   - **For OPEN/OVERDUE the amount outstanding is `open_amount`, NOT the gross invoice amount.**
2. **Credit notes**: new table/sheet `credit_notes` / `Noty_kredytowe` (credit_note_id, order_id, customer, invoice_date, credit_date, net/vat/gross,
   `is_full`, `reason`, `voucher_number`), voucher type `CREDIT_NOTE`. 32 notes (1.7 % of invoices), 11 full, net 2 202 034 NOK, gross 2 752 542 NOK.
   They are dated 5 days after the invoice up to the day before the due date, before the customer pays. Reasons: Prisjustering, Feilfakturering,
   Kreditt for nedetid (SLA), Redusert omfang, Dobbeltfakturering.
3. **Revenue is NET of credit notes in the ledger and in `v_pl_monthly` / `PL_miesiecznie`** (booked in the month of the credit date). A new column
   `credit_notes` (net amount credited in the month) is appended after `net_result`. So `revenue` no longer equals `SUM(order_lines)`: the difference is
   exactly `credit_notes`. EBIT margin by full year: -37.8 / 10.6 / 9.6 / 6.4 / 1.1 / 0.7 / 4.9 / 6.7 % for 2019-2026 (it was -35.2 / 10.9 / 9.7 / 5.7 /
   1.1 / 0.7 / 4.9 / 6.7 %); yearly revenue 7.13 / 17.49 / 19.80 / 23.30 / 29.66 / 34.40 / 39.80 / 39.29 mln (2026 up to October).
4. **Customers pay late much more often**: 213 of 1875 paid invoices (11.4 %) were paid after the due date (moved to a working day), 8.6 days late on
   average; 145 are `paid_late` (more than 7 days). A few customers are chronic late payers. 72 invoices were paid in two instalments.
5. **Default interest**: a payment 15+ days after the due date carries interest (account 8050 "Annen renteinntekt", a financial income, below EBIT).
   75 payments, 163 tys. NOK in all (per year: 2019 7.0 k, 2020 4.7 k, 2021 17.2 k, 2022 7.9 k, 2023 37.8 k, 2024 18.3 k, 2025 42.9 k, 2026 26.9 k).
   `financial_result` in `v_pl_monthly` includes it (it turns positive in 2025: owner-loan interest is a cost, default interest an income).
6. **New sheet `Platnosci_klientow`** (and the table behind it, `bank_transactions` with `transaction_type = 'INCOMING'`): one row per customer receipt:
   `payment_id, date, order_id, customer_id, amount, interest_amount, principal_amount, voucher_number`. `amount` = principal + interest. An invoice can have
   two rows. `bank_transactions` has the new column `interest_amount`.
7. **Bankruptcy claims**: two of the 9 write-offs (orders 103 and 288) lodged a claim in the bankruptcy estate. The write-off covered only the lost part; the
   estate later paid a dividend (25 334.47 NOK on 2021-08-16, 9 239.63 on 2023-05-25), which is an INCOMING row on a WRITTEN_OFF invoice. So a WRITTEN_OFF
   invoice can have `paid_amount > 0`, and `paid_date` stays NULL for it. Written-off invoices: 8 booked, plus order 1761 `write_off_pending`, planned 2026-12-23.
8. **Voucher numbers changed again** (`voucher_number` = `vouchers.id`; 7 699 vouchers now, 32 of them credit notes). Anything that stores or links voucher
   numbers must be re-checked. Counts on 2026-11-27: PAID 1875, OPEN 51, OVERDUE 10, WRITTEN_OFF 8, CREDITED 11 (sum 1955 invoices).

## Step A: receivables and invoice status (most important)

1. List every query and page that reads an invoice status, an outstanding amount, or `gross` of an unpaid invoice (Receivables donut, ageing, top
   lists, write-offs per month, Today "Invoice & payment status", Clients profile). Show me the list first.
2. **Outstanding = `SUM(open_amount)` for OPEN + OVERDUE**, never the gross amount. Add `CREDITED` to every status legend/filter/colour map (it is not
   an error and not outstanding; label it "Credited" / "Kreditert" / "Skreditowana" or similar). Statuses no longer come in four.
3. Show a "partially paid" marker where it helps (`is_partially_paid`: some of the amount was paid, the balance is still open, and `first_payment_date`).
4. Written-off invoices: the written-off amount per invoice is `written_off_amount` (it is less than gross when a claim in the estate exists); dividends
   received are `paid_amount` on a WRITTEN_OFF row. Keep the planned write-off of order 1761 on 2026-12-23 shown as before.
5. Verify (data up to 2026-11-27): total outstanding = 5 913 427.03 NOK = the balance of account 1500 (OPEN 5 289 198.54 + OVERDUE 624 228.49); the status
   counts of item 8; written-off net of the ledger (7830) still reconciles with the WRITTEN_OFF invoices.

## Step B: P&L and revenue (Overview, Time Analysis)

1. Revenue now comes net of credit notes: nothing to change in the query, but wherever the dashboard computes revenue from `order_lines` / `Faktury_sprzedazy`
   it will be higher than `v_pl_monthly.revenue` by `credit_notes`. List such places, and either switch to `v_pl_monthly` or subtract credit notes. Tell me which.
2. Add `credit_notes` as an optional series / a KPI "credited this period" next to revenue. Margin KPIs must use the net revenue.
3. `financial_result` is now positive in 2025-26: check labels like "financial cost" or colours that assumed it is always negative.
4. Verify: yearly revenue and EBIT margin as in item 3 above (within 0.1 point).

## Step C: new page / section "Credit notes"

- KPI cards: number of credit notes, share of invoices (1.7 %), net credited (2.2 mln), share of full notes (11 of 32).
- Chart: credited net per month or quarter (from `Noty_kredytowe`), and per year as a share of revenue (about 1 %); table of notes with customer, invoice
  date, credit date, amount, full/partial, reason; breakdown by reason; top customers by credited amount.
- Say in a footnote (translated) that a credit note is issued before the customer pays, so the customer pays the reduced amount, and that revenue is net of it.

## Step D: payment behaviour (new section on Receivables or Clients) and cash

1. From `Platnosci_klientow` joined with `v_invoice_status`: distribution of days between the due date and payment (on time / 1-7 / 8-14 / 15+ days), share of
   late payments per year, average delay of the late ones (8.6 days), the customers that pay late most often (a few chronic late payers), instalments
   (72 invoices, with first and second payment).
2. Default interest income per year (numbers above), with a note that it is a financial income below EBIT.
3. Operations → Cash flow was rebuilt from account 1910 in the previous round: it already includes these payments (interest is part of the receipt). Check
   once that nothing in it still uses `amount` of an INCOMING row as "invoice amount" (it now includes interest), and that the bank balance (Liquidity) did
   not change: minimum 832 794 NOK.
4. Search for anything that uses `voucher_number` as a stable identifier (deep links, URL parameters, cached lookups) and clear or fix it, or tell me where it persists.

## Definition of done

For each step: a short description of the change, a screenshot of every changed page (EN and one other language), and the proposed English commit message.
Reference values (data up to 2026-11-27; the daily job adds new days, so counts can be slightly higher when you check, the yearly figures for 2019-2025 do not
change): outstanding 5 913 427.03 NOK = 1500; statuses PAID 1875 / OPEN 51 / OVERDUE 10 / WRITTEN_OFF 8 / CREDITED 11; 32 credit notes (2 202 034 NOK net);
72 invoices paid in instalments; 75 payments with interest (163 tys. NOK); late share 11.4 %, 8.6 days; EBIT margin by year as in item 3; bank balance minimum
832 794 NOK; voucher numbers contiguous from 1 (7 699 at the reference date).
