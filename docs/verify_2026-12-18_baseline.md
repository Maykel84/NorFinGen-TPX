# Verification of 2026-12-18

- Newest data: **2026-12-18**; database: **remote**; run: 2026-12-18 23:56 (`tools/verify.py`, read-only).
- Result: layer 1: 48/48 PASS, layer 2: 5/10 PASS, layer 3: 5/11 PASS. **5 error(s)** (layers 1-2), **6 warning(s)** (layer 3).

## Layer 1 - ledger integrity (FAIL = error)

| check | result | rows | what it proves |
|---|---|---|---|
| T1 | PASS | 0 | cała księga bilansuje się do zera (PASS = 0 wierszy) |
| T2 | PASS | 0 | każdy dokument bilansuje się do zera (wymaga voucher_number z fazy 6) |
| T3 | PASS | 0 | saldo należności 1500 >= 0 i równe sumie nieopłaconych faktur brutto |
| T4 | PASS | 0 | przychód w GL (konta 3xxx) = przychód z faktur minus noty kredytowe (w miesiącu daty noty), per miesiąc |
| T5 | PASS | 0 | VAT należny (Ma 2700 z faktur, pomniejszony o korekty z not kredytowych) = 25% przychodu 3xxx (który też jest netto po notach) |
| T6 | PASS | 0 | VAT naliczony (Wn 2710) = VAT z faktur zakupu + VAT z zobowiązań COGS (4291/4292) + VAT z zakupów gotówkowych |
| T7 | PASS | 0 | żadnych postingów płacowych na kontach VAT |
| T8 | PASS | 0 | saldo dostawców 2400 = minus suma nieopłaconych zobowiązań wobec dostawców (brutto): |
| T9 | PASS | 0 | REGRESJA ŚWIADOMEGO ZAŁOŻENIA — w każdym czerwcu od 2020 r. feriepenger są |
| T10 | PASS | 0 | bieżący miesiąc — koszty istnieją dla dni, które minęły |
| T11 | PASS | 0 | typy i puste kolumny (faza 6) |
| T12 | PASS | 0 | rozliczenie MVA, krok 1 — po ostatnim dniu terminu salda 2700 i 2710 ZA TEN OKRES = 0 |
| T13 | PASS | 0 | rozliczenie MVA, krok 2 — po terminie płatności saldo 2740 ZA TEN OKRES = 0 i status PAID |
| T14 | PASS | 0 | VAT naliczony na COGS i zakupach gotówkowych. Każda linia kont 4290/4291/4292 oraz każda linia zakupu |
| T15 | PASS | 0 | linie 4291/4292 niosą dostawcę (supplier_id) w GL; 4290 celowo bez dostawcy (zakup gotówkowy, NULL). PASS = 0 wierszy |
| T16 | PASS | 0 | saldo banku (1910) nigdy poniżej zera, liczone narastająco dzień po dniu |
| T17 | PASS | 0 | pożyczka od właściciela (2290): wypłata 3 500 000, saldo końcowe 0 po ostatniej racie (2025-12), nigdy ponad 3 500 000, |
| T18 | PASS | 0 | spisane należności. Każde zamówienie WRITTEN_OFF, którego data spisania (termin + 120 dni, +5 dni |
| T19 | PASS | 0 | saldo należności 1500 = suma NIEROZLICZONYCH kwot faktur (open_amount z v_invoice_status = brutto - nota |
| T20 | PASS | 0 | status faktury sprzedaży wynika ze stanu faktycznego, nie z założonego zachowania klienta |
| T21 | PASS | 0 | płatności COGS nie "przeskakują" miesięcy. Dokładnie jedna płatność na dostawcę na miesiąc, w każdym |
| T22 | PASS | 0 | faktura WRITTEN_OFF i voucher odpisu to ta sama rzecz, w obie strony i co do grosza. Każda faktura ze |
| T23 | PASS | 0 | COGS nie jest zależny od jednego-dwóch dostawców. Żaden dostawca nie ma więcej niż 50% łącznego COGS (netto), |
| T24 | PASS | 0 | bilans zgadza się co do øre w KAŻDYM miesiącu. Aktywa = zobowiązania + kapitał (kapitał zakładowy + wyniki lat |
| T25 | PASS | 0 | amortyzacja środków trwałych. (a) skumulowana amortyzacja na 1209 = suma kosztu 6015 (co do grosza); |
| T26 | PASS | 0 | podatek dochodowy 22 % co do grosza. Dla każdego ZAKOŃCZONEGO roku: zaksięgowany podatek (8300) = 22 % x max(0, |
| T27 | PASS | 0 | składka OTP = 2 % brutto płac (typy 100 + 260) w każdym miesiącu z listą płac; konto 5420. PASS = 0 wierszy |
| T28 | PASS | 0 | zobowiązanie z tytułu OTP (2950) nigdy nie ma salda debetowego (wpłata nie przekracza naliczenia). PASS = 0 wierszy |
| T29 | PASS | 0 | podatek do zapłaty (2500) nigdy nie ma salda debetowego, a po zapłacie rat (15.02 i 15.04) saldo na 31.05 każdego roku = 0 |
| T30 | PASS | 0 | noty kredytowe. PASS = 0 wierszy |
| T31 | PASS | 0 | wpłaty klientów. PASS = 0 wierszy |
| T32 | PASS | 0 | realistyczne opóźnienia. Wśród faktur rozliczonych (PAID) i ZAKOŃCZONYCH miesięcy: 10-15 % płaci po terminie (po przesunięciu |
| T33 | PASS | 0 | odsetki za opóźnienie. Suma kredytów na 8050 = suma odsetek z wpłat (co do grosza); odsetki tylko przy wpłacie 15+ dni po |
| T34 | PASS | 0 | roszczenia w masie upadłościowej. PASS = 0 wierszy |
| T35 | PASS | 0 | waluty. Microsoft (USD) i Crayon (EUR). PASS = 0 wierszy |
| REG_A | PASS | 0 | przychód bez MVA do 2026-09-30 = 209 036 183 NOK. (Runda 4, krok 3, 2026-11-25: przepięte z 209 030 662 - zmienność użycia |
| REG_C | PASS | 0 | brutto płac (typy 100 Fast lønn + 260 Feriepenger) do 2026-09-30 = 85 780 527 NOK. (Runda 4, krok 3: przepięte z 81 422 455, |
| REG_B | PASS | 0 | przychód do 2026-10-30 = 213 048 512,23 NOK (runda 4, krok 3; przedtem 213 117 314,34, różnica -68 802 NOK = zmienność użycia |
| T36 | PASS | 0 | wymiary dzial / projekt. PASS = 0 wierszy |
| T37 | PASS | 0 | plac na dzialy. Dla kazdego miesiaca i dzialu konto 5000 = suma skladnika "Fast lonn" (typ 100) z list plac pracownikow tego |
| T38 | PASS | 0 | projekt na przychodzie. Linia 3000 (faktura i nota kredytowa) ma projekt DOKLADNIE wtedy, gdy klient faktury ma projekt, ktory |
| T39 | PASS | 0 | budzet. PASS = 0 wierszy |
| Q1 | PASS | 0 | no voucher without lines |
| Q2 | PASS | 0 | no unbalanced voucher (count and sum of the imbalance both 0) |
| Q3 | PASS | 0 | no sales invoice (order) without lines |
| Q4 | PASS | 0 | PL_miesiecznie (v_pl_monthly) = the general ledger in every month: labour 5xxx, operating 6xxx-7xxx, COGS 4xxx |
| Q5 | PASS | 0 | account 3000 in total = sales invoices without VAT minus credit notes (to the cent) |
| Q6 | PASS | 0 | no posting without a voucher |

## Layer 2 - consistency between tables (FAIL = error)

| check | result | rows | what it proves |
|---|---|---|---|
| L2-01 | FAIL | 5 | every employee has hours in every month of the employment (rows = employees with months without any hours) |
| L2-02 | FAIL | 5 | every employee has a payslip in every month of the employment that has a payroll run |
| L2-03 | FAIL | 2 | no hours before the employment start or after its end |
| L2-04 | PASS | 0 | no payslip before the employment start or after its end |
| L2-05 | PASS | 0 | no sales invoice dated after the customer's churn_date |
| L2-06 | PASS | 0 | no hours on a churned customer's project after the churn_date |
| L2-07 | FAIL | 3 | the project of a churned customer is CLOSED with end_date <= churn_date |
| L2-08 | PASS | 0 | no hours on a project after the project's end_date |
| L2-09 | PASS | 0 | payslips reconcile with the ledger per year: wage type 100 = account 5000, wage type 260 (feriepenger paid in June) = debits on 2940 (+-2 NOK rounding) |
| L2-10 | FAIL | 96 | v_headcount_monthly = the number of employments overlapping the month |

## Layer 3 - realism (WARN = look at it, not an error)

| check | result | rows | what it proves |
|---|---|---|---|
| L3-01 | WARN | 7 | consultant utilisation (BILLABLE + CONTRACT) / (BILLABLE + CONTRACT + INTERNAL), Leveranse + Teknologi, 65-85 % per full year and the last 12 months |
| L3-02 | WARN | 3 | EBIT margin (operating_result / revenue) in the band 4-10 % per full year from 2020 (round 4 D1, NACE 62.200 benchmark 4.2 %) |
| L3-03 | WARN | 8 | hours per FTE over the last 12 months (or the employment window, if shorter and >= 90 days) between 1 300 and 1 650 |
| L3-04 | PASS | 0 | employer's contribution (AGA, 5400) = 14.1 % +-0.3 pp of 5000 + 5099 per full year |
| L3-05 | PASS | 0 | feriepenger provision (5099) / fixed pay (5000) between 12.0 and 13.5 % per full year (code: FERIEPENGER_RATE = 12 %; the 11.9 % in the round 5 brief matches neither 5099/5000 ~ 13.0 % nor 5099/(5000+5099) ~ 11.5 %) |
| L3-06 | PASS | 0 | OTP (5420) = 2.00 % +-0.05 pp of the gross pay (wage types 100 + 260) per full year (code: OTP_RATE = 0.02; the round 5 brief says 2.25 %) |
| L3-07 | WARN | 1 | annual churn per segment (pooled over the full years 2021+) within half to double of the target: SMB 10 %, Mid-market 5 %, Enterprise 2.5 % |
| L3-08 | PASS | 0 | revenue per FTE between 1.5 and 2.5 M NOK per full year from 2021 (FTE = average number of employments per month) |
| L3-09 | WARN | 7 | account 4292 (RMM/EDR tools resale) below 15 % of revenue per full year (PROVISIONAL threshold until decision D2 of round 5) |
| L3-10 | PASS | 0 | no duplicated name of the form 'X / X' in any text column (customers, suppliers, projects, vouchers, postings, orders, hours, supplier invoices) |
| L3-11 | WARN | 3 | write-offs (orders WRITTEN_OFF, net) at most 1 % of the net sales of the invoice year |

## Not passing

- **L2-01** (FAIL, 5 row(s)): `[('L2-01', 'E02', 1, '2019-01'), ('L2-01', 'E03', 1, '2019-01'), ('L2-01', 'E04', 2, '2019-01'), ('L2-01', 'E05', 96, '2019-01'), ('L2-01', 'E06', 3, '2019-01')]`
- **L2-02** (FAIL, 5 row(s)): `[('L2-02', 'E02', 1, '2019-01'), ('L2-02', 'E03', 1, '2019-01'), ('L2-02', 'E04', 2, '2019-01'), ('L2-02', 'E05', 2, '2019-01'), ('L2-02', 'E06', 3, '2019-01')]`
- **L2-03** (FAIL, 2 row(s)): `[('L2-03', 'E01', 1, datetime.date(2019, 1, 1), datetime.date(2019, 1, 1)), ('L2-03', 'E17', 30, datetime.date(2022, 10, 3), datetime.date(2022, 10, 14))]`
- **L2-07** (FAIL, 3 row(s)): `[('L2-07', 'PRJ003', datetime.date(2023, 4, 1), 'ACTIVE', None), ('L2-07', 'PRJ009', datetime.date(2024, 11, 30), 'ACTIVE', None), ('L2-07', 'PRJ015', datetime.date(2025, 10, 31), 'ACTIVE', None)]`
- **L2-10** (FAIL, 96 row(s)): `[('L2-10', '2019-01', 6, 1), ('L2-10', '2019-02', 6, 3), ('L2-10', '2019-03', 6, 4), ('L2-10', '2019-04', 6, 5), ('L2-10', '2019-05', 6, 5)]`
- **L3-01** (WARN, 7 row(s)): `[('L3-01', '2020', Decimal('29.9')), ('L3-01', '2021', Decimal('32.9')), ('L3-01', '2022', Decimal('29.3')), ('L3-01', '2023', Decimal('35.6')), ('L3-01', '2024', Decimal('38.8'))]`
- **L3-02** (WARN, 3 row(s)): `[('L3-02', '2020', Decimal('10.6')), ('L3-02', '2023', Decimal('1.1')), ('L3-02', '2024', Decimal('0.7'))]`
- **L3-03** (WARN, 8 row(s)): `[('L3-03', 'E01', Decimal('227')), ('L3-03', 'E05', Decimal('0')), ('L3-03', 'E11', Decimal('216')), ('L3-03', 'E14', Decimal('1072')), ('L3-03', 'E15', Decimal('342'))]`
- **L3-07** (WARN, 1 row(s)): `[('L3-07', 'Mid-market', Decimal('0'), Decimal('36'), Decimal('0.0'), Decimal('5'))]`
- **L3-09** (WARN, 7 row(s)): `[('L3-09', 2019, Decimal('22.7'), Decimal('1616500')), ('L3-09', 2020, Decimal('21.4'), Decimal('3739325')), ('L3-09', 2021, Decimal('21.8'), Decimal('4318630')), ('L3-09', 2022, Decimal('22.4'), Decimal('5225830')), ('L3-09', 2023, Decimal('24.3'), Decimal('7197674'))]`
- **L3-11** (WARN, 3 row(s)): `[('L3-11', 2020, Decimal('2.85')), ('L3-11', 2021, Decimal('2.55')), ('L3-11', 2022, Decimal('1.24'))]`

## Data-quality fields

| field | value |
|---|---|
| vouchers | 7813 |
| postings | 32115 |
| orders (sales invoices) | 1991 |
| order_lines | 4055 |
| supplier_invoices | 768 |
| bank_transactions | 3429 |
| unbalanced vouchers (count) | 0 |
| unbalanced vouchers (sum of imbalance) | 0 |
| vouchers without lines | 0 |
| invoices without lines | 0 |
| newest voucher date | 2026-12-18 |
| generation watermark | 2026-12-18 |
