-- =====================================================================
-- NorFinGen: testy akceptacyjne księgowania (PostgreSQL / DuckDB)
-- Tabele = eksporty: gl (Postingi_GL), sales (Faktury_sprzedazy),
--   purch (Faktury_zakupu), cogs (Zobowiazania_COGS, faza 4), vat (Rozliczenia_MVA, faza 5), pay (Payroll_per_pracownik)
-- Każdy test zwraca 0 wierszy = PASS (chyba że opis mówi inaczej).
-- Założenie: kwoty Wn dodatnie, Ma ujemne (jak w obecnym eksporcie).
-- =====================================================================

-- T1: cała księga bilansuje się do zera (PASS = 0 wierszy)
SELECT 'T1' AS test, ROUND(SUM(amount), 2) AS diff
FROM gl
HAVING ABS(SUM(amount)) > 0.01;

-- T2: każdy dokument bilansuje się do zera (wymaga voucher_number z fazy 6)
SELECT 'T2' AS test, voucher_number, ROUND(SUM(amount), 2) AS diff
FROM gl
GROUP BY voucher_number
HAVING ABS(SUM(amount)) > 0.01;

-- T3: saldo należności 1500 >= 0 i równe sumie nieopłaconych faktur brutto
--     (porównaj ręcznie z listą faktur z flagą zaległości)
SELECT 'T3' AS test, ROUND(SUM(amount), 2) AS saldo_1500
FROM gl
WHERE account_number = 1500
HAVING SUM(amount) < -0.01;

-- T4: przychód w GL (konta 3xxx) = przychód z faktur minus noty kredytowe (w miesiącu daty noty), per miesiąc
WITH g AS (
    SELECT EXTRACT(YEAR FROM date) * 100 + EXTRACT(MONTH FROM date) AS ym, -SUM(amount) AS rev_gl
    FROM gl WHERE account_number BETWEEN 3000 AND 3999 GROUP BY 1
), s AS (
    SELECT EXTRACT(YEAR FROM invoice_date) * 100 + EXTRACT(MONTH FROM invoice_date) AS ym,
           SUM(amount_excluding_vat_currency) AS rev_inv
    FROM sales GROUP BY 1
), c AS (
    SELECT EXTRACT(YEAR FROM credit_date) * 100 + EXTRACT(MONTH FROM credit_date) AS ym, SUM(net_amount) AS credited
    FROM credits GROUP BY 1
)
SELECT 'T4' AS test, COALESCE(g.ym, s.ym, c.ym) AS ym, g.rev_gl, COALESCE(s.rev_inv, 0) - COALESCE(c.credited, 0) AS rev_inv_net
FROM g FULL JOIN s ON g.ym = s.ym FULL JOIN c ON COALESCE(g.ym, s.ym) = c.ym
WHERE ABS(COALESCE(g.rev_gl, 0) - (COALESCE(s.rev_inv, 0) - COALESCE(c.credited, 0))) > 1;

-- T5: VAT należny (Ma 2700 z faktur, pomniejszony o korekty z not kredytowych) = 25% przychodu 3xxx (który też jest netto po notach)
SELECT 'T5' AS test,
       ROUND(-SUM(CASE WHEN account_number = 2700 AND (amount < 0 OR voucher_type = 'CREDIT_NOTE') THEN amount END), 2) AS vat_out,
       ROUND(-SUM(CASE WHEN account_number BETWEEN 3000 AND 3999 THEN amount END) * 0.25, 2) AS expected
FROM gl
HAVING SUM(CASE WHEN account_number BETWEEN 3000 AND 3999 THEN amount END) IS NULL  -- brak przychodu w GL = FAIL
    OR ABS(-SUM(CASE WHEN account_number = 2700 AND (amount < 0 OR voucher_type = 'CREDIT_NOTE') THEN amount END)
          + SUM(CASE WHEN account_number BETWEEN 3000 AND 3999 THEN amount END) * 0.25)
       > 0.01 * (SELECT COUNT(*) FROM gl WHERE account_number = 2700 AND (amount < 0 OR voucher_type = 'CREDIT_NOTE'));
-- (Faza 3: tolerancja zmieniona z 1 NOK na 1 grosz PER FAKTURA. VAT każdej faktury to 25% jej netto z dokładnością do grosza,
--  bo linie są zaokrąglane po jednej: na 1853 faktur do 2026-09-30 1167 jest dokładnych, 531 ma +0,01, 155 ma -0,01, razem 3,16 NOK.
--  Żadne księgowanie wierne fakturom nie zmieści się w 1 NOK na 213 mln przychodu; oryginał z progiem 1 NOK
--  kończyłby się FAIL na poprawnych danych.)

-- T6: VAT naliczony (Wn 2710) = VAT z faktur zakupu + VAT z zobowiązań COGS (4291/4292) + VAT z zakupów gotówkowych
--     (audyt 2026-11-16, faza 2: COGS i 4290 mają teraz własny VAT naliczony, wcześniej T6 widział tylko faktury zakupu;
--     runda 4, krok 3: zakupy gotówkowe to też koszty z kolcami: licencje, audyt, marketing, naprawy, rekrutacja - każda linia
--     vouchera OPERATING_COST poza 4291/4292, która niesie vat_amount).
SELECT 'T6' AS test,
       (SELECT ROUND(SUM(amount), 2) FROM gl WHERE account_number = 2710 AND amount > 0) AS vat_in_gl,
       (SELECT ROUND(COALESCE(SUM(vat_amount_currency), 0), 2) FROM purch)
     + (SELECT ROUND(COALESCE(SUM(vat_amount_currency), 0), 2) FROM cogs)
     + (SELECT ROUND(COALESCE(SUM(vat_amount), 0), 2) FROM gl
        WHERE voucher_type = 'OPERATING_COST' AND account_number NOT IN (4291, 4292) AND vat_amount IS NOT NULL) AS vat_in_documents
WHERE ABS(COALESCE((SELECT SUM(amount) FROM gl WHERE account_number = 2710 AND amount > 0), 0)
        - COALESCE((SELECT SUM(vat_amount_currency) FROM purch), 0)
        - COALESCE((SELECT SUM(vat_amount_currency) FROM cogs), 0)
        - COALESCE((SELECT SUM(vat_amount) FROM gl
                    WHERE voucher_type = 'OPERATING_COST' AND account_number NOT IN (4291, 4292) AND vat_amount IS NOT NULL), 0)) > 1;
-- (COALESCE added in phase 0.5a: without it an empty side makes the WHERE NULL and the test passes vacuously.)

-- T7: żadnych postingów płacowych na kontach VAT
SELECT 'T7' AS test, account_number, COUNT(*) AS n
FROM gl
WHERE voucher_type = 'SALARY' AND account_number IN (2700, 2710, 2740)
GROUP BY account_number;

-- T8: saldo dostawców 2400 = minus suma nieopłaconych zobowiązań wobec dostawców (brutto):
--     nieopłacone faktury zakupu (purch) + nieopłacone zobowiązania COGS (cogs, wariant B z SPEC; status UNPAID = flaga).
--     Zobowiązania COGS (konta 4291/4292) nie mają faktury zakupu, więc bez arkusza cogs saldo 2400 nie dałoby się uzgodnić.
SELECT 'T8' AS test, ROUND(SUM(amount), 2) AS saldo_2400,
       -(SELECT ROUND(COALESCE(SUM(amount_currency), 0), 2) FROM purch WHERE status = 'UNPAID')
       -(SELECT ROUND(COALESCE(SUM(amount_currency), 0), 2) FROM cogs WHERE status = 'UNPAID') AS expected
FROM gl
WHERE account_number = 2400 AND description NOT LIKE 'Valutaomregning%' AND description NOT LIKE 'Reversering valutaomregning%'
  -- runda 4, krok 5: wycena 31.12 i jej odwrócenie (pierwszy dzień roboczy stycznia) przesuwają 2400 tylko między nimi, bez dokumentu źródłowego
HAVING ABS(SUM(amount)
         + COALESCE((SELECT SUM(amount_currency) FROM purch WHERE status = 'UNPAID'), 0)
         + COALESCE((SELECT SUM(amount_currency) FROM cogs WHERE status = 'UNPAID'), 0)) > 1;
-- (COALESCE dodane w fazie 0.5a: gdy żadna faktura nie jest UNPAID, podzapytanie jest NULL, HAVING staje się NULL i oryginalny
--  test przechodził pozornie nawet przy 88 mln NOK niezapłaconego COGS na 2400. Faza 4: dodany arkusz cogs.)

-- T9: REGRESJA ŚWIADOMEGO ZAŁOŻENIA — w każdym czerwcu od 2020 r. feriepenger są
--     wypłacane z rezerwy 2940 (Wn). Pensja (5000) w czerwcu może wystąpić tylko u osób
--     bez pełnej rezerwy (nowi pracownicy, np. 2019–2023) — to poprawne, nie zmieniać.
--     PASS = 0 wierszy (każdy rok ma wypłatę z 2940).
WITH lata AS (SELECT DISTINCT EXTRACT(YEAR FROM date) AS rok FROM gl WHERE EXTRACT(YEAR FROM date) >= 2020 AND EXTRACT(MONTH FROM date) >= 7
              UNION SELECT DISTINCT EXTRACT(YEAR FROM date) FROM gl WHERE EXTRACT(MONTH FROM date) = 6 AND EXTRACT(YEAR FROM date) >= 2020),
     wyplaty AS (SELECT EXTRACT(YEAR FROM date) AS rok, SUM(amount) AS wn_2940
                 FROM gl WHERE account_number = 2940 AND EXTRACT(MONTH FROM date) = 6 AND amount > 0 GROUP BY 1)
SELECT 'T9' AS test, l.rok
FROM lata l LEFT JOIN wyplaty w ON l.rok = w.rok
WHERE COALESCE(w.wn_2940, 0) <= 0;

-- T10: bieżący miesiąc — koszty istnieją dla dni, które minęły
--      (opcja A) LUB miesiąc ma status 'open' (opcja B). Wersja dla opcji A:
SELECT 'T10' AS test, MAX(date) AS ostatni_koszt
FROM gl
WHERE (account_number BETWEEN 4000 AND 4999 OR account_number BETWEEN 6000 AND 7999)
HAVING COALESCE(MAX(date), DATE '1900-01-01') < (SELECT MAX(date) FROM gl) - INTERVAL '14 days';
-- (Faza 5: próg 7 -> 14 dni. Koszty mają teraz realne daty (koniec miesiąca, 5.-25. dzień roboczy, daty faktur), więc zdarza się
--  przerwa bez żadnego kosztu: w historii najdłuższa to 10 dni, a 200 z 2862 dni ma przerwę > 7. Test ma łapać brak kosztów w bieżącym
--  miesiącu (październik 2026 przed fazą 0.5b: 31 dni bez kosztów), a nie zwykłą przerwę między końcem miesiąca a 5. dniem.
--  Test rzeczywistej gęstości: tests/verify_regeneration.py liczy przerwę dla KAŻDEGO dnia historii.)

-- T11: typy i puste kolumny (faza 6)
--   * purch.postal_code nie może być pusta (kody z danych statycznych dostawców, roster.SUPPLIER_ADDRESSES);
--   * gl.voucher_number wypełniony w każdym wierszu (T2 na nim stoi).
--   (Typ dziesiętny sales.count pilnuje test jednostkowy eksportu do Excela: tests/test_export_naming.py.)
--   Warunek o gl.employee_id (SALARY) usunięty: postingi płacowe są zbiorcze (netto/podatek/AGA), nie per pracownik, więc kolumny
--   nie da się sensownie wypełnić; kolumna została usunięta z eksportu GL, a dane per pracownik są w Payroll_per_pracownik.
SELECT 'T11' AS test, 'purch.postal_code w 100% pusta' AS problem
WHERE (SELECT COUNT(postal_code) FROM purch) = 0
UNION ALL
SELECT 'T11', 'purch.postal_code ma puste wiersze'
WHERE (SELECT COUNT(*) FROM purch WHERE postal_code IS NULL OR postal_code = '') > 0
UNION ALL
SELECT 'T11', 'gl.voucher_number ma puste wiersze'
WHERE (SELECT COUNT(*) FROM gl WHERE voucher_number IS NULL) > 0;

-- T12 (faza 5): rozliczenie MVA, krok 1 — po ostatnim dniu terminu salda 2700 i 2710 ZA TEN OKRES = 0.
--     (a) dla każdego rozliczonego terminu suma postingów na 2700 i 2710 z dat okresu (razem z voucherem rozliczenia) = 0;
--     (b) każdy zakończony termin, w którym było jakiekolwiek MVA, MA wiersz w vat (nie został pominięty).
SELECT 'T12' AS test, v.term AS termin, g.account_number AS konto, ROUND(SUM(g.amount), 2) AS saldo
FROM vat v JOIN gl g ON g.date BETWEEN v.period_start AND v.period_end AND g.account_number IN (2700, 2710)
GROUP BY v.term, g.account_number
HAVING ABS(SUM(g.amount)) > 0.005
UNION ALL
SELECT 'T12', EXTRACT(YEAR FROM date) || '-T' || ((EXTRACT(MONTH FROM date)::int + 1) / 2), account_number, ROUND(SUM(amount), 2)
FROM gl
WHERE account_number IN (2700, 2710)
GROUP BY EXTRACT(YEAR FROM date), (EXTRACT(MONTH FROM date)::int + 1) / 2, account_number
HAVING (MAKE_DATE(EXTRACT(YEAR FROM MIN(date))::int, ((EXTRACT(MONTH FROM MIN(date))::int + 1) / 2) * 2, 1) + INTERVAL '1 month - 1 day')
           < (SELECT MAX(date) FROM gl)
   AND NOT EXISTS (SELECT 1 FROM vat v WHERE v.term = EXTRACT(YEAR FROM MIN(date)) || '-T' || ((EXTRACT(MONTH FROM MIN(date))::int + 1) / 2));

-- T13 (faza 5): rozliczenie MVA, krok 2 — po terminie płatności saldo 2740 ZA TEN OKRES = 0 i status PAID.
--     Powiązanie postingów z terminem: opis vouchera rozliczenia i płatności zawiera "termin N RRRR".
--     (Saldo skumulowane nie nadaje się: termin 4 jest rozliczany 31.08, zanim termin 3 zostanie zapłacony 2.09.)
--     Termin z saldem 0 nie ma płatności (status PAID od razu) i nie ma postingów na 2740 — też przechodzi.
SELECT 'T13' AS test, v.term AS termin, v.status, ROUND(COALESCE(SUM(g.amount), 0), 2) AS saldo_2740
FROM vat v
LEFT JOIN gl g ON g.account_number = 2740
              AND g.description LIKE '%termin ' || SPLIT_PART(v.term, '-T', 2) || ' ' || SPLIT_PART(v.term, '-T', 1) || ' (%'
WHERE v.payment_date <= (SELECT MAX(date) FROM gl)
GROUP BY v.term, v.status
HAVING ABS(COALESCE(SUM(g.amount), 0)) > 0.005 OR v.status <> 'PAID';

-- T14 (audyt 2026-11-16, faza 2): VAT naliczony na COGS i zakupach gotówkowych. Każda linia kont 4290/4291/4292 oraz każda linia zakupu
--     gotówkowego (voucher OPERATING_COST z vat_amount, runda 4 krok 3) ma vat_amount równe 25% kwoty netto
--     (4290 = zakup gotówkowy z banku, 4291/4292 = zobowiązania wobec dostawców). PASS = 0 wierszy.
SELECT 'T14' AS test, account_number AS konto, COUNT(*) AS linie_bez_poprawnego_vat
FROM gl
WHERE (account_number IN (4290, 4291, 4292) OR (voucher_type = 'OPERATING_COST' AND vat_amount IS NOT NULL AND account_number <> 2710))
  AND (vat_amount IS NULL OR ABS(vat_amount - ROUND(amount * 0.25, 2)) > 0.011)  -- Python round() vs PG ROUND(): do 1 grosza
GROUP BY account_number;

-- T15 (faza 2): linie 4291/4292 niosą dostawcę (supplier_id) w GL; 4290 celowo bez dostawcy (zakup gotówkowy, NULL). PASS = 0 wierszy.
SELECT 'T15' AS test, account_number AS konto, COUNT(*) AS linie_bez_dostawcy
FROM gl
WHERE account_number IN (4291, 4292) AND supplier_id IS NULL
GROUP BY account_number;

-- T16 (audyt 2026-11-16, faza 3): saldo banku (1910) nigdy poniżej zera, liczone narastająco dzień po dniu.
--     Przed fazą 3 było ujemne przez 176 dni (minimum -2,8 mln). PASS = 0 wierszy.
SELECT 'T16' AS test, date AS dzien, ROUND(running, 2) AS saldo_banku
FROM (SELECT date, SUM(SUM(amount)) OVER (ORDER BY date) AS running
      FROM gl WHERE account_number = 1910 GROUP BY date) t
WHERE running < 0;

-- T17 (faza 3): pożyczka od właściciela (2290): wypłata 3 500 000, saldo końcowe 0 po ostatniej racie (2025-12), nigdy ponad 3 500 000,
--     a kapitał zakładowy (2000) = 500 000. PASS = 0 wierszy.
SELECT 'T17' AS test, 'pozyczka_2290' AS kontrola, ROUND(COALESCE(SUM(amount), 0), 2) AS wartosc
FROM gl WHERE account_number = 2290 AND date >= DATE '2026-01-01'
HAVING ABS(COALESCE(SUM(amount), 0)) > 0.005
UNION ALL
SELECT 'T17', 'wyplata_2290', ROUND(COALESCE(SUM(-amount), 0), 2)
FROM gl WHERE account_number = 2290 AND amount < 0
HAVING ABS(COALESCE(SUM(-amount), 0) - 3500000) > 0.005
UNION ALL
SELECT 'T17', 'kapital_2000', ROUND(COALESCE(SUM(-amount), 0), 2)
FROM gl WHERE account_number = 2000
HAVING ABS(COALESCE(SUM(-amount), 0) - 500000) > 0.005;

-- T18 (audyt 2026-11-16, faza 4): spisane należności. Każde zamówienie WRITTEN_OFF, którego data spisania (termin + 120 dni, +5 dni
--     zapasu na przesunięcie na dzień roboczy) już minęła, ma DOKŁADNIE JEDEN posting na koncie 7830 (po jednym na zamówienie,
--     nie na linię faktury); konto 7830 nie ma postingów bez takiego zamówienia. PASS = 0 wierszy.
--     Konto: NS 4102 7830 "Tap på krav" (7770 to opłaty bankowe), zob. generators/write_off.py.
SELECT 'T18' AS test, o.order_id, COUNT(g.account_number) AS postingi_7830
FROM (SELECT DISTINCT order_id, payment_due_date FROM sales WHERE invoice_status = 'WRITTEN_OFF') o
LEFT JOIN gl g ON g.account_number = 7830 AND g.description LIKE '%(ordre ' || o.order_id || ')%'
WHERE o.payment_due_date + 125 <= (SELECT MAX(date) FROM gl)
GROUP BY o.order_id
HAVING COUNT(g.account_number) <> 1
UNION ALL
SELECT 'T18', NULL, COUNT(*)
FROM gl g
WHERE g.account_number = 7830
  AND NOT EXISTS (SELECT 1 FROM sales s WHERE s.invoice_status = 'WRITTEN_OFF' AND g.description LIKE '%(ordre ' || s.order_id || ')%')
HAVING COUNT(*) > 0;

-- T19 (faza 4; runda 4, krok 4a): saldo należności 1500 = suma NIEROZLICZONYCH kwot faktur (open_amount z v_invoice_status = brutto - nota
--     kredytowa - wpłaty - spisanie), czyli faktur nieopłaconych, opłaconych częściowo i roszczeń w masie upadłościowej. Spisana faktura
--     nie zostaje na 1500 na zawsze, opłacona i skreślona notą też nie. PASS = 0 wierszy.
SELECT 'T19' AS test,
       (SELECT ROUND(SUM(amount), 2) FROM gl WHERE account_number = 1500) AS saldo_1500,
       ROUND(SUM(open_amount), 2) AS oczekiwane
FROM (SELECT DISTINCT order_id, open_amount FROM sales) o
HAVING ABS(COALESCE((SELECT SUM(amount) FROM gl WHERE account_number = 1500), 0) - COALESCE(SUM(open_amount), 0)) > 0.05;

-- T20 (audyt 2026-11-16, faza 5; runda 4, krok 4a): status faktury sprzedaży wynika ze stanu faktycznego, nie z założonego zachowania klienta.
--     PASS = 0 wierszy.
--     (a) PAID: nic nie zostaje do zapłaty (open_amount = 0), jest data rozliczenia (paid_date) i była wpłata; CREDITED: nota anulowała całość, brak wpłat;
--         OPEN / OVERDUE: coś zostaje do zapłaty i faktura nie jest rozliczona; WRITTEN_OFF nigdy nie ma paid_date;
--     (b) OVERDUE tylko dla faktur, których termin (przesunięty na dzień roboczy) już minął; OPEN dla niewymagalnych;
--     (c) paid_late tylko przy rozliczeniu (ostatniej racie) więcej niż 7 dni po terminie; is_partially_paid tylko przy wpłacie i saldzie.
SELECT 'T20' AS test, invoice_status, COUNT(*) AS faktury
FROM sales
WHERE (invoice_status = 'PAID' AND (paid_date IS NULL OR open_amount > 0.005 OR paid_amount <= 0))
   OR (invoice_status = 'CREDITED' AND (paid_amount > 0 OR open_amount > 0.005 OR paid_date IS NOT NULL))
   OR (invoice_status IN ('OPEN', 'OVERDUE') AND (paid_date IS NOT NULL OR open_amount <= 0.005))
   OR (invoice_status = 'WRITTEN_OFF' AND paid_date IS NOT NULL)
   OR (invoice_status = 'OVERDUE' AND payment_due_date + CASE EXTRACT(ISODOW FROM payment_due_date) WHEN 6 THEN 2 WHEN 7 THEN 1 ELSE 0 END
                                      >= (SELECT MAX(date) FROM gl))
   OR (invoice_status = 'OPEN' AND payment_due_date + CASE EXTRACT(ISODOW FROM payment_due_date) WHEN 6 THEN 2 WHEN 7 THEN 1 ELSE 0 END
                                      < (SELECT MAX(date) FROM gl))
   OR (paid_late AND (paid_date IS NULL OR paid_date <= payment_due_date + 7))
   OR (NOT paid_late AND paid_date > payment_due_date + 7)
   OR (is_partially_paid AND (paid_amount <= 0 OR open_amount <= 0.005))
   OR (is_overdue <> (invoice_status = 'OVERDUE'))
GROUP BY invoice_status;

-- T21 (runda 2, pkt 1): płatności COGS nie "przeskakują" miesięcy. Dokładnie jedna płatność na dostawcę na miesiąc, w każdym
-- miesiącu między pierwszą a ostatnią płatnością danego dostawcy (ostatnia płatność kończy zakres, więc nie wymaga następnika).
-- PASS = 0 wierszy. Pokrywa zarówno miesiące bez płatności, jak i miesiące z dwiema.
WITH pay AS (
    SELECT cp.supplier_id, date_trunc('month', b.date)::date AS m, COUNT(*) AS n
    FROM cogs_payables cp
    JOIN bank_transactions b ON b.cogs_payable_id = cp.id AND b.transaction_type = 'OUTGOING'
    GROUP BY 1, 2
), span AS (
    SELECT supplier_id, MIN(m) AS first_m, MAX(m) AS last_m FROM pay GROUP BY 1
), months AS (
    SELECT s.supplier_id, g::date AS m
    FROM span s, generate_series(s.first_m, s.last_m, INTERVAL '1 month') g
)
SELECT 'T21' AS test, mo.supplier_id, mo.m, COALESCE(p.n, 0) AS platnosci
FROM months mo LEFT JOIN pay p ON p.supplier_id = mo.supplier_id AND p.m = mo.m
WHERE COALESCE(p.n, 0) <> 1;

-- T22 (runda 2, pkt 1; runda 4, krok 4a): faktura WRITTEN_OFF i voucher odpisu to ta sama rzecz, w obie strony i co do grosza. Każda faktura ze
--     statusem WRITTEN_OFF ma voucher z 7830 (netto), korektą VAT na 2700 (brutto - netto) i ZAPISEM na 1500 (-brutto); każdy voucher
--     odpisu ma fakturę o statusie WRITTEN_OFF. Brak stanu "spisana faktura bez vouchera" (np. zamówienie 1761 przed 2026-12-23
--     jest OVERDUE z write_off_pending, nie WRITTEN_OFF). Przy roszczeniu w masie upadłościowej odpis obejmuje tylko część straconą:
--     brutto, netto i VAT pomniejszone o roszczenie (= wpłacony dywidenda + jeszcze otwarte saldo faktury). PASS = 0 wierszy.
WITH wo AS (
    SELECT order_id, ROUND(SUM(amount_excluding_vat_currency), 2) AS net, ROUND(SUM(amount_currency), 2) AS gross,
           MAX(paid_amount) + MAX(open_amount) AS claim
    FROM sales WHERE invoice_status = 'WRITTEN_OFF' GROUP BY order_id
), wv AS (
    SELECT DISTINCT voucher_number FROM gl WHERE account_number = 7830
), g AS (
    SELECT substring(MAX(g.description) FROM '\(ordre (\d+)\)')::int AS order_id,
           SUM(g.amount) FILTER (WHERE g.account_number = 7830) AS net,
           SUM(g.amount) FILTER (WHERE g.account_number = 2700) AS vat,
           SUM(g.amount) FILTER (WHERE g.account_number = 1500) AS recv
    FROM gl g JOIN wv ON wv.voucher_number = g.voucher_number
    GROUP BY g.voucher_number
)
SELECT 'T22' AS test, COALESCE(wo.order_id, g.order_id) AS order_id, wo.net, g.net AS gl_net
FROM wo FULL OUTER JOIN g ON g.order_id = wo.order_id
WHERE wo.order_id IS NULL OR g.order_id IS NULL
   OR ABS(g.net - wo.net * (1 - wo.claim / wo.gross)) > 0.03
   OR ABS(g.vat - (wo.gross - wo.net) * (1 - wo.claim / wo.gross)) > 0.03
   OR ABS(g.recv + wo.gross - wo.claim) > 0.02;

-- T23 (runda 2, pkt 3): COGS nie jest zależny od jednego-dwóch dostawców. Żaden dostawca nie ma więcej niż 50% łącznego COGS (netto),
--     COGS ma co najmniej 4 dostawców, a na każdym zobowiązaniu COGS stoi dostawca. PASS = 0 wierszy. Sam podział nie zmienia
--     sum COGS per miesiąc (to przypina golden hash cogs_month_net_totals, nie baza).
WITH by_supplier AS (
    SELECT supplier_id, SUM(amount_excluding_vat_currency) AS net FROM cogs GROUP BY supplier_id
), shares AS (
    SELECT supplier_id, net / SUM(net) OVER () AS udzial FROM by_supplier
)
SELECT 'T23' AS test, supplier_id, ROUND(udzial * 100, 1) AS udzial_proc
FROM shares WHERE udzial > 0.5
UNION ALL
SELECT 'T23', NULL, COUNT(*) FROM by_supplier HAVING COUNT(*) < 4
UNION ALL
SELECT 'T23', NULL, COUNT(*) FROM cogs WHERE supplier_id IS NULL HAVING COUNT(*) > 0;

-- T24 (runda 4, krok 2): bilans zgadza się co do øre w KAŻDYM miesiącu. Aktywa = zobowiązania + kapitał (kapitał zakładowy + wyniki lat
--     poprzednich + wynik bieżącego roku do końca miesiąca). Skoro każdy voucher się bilansuje, brak zgodności oznacza konto spoza
--     klasyfikacji w v_balance_monthly. Sprawdza też, że sumy częściowe dają total_assets / total_liabilities. PASS = 0 wierszy.
SELECT 'T24' AS test, month, balance_check
FROM bs
WHERE ABS(balance_check) > 0.005
   OR ABS(total_assets - (fixed_assets_net + receivables + cash + other_assets)) > 0.005
   OR ABS(total_liabilities - (long_term_debt + trade_payables + tax_payable + vat_net + payroll_and_pension + other_liabilities)) > 0.005;

-- T25 (runda 4, krok 2): amortyzacja środków trwałych. (a) skumulowana amortyzacja na 1209 = suma kosztu 6015 (co do grosza);
--     (b) wartość księgowa netto (1200 + 1209) nigdy nie jest ujemna; (c) środki starsze niż 61 miesięcy są w pełni zamortyzowane
--     (dolne ograniczenie: umorzenie >= koszt tych środków). PASS = 0 wierszy.
SELECT 'T25' AS test, 'a: 1209 vs 6015' AS warunek, ROUND(SUM(amount) FILTER (WHERE account_number = 1209) + SUM(amount) FILTER (WHERE account_number = 6015), 2) AS roznica
FROM gl
HAVING ABS(COALESCE(SUM(amount) FILTER (WHERE account_number = 1209), 0) + COALESCE(SUM(amount) FILTER (WHERE account_number = 6015), 0)) > 0.005
UNION ALL
SELECT 'T25', 'b: wartosc netto < 0 w ' || month, fixed_assets_net FROM bs WHERE fixed_assets_net < -0.005
UNION ALL
SELECT 'T25', 'c: srodki starsze niz 61 mies. nie sa w pelni zamortyzowane',
       ROUND(old_cost + COALESCE(SUM(g.amount) FILTER (WHERE g.account_number = 1209), 0), 2)
FROM (SELECT COALESCE(SUM(amount), 0) AS old_cost FROM gl
      WHERE account_number = 1200 AND amount > 0 AND date <= (SELECT MAX(date) FROM gl) - INTERVAL '61 months') o
CROSS JOIN gl g
GROUP BY old_cost
HAVING old_cost + COALESCE(SUM(g.amount) FILTER (WHERE g.account_number = 1209), 0) > 0.01;

-- T26 (runda 4, krok 2, D4): podatek dochodowy 22 % co do grosza. Dla każdego ZAKOŃCZONEGO roku: zaksięgowany podatek (8300) = 22 % x max(0,
--     wynik przed podatkiem - strata do przeniesienia z lat poprzednich); wynik = konta 3000-8299. Strata do przeniesienia liczona wzorem
--     cf(y) = max(0, cf(y-1) - wynik(y)), czyli cf = C(y-1) - min(0, min C(k<y)), gdzie C to skumulowana strata. Podatek nigdy ujemny. PASS = 0 wierszy.
WITH yearly AS (
    SELECT EXTRACT(YEAR FROM date)::int AS y,
           -SUM(amount) FILTER (WHERE account_number BETWEEN 3000 AND 8299) AS result,
           COALESCE(SUM(amount) FILTER (WHERE account_number = 8300), 0) AS booked
    FROM gl GROUP BY 1
), cum AS (
    SELECT y, result, booked, SUM(-result) OVER (ORDER BY y) AS c FROM yearly
), cf AS (
    SELECT y, result, booked,
           COALESCE(LAG(c) OVER (ORDER BY y), 0)
             - LEAST(0, COALESCE(MIN(c) OVER (ORDER BY y ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0)) AS carried
    FROM cum
)
SELECT 'T26' AS test, y, ROUND(booked, 2) AS zaksiegowany,
       ROUND(0.22 * GREATEST(0, result - carried), 2) AS oczekiwany
FROM cf
WHERE y < (SELECT EXTRACT(YEAR FROM MAX(date)) FROM gl)
  AND (booked < 0 OR ABS(booked - ROUND(0.22 * GREATEST(0, result - carried), 2)) > 0.01);

-- T27 (runda 4, krok 2): składka OTP = 2 % brutto płac (typy 100 + 260) w każdym miesiącu z listą płac; konto 5420. PASS = 0 wierszy.
WITH o AS (
    SELECT TO_CHAR(date, 'YYYY-MM') AS m, SUM(amount) AS otp FROM gl WHERE account_number = 5420 GROUP BY 1
), b AS (
    SELECT month AS m, ROUND(SUM(gross_amount) * 0.02, 2) AS expected FROM pay GROUP BY 1
)
SELECT 'T27' AS test, COALESCE(o.m, b.m) AS miesiac, o.otp, b.expected
FROM o FULL OUTER JOIN b ON o.m = b.m
WHERE ABS(COALESCE(o.otp, 0) - COALESCE(b.expected, 0)) > 0.02;

-- T28 (runda 4, krok 2): zobowiązanie z tytułu OTP (2950) nigdy nie ma salda debetowego (wpłata nie przekracza naliczenia). PASS = 0 wierszy.
SELECT 'T28' AS test, date AS dzien, ROUND(running, 2) AS saldo_2950
FROM (SELECT date, SUM(SUM(amount)) OVER (ORDER BY date) AS running FROM gl WHERE account_number = 2950 GROUP BY date) x
WHERE running > 0.005;

-- T29 (runda 4, krok 2): podatek do zapłaty (2500) nigdy nie ma salda debetowego, a po zapłacie rat (15.02 i 15.04) saldo na 31.05 każdego roku = 0
--     (podatek roku poprzedniego jest w całości zapłacony, nowy powstaje dopiero 31.12). PASS = 0 wierszy.
SELECT 'T29' AS test, date AS dzien, ROUND(running, 2) AS saldo_2500
FROM (SELECT date, SUM(SUM(amount)) OVER (ORDER BY date) AS running FROM gl WHERE account_number = 2500 GROUP BY date) x
WHERE running > 0.005
UNION ALL
SELECT 'T29', make_date(y, 5, 31), ROUND(SUM(g.amount), 2)
FROM (SELECT DISTINCT EXTRACT(YEAR FROM date)::int AS y FROM gl) years
JOIN gl g ON g.account_number = 2500 AND g.date <= make_date(years.y, 5, 31)
WHERE make_date(years.y, 5, 31) <= (SELECT MAX(date) FROM gl)
GROUP BY years.y
HAVING ABS(SUM(g.amount)) > 0.01;

-- T30 (runda 4, krok 4a): noty kredytowe. PASS = 0 wierszy.
--     (a) każda nota ma voucher typu CREDIT_NOTE z Wn 3000 = netto, Wn 2700 = VAT, Ma 1500 = brutto (do grosza), a każdy voucher tego typu ma notę;
--     (b) brutto noty nie przekracza brutto faktury, a nota pełna (is_full) równa się fakturze co do grosza;
--     (c) nota jest wystawiona co najmniej 5 dni po fakturze i nie później niż pierwsza wpłata klienta (klient płaci kwotę już po korekcie);
--     (d) udział faktur z notą mieści się w 1,0-3,0 % (specyfikacja: 1,5-2,5 %).
WITH cv AS (
    SELECT g.voucher_number,
           SUM(g.amount) FILTER (WHERE g.account_number = 3000) AS net,
           SUM(g.amount) FILTER (WHERE g.account_number = 2700) AS vat,
           SUM(g.amount) FILTER (WHERE g.account_number = 1500) AS recv
    FROM gl g WHERE g.voucher_type = 'CREDIT_NOTE' GROUP BY g.voucher_number
), inv AS (
    SELECT order_id, MAX(invoice_date) AS invoice_date, ROUND(SUM(amount_currency), 2) AS gross,
           ROUND(SUM(amount_excluding_vat_currency), 2) AS net, MAX(first_payment_date) AS first_payment_date
    FROM sales GROUP BY order_id
)
SELECT 'T30' AS test, 'a: voucher noty ' || c.credit_note_id AS warunek, c.gross_amount AS kwota
FROM credits c LEFT JOIN cv ON cv.voucher_number = c.voucher_number
WHERE cv.voucher_number IS NULL OR ABS(cv.net - c.net_amount) > 0.005 OR ABS(cv.vat - c.vat_amount) > 0.005 OR ABS(cv.recv + c.gross_amount) > 0.005
UNION ALL
SELECT 'T30', 'a: voucher CREDIT_NOTE bez noty ' || cv.voucher_number, cv.recv
FROM cv LEFT JOIN credits c ON c.voucher_number = cv.voucher_number WHERE c.credit_note_id IS NULL
UNION ALL
SELECT 'T30', 'b: nota ' || c.credit_note_id || ' wieksza niz faktura lub pelna =/= faktura', c.gross_amount
FROM credits c JOIN inv ON inv.order_id = c.order_id
WHERE c.gross_amount > inv.gross + 0.005 OR (c.is_full AND ABS(c.gross_amount - inv.gross) > 0.005) OR (c.is_full AND ABS(c.net_amount - inv.net) > 0.005)
UNION ALL
SELECT 'T30', 'c: nota ' || c.credit_note_id || ' poza oknem dat', c.gross_amount
FROM credits c JOIN inv ON inv.order_id = c.order_id
WHERE c.credit_date < inv.invoice_date + 5 OR (inv.first_payment_date IS NOT NULL AND c.credit_date > inv.first_payment_date)
UNION ALL
SELECT 'T30', 'd: udzial faktur z nota poza 1,0-3,0 %', ROUND(100.0 * (SELECT COUNT(*) FROM credits) / NULLIF((SELECT COUNT(*) FROM inv), 0), 2)
WHERE (SELECT COUNT(*) FROM credits) < 0.010 * (SELECT COUNT(*) FROM inv) OR (SELECT COUNT(*) FROM credits) > 0.030 * (SELECT COUNT(*) FROM inv);

-- T31 (runda 4, krok 4a): wpłaty klientów. PASS = 0 wierszy.
--     (a) nic nie zostaje na minusie: wpłaty (kapitał) + nota + spisanie nie przekraczają brutto faktury (open_amount >= 0);
--     (b) każda wpłata ma voucher BANK z Wn 1910 = cała kwota wpłaty, Ma 1500 = kapitał, Ma 8050 = odsetki i nie jest datowana przed fakturą;
--     (c) płatności częściowe (faktura z 2+ wpłatami) to 2-7 % faktur z wpłatą i zawsze mają saldo otwarte między ratami: pierwsza rata < brutto.
WITH inv AS (
    SELECT order_id, MIN(open_amount) AS open_amount, MIN(invoice_date) AS invoice_date, ROUND(SUM(amount_currency), 2) AS gross
    FROM sales GROUP BY order_id
), rv AS (
    SELECT g.voucher_number,
           SUM(g.amount) FILTER (WHERE g.account_number = 1910) AS bank,
           -SUM(g.amount) FILTER (WHERE g.account_number = 1500) AS recv,
           COALESCE(-SUM(g.amount) FILTER (WHERE g.account_number = 8050), 0) AS interest
    FROM gl g WHERE g.voucher_type = 'BANK' GROUP BY g.voucher_number
), n AS (
    SELECT order_id, COUNT(*) AS n, MIN(principal_amount) AS smallest FROM receipts GROUP BY order_id
)
SELECT 'T31' AS test, 'a: faktura ' || order_id || ' splacona ponad naleznosc' AS warunek, open_amount AS kwota
FROM inv WHERE open_amount < -0.005
UNION ALL
SELECT 'T31', 'b: wplata ' || r.payment_id || ' =/= voucher ' || r.voucher_number, r.amount
FROM receipts r JOIN inv ON inv.order_id = r.order_id LEFT JOIN rv ON rv.voucher_number = r.voucher_number
WHERE rv.voucher_number IS NULL OR ABS(rv.bank - r.amount) > 0.005 OR ABS(rv.recv - r.principal_amount) > 0.005
   OR ABS(rv.interest - r.interest_amount) > 0.005 OR r.date < inv.invoice_date
UNION ALL
SELECT 'T31', 'c: udzial platnosci czesciowych poza 2-7 %', ROUND(100.0 * COUNT(*) FILTER (WHERE n > 1) / NULLIF(COUNT(*), 0), 2)
FROM n HAVING COUNT(*) FILTER (WHERE n > 1) < 0.02 * COUNT(*) OR COUNT(*) FILTER (WHERE n > 1) > 0.07 * COUNT(*)
UNION ALL
SELECT 'T31', 'c: platnosc czesciowa bez salda miedzy ratami (faktura ' || n.order_id || ')', n.smallest
FROM n JOIN inv ON inv.order_id = n.order_id
WHERE n.n > 1 AND (SELECT MIN(r.principal_amount) FROM receipts r WHERE r.order_id = n.order_id) >= inv.gross - 0.005;

-- T32 (runda 4, krok 4a): realistyczne opóźnienia. Wśród faktur rozliczonych (PAID) i ZAKOŃCZONYCH miesięcy: 10-15 % płaci po terminie (po przesunięciu
--     terminu na dzień roboczy), a średnie opóźnienie spóźnialskich to 5-10 dni (specyfikacja kroku 4). Nie uwzględnia faktur OVERDUE z założenia
--     (90 dni). PASS = 0 wierszy.
WITH paid AS (
    SELECT DISTINCT order_id, payment_due_date, paid_date,
           payment_due_date + CASE EXTRACT(ISODOW FROM payment_due_date) WHEN 6 THEN 2 WHEN 7 THEN 1 ELSE 0 END AS due_wd
    FROM sales WHERE invoice_status = 'PAID' AND paid_date <= (SELECT MAX(date) FROM gl)
), stats AS (
    SELECT COUNT(*) AS n, COUNT(*) FILTER (WHERE paid_date > due_wd AND paid_date - due_wd < 80) AS late,
           AVG(paid_date - due_wd) FILTER (WHERE paid_date > due_wd AND paid_date - due_wd < 80) AS mean_delay
    FROM paid
)
SELECT 'T32' AS test, ROUND(100.0 * late / n, 1) AS spoznione_proc, ROUND(mean_delay, 1) AS srednie_opoznienie_dni
FROM stats WHERE late < 0.10 * n OR late > 0.15 * n OR mean_delay < 5 OR mean_delay > 10;

-- T33 (runda 4, krok 4a): odsetki za opóźnienie. Suma kredytów na 8050 = suma odsetek z wpłat (co do grosza); odsetki tylko przy wpłacie 15+ dni po
--     terminie (po dniu roboczym) i nigdy ujemne. PASS = 0 wierszy.
SELECT 'T33' AS test, 'a: 8050 w GL =/= odsetki z wplat' AS warunek,
       ROUND(COALESCE(-(SELECT SUM(amount) FROM gl WHERE account_number = 8050), 0), 2) AS gl,
       ROUND(COALESCE((SELECT SUM(interest_amount) FROM receipts), 0), 2) AS wplaty
WHERE ABS(COALESCE(-(SELECT SUM(amount) FROM gl WHERE account_number = 8050), 0) - COALESCE((SELECT SUM(interest_amount) FROM receipts), 0)) > 0.005
UNION ALL
SELECT 'T33', 'b: odsetki przy wplacie ' || r.payment_id || ' poza zasada 15 dni', r.interest_amount, NULL
FROM receipts r JOIN (SELECT DISTINCT order_id, payment_due_date FROM sales) s ON s.order_id = r.order_id
WHERE r.interest_amount < 0
   OR (r.interest_amount > 0 AND r.date - s.payment_due_date < 15);

-- T34 (runda 4, krok 4a): roszczenia w masie upadłościowej. PASS = 0 wierszy.
--     (a) wpłata na spisaną fakturę to dywidenda: nie większa niż roszczenie, wypłacona dopiero PO odpisie (180-365 dni, +/- weekend),
--         w jednej racie, bez odsetek; (b) saldo roszczenia (open_amount spisanej faktury) jest ujemne nigdy.
SELECT 'T34' AS test, 'a: dywidenda ' || r.payment_id AS warunek, r.amount AS kwota
FROM receipts r
JOIN (SELECT DISTINCT order_id, invoice_status FROM sales) s ON s.order_id = r.order_id AND s.invoice_status = 'WRITTEN_OFF'
JOIN (SELECT substring(MAX(description) FROM '\(ordre (\d+)\)')::int AS order_id, MIN(date) AS wo_date
      FROM gl WHERE account_number = 7830 GROUP BY voucher_number) w ON w.order_id = r.order_id
WHERE r.date - w.wo_date NOT BETWEEN 178 AND 368 OR r.interest_amount <> 0
UNION ALL
SELECT 'T34', 'b: ujemne saldo roszczenia, faktura ' || order_id, MIN(open_amount)
FROM sales WHERE invoice_status = 'WRITTEN_OFF' GROUP BY order_id HAVING MIN(open_amount) < -0.005;

-- T35 (runda 4, krok 5, D3): waluty. Microsoft (USD) i Crayon (EUR). PASS = 0 wierszy.
--     (a) dokument zagranicznego dostawcy ma walutę, kurs Norges Bank z OSTATNIEGO dnia przed dniem księgowania (ref_currencies) i kwotę w walucie
--         taką, że kwota x kurs = brutto NOK (do 0,5 grosza waluty); dokument dostawcy w NOK nie ma waluty;
--     (b) zapłata zobowiązania COGS w walucie = kwota w walucie x kurs z dnia przed dniem płatności (do grosza);
--     (c) wycena z 31.12 jest odwrócona: po dniu odwrócenia suma obu voucherów (kont 2400, 8060, 8160) każdego zakończonego roku = 0;
--     (d) różnice kursowe 8060 / 8160 są tylko przy dostawcach walutowych (zapłata dostawcy w NOK ich nie ma).
WITH rate AS (
    SELECT c.payable_id, c.currency, c.exchange_rate, c.foreign_amount, c.amount_currency, c.supplier_id, c.paid_date, c.paid_amount_nok,
           (SELECT nok_per_unit FROM ref_currencies r WHERE r.currency = c.currency AND r.rate_date =
              (SELECT MAX(rate_date) FROM ref_currencies WHERE currency = c.currency AND rate_date < c.accrual_date)) AS expected_rate,
           (SELECT nok_per_unit FROM ref_currencies r WHERE r.currency = c.currency AND r.rate_date =
              (SELECT MAX(rate_date) FROM ref_currencies WHERE currency = c.currency AND rate_date < c.paid_date)) AS pay_rate
    FROM cogs c
)
SELECT 'T35' AS test, 'a: zobowiazanie ' || payable_id || ' kurs/waluta' AS warunek, exchange_rate AS wartosc
FROM rate
WHERE (supplier_id IN (1, 10) AND (currency IS NULL OR currency <> CASE supplier_id WHEN 1 THEN 'USD' ELSE 'EUR' END
        OR ABS(exchange_rate - expected_rate) > 0.000001 OR ABS(foreign_amount * exchange_rate - amount_currency) > exchange_rate * 0.005 + 0.001))
   OR (supplier_id NOT IN (1, 10) AND currency IS NOT NULL)
UNION ALL
SELECT 'T35', 'b: zaplata zobowiazania ' || payable_id, paid_amount_nok
FROM rate WHERE currency IS NOT NULL AND paid_date IS NOT NULL AND ABS(paid_amount_nok - ROUND(foreign_amount * pay_rate, 2)) > 0.011
UNION ALL
SELECT 'T35', 'b: zaplata zobowiazania ' || payable_id || ' w NOK =/= zaksiegowane', paid_amount_nok
FROM rate WHERE currency IS NULL AND paid_date IS NOT NULL AND ABS(paid_amount_nok - amount_currency) > 0.005
UNION ALL
SELECT 'T35', 'c: wycena ' || y || ' nie jest odwrocona', ROUND(SUM(amount), 2)
FROM (SELECT substring(description FROM '(\d{4})-12-31')::int AS y, amount FROM gl
      WHERE (description LIKE 'Valutaomregning %' OR description LIKE 'Reversering valutaomregning %') AND date <= (SELECT MAX(date) FROM gl)) w
WHERE y < EXTRACT(YEAR FROM (SELECT MAX(date) FROM gl))
GROUP BY y HAVING ABS(SUM(amount)) > 0.005
UNION ALL
SELECT 'T35', 'd: roznica kursowa w zaplacie dostawcy w NOK, voucher ' || voucher_number, SUM(amount)
FROM gl WHERE voucher_type = 'BANK' AND account_number IN (8060, 8160) AND supplier_id IS NOT NULL AND supplier_id NOT IN (1, 10)
GROUP BY voucher_number;

-- REGRESJA (faza 0.5a; reguła z decyzji (c) w SPEC, zastępuje pierwotne 211 624 547 na 2026-10-30,
-- które nie uwzględniało faktur weekendowych gubionych przez przebieg dzienny).
-- PASS = 0 wierszy.
--
-- REG_A: przychód bez MVA do 2026-09-30 = 209 140 267 NOK. (Runda 5b, 2026-12-27: przepięte z 209 036 183, +0,05 % - cena x liczba użytkowników i projekty S04 nowych klientów.) (Runda 4, krok 3, 2026-11-25: przepięte z 209 030 662 - zmienność użycia
--        S01-S03 przesuwa przychód między miesiącami, a w skali roku zmienia go o +5 521 NOK, 0,003 %. Cena z cennika się nie zmieniła.)
SELECT 'REG_A' AS test, ROUND(SUM(amount_excluding_vat_currency), 0) AS przychod
FROM sales
WHERE invoice_date <= DATE '2026-09-30'
HAVING ABS(SUM(amount_excluding_vat_currency) - 209140267) > 1;

-- REG_C: brutto płac (typy 100 Fast lønn + 260 Feriepenger) do 2026-09-30 = 85 780 527 NOK. (Runda 4, krok 3: przepięte z 81 422 455,
--        +5,3 %: pięciu nowych pracowników 2024-26 i indywidualne podwyżki 1-5 % o średniej 3 % zamiast stałych 3 %.)
SELECT 'REG_C' AS test, ROUND(SUM(gross_amount), 0) AS brutto_plac
FROM pay
WHERE date <= DATE '2026-09-30'
HAVING ABS(SUM(gross_amount) - 85780527) > 1;

-- REG_B: przychód do 2026-10-30 = 213 082 088,15 NOK (runda 5b: przepięte z 213 048 512,23; runda 4, krok 3; przedtem 213 117 314,34, różnica -68 802 NOK = zmienność użycia
--        S01-S03 w niepełnym roku 2026, bo czynniki są zerowe dopiero w skali całego roku). Pierwotny skład (przed rundą 4):
--   211 624 546,65  przychód w produkcji przed poprawkami (ten sam co 211 624 547 po zaokrągleniu)
--   +  1 359 615,08 13 faktur subskrypcyjnych z weekendowym invoice_day (3,4,10,11,17,18,24.10), gubionych przez przebieg dzienny
--   +    133 152,61 4 zamówienia extra consulting z niedzieli 25.10 (K02, K07, K16, K32), których ścieżka dzienna nie tworzyła wcale
--   = 213 117 314,34 (łącznie 17 zamówień, +1 492 767,69). K12 bez faktury (bankructwo).
SELECT 'REG_B' AS test, ROUND(SUM(amount_excluding_vat_currency), 2) AS przychod
FROM sales
WHERE invoice_date <= DATE '2026-10-30'
HAVING ABS(SUM(amount_excluding_vat_currency) - 213082088.15) > 1;

-- T36 (runda 4, krok 6): wymiary dzial / projekt. PASS = 0 wierszy.
--     (a) kazda linia wyniku operacyjnego (konta 3000-7999) ma dzial;
--     (b) dzial wystepuje tylko na tych kontach (bilans i pozycje finansowe, podatek: bez dzialu);
--     (c) projekt tylko na przychodzie (3000/3100) i na kosztach plac (5000, 5099, 5400, 5420).
SELECT 'T36' AS test, 'a: konto ' || account_number || ' bez dzialu' AS warunek, COUNT(*) AS wartosc
FROM gl WHERE account_number BETWEEN 3000 AND 7999 AND department_id IS NULL GROUP BY account_number
UNION ALL
SELECT 'T36', 'b: dzial na koncie ' || account_number, COUNT(*)
FROM gl WHERE department_id IS NOT NULL AND account_number NOT BETWEEN 3000 AND 7999 GROUP BY account_number
UNION ALL
SELECT 'T36', 'c: projekt na koncie ' || account_number, COUNT(*)
FROM gl WHERE project_id IS NOT NULL AND account_number NOT IN (3000, 3100, 5000, 5099, 5400, 5420) GROUP BY account_number;

-- T37 (runda 4, krok 6): plac na dzialy. Dla kazdego miesiaca i dzialu konto 5000 = suma skladnika "Fast lonn" (typ 100) z list plac pracownikow tego
--     dzialu (rozbicie po dzialach i projektach nie zmienia ani grosza). PASS = 0 wierszy.
WITH pay AS (
    SELECT TO_CHAR(st.date, 'YYYY-MM') AS month, e.department_id, SUM(ss.amount) AS amount
    FROM salary_specifications ss
    JOIN payslips ps ON ps.id = ss.payslip_id
    JOIN salary_transactions st ON st.id = ps.transaction_id
    JOIN employees e ON e.id = ps.employee_id
    WHERE ss.wage_type_id = 100 GROUP BY 1, 2
), led AS (
    SELECT TO_CHAR(date, 'YYYY-MM') AS month, department_id, SUM(amount) AS amount FROM gl WHERE account_number = 5000 GROUP BY 1, 2
)
SELECT 'T37' AS test, '5000 ' || COALESCE(pay.month, led.month) || ' dzial ' || COALESCE(pay.department_id, led.department_id) AS warunek,
       COALESCE(led.amount, 0) - COALESCE(pay.amount, 0) AS wartosc
FROM pay FULL JOIN led ON led.month = pay.month AND led.department_id = pay.department_id
WHERE ABS(COALESCE(led.amount, 0) - COALESCE(pay.amount, 0)) > 0.005;

-- T38 (runda 4, krok 6): projekt na przychodzie. Linia 3000 (faktura i nota kredytowa) ma projekt DOKLADNIE wtedy, gdy klient faktury ma projekt, ktory
--     juz sie zaczal w dniu faktury, i jest to projekt tego klienta. PASS = 0 wierszy.
SELECT 'T38' AS test, 'voucher ' || r.voucher_number || ': projekt ' || r.project_id || ' nie nalezy do klienta' AS warunek, r.amount AS wartosc
FROM gl r
JOIN gl a ON a.voucher_number = r.voucher_number AND a.account_number = 1500
JOIN projects pr ON pr.id = r.project_id
WHERE r.account_number = 3000 AND r.project_id IS NOT NULL AND pr.customer_id <> a.customer_id
UNION ALL
SELECT 'T38', 'voucher ' || r.voucher_number || ': klient ma projekt, a przychod nie', r.amount
FROM gl r
JOIN gl a ON a.voucher_number = r.voucher_number AND a.account_number = 1500
JOIN projects pr ON pr.customer_id = a.customer_id
WHERE r.account_number = 3000 AND r.project_id IS NULL AND pr.start_date <= r.date;

-- T39 (runda 4, krok 6): budzet. PASS = 0 wierszy.
--     (a) nie ma budzetu na 2019 (rok zalozenia); (b) kazdy rok od 2020 do roku ostatniego vouchera ma budzet na wszystkie 12 miesiecy;
--     (c) budzet tylko na kontach 3000-7999; (d) budzet przychodu (3000/3100) jest kredytem (ujemny) i tylko na Salg.
SELECT 'T39' AS test, 'a: budzet za rok przed 2020' AS warunek, COUNT(*) AS wartosc FROM budgets WHERE year < 2020 HAVING COUNT(*) > 0
UNION ALL
SELECT 'T39', 'b: rok ' || y || ' ma budzet na ' || m || ' miesiecy', m
FROM (SELECT y, COUNT(DISTINCT b.month) AS m
      FROM generate_series(2020, (SELECT EXTRACT(YEAR FROM MAX(date))::int FROM vouchers)) y
      LEFT JOIN budgets b ON b.year = y GROUP BY y) t
WHERE m <> 12
UNION ALL
SELECT 'T39', 'c: budzet na koncie ' || account_number, COUNT(*) FROM budgets WHERE account_number NOT BETWEEN 3000 AND 7999 GROUP BY account_number
UNION ALL
SELECT 'T39', 'd: budzet przychodu dodatni lub nie na Salg', COUNT(*)
FROM budgets WHERE account_number IN (3000, 3100) AND (amount >= 0 OR department_id <> 1) HAVING COUNT(*) > 0;
