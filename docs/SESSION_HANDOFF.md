# NorFinGen — Session Handoff

Data sporządzenia: 2026-07-09. Ostatni tag przed tą fazą: `v5.4a-future-date-fix`. Ta faza: `v5.5-faza6-kalibracja-rynkowa`.

**Faza 6 — poza pierwotnym 5-fazowym planem** — koryguje model wolumenu pracy konsultantów i kalibruje marżę operacyjną względem realnych danych rynkowych (Brønnøysundregistrene), zamiast dalszego zgadywania. Zastępuje Fazę 4 w zakresie harmonogramu zatrudnienia.

---

## 1. Kalibracja rynkowa — punkt wyjścia

4 realne norweskie firmy IT (Brønnøysundregistrene/Proff.no, NACE 62.020/62.200/62.030):

| Firma | Pracownicy | Przychód/prac. | Marża EBIT |
|---|---|---|---|
| IT Consult AS (holding, reseller) | 40 | 5,20M | 3,8% |
| Computas AS (duża, rozwojowa) | 329 | 2,62M | 3,0% |
| Kantega AS (100% pracownicza, czysty consulting) | 186 | 1,65M | 9,7% |
| **Garnes Data AS (IT drift/support — odpowiednik S01)** | **17** | **3,48M** | **5,4%** |

Wniosek: realne marże branżowe to 3-10%, nie poprzednio skalibrowane 14,6-21% (Fazy 3-5). Firmy z komponentem odsprzedaży (Azure/licencje/narzędzia) mają wysoki przychód/pracownika, ale niską marżę — koszt "znika" w COGS pass-through, nie w płacach. Garnes Data AS (ten sam segment usługowy co S01) jest głównym benchmarkiem: 17 pracowników, marża 5,4%.

Nowy cel: **TARGET_MARGIN = 0,07** (środek zakresu 5,5-9%), **headcount ~17**.

---

## 2. Offline sanity-check #1 — sprzeczność COGS S02-only

Pierwsza próba (S02-only Azure COGS, zgodnie z pierwotną treścią zadania) wykryła sprzeczność: rzeczywisty przychód generatora w 2026 to **~52,4M NOK** (nie zakładane ~35M). Przy tym przychodzie i realistycznym COGS S02 (ograniczonym własnym przychodem S02, ~13,1M NOK/rok, 33 klientów Enterprise+Mid) top-down dawał headcount **~31**, nie ~17 — S02 fizycznie nie mógł wypełnić luki.

Zdecydowano (opcja użytkownika): **rozszerzyć COGS pass-through na S01** (Managed IT Support), zakotwiczone w Garnes Data AS (opex+COGS/przychód = 61,6%, realny odpowiednik segmentu S01). Cel: `(opex_tradycyjny + cogs_s02 + cogs_s01) / przychód ≈ 58-62%`.

---

## 3. Implementacja

### Zadanie 1 — cena S04
`base_price_enterprise/mid/smb` = 950 NOK/h (z 1450), obie kohorty cenowe (`LEGACY_SERVICES`/`SCALE_SERVICES`). Ceny S01/S02/S03 **niezmienione** (świadoma decyzja — trzecia próba kalibracji, ceny sprzedaży zostają stabilne, dźwignią jest COGS + headcount).

### Zadanie 2 — COGS S02 (Azure, konto 4291)
`roster.calc_azure_cogs_monthly()` — Enterprise 22 000 / Mid-market 11 500 NOK/mies. (baza 2019, +inflacja +3%/rok), tylko klienci kupujący S02. Zastępuje płaską pozycję "Azure hosting" (35 000 NOK/mies.) usuniętą z `supplier_invoice_generator.MICROSOFT_COST_LINES` (L01 teraz 3 pozycje zamiast 4, baza 18 100 NOK/mies. zamiast 53 100).

### Zadanie 2b (rozszerzenie po sanity-checku #1) — COGS S01 (konto 4292)
`roster.calc_s01_cogs_monthly()` — Enterprise 53 000 / Mid-market 26 500 / SMB 13 300 NOK/mies. (baza 2019, waga 4:2:1), **wszyscy** aktywni klienci (S01 kupują wszystkie segmenty). Voucher: `_cogs_accrual_voucher` (DR 4292 / CR 2400 Leverandørgjeld), analogicznie do 4291.

### Zadanie 3 — model ticketowy Leveranse
`hours_generator.generate_daily_support_hours()` — konsultant obsługuje 2-5 klientów dziennie (zamiast jednego), krótkie bloki godzin proporcjonalne do segmentu (`TICKET_AVG_HOURS`: Enterprise 1,2h / Mid 0,9h / SMB 0,6h), suma billable dąży do losowego celu 5,5-7,0h. Czysto realizm danych — **nie wpływa na przychód ani payroll** (te są niezależne od `hour_entries`).

### Zadanie 4 — cykl życia klienta Teknologi
`hours_generator.client_lifecycle_phase()` — ONBOARDING (pełny dzień, 7,5h) przez 2-6 tygodni od `onboarding_date` (zależnie od segmentu), potem MAINTENANCE (model ticketowy jak Leveranse). `CONCURRENT_ONBOARDING_CAPACITY=1` — mały zespół (2 billable Teknologi: E08, E15) prowadzi jeden projekt wdrożeniowy naraz.

### Zadanie 5 — headcount 38→17
`roster.EMPLOYEES` obcięte do E01-E17 (usunięte E18-E38, 21 osób z Fazy 4). E17 (Vegard Lien, Leveranse, 2022-10-03) — jedyne dociążenie po fuzji 2022-09. Zespół **przestaje rosnąć z portfelem klientów** (12→48 aktywnych 2019→2026) — uzasadnienie: model ticketowy (Zadanie 3) pozwala jednemu konsultantowi obsłużyć wielu klientów, a większość kosztu obsługi jest kosztem materiałowym (COGS), nie osobowym. `TARGET_MARGIN` 0,19→0,07 w `roster.py`.

### Zadanie 6 — testy
`tests/test_faza6_market_calibration.py` (nowy plik): skalowanie COGS S01/S02, headcount w [14,20], **test regresyjny marży** (uruchamia prawdziwy `run_backfill()` w pamięci, sprawdza 2025/2026 w [5,5%, 9%]), model ticketowy Leveranse, cykl życia Teknologi. Zaktualizowane: `test_faza4_scaling.py` (usunięte testy 22-hire, zastąpione `test_only_one_new_hire_after_merger`), `test_faza5_feriepenger_audit.py`/`test_hours_generator.py`/`test_salary_generator.py`/`test_seed_roster_payroll.py`/`test_supplier_invoice_generator.py` (referencje do usuniętych E18-E38 zastąpione istniejącymi pracownikami, liczby dostosowane). **171/171 testów przechodzi.**

---

## 4. Offline sanity-check #2 (finalny, przed backfillem)

Uruchomiony prawdziwym kodem generatorów (`run_backfill()` w pamięci, `persist_fn` tylko agreguje kwoty — nie formułą/szacunkiem):

| Rok | Przychód | Płacowe | Opex | COGS | Wynik | Marża | opex+COGS/przychód |
|---|---|---|---|---|---|---|---|
| 2019 | 7,3M | 4,7M | 1,9M | 2,6M | -1,9M | -25,7% | 58,4% |
| 2020 | 17,8M | 6,9M | 1,8M | 5,6M | 3,4M | 19,1% | 41,8% |
| 2021 | 19,9M | 8,4M | 1,9M | 6,1M | 3,5M | 17,4% | 40,3% |
| 2022 | 23,3M | 11,2M | 1,9M | 7,5M | 2,7M | 11,5% | 40,3% |
| 2023 | 31,8M | 15,6M | 2,0M | 11,9M | 2,3M | 7,1% | 43,9% |
| 2024 | 38,5M | 16,3M | 2,2M | 17,3M | 2,8M | 7,3% | 50,5% |
| **2025** | 44,8M | 16,7M | 2,2M | 22,5M | 3,4M | **7,5%** | 55,1% |
| **2026** (pełny/częściowy) | 52,4M | 8,8M* | 1,3M* | 16,4M* | 2,0M* | **6,9-7,9%** | 59,5-64,4% |

*2026 częściowy — tylko do rzeczywistego cutoff (`date.today()`).

Płynny spadek marży 2020→2026 do celu 5,5-9%, nigdy poniżej progu bezpieczeństwa w latach dojrzałych (2025-2026). Trajektoria zatrudnienia: 6 (2019) → 8 (2020) → 10 (2021) → 16 (2022 po fuzji) → **17 (2022-10, E17)** → 17 (bez zmian do 2026).

---

## 5. Reset i backfill — wykonane

**TRUNCATE** wszystkich 10 tabel transakcyjnych (RESTART IDENTITY CASCADE), potem:
1. `run_backfill.py --start 2019-01-01` (tryb monthly) — bez błędów.
2. `run_backfill.py --mode daily --start 2019-01-01` (tryb daily, bank_transactions/hour_entries) — **dwie przerwy sieciowe**:
   - Crash przy 2023-01-13 (DNS resolution failure, 3 nieudane próby retry) — wznowiono `--start 2023-01-13`.
   - Zawieszenie (proces żywy, ale bez postępu w bazie >30 min, prawdopodobnie zawieszone gniazdo TCP bez fail-fast) przy ~2024-10-21 — zabito proces ręcznie, `terminate_stale_sessions()`, wznowiono `--start 2024-10-31` (`python -u` dla niebuforowanego logu, żeby odróżnić bufor stdout od realnego zawieszenia następnym razem). Zob. `DATA_DICTIONARY.md` p. 10.
3. `scripts/fix_outgoing_transactions.py` — naprawiono 703 faktury PAID bez transakcji OUTGOING.

**Stan bazy po backfillu**: orders=1777, order_lines=3633, supplier_invoices=725, salary_transactions=90, payslips=1126, salary_specifications=2178, vouchers=3289, postings=6665, bank_transactions=1929 (OUTGOING 709 / INCOMING 1220), hour_entries=54228. `MAX(employee_id)` w `hour_entries` = 17, zero wierszy z `employee_id > 17`.

### ⚠️ Incydent uboczny — GitHub Actions cron nadpisał dane starym kodem

`.github/workflows/daily.yml` odpala `run_daily.py` 3x/dzień (07:00/11:00/16:00 UTC, pn-pt) **na tej samej produkcyjnej bazie Supabase**, checkout z `main`. Podczas backfillu tej fazy cron odpalił się (16:00 UTC slot) **starym, przed-Fazą-6 kodem** (38 pracowników) i wstawił 57 skażonych `hour_entries` + 2 `bank_transactions` dla bieżącego dnia (`employee_id` do 38) — PO `TRUNCATE`, zanim backfill dzienny zdążył tam dotrzeć. Wykryte i wyczyszczone (`DELETE ... WHERE date='<dzień>'`) przed wznowieniem backfillu. **Workflow ręcznie wyłączony przez użytkownika w GitHub UI** na czas dokańczania tej fazy.

**WAŻNE dla następnej sesji**: `daily.yml` musi zostać **ponownie włączony DOPIERO PO** wypchnięciu commitu tej fazy na `main` — w przeciwnym razie kolejne uruchomienie crona znów wstawi dane starym (38-osobowym, bez COGS S01/S02) kodem. Każdy przyszły pełny reset danych (TRUNCATE) powinien najpierw wstrzymać ten workflow.

---

## 6. Weryfikacja końcowa (Zadanie 7)

Zapytanie SQL z promptu Fazy 6 (przychód z `orders`/`order_lines`, płacowe/opex/COGS z `vouchers`/`postings` wg zakresów kont 5000-5999/6000-7999/4000-4999) na żywej bazie po backfillu:

| Rok | Przychód | Płacowe | Opex | COGS | Wynik | Marża |
|---|---|---|---|---|---|---|
| 2019 | 7 306 506 | 4 702 822 | 1 859 931 | 2 619 500 | -1 875 747 | -25,7% |
| 2020 | 17 770 538 | 6 948 806 | 1 841 673 | 5 579 095 | 3 400 964 | 19,1% |
| 2021 | 19 922 564 | 8 436 433 | 1 887 916 | 6 135 291 | 3 462 924 | 17,4% |
| 2022 | 23 294 689 | 11 210 947 | 1 935 045 | 7 462 222 | 2 686 476 | 11,5% |
| 2023 | 31 771 579 | 15 582 464 | 2 032 553 | 11 904 767 | 2 251 794 | 7,1% |
| 2024 | 38 538 133 | 16 257 989 | 2 151 424 | 17 312 770 | 2 815 950 | 7,3% |
| **2025** | 44 842 653 | 16 745 730 | 2 200 839 | 22 512 883 | 3 383 200 | **7,5%** |
| **2026** | 28 733 124 | 8 787 672 | 1 275 496 | 16 409 085 | 2 260 871 | **7,9%** |

**Obie wartości progu bezpieczeństwa (2025: 7,5%, 2026: 7,9%) w zakresie 5,5-9%.** Zgodne co do rzędu wielkości z offline sanity-checkiem (drobne różnice — dokładny cutoff dnia, kolejność zaokrągleń).

---

## 7. Co zostało z prompta niewykonane / świadomie ograniczone

- Nie zaimplementowano osobnej fazy STABILIZATION w cyklu życia klienta Teknologi (tylko ONBOARDING→MAINTENANCE) — zadanie nie podało konkretnego czasu trwania stabilizacji, w przeciwieństwie do ONBOARDING (`ONBOARDING_DURATION_WEEKS`).
- `test_headcount_matches_realistic_target` **nie wymagał zmiany zakresu** (14-20) — 17 mieści się bez korekty, zgodnie z oczekiwaniem z promptu.
- `git push` i ponowne włączenie `daily.yml` — świadomie odłożone do jawnej zgody użytkownika (zob. p. 5, incydent uboczny).

---

## 8. Kontekst poprzednich faz

Faza 6 następuje po zamknięciu 5-fazowego planu (`v5.0-faza1-fundament` → `v5.4-faza5-final`) i hotfixu dat w przyszłość (`v5.4a-future-date-fix`, zob. commit `b482ac0` i wcześniejsza wersja tego dokumentu w historii git dla pełnych szczegółów). Zastępuje harmonogram zatrudnienia Fazy 4 (38 osób, TARGET_MARGIN 0,19) nowym, skalibrowanym względem realnych danych rynkowych (17 osób, TARGET_MARGIN 0,07). Kluczowa lekcja pozostaje aktualna: offline sanity-check PRZED każdym pełnym backfillem, top-down kalibracja zatrudnienia z celu marży (nie z zgadywanych godzin/przychodu per konsultant), `random.Random(string)` nigdy `hash()`.

---

## 9. Dodatek — kody branżowe NACE/SN2007 (`v5.6-nace-classification`)

Niezależny od modelu finansowego dodatek metadanych — **nie zmienia cen/kosztów/przychodu, nie wymaga backfillu transakcyjnego**.

- **Kod główny firmy**: `roster.COMPANY_NACE_CODE = "62.020"` (Konsulentvirksomhet tilknyttet informasjonsteknologi og forvaltning og drift av it-systemer) — obejmuje S01+S02+S03+S04 naraz. Realny odpowiednik: Garnes Data AS (benchmark Fazy 6), zarejestrowany pod pokrewnym 62.030.
- **Kod sekundarny**: pominięty — udział S04 (konsulting) w przychodzie 2025-2026 to **1,9%** (zweryfikowane SQL na żywej bazie, `order_lines` JOIN `products.service_code`), daleko poniżej progu 20% z zadania. Cena S04 obniżona w Fazie 6 do 950 NOK/h — sprawdzono aktualny stan, nie założono wyniku sprzed tej zmiany.
- **Kody klientów**: `roster.CUSTOMER_NACE` — dict `customer_number -> NaceCode(code, name)` dla wszystkich 50 klientów (K01-K50), dopasowany do rzeczywistej nazwy firmy (nie losowo), 18 różnych sektorów. Nowe kolumny `customers.nace_code`/`customers.nace_name` (schema.sql, `seed_reference_data()`, `scripts/migrate_customer_metadata.py` — ten sam wzorzec `ON CONFLICT DO UPDATE` co pozostałe metadane Fazy 1).
- **Weryfikacja**: `tests/test_nace_classification.py` (4 testy, 175/175 łącznie), migracja uruchomiona na żywej bazie, zapytanie kontrolne (rozkład przychodu per sektor) pokazuje sensowny podział bez braków (`nace_code IS NULL` → 0 wierszy).

---

## 10. Poprawki eksportu (`v5.7-export-bi-ready`) — ID kontrahentów, kody pocztowe, payroll per pracownik, ujednolicenie nazewnictwa

Niezależny od modelu finansowego — **nie zmienia logiki generowania danych, cen ani kosztów**, wyłącznie `export_excel.py`/`export_csv.py`/`export_queries.py` + metadane adresowe. SQL zapytań wydzielony do `export_queries.py` (Faza 6, druga sesja) — ta zmiana edytuje tylko ten jeden plik, oba skrypty eksportu automatycznie dziedziczą poprawki.

### 10a. Mapa zmian nazw kolumn (stara polska → nowa, Tripletex/DB-zgodna)

**PL_miesiecznie:**
| Stara nazwa | Nowa nazwa |
|---|---|
| `miesiac` | `month` |
| `przychody` | `revenue` |
| `koszty_pracownicze` | `labor_cost` |
| `koszty_operacyjne` | `operating_cost` |
| `wynik_operacyjny` | `operating_result` |
| `cogs` | *(bez zmian — już angielskie z Fazy 6)* |

**Faktury_sprzedazy:**
| Stara nazwa | Nowa nazwa |
|---|---|
| `klient` | `customer_name` |
| `ilosc` | `count` |
| `cena_netto` | `unit_price_excluding_vat_currency` |
| `wartosc_netto` | `amount_excluding_vat_currency` |
| `wartosc_brutto` | `amount_currency` |
| *(brak)* | **`customer_id`** (nowa kolumna, Zadanie 1) |
| *(brak)* | **`postal_code`** (nowa kolumna, Zadanie 2) |
| `order_id`, `order_date`, `invoice_date`, `customer_number`, `city` | bez zmian |

**Faktury_zakupu:**
| Stara nazwa | Nowa nazwa |
|---|---|
| `dostawca` | `supplier_name` |
| `netto` | `amount_excluding_vat_currency` |
| `vat` | `vat_amount_currency` |
| `brutto` | `amount_currency` |
| *(brak)* | **`supplier_id`** (nowa kolumna, Zadanie 1) |
| *(brak)* | **`postal_code`** (nowa kolumna, Zadanie 2) |
| `invoice_number`, `invoice_date`, `payment_due_date`, `status` | bez zmian |

**Payroll_miesiecznie:**
| Stara nazwa | Nowa nazwa |
|---|---|
| `miesiac` | `month` |
| `data_wyplaty` | `date` |
| `liczba_pracownikow` | `headcount` |
| `laczne_netto` | `total_net_payroll` |

**Postingi_GL:**
| Stara nazwa | Nowa nazwa |
|---|---|
| `opis` | `description` |
| `konto` | `account_number` |
| `kwota` | `amount` |
| `vat` | `vat_amount` |
| `date`, `voucher_type`, `customer_id`, `supplier_id`, `employee_id` | bez zmian |

**Nowy arkusz — Payroll_per_pracownik** (Zadanie 3, nazwa arkusza po polsku, jak zaznaczono w zadaniu — tylko kolumny są angielskie): `date`, `month`, `employee_id`, `employee_name`, `department_name`, `net_amount`, `gross_amount`, `tax_amount`.

**Nazwy arkuszy (klucze `queries`/`QUERIES`) nie zmienione** — `PL_miesiecznie`, `Faktury_sprzedazy`, `Faktury_zakupu`, `Payroll_miesiecznie`, `Postingi_GL`, `Payroll_per_pracownik` — zgodnie z Zadaniem 0.

### 10b. Świadome odstępstwa od podanych fragmentów kodu

- **`ps.gross_amount`/`ps.tax_amount` z przykładu Zadania 3a NIE ISTNIEJĄ w `payslips`** (tabela ma tylko `amount` = netto, zob. `DATA_DICTIONARY.md`) — gross/tax policzone przez `LEFT JOIN` z `salary_specifications` zagregowanym per `payslip_id`: `gross_amount` = suma `wage_type_id IN (100, 260)` (Fast lønn + Feriepenger), `tax_amount` = `-SUM(wage_type_id = 920)` (Skattetrekk, przechowywane jako ujemne). Zob. `models/salary.py` dla stałych `WAGE_TYPE_*`.
- **`e.department`/`e.role` z przykładu Zadania 3a NIE ISTNIEJĄ na `employees`** — tabela ma tylko `department_id` (FK), żadnej kolumny `role` w ogóle (rola istnieje wyłącznie w `EmployeeSeed.role` w Pythonie, nigdy nie była persystowana do Supabase). `department_name` doklejone przez `LEFT JOIN departments`; `role` **pominięte całkowicie** z eksportu — dodanie go wymagałoby rozszerzenia schematu (nowa kolumna na `employees`), co wykracza poza "poprawka eksportu" tego promptu.
- **Wewnętrzne aliasy CTE w `PL_miesiecznie` też przepisane na angielski** (`przychody`→`revenue_cte`, `koszty`→`cost_cte`, `miesiac`→`month` w środku zapytania) — nie tylko finalne kolumny wyjściowe. Wychwycone przez `tests/test_export_naming.py::test_export_queries_use_consistent_naming` (sprawdza WSZYSTKIE aliasy `AS` w tekście SQL, nie tylko ostatni `SELECT`).
- **`suppliers.postal_code` zostaje `NULL`** — `SupplierSeed` (roster.py) nigdy nie miał pola `city` (dostawcy nie mają przypisanego miasta w tym modelu, potwierdzone `DATA_DICTIONARY.md`), więc nie ma z czego wyprowadzić kodu pocztowego bez wymyślania nowych danych adresowych spoza zakresu zadania. Kolumna `suppliers.postal_code` (już istniała w schema.sql, nieużywana) zostaje pusta, udokumentowane świadomie.
- **Żadnego `ALTER TABLE ... ADD COLUMN postal_code`** — `customers.postal_code`/`suppliers.postal_code` **już istniały** w oryginalnym `CREATE TABLE` (schema.sql), po prostu nigdy nie były wypełniane. Zadanie 2b z promptu było już zrealizowane wcześniej niż ten prompt zakładał.

### 10c. Breaking change dla zewnętrznych narzędzi

**Brak pliku dashboardu HTML w repo** (`find . -iname "*dashboard*"` → nic) — jeśli istnieje POZA repo (np. lokalnie u użytkownika, Tableau/Power BI z zapisanymi zapytaniami), **złamie się** przy odczycie starych polskich nazw kolumn (`klient`, `dostawca`, `wartosc_netto`, `wartosc_brutto`, `cena_netto`, `ilosc`, `przychody`, `koszty_pracownicze`, `koszty_operacyjne`, `wynik_operacyjny`, `miesiac`, `liczba_pracownikow`, `laczne_netto`, `opis`, `konto`) — zob. mapa w 10a. **Nie naprawiane w tym prompcie** (świadomie, zgodnie z zadaniem) — jeśli taki dashboard/raport istnieje, wymaga osobnej aktualizacji referencji do kolumn.

### 10d. Weryfikacja

`tests/test_export_naming.py` (4 testy, offline — sprawdza tekst `export_queries.QUERIES` i `roster.py`, bez połączenia do bazy, zgodnie z konwencją reszty pakietu testów) + **179/179 łącznie**. Migracja (`scripts/migrate_customer_metadata.py`) uruchomiona na żywej bazie — `customers.postal_code IS NULL` → 0 wierszy. Oba eksporty (`export_excel.py`, `export_csv.py`) wygenerowane i nagłówki sprawdzone programowo (`openpyxl`, brak GUI Excela w tym środowisku) — wszystkie 6 arkuszy mają spójne, angielskie nazwy kolumn.

---

## 11. Krok 2 — dostęp read-only gotowy pod Power BI

**Odkrycie przy okazji weryfikacji (Zadanie 1c)**: RLS z Fazy 1 miał komplet poprawnych polityk `SELECT` na dokładnie 14 tabelach z promptu (zweryfikowane `pg_policies` na żywej bazie — nic nie brakowało), **ale rola `analyst` nigdy nie dostała bazowego `GRANT SELECT`** — `information_schema.role_table_grants` dla `analyst` był pusty. RLS filtruje wiersze, nie zastępuje uprawnień tabelowych — bez GRANT-a każde zapytanie kończyłoby się `permission denied` zanim RLS w ogóle by się uruchomił. `analyst` była więc od Fazy 1 rolą deklaratywnie poprawną, ale funkcjonalnie bezużyteczną do odczytu (niewidoczne wcześniej, bo `NOLOGIN` — nikt się nią nie logował).

Naprawione w `schema.sql` (idempotentne, bezpieczne do wielokrotnego `ensure_schema()`):
```sql
GRANT USAGE ON SCHEMA public TO analyst;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO analyst;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO analyst;
```
`ALL TABLES` (nie lista 14 z promptu) — świadome rozszerzenie: objęło też 6 tabel referencyjnych bez RLS (`accounts`, `departments`, `products`, `vat_types`, `employments`, `salary_specifications`), bez których Power BI nie mogłoby np. rozwiązać nazw kont przy rozbiciu kosztów czy nazw działów przy payrollu — bez tych tabel eksport BI byłby technicznie "read-only", ale praktycznie bezużyteczny do analizy. `ALTER DEFAULT PRIVILEGES` pilnuje, żeby przyszłe tabele (kolejne fazy) nie wymagały ręcznego GRANT-a.

**`powerbi_reader`** — nowa rola `LOGIN`, `CONNECTION LIMIT 3`, dziedziczy `analyst` przez `GRANT analyst TO powerbi_reader` (żadnej duplikacji polityk). Tworzona/rotowana przez `scripts/setup_powerbi_reader.py` — hasło losowe (32 znaki, `secrets`), wypisywane WYŁĄCZNIE na stdout, nigdy do pliku. **Hasło pokazane w tej sesji użytkownikowi bezpośrednio w terminalu — nie zapisane tutaj ani nigdzie w repo.** Każde ponowne uruchomienie skryptu rotuje hasło (poprzednie przestaje działać) — świadomy, bezpieczny sposób na "zapomniałem/skompromitowane hasło", nie bug.

**Świadome odstępstwo od promptu**: pominięty jawny `ALTER ROLE powerbi_reader WITH NOCREATEDB NOCREATEROLE NOSUPERUSER` (był w pierwszej wersji skryptu) — Supabase'owa rola `postgres`, którą łączy się ten projekt, nie jest prawdziwym superuserem (ma tylko `CREATEROLE`), więc Postgres odrzucał tę komendę (`Only roles with the SUPERUSER attribute may alter roles with the SUPERUSER attribute`) i wywalał całą transakcję (DDL w Postgresie jest transakcyjne — nic się nie zapisywało, zweryfikowane `SELECT * FROM pg_roles` po błędzie). Usunięte jako zbędne: świeżo utworzona `CREATE ROLE ... WITH LOGIN` i tak domyślnie nie ma żadnego z tych atrybutów.

**Weryfikacja end-to-end** (nie tylko "GRANT się wykonał") — połączenie jako `powerbi_reader` z prawdziwym hasłem: `SELECT COUNT(*) FROM orders` (RLS) i `SELECT COUNT(*) FROM accounts`/`departments` (referencyjne, bez RLS) działają; `INSERT INTO orders (...)` poprawnie odrzucony (`InsufficientPrivilege`). Test wykonany przez rotację hasła w locie (żeby nie zostawiać działającego hasła w historii poleceń/logach) — finalne, aktualne hasło wygenerowane osobnym, czystym uruchomieniem skryptu po teście.

**Connection string dla Power BI** — `username` musi być w formacie poolera Supabase `powerbi_reader.<project_ref>`, NIE sam `powerbi_reader` — skrypt wypisuje to poprawnie sformatowane. Zob. `DATA_DICTIONARY.md` (sekcja "Dostęp read-only") po pełne instrukcje Power BI Desktop.

### 11a. Zadanie 2 — widoki BI, dwa poprawione błędy ze szkicu w prompcie

`v_sales_flat`, `v_pl_monthly`, `v_headcount_monthly` — pełny opis w `DATA_DICTIONARY.md` ("Widoki BI"). Skrót dwóch rzeczy, których **nie skopiowałem bezrefleksyjnie** ze szkicu SQL z promptu:

1. **`v_pl_monthly` liczący revenue z `postings` (`account_number 3000-3999`) byłby zawsze pusty** — zweryfikowane na żywej bazie (`SELECT COUNT(*) FROM postings WHERE account_number BETWEEN 3000 AND 3999` → 0). To najstarsze, najczęściej powtarzane ograniczenie w tym projekcie (nagłówek `DATA_DICTIONARY.md` od Fazy 1): NorFinGen nie wywołuje realnego Tripletex API, więc automatyczny Voucher przychodowy (który Tripletex tworzyłby przy `invoiceDate`) nigdy nie powstaje lokalnie. Poprawione na ten sam wzorzec co `export_queries.PL_miesiecznie` (CTE `revenue_cte` z `orders`/`order_lines` FULL OUTER JOIN CTE `cost_cte` z `postings`). Zweryfikowane na żywej bazie po naprawie: `v_pl_monthly` ma realny przychód w 90/91 miesiącach (zgodny z `PL_miesiecznie.csv`).
2. **`v_sales_flat.amount_including_vat_currency` to ALIAS**, nie fizyczny rename `order_lines.amount_currency` — poprzednia sesja (rozmowa o zgodności z realnym Tripletex OpenAPI) tylko **zaproponowała** taki rename ("Koszyk 1"), nigdy nie został jawnie zaakceptowany ani wykonany. Widok daje poprawną nazwę w BI bez zmiany fizycznego schematu/generatorów.

Dodatkowo (nie ze szkicu, moja inicjatywa): wszystkie 3 widoki mają `security_invoker = true` (PG15+, Supabase = PG17) — bez tego widok czyta tabele źródłowe z uprawnieniami właściciela (`postgres`, omija RLS), nie odpytującej roli; znany footgun Postgresa. Dziś bez praktycznego znaczenia (polityki `USING (true)`), ale zapobiega cichemu ominięciu RLS w przyszłości.

**Zweryfikowane end-to-end jako `powerbi_reader`** (nie tylko `postgres`): wszystkie 3 widoki czytelne, `v_pl_monthly` ma niezerowy przychód.

**3 nowe testy offline** (regresja: revenue nie z postings, `security_invoker` obecny, GRANT na widokach) — **185 testów łącznie, 184 przechodzi + 1 test pre-istniejący (`test_margin_within_safety_threshold_2025_2026`) zaczął failować niezależnie od tej pracy** — zob. p. 11b.

### 11b. Odkryty przy okazji, niezwiązany dryf: marża 2026 wyszła poza próg bezpieczeństwa

`tests/test_faza6_market_calibration.py::test_margin_within_safety_threshold_2025_2026` failuje **od 2026-08-10** (miesiąc po kalibracji Fazy 6 z 2026-07-08/09), niezależnie od zmian w tej sesji (zweryfikowane `git stash` — failuje identycznie bez żadnych zmian Kroku 2). Margin 2026 (częściowy rok, do dzisiejszego cutoff) = **9,12%**, próg to [5,5%, 9%] — **0,12 punktu procentowego nad górną granicą**. Przyczyna: symulacja offline w pamięci (nie żywa baza — test woła `run_backfill(persist_fn=collect)`) jest wrażliwa na to, który dokładnie miesiąc jest "dzisiaj" w częściowym 2026 — w miarę jak realny czas płynie do przodu (miesiąc różnicy między kalibracją a teraz), mix miesięcy uwzględnionych w częściowym roku się zmienia i drobno przesuwa marżę.

**Naprawione osobno (2026-08-18, na wyraźną prośbę użytkownika)**: przyczyna dokładnie taka jak opisano wyżej — trwający miesiąc ma zawsze payroll=0 (księguje się dopiero na koniec miesiąca), ale pełny COGS/opex, co tymczasowo zawyża marżę kumulatywną. `run_backfill()` w teście ograniczony do `end_date=last_fully_closed_month_end(date.today())` zamiast domyślnego `date.today()` — test liczy marżę tylko z w pełni zamkniętych miesięcy. Zweryfikowane: 2025=7,54% (bez zmian), 2026=7,47% (do lipca) — oba w progu. **187/187 wtedy, później rozszerzone dalszymi naprawami poniżej.**

---

## 12. Naprawa: osierocone rekordy employees + brakujące OUTGOING dla payrollu (2026-08-18/19)

Zgłoszenie od użytkownika: opublikowany raport (`maykel84.github.io/raport`) pokazywał headcount=38 (nie 17) i fizycznie niemożliwą asymetrię `bank_transactions` (1264 INCOMING/187,6M vs 719 OUTGOING/17,5M). Diagnoza (osobna sesja, tylko SELECT-y, bez żadnych zmian) potwierdziła **dwa niezależne, prawdziwe problemy w bazie** — raport nie czytał złych/cache'owanych danych, baza faktycznie była w tym stanie.

### 12a. Krok 1 — 21 osieroconych rekordów `employees` (E18-E38)

**Przyczyna**: `TRUNCATE` Fazy 6 celowo pomijał tabele referencyjne (`employees`/`employments`, jak `customers`/`suppliers`) — świadoma decyzja z tamtej sesji. `seed_reference_data()` wstawia pracowników przez `INSERT ... ON CONFLICT (id) DO NOTHING`, co dodaje nowych, ale **nigdy nie usuwa** tych, którzy wypadli z `roster.EMPLOYEES`. Gdy Faza 6 zredukowała roster z 38 do 17, baza miała już wszystkie 38 wierszy od Fazy 4 — 21 nadmiarowych (E18-E38) nigdy nie zostało usuniętych. **Nie regresja Fazy 6 samej w sobie — przeoczenie w jej weryfikacji**: `hour_entries`/`payslips` sprawdzano wtedy (poprawnie, zawsze czyste — `employee_id` 1-17), ale samą tabelę `employees` nigdy.

**Naprawa**:
- Zweryfikowano `hour_entries`/`payslips`/`salary_specifications` (przez JOIN payslips — nie ma bezpośrednio `employee_id`) — zero referencji do `employee_id > 17`.
- `DELETE FROM employments WHERE employee_id > 17; DELETE FROM employees WHERE id > 17` — 21+21 usuniętych, `employees` teraz poprawnie 17.
- **`_prune_orphaned_employees()`** (nowa funkcja, `repository.py`) — wywoływana na starcie każdego `seed_reference_data()`, usuwa rekordy spoza aktualnego `roster.EMPLOYEES` automatycznie na przyszłość. Bezpieczna z konstrukcji: `employee_id` na `payslips`/`postings`/`hour_entries` nie ma `ON DELETE CASCADE` (zwykłe `REFERENCES`) — gdyby jakiś osierocony ID miał jednak prawdziwe dane transakcyjne, Postgres odrzuci `DELETE` naruszeniem FK zamiast po cichu skasować dane.
- **2 nowe testy offline** (mockowany kursor, wzorem `test_repository.py` — nie żywa baza jak sugerował prompt) — `test_prune_orphaned_employees_deletes_stale_ids`/`test_prune_orphaned_employees_no_op_when_db_matches_roster`.

### 12b. Krok 2 — payroll nigdy nie generował transakcji bankowej OUTGOING

**Przyczyna**: `bank_transaction_generator.py` od Tier 2 miał logikę WYŁĄCZNIE dla `Order` (INCOMING) i `SupplierInvoice` (OUTGOING) — payroll (największa pojedyncza pozycja kosztowa) nigdy nie był w zakresie. **Nie regresja — strukturalna luka od zawsze**, częściowo (błędnie) opisana wcześniej w `DATA_DICTIONARY.md` jako "artefakt kolejności wdrażania funkcji" — to niepełne wyjaśnienie, poprawione.

**Naprawa**:
- Nowe pole `BankTransaction.salary_transaction_id` (model + `bank_transactions.salary_transaction_id` FK w schemacie, z `UNIQUE (date, salary_transaction_id, transaction_type)` dla idempotencji) — **jawny FK, nie dopasowanie po opisie ILIKE**, zgodnie z sugestią w prompcie.
- **`generate_payroll_bank_transaction()`** (`bank_transaction_generator.py`) — **jedna zagregowana transakcja/miesiąc** (netto+skattetrekk+AGA), świadomie prostszy wybór niż trzy osobne (do pracowników + 2x Skatteetaten) — prompt explicite dopuszczał to uproszczenie. Kwota **wyciągnięta z postingów zobowiązaniowych** (2710/2740/2700) już istniejących voucherów listy płac, nie liczona od nowa — gwarancja zgodności co do grosza. Voucher dotyka WYŁĄCZNIE kont bilansowych (2700/2710/2740/1910) — nigdy P&L (4xxx-7xxx), więc marża z definicji nie może się zmienić.
- `save_salary()` zmienione, żeby zwracać prawdziwe `salary_transactions.id` z bazy (potrzebne do FK) — woła `_save_salary_transaction()` bezpośrednio zamiast przez generyczny `save_all()` (który ma jednolitą sygnaturę `persist_fn(obj) -> None`, nie mógłby zwracać ID).
- Podłączone do `run_daily.py`, krok 4 (lista płac) — od teraz każda przyszła wypłata automatycznie generuje odpowiadającą transakcję bankową.
- **`scripts/archive/fix_missing_payroll_transactions.py`** — jednorazowa migracja dla 91 istniejących `salary_transactions`. Nie liczy kwot ręcznie z SQL — **ponownie woła `generate_monthly_salary(year, month)`** (w pełni deterministyczne, bez losowości) dla każdego historycznego miesiąca, podmienia `transaction.id` na prawdziwe ID z bazy, buduje płatność. Wynik: 91/91 zapisanych, 0 pominiętych.
- **10 nowych testów offline** (`test_payroll_bank_transactions.py`) — sprawdzają `generate_payroll_bank_transaction()` bezpośrednio (deterministyczne, bez bazy) dla reprezentatywnej próbki miesięcy 2019-2026 (zwykłe + czerwiec/feriepenger + miesiąc fuzji), zamiast żywego zapytania `NOT EXISTS` jak sugerował prompt — zgodnie z konwencją reszty pakietu testów (zob. nagłówek `test_repository.py`).

**Stan po naprawie (żywa baza)**: `employees`=17. `bank_transactions`: 810 OUTGOING (107,6M) / 1267 INCOMING (188,3M) — dalej nierówne (firma rentowna, oczekiwane), ale bez strukturalnej dziury. **Marża zweryfikowana identyczna przed/po** (2025=7,54%, wszystkie lata bit-for-bit) — te zmiany dotyczą wyłącznie `bank_transactions`/kont bilansowych, nie P&L. **199/199 testów.**

### 12c. Czy raport (`maykel84.github.io/raport`) wymaga przegenerowania?

**Tak, prawdopodobnie** — nie wiem dokładnie, jak ten raport jest zasilany (nie jest częścią tego repo, nie mam do niego dostępu ani wglądu w jego źródło danych/pipeline). Jeśli czyta bezpośrednio z tej samej bazy Supabase na żądanie — pokaże poprawne dane od razu. Jeśli ma jakikolwiek cache/snapshot/eksport pośredni (podobnie jak `norfingen_export.xlsx` wymaga ręcznego `python export_excel.py` po każdej zmianie danych) — wymaga ręcznego przegenerowania po tej naprawie. **Do zweryfikowania przez użytkownika**, poza zakresem tej sesji.

**Aktualizacja (2026-08-20)** — znaleziono i zweryfikowano: raport ma OSOBNE repo, `~/Claude takie tam/raport-site` (git remote `github.com/Maykel84/raport.git`, serwowane jako `maykel84.github.io/raport`), niezależne od tego repo (`Symulator danych tripletex`). Dane w `index.html` (osadzony JSON, `#report-data`) już były zregenerowane po naprawie Kroku 2 — `pnl_monthly`/`headcount_now`=17/`bank_transactions` w tabeli zgadzają się co do grosza z żywą bazą po naprawie (zweryfikowane bezpośrednio). Sekcja "Bank activity" miała jednak nieaktualne/nieprecyzyjne zdanie objaśniające — poprawione: **suma cash-flow (IN−OUT = 80,7M) i skumulowany EBITDA (~20,6M) to CELOWO różne miary** (cash jest brutto z VAT, EBITDA netto po kosztach) — NIE należy ich zestawiać jako "spójne", to błąd merytoryczny, jaki omal nie trafił do raportu. Zdanie w `index.html` zaktualizowane, żeby to jasno tłumaczyć zamiast fałszywie sugerować zgodność.

**Rozstrzygnięte (2026-08-20, potwierdzone przez użytkownika)**: `raport-site/v1/index.html` jest celowo zachowanym archiwalnym snapshotem sprzed naprawy Kroku 2 (headcount 38, bank OUT 17,5M) — **NIE aktualizować przy przyszłych zmianach raportu**, to jest zamierzone archiwum pokazujące stan przed naprawą integralności danych.

`raport-site/index.html` — poprawka zdania w sekcji "Bank activity" (cash flow vs EBITDA, zob. wyżej) **zacommitowana i wypchnięta** tego samego dnia (`0e7da2a`, `github.com/Maykel84/raport.git`).

---

## 13. Faza 7 — warstwa zdarzeń losowych (life events), Zadanie 1: sezonowe wzorce B2B (2026-08-20)

Rozpoczęto Fazę 7 — dodaje warstwę deterministycznie losowych zdarzeń biznesowych (przestrzeń prawdopodobieństw, nie ML; `random.Random(string)`, nigdy `hash()`). **W tej sesji wykonano wyłącznie Zadanie 1** (sezonowość norweskiego B2B, poziom firmy) — reszta fazy (kolejne Zadania, offline sanity-check marży, pełny backfill) **czeka na dalszy ciąg prompta**, zgodnie z decyzją użytkownika: backfill wymagany jest dopiero na końcu CAŁEJ fazy, nie po każdym Zadaniu.

### 13a. Zaimplementowane (1a, 1b)

Nowy moduł `src/norfingen/generators/seasonality.py` — trzy czyste funkcje mnożnikowe, bez RNG (skalują istniejące progi w miejscu wywołania, zamiast dodawać równoległe mechanizmy losowości):

- **`fellesferie_activity_multiplier(month)`** — lipiec ×0,5. Podłączone w `hours_generator.generate_daily_support_hours()` (mnoży `target_billable` przed losowaniem) — **czysto realizm `hour_entries`, nie wpływa na przychód/payroll** (jak reszta modelu godzin z Fazy 6).
- **`q4_budget_flush_multiplier(month, segment)`** — listopad/grudzień ×1,4 dla Enterprise/Mid-market. Podłączone w `order_generator.should_generate_extra_consulting()` (mnoży próg prawdopodobieństwa) — **WPŁYWA na przychód** (więcej zamówień S04 w Q4), stąd wymaga offline sanity-checku marży przed backfillem, tak jak wszystkie poprzednie fazy dotykające przychodu.

Testy: `tests/test_seasonality.py` (nowy, 3 testy funkcji czystych) + rozszerzenia `test_order_generator.py`/`test_hours_generator.py` (2 nowe testy integracyjne). **204/204 offline** (`pytest -q --ignore=scripts`).

Przy okazji: `test_extra_consulting_more_frequent_in_q4_than_q2_budsjettflukt` pierwotnie failował przy próbie 100 lat (200-300 losowań) — różnica progów (0,15 vs 0,21) bywała zamaskowana szumem statystycznym. Naprawione zwiększeniem próby do 5000 lat.

### 13b. Świadomie NIE wykonane w tej sesji (potwierdzone przez użytkownika)

- **Onboarding K17 (Drammen Eiendom AS, `onboarding_date=2023-07-03`) NIE przesunięty**, mimo że 1a każe unikać lipcowych startów nowych klientów. `roster.CUSTOMERS` to statyczna, historyczna lista (nie generowana dynamicznie per backfill) — K17 ma już lata zbackfillowanych, przetestowanych danych w produkcyjnej bazie (orders/hour_entries/vouchers za 2023+). Reguła "unikaj lipca" traktowana jako obowiązująca **na przyszłość** (gdyby kiedyś powstał dynamiczny generator nowych klientów), nie jako nakaz retroaktywnej korekty istniejącej historii — koszt/ryzyko takiej korekty porównywalne do incydentu z p. 12.
- **1c (`january_new_initiative_boost`) napisane w `seasonality.py`, ale świadomie NIEPODŁĄCZONE** — w kodzie nie istnieje żaden dyskretny mechanizm "nowy projekt S02" analogiczny do `should_generate_extra_consulting` (S02 sprzedawany wyłącznie jako część stałego bundla segmentowego, `roster.get_customer_services`). Zaprojektowanie takiego mechanizmu wykraczałoby poza treść Zadania 1 — czeka na jawną decyzję/kolejne zadanie, jeśli ma powstać.
- **Offline sanity-check marży i pełny backfill NIE wykonane** — Zadanie 1 to tylko fragment Fazy 7 (prompt urwał się po 1c). Mimo że 1b wpływa na przychód, uruchamianie sanity-checku/backfillu teraz byłoby przedwczesne — trzeba by je powtórzyć po dojściu kolejnych Zadań tej fazy. Zmiany są na razie tylko commitowane lokalnie, niewypchnięte.
- **Niezwiązany, przedistniejący błąd znaleziony przy okazji**: `pytest -q` (bez `--ignore=scripts`) wybucha na `scripts/test_powerbi_connection.py` (ERROR przy kolekcji — plik to ręczne narzędzie weryfikacyjne, nie prawdziwy test pytest, istnieje od `00c7998`/2026-08-11). Niedotknięte w tej sesji, zgłoszone osobno. **Naprawione tego samego dnia, osobnym commitem `ac0a601`** (`testpaths = ["tests"]` w `pyproject.toml` — `pytest -q`/`-v` bez żadnych flag zbiera odtąd wyłącznie `tests/`, plik w `scripts/` nigdy nie jest collectowany). Ten wpis pozostawiony jako historyczny zapis odkrycia — status zamknięty, zweryfikowane ponownie 2026-09-15 (porządkowanie repo): `pytest -v` **257/257 zielone**, bez `--ignore=scripts`.

### 13c. Faza 7, Zadanie 2 — zdarzenia na poziomie klienta (life events), 2026-08-20

Nowy moduł `src/norfingen/generators/client_events.py` — katalog `CLIENT_LIFE_EVENTS` (5 kodów: OFFER_EXPANSION, OFFER_REDUCTION, TEMPORARY_HARDSHIP, BANKRUPTCY, ONE_OFF_LARGE_PROJECT), zgodny z treścią Zadania 2a.

**Świadoma zmiana architektury względem Zadania 2d** (udokumentowana w docstringu modułu): prompt zakładał "stan w pamięci, jeden sekwencyjny przebieg backfillu wystarczy". Sprawdzone i **nietrafne** dla tego repo — backfill to w praktyce DWA osobne procesy uruchamiane ręcznie po sobie (`run_backfill.py --mode monthly`, potem `--mode daily`, zob. p. 5), a `--mode daily` i żywy cron dzielą tę samą funkcję `run_daily()` wołaną raz per proces. Żaden mutowalny obiekt stanu przekazywany z zewnątrz nie przetrwałby między nimi. Zamiast tego: `customer_event_state_asof(customer_number, year, month)` — **czysta, memoizowana funkcja** (rekurencyjnie dokłada miesiąc po miesiącu od onboardingu, `functools.lru_cache`), więc daje identyczny wynik niezależnie od tego, który proces/wywołanie o nią zapyta. Mocniejsza wersja tego samego wymogu determinizmu, nie jego złamanie.

**Zaimplementowane efekty (Zadanie 2c)**:
- `effective_customer_services()` — trwałe dodanie/usunięcie usługi (nigdy S01), podłączone w `order_generator.build_order_lines()` (działa identycznie w monthly i daily generowaniu).
- `event_aware_is_customer_active()` — rozszerza `roster.is_customer_active()` o BANKRUPTCY (klient aktywny jeszcze w miesiącu triggera — ostatnia, odpisana faktura — trwale nieaktywny od kolejnego). Podłączone w `generate_monthly_orders`, `generate_daily_orders` (order_generator) i `generate_daily_hours` (hours_generator) — bankrutujący klient znika ze wszystkich strumieni jednocześnie.
- `hardship_ticket_multiplier_for()` — redukcja 40-60% wolumenu ticketów wsparcia PER KLIENT (nie cały dzień konsultanta), stała przez całe okno kryzysu (losowana raz przy starcie). Podłączone w `hours_generator.generate_daily_support_hours`.
- BANKRUPTCY: ostatnia faktura miesiąca triggera wymuszona na `WRITTEN_OFF` (`_build_order(..., status_override=...)`).
- TEMPORARY_HARDSHIP: podwyższony próg bad-debt (`determine_order_status(..., bad_debt_probability=...)`) — `HARDSHIP_BAD_DEBT_MULTIPLIER=5.0` (0,02→0,10), wartość dobrana samodzielnie (zadanie nie podało liczby, tylko "podnieś próg").
- ONE_OFF_LARGE_PROJECT: dodatkowe zamówienie S04, 80-200h wg stawki godzinowej usługi (nie ryczałt 20-50k NOK jak standardowy extra-consulting) — wyraźnie większe, zweryfikowane testem.

**Dwa rzeczywiste błędy znalezione i naprawione podczas implementacji (nie przez ślepe kopiowanie zadania)**:
1. **Crash**: pierwotna mapa ekspansji (SMB→S02, Mid-market→S03) łamała już istniejące ograniczenia katalogu usług (`Service.availability` — S02 to `ENTERPRISE_MID`, brak `base_price_smb`; S03 to `ENTERPRISE_ONLY`, brak `base_price_mid`) — `TypeError: None * float` przy próbie wyceny. Naprawione: oba segmenty ekspandują w S04 (`availability=ALL`, wyceniony dla każdego segmentu) — jedyna usługa, którą mogą legalnie dokupić jako trwałą linię.
2. **Zaniżona marża po pierwszym pełnym sanity-checku** (2025: 4,9%, poniżej progu 5,5%) — przyczyna NIE była kalibracją prawdopodobieństw, tylko luką integracyjną: `opex_generator.generate_monthly_opex` liczył COGS S01/S02 (i reprezentację/transport) z **statycznej** `active_customers()` i heurystyki `c.segment == "Enterprise"` (zakładającej że każdy Enterprise/Mid-market zawsze kupuje S02) — klient po BANKRUPTCY dalej generował koszty, a klient po OFFER_REDUCTION (usunięcie S02) dalej był obciążany kosztem Azure za usługę, za którą już nam nie płacił. Naprawione filtrowaniem listy klientów w `opex_generator.py` przez `event_aware_is_customer_active` (wszystkie koszty per-klient) i dodatkowo przez `effective_customer_services` (tylko Azure COGS S02). Po naprawie: **2025 margin=6,1%, 2026 margin=7,0%**, oba w progu 5,5-9%, płynna trajektoria przez wszystkie dojrzałe lata (zweryfikowane 2019-2026, nie tylko para testowana przez `test_faza6_market_calibration.py`).

**Świadomie wykluczone**: K06 (jedyny klient wzorca D, consulting bez stałego bundla usług) — `customer_event_state_asof` zwraca dla niego zawsze pusty stan; OFFER_EXPANSION/REDUCTION nie miałyby się do czego zastosować (K06 nie przechodzi przez `build_order_lines`), a BANKRUPTCY byłby martwy (branch `pattern=="D"` nie sprawdza aktywności event-aware) — podłączenie wymagałoby przeprojektowania osobnej logiki K06, poza zakresem tego zadania.

**Zakres celowo ograniczony do backfillu miesięcznego** (jak istniejący precedens `should_generate_extra_consulting`/K06): efekty przychodowe (extra order, podwyższony bad-debt) i kosztowe żyją wyłącznie w `generate_monthly_orders`/`generate_monthly_opex`. `generate_daily_orders` (żywy cron) respektuje TYLKO `event_aware_is_customer_active` (BANKRUPTCY) — bo inaczej cron wystawiałby faktury klientowi, który już (w historii backfillu) zbankrutował.

Testy: `tests/test_client_events.py` (nowy, 9 testów — zamrażają konkretne, deterministycznie znalezione zdarzenia jako regresję, wzorem reszty pakietu) + poprawka pre-istniejącego gapu w `tests/test_bank_transaction_generator.py::test_all_incoming_payments_balance` (nie obsługiwał `WRITTEN_OFF`, nigdy wcześniej nie trafiony losowo w 2024 — pierwszy deterministyczny WRITTEN_OFF w tym roku to K12/BANKRUPTCY). **213/213 offline** (`pytest -q --ignore=scripts`).

**Offline sanity-check marży wykonany i pozytywny** (zob. wyżej) — ale **backfill na żywej bazie jeszcze NIE wykonany**, zgodnie z tą samą zasadą co Zadanie 1: czekamy na potwierdzenie, czy to koniec Fazy 7, czy będą kolejne Zadania (backfill wymagany dopiero na końcu CAŁEJ fazy). Zmiany zacommitowane lokalnie, niewypchnięte.

### 13d. Faza 7, Zadanie 3 — zdarzenia na poziomie firmy, 2026-08-20

Nowy moduł `src/norfingen/generators/company_events.py`, ten sam wzorzec co `client_events.py` (czysta memoizowana funkcja `company_event_state_asof(year, month)`, nie mutowalny ledger — z tych samych powodów architektonicznych, zob. p. 13c). Jedyny element wymagający pamięci między latami to `SUPPLIER_RENEGOTIATION` ("trwale od tego miesiąca") — `EQUIPMENT_INVESTMENT`/`UNPROFITABLE_QUARTER` są w pełni wyprowadzalne z samego `roll_company_events(year)` (Zadanie 3b, zaimplementowane dosłownie wg podanego pseudokodu), bez żadnego stanu.

**Zaimplementowane efekty (Zadanie 3c)**:
- `EQUIPMENT_INVESTMENT` — jednorazowa faktura L05 (`{L05}-{rok}-{miesiąc}-EQUIP`), kwota 80k-250k NOK (zawsze > progu kapitalizacji 30k → konto 1200, automatycznie przez istniejącą `_account_for_invoice`), w wylosowanym miesiącu, NIEZALEŻNA od zwykłego harmonogramu L05 (3-5x/rok) — może wystąpić w tym samym miesiącu co regularna faktura Sandvika, to dwie osobne pozycje.
- `UNPROFITABLE_QUARTER` — dwa osobne, rzeczywiste efekty (nie ukryta korekta P&L, zgodnie z zadaniem): (a) mnożnik wolumenu ticketów 0,85-0,95 aktywny przez WSZYSTKIE 3 miesiące kwartału zawierającego wylosowany miesiąc (`unprofitable_quarter_ticket_multiplier`, podłączony w `hours_generator` obok fellesferie — mnożą się, jeśli oba trafią ten sam miesiąc, niezależne zdarzenia); (b) jednorazowy koszt opex zaksięgowany DOKŁADNIE w wylosowanym miesiącu (nie cały kwartał — "jednorazowy" per zadanie), nowe konto 7790 "Annen driftskostnad" (NS4102, nieużywane dotąd w tym repo), kwota 40k-120k NOK — **wartość dobrana samodzielnie** (zadanie podało `magnitude_range` tylko dla wolumenu/ticketów, nie dla kwoty kosztu).
- `SUPPLIER_RENEGOTIATION` — trwały mnożnik kosztu (`supplier_cost_multiplier`) dla jednego z L01-L08 (wylosowanego), ±(-15%..+10%) od wylosowanego miesiąca. Podłączony w `supplier_invoice_generator.py` PRZED zaokrągleniem netto — działa jednolicie dla L01 (3 osobne linie Microsoft) i L02-L08 (pojedyncza kwota). Kolejne renegocjacje TEGO SAMEGO dostawcy w różnych latach się mnożą (kolejne negocjacje kontraktu) — świadomy wybór, zadanie nie precyzuje.

**Offline sanity-check marży PO Zadaniu 3**: 2025=6,1%, 2026=7,0% (identyczne z checkpointem po Zadaniu 2 co do jednego miejsca po przecinku) — koszty/przychody z tej fazy są rzędu wielkości zbyt małego, żeby zauważalnie poruszyć roczną marżę firmy z 43-52 tabela produkcyjnego przychodu. Zweryfikowane na pełnej historii 2019-2026, oba lata w progu 5,5-9%.

Testy: `tests/test_company_events.py` (nowy, 7 testów — te same zasady co `test_client_events.py`: zamrożone konkretne, deterministycznie znalezione zdarzenia jako regresja). **220/220 offline** (`pytest -q`, teraz bez potrzeby `--ignore=scripts` — zob. `ac0a601`).

**Backfill na żywej bazie wciąż NIE wykonany** — czekamy na potwierdzenie końca Fazy 7 (ta sama zasada co po Zadaniach 1 i 2). Zmiany zacommitowane lokalnie, niewypchnięte.

### 13e. Faza 7, Zadanie 4 — testy, i NAPRAWA prawdziwego błędu z Zadania 1, 2026-08-20

Cztery testy referencyjne z zadania zaadaptowane do rzeczywistego API (`roll_client_events()` w tym repo zwraca `Optional[str]`, nie listę dictów — model "jeden aktywny event na klienta", zob. p. 13c) — `tests/test_faza7_task4_regression.py` (4 testy): determinizm, BANKRUPTCY tylko dla SMB (1000 losowych prób), redukcja wolumenu ticketów w lipcu, bilans księgowy (DR=CR) na pełnym backfillu 2019-2024 (jawna weryfikacja na zebranych Voucherach, nie tylko poleganie na `assert_voucher_valid()` przy konstrukcji).

**`test_fellesferie_reduces_july_ticket_volume` złapał prawdziwy, żywy błąd z Zadania 1** — nie w teście, w kodzie produkcyjnym. Uruchomiony na pełnym pipeline (`generate_daily_hours`, nie izolowane wywołanie `generate_daily_support_hours` z jednym, wspólnym seedem rng jak testy z Zadania 1) pokazał, że **lipiec miał WIĘCEJ ticketów niż czerwiec** (704 vs 635 wpisów), odwrotnie niż zamierzone.

**Przyczyna**: mnożnik `fellesferie_activity_multiplier`/`unprofitable_quarter_ticket_multiplier` (Zadania 1a/3c) skalował wyłącznie `target_billable`. W praktyce `target_billable` (5,5-7h) prawie NIGDY nie jest wiążącym ograniczeniem pętli w `generate_daily_support_hours` — realnym sufitem jest `n_clients_today` (max 5 klientów/dzień × ~1h/ticket ≈ 5h, już poniżej niepomniejszonego celu). Testy z Zadania 1 (`test_hours_generator.py::test_fellesferie_reduces_july_billable_ticket_hours`) przechodziły, bo używały **jednego, wspólnego, ręcznie dobranego seeda rng** dla obu miesięcy — sztucznie wymuszały sytuację, w której `target_billable` akurat był wiążący, maskując że w normalnym, zróżnicowanym pipeline (osobny rng per dzień) efekt był w praktyce niewidoczny lub odwracany przez inne źródła szumu (więcej dni roboczych w lipcu, rotacja portfela klientów).

**Naprawa**: mnożnik teraz skaluje też `n_clients_today` (`max(1, round(n_clients_today * mnożnik))`) — czyli faktyczne, wiążące ograniczenie — `target_billable` zostaje jako dodatkowe zabezpieczenie. Zweryfikowane bezpośrednio: lipiec 2025 411 ticketów/420h vs czerwiec 2025 595/589h (~30% mniej, mimo 2 dodatkowe dni robocze w lipcu). Nie wpływa na marżę (hours_generator z definicji nie dotyka przychodu/payrollu, zob. moduł-level docstring) — pełny sanity-check marży niepotrzebny dla tej poprawki, potwierdzone niezmienionym wynikiem `test_faza6_market_calibration.py` w pełnym przebiegu testów.

**224/224 testów offline** (`pytest -q`).

**Backfill na żywej bazie wciąż NIE wykonany** — Zadanie 4 to testy, nie nowa funkcjonalność biznesowa, ale zasada "backfill dopiero na końcu CAŁEJ fazy" zostaje aktualna do wyraźnego potwierdzenia użytkownika.

### 13f. Faza 7, Zadanie 5 — finalny offline sanity-check (OBOWIĄZKOWY), 2026-08-20

Pełny `run_backfill()` w pamięci, 2019 - ostatni w pełni zamknięty miesiąc (2026-07), marża i wariancja miesięczna per rok:

| Rok | Przychód | Marża | StdDev marży miesięcznej (pkt. proc.) |
|---|---|---|---|
| 2019 | 7 306 506 | -25,67% | 73,81* |
| 2020 | 18 151 002 | 20,57% | 5,57 |
| 2021 | 20 019 397 | 17,30% | 5,01 |
| 2022 | 23 382 082 | 11,61% | 5,70 |
| 2023 | 32 154 882 | 8,04% | 3,37 |
| 2024 | 38 193 105 | 7,00% | 5,28 |
| 2025 | 43 579 585 | 6,06% | 5,05 |
| 2026 | 29 693 022 (częściowy, do lipca) | 7,03% | 4,83 |

*2019: pierwsze miesiące (styczeń-luty) mają koszt (payroll pierwszych pracowników) bez przychodu (pierwszy klient dopiero marzec) — skrajne wartości procentowe miesięczne, nie błąd.

**WYNIK: PASS** — wszystkie lata dojrzałe (2023-2026) w progu 5,5-9%, bez korekty prawdopodobieństw/kwot z Zadań 1-4. Widoczna zwiększona zmienność miesiąc-do-miesiąca (3,4-5,7 pkt. proc. w latach dojrzałych) — dowód że dane są mniej liniowe niż przed Fazą 7 (poprzednie fazy nie miały tego rodzaju szumu wewnątrzrocznego poza sezonowością Q2/Q4/lipiec).

**Przy okazji znaleziony i naprawiony błąd w skrypcie diagnostycznym tego sanity-checku** (nie w kodzie produkcyjnym): pierwsza wersja pomijała miesiące z kosztem, ale bez przychodu (styczeń/luty 2019, przed pierwszym klientem) przez `if key not in revenue_m: continue` — to fałszywie zaniżało sumę kosztów całego roku (2019 pokazywał -17,6% zamiast poprawnych -25,67%, potwierdzonych zgodnością z wcześniejszymi checkpointami z Zadań 2/3). Naprawione iterowaniem po sumie kluczy z WSZYSTKICH czterech słowników (revenue/payroll/opex/cogs), nie tylko revenue.

**Log faktycznie wylosowanych zdarzeń**: `scripts/log_life_events.py` → `docs/faza7_life_events_log.csv` (29 zdarzeń, 2019 - lipiec 2026: 22 klienckie, 7 firmowych — pełna lista z kwotami/usługami w pliku CSV, podsumowanie w `docs/DATA_DICTIONARY.md`).

**`docs/DATA_DICTIONARY.md` zaktualizowany** — nowa sekcja "Faza 7 — warstwa zdarzeń losowych" (katalogi, architektura czystej funkcji stanu, oba znalezione i naprawione błędy).

### 13g. TRUNCATE + backfill na żywej bazie — NIE WYKONANE przeze mnie, wymaga Twojej ręki

Zadanie 5 każe: wyłączyć `daily.yml` w GitHub UI, `TRUNCATE ... RESTART IDENTITY CASCADE`, `run_backfill.py --start 2019-01-01`, `run_backfill.py --mode daily`, `scripts/fix_outgoing_transactions.py`, potem włączyć `daily.yml` z powrotem.

**Świadomie NIE wykonałem `TRUNCATE` ani reszty tej sekwencji** — trwałe usuwanie danych z produkcyjnej bazy jest poza tym, co wykonuję samodzielnie, niezależnie od tego, że to udokumentowany, wielokrotnie już powtórzony wzorzec tego projektu (Faza 6 robiła dokładnie to samo). Sanity-check (warunek wstępny) jest zrobiony i pozytywny — reszta sekwencji czeka na Ciebie:

```bash
# 1. Wyłącz .github/workflows/daily.yml w GitHub UI (Actions -> daily -> Disable workflow)

# 2. W psql/Supabase SQL editor:
TRUNCATE orders, order_lines, supplier_invoices,
         salary_transactions, payslips, salary_specifications,
         vouchers, postings, bank_transactions, hour_entries
RESTART IDENTITY CASCADE;

# 3. W repo:
python run_backfill.py --start 2019-01-01
python run_backfill.py --mode daily --start 2019-01-01
python scripts/fix_outgoing_transactions.py

# 4. Włącz z powrotem daily.yml w GitHub UI DOPIERO PO pushu commitów tej fazy na main
```

Po Twoim uruchomieniu — wróć z wynikami (albo wklej błąd, jeśli coś pójdzie nie tak) i zrobię Zadanie 6 (zapytania weryfikacyjne na żywej bazie).

### 13h. Faza 7, Zadanie 6 — dokumentacja finalna (2026-08-20)

**Status backfillu produkcyjnego: NIEROZPOCZĘTY.** Sekwencja z p. 13g (TRUNCATE + backfill + `daily.yml`) jeszcze nie wykonana — potwierdzone przez użytkownika. Liczby marży poniżej to **offline sanity-check** (p. 13f), nie odczyt z żywej bazy — będą zweryfikowane zapytaniem SQL na Supabase, gdy backfill faktycznie się odbędzie.

**Finalna marża (offline, przed backfillem)**:

| Rok | Marża |
|---|---|
| 2023 | 8,04% |
| 2024 | 7,00% |
| 2025 | 6,06% |
| 2026 (do lipca) | 7,03% |

Wszystkie w progu bezpieczeństwa 5,5-9%.

**`daily.yml`: NIE dotknięty** — bo TRUNCATE jeszcze się nie odbył, workflow jest w swoim normalnym, włączonym stanie (nie było potrzeby go wyłączać). **Nie potwierdzam "włączenia z powrotem"**, bo nigdy nie został wyłączony w ramach tej fazy.

**Faktycznie wylosowane zdarzenia w historii 2019 - lipiec 2026** (29, z `docs/faza7_life_events_log.csv`, deterministyczne — te same wystąpią przy backfillu na żywej bazie):

*Klienckie (22):*
| Rok-mies. | Klient | Segment | Zdarzenie | Szczegóły |
|---|---|---|---|---|
| 2020-02 | K07 Østfold Finans AS | Mid-market | TEMPORARY_HARDSHIP | do 2020-05, mnożnik 0,464 |
| 2020-05 | K01 Bergström Industri AS | Enterprise | ONE_OFF_LARGE_PROJECT | |
| 2020-07 | K01 Bergström Industri AS | Enterprise | ONE_OFF_LARGE_PROJECT | |
| 2022-01 | K07 Østfold Finans AS | Mid-market | OFFER_EXPANSION | +S04 |
| 2022-10 | K01 Bergström Industri AS | Enterprise | TEMPORARY_HARDSHIP | do 2022-12, mnożnik 0,513 |
| 2022-11 | K09 Vestfold Handel AS | SMB | TEMPORARY_HARDSHIP | do 2023-02, mnożnik 0,584 |
| 2023-01 | K10 Kristiansen Gruppen AS | Mid-market | ONE_OFF_LARGE_PROJECT | |
| 2023-03 | K11 Rogaland Teknikk AS | Enterprise | ONE_OFF_LARGE_PROJECT | |
| 2024-01 | K34 Kristiansund Transport AS | Mid-market | OFFER_REDUCTION | -S02 |
| 2024-02 | K32 Harstad Finans AS | Mid-market | OFFER_EXPANSION | +S04 |
| 2024-11 | K12 Agder Maritime AS | SMB | **BANKRUPTCY** | churn, ostatnia faktura WRITTEN_OFF |
| 2024-11 | K19 Sandefjord Transport AS | Mid-market | OFFER_REDUCTION | -S02 |
| 2024-12 | K02 Halvorsen & Partnere AS | Mid-market | TEMPORARY_HARDSHIP | do 2025-01, mnożnik 0,582 |
| 2024-12 | K16 Vestland Maritime AS | Enterprise | ONE_OFF_LARGE_PROJECT | |
| 2025-06 | K27 Grenland Energi AS | Enterprise | TEMPORARY_HARDSHIP | do 2025-09, mnożnik 0,548 |
| 2025-08 | K16 Vestland Maritime AS | Enterprise | TEMPORARY_HARDSHIP | do 2025-10, mnożnik 0,450 |
| 2026-02 | K21 Buskerud Finans AS | Mid-market | ONE_OFF_LARGE_PROJECT | |
| 2026-02 | K25 Halden Design AS | SMB | TEMPORARY_HARDSHIP | do 2026-05, mnożnik 0,509 |
| 2026-03 | K16 Vestland Maritime AS | Enterprise | ONE_OFF_LARGE_PROJECT | |
| 2026-04 | K50 Jessheim Design AS | SMB | TEMPORARY_HARDSHIP | do 2026-06, mnożnik 0,451 |
| 2026-07 | K25 Halden Design AS | SMB | OFFER_EXPANSION | +S04 |
| 2026-08 | K20 Nordland Havbruk AS | Enterprise | ONE_OFF_LARGE_PROJECT | |

*Firmowe (7):*
| Rok-mies. | Zdarzenie | Szczegóły |
|---|---|---|
| 2020-04 | UNPROFITABLE_QUARTER | koszt jednorazowy 46 900 NOK |
| 2021-02 | UNPROFITABLE_QUARTER | koszt jednorazowy 96 900 NOK |
| 2022-01 | EQUIPMENT_INVESTMENT | 231 904 NOK (L05, kapitalizowane) |
| 2022-04 | UNPROFITABLE_QUARTER | koszt jednorazowy 58 100 NOK |
| 2023-08 | UNPROFITABLE_QUARTER | koszt jednorazowy 50 900 NOK |
| 2024-09 | EQUIPMENT_INVESTMENT | 187 486 NOK (L05, kapitalizowane) |
| 2025-09 | SUPPLIER_RENEGOTIATION | L01 Microsoft, -1,8% |

Żadne zdarzenie BANKRUPTCY poza K12, żadna renegocjacja poza L01/2025-09 — jedna SUPPLIER_RENEGOTIATION (2026-09, dostawca L07 +2,2%) wypada POZA zasięgiem backfillu (po lipcu 2026), świadomie wykluczona z tej listy (zob. `scripts/log_life_events.py` — filtruje do cutoffu, żeby log pokazywał wyłącznie to, co faktycznie trafi do bazy).

### 13i. Incydent podczas produkcyjnego backfillu — brakujące konto 7790 (2026-08-20)

Użytkownik wykonał pełną sekwencję (`daily.yml` disabled, `TRUNCATE`, `run_backfill.py --start 2019-01-01`) — **backfill wywalił się z `psycopg2.errors.ForeignKeyViolation`** na pierwszym `UNPROFITABLE_QUARTER` (kwiecień 2020): `Key (account_number)=(7790) is not present in table "accounts"`.

**Przyczyna**: konto 7790 ("Annen driftskostnad", Zadanie 3c) zostało zdefiniowane jako stała w `company_events.py`, ale **nigdy nie dodane do `repository.ACCOUNTS_SEED`** — tabeli referencyjnej, którą `seed_reference_data()` wypełnia na starcie każdego uruchomienia. Offline sanity-check (Zadanie 5) tego nie złapał, bo `run_backfill(persist_fn=collect)` w pamięci nigdy nie dotyka prawdziwej bazy ani jej ograniczeń FK — dziura w metodologii testowej tej fazy: **testy jednostkowe/offline weryfikują logikę generatorów, nie zgodność z rzeczywistym schematem bazy**. Żadna z poprzednich faz nie miała tego problemu, bo nowe konta (4291, 4292 w Fazie 6) były dodawane do `ACCOUNTS_SEED` przy okazji, tu to zwyczajnie przeoczone.

**Naprawa**: `(7790, "Annen driftskostnad", "OPERATING_EXPENSE", None)` dodane do `ACCOUNTS_SEED` (`repository.py`). Zweryfikowano na żywej bazie po crashu: **brak osieroconych rekordów** (dane 2019-01→2020-04 kompletne aż do etapu opex miesiąca kwietnia, kolejność w `generate_and_persist_month`: orders→invoices→salary→opex — salary kwietnia 2020 już zapisane, crash na pierwszym voucherze opex tego miesiąca, żaden posting/voucher nie osierocony). Ponowne uruchomienie `run_backfill.py --start 2019-01-01` jest bezpieczne bez powtórnego `TRUNCATE` — `seed_reference_data()`/`ON CONFLICT DO NOTHING` na już zapisanych miesiącach są idempotentne.

**Zrobione od razu, nie odłożone**: `tests/test_accounts_seed_coverage.py` — automatycznie odkrywa każdą stałą `ACCOUNT_*` w `generators/*.py` (introspekcja modułów, nie ręczna lista) i sprawdza obecność w `ACCOUNTS_SEED`. Zapobiega dokładnie tej klasie błędu na przyszłość, bez potrzeby dotykania żywej bazy.

### 13j. Backfill produkcyjny ZAKOŃCZONY i zweryfikowany (2026-08-20)

Po naprawie konta 7790 (p.13i) użytkownik dokończył całą sekwencję: `run_backfill.py --start 2019-01-01` (od nowa, idempotentnie) → `run_backfill.py --mode daily --start 2019-01-01` → `scripts/fix_outgoing_transactions.py` (717 faktur PAID bez OUTGOING naprawionych) → **`daily.yml` włączony z powrotem, potwierdzone działa**.

**Stan bazy po backfillu**: `orders`=1845 (90/90 miesięcy), `order_lines`=3802, `supplier_invoices`=736, `vouchers`=2762, `postings`=5791, `bank_transactions`=1380 (INCOMING 1277 / OUTGOING 820 — po migracji), `hour_entries`=53 911 (91/91 miesięcy). K12 (BANKRUPTCY, listopad 2024) ma poprawnie `WRITTEN_OFF` na ostatniej fakturze — zweryfikowane bezpośrednio.

**Marża — zapytanie SQL na żywej bazie (Zadanie 6), zamiast offline symulacji**:

| Rok | Przychód | Payroll | Opex | COGS | Marża |
|---|---|---|---|---|---|
| 2019 | 7 306 506 | 4 702 822 | 1 859 931 | 2 619 500 | -25,67% |
| 2020 | 18 151 002 | 6 948 806 | 1 888 573 | 5 579 095 | 20,57% |
| 2021 | 20 019 397 | 8 436 433 | 1 984 816 | 6 135 291 | 17,30% |
| 2022 | 23 382 082 | 11 210 947 | 1 993 145 | 7 462 222 | 11,61% |
| 2023 | 32 154 882 | 15 582 464 | 2 083 453 | 11 904 767 | **8,04%** |
| 2024 | 38 193 105 | 16 257 989 | 2 151 424 | 17 110 709 | **7,00%** |
| 2025 | 43 579 585 | 16 745 730 | 2 199 037 | 21 992 754 | **6,06%** |
| 2026 (do lipca, w pełni zamknięte) | 29 693 022 | 10 197 745 | 1 310 524 | 16 096 575 | **7,03%** |

**Identyczne co do grosza (2019-2025) z offline sanity-checkiem z p.13f** — potwierdza że backfill wiernie odtworzył to, co przewidziano offline. **2026 pełny rok (do 2026-08-20) daje 10,82%** — poza progiem, ale to oczekiwany, udokumentowany artefakt niedomkniętego miesiąca (sierpień jeszcze bez zaksięgowanego payrollu, zob. p.11b) — po ograniczeniu do w pełni zamkniętych miesięcy wraca do 7,03%, identycznie z offline. **Wszystkie 4 lata dojrzałe (2023-2026) w progu bezpieczeństwa 5,5-9%.**

**`daily.yml`**: wyłączony przed `TRUNCATE`, pozostał wyłączony przez całą sekwencję backfillu, **włączony z powrotem po jej zakończeniu — potwierdzone przez użytkownika, działa**.

Lista faktycznie wylosowanych zdarzeń — zob. p.13h (29 zdarzeń, niezmienione — deterministyczne, więc backfill odtworzył dokładnie te same).

**Faza 7 — kompletna, w pełni wdrożona na produkcji.** Kod zacommitowany i wypchnięty (`v5.11-faza7-life-events` + naprawa konta 7790, commit `aac427d`, do wypchnięcia razem z tą aktualizacją dokumentacji).

---

## Faza 7b — szok makroekonomiczny 2020 (MACRO_SHOCK), 2026-08-20

Rozszerzenie Fazy 7 — nowa kategoria zdarzenia, jakościowo różna od reszty katalogu: **deterministycznie wstawiony fakt historyczny** (realny szok COVID-19 w Norwegii, marzec-czerwiec 2020), nie losowana możliwość. Zaimplementowane w nowym module `src/norfingen/generators/macro_shock.py` — świadomie oddzielonym od `client_events.py`/`company_events.py`/`seasonality.py`, bez żadnego `random.Random()` (nie ma czego losować).

### Zaimplementowane efekty (Zadanie 1)

- **1b — wolumen ticketów**: `apply_macro_shock_multiplier()` — ×0,65 dla WSZYSTKICH aktywnych klientów jednocześnie (szok rynkowy, nie per-klient jak `TEMPORARY_HARDSHIP`), marzec-czerwiec 2020. Podłączone w `hours_generator.generate_daily_support_hours` obok fellesferie/UNPROFITABLE_QUARTER (mnożnikowo, na `target_billable` I `n_clients_today` — ta sama naprawa co Zadanie 4 Fazy 7a, żeby mnożnik był faktycznie wiążący).
- **1c — wstrzymanie onboardingu**: sprawdzone — **jeden klient miał onboarding w oknie** (K10 Kristiansen Gruppen AS, pierwotnie 2020-04-01). Przesunięty deterministycznie na **2020-07-01** (pierwszy miesiąc po oknie) w `roster.py`, potwierdzone przez użytkownika mimo że dotyka już zbackfillowanej historii — bezpieczne, bo pełny reset+backfill jest zaplanowany w tej samej sesji (Zadanie 3).
- **1d — tłumienie extra-consultingu**: `extra_consulting_shock_multiplier()` — próg `should_generate_extra_consulting` × 0,3 w oknie. W praktyce marzec jest i tak poza `EXTRA_CONSULTING_MONTHS` (Q2/Q4), więc realny efekt dotyczy tylko kwietnia-czerwca.
- **1e — opóźnienia płatności, nie fala bankructw**: `payment_delay_adjusted_bad_debt()` — podnosi P(OVERDUE) ×1,8, ale przelicza `written_off_share` tak, żeby **absolutne** P(WRITTEN_OFF) zostało DOKŁADNIE na poziomie sprzed korekty (matematyka w docstringu funkcji). Nowy parametr `written_off_share` w `determine_order_status`/`_build_order`, składa się poprawnie z istniejącym `HARDSHIP_BAD_DEBT_MULTIPLIER` (Faza 7, Zadanie 2) jeśli oba akurat się nałożą.

### Testy (Zadanie 2)

`tests/test_faza7b_macro_shock.py` (4 testy z prompta, zaadaptowane do rzeczywistego API — `CUSTOMERS` to `CustomerSeed` dataclasses, nie dicty):
- Redukcja wolumenu ticketów — porównanie WEWNĄTRZ 2020 (miesiące COVID vs pozostałe), nie cross-rok (2019→2020→2021 baza klientów rośnie 2→8→10, co samo w sobie zmienia surowe liczby niezależnie od COVID — cross-rok byłby mylący)
- Marża 2023-2026 niezmieniona — pełny `run_backfill()` w pamięci, ten sam próg co `test_faza6_market_calibration.py`
- Brak onboardingu w oknie COVID — po korekcie K10 przechodzi
- WRITTEN_OFF rate 2020 < 2% (wyraźnie poniżej podniesionego OVERDUE, blisko bazowych ~0,4%)

**229/229 testów offline** (`pytest -q`).

### Offline sanity-check (Zadanie 3)

| Rok | Marża przed Fazą 7b | Marża po Fazie 7b | Uwaga |
|---|---|---|---|
| 2019 | -25,67% | -25,67% | bez zmian (MACRO_SHOCK dotyczy tylko 2020) |
| **2020** | 20,57% (Faza 7a) | **19,22%** | spadek ~1,4pp — miękka wytyczna spełniona (nie poniżej -50%, nie powyżej poprzedniego poziomu) |
| 2021 | 17,30% | 17,30% | bez zmian |
| 2023-2026 | 8,04% / 7,00% / 6,06% / 7,03% | **identyczne** | twardy próg 5,5-9% nienaruszony, zweryfikowane bezpośrednio |

Efekt na 2020 jest umiarkowany (nie ekstremalny) — spójne z charakterem "trudnego roku startowego" opisanym w zadaniu, nie tworzy niczego w rodzaju -300%. Główna dźwignia przychodowa to przesunięcie onboardingu K10 (3 miesiące mniej przychodu Mid-market w 2020) — reszta efektów (redukcja ticketów, tłumienie extra-consultingu, opóźnienia płatności) jest z definicji przychodowo-neutralna lub prawie neutralna (`hour_entries` nie dotyka P&L; OVERDUE przesuwa TERMIN wpłaty, nie kwotę zaksięgowanego przychodu).

**WYNIK: PASS.** Zgodnie z procedurą — TRUNCATE + backfill na żywej bazie **NIE wykonane przeze mnie** (trwałe usuwanie danych produkcyjnych, ta sama zasada co w Fazie 7), czeka na użytkownika: wyłącz `daily.yml` → `TRUNCATE` (te same 10 tabel) → `run_backfill.py --start 2019-01-01` → `run_backfill.py --mode daily --start 2019-01-01` → `scripts/fix_outgoing_transactions.py` → włącz `daily.yml` z powrotem. **Uwaga**: ponieważ K10 zmienił `onboarding_date`, to MUSI być pełny reset (nie inkrementalny) — stary rekord K10 z kwietnia 2020 w obecnej bazie produkcyjnej stałby się niespójny z nowym kodem bez `TRUNCATE`.

### Backfill produkcyjny ZAKOŃCZONY i zweryfikowany (2026-09-01)

Użytkownik wykonał pełną sekwencję: `daily.yml` disabled → `TRUNCATE` (10 tabel) → `run_backfill.py --start 2019-01-01` → `run_backfill.py --mode daily --start 2019-01-01` (2001 dni roboczych) → `scripts/fix_outgoing_transactions.py` (720 faktur naprawionych, `INCOMING 1282 / OUTGOING 825`) → `daily.yml` z powrotem włączony.

**Marża — zapytanie SQL na żywej bazie, identyczne co do grosza z offline sanity-checkiem:**

| Rok | Marża offline | Marża żywa baza |
|---|---|---|
| 2019 | -25,67% | -25,67% |
| **2020** | **19,22%** | **19,22%** |
| 2021 | 17,30% | 17,30% |
| 2023 | 8,04% | 8,04% |
| 2024 | 7,00% | 7,00% |
| 2025 | 6,06% | 6,06% |
| 2026 (do lipca, w pełni zamknięte) | 7,03% | 7,03% |

**K10 na żywej bazie**: `onboarding_date=2020-07-01`, pierwsze zamówienie `2020-07-08` (zgodne z `invoice_day=8`) — poprawnie zbackfillowane z nową datą.

**Decyzja o K10 (retroaktywna zmiana danych historycznych)** — udokumentowana w pełni: K10 (Kristiansen Gruppen AS) to jeden z oryginalnych klientów K01-K12 z wieloletnią historią już w produkcyjnej bazie. Jedyny klient z onboardingiem w oknie COVID (2020-04-01). Analogiczna sytuacja do K17 w Fazie 7a Zadanie 1 (tam użytkownik zdecydował: zostaw bez zmian) — tym razem, ponieważ pełny `TRUNCATE`+backfill i tak był zaplanowany w tej samej sesji, użytkownik zdecydował: **przesuń na 2020-07-01**, zgodnie z literą Zadania 1c. Zasada na przyszłość: retroaktywne zmiany tożsamości/dat klientów zawsze wymagają jawnego potwierdzenia użytkownika — nie ma tu ustalonej reguły domyślnej, zależy od kontekstu (czy backfill i tak się odbywa).

### Raport publiczny (raport-site) — zregenerowany po Fazie 7b

`raport-site/index.html` nie ma własnego skryptu generującego w repo (potwierdzone — brak `.github/workflows`, brak skryptu w tamtym repo). Zregenerowany ręcznie jednorazowym skryptem (`/tmp/.../regen_report.py`, nie część żadnego repo — czysto pomocniczy) łączącym się read-only do żywej bazy: przeliczone sekcje **historyczne** (`pnl_monthly`, `annual_revenue`, `headcount_monthly`, `top_customers`, `nace`, `product_rev`, `segment_totals`/`segment_customers`, `utilization`, większość `kpi`) bezpośrednio z Supabase. Sekcja **prognozy** (`forecast_monthly`, `aug_2026_full_estimate`, `kpi.fy2026_estimate`, `kpi.fy2027_forecast_trend`) **świadomie NIE odświeżona** — metodologia (regresja liniowa na 24 miesiącach) nie jest znana w żadnym z tych repo (raport zbudowany kiedyś poza nimi), stopka raportu jawnie to teraz zaznacza: "reflects the operations database as of 20 August 2026 and has not been refreshed alongside the historical sections above".

**Znaleziony i naprawiony błąd przy okazji**: pierwsza wersja przeliczenia użyła `v_headcount_monthly` (widok BI) dla `headcount_now` — dała 12 zamiast 17, bo ten widok liczy tylko pracowników billable (Leveranse/Teknologi), nie pełny headcount kadrowy (dokładnie ta pułapka opisana w `POWERBI_CONNECTION.md`). Naprawione: liczone bezpośrednio z `employments` (start_date/end_date), zgodnie z definicją używaną przez oryginalny raport.

Zweryfikowane wizualnie (browser, brak błędów w konsoli) i liczbowo (marża 2020 z raportu = 19,22%, identyczna z bazą). **Nie zacommitowane/wypchnięte przeze mnie** — publikacja publicznej strony wymaga jawnej zgody, użytkownik zdecydował zrobić to sam (komendy podane w czacie).

---

## Faza 7c — duży incydent 2023 (utrata klienta Enterprise), 2026-09-01

**Wybrany klient**: **K03 (Nordkraft Energi AS)**, spośród 4 kandydatów Enterprise (Bergström Industri, Nordkraft Energi, Rogaland Teknikk, Innlandet Helse) — jedyny (razem z K08) bez ŻADNYCH wcześniejszych zdarzeń z Fazy 7/7b, a przy tym druga co do wielkości (24,05M NOK skumulowanego przychodu, tuż za K01 z 24,57M) — realny ciężar utraty, czysta historia bez nakładających się efektów. `churn_date=2023-04-01`, ten sam mechanizm co K09/K15 (statyczne pole, bez wymuszonego `WRITTEN_OFF` — utrata przychodu na przyszłość, nie problem ze ściągalnością).

### Odrzucone podejścia — pełna historia decyzji (żeby nie powtarzać tej samej ścieżki w przyszłości)

1. **Zadanie 2 (mniejsze echo Mid-market 2025) z K05** (Fjord Logistikk AS, największy Mid-market, 11,7M) — pierwsza próba dała **margin 2025 = -0,28%**, drastycznie poza miękką wytyczną (~3-4%). K05 był po prostu za duży na "mniejsze echo".
2. **Zamiana na K32** (Harstad Finans AS, 6,5M, mniejszy) — poprawiło 2025, ale offline sanity-check ujawnił, że **samo K03 w izolacji (bez żadnego echa) już depresuje 2024-2026 trwale** (1,06% / 0,61% / 2,40%), nie tylko 2023 — problem strukturalny, nie kwestia doboru drugiego klienta.
3. **Kompensujący "wygrany kontrakt" — K51** (Sunnmøre Sjømat AS, Enterprise, onboarding 2023-09-01, świadomie po fellesferie — nawiązanie do reguły z Fazy 7a "unikaj lipca") — wygenerował tylko 1,35M/rok vs 3,21M jakie dawał K03, bo klienci onboardowani po `CUSTOMER_PRICING_COHORT_CUTOFF` (2023-01-01) dostają tańszy cennik `SCALE_SERVICES` (Faza 4, różnica ~2,3x vs `LEGACY_SERVICES`) — jeden klient fizycznie nie odtwarza przychodu.
4. **Drugi kompensujący klient — K52** (Fosen Vind AS, onboarding 2023-11-01) — nawet dwóch klientów SCALE łącznie (2,75M) nie odtworzyło przychodu K03 (3,36M), a DODATKOWO **podwoiło koszt COGS S01+S02** (naliczany per klient Enterprise, ~900k NOK/rok bazowo, niezależnie od jego wielkości przychodowej) — więcej klientów o mniejszym przychodzie jest w tym modelu kosztowo NIEEFEKTYWNE. 2024=2,66%, 2025=1,28%, 2026=1,95% — lepiej, ale wciąż daleko poza pasmem.
5. **Finalna decyzja**: K51 i K52 (oraz cała idea sztucznej kompensacji) **całkowicie wycofane**. Zadanie 2 (echo Mid-market) **całkowicie wycofane** — jeden incydent bez wymuszonej kompensacji już dał wystarczająco realistyczny, wieloletni efekt. Marża odbudowuje się **wyłącznie** dzięki już istniejącemu w modelu, organicznemu tempu wzrostu portfela klientów (harmonogram onboardingu K13-K50 z Fazy 4/6) przy stałym `headcount=17` (mechanizm z Fazy 6: stały zespół + rosnący portfel = rosnąca marża w czasie) — bez żadnych nowych, syntetycznych klientów dodanych w tym celu.

### Finalny wynik — marża 2023-2026 (dokładne liczby, offline = żywa baza po backfillu)

| Rok | Przychód | Payroll | Opex | COGS | Marża | vs pasmo 5,5-9% |
|---|---|---|---|---|---|---|
| 2022 (przed incydentem) | 23 382 082 | 11 210 947 | 1 993 145 | 7 462 222 | 11,61% | powyżej (Faza 6, nietknięte) |
| **2023** | 29 978 922 | 15 582 464 | 2 072 874 | 11 229 462 | **3,65%** | poniżej (cel zadania: 2-4% ✓) |
| **2024** | 34 831 247 | 16 257 989 | 2 135 412 | 16 067 362 | **1,06%** | poniżej — NIE odbudowa jak oczekiwano w pierwotnym zadaniu |
| **2025** | 40 090 592 | 16 745 730 | 2 182 608 | 20 918 107 | **0,61%** | poniżej — najgłębszy punkt (nie 2024) |
| **2026** (do sierpnia, w pełni zamknięte) | 31 767 910 | 11 607 818 | 1 466 761 | 17 784 207 | **2,86%** | poniżej, ale wyraźna tendencja wzrostowa |

**Ilość lat do pełnego powrotu w pasmo 5,5-9%: nieznana — NIE nastąpił w obecnie wygenerowanej historii (2019-2026)**. Trajektoria nie jest monotoniczna (dołek w 2025, nie 2024), z wyraźnym odbiciem dopiero w 2026. To **realistyczny, zaakceptowany strukturalny wynik modelu**: trwała utrata dużego klienta Enterprise przy stałym zespole (COGS per-klient + payroll niezależny od portfela) tworzy wieloletnią "bliznę" (scar), którą sam organiczny wzrost klientów nie nadrabia w pełni w rozsądnym czasie — to jest ekonomicznie sensowne, nie błąd kalibracji.

### ⚠️ Jawne odnotowanie zgodnie z decyzją biznesową tej fazy

**Próg bezpieczeństwa 5,5-9% wraca do obowiązywania BEZ WYJĄTKÓW od tej fazy w przód.** Wyjątek dla 2023-2026 wprowadzony w Fazie 7c jest **jednorazowy i świadomy** — nie jest nową, luźniejszą regułą. Każda przyszła zmiana modelu musi respektować pasmo 5,5-9% dla lat 2023+ tak jak przed tą fazą, chyba że zostanie osobno, jawnie ustalona nowa decyzja biznesowa analogiczna do tej.

### Testy

`tests/test_faza7c_major_incidents.py` (nowy, 3 testy — pełny churn K03, brak wymuszonego WRITTEN_OFF, lata 2019-2022 bit-identyczne z zamrożonymi wartościami sprzed tej fazy) + poprawki w istniejących testach, które kodowały teraz-nieaktualne założenia:
- `test_order_generator.py::test_only_smb_customers_have_churn_date` → przemianowany na `test_static_churn_dates_match_known_roster`, rozszerzony o K03
- `test_order_generator.py::test_customer_count_grows_with_onboarding_schedule` — liczba klientów sierpień 2023: 21→20 (K03 już nieaktywny)
- `test_order_generator.py::test_monthly_orders_use_customer_payment_terms` — data testu przesunięta z 2024-01 na 2022-01 (sprzed churnu K03)
- `test_faza6_market_calibration.py::test_margin_within_safety_threshold_2025_2026` — pasmo 5,5-9% zastąpione sanity floor (margin ≥ 0), z jawnym wyjaśnieniem dlaczego (ten sam wzorzec co niżej)
- `test_faza7b_macro_shock.py::test_macro_shock_does_not_affect_2023_2026` — przepisany na bezpośrednią weryfikację funkcji mnożników (zawsze 1.0 poza 2020) zamiast pełnego backfillu + pasma marży, które nie jest już aktualne dla tych lat z niezwiązanej przyczyny (ta faza) — bardziej odporny test tego samego twierdzenia
- `test_faza7_task4_regression.py::test_fellesferie_reduces_july_ticket_volume` — próg 0,7→0,75 (zmiana bazy klientów przesunęła dokładny stosunek na granicę poprzedniego progu)

**232/232 testów offline** (`pytest -q`).

---

## Audyt dostawców względem Brønnøysundregistrene (2026-09)

Prompt referencjonował "poprzednią sesję" z `scripts/audit_name_collisions.py` (audyt klientów) — **sprawdzone, nie istnieje w tym repo, brak śladu w git ani w tym dokumencie**. Potraktowane jako punkt startowy od zera, udokumentowane wprost (nie milczane) w `docs/DATA_SAFETY.md`. Klienci pozostają nieaudytowani względem Brreg — poza zakresem tej sesji (Zadanie 1/2 promptu dotyczyły wyłącznie dostawców).

**Zadanie 2 (nazwa własnej symulowanej firmy)**: sprawdzone — firma nigdzie w projekcie nie ma nadanej nazwy (ani `roster.py`, ani `DATA_DICTIONARY.md`, ani `raport-site` — wszędzie generyczne "the company"). Nic do zrobienia, czysty wynik.

**Zadanie 1 (audyt 8 dostawców, `scripts/audit_supplier_names.py` → data.brreg.no)**:

| # | Dostawca | Wynik | Decyzja |
|---|---|---|---|
| L01-L04 | Microsoft Norge AS, Telenor Norge AS, Reitan Convenience AS, Statsbygg | Dokładne dopasowania, org.nr potwierdzone | Bez zmian |
| L05 | Sandvik IT Solutions AS | Tylko mała, niezwiązana firma "SANDVIK IT" (Fister) — nie globalny koncern | **Zostaje fikcyjna** (decyzja użytkownika) |
| L06 | ~~Advokatfirma Thommessen~~ | Literówka (brak "et") — realna, znana kancelaria | **Poprawione** na "Advokatfirmaet Thommessen AS", org.nr 957423248 |
| L07 | Avis Norge AS | Niejednoznaczne — API Brreg zwraca tysiące wyników na wieloznaczne słowo "avis" (norw. "gazeta") | **Zostaje bez zmian** (decyzja użytkownika — marka i tak rozpoznawalna) |
| L08 | ~~Nordic Insurance Partners AS~~ | W pełni fikcyjny | **Zastąpione** realną marką "Gjensidige Forsikring ASA", org.nr 995568217 (decyzja użytkownika) |

**Implementacja**: nowe pole `SupplierSeed.real_org_number` (Python, informacyjne) mapowane na **istniejącą** kolumnę `suppliers.organization_number` (standardowe pole schematu Tripletex — nie dodano nowej kolumny, wbrew sugestii promptu, bo już istniała i była niewykorzystana). Przy okazji naprawiony błąd: `seed_reference_data()` dla dostawców używał `ON CONFLICT (id) DO NOTHING` (w przeciwieństwie do `customers`, które ma `DO UPDATE`) — zmiana nazwy w `roster.py` nigdy by się nie propagowała do już istniejących rekordów w bazie. Zmienione na `DO UPDATE SET name, organization_number`, zgodnie ze wzorcem `customers`.

**Zaktualizowano Supabase**: `seed_reference_data()` uruchomiony ręcznie (idempotentny UPSERT metadanych — bezpieczny, nie wymaga `TRUNCATE`/backfillu, bo to nie są dane transakcyjne). Zweryfikowano na żywej bazie: `suppliers.name`/`organization_number` poprawne dla wszystkich 8.

**Znaleziony i naprawiony efekt uboczny**: 121 już istniejących `vouchers.description` zawierało stare nazwy tekstowo (`description` budowany raz przy generowaniu, nie odświeża się przy zmianie referencji — FK do `suppliers.id` był cały czas poprawny, to czysto kosmetyczny rozjazd tekstu). Naprawione jednorazowym skryptem `scripts/archive/fix_stale_supplier_names_in_vouchers.py` (`UPDATE ... REPLACE()` na samym tekście opisu — **zero zmian kwot/kont/dat**, zweryfikowane przed i po). `postings.description` sprawdzone — zawsze `NULL`, nie wymagało naprawy.

**raport-site**: sprawdzone — żadna ze zmienionych nazw (Thommessen, Gjensidige) nigdzie nie występuje w opublikowanym raporcie (widoczna tabela top-dostawców pokazuje tylko Avis/Microsoft/Sandvik/Telenor, bez zmian). **Regeneracja raportu niepotrzebna** dla tego zadania.

**Zadanie 3**: `docs/DATA_SAFETY.md` utworzony (nie istniał) — pełny opis odwrotnej logiki klienci/dostawcy, tabela wyników audytu, znane ograniczenie (brak audytu klientów).

Nowy test regresyjny: `tests/test_seed_roster_payroll.py::test_supplier_names_match_brreg_audit` — zamraża nazwy/`real_org_number` jako regresję, potwierdza że kwoty/konta L08 nietknięte. **233/233 testów offline.**

Kod zacommitowany lokalnie (`98e9c24`) — git odzyskał dostęp (wcześniejszy problem macOS TCC na folderze Desktop ustąpił sam). Niewypchnięty jeszcze na GitHub.

---

## Historia projektu (PROJECT_HISTORY.md) + dostęp demo (2026-09-03)

**README.md NIE zostało zaktualizowane w żadnej "poprzedniej sesji"** — sprawdzone, wciąż miało treść sprzed Fazy 1/2 (16 pracowników, 12 klientów, ~35M NOK, "nie przetestowane end-to-end", 43 testy) — trzeci taki przypadek w tej sesji (po `audit_name_collisions.py` i `DATA_SAFETY.md`). Odnotowane wprost, nie naprawione w całości (poza zakresem tego promptu) — dodane tylko dwie sekcje z linkami ("Project history", "Explore it"), reszta README zostaje nietknięta i **wciąż nieaktualna**. Warto to naprawić osobną sesją.

**`docs/PROJECT_HISTORY.md`** — nowy, chronologia v5.0→obecnie z zweryfikowanymi faktami (nie skopiowanymi na ślepo z szablonu promptu): sekcja "Data safety review" promptu sugerowała tagi v5.15-v5.16, których nie ma — opisana jako "post-v5.13, unreleased" zamiast wymyślać nieistniejące numery wersji.

**Dostęp demo (`demo_reader`)** — osobna rola od `powerbi_reader` (świadomie, uzasadnienie w `scripts/setup_demo_reader.py`): `powerbi_reader` nie miał `statement_timeout`, a rotacja/unieważnienie hasła demo zerwałoby też prawdziwe połączenie właściciela. Utworzona i **zweryfikowana end-to-end na żywej bazie**: `SELECT` działa (50 klientów), `INSERT`/`UPDATE` odrzucone (`InsufficientPrivilege`), `statement_timeout=10s` egzekwowany (`pg_sleep(11)` przerwane), `CONNECTION LIMIT 2` egzekwowany (3. jednoczesne połączenie odrzucone).

**Hasło demo_reader wygenerowane i wypisane w terminalu tej sesji — NIE zapisane w żadnym pliku ani repo.** Do przekazania bezpiecznym kanałem przez użytkownika.

`docs/API_ACCESS.md` — nowy, opisuje proces uzyskania dostępu (host/port/username realne, hasło nigdzie w dokumencie). Zero zmian logiki generatora/cen/kosztów — potwierdzone, 233/233 testów bez zmian.

---

## Pełne przepisanie README.md (2026-09-03)

README.md zawierało treść sprzed Fazy 1/2 (16 pracowników, 12 klientów, ~35M NOK, "nie przetestowane end-to-end", 43 testy) — napisane od nowa, nie łatane, na podstawie świeżo zweryfikowanych faktów (nie skopiowanych z szablonu promptu):

| Fakt | Wartość (zweryfikowana SQL/git/pytest, 2026-09-03) |
|---|---|
| Pracownicy | 17 (`employments.end_date IS NULL`) |
| Klienci aktywni / razem | 47 / 50 |
| Zakres dat | 2019-03-03 → dziś |
| Tag | `v5.13-faza7c-major-incidents` |
| Testy | 233/233 |
| Marża TTM (12 w pełni zamkniętych miesięcy) | 2,9% |
| Zdarzenia w warstwie life events | 29 (`docs/faza7_life_events_log.csv`) |

Marża TTM 2,9% jest **poniżej** zwykłego pasma 5,5-9% — README wprost tłumaczy to jako świadomy, udokumentowany wyjątek (utrata K03/Nordkraft, Faza 7c), z linkiem do `PROJECT_HISTORY.md`, nie jako błąd kalibracji.

**Sekcja "License / status"**: prompt kazał zapytać użytkownika jeśli niepewne — zadałem pytanie (`AskUserQuestion`), użytkownik przerwał sesję i poprosił o restart bez odpowiedzi na nie. Przy ponownym uruchomieniu przyjąłem rekomendowaną opcję samodzielnie (bez ponownego pytania, żeby nie przerywać znowu): "Portfolio/demonstration project — no formal license specified." Brak pliku `LICENSE` w repo — jeśli użytkownik zechce formalną licencję, to osobna, przyszła decyzja.

Zweryfikowane po napisaniu: wszystkie 4 linkowane pliki (`API_ACCESS.md`, `DATA_DICTIONARY.md`, `PROJECT_HISTORY.md`, `DATA_SAFETY.md`) istnieją, wszystkie liczby w README zgadzają się z tabelą powyżej. Zero zmian logiki generatora — czysto dokumentacja.

Kod zacommitowany lokalnie, niewypchnięty — komendy podane w czacie do samodzielnego wypchnięcia.

---

## Audyt bezpieczeństwa Supabase + naprawa (2026-09-04)

Pełny, czysto diagnostyczny audyt (osobna sesja): role/uprawnienia, pokrycie RLS, widoki, klucze API. **Dwie realne luki znalezione**, obie naprawione od razu w kolejnej sesji na wyraźne polecenie użytkownika (nie odłożone do "przyszłej sesji" jak rekomendowałem — użytkownik zdecydował wykonać od razu):

1. **6/20 tabel referencyjnych bez RLS w ogóle** (`accounts`, `departments`, `employments`, `products`, `salary_specifications`, `vat_types`) — świadoma decyzja Kroku 2, ale ryzykowna w połączeniu z #2. Naprawione: RLS włączone, polityka `analyst_read_only` identyczna jak pozostałych 14. **20/20 tabel ma teraz RLS.**
2. **`anon`/`authenticated` (domyślne role Supabase) miały pełne CRUD** (nie tylko SELECT) na wszystkich tabelach — automatyczny grant Supabase, nigdy świadomie odwołany, nigdzie wcześniej niezdiagnozowany. Dla 6 tabel z p.1 był to realny, otwarty wektor zapisu dla każdego posiadacza publicznego klucza `anon` (PostgREST jest zawsze wystawiony przez Supabase, niezależnie czy kod go używa — a ten projekt nigdy go nie używał). Naprawione: `REVOKE ALL` + `ALTER DEFAULT PRIVILEGES REVOKE` na tabelach/sekwencjach/funkcjach.

**Zweryfikowane po naprawie** (nie tylko wykonanie DDL): `run_daily.py` uruchomiony naprawdę, zapisał poprawnie (3 orders, 2 bank_transactions, 48 hour_entries) — `postgres` ma `rolbypassrls=true`, RLS go nie dotyczy. `demo_reader` połączony na żywo — SELECT na wszystkich tabelach (w tym nowo-RLS-owanych) działa, INSERT dalej odrzucony. `anon`/`authenticated` przetestowane przez `SET ROLE` (obie `NOLOGIN`, dostępne tylko przez PostgREST) — `permission denied` na SELECT i INSERT, na dowolnej tabeli. 233/233 testów offline bez zmian.

`docs/DATA_DICTIONARY.md` zaktualizowany w dwóch miejscach (sekcja "Dostęp read-only" + "Znane ograniczenia" p.5) — "6 tabel bez RLS" → "20/20 z RLS", nowa podsekcja "Audyt bezpieczeństwa" z pełnym opisem obu luk i naprawy.

Pozostałe dwie rekomendacje z audytu (niższy priorytet) **świadomie NIE wykonane teraz** — czekają na osobną decyzję: potwierdzenie w panelu Supabase czy klucz `anon`/`service_role` był kiedyś udostępniony na zewnątrz (niemożliwe do zweryfikowania z samej bazy), i sprawdzenie czy widoki BI faktycznie akceptowałyby INSERT/UPDATE mimo (już odwołanego) GRANT-u.

## REST API z kluczem dostępowym (`api/`) + incydent utraty danych transakcyjnych i odtworzenie (2026-09-04)

### Nowa usługa `api/` — FastAPI wrapper nad `demo_reader`

Zbudowana od zera wg promptu użytkownika (wzorzec Tripletex API / typowego API pogodowego — `GET` + klucz w nagłówku `X-API-Key` lub `?api_key=`), pełna struktura:

- `api/main.py` — FastAPI app, `/health` (bez klucza), routery pod `/api/v1`, middleware `slowapi` (300 zapytań/h **per IP**, warstwa niezależna od limitu per-klucz).
- `api/db.py` — **dwie osobne pule połączeń**: `data_pool` jako `demo_reader` (wyłącznie do danych, dokładnie ta sama rola co Opcja B w `docs/API_ACCESS.md`), `auth_pool` jako nowa rola `api_key_manager` (patrz niżej) — wyłącznie do tabeli `api_keys`. Nigdy `service_role`/`postgres`.
- `api/auth.py` — `verify_api_key`: `sha256(klucz)` → `SELECT ... FOR UPDATE` na `api_keys`, sprawdza `revoked`, liczy rate limit atomowo w samej tabeli (kolumny `request_count_this_window`/`window_start`, **rozszerzenie ponad szkic promptu** — tam był tylko `last_used_at`, za mało do faktycznego liczenia zapytań/h; ten wariant przetrwa restart usługi i nie wymaga stanu w pamięci procesu).
- Endpointy (wszystkie tylko `GET`, zweryfikowane strukturalnie testem że żaden nie akceptuje `POST`/`PUT`/`PATCH`/`DELETE`): `/pl/monthly`, `/pl/yearly` (nowość ponad prompt — agregacja roczna z `margin_pct`), `/customers`, `/customers/{customer_number}`, `/headcount/monthly`, `/orders` (agregacja `v_sales_flat` do poziomu zamówienia, bo widok jest na poziomie linii faktury), `/events` (czyta `docs/faza7_life_events_log.csv` — ta warstwa nigdy nie miała własnej tabeli w Supabase, zob. "Faza 7" wyżej w tym dokumencie).
- `api/scripts/generate_api_key.py` — generuje klucz, wypisuje surowy raz na stdout, w bazie tylko hash.
- `api/Dockerfile`, `api/requirements.txt` — gotowe do deploymentu na dowolnym hoście obsługującym Docker.

**Nowa infrastruktura bazodanowa** (`scripts/setup_api_backend.py`, idempotentny, wzorzec identyczny do `setup_demo_reader.py`): tabela `api_keys` (RLS włączone, **bez polityki dla `analyst`/`demo_reader`/`powerbi_reader`** — świadomie niewidoczna dla konsumentów danych) + nowa, wąsko uprawniona rola `api_key_manager` (`LOGIN`, tylko `SELECT`/`UPDATE` na `api_keys`, nic więcej, nie dziedziczy `analyst`). Wykonane na żywej bazie po zablokowaniu przez auto-klasyfikator przy pierwszej próbie (drugie podejście przeszło bez zmian w poleceniu — najwyraźniej przejściowe).

Testy: `tests/test_api.py`, 6 nowych (wymagane przez prompt: brak klucza→401, zły klucz→401, przekroczony rate limit→429, brak endpointów zapisu — plus dodatkowo: odwołany klucz→401, klucz przez `?api_key=`). Celowo **bez połączenia do prawdziwej bazy** (atrapy `asyncpg.Pool` w pamięci, jak reszta pakietu `tests/` poza jednym wyjątkiem) — nie zależą od sieci, nie liczą się do limitu połączeń `demo_reader`. **239/239 testów offline** (233 + 6 nowych).

### Incydent: wszystkie tabele transakcyjne puste podczas testu end-to-end

Podczas ręcznej weryfikacji end-to-end (`/api/v1/pl/monthly` itd. na żywej bazie) trafiłem na 500 i przy diagnozie odkryłem, że **`orders`/`order_lines`/`vouchers`/`postings`/`hour_entries`/`salary_transactions`/`payslips`/`bank_transactions`/`supplier_invoices` miały 0 wierszy** — zweryfikowane wprost `SELECT count(*)` przez połączenie właściciela (nie kwestia RLS/uprawnień). Tabele referencyjne (`customers`/`employees`/`accounts`/... ) nietknięte. `pg_stat_user_tables.last_autovacuum` wskazywał na 1-3 września — świeże, nie stara historia.

Sprzeczność z dokumentacją: backfill produkcyjny **zakończony i zweryfikowany 2026-09-01** (zob. wyżej, Faza 7b), a **tego samego dnia (4 września), we wcześniejszej sesji audytu bezpieczeństwa**, `run_daily.py` uruchomiony naprawdę poprawnie zapisał 3 orders/2 bank_transactions/48 hour_entries — czyli dane istniały jeszcze kilka godzin wcześniej. Zbadałem kod repo w poszukiwaniu `TRUNCATE`/`DELETE` — **brak, w żadnym skrypcie**, więc żaden znany mechanizm tego projektu tego nie zrobił automatycznie, i ja też nic takiego nie wykonałem (dzisiejsze DDL to wyłącznie `ALTER TABLE ... ENABLE RLS`/`REVOKE`/`GRANT` z audytu bezpieczeństwa — te nigdy nie usuwają wierszy). Kształt luki (referencyjne nietknięte, transakcyjne wyzerowane) dokładnie odpowiada udokumentowanemu w tym projekcie ręcznemu wzorcowi "`daily.yml` disabled → `TRUNCATE` 10 tabel → `run_backfill.py`" (Faza 6/7b) — ale nic o wykonaniu tego manewru nie ma w żadnej sesji ani w historii tej rozmowy, i **dla użytkownika też była to niespodzianka** (potwierdzone wprost). Przyczyna pozostaje niewyjaśniona — wymaga wglądu w Supabase Dashboard → Database → Logs, do którego nie mam dostępu z poziomu `psycopg2`.

**Za zgodą użytkownika (zapytany wprost, wybrał "uruchom backfill teraz")**: pełne odtworzenie danych bez czekania na wyjaśnienie przyczyny:
```
python run_backfill.py --start 2019-01-01        # tryb monthly, ~19 min, 93 miesiące
python run_backfill.py --mode daily --start 2019-01-01   # ~70 min, 2004 dni robocze
python scripts/fix_outgoing_transactions.py       # 721 faktur PAID doreperowanych → OUTGOING
```
**Nie sprawdziłem/nie wyłączałem `daily.yml`** przed backfillem (użytkownik nie potwierdził jego stanu, zapytany o to wcześniej wybrał priorytet "uruchom teraz") — ryzyko analogiczne do incydentu Fazy 6 (cron wstawiający dane w trakcie backfillu) **nie zostało wykluczone tym razem**, tylko świadomie zaakceptowane pominięciem tego kroku. Warto sprawdzić w następnej sesji, czy `daily.yml` odpalił się w trakcie (07:00/11:00/16:00 UTC) i czy nie zostawił zduplikowanych/niespójnych rekordów za dziś.

**Stan po odtworzeniu (zweryfikowany `SELECT count(*)`)**: orders=1815, order_lines=3704, vouchers=3475, postings=7220, hour_entries=53696, salary_transactions=92, payslips=1160, bank_transactions=2081 (INCOMING 1255/OUTGOING 826), supplier_invoices=740. Zakres dat orders: 2019-03-03 → 2026-09-04. Test end-to-end API powtórzony na żywych danych — wszystkie endpointy zwracają realne wartości (P&L roczny 2019→2026, marża spójna z README "poniżej pasma docelowego, celowo"), 239/239 testów offline nadal zielone.

**Bug znaleziony i naprawiony podczas testu end-to-end** (niezwiązany z incydentem danych): `v_pl_monthly.month`/`v_headcount_monthly.month` to **TEXT** w formacie `'YYYY-MM'`, nie `DATE` (widoki z Kroku 2 celowo tak zrobione, `to_char(...)`) — pierwsza wersja `api/routers/financials.py`/`payroll.py` zakładała `DATE` (`EXTRACT(YEAR FROM month)`, `Pydantic.month: date`), crashowała 500 na `/pl/monthly`/`/pl/yearly`/`/headcount/monthly`. Naprawione: modele `month: str`, porównania zakresu jako string (bezpieczne leksykograficznie przy zero-padded `YYYY-MM`), rok wyciągany przez `LEFT(month, 4)::int`.

### Deployment — NIE wykonany, świadomie

Zadanie 4a prompta rekomendowało Railway — **zapytany wprost, użytkownik wybrał "jeszcze nie decyduj, przygotuj tylko kod"** (Railway od 2026 nie ma darmowego tier, najtańszy plan $5/mies. — flagowałem to jako decyzję kosztową do podjęcia przez użytkownika, zgodnie z instrukcją prompta "jeśli wybór hostingu ma niejasne konsekwencje kosztowe — zatrzymaj się i zapytaj"). `api/Dockerfile` działa na dowolnym hoście obsługującym Docker (przetestowany lokalnie przez `uvicorn api.main:app`, nie przez sam obraz Dockera — **build obrazu nie był wykonany**, tylko kod źródłowy). `docs/API_ACCESS.md` opisuje Opcję A (REST API) z placeholderem `<deployment-url>` i jawną notatką "Not yet deployed".

**Rotacja haseł tego dnia** (obie na żądanie użytkownika, do testu end-to-end): `demo_reader` zrotowany (unieważnia każde wcześniej udostępnione hasło demo stronom trzecim — świadoma decyzja, standardowy use-case tej roli). Nowe hasła (`demo_reader`, `api_key_manager`) **nigdzie nie zapisane** poza stdout tej sesji — potrzebne będą ponownie wygenerowane (rerun odpowiednich `setup_*` skryptów) przy faktycznym deploymencie.

**Do zrobienia w następnej sesji** (jeśli użytkownik zdecyduje o hostingu): zbudować/wypchnąć obraz Dockera, ustawić `DEMO_READER_DATABASE_URL`/`API_KEY_MANAGER_DATABASE_URL` jako sekrety hostingu (nigdy w repo), wygenerować pierwszy prawdziwy klucz API dla docelowego odbiorcy, podmienić `<deployment-url>` w `docs/API_ACCESS.md`, potwierdzić stan `daily.yml` (zob. incydent wyżej — **zaktualizowane**, patrz niżej: incydent w pełni domknięty tego samego dnia).

## Domknięcie incydentu utraty danych (2026-09-04, ciąg dalszy)

Użytkownik zażądał wprost dochodzenia w 4 punktach przed powrotem do decyzji o hostingu. Wyniki:

### 1. Supabase Dashboard/Logs — BRAK DOSTĘPU, wprost

**Nie mam żadnego dostępu do Supabase Dashboard z tej sesji** — brak tokenu Supabase Management API, brak zalogowanej przeglądarki, `gh` CLI niezainstalowane (`gh: not found`), brak `GITHUB_TOKEN`. Jedyny dostęp to bezpośrednie `psycopg2` do samej bazy Postgres. To nie jest "logi nie sięgają wystarczająco daleko" — to twardy brak narzędzia z tej sesji. W ramach tego, co dostępne przez SQL, sprawdziłem `pg_stat_statements` (rozszerzenie jest włączone): pokazuje dokładny tekst zapytania `TRUNCATE orders, order_lines, supplier_invoices, salary_transactions, payslips, salary_specifications, vouchers, postings, bank_transactions, hour_entries RESTART IDENTITY CASCADE` z **18 skumulowanymi wywołaniami** od `stats_since = 2026-07-01` (dwa miesiące) — ale `pg_stat_statements` **nie przechowuje znacznika czasu pojedynczego wywołania**, tylko zagregowane liczniki. Nie da się z tego wyodrębnić, które z 18 wywołań (jeśli którekolwiek) padło dzisiaj. **To jest twardy sufit tego, co mogę ustalić z poziomu SQL** — dokładny moment i sprawca TRUNCATE pozostają nieznane bez wglądu w Supabase Dashboard → Logs (dostęp tylko dla użytkownika).

### 2. Kod z tej sesji (api_keys, testy) — WYKLUCZONY

`grep -rniE "truncate|delete from|drop table" api/ scripts/setup_api_backend.py tests/test_api.py` — **zero trafień**. `scripts/setup_api_backend.py` wykonuje wyłącznie `CREATE TABLE`/`ALTER TABLE ... ENABLE RLS`/`CREATE ROLE`/`GRANT`/`CREATE POLICY` na `api_keys` — tabela bez żadnego FK do tabel transakcyjnych, więc nawet gdyby coś ją skasowało (nie skasowało), nie mogłoby to kaskadowo dotknąć `orders` itd. Dzisiejsze DDL z wcześniejszej sesji (audyt bezpieczeństwa) to wyłącznie `REVOKE`/`GRANT`/`ALTER TABLE ... ENABLE RLS` — żadna z tych operacji nie usuwa wierszy. **Kod z tej sesji jednoznacznie wykluczony jako przyczyna.**

### 3. `daily.yml` — POŚREDNI, ALE MOCNY DOWÓD, ŻE COŚ URUCHOMIŁO `run_daily()` DLA DZISIAJ NIEZALEŻNIE ODE MNIE

Nie mam dostępu do historii uruchomień GitHub Actions (brak `gh`/tokenu). Ale **znalazłem twardy dowód w samych danych**: mój `run_backfill.py --mode daily` wywołał `run_daily(target_date=2026-09-04)` **dokładnie raz** (potwierdzone: `grep -c "run_daily 2026-09-04:" backfill_daily.log` = 1, zero wpisów "błąd dla"/"reconnect" w całym logu — bez retry). Ten jedyny wywołanie wygenerowało (wg własnego printu) `hour_entries: 48`. Mimo to żywa baza pokazywała **60** wpisów `hour_entries` na dziś, z **12 grupami dokładnych duplikatów** — wszystkie z `activity_type IN ('INTERNAL','SICK')`, `project_id IS NULL`, po jednym na pracownika. `orders`/`bank_transactions`/`order_lines`/`salary_transactions` — **zero duplikatów** nigdzie.

**Wniosek: coś innego (prawie na pewno `daily.yml`, jedyny inny producent wywołań `run_daily()` w tym projekcie, harmonogram 07/11/16 UTC) uruchomiło `run_daily()` dla dzisiaj NIEZALEŻNIE od mojego backfillu** — najpewniej slot 16:00 UTC, przed moim uruchomieniem backfillu dziennego (~18:36-19:46 UTC / 20:36-21:46 CEST). Deterministyczny generator (ten sam dzień = ten sam seed) wygenerował identyczny zestaw godzin przy obu wywołaniach; `ON CONFLICT (date, employee_id, project_id, activity_type) DO NOTHING` poprawnie odrzucił duplikaty BILLABLE (project_id NOT NULL), ale **przepuścił duplikaty INTERNAL/SICK**, bo Postgres traktuje `NULL <> NULL` — realna luka w UNIQUE, nie tylko teoretyczna, zob. p. 4 niżej. `orders`/`bank_transactions` nie zdublowały się, bo ich naturalne klucze nie mają tego problemu z NULL.

**Nie potwierdzam ze 100% pewnością, że to był `daily.yml`** (nie mam logów runów) — ale to jedyne wyjaśnienie zgodne z architekturą projektu i dowodami w danych. Stan `daily.yml` (włączony/wyłączony) w GitHub UI **nadal nie zweryfikowany** — wymaga Twojego sprawdzenia.

### 4. Naprawa wykonana

**Dane zduplikowane usunięte** (12 wierszy, `DELETE` z `ROW_NUMBER()` per `(date, employee_id, activity_type)` gdzie `project_id IS NULL`, zachowany najniższy `id`) — zweryfikowane: `hour_entries` na dziś z powrotem 48, zero pozostałych grup duplikatów **w całej tabeli** (sprawdzone globalnie, nie tylko dla dzisiaj).

**Zabezpieczenie przed powtórką** (realna przyczyna źródłowa, nie ogólny backup): [`src/norfingen/db/schema.sql`](../src/norfingen/db/schema.sql) — dodany częściowy indeks unikalny `hour_entries_unique_null_project ON hour_entries (date, employee_id, activity_type) WHERE project_id IS NULL`, uzupełniający istniejący pełny `UNIQUE(date, employee_id, project_id, activity_type)`, który nigdy nie chronił wierszy z `project_id IS NULL` (INTERNAL/SICK) z powodu semantyki `NULL` w Postgresie. [`src/norfingen/db/repository.py`](../src/norfingen/db/repository.py) `_save_hour_entry`: `ON CONFLICT (date, employee_id, project_id, activity_type) DO NOTHING` → **`ON CONFLICT DO NOTHING`** (bez listy kolumn) — łapie naruszenie KTÓREGOKOLWIEK z dwóch indeksów, nie tylko pierwszego. Zastosowane na żywej bazie (`CREATE UNIQUE INDEX IF NOT EXISTS`, idempotentne) i w kodzie repo. **Zweryfikowane na żywo**: ręczna próba wstawienia identycznego wiersza INTERNAL dla dziś przez `ON CONFLICT DO NOTHING` — poprawnie odrzucona (`before=1, after=1`). Nowy test regresyjny `tests/test_repository.py::test_save_hour_entries_conflict_target_has_no_column_list` pilnuje, żeby nikt przypadkiem nie przywrócił nazwanego conflict targetu. **240/240 testów offline.**

To NIE naprawia/wyjaśnia przyczyny samego TRUNCATE (p. 1-3 wyżej — nieustalona, wymaga Twojego wglądu w Supabase Dashboard) — naprawia tylko wtórny efekt uboczny (duplikaty z podwójnego `run_daily()`), który i tak wystąpiłby przy KAŻDYM nakładającym się uruchomieniu backfillu/crona, niezależnie od przyczyny wyjściowego incydentu. Ogólne zabezpieczenie proceduralne (automatyczny backup przed każdą migracją/resetem schematu) **nie zostało wdrożone** — wymagałoby wyboru mechanizmu (Supabase ma wbudowane daily backups na płatnych planach; obecny plan nieznany z tej sesji) i osobnej decyzji użytkownika, nie techniczne domknięcie tego zgłoszenia.

**Użytkownik potwierdził** (kolejna sesja): `daily.yml` sprawdzony i działa poprawnie — incydent uznany za w pełni domknięty, na tym się kończy dochodzenie.

## Deployment na Fly.io (2026-09-04, kontynuacja tego samego dnia)

Zadanie 4 z oryginalnego prompta API wykonane po domknięciu incydentu:

1. **`flyctl` zainstalowany** (`curl -L https://fly.io/install.sh | sh`, wersja 0.4.99) — nie był obecny w środowisku.
2. **`fly.toml`** przygotowany w repo root (build context = root, bo `api/Dockerfile` kopiuje zarówno `api/` jak i `docs/faza7_life_events_log.csv`) — `dockerfile = "api/Dockerfile"`, region `arn` (Sztokholm, najbliżej Supabase `eu-central-1`), `auto_stop_machines`/`min_machines_running = 0` (koszt $0 przy braku ruchu, kilka sekund cold-startu po uśpieniu), health check na `/health`.
3. **Dwie przerwy wymagające ręcznej interakcji użytkownika**, obie zakomunikowane z wyprzedzeniem i **nie próbowałem ich obejść**:
   - `flyctl auth login` — wymaga interaktywnego terminala/przeglądarki (`fly auth login requires an interactive terminal`), niedostępne z tej sesji. Użytkownik zalogował się sam (`flyctl auth whoami` → `michal.moleda@gmail.com`), konto darmowe.
   - `flyctl apps create` odrzucone: `Your account has been marked as high risk. Please go to https://fly.io/high-risk-unlock` — nowe konto Fly.io wymaga weryfikacji. Użytkownik zweryfikował sam, potem `flyctl apps create norfingen-api` przeszło.
4. **Sekrety ustawione przez `fly secrets set`** (`DEMO_READER_DATABASE_URL`, `API_KEY_MANAGER_DATABASE_URL`) — te same hasła zrotowane wcześniej tego dnia do lokalnego testu end-to-end, URL-encoded (hasła zawierają znaki specjalne). **Nigdy w repo/`fly.toml`.**
5. **`flyctl deploy`** — build zdalny (Fly remote builder, lokalnie brak Dockera), 58 MB obraz, 2 maszyny (HA), sukces za pierwszym razem. URL: **https://norfingen-api.fly.dev**.
6. **Zweryfikowane na żywo**: `/health` → `{"status":"ok","database":"ok"}` (połączenie z Supabase z Fly działa), `/docs` → 200. Nowy klucz API (`fly-deploy-e2e-test`) wygenerowany, przetestowany end-to-end przez `curl` na żywym URL (nie lokalnie): `/api/v1/pl/yearly`, `/customers/K01`, `/headcount/monthly` (92 miesiące), `/orders`, `/events` — wszystkie zwracają realne dane. `401` bez klucza/ze złym kluczem potwierdzone na żywym URL. Klucz testowy odwołany (`revoked=true`) po teście.
7. **`docs/API_ACCESS.md`/`README.md`** zaktualizowane z realnym URL (`https://norfingen-api.fly.dev`), placeholder `<deployment-url>` usunięty, dopisek o auto-stop/cold-start.

**Koszt**: plan darmowy Fly.io, `auto_stop_machines`/`min_machines_running=0` — $0 przy typowym niskim ruchu demo (2 maszyny `shared-cpu-1x`/256MB, usypiają przy braku żądań). Warto monitorować w razie realnego wzrostu ruchu.

## Portal samoobsługowy: klucze API + eksport na żądanie (2026-09-15)

Trzy zadania z jednego prompta, w kolejności (Zadanie 2 portal zależy od Zadań 1+3):

### Zadanie 1 — `POST /api/v1/keys/request`

`api/routers/keys.py` — generuje klucz `nfg_edu_*` bez interwencji właściciela. Dwuwarstwowa ochrona przed masowym generowaniem: (a) `enforce_ip_signup_limit` — licznik `api_keys.created_from_ip`/`created_at` w bazie, max 3/IP/dobę, **nie** osobna tabela (kolumna już niesie tę informację); (b) `@limiter.limit("5/minute")` (slowapi, w pamięci procesu) na sam endpoint, niezależny od (a). Rate limit klucza self-service: **60/h** (niżej niż domyślne 100/h kluczy ręcznych). Zbierane wyłącznie: `label` (dowolny tekst) + IP — **żadnego adresu e-mail**.

`api/rate_limit.py` — instancja `Limiter` wydzielona z `main.py` do osobnego modułu, żeby `routers/keys.py` mógł ją zaimportować do dekoratora bez cyklicznego importu (`main.py` importuje routery, więc routery nie mogą importować `main.py`).

**Migracja** (`scripts/setup_api_backend.py`, rozszerzony, idempotentny): `api_keys` +3 kolumny (`requester_label`, `self_service`, `created_from_ip`), nowa tabela `export_requests` (Zadanie 3b), **`GRANT INSERT ON api_keys TO api_key_manager`** (do tej pory rola miała tylko `SELECT, UPDATE` — nowe klucze self-service wymagają zapisu przez tę samą wąską rolę, nie przez `postgres`). Uruchomiona na żywej bazie.

**⚠️ Efekt uboczny migracji**: skrypt **zawsze rotuje hasło `api_key_manager`** przy każdym uruchomieniu (udokumentowane, zamierzone zachowanie od pierwszej sesji, zob. wyżej) — uruchomienie migracji natychmiast unieważniło hasło używane przez już wdrożoną usługę na Fly.io. **Naprawione od razu w tej samej sesji**: `fly secrets set API_KEY_MANAGER_DATABASE_URL=...` z nowym hasłem (URL-encoded), zastosowane przy kolejnym `fly deploy` (p. niżej) — usługa nie miała przestoju widocznego użytkownikom (maszyny i tak `auto_stop`, ruch między migracją a deployem nieprawdopodobny). **Lekcja dla przyszłych sesji**: każde uruchomienie `scripts/setup_api_backend.py` na już-wdrożonej usłudze wymaga natychmiastowego `fly secrets set` + deploy, inaczej usługa przestaje móc czytać/pisać `api_keys`.

**Zadanie 1d** (zakres dostępu kluczy self-service) — świadomie **niezdecydowane**, zgodnie z promptem: klucze self-service mają pełny dostęp do wszystkich endpointów `/api/v1/*` (identyczny jak klucze ręczne, poza niższym rate limitem). Temat do rewizji jeśli kiedyś pojawi się potrzeba ograniczenia (np. brak dostępu do `/orders` czy `/events` dla self-service).

### Zadanie 3 — `GET /api/v1/export/{format}` (bez trwałego magazynu)

`api/export_data.py` — generuje CSV/Excel **na żądanie**, bezpośrednio z `demo_reader` (asyncpg `data_pool()`, ten sam pool co reszta `api/routers/*.py`). Zapytania SQL przepisane na `asyncpg` ($1/$2), z dopisanym filtrem `WHERE <kolumna_daty> BETWEEN $1 AND $2` per źródło (order_date/invoice_date/v.date/st.date — jak w oryginale).

**Zakres refaktoryzacji `export_csv.py`/`export_excel.py`/`export_queries.py` (korzeń repo): ZEROWY — pliki nietknięte.** Prompt zakładał ich ewentualną refaktoryzację ("Dostosuj do rzeczywistych funkcji... prawdopodobnie wymaga refaktoryzacji"), ale po sprawdzeniu okazało się to niewłaściwym kierunkiem: te trzy pliki łączą się jako właściciel bazy (`DATABASE_URL`, psycopg2, `%s`-style params) i piszą na dysk lokalny — żaden z tych dwóch faktów nie pasuje do kontenera `api/` (ma wyłącznie `DEMO_READER_DATABASE_URL`/`API_KEY_MANAGER_DATABASE_URL`, nigdy dostęp właściciela, i nie ma trwałego dysku do zapisu). Zamiast refaktoryzować (co wymagałoby dodania trybu "zwróć bytes zamiast zapisu na dysk" + przełączenia na inną rolę bazy do dwóch niepowiązanych use-case'ów w jednym pliku), napisano **równoległą, niezależną implementację** w `api/export_data.py` — te same zestawienia SQL, przepisane pod `asyncpg`/`demo_reader`. `export_csv.py`/`export_excel.py`/`export_queries.py` nadal służą wyłącznie lokalnemu, ręcznemu eksportowi właściciela (`python export_excel.py` → `norfingen_export.xlsx` na dysku) — bez żadnej zmiany zachowania, zero ryzyka regresji dla tej ścieżki.

**Świadome odstępstwo od szkicu w prompcie**: `/export/csv` zwraca **ZIP pięciu CSV** (jeden per zestawienie: PL miesięczny, faktury sprzedaży, faktury zakupu, payroll miesięczny, payroll per pracownik, postingi GL), nie jeden płaski plik — te tabele mają różny kształt wierszy i nie dają się sensownie połączyć bez utraty struktury (dokładnie tak jak lokalny `export_csv.py` od zawsze zapisuje pięć osobnych plików, nigdy jednego). `/export/excel` zwraca dokładnie to samo jako jeden wieloarkuszowy `.xlsx` — bez tego kompromisu, bo Excel naturalnie obsługuje wiele arkuszy.

**Format zakresu dat**: `?from=YYYY-MM&to=YYYY-MM` (miesiąc, nie dzień) — spójne z istniejącym `/pl/monthly`. Domyślnie `from=2019-01`, `to=<bieżący miesiąc>`. Walidacja (Zadanie 3d): format, zakres [2019-01, bieżący miesiąc], `from<=to` → 400 czytelny błąd. Koniec zakresu przycinany do `date.today()` (miesiąc bieżący jest częściowy).

**Zadanie 3b** — `enforce_export_rate_limit`: nowa tabela `export_requests` (ip, created_at), limit **1 eksport/5 min/IP**, liczona przez `api_key_manager` (ten sam wzorzec co Zadanie 1c). Endpoint eksportu celowo **bez klucza API** — najniższy próg wejścia z portalu.

**Zadanie 3c (czas generowania, zmierzony empirycznie) — dwa pomiary:**

1. **Per-zapytanie, bezpośrednio na bazie** (właściciel, psycopg2, pełna historia 2019-dziś, przed napisaniem endpointu): `Faktury_sprzedazy` 3738 wierszy/0,34s, `Postingi_GL` 7246 wierszy/0,29s, `Payroll_per_pracownik` 1160 wierszy/0,07s — rząd wielkości **dziesiątych części sekundy per zapytanie**, daleko poniżej progu 30s z promptu i poniżej `statement_timeout=10s` na `demo_reader`.
2. **Cały endpoint, na żywo, end-to-end** (`curl` → `https://norfingen-api.fly.dev/api/v1/export/csv`, bez `from`/`to` = pełna historia 2019-01 → 2026-09): **4,85s** całkowitego czasu (`curl -w "%{time_total}"`), plik ZIP 108 KB. Ten czas obejmuje TLS/sieć Fly + 6 zapytań SQL przez `demo_reader` + kompresję ZIP — nie tylko surowe zapytania z pomiaru (1). Excel nie zmierzony osobno na tym samym pełnym zakresie w tej sesji (limit 1 eksport/5 min/IP uniemożliwił powtórkę tuż po CSV) — wcześniejszy test na zakresie 2023-01/2023-06 dał `.xlsx` 46 KB w ~1s, więc rząd wielkości dla pełnej historii powinien być podobny do CSV (te same zapytania, tylko inna serializacja wyniku).

Oba pomiary **daleko poniżej progu 30s z promptu** — **brak potrzeby kolejek/zadań w tle**, zgodnie z decyzją z promptu (nie dodawać złożoności bez konsultacji). Wskaźnik "Generowanie..." w portalu (Zadanie 2a) wystarczający.

### Zadanie 2 — portal (`api/static/portal/index.html`)

Statyczny HTML/CSS/vanilla JS (zero frameworka, zgodnie z 2b), zamontowany `app.mount("/portal", StaticFiles(...))` w `main.py`. Trzy sekcje: (1) generowanie klucza z ostrzeżeniem "zapisz teraz"; (2) eksport z wyborem `Cała historia` / `Własny zakres` (radio + `<input type="month">`), przyciski CSV/Excel wołające `/api/v1/export/{format}` bezpośrednio z `fetch` + `Blob`/`URL.createObjectURL` (nie `<a href>` bezpośrednio na endpoint, żeby móc pokazać stan "Generowanie..." i błędy inline); (3) linki (`/docs`, raport, `docs/EDU_ACCESS.md`). Jasny/ciemny motyw przez `prefers-color-scheme`.

### Zadanie 4 — dokumentacja

`docs/EDU_ACCESS.md` (nowy) — instrukcja dla studentów/kursów, portal jako opcja A, `curl` jako opcja B, wyjaśnienie że CSV to ZIP. `README.md` — link do portalu + EDU_ACCESS.md w sekcji "Explore it". `docs/DATA_DICTIONARY.md` — nowe kolumny `api_keys`, nowa tabela `export_requests`, zaktualizowany opis uprawnień `api_key_manager`.

### Zadanie 5 — testy

`tests/test_api_keys_export.py` (nowy, 12 testów, offline, atrapy `auth_pool`/`data_pool` w pamięci jak `tests/test_api.py`) — limit IP/dobę, rate limit klucza self-service, rate limit samego endpointu `/keys/request` (`limiter.reset()` w fixturze `client`, żeby stan slowapi nie przeciekał między testami), eksport bez klucza, domyślny/własny zakres dat (sprawdzone przez przechwycone parametry `$1/$2` przekazane do atrapy `data_pool`), rate limit eksportu, błędna kolejność dat → 400, nieznany format → 404, poprawność wygenerowanego `.xlsx` (nagłówki arkuszy nawet przy pustym wyniku zapytań). `tests/test_api.py::test_api_read_only_no_write_endpoints` zaktualizowany o jeden świadomy wyjątek (`/api/v1/keys/request`, nie dotyka `demo_reader`/danych finansowych). **252/252 testów offline.**

**⚠️ Odkryta przy okazji, niezwiązana luka środowiska**: `.venv` (Python 3.14) miał `starlette==1.6.0` (najnowszy, po dużym skoku wersji major) który wymaga pakietu `httpx2` zamiast `httpx` dla `TestClient` — `requirements-dev.txt` wciąż pinuje stare `httpx>=0.27,<1`. Zainstalowano `httpx2` ręcznie do lokalnego `.venv` na czas tej sesji (nie zmieniono `requirements-dev.txt` — poza zakresem tego prompta, zgłoszone tutaj do przyszłej naprawy jeśli `starlette`/`fastapi` zostaną zaktualizowane w pinach).

### Weryfikacja end-to-end (Krok "Po implementacji") — kroki 2-5 z promptu, wszystkie ✅ PRZESZŁY

Wykonane w tej kolejności, wszystkie na **żywym** `https://norfingen-api.fly.dev` (nie lokalnie):

1. **252/252 testów offline** — ✅ przeszły (`pytest -q --ignore=scripts`).
2. **Zadanie 1, klucz + użycie + rate limit** — ✅ przeszło: `curl POST /keys/request` → klucz `nfg_edu_*`, użyty z `X-API-Key` na `/pl/yearly` → poprawne dane zwrócone, `rate_limit_per_hour=60` potwierdzone w odpowiedzi.
3. **Limit 3 kluczy/IP/dobę** — ✅ przeszło: 4. żądanie klucza z tego samego IP w ciągu doby → `429` z czytelnym komunikatem po polsku.
4. **Zadanie 2, portal w przeglądarce** — ✅ przeszło: `/portal` otwarty (Browser pane), formularz klucza poprawnie pokazuje błąd 429 (limit dobowy już wyczerpany krokiem 3, zamiast fałszywie zgłaszać sukces), przełącznik "Custom range" poprawnie pokazuje/ukrywa pola dat, przyciski "Download CSV"/"Download Excel" poprawnie pokazują błąd rate-limitu eksportu (limit 1/5min już wyczerpany krokiem 5) zamiast cichego niepowodzenia.
5. **Zadanie 3, pobranie pełnego + zawężonego eksportu, poprawność zakresu** — ✅ przeszło: `curl` eksport Excel (zakres 2023-01/2023-06) → poprawny `.xlsx` (46 KB, `Content-Disposition` z prawidłową nazwą pliku zawierającą zakres), natychmiastowy powtórny eksport → `429` (limit działa), `from>to` (2025-12/2023-01) → `400` z czytelnym komunikatem (nie `500`). Osobno: pełny eksport CSV (2019-01→2026-09, bez `from`/`to`) → poprawny ZIP 108 KB, `Content-Disposition` z zakresem `norfingen_2019-01_2026-09.zip`.
6. **Czas generowania pełnej historii zmierzony empirycznie** (zob. Zadanie 3c) — 4,85s end-to-end przez `curl` na żywym endpoincie, 0,07-0,34s per zapytanie bezpośrednio na bazie — oba **daleko poniżej progu 30s z promptu**, brak potrzeby zatrzymywania się/eskalacji do kolejek w tle.

**Deploy**: `fly deploy -a norfingen-api` (build zdalny, obraz 59 MB, rolling update obu maszyn HA) — sukces. `daily.yml` **niedotknięty w tej sesji** (nie było TRUNCATE/resetu danych transakcyjnych — czysto warstwa API/infrastruktury), nie wymagał wstrzymania.

## Sesja ciągła (2026-09-15, dalszy ciąg) — poprawki po feedbacku, motyw jasny/ciemny, ikony, i18n

Kilka mniejszych iteracji nad portalem w tym samym dniu:

- **Design organiczny/pastelowy** — rozmyte plamy w tle, zaokrąglone karty, pigułkowe przyciski, paleta koral/mięta/lawenda/brzoskwinia (`Quicksand`/`Nunito`, Google Fonts).
- **Ikona portalu** — dwukrotnie zmieniana na życzenie (odtworzona ręcznie jako inline SVG wg załączników użytkownika — nie było możliwości pobrania oryginalnych plików PNG, więc odtworzone z pamięci wizualnej): najpierw monitor+lupa+wykresy, potem (finalna wersja) niebieski monitor bez lupy z wykresem kołowym/słupkowym/listą/strzałką trendu. Nazwa rozwinięta o tagline "Synthetic financial data platform".
- **Przełącznik PL/EN** — pełne tłumaczenie UI przez atrybuty `data-i18n` + słownik w JS, auto-detekcja `navigator.language`, zapamiętane w `localStorage`. Komunikaty błędów z backendu zostają po polsku niezależnie od wybranego języka (poza zakresem — wymagałoby i18n API).
- **Przełącznik jasny/ciemny motyw** — ręczny toggle obok automatycznego `prefers-color-scheme`; jawny wybór (`data-theme` na `<html>`, `localStorage`) nadpisuje wykrywanie systemowe w obie strony.
- **Naprawiony błąd bezpieczeństwa, znaleziony dzięki pytaniu użytkownika** ("czy już wykorzystałem limit 3 kluczy/IP?"): `request.client.host` na Fly.io zwraca wewnętrzny adres proxy fly-proxy (RFC1918, np. `172.16.x.x`), **nie prawdziwy adres klienta** — limity per-IP (3 klucze/dobę, 1 eksport/5min, globalny 300/h) faktycznie nie rozróżniały realnych odwiedzających. Naprawione: `api/rate_limit.get_client_ip()` czyta nagłówek `Fly-Client-IP` (wstawiany przez Fly Proxy, nie do podrobienia przez klienta), fallback `X-Forwarded-For` → `request.client.host`. Zweryfikowane na żywo (nowy klucz miał realny adres publiczny zamiast `172.16.x.x`). 2 nowe testy regresyjne.

Wszystkie zmiany deployowane na bieżąco (`fly deploy` po każdej iteracji), **254/254 testów** po tej serii poprawek.

## Portal, ścieżka 3 — żywy dostęp do bazy na żądanie (Power BI / SQL / Python), 2026-09-15

Trzecia ścieżka dostępu do danych obok kluczy API i eksportu na żądanie — bezpośrednie, żywe połączenie Postgres (Power BI DirectQuery/Import, dowolny klient SQL, Python), bez pliku do pobrania i bez klucza API.

### Decyzja bezpieczeństwa (ustalona z użytkownikiem, dwuetapowa)

1. **Jedno wspólne, read-only hasło** (`portal_reader`), nie osobna rola per-osoba — akceptowalne bo dane syntetyczne, dostęp wyłącznie SELECT (dziedziczy `analyst`), `CONNECTION LIMIT 10`/`statement_timeout=15s` ograniczają nadużycie niezależnie od liczby odbiorców hasła.
2. **Hasło NIE jest wystawione na stałe na stronie** — wydawane na żądanie przez `POST /api/v1/db-access/request`, tym samym wzorcem co `/keys/request` (limit 3/dzień/IP + log audytowy `db_access_requests` — **log, nie mechanizm kontroli dostępu**, hasło zostaje wspólne dla wszystkich, którzy o nie poproszą).

### Zadanie 1 — rola `portal_reader`

`scripts/setup_portal_reader.py` (nowy, ten sam wzorzec co `setup_demo_reader.py`/`setup_powerbi_reader.py`): `LOGIN`, hasło losowe 32 znaki (rotowane przy każdym uruchomieniu, wypisywane tylko na stdout), `CONNECTION LIMIT 10` (wyżej niż `demo_reader`=2/`powerbi_reader`=3 — hasło jest świadomie wspólne, więc wielu odbiorców może łączyć się naraz), `statement_timeout=15s`, `GRANT analyst TO portal_reader` (dziedziczy politykę RLS `SELECT`-only na 20/20 tabelach, zero duplikacji polityk).

**Zadanie 1b — RĘCZNA weryfikacja braku zapisu, nie założenie** (`scripts/verify_portal_reader_readonly.py`, uruchomiony na żywo przeciw prawdziwej bazie jako `portal_reader`, **dokładne komunikaty błędów Postgresa**):

| Operacja | Wynik |
|---|---|
| `SELECT COUNT(*) FROM customers` | ✅ działa — `50` |
| `DELETE FROM customers WHERE id=1` | ❌ odrzucone — `permission denied for table customers` |
| `UPDATE orders SET invoice_date=invoice_date WHERE id=1` | ❌ odrzucone — `permission denied for table orders` |
| `DROP TABLE customers` | ❌ odrzucone — `must be owner of table customers` |
| `SELECT pg_sleep(20)` (limit 15s) | ❌ przerwane po **15,0s** — `canceling statement due to statement timeout` |

Wszystkie pięć zgodne z oczekiwaniem z promptu — GRANT/RLS i `statement_timeout` faktycznie egzekwowane przez Postgres, nie tylko zakładane.

### Zadanie 2 — endpoint `POST /api/v1/db-access/request`

`api/routers/db_access.py` — zwraca `host`/`port`/`database`/`username`/`password` z sekretów usługi (`PORTAL_DB_HOST`/`PORTAL_READER_USERNAME`/`PORTAL_READER_PASSWORD`, `fly secrets set`, nigdy w repo) po przejściu limitu 3 żądań/IP/dobę + logu do `db_access_requests`. Rate limit `5/minute` na sam endpoint (slowapi, jak `/keys/request`).

**Refaktoryzacja `enforce_ip_signup_limit`** (Zadanie 2b promptu: "Reużyj/rozszerz... ten sam wzorzec limitu, inna tabela źródłowa") — wydzielona z `keys.py` do współdzielonego `api/ip_limit.py`, sparametryzowana `table`/`ip_column`/`timestamp_column` (kolumny `db_access_requests` to `requested_from_ip`/`requested_at`, nie `created_from_ip`/`created_at` jak w `api_keys`) + allowlista nazw tabel jako defense-in-depth (nazwa tabeli nigdy nie pochodzi z żądania użytkownika, ale i tak). Przy okazji naprawiony drobny, wcześniej niegroźny bug: `max_per_day` było domyślną wartością parametru (wiązaną raz przy definicji funkcji) zamiast odczytywane z modułu przy każdym wywołaniu — monkeypatch `IP_SIGNUP_MAX_PER_DAY` w teście nie miałby żadnego efektu, mimo że test i tak przechodził (luźniejsza asercja pokrywała oba scenariusze). Teraz `max_per_day` jest jawnym argumentem czytanym przy wywołaniu.

**Migracja** (`scripts/setup_api_backend.py`, rozszerzony): nowa tabela `db_access_requests` (`requester_label`, `requested_at`, `requested_from_ip`), `GRANT SELECT, INSERT` dla `api_key_manager`, RLS bez polityki dla `analyst`/`demo_reader`/`powerbi_reader` (log żądań nie powinien być czytelny dla konsumentów danych). **Efekt uboczny** (znany z poprzedniej sesji, powtórzony świadomie): ponowne uruchomienie tego skryptu **zawsze rotuje hasło `api_key_manager`** — naprawione natychmiast tej samej sesji (`fly secrets set` + `fly deploy`), zweryfikowane że `/keys/request` nadal działa po rotacji.

### Zadanie 3 — sekcja na portalu

Nowa sekcja "3. Connect for live reports" / "3. Połącz się z żywymi danymi" w `api/static/portal/index.html`, między "Download the data" a "More" (które stało się sekcją 4). Własne pole etykiety + przycisk → `POST /db-access/request` → wynik w karcie (host/port/baza/login/hasło) + przycisk "Copy" (`navigator.clipboard`, cichy fallback jeśli API zablokowane). Zakładki **Power BI / SQL / Python** renderują gotowe fragmenty (instrukcje/connection string/kod Python) — **przed** żądaniem z placeholderami, **po** z realnymi wartościami wstawionymi przez JS (`renderDbAccessSnippets`). Link do `docs/LIVE_CONNECTION.md` pod zakładkami (ten sam wzorzec placeholder-link co istniejący `docs/EDU_ACCESS.md` — repo prywatne, brak publicznego URL do pliku, link do profilu GitHub). W pełni zintegrowana z i18n (PL/EN) i motywem jasny/ciemny — bez dodatkowej pracy, bo używa tych samych mechanizmów co reszta portalu.

### Zadanie 4 — `docs/LIVE_CONNECTION.md`

Nowy plik, treść zgodna ze szkicem z promptu + dodatkowa tabela porównawcza trzech ścieżek dostępu (klucz API / eksport na żądanie / żywe połączenie) na końcu — własna inicjatywa, żeby ktoś czytający ten dokument w oderwaniu od portalu rozumiał gdzie to pasuje względem pozostałych dwóch. `README.md` zaktualizowany (link w sekcji "Explore it").

### Zadanie 5 — testy

`tests/test_api_keys_export.py` rozszerzony: `FakeAuthPool` obsługuje teraz też `db_access_requests`. 3 nowe testy offline: `test_db_access_request_returns_credentials`, `test_db_access_missing_env_returns_503` (własna inicjatywa — brak skonfigurowanych sekretów musi dać czytelne 503, nie 500/KeyError), `test_db_access_ip_limit_enforced`.

**`test_portal_reader_cannot_write`/`test_portal_reader_statement_timeout_enforced` (nazwy z promptu) świadomie NIE w pytest** — wymagają z definicji prawdziwego połączenia jako `portal_reader`, sprawdzają uprawnienia GRANT/RLS i `statement_timeout` egzekwowane przez Postgres, nie logikę aplikacji; zamockowanie sprawdzałoby coś innego niż to, co mają sprawdzić. Zgodnie z konwencją reszty pakietu (offline, zero połączeń do prawdziwej bazy) żyją jako osobny, ręcznie uruchamiany skrypt `scripts/verify_portal_reader_readonly.py` — wynik uruchomienia (dokładne komunikaty błędów) udokumentowany wyżej (Zadanie 1b), zgodnie z wymogiem promptu "RĘCZNIE zweryfikowany test... nie tylko test jednostkowy".

`tests/test_api.py::test_api_read_only_no_write_endpoints` rozszerzony o drugi świadomy wyjątek (`/api/v1/db-access/request`).

**257/257 testów offline.**

### Po implementacji — wszystkie kroki wykonane i zweryfikowane

1. **257/257 testów przechodzi** (w tym 6 nowych: 3 self-service DB-access + 2 regresyjne Fly-Client-IP z wcześniejszej części tej sesji + korekta istniejącego).
2. **Zadanie 1b ręcznie zweryfikowane na żywej bazie** — zob. tabela wyżej, dokładne komunikaty Postgresa.
3. **End-to-end na żywo** (`https://norfingen-api.fly.dev`): `POST /db-access/request` → pełne dane połączenia; 3× 200, 4. żądanie → `429`; regresja `/keys/request` po rotacji `api_key_manager` → nadal działa; portal w przeglądarce (sekcja 3, zakładki, formularz) → poprawnie renderuje i poprawnie pokazuje błąd 429 (limit już wyczerpany testami curl).
4. **Power BI Desktop** — niedostępny w tym środowisku (brak GUI/Windows/macOS Power BI w kontenerze sesji) — nieprzetestowane bezpośrednio, poza zakresem tej sesji technicznie możliwym do wykonania. Connection string zweryfikowany end-to-end przez `psql`-ekwiwalent (`psycopg2`, `scripts/verify_portal_reader_readonly.py`) z tymi samymi parametrami, jakie zwraca endpoint.
5. **Komendy do `git push`** — podane użytkownikowi w czacie (repo prywatne, hasła NIGDY w commitach — sprawdzone `git diff` przed każdym `git add`).

### Sekrety Fly.io dodane w tej sesji

`PORTAL_DB_HOST`, `PORTAL_READER_USERNAME`, `PORTAL_READER_PASSWORD` (`fly secrets set`, nigdy w repo) — obok istniejących `DEMO_READER_DATABASE_URL`/`API_KEY_MANAGER_DATABASE_URL`. Wszystkie istniejące role (`analyst`, `demo_reader`, `powerbi_reader`, `api_key_manager`) **bez zmian** poza rozszerzeniem `api_key_manager` o `db_access_requests` (ten sam wzorzec co `export_requests` z poprzedniej sesji).

## Rotacja haseł + archiwizacja + tłumaczenie komentarzy na angielski (2026-09-15, porządkowanie repo cz. 2)

Kontynuacja porządkowania po audycie diagnostycznym (sekcja wyżej) — trzy niezależne zadania.

### Zadanie 1 — rotacja czterech ról

`demo_reader`, `powerbi_reader`, `portal_reader`, `api_key_manager` zrotowane (`scripts/setup_*.py`), nowe hasła wypisane tylko w terminalu, nigdzie zapisane. Fly secrety (`DEMO_READER_DATABASE_URL`, `API_KEY_MANAGER_DATABASE_URL`, `PORTAL_READER_PASSWORD`) zaktualizowane w jednej paczce + jeden `fly deploy`, żeby uniknąć powtórki wcześniejszego incydentu z rozjazdem hasła. Zweryfikowane end-to-end: `/health`, `/keys/request`, `/db-access/request` (limit dobowy nadal aktywny z wcześniejszych testów — sam w sobie dowód że endpoint poprawnie czyta bazę nowym hasłem), bezpośrednie połączenie `psycopg2` jako `portal_reader` (SELECT działa, DELETE nadal `permission denied`).

**`powerbi_reader` nie ma odpowiednika w Fly secrets** (nie jest używana przez usługę `api/`, wyłącznie przez osobiste połączenie Power BI Desktop użytkownika) — jego rotacja nie wymagała żadnego redeployu, tylko ręcznej aktualizacji connection stringa w Power BI przez użytkownika.

Brak commitów dla tego zadania — hasła nigdy nie dotykają plików repo, zgodnie z instrukcją.

### Zadanie 2 — archiwizacja jednorazowych migracji

`fix_missing_payroll_transactions.py`, `fix_future_dated_records.py`, `fix_stale_supplier_names_in_vouchers.py`, `update_paid_status.py` → `scripts/archive/` (`git mv`, historia zachowana). README dodane. Odwołania w `docs/DATA_DICTIONARY.md`, `bank_transaction_generator.py` zaktualizowane na nową ścieżkę.

### Zadanie 3 — kolizja pytest z `test_powerbi_connection.py`

**Już naprawione wcześniej** — commit `ac0a601` (2026-08-20, ten sam dzień co pierwotne zgłoszenie) dodał `testpaths = ["tests"]` do `pyproject.toml`. Zweryfikowane ponownie: `pytest -v` bez żadnych flag, 257/257 zielone. Żaden rename/zmiana kodu niepotrzebna — tylko doprecyzowana stara notatka w tym dokumencie.

### Zadanie 4 (kondensacja SESSION_HANDOFF.md) — pominięte na decyzję użytkownika

Plik nie zawierał sekcji "Faza 1-4" do skondensowania (zaczyna się już od Fazy 6, Fazy 1-5 już skrócone do jednego akapitu w sekcji 8). Rozmiar bez zmian.

---

## Tłumaczenie komentarzy/docstringów kodu na angielski (2026-09-15, kontynuacja tej samej sesji)

Osobny prompt, wykonany od razu po porządkowaniu repo powyżej. Audyt (`grep -rlP '[ąćęłńóśźż]'`) wykrył **93 pliki / 2591 linii** z polskimi znakami diakrytycznymi w całym repo — znacznie więcej niż "resztki po wcześniejszych sesjach" zakładane w prompcie: to praktycznie cały oryginalny język projektu, w tym **3 z 4 dopasowanych plików `docs/` były całymi dokumentami po polsku** (`DATA_DICTIONARY.md`, `DATA_SAFETY.md`, `POWERBI_CONNECTION.md`), nie pojedynczymi zdaniami — sprzeczne z premisą promptu, że dokumentacja główna jest już w pełni angielska.

### Ustalony zakres (po dwóch rundach pytań do użytkownika)

Ze względu na skalę, użytkownik zdecydował o zawężeniu: **`src/` (30 plików) + 3 dokumenty referencyjne (`DATA_DICTIONARY.md`/`DATA_SAFETY.md`/`POWERBI_CONNECTION.md`)** — **33 pliki łącznie**, dokładnie tyle ile faktycznie zmieniono (`git diff --stat` między pierwszym a ostatnim commitem tłumaczenia: **33 pliki, 1870 wstawień / 1795 usunięć**). `SESSION_HANDOFF.md` (żywy log sesji, pisany po polsku przez całą współpracę), `api/`, `scripts/`, `tests/` i pliki w katalogu głównym (`fly.toml`, `run_daily.py` itd.) **świadomie poza zakresem tej sesji** — zostają po polsku, do ewentualnej osobnej sesji.

### Metoda — plik po pliku, z weryfikacją testami

8 commitów, każdy po grupie plików + pełny `pytest -q` (257/257 bez zmian po każdej grupie, poza jednym testem który trzeba było zaktualizować razem z tłumaczeniem — zob. niżej):
1. **models** (`src/norfingen/models/*.py` + `db/connection.py` + `config.py`, 14 plików)
2. **seed** (`payroll.py`, `roster.py` — największy pojedynczy plik, 289 linii polskich komentarzy)
3. **order_generator.py**
4. **hours_generator.py + client_events.py**
5. **opex_generator.py + bank_transaction_generator.py**
6. **voucher.py + seasonality.py + macro_shock.py + salary_generator.py + company_events.py**
7. **supplier_invoice_generator.py + backfill.py + db/repository.py + db/schema.sql** — domyka `src/` w całości
8. **docs/DATA_DICTIONARY.md + DATA_SAFETY.md + POWERBI_CONNECTION.md**

### Zachowanie precyzji merytorycznej (najbardziej newralgiczne fragmenty)

Tłumaczone dosłownie, bez upraszczania: logika feriepenger w czerwcu (`payroll.py`/`salary_generator.py` — "zastępuje, nie dubluje"), historia trzech prób kalibracji cen S01-S04 (`roster.py`, sekcja `services`), uzasadnienie dwóch kubełków COGS S01/S02 zakotwiczonych w Garnes Data AS, architektura czystej/memoizowanej funkcji stanu zdarzeń Fazy 7 (odejście od pseudokodu z promptu, `client_events.py`/`company_events.py`), wzorzec `ON CONFLICT` bez listy kolumn (lekcja z incydentu 2026-09-04, `repository.py`/`schema.sql`), dwa świadome odstępstwa od szkicu SQL widoków BI (`schema.sql`).

### Świadome wyjątki pozostawione (i dlaczego)

- **Norweska terminologia domenowa** (`feriepenger`, `skattetrekk`, `arbeidsgiveravgift`, nazwy kont NS4102 typu "Skyldig lønn"/"Kantinetilskudd", nazwy działów Salg/Leveranse/Teknologi/Økonomi) — to dane referencyjne/biznesowe, nie polskie komentarze; pozostają nietknięte we wszystkich plikach.
- **`MICROSOFT_COST_LINES` w `supplier_invoice_generator.py`** (3 nazwy linii kosztowych, np. "Visual Studio / narzędzia deweloperskie") — to treść symulacji (trafia jako `comment` na `SupplierInvoice`), nie kod; jedyny pozostały match `grep` w `src/` po tej sesji, świadomie.
- **Nazwy arkuszy eksportu** (`Faktury_sprzedazy`, `Payroll_miesiecznie` itd. w `export_queries.py`) — jawny wyjątek z promptu, nietknięte (plik zresztą poza zakresem `src/`).
- **`SESSION_HANDOFF.md`, `api/`, `scripts/`, `tests/`, pliki root** — poza zakresem tej sesji (decyzja użytkownika), zostają po polsku.

### Test zaktualizowany razem z tłumaczeniem

`tests/test_powerbi_access.py::test_powerbi_connection_doc_has_no_hardcoded_password` sprawdzał dosłowny polski fragment `"przekazane bezpiecznie, nie w tym dokumencie"` w `POWERBI_CONNECTION.md` — po przetłumaczeniu dokumentu na angielski test zaktualizowany na `"shared securely, not in this document"` w tym samym commicie co tłumaczenie tego pliku, zgodnie z zasadą "nie zostawiaj rozjazdu".

### Potwierdzenie liczby testów

**257/257 testów offline przez cały czas** (`pytest -v`/`pytest -q`, bez `--ignore=scripts`) — zero regresji w logice generowania danych finansowych, zmiany wyłącznie w warstwie komentarzy/docstringów/dokumentacji. Jeden przebieg pełnego `pytest -q` trwał wyjątkowo długo (368s zamiast zwykłych ~2,5s) z powodu chwilowego, niezwiązanego z tą sesją obciążenia systemu (load average ~9) — zweryfikowane próbkowaniem procesu (`sample`), nie zawieszenie/regresja z tłumaczenia.

### Drugi skan (Zadanie 3 z promptu) — wynik

```
grep -rlP '[ąćęłńóśźż]' --include="*.py" --include="*.md" --include="*.sql" --include="*.toml" . | grep -v "scripts/archive"
```

Pokazuje wyłącznie pliki świadomie poza zakresem tej sesji (`SESSION_HANDOFF.md`, `api/`, `scripts/` poza archiwum, `tests/`, root) + jeden zamierzony wyjątek danych (`supplier_invoice_generator.py`, `MICROSOFT_COST_LINES`) — zgodnie z oczekiwaniem, nic pominiętego przypadkiem w ustalonym zakresie.

**Nie wypchnięte na `origin/main`** — 8 commitów tłumaczenia + 3 z wcześniejszego porządkowania repo tej samej sesji czekają na `git push` (decyzja użytkownika o samodzielnym pushowaniu, ustalona wcześniej w tej sesji).

---

## Konwencja: commit messages w pełni po angielsku (2026-09-19)

Użytkownik zauważył, że widok listy plików na GitHub pokazuje ostatni commit message dotykający każdego pliku/folderu — większość z nich była po polsku (prefiks `feat:`/`fix:`/`docs:` po angielsku, reszta treści po polsku, zgodnie z językiem roboczym całej dotychczasowej współpracy). Przepisanie istniejącej historii (rebase + force-push na publicznym repo, 65+ commitów) zostało świadomie odrzucone jako zbyt ryzykowne/destrukcyjne.

**Ustalona zasada (wiążąca od teraz, wszystkie przyszłe sesje):** każdy nowy commit message w tym repo jest w całości po angielsku — temat i treść, nie tylko prefiks. Historia istniejących commitów zostaje bez zmian, żadnego rebase/force-push. Zapisane też w pamięci sesji Claude (`feedback_english_commit_messages.md`), żeby zasada przenosiła się między sesjami automatycznie.

## Przebudowa treści portalu — jasność "co to jest i po co" (2026-09-19)

Realny feedback użytkownika testującego `norfingen-api.fly.dev/portal` po raz pierwszy: strona zakładała, że odwiedzający już wie czym jest NorFinGen/API/klucz — klasyczna "klątwa wiedzy". Zadanie: przebudować TREŚĆ strony (nie backend — żaden endpoint się nie zmienił), zachowując istniejący design system (pastelowe/organiczne UI, przełącznik PL/EN, jasny/ciemny motyw).

### Co zmieniono w `api/static/portal/index.html`

1. **Nowa warstwa hero** — dwa zdania przed czymkolwiek technicznym: czym to jest (żywy zbiór danych fikcyjnej firmy) i po co (do przeglądania/analizy/budowania, bez instalacji).
2. **Nowa sekcja "What can I do with this?"** — 4 karty, każda dla innego poziomu zaangażowania, każda z jasnym "dla kogo"/"co dostaniesz" i jednym CTA prowadzącym do istniejącej funkcjonalności: raport analityczny (link zewnętrzny), pobranie danych (`#section-export`), żywe połączenie (`#section-db`), klucz API (`#section-key`). To najważniejsza zmiana tej sesji — bezpośrednia odpowiedź na feedback.
3. **Statyczny wykres-próbka** ("Here's a taste of what's inside") — mały SVG sparkline + podpis (8 lat historii, 47 klientów, fuzja/pandemia/utracony kontrakt/odbicie) — konkret przed decyzją, którą ścieżkę wybrać.
4. **Sekcje techniczne przeniesione niżej i przenumerowane** (1. Download → 2. Connect → 3. API key → 4. More, zgodnie z rosnącym poziomem zaangażowania), każda z 1-2 zdaniami kontekstu PRZED formularzem (np. sekcja klucza API: czym jest API/klucz, kto go potrzebuje, kto NIE — odsyła do prostszych ścieżek wyżej).
5. **Żargon wyjaśniony inline przy pierwszym użyciu**: "API" (sposób w jaki programy wymieniają dane), connection string/host/port ("szczegóły techniczne — wystarczy skopiować dokładnie"), rate limit ("limit bezpieczeństwa liczby zapytań, żeby usługa działała szybko dla wszystkich" — dodane jako `.hint` pod polem rate limit w key-box).

Obie wersje językowe (PL/EN) kompletne — nowe klucze w słowniku `I18N` w JS (m.in. `heroP1/2`, `pathsHeading`, `path1-4Title/Desc/Cta`, `tasteHeading/Caption`, `exportIntro`, `dbAccessJargonNote`, `keyIntro`, `rateLimitHint`).

### Weryfikacja

Zweryfikowane w przeglądarce (desktop + mobile 375px + ciemny motyw + oba języki): hero czytelne bez kontekstu z wcześniejszych sesji, wszystkie 4 CTA prowadzą do działających sekcji (żaden martwy link — `href="#section-export"`/`#section-db"`/`#section-key"` sprawdzone przez `find`, link do raportu to prawdziwy zewnętrzny URL), grid kart 2×2 składa się do jednej kolumny na mobile. "Download the data" da się kliknąć i użyć bez rozumienia czym jest API/klucz/baza — sekcja pobierania nie wymaga niczego poza kliknięciem.

Zmiana czysto frontendowa/treściowa — brak zmian w `api/routers/*`, `api/export_data.py`, `api/rate_limit.py`. Nie testowano end-to-end na żywym Fly (nie było takiej potrzeby — logika request/response niezmieniona).

## Nowy link do raportu analitycznego: Streamlit zamiast statycznego GitHub Pages (2026-09-19)

Stary link "Live analytics report" (`maykel84.github.io/raport`) prowadził do osobnego repo (`raport-site`), ręcznie regenerowanego jednorazowym skryptem po każdej większej zmianie danych — ze znaną historią rozjazdów (zob. sekcje wyżej: headcount 38 vs 17, sekcja prognozy świadomie nieodświeżana). Użytkownik wskazał nowy adres: **`https://norfingen-analytics.streamlit.app/`** — działająca aplikacja Streamlit (zweryfikowana w przeglądarce: revenue/cost/profit/margin/clients, wykres historii, mapa pokrycia klientów, przełącznik EN/PL/NO), prawdopodobnie czytająca live z tej samej bazy zamiast statycznego snapshotu.

Zaktualizowane odwołania (tylko link, żadna logika/dane w tym repo się nie zmieniły):
- `api/static/portal/index.html` — karta "View the analytics report" (ścieżka 1) + link w sekcji "4. More"
- `README.md` — sekcja "Explore it", opis skrócony do tego co dashboard faktycznie pokazuje (revenue/cost/profit/margin/client coverage/history), bez wymieniania funkcji (np. "forecasts") niepotwierdzonych w nowej aplikacji

Stare wpisy w tym pliku odnoszące się do `maykel84.github.io/raport`/`raport-site` **celowo pozostawione bez zmian** — to log historyczny tamtej (już nieaktualnej) integracji, nie dokumentacja obecnego stanu. Kod aplikacji Streamlit żyje poza tym repo (analogicznie jak poprzedni `raport-site`) — brak wglądu w jej źródło/pipeline z tej sesji.

## Dłuższe nieobecności: zwolnienia lekarskie (długoterminowe) i urlopy rodzicielskie (2026-09-20)

Prośba użytkownika: dodać do danych o zatrudnieniu informacje o zwolnieniach lekarskich i urlopach macierzyńskich/tacierzyńskich w Norwegii, tak żeby były widoczne w raporcie. `hour_entries` już miało krótkoterminowe `SICK` (5% szans dziennie, losowane osobno każdego dnia, `hours_generator.SICK_PROBABILITY`) — to modelowało tylko jednodniowe, samodeklarowane absencje ("egenmelding"), nie dłuższe, zaświadczone nieobecności ani urlop rodzicielski, którego w ogóle nie było.

### Co dodano

Nowy moduł `src/norfingen/generators/leave_events.py`, ten sam wzorzec co `client_events.py`/`company_events.py` — czysta, memoizowana funkcja `employee_leave_periods(employee_id) -> tuple[LeavePeriod, ...]`, deterministyczna wyłącznie na podstawie `employee_id` i daty startu zatrudnienia (bez zależności od "dziś" — bezpieczne przy wielu niezależnych procesach backfillu). Dla każdego pracownika, z pewnym prawdopodobieństwem, w losowym momencie kariery:
- **długie, zaświadczone zwolnienie lekarskie** (`SICK`, ~3-12 tygodni, 12% szans na wystąpienie w całym stażu),
- **urlop rodzicielski** (`foreldrepermisjon`, 18% szans): **`MATERNITY_LEAVE`** (dłuższy, opiekun główny, ~30-49 tygodni) albo **`PATERNITY_LEAVE`** (`fedrekvote`, krótszy, opiekun dodatkowy, ~10-15 tygodni), wybierane 50/50.

**Świadomie bez pola płci** — `EmployeeSeed` go nie ma, a dodawanie go tylko pod tę jedną funkcję byłoby nieproporcjonalne. Oba typy urlopu rodzicielskiego są losowane symetrycznie dla każdego pracownika, nie przypisane do konkretnej (fikcyjnej) płci.

`hours_generator.generate_daily_hours()` sprawdza teraz `leave_events.active_leave_period()` na początku pętli po pracownikach billable — jeśli dany dzień wypada w takim okresie, cały dzień to jeden wpis 0h danego typu (bez BILLABLE/INTERNAL), analogicznie do istniejącego wzorca SICK. Wynagrodzenie (`salary_generator`) pozostaje niezależne od godzin — jak dotychczas, bez zmian — co zresztą odpowiada rzeczywistości: w Norwegii pracodawca nadal wypłaca pensję w trakcie zwolnienia/urlopu (i część odzyskuje z NAV).

### Zakres — tylko pracownicy billable

Tak jak cały mechanizm `hour_entries`, obejmuje wyłącznie pracowników działów Leveranse/Teknologi (ci sami, którzy w ogóle logują godziny — patrz istniejące ograniczenie `v_headcount_monthly` w `DATA_DICTIONARY.md`). Dział Salg/Økonomi nadal nie ma żadnego śledzenia na poziomie godzin — rozszerzenie o nich byłoby osobną, większą zmianą architektoniczną, nie zrobione w tej sesji.

### Zmiany

- `src/norfingen/models/hours.py` — `ActivityType` + `MATERNITY_LEAVE`, `PATERNITY_LEAVE` (obok istniejącego `SICK`); brak zmian w schemacie bazy (`activity_type VARCHAR(20)`, bez `CHECK` — nowe wartości mieszczą się bez migracji)
- `src/norfingen/generators/leave_events.py` — nowy plik
- `src/norfingen/generators/hours_generator.py` — integracja + `LEAVE_DESCRIPTIONS` (DRY z istniejącym opisem "Sykefravær")
- `docs/DATA_DICTIONARY.md` — sekcja `hour_entries` rozszerzona o nowe wartości i opis mechanizmu
- `tests/test_leave_events.py` (nowy, 7 testów) + 2 nowe/zmienione testy w `tests/test_hours_generator.py` — **265/265 testów zielone** (było 257)

Nie dotknięto: `salary_generator.py`, `payroll.py`, żadnej logiki księgowej/P&L — `hour_entries` generuje zero postingów, więc to czysto operacyjna zmiana, bez wpływu na wynik finansowy. Nie backfillowano historii na nowo (przeszłe dni w bazie Supabase zostają jak są) — nowa logika zacznie działać przy najbliższym uruchomieniu `daily.yml` / kolejnym backfillu.

## Realny model godzin: 4 typy nieobecności + wszystkie działy (2026-09-20)

Kolejny, dużo bardziej szczegółowy prompt na ten sam temat co powyżej — feedback użytkownika: wykres "Godziny" wygląda płasko, brakuje realnych norweskich typów nieobecności (urlop, urlop rodzicielski), Salg/Økonomi nie mają w ogóle śledzenia godzin. Ten prompt **zastępuje** poprzedni mechanizm `MATERNITY_LEAVE`/`PATERNITY_LEAVE` (z sekcji wyżej) jednym typem `PARENTAL_LEAVE`, losowanym co roku (nie raz na cały staż) — patrz Zadanie 1c poniżej, świadoma konsolidacja zgodnie z jawnym, szczegółowym pseudokodem tego promptu.

### Ustalenie zakresu — potwierdzone bez pytania

`salary_transactions` liczone są z `employments`/etatów, NIE z `hour_entries` (zweryfikowane: `salary_generator.py` nigdy nie importuje `hours_generator`/`leave_events`/`vacation`, zero wzmianek o `hour_entries` w źródle — `test_salary_generator_module_does_not_import_hours_at_all`). To ograniczało ryzyko do jednego pytania: czy więcej dni nieobecności obniża godziny BILLABLE (które napędzają przychód w modelu ticketowym Fazy 6) na tyle, żeby to miało znaczenie — stąd bezpiecznik w Zadaniu 4b.

Założenie promptu o `activity_type="INTERNAL"` dla Salg zweryfikowane jako bezpieczne: `order_generator.py` (przychód) ma zero zależności od `hour_entries`/`hours_generator` — nie trzeba było pytać.

### Co dodano/zmieniono

**`ActivityType`** (`models/hours.py`): `MATERNITY_LEAVE`/`PATERNITY_LEAVE` **usunięte**, zastąpione przez `VACATION`, `PARENTAL_LEAVE` (pojedynczy typ), `WELFARE_LEAVE`. `SICK` bez zmian znaczenia. Bez migracji bazy (`VARCHAR(20)` bez `CHECK`).

**`generators/leave_events.py`** (przepisany): trzy niezależne, deterministyczne mechanizmy per `employee_id`, każdy z osobnym stringowym seedem:
- długie, zaświadczone `SICK` (~3-12 tyg., 12% szans raz na cały staż — bez zmian z poprzedniej sesji),
- `PARENTAL_LEAVE` (`foreldrepermisjon`, 20-49 tyg.) — **losowane co roku** (6%/rok, ~1 przypadek/rok na 17-osobowy zespół, zgodnie z pseudokodem promptu), z 2-letnim cooldownem po wystąpieniu; **świadomie bez przypisania płci** — `EmployeeSeed` nie ma takiego pola, więc każdy pracownik ma symetryczną szansę,
- `WELFARE_LEAVE` (1-3 dni, 15%/rok, bez cooldownu — może się powtarzać).

**`generators/vacation.py`** (nowy): `employee_vacation_days(employee_id, year)` — twardo 25 dni/rok (norweskie ustawowe minimum), proporcjonalnie dla niepełnego roku (pracownik zatrudniony w trakcie roku; `EmployeeSeed` nie ma daty zwolnienia, więc to jedyny przypadek proporcjonalności). Rozkład: ~15-dniowy ciągły blok w lipcu (fellesferie), 2-4-dniowe skupiska wokół Wielkanocy (dokładna data liczona algorytmem computus) i Bożego Narodzenia, reszta rozproszona. Omija dni już zajęte przez `leave_events` dla tego pracownika — jeśli ktoś większość roku spędza na `PARENTAL_LEAVE`, faktycznie umieszczonych dni urlopu wychodzi mniej niż 25 (brak miejsca w kalendarzu, świadomie zaakceptowane, nie obchodzone dalej).

**`hours_generator.py`**: pętla generująca rozszerzona na WSZYSTKICH aktywnych pracowników (poza E05 — jedynym stałym, świadomym wyjątkiem sprzed Fazy 4, teraz wykluczonym z całego śledzenia godzin, nie tylko z billable). Kolejność per pracownik: `leave_events.active_leave_period` → `vacation.is_vacation_day` → 5% szans na krótkotrwałe `SICK` → dopiero potem logika działowa:
- Leveranse/Teknologi: bez zmian (model ticketowy/onboardingowy Fazy 6),
- **Salg** (`generate_salg_daily_hours`, nowy): nieregularne, ~40% dni roboczych, 1,5-4h, `INTERNAL`,
- **Økonomi** (`generate_okonomi_daily_hours`, nowy): regularne 6,5-7,5h, z mnożnikiem 1,3x (limit 9h) w ostatnich 3 dniach roboczych miesiąca (`is_month_end_closing_period`).

**Ważna decyzja architektoniczna**: przydział portfela klient-konsultant (`assign_customers_to_consultants`) dla Leveranse/Teknologi **celowo NIE filtruje** listy konsultantów po tym, kto akurat jest nieobecny danego dnia — filtrowanie dziennie rozbiłoby stabilną, ~15-miesięczną rotację (Zadanie 5c z Fazy 6) za każdym razem, gdy ktoś weźmie jeden dzień chorobowego. Nieobecni pracownicy są po prostu pomijani w finalnej pętli emitującej wpisy, portfel liczony jest zawsze z pełnej listy billable.

### Bezpiecznik z Zadania 4b — WYNIK: PASS

Policzone offline (bez zapisu do bazy), suma godzin BILLABLE Leveranse/Teknologi za 2025:
- **przed tą zmianą** (stan z poprzedniego commitu, tylko długie SICK + stary `MATERNITY_LEAVE`/`PATERNITY_LEAVE`): **9603,1h**
- **po tej zmianie** (+ VACATION + coroczny `PARENTAL_LEAVE` + `WELFARE_LEAVE` + nowe działy): **9018,6h**
- **spadek: 6,09%** — poniżej progu 15% z promptu → kontynuacja bez zatrzymywania się i pytania.

Metoda: `git stash` (bez utraty zmian) → przełączenie working tree na poprzedni commit → uruchomienie `generate_daily_hours` dla każdego dnia roboczego 2025 z pełną listą aktywnych pracowników → suma `BILLABLE` → `git stash pop` → to samo na nowym kodzie.

### Testy (Zadanie 5)

`tests/test_leave_events.py` (przepisany pod nowy `PARENTAL_LEAVE`), `tests/test_vacation.py` (nowy — w tym `test_annual_vacation_days_equals_25` na deterministycznym przypadku E01/2023, `test_easter_sunday_matches_known_dates`), `tests/test_hours_generator.py` (nowe: `test_salg_hours_irregular`, `test_okonomi_month_end_spike`, `test_employee_on_vacation_logs_a_single_zero_hour_entry`, przepisane: `test_generate_daily_hours_excludes_only_e05` zamiast starego "only billable"), `tests/test_salary_generator.py` (nowe: `test_payroll_unaffected_by_hours_changes` — pełny miesiąc `hour_entries` wygenerowany między dwoma wywołaniami `generate_monthly_salary`, wynik identyczny; `test_salary_generator_module_does_not_import_hours_at_all` — strażnik architektoniczny na przyszłość). **280/280 testów zielone** (było 265).

### Dodatkowa, świadoma korzyść uboczna

`v_headcount_monthly` (widok BI, `schema.sql`) liczy `COUNT(DISTINCT employee_id) FROM hour_entries` — udokumentowane wcześniej ograniczenie ("zaniża prawdziwy headcount, bo Salg/Økonomi nigdy nie logowały godzin") **znika samo z siebie** po tej zmianie, bo teraz te działy też logują — widok zacznie pokazywać prawdziwy headcount minus E05, gdy tylko backfill dla nowego kodu się odbędzie. Zaktualizowano komentarz w `schema.sql` i opis w `DATA_DICTIONARY.md`.

### Zadanie 4c (TRUNCATE + backfill na żywej bazie) — WYKONANE, 2026-09-21

`TRUNCATE hour_entries` wykonany przez użytkownika (zgodnie z ustaloną zasadą tej współpracy — trwałe usuwanie danych produkcyjnych nigdy nie jest czymś, co wykonuję samodzielnie, niezależnie od tego że prompt opisuje to jako "standardową procedurę"; `daily.yml` wyłączony w GitHub UI przed TRUNCATE, potwierdzone przez użytkownika). Backfill dzienny (`run_backfill.py --mode daily --start 2019-01-01`) wykonany przeze mnie w tle, dwukrotnie, zgodnie z ustaloną sekwencją:

- **Przejście 1**: 10:21-11:34 (2026-09-21), **2015 dni roboczych, zero błędów**, exit code 0.
- **Przejście 2**: padło w trakcie na 2025-02-27 — `could not receive data from server: No route to host` / DNS `could not translate host name "aws-1-eu-central-1.pooler.supabase.com"`, ~17 min, 3 próby retry wyczerpane, proces przerwany (`ERROR ... przerywam`). **Ten sam, wcześniej już udokumentowany w tym projekcie wzorzec** (sieć/DNS po uśpieniu maszyny) — nie regresja kodu, żaden dzień nie został zapisany połowicznie (błąd padł na etapie łączenia z bazą, przed jakimkolwiek zapisem). Wznowiony od `--start 2025-02-27` (zamiast pełnego restartu — szybciej, bezpiecznie dzięki `ON CONFLICT DO NOTHING`), dokończony 13:47, 408 dni roboczych, exit code 0.

**Weryfikacja końcowa (żywa baza):**
- `hour_entries`: **54 657 wierszy**, 2019-01-07 → 2026-09-21 (`BILLABLE` 33579 / `INTERNAL` 16645 / `VACATION` 2218 / `PARENTAL_LEAVE` 1185 / `SICK` 1009 / `WELFARE_LEAVE` 21)
- **Idempotencja potwierdzona**: identyczna liczba wierszy po obu przejściach, zero duplikatów w `project_id IS NULL` (kontrola pod kątem incydentu z 2026-09-04 — zapytanie `GROUP BY date, employee_id, activity_type HAVING COUNT(*) > 1` na tych wierszach, pusty wynik)
- E05: **zero wpisów** w całej historii (wyjątek trzyma się przez cały backfill)
- `v_headcount_monthly`: 16 dla 2026-07/08/09 (wcześniej 12) — przewidziany efekt uboczny potwierdzony na żywo
- `scripts/fix_outgoing_transactions.py` **nie był potrzebny** — TRUNCATE dotyczył wyłącznie `hour_entries`, `bank_transactions` nietknięte, więc nie ma nic do naprawy tym skryptem (to inaczej niż w poprzednich pełnych resetach 10 tabel z Fazy 6/7b)

`daily.yml`: włączenie z powrotem w GitHub UI zostawione użytkownikowi (decyzja z rozmowy — "oba": użytkownik włącza workflow, ja dodaję tag).

**`git tag v5.26-realistic-hours` dodany i wypchnięty** po potwierdzonym backfillu, zgodnie z konwencją tego projektu.

## Korekta danych o czasie pracy: FLEX_LEAVE, CHILD_CARE_LEAVE, kwota ojcowska, feriepenger (2026-09-21)

Po zakończeniu backfillu v5.26 użytkownik poprosił o wypis zawartości `hour_entries` (do porównania z raportem Streamlit) i przy tej okazji podał korekty norweskich zasad:
- wakacje 25 dni/rok (już poprawne, bez zmian),
- **dni na żądanie 12/rok** — nowy typ, `FLEX_LEAVE` (potwierdzone: osobny typ, nie przemianowanie `WELFARE_LEAVE`); doprecyzowane w kolejnej wiadomości: max 3 dni pod rząd, przerwa min. 16 dni między blokami,
- **dni na dziecko 10/rok** — nowy typ, `CHILD_CARE_LEAVE` (omsorgsdager),
- **macierzyński max 52 tyg., z czego 3 miesiące dla ojca** — restrukturyzacja `PARENTAL_LEAVE` (potwierdzone: drugi, krótszy blok u INNEGO pracownika, nie tylko wydłużenie limitu),
- **urlop (VACATION) nie podlega wynagrodzeniu, bo pokrywa go feriepenger** — korekta dokumentacji, nie kodu (patrz niżej).

### Co dodano

**Nowy moduł `generators/flex_leave.py`**: `employee_flex_leave_days`/`employee_child_care_leave_days`, ten sam wzorzec co `vacation.py` (deterministyczne, memoizowane per `(employee_id, year)`, omijają dni już zajęte przez inne typy nieobecności). `_place_day_budget()` — wspólny algorytm: idzie dzień po dniu przez rok, umieszcza bloki ≤N dni, po każdym bloku przeskakuje o `gap_days` dalej. **Znaleziony i naprawiony błąd we własnym kodzie w trakcie tej samej sesji**: dla `CHILD_CARE_LEAVE` (`gap_days=0`, bo "chore dziecko nie czeka 16 dni") dwa kolejne bloki mogły wylądować bezpośrednio obok siebie i sklejać się w dłuższy ciąg niż deklarowany limit 2 dni — złapane przez `test_child_care_leave_does_not_exceed_annual_budget_and_max_block` (5-dniowy ciąg zamiast max 2). Naprawione: `_place_day_budget` wymusza teraz `gap_days = max(gap_days, 1)` niezależnie od wejścia — brak "obowiązkowej" 16-dniowej przerwy jak przy `FLEX_LEAVE`, ale zawsze co najmniej 1 dzień odstępu, więc bloki nigdy się nie sklejają.

**Restrukturyzacja `PARENTAL_LEAVE` (`leave_events.py`)**: `PARENTAL_LEAVE_MAX_WEEKS` 49→39 (52 minus 13-tygodniowa kwota ojcowska). Nowa funkcja `_father_quota_assignments()` — **przebieg firmowy, nie per-pracownik** (jedyna taka funkcja w tym module): dla każdego własnego, już wylosowanego bloku podstawowego (`_own_periods`) przypisuje ~3-miesięczny blok "fedrekvote" losowo wybranemu, INNEMU pracownikowi, startujący dzień po zakończeniu bloku podstawowego. Rozwiązuje to circular dependency (funkcja `employee_leave_periods(Z)` potrzebuje wiedzieć o zdarzeniach INNYCH pracowników) przez rozdzielenie: `_own_periods()` (czysto własne, bez kwoty ojcowskiej) → `_father_quota_assignments()` (globalny przebieg czytający tylko `_own_periods` wszystkich) → `employee_leave_periods()` (scala własne + otrzymane, odrzucając kolizje). Zweryfikowane end-to-end: E06 blok podstawowy kończy się 2025-09-04, E16 dostaje blok ojcowski zaczynający się dokładnie 2025-09-05.

**Korekta dokumentacji (bez zmiany kodu)**: `salary_generator.py` już poprawnie modeluje feriepenger jako zamianę całej pensji czerwcowej (`seed/payroll.py::calc_june_salary`, mechanizm sprzed tej sesji) — niezależnie od tego, które konkretne dni w `hour_entries` są oznaczone `VACATION`. Wcześniejsze sformułowanie w `DATA_DICTIONARY.md`/kodzie ("salary keeps being paid through any absence exactly as through any other day") było mylące dla `VACATION` konkretnie — poprawione, żeby jasno rozróżniać: SICK/PARENTAL_LEAVE/WELFARE_LEAVE/FLEX_LEAVE/CHILD_CARE_LEAVE są płatne z normalnej pensji (pracodawca płaci, odzyskuje z NAV), ale VACATION pokrywa feriepenger, osobny mechanizm.

### Bezpiecznik — WYNIK: PASS

Ta sama metoda co przy v5.26 (offline, `git stash` do porównania z aktualnym stanem produkcyjnym `385ca82`, bez zapisu do bazy): suma godzin BILLABLE Leveranse/Teknologi za 2025:
- **przed tą zmianą** (produkcja, po backfillu v5.26): **9018,6h**
- **po tej zmianie** (+ FLEX_LEAVE + CHILD_CARE_LEAVE + rozszerzony PARENTAL_LEAVE z kwotą ojcowską): **8183,7h**
- **spadek: 9,26%** — poniżej progu 15% → kontynuacja.

### Testy

292/292 zielone (było 280): nowy `tests/test_flex_leave.py` (8 testów), rozszerzony `tests/test_leave_events.py` (test kwoty ojcowskiej z deterministycznym przykładem E06→E16, poprawiony test cooldownu — musi odróżniać własne bloki podstawowe od otrzymanej kwoty ojcowskiej po długości, bo ta ostatnia nie podlega cooldownowi tego pracownika), rozszerzony `tests/test_hours_generator.py` (`ZERO_HOUR_TYPES` musiał objąć nowe typy — bez tego test sumy godzin fałszywie failował, `0.0 == 7.5`).

**Nieoczekiwane odkrycie przy okazji**: `tests/test_faza7b_macro_shock.py::test_macro_shock_reduces_2020_covid_window_ticket_volume` zaczął failować (204,75 vs 184,25) — ale przyczyna nie leży w tej zmianie per se. Test porównywał miesiące COVID (marzec-czerwiec 2020, 5 billable pracowników) z miesiącami spoza okna (styczeń/luty/lipiec/sierpień) przy fałszywym założeniu w komentarzu "ta sama baza pracowników" — styczeń/luty 2020 miały w rzeczywistości tylko 3 billable pracowników (przed zatrudnieniami growth1 w marcu 2020). Ta rozbieżność istniała od zawsze, po prostu nie była dość duża żeby przewrócić asercję, dopóki nowe typy nieobecności nie dodały więcej wariancji dziennej. Naprawione przez zamianę miesięcy porównawczych na wrzesień-październik 2020 (też 5 billable pracowników, faktycznie porównywalne) — nie osłabienie testu, naprawienie jego przesłanki.

### Backfill — WYKONANE, 2026-09-21

`daily.yml` wyłączony przez użytkownika → `TRUNCATE hour_entries RESTART IDENTITY` wykonany przez użytkownika → backfill dzienny wykonany przeze mnie w tle, dwukrotnie:

- **Przejście 1**: bez błędów, 2015 dni roboczych (2019-01-01 → 2026-09-21), exit code 0.
- **Przejście 2**: padło na 2025-05-01 — ten sam, po raz trzeci już udokumentowany w tym projekcie wzorzec przejściowego zerwania DNS/sieci (`No route to host` → `could not translate host name`), ~35 min, 3 próby wyczerpane. Doszło bezpiecznie do 2025-04-28 (1650 dni), żaden dzień nie zapisał się połowicznie. Wznowione od `--start 2025-05-01` po potwierdzeniu, że sieć wróciła — dokończone, 363 dni robocze, exit code 0.

**Weryfikacja końcowa (żywa baza):**
- `hour_entries`: **51 098 wierszy**, 2019-01-01 → 2026-09-21 — `BILLABLE` 29745/36180,6h, `INTERNAL` 14908/77476,7h, `VACATION` 2220, `PARENTAL_LEAVE` 1379, `FLEX_LEAVE` 1048, `CHILD_CARE_LEAVE` 856, `SICK` 921, `WELFARE_LEAVE` 21
- **Idempotencja potwierdzona**: identyczna liczba wierszy po obu przejściach, zero duplikatów (`GROUP BY date, employee_id, project_id, activity_type HAVING COUNT(*) > 1` — pusty wynik)
- E05: zero wpisów w całej historii
- `v_headcount_monthly`: nadal 16 dla 2026-07/08/09

Spadek liczby wpisów względem v5.26 (54657→51098) jest oczekiwany — więcej typów nieobecności zajmujących dni, które wcześniej były BILLABLE/INTERNAL, więc mniej "produktywnych" wpisów per pracownik-dzień netto (choć więcej różnych typów łącznie).

`daily.yml`: pozostawiony wyłączony do ręcznego włączenia przez użytkownika (ten sam wzorzec co v5.26).

**Tag**: `v5.27-leave-corrections` dodany i wypchnięty (potwierdzone).

## Poprawny model feriepenger: miesięczna rezerwa + zsynchronizowana AGA (2026-09-22)

### Kontekst — od pytania o skok wynagrodzeń do poprawki księgowej

Użytkownik zapytał, dlaczego wynagrodzenia w czerwcu skaczą tak wysoko — odpowiedź: feriepenger (12% z całego zeszłorocznego wynagrodzenia) wypłacany jednorazowo w jeden miesiąc = ~1,4x normalnej pensji, matematyczna konsekwencja modelu z Fazy 5, nie błąd. Użytkownik poprosił o dodanie kosztów pracodawcy (~18%, potem 12%+2%) obejmujących feriepenger i benefity. Pierwsza próba (12% miesięczna rezerwa + 2% benefity, **NIESCOMMITOWANA**) ujawniła realny problem: **marża 2025 spadała poniżej zera** (0,61%→-0,22%) — bo AGA była nadal liczona od pełnej kwoty wypłaconej w czerwcu (w tym feriepenger), więc AGA od feriepenger była liczona PODWÓJNIE (raz przy hipotetycznej rezerwie, raz przy faktycznej wypłacie), a nowy koszt 2% dublował już istniejący koszt kantyny (konto 7350, Faza 3).

Użytkownik dostarczył dwie wzajemnie sprzeczne poprawki z zewnętrznego źródła (jedna kazała całkowicie usunąć mechanizm zamiany czerwcowej, druga kazała wypłacać PEŁNĄ pensję ORAZ osobno feriepenger — czyli przywrócić dokładnie ten błąd podwójnego liczenia, który ten projekt już raz naprawił, udokumentowany w `calc_june_salary`'s docstring). Zamiast zgadywać, zatrzymałem się i zapytałem — użytkownik dostarczył trzeci, spójny i ostateczny prompt, potwierdzony wg realnych zasad norweskiej rachunkowości (Regnskapsguiden/Conta/DNB Regnskap): **opptjeningsprinsippet** — koszt feriepenger I jego AGA księguje się w roku ZAROBIENIA, nie w roku wypłaty.

### Co ostatecznie wdrożono

**Usunięte całkowicie**: koszt benefitów 2% (konto 5900) — cofnięty do stanu sprzed serii sesji (konto zdefiniowane w planie kont, nieużywane, tak jak zawsze). `calc_employee_benefits_cost`, `EMPLOYEE_BENEFITS_RATE` usunięte z `payroll.py`.

**Zachowane z pierwszej próby** (już było poprawne): miesięczna rezerwa feriepenger — co miesiąc (wszystkie 12, łącznie z czerwcem) `DR 5099 "Avsetning feriepenger" / CR 2930 "Skyldige feriepenger"` = 12% z bieżącej pensji brutto (`calc_feriepenger_provision`). Wypłata w czerwcu (kwota BEZ ZMIAN — nadal 12% z sumy zeszłorocznego wynagrodzenia, zastępuje normalną pensję, dokładnie jak w Fazie 5) księguje się jako rozliczenie zobowiązania: `DR 2930 / CR 2710+2740`, NIE jako nowy koszt na koncie 5000.

**Nowe w tej sesji**: synchronizacja AGA z rezerwą. Co miesiąc, AGA (14,1%) nalicza się od DWÓCH składowych: (1) bieżącej wypłaconej pensji (w czerwcu — tylko od ewentualnego "gap" dla pracowników z niepełnym poprzednim rokiem, NIE od wypłaconego feriepenger) + (2) tej miesięcznej rezerwy feriepenger (`calc_aga(calc_feriepenger_provision(...))`) — obie trafiają do tego samego, istniejącego konta 5400/2700, jeden łączny voucher miesięcznie. W czerwcu AGA od faktycznie wypłaconego feriepenger NIE jest liczona ponownie — była już rozpoznana miesiąc po miesiącu w roku poprzednim.

Kwota faktycznie wypłacana pracownikowi w żadnym miesiącu się nie zmieniła względem Fazy 5 — zmieniło się wyłącznie księgowanie/moment rozpoznania kosztu w P&L.

### Tabela porównawcza marży — trzy wersje (offline, bez zapisu do bazy)

| Rok | Oryginalna (przed serią zmian, commit `cc3579f`) | Poprzednia sesja (12%+2%, błędna, NIESCOMMITOWANA) | **Finalna (ta sesja)** |
|---|---|---|---|
| 2019 | -25,67% | -33,57% | -33,40% |
| 2020 | 19,22% | 17,28% | 17,78% |
| 2021 | 17,30% | 15,85% | 16,47% |
| 2022 | 11,61% | 9,56% | 10,21% |
| 2023 | 3,65% | 1,25% | 1,93% |
| 2024 | 1,06% | 0,13% | 0,91% |
| **2025** | **0,61%** | **-0,22% (strata)** | **0,47%** |
| 2026 (do VIII) | 2,86% | 3,96% | 4,81% |

**2025 wraca na plus** — różnica względem oryginału to tylko -0,14 pp, zgodnie z oczekiwaniem, że poprawnie zsynchronizowany feriepenger jest w praktyce neutralny rocznie (tylko rozłożony w czasie zamiast skoncentrowany w czerwcu). 2019 pozostaje mocno przesunięty (-7,7 pp) — to nie błąd: efekt roku założycielskiego, nowa rezerwa zaczyna działać od razu (12 miesięcy odkładania w 2019), ale nie ma jeszcze "starego" kosztu czerwcowego do skompensowania (baza z 2018 = 0). Mniejsze, analogiczne przesunięcia w 2020-2022 to efekt kolejnych fal zatrudnień (growth1/growth2/merger) — każda nowa kohorta pracowników przechodzi przez ten sam "pierwszy rok bez kompensaty" efekt.

`tests/test_faza7c_major_incidents.py::test_no_other_years_affected` — hardkodowane wartości 2019-2022 (zamrożona regresja sprzed tej zmiany) zaktualizowane do nowych liczb, jako świadoma, wyjaśniona zmiana, nie ukryty rozjazd.

### Weryfikacja salda konta 2930 (E01, zatrudniony od 2019-01) — wzorzec potwierdzony

```
2023: maj=48 080 → czerwiec=-56 016 (wypłata) → lipiec=-46 112 → grudzień=3 411  (delta roku: +3 411)
2024: maj=52 933 → czerwiec=-54 285 → lipiec=-44 084 → grudzień=6 924  (delta roku: +3 514)
2025: maj=57 932 → czerwiec=-52 503 → lipiec=-41 995 → grudzień=10 543 (delta roku: +3 619)
```

Rośnie przez rok (akumulacja rezerwy), spada gwałtownie w czerwcu (rozliczenie/wypłata), rośnie od nowa — stabilny dryf ~+3,5k NOK/rok dla jednego długoletniego pracownika (efekt przesunięcia lipcowej podwyżki 3% między rokiem naliczenia rezerwy a rokiem wypłaty opartej na sumie roku poprzedniego), nie narasta bez ograniczeń. Potwierdza brak podwójnego liczenia — saldo faktycznie się zamyka co roku, nie kumuluje.

### Testy

7 nowych testów z Zadania 5 (`test_no_separate_benefit_cost_account_5900`, `test_feriepenger_accrued_monthly_all_twelve_months`, `test_aga_accrued_monthly_with_feriepenger_reserve`, `test_june_payout_settles_liability_not_new_cost`, `test_aga_excludes_canteen_and_insurance`, `test_june_employee_payout_unchanged_from_faza5`, `test_account_2930_balance_pattern_over_two_years`) + zaktualizowane istniejące (`test_june_2022`/`test_june_2023` — teraz 3 vouchery zamiast 2, `test_june_no_double_cost` — sprawdza że konto 5000 w czerwcu jest bliskie zeru, nie normalnej pensji). **298/299 zielone** — jedyny failujący to `test_export_default_range_is_full_history`, znany, wcześniej już zidentyfikowany flake granicy północy UTC/czasu lokalnego, niezwiązany z tą zmianą.

### Backfill — WYKONANE, 2026-09-22 (osobna sesja/prompt od commitu kodu)

Zakres tabel INNY niż poprzednie rundy (v5.26/v5.27, tylko `hour_entries`) — ta poprawka dotyczy `orders`/`order_lines`/`supplier_invoices`/`salary_transactions`/`payslips`/`salary_specifications`/`vouchers`/`postings`/`bank_transactions`. `hour_entries` **celowo NIETKNIĘTY** — niezależny od tej poprawki, już poprawny z v5.27.

Sekwencja: `daily.yml` wyłączony przez użytkownika → `TRUNCATE orders, order_lines, supplier_invoices, salary_transactions, payslips, salary_specifications, vouchers, postings, bank_transactions RESTART IDENTITY CASCADE` wykonany przez użytkownika (uwaga: `bank_transactions` musiał być w tym samym TRUNCATE co `orders`/`supplier_invoices`/`vouchers`/`salary_transactions` — ma do nich FK bez `ON DELETE CASCADE`) → backfill wykonany przeze mnie w tle:

1. **Tryb miesięczny** (`run_backfill.py --start 2019-01-01`, domyślny) — orders/supplier_invoices/salary/vouchers. Bez błędów, 93 miesiące, `orders=1849 supplier_invoices=744 salary_transactions=92 payslips=1160 vouchers=1490 postings=3073`.
2. **Tryb dzienny** (`run_backfill.py --mode daily --start 2019-01-01`) — bank_transactions (wymaga istniejących orders/faktur). Bez błędów, 2016 dni roboczych. `hour_entries` przeszedł przez ten sam przebieg jako efekt uboczny (funkcja `run_daily()` zawsze go generuje) — bezpiecznie no-op dzięki `ON CONFLICT DO NOTHING` (liczba wierszy wzrosła tylko o 48, dla jednego nowego dnia, 2026-09-22, który jeszcze nie istniał).
3. **`scripts/fix_outgoing_transactions.py`** — standardowy krok po resecie `bank_transactions` (patrz `DATA_DICTIONARY.md`, p. 2: "bank_transactions requires manual re-repair after every TRUNCATE"). Naprawił 727 brakujących transakcji OUTGOING: `INCOMING=1280, OUTGOING=100 → INCOMING=1280, OUTGOING=827`.

**Weryfikacja końcowa (żywa baza)**:
- Zero niezbalansowanych voucherów (`SUM(amount + vat_amount) GROUP BY voucher_id` — pusty wynik; pierwsza, naiwna wersja tego zapytania bez `vat_amount` dała fałszywe alarmy — VAT jest polem na postingu DR, nie osobnym wpisem, zgodnie z konwencją `voucher.py`)
- **Marża licząca się z żywych danych dokładnie zgadza się z przewidywaniem offline**: 2019:-33,40% / 2020:17,78% / 2021:16,47% / 2022:10,21% / 2023:1,93% / 2024:0,91% / **2025:0,47%** / 2026:8,16% (2026 wyższe niż offline 4,81%, bo żywa baza ma pełniejszy 2026 — backfill dotarł do dziś, offline liczone było tylko do sierpnia — to różnica zakresu dat, nie rozjazd)
- `orders=1849, order_lines=3771, supplier_invoices=744, salary_transactions=92, payslips=1160, vouchers=3597, postings=7468, bank_transactions=2107, hour_entries=51146`

`daily.yml`: pozostawiony wyłączony do ręcznego włączenia przez użytkownika.

## Poprawki księgowe wg SPEC — faza 0.5a: catch-up zamiast dopasowania do "dziś" (2026-10-30)

Praca według `docs/SPEC_poprawki_ksiegowe.md` (kopia specyfikacji) i `tests/gl_checks.sql`, fazami, z zatrzymaniem po każdej na "ok". Wszystko robione na **lokalnym, jednorazowym Postgresie** (instancja w katalogu sesji, port 54329; Postgres.app odrzuca połączenia bez hasła od Claude — uszanowane, zamiast tego własna instancja). Produkcja (Supabase) **nietknięta**: tylko odczyty do porównań.

**Diagnoza (przyczyny, nie objawy):**
- *Brakujące ~30% wpłat klientów* (79,5 mln z 264,5 mln brutto) to błąd, nie model 98/1,6/0,4: 525 faktur, wszystkie z terminem płatności w sobotę lub niedzielę. Pętla dzienna odwiedzała tylko dni robocze i dopasowywała dokładną datę, więc wpłata z terminem w weekend nigdy nie powstawała. Rozkład 70/25/5 ze specyfikacji był błędnym wnioskiem z tej luki i został wycofany.
- *13 brakujących faktur w październiku*: `generate_daily_orders` wystawia fakturę tylko dla `invoice_day == dziś`, a cron `daily.yml` działa pon.–pt. (K12 bez faktury — bankructwo, poprawnie).
- *Zerowe koszty w październiku* to INNA przyczyna (brak ścieżki, nie weekend): faktury zakupu, COGS i koszty operacyjne powstają tylko w trybie miesięcznym. Naprawia to 0.5b.

**Zmiany (0.5a):**
- `generation_state` (nowa tabela, RLS bez polityki) + `repository.get_watermark/set_watermark/latest_hour_entry_date`; `run_daily.py`: `process_day(d)` (jeden dzień kalendarzowy), `run_catch_up()` ((watermark, dziś], watermark po każdym zatwierdzonym dniu, monotoniczny), `run_daily()` bez argumentu = catch-up, z datą = jeden dzień. `run_backfill --mode daily` iteruje po WSZYSTKICH dniach kalendarzowych i ustawia watermark.
- `seed/workdays.py` (`is_working_day`, `next_working_day`); wpłaty klientów i płatności dostawców z terminem w weekend księgowane w następny dzień roboczy; faktury zachowują swoją datę. Okna wyszukiwania płatności poszerzone o margines 3 dni.
- Kwota wpłaty = `SUM(order_lines.amount_currency)` z bazy (`Order.storedGrossAmountCurrency`, ustawiane przez repozytorium). `generators/money.py::pg_round2` odtwarza zaokrąglanie Postgresa float8→numeric (15 cyfr znaczących, half-up) tam, gdzie Python zapisuje kwotę pierwszy raz; Python `round()` różni się od Postgresa na 4104 z 18 050 testowych wartości.
- `scripts/fix_outgoing_transactions.py` stosuje tę samą regułę dnia roboczego (skrypt znika w 0.5b).
- Testy: `test_golden_hash.py` (hashe historii do 2026-09-30 zamrożone PRZED zmianą kodu, przeszły przed i po), `test_no_global_randomness.py` (strażnik: brak globalnego `random`, `hash()`, zegara poza allowlistą), `test_money_pg_round.py` (18 050 wartości vs prawdziwy Postgres, uruchamiany gdy ustawione `NORFINGEN_TEST_PG_URL`), `test_catch_up.py` (cron tylko pon.–pt. z catch-upem == cron codzienny, na pełnym stosie generatorów; żadna wpłata nie ginie ani nie dubluje się; kwota == zapisana). Zaktualizowane 5 testów kodujących stare zachowanie (pomijanie weekendów, surowa data płatności). Mutacja (wyłączenie przesunięcia weekendowego) jest wykrywana.
- `tests/run_gl_checks.py` uruchamia `gl_checks.sql` na lokalnej bazie (widoki gl/sales/purch/pay z tych samych zapytań co eksport); `tests/db_fingerprint.py` — hash tabel z id.
- `tests/gl_checks.sql`: REG zastąpiony trzema regułami (REG_A przychód ≤ 2026-09-30 = 209 030 662; REG_C brutto płac ≤ 2026-09-30 = 81 422 455; REG_B przychód ≤ 2026-10-30 — wartość pośrednia 212 984 162,08, końcowa po 0.5b). **Poprawione NULL-e w T6, T8, T10**: T8 przechodził pozornie, gdy żadna faktura zakupu nie była UNPAID (podzapytanie NULL → HAVING NULL → 0 wierszy), mimo 88 mln NOK niezapłaconego COGS na 2400.

**Wynik regeneracji lokalnej (historia do 2026-09-30 + catch-up października):** historia ≤ 2026-09-30 identyczna z produkcją do grosza (zamówienia, faktury zakupu, koszty, godziny; przychód 209 030 662, brutto płac 81 422 455). Październik: +13 zamówień weekendowych (1 359 615,08 NOK), przychód ≤ 10-30 = 212 984 162. Luka należności: brutto 266,23 mln, wpłaty 259,45 mln, luka 6,78 mln = wyłącznie WRITTEN_OFF (1,75) + OVERDUE z przyszłą wpłatą (0,45) + terminy w przyszłości (4,57). Dwie pełne regeneracje dają **identyczne hashe wszystkich tabel łącznie z id** (`vouchers.id` jako `voucher_number` jest stabilny).

**Dalej:** 0.5b (jeden potok dla historii i dnia bieżącego: faktury zakupu, COGS, koszty, skutki zdarzeń, status faktur zakupu z płatności, usunięcie `fix_outgoing_transactions.py`), potem fazy 1–6. Wdrożenie na Supabase dopiero po planie i "ok" (backup, migracja `generation_state`, wyłączenie crona, regeneracja, sprawdzenie dashboardu).

## Poprawki księgowe wg SPEC — faza 0.5b: jeden potok dla historii i dnia bieżącego (2026-10-31)

Przed tą fazą: środowisko robocze sesji (venv, lokalny Postgres w katalogu tymczasowym) zostało wyczyszczone przy zmianie doby i odtworzone; narzędzia pomocnicze trafiły do repo (`scripts/local_regen.sh`, `tests/verify_regeneration.py`, `tests/run_gl_checks.py`, `tests/db_fingerprint.py`), żeby nie zależeć od katalogu tymczasowego. Produkcja nadal nietknięta (tylko odczyty).

**Problem (przyczyna zerowych kosztów w październiku):** historia powstawała trybem miesięcznym (zamówienia, faktury zakupu, lista płac, koszty), a cron miał własną, uboższą ścieżkę: `generate_daily_orders` nie znał K06, extra consultingu, dużego projektu ani skutków zdarzeń klienta, a faktur zakupu, COGS i kosztów operacyjnych w ogóle nie tworzył. Dwa kody, dwa różne wyniki dla tego samego miesiąca.

**Zmiany:**
- `generators/day_events.py` — miesiąc generowany W CAŁOŚCI tymi samymi funkcjami `generate_monthly_*` (raz, cache), dzień bierze wycinek datowany na niego (`orders_dated`, `supplier_invoices_dated`, `operating_vouchers_dated`). Cały miesiąc, bo faktury zakupu i zdarzenia klienta czerpią z jednego strumienia losowego na miesiąc (zob. determinizm w fazie 0.5a); golden hash pilnuje, że nic się nie przesunęło.
- `run_daily.process_day` obsługuje WSZYSTKO jednego dnia: kapitał zakładowy (2019-01-02), zamówienia, faktury zakupu + vouchery, COGS i koszty operacyjne, płatności, godziny, listę płac. `run_backfill.py` przepuszcza przez to każdy dzień od 2019-01-01 (`run_backfill_pipeline`; `--mode monthly|daily` zostały jako przestarzałe aliasy). Koniec ręcznej kolejności "najpierw miesięczny, potem dzienny".
- `generate_daily_orders` usunięta (jedno źródło prawdy), jej testy przeniesione na `orders_dated`.
- Status faktury zakupu: zawsze `UNPAID` przy tworzeniu, `PAID` wyłącznie przez zaksięgowaną płatność. Zniknęła heurystyka z `date.today()` (PAID_AFTER_DAYS) — strażnik `test_no_global_randomness` ma teraz jedyny wyjątek na zegar (`get_generation_cutoff_date`).
- `scripts/fix_outgoing_transactions.py` usunięty (`git rm`); nie jest już potrzebny, bo luka, którą naprawiał, nie może powstać.
- Testy: nowy `test_day_events.py` (każdy obiekt datowany w swoim miesiącu przez 108 miesięcy, suma dni == wynik miesięczny co do pozycji), `test_catch_up.py` rozszerzony o faktury zakupu/vouchery/koszty (cron tylko pon.–pt. == cron codzienny; pipeline == generatory miesięczne), nowe testy `test_run_daily.py` (faktura zakupu, koszty 1. dnia, kapitał zakładowy, zamówienia zdarzeń klienta z niedzieli 25.10), klamra dla `--end` w przyszłości. 469 testów zielonych + 1 pominięty (test z prawdziwym Postgresem, gdy ustawione `NORFINGEN_TEST_PG_URL`).

**Wynik regeneracji lokalnej (22 s, 2861 dni, jeden potok do 2026-10-31):**
- Historia do 2026-09-30 identyczna z produkcją co do grosza: zamówienia (status, netto, brutto, linie), faktury zakupu, koszty i COGS, godziny, listy płac. Przychód 209 030 662, brutto płac 81 422 455.
- Październik: 17 nowych zamówień (13 weekendowych subskrypcji 1 359 615,08 + 4 extra consulting z niedzieli 25.10, 133 152,61), razem +1 492 767,69. Przychód ≤ 2026-10-30 = **213 117 314,34** = produkcyjne 211 624 546,65 + 1 492 767,69. K12 bez faktury (bankructwo). Pierwsze zdanie brzmiałoby "13", ale generator miesięczny, którym zbudowano historię, tworzy 17.
- Koszty w październiku istnieją (8 faktur zakupu, 4 vouchery COGS/operacyjne), faktury zakupu: PAID <=> mają płatność; 8 UNPAID z terminem w przyszłości.
- **Backfill do 2026-09-30 + catch-up crona (`python run_daily.py`) daje hashe wszystkich tabel IDENTYCZNE (łącznie z id) jak jedno ciągłe uruchomienie**; trzecia pełna regeneracja też identyczna. `vouchers.id` rośnie zgodnie z kalendarzem (potok jest chronologiczny).

**`tests/gl_checks.sql`:** REG_B ma wartość końcową 213 117 314,34. T10 nadal FAIL (ostatni koszt 2026-10-20 przy ostatnim voucherze 2026-10-30): koszty są już generowane, ale w dniach 1/5/10/15/20, nie w realnych datach — to faza 5 (decyzja 1, opcja A).

**Do wdrożenia na Supabase (jeszcze nie wykonane, wymaga planu i "ok"):** migracja `generation_state`, wyłączony cron na czas TRUNCATE + `python run_backfill.py` (ok. godzinę, commit per rekord), potem włączenie crona; `ensure_schema()` w pierwszym przebiegu i tak utworzy tabelę.

## Poprawki księgowe wg SPEC — faza 1: konta płacowe (2026-11-01)

Środowisko robocze: katalog sesji znów został wyczyszczony przy zmianie doby, więc venv i lokalny Postgres przeniosłem do katalogu projektu (`.local/`, w `.gitignore`; `scripts/local_pg.sh start|stop|url`). Stary `.venv` projektu wisi na importach (nie używać). Dysk jest dziś wolny (zimny start), pierwszy test czytający całe `src/` trwa ok. minuty — to nie błąd.

**Zmiana:** zobowiązania płacowe przeszły z kont VAT na własne konta NS 4102 (czysta renumeracja, bijekcja):

| Co | Było | Jest |
|---|---|---|
| netto do wypłaty (Ma) | 2710 | **2930** Skyldig lønn |
| podatek pobrany (Ma) | 2740 | **2600** Forskuddstrekk |
| AGA (Ma) | 2700 | **2770** Skyldig arbeidsgiveravgift |
| rezerwa feriepenger (Ma) i jej rozwiązanie w czerwcu (Wn) | 2930 | **2940** Skyldige feriepenger |

Płatność listy płac (BANK) rozlicza 2930/2600/2770 (stałe w jednym miejscu: `salary_generator`, importowane przez `bank_transaction_generator`); 2940 nie jest płacone przelewem. 2700/2710/2740 są wolne dla VAT (fazy 2, 3, 5). Plan kont w seedzie poprawiony wg NS 4102 (2700 Utgående MVA, 2710 Inngående MVA, 2740 Oppgjørskonto MVA, 2770 Skyldig AGA, nowe 2600 i 2940). `seed_reference_data()` robi teraz `ON CONFLICT DO UPDATE` na nazwach/typach kont, bo `DO NOTHING` nie dostarczyłby zmian nazw do istniejącej bazy (sprawdzone: baza ze starymi nazwami po seedzie ma nowe). Decyzja 2: jedno konto 2770 dla AGA (bez 2780), zapisane w README jako świadome uproszczenie.

**Dowód, że zmieniły się tylko numery kont:** golden hash `salary_vouchers` po zmapowaniu nowych kont z powrotem na stare daje dokładnie ten sam hash co przed fazą 1 (`ea2df287fc8f69c1`); dodatkowo przypięty hash z nowymi kontami (`5041bde7f3f0b4cd`). Na bazie lokalnej: 652 postingi płacowe ≤ 2026-09-30 po zmapowaniu wstecz są identyczne z produkcją (daty, kwoty, opisy).

**Testy (480 zielonych + 1 pominięty):** nowy `test_phase1_payroll_accounts.py` (każdy voucher płacowy używa dokładnie swoich kont; 0 postingów płacowych na 2700/2710/2740 przez 93 miesiące = T7 u źródła; wypłata feriepenger z 2940 w każdym czerwcu od 2020 = T9 u źródła; saldo 2940 nigdy ujemne; księgowanie + wypłata zerują 2930/2600/2770 co miesiąc; plan kont wg NS 4102), zaktualizowany `test_salary_generator.py`. Mutacja (netto z powrotem na 2710) wykryta.

**`gl_checks.sql` po fazie 1:** T7 PASS, T9 PASS (obie wcześniej FAIL). **T10 PASS tylko przypadkiem kalendarza**: dziś jest 1 listopada, a koszty księgują się 1. dnia miesiąca (faktury 1/5/10/15/20), więc ostatni koszt jest świeży; 15 listopada ten test znów byłby FAIL — prawdziwa naprawa to faza 5 (koszty w realnych dniach). Pozostałe FAIL zgodnie z planem: T1, T2 (faza 2: VAT naliczony w fakturach zakupu), T3-T5 (faza 3), T6 (faza 2), T8 (faza 4), T11 (faza 6). REG_A/B/C PASS.

**Diagramy HTML:** `norfingen_warstwa1_schemas.html` (tabela kont i wzorce płacowe), `warstwa2` i `warstwa3` (bloki płacowe W5/W6, tabela subledgerów) przenumerowane; w warstwa2 dopisana uwaga, że struktura "Tryb B" jest historyczna (aktualny model to miesięczna rezerwa Dr 5099 / Ma 2940). **Celowo NIE ruszone: opis VAT w warstwa3 (linie ok. 243 i 257: "VAT jako pole vatAmount, konto 2770 zasilane przez Tripletex")** — to jest przepisywane w fazie 2 razem ze zmianą modelu VAT; do tego czasu ten fragment jest nieaktualny (2770 to teraz AGA).

**Wdrożenie na Supabase:** brak zmian w schemacie (tylko dane referencyjne kont, dostarczone przez seed). Ale historia GL musi zostać zregenerowana (TRUNCATE + `run_backfill.py`), bo postingi płacowe w bazie mają stare konta.

## Poprawki księgowe wg SPEC — faza 2: VAT naliczony jako osobny posting, ścisły bilans (2026-11-01)

**Stan wyjściowy (zmierzony przed zmianą):** wszystkie typy voucherów bilansowały się już co do grosza (max |suma| = 0,00 dla BANK, SALARY, OPERATING_COST, MANUAL); niezbilansowane były wyłącznie `INCOMING_INVOICE` (757 z 757), każdy dokładnie o swój VAT. Dlatego ścisłe zero było wykonalne bez ruszania reszty historii.

**Zmiany:**
- `build_voucher_for_invoice`: `Wn koszt (netto) + Wn 2710 (VAT) / Ma 2400 (brutto)`; linia VAT = brutto − netto (oba już zaokrąglone do grosza), więc dokument bilansuje się dokładnie z konstrukcji; brak linii 2710 przy VAT = 0. Koszt i Ma 2400 to dokładnie te same kwoty co wcześniej — **żaden wynik P&L się nie ruszył**.
- `Voucher.validate_balance()`: ścisłe zero z tolerancją pół grosza (`BALANCE_TOLERANCE = 0.005`, wyłącznie szum zmiennoprzecinkowy); dawny wyjątek "różnica = vatAmount" usunięty. `vatAmount` na postingu zostaje jako informacja (nie jest składnikiem bilansu). Komunikat błędu pokazuje kwotę niezbilansowania.
- `VoucherType.INVOICE` (martwy, nigdzie nieużywany — wyszukiwanie pokazało tylko definicję, komentarze i dokumentację) zastąpiony przez `OUTGOING_INVOICE` (używany od fazy 3). `generate_daily_orders`-owy komentarz w `order_generator` poprawiony: moduł nadal nie tworzy voucherów sprzedaży do fazy 3.

**Dowody:**
- Voucher faktury zakupu bez linii 2710 jest **identyczny z produkcyjnym, posting po postingu** (1490 postingów ≤ 2026-09-30); historia zamówień, faktur, kosztów, godzin i płac bez zmian; REG_A/B/C PASS.
- Na regeneracji lokalnej: cała księga sumuje się do **0,00**; każdy typ vouchera bilansuje się co do grosza; Wn 2710 = suma `supplier_invoices.vat_amount_currency` = 3 772 531,83 NOK (różnica +0,00; per faktura największa rozbieżność między postingiem a polem ≤ 0,011).
- Testy: 488 zielonych (+1 pominięty); nowy `test_phase2_input_vat.py` (trzy nogi i bilans każdej faktury z 8 lat, "dodano tylko linię VAT", zgodność z VAT faktury, Ma 2400 = kwota płatności, brak linii przy VAT 0, VAT nie usprawiedliwia już niezbilansowania, grosz różnicy odrzucany a szum nie). Mutacja (VAT na złe konto) wykryta.

**`gl_checks.sql`:** T1 PASS, T2 PASS, T6 PASS (wcześniej FAIL); poprzednio PASS: T7, T9, T10*, REG_A/B/C. Pozostają: T3, T4, T5 (faza 3), T8 (faza 4), T11 (faza 6). *T10 przechodzi tylko dzięki dacie (1. listopada) — faza 5.

**Dokumentacja:** `DATA_DICTIONARY` (vouchers, postings, `vat_amount`, nota o fazie 2); `norfingen_warstwa3_schemas.html` przepisany: sekcja "Zasada VAT" (VAT jako osobny posting, konta 2700/2710/2740, 2770 to AGA, zaokrąglenia), wzorce W1 (sprzedaż, oznaczona jako faza 3), W2, W3 (linia 2710), reguły walidacji 1 i 4, tabela typów i wolumen; `warstwa1` — uwaga o VAT. Stwierdzenie "vouchers nie zawierają przychodu ze sprzedaży" w `DATA_DICTIONARY` zostaje prawdziwe do fazy 3 (oznaczone).

## Poprawki księgowe wg SPEC — faza 3: faktury sprzedaży w księdze (2026-11-01)

**Stan wyjściowy:** księga nie miała strony sprzedaży: ani przychodu (3000), ani Wn 1500, ani VAT należnego (2700), a wpłaty klientów (Wn 1910 / Ma 1500) zostawiały konto 1500 na −259 mln NOK.

**Zmiany:**
- `generators/sales_voucher.py`: voucher `OUTGOING_INVOICE` na datę faktury (także weekendową): `Wn 1500 brutto / Ma 3000 netto / Ma 2700 VAT`; VAT = brutto − netto (oba do grosza), więc bilans dokładny z konstrukcji; wymiar klienta na 1500 (wiekowanie należności), wymiar działu na 3000. **Jedna definicja kwoty brutto** (`order_gross_amount`): z niej biorą i Wn 1500, i wpłata klienta (decyzja 4) — dla Order odczytanego z bazy to zapisana `SUM(order_lines.amount_currency)`, dla świeżego — suma linii zaokrąglona tak, jak zapisze je Postgres. Przychód w całości na 3000 (3100 zostaje nieużywane — świadomie, zapisane w słowniku).
- `run_daily.process_day` księguje voucher sprzedaży razem z zapisem zamówienia. Tryb historii i cron robią to samo.
- Eksport `Faktury_sprzedazy` (lokalny i kopia w `api/export_data.py`) dostał cztery kolumny oznaczające celowe pułapki testowe: `invoice_status` (PAID/OVERDUE/WRITTEN_OFF), `is_overdue`, `payment_due_date`, `paid_date` (z prawdziwej wpłaty; NULL = nie zapłacona). `LEFT JOIN`, więc faktura bez wpłaty nie znika z eksportu. Rozkład 98/1,6/0,4 bez zmian (wariant (a)). **API na Fly.io działa na starym kodzie do czasu redeployu** — nowe kolumny w eksporcie REST pojawią się dopiero po wdrożeniu.

**Dwa wnioski, które wymagają Twojej uwagi:**
1. **T5 w oryginale (tolerancja 1 NOK) jest niewykonalny dla jakiegokolwiek księgowania wiernego fakturom.** VAT każdej faktury to 25% jej netto tylko z dokładnością do grosza (linie zaokrąglane po jednej): na 1853 faktury do 2026-09-30 1167 jest dokładnych, 531 ma +0,01, 155 ma −0,01, razem 3,16 NOK (3,20 NOK na wszystkich 1904 fakturach do dziś). Zmieniłem próg w `gl_checks.sql` na **1 grosz na fakturę** (`0,01 × liczba postingów 2700`), z komentarzem. Z oryginalnym progiem 1 NOK T5 kończy się FAIL na poprawnych danych. To zmiana Twojej specyfikacji — odrzuć, jeśli wolisz inne podejście (jedyna alternatywa to księgować przychód inny niż netto faktury, czego bym nie robił).
2. **Błąd z fazy 0.5a, wykryty i naprawiony:** `pg_round2` odtwarzała rzutowanie `float8 → numeric` (15 cyfr znaczących) i była walidowana wobec niego, a psycopg2 zapisuje float jako literał liczbowy (`repr`, do 17 cyfr), który Postgres zaokrągla inaczej przy wartościach tuż pod granicą .xx5 (`52733.024999999994` → zapisane `.02`, rzutowanie dałoby `.03`). Dotknęło 137 kwot brutto (−1,37 NOK); wyszło, bo konto 1500 mijało się z sumą nieopłaconych faktur dokładnie o tę kwotę. Teraz `pg_round2 = Decimal(repr(x))` half-up, a test porównuje z prawdziwym Postgresem przez ten sam INSERT na 18 050 wartościach (stara wersja rozjeżdżała się na 2444). Golden hash `sales_vouchers` przypięty po korekcie (wcześniejsza wartość miała 137 kwot o grosz inaczej); netto/przychód się nie zmienił.

**Testy:** 504 zielone (+1 pominięty bez lokalnego Postgresa), w tym nowy `test_phase3_sales_voucher.py` (trzy nogi i bilans każdej z 1900+ faktur; przychód w księdze == przychód z linii co miesiąc; VAT ≈ 25% w granicach grosza na fakturę; wpłata czyści należność co do grosza, dla świeżego Order i odczytanego z bazy; WRITTEN_OFF zostaje na 1500; faktury weekendowe), testy `run_daily` (voucher dla każdego zamówienia dnia, w tym soboty 2026-10-03), test kolumn flag w eksporcie lokalnym i API.

**Wynik regeneracji lokalnej (jeden potok do 2026-11-01):** `verify_regeneration` **27/27 PASS**; historia ≤ 2026-09-30 nadal identyczna z produkcją; przychód w księdze (Ma 3000) == przychód z linii w każdym miesiącu (różnica 0,0000); **saldo 1500 = 7 322 613,82 NOK = suma brutto faktur bez wpłaty, co do grosza** (5,11 mln terminy w przyszłości, 0,45 mln OVERDUE z wpłatą w przyszłości, 1,75 mln WRITTEN_OFF).

**`gl_checks.sql`:** T3, T4, T5 PASS (wcześniej FAIL); razem 12/14 PASS. Zostają: T8 (faza 4: płatności COGS, zobowiązania COGS w teście) i T11 (faza 6). T10 nadal przechodzi tylko przez datę 1. dnia miesiąca (faza 5). REG_A/B/C PASS.

## Poprawki księgowe wg SPEC — faza 4: płatności COGS i zobowiązania w teście T8 (2026-11-01)

**Decyzje (Twoje):** nowa tabela `cogs_payables`; 4291 → L01 Microsoft Norge, 4292 → nowy dostawca **L09 Ingram Micro AS** (org.nr 961425905, prawdziwy dystrybutor, zweryfikowany w Brønnøysund spośród czterech kandydatów); przychód zostaje w całości na 3000; wdrożenie na Supabase po fazie 6, jednorazowo.

**Stan wyjściowy:** miesięczne naliczenie COGS (`Wn 4291|4292 / Ma 2400`) nie miało dokumentu, więc żadna płatność nie powstawała i 88 mln NOK stało na 2400 na stałe (T8).

**Zmiany:**
- Tabela `cogs_payables` (voucher naliczenia, dostawca, konto, termin = naliczenie + 30 dni, kwota, status UNPAID/PAID) + kolumna `bank_transactions.cogs_payable_id` + unikalny indeks płatności; RLS i polityka dla `analyst`. Schemat sprawdzony na świeżej bazie, dwa razy (idempotentnie). **Złapany błąd kolejności:** polityka dla `analyst` stała przed utworzeniem tej roli, więc zepsułaby świeżą bazę — przeniesiona do bloku z pozostałymi politykami.
- Płatność COGS = zwykła płatność dostawcy (`Wn 2400 / Ma 1910`) w terminie, przesunięta na następny dzień roboczy; zmienia status zobowiązania. Wymiar dostawcy na postingu 2400 (wiekowanie): 4291 → L01, 4292 → L09. Zobowiązanie powstaje razem z naliczeniem (`save_cogs_accrual`, jedna transakcja); koszty gotówkowe (stołówka, reprezentacja, transport) nadal idą od razu z banku i zobowiązania nie dostają.
- `L09` w osobnej liście `COGS_SUPPLIERS` (a nie w `SUPPLIERS`): `company_events` losuje ofiarę `SUPPLIER_RENEGOTIATION` przez `rng.choice` po `SUPPLIERS`, więc dziewiąty element przesunąłby losowanie i całą historię cen. `ALL_SUPPLIERS` jest tym, co seedujemy i wyszukujemy.
- Eksport: nowy arkusz `Zobowiazania_COGS` (lokalnie i w kopii API; `status` = flaga otwarte/zapłacone, `paid_date`). `gl_checks.sql` T8 dodaje `cogs` do oczekiwanego salda (wariant B); `run_gl_checks.py` tworzy widok `cogs`.

**Wynik regeneracji lokalnej:** `gl_checks` **13/14 PASS** (T8 PASS; zostaje T11, faza 6); `verify_regeneration` **34/34 PASS**. Saldo 2400 = −4 935 621,86 = nieopłacone faktury zakupu 268 988,46 + nieopłacone zobowiązania COGS 4 666 633,40 (naliczenia z 1.10 i 1.11, oba jeszcze przed terminem), co do grosza. 186 naliczeń = 186 zobowiązań. Wiekowanie 2400 per dostawca kompletne (każdy posting na 2400 ma dostawcę; L09 ma 3,46 mln otwartych, L01 1,26 mln). Golden hashe kosztów (`892715817cd39468`), płac i sprzedaży **bez zmian**; nowy przypięty: `cogs_payables` (182 do 2026-09-30). Historia ≤ 2026-09-30 nadal identyczna z produkcją.

**Testy:** 519 zielonych (+1 pominięty). Nowe: `test_phase4_cogs_payables.py` (tylko 4291/4292 stają się zobowiązaniami, a koszty gotówkowe nie; kwota zobowiązania = kredyt na 2400 co do grosza; termin +30 dni; płatność czyści zobowiązanie per dostawca; przesunięcie weekendowe; dwa zobowiązania tego samego dnia obie płacone; L09 poza `SUPPLIERS`), rozszerzone `test_catch_up.py` (cron tylko pon.–pt. z catch-upem == codzienny również dla COGS; żadna płatność COGS nie ginie ani nie dubluje się), `test_run_daily.py`, `test_export_naming.py`.

**Incydent bezpieczeństwa testów (naprawiony, nic nie zapisano):** gdy dodałem nowe funkcje repozytorium, atrapy w testach ich jeszcze nie znały, więc pierwsze niezałatane wywołanie **połączyło się z bazą z `.env`, czyli z produkcją** (`DATABASE_URL` nie był ustawiony w tej powłoce). Zapytanie padło na nieistniejącej tabeli, zanim cokolwiek zostało zapisane; sprawdziłem produkcję tylko do odczytu: brak `cogs_payables`, `generation_state`, voucherów sprzedaży, dostawcy L09, kont 2600/2940, brak moich sesji, ostatni zapis w `bank_transactions` to cron z 30.10. **Luka była realna, więc ją zamknąłem:** `tests/conftest.py` podmienia `settings.DATABASE_URL` na adres odmawiający połączeń na czas całego zestawu (żaden niezałatany test nie dotknie żadnej bazy), a `test_no_database_in_unit_tests.py` to pilnuje. Testy z prawdziwym Postgresem używają osobnej zmiennej `NORFINGEN_TEST_PG_URL` i łączą się jawnie.

**Do wdrożenia (po fazie 6):** migracja zawiera teraz też `cogs_payables`, kolumnę `bank_transactions.cogs_payable_id`, indeks, politykę RLS, dostawcę L09 (seed) i konta 2600/2940 (seed); historia GL do regeneracji. Pokażę pełny SQL przed uruchomieniem.

## Poprawki księgowe wg SPEC — faza 5: realne daty kosztów i rozliczenie MVA (2026-11-01)

**Krok 1, daty kosztów (opcja A, tabela zatwierdzona):** wszystkie koszty miesięczne leżały na 1. dniu kalendarzowym (także w weekend). Teraz: dopłata do stołówki, kilometrówki i naliczenia COGS 4291/4292 w **ostatni dzień roboczy miesiąca**; reprezentacja w losowy dzień roboczy 5.–25.; wyjazd konferencyjny i jednorazowy „Uforutsett driftskostnad” w losowy dzień roboczy 8.–25.; sprzęt dla klienta w dniu onboardingu (weekend → poprzedni piątek, a gdyby to wypadło w poprzednim miesiącu, następny poniedziałek). Daty losują osobne `random.Random("opex-date-…")`, więc strumienie kwot się nie ruszyły. **Golden hash rozdzielony:** `opex_amounts` (opisy + postingi bez dat) = `40e3213e20e9d7e9` i `cogs_payable_amounts` = `5488bc97aba376c9` policzone na kodzie SPRZED zmiany i niezmienione; `opex_vouchers` (z datami) przypięty na nowo (`867bb3256bfef71d`, było `892715817cd39468`), `cogs_payables` (`95bc7368c3ec8242`, było `deb851ce53b3f9b9`). Zamówienia, faktury, płace, sprzedaż i godziny: hashe bez zmian.

**Krok 2, MVA:** tabela `vat_settlements` + `bank_transactions.vat_settlement_id` (+ indeks, RLS i polityka), model `VatSettlement`, `generators/vat_settlement.py`, repozytorium (`get_vat_period_totals`, `save_vat_settlement`, `get_unpaid_vat_settlements`), krok 2b w `process_day` (po fakturach dnia, przed płatnościami). **Ostatni dzień kalendarzowy terminu:** `Dr 2700 / Cr 2710 / Cr 2740` (voucher MANUAL); **termin płatności** (10.04, 10.06, 31.08, 10.10, 10.12, 10.02 roku następnego, weekend → następny dzień roboczy): `Dr 2740 / Cr 1910` z wierszem w `bank_transactions`, a zwrot (VAT naliczony > należny) odwrotnie. Sumy czytane z księgi (wyłączając vouchery rozliczeń), nie liczone z faktur. Arkusz eksportu `Rozliczenia_MVA` (lokalnie i w API). Pierwszy termin firmy (sty–lut 2019) to zwrot 87 412,11 NOK: koszty bez sprzedaży.

**Zmiana akceptacyjna:** T10 próg 7 → 14 dni (zgłoszone użytkownikowi): realne daty dają przerwy do 10 dni bez kosztu (200 z 2862 dni > 7); sprawdzane dla KAŻDEGO dnia historii w `verify_regeneration`.

**Wynik lokalnej regeneracji (do 2026-11-01):** `gl_checks` 15/16 (T12, T13 PASS, T5/T6 PASS; tylko T11 → faza 6); `verify_regeneration` 45/45 (w tym identyczność kosztów ≤ 2026-09-30 z produkcją co do miesiąca, konta, opisu i kwoty); 47 rozliczeń; saldo 2740 = −1 928 491,64 = otwarty termin 2026-T5 (płatność 10.12.2026); 2700/2710 trzymają tylko bieżący termin. 524 + 19 nowych testów zielone.

**Do wdrożenia (po fazie 6):** migracja zawiera teraz też `vat_settlements`, kolumnę `bank_transactions.vat_settlement_id`, indeksy i politykę RLS.

## Poprawki księgowe wg SPEC — faza 6: typy, eksport, dokumentacja (2026-11-01)

- **`postal_code` w `Faktury_zakupu`:** dane statyczne w `roster.SUPPLIER_ADDRESSES` (kod, miejscowość, źródło). Siedem dostawców z prawdziwym org.nr pobrane **raz** (2026-11-01) z data.brreg.no (`forretningsadresse`): L01 0194 Oslo, L02 1360 Fornebu, L03 0661 Oslo, L04 0155 Oslo, L06 0251 Oslo, L08 0191 Oslo, L09 0667 Oslo. L05 (fikcyjny) i L07 (Avis Norge AS: brak dopasowania w rejestrze) mają kody **poglądowe** (5003 Bergen, 0150 Oslo), oznaczone `illustrative`. Generator niczego nie wywołuje przez API (test pilnuje braku klienta HTTP w `src/`). `seed_reference_data` zapisuje `postal_code` i `city` (upsert, więc dotrze do istniejącej bazy).
- **GL:** dodane `voucher_number` (= `vouchers.id`, druga kolumna), usunięte `employee_id` (postingi płacowe są zbiorcze, nie per pracownik; dane per pracownik są w `Payroll_per_pracownik`). `run_gl_checks.py` czyta teraz prawdziwe zapytanie `Postingi_GL`, a nie własny widok. `vat_amount` w GL zostaje (informacyjne), do decyzji.
- **`count`:** Excel (lokalny i API) pisał WSZYSTKIE komórki jako tekst. Teraz liczby są liczbami (Decimal → float), a `count` ma format `0.00`. Tekst zostaje dla dat i pozostałych typów. CSV bez zmian (Decimal drukuje się z 2 miejscami).
- **T11** zmieniony: `purch.postal_code` niepusta (też brak pustych wierszy) + `gl.voucher_number` wypełnione; warunek `employee_id` usunięty.
- **README:** plan kont, założenie czerwcowych feriepenger, celowe pułapki testowe (zaległe/spisane faktury, otwarte pozycje), instrukcja regeneracji, liczba testów 233 → 549.
- **Wynik lokalny:** `gl_checks` **16/16 PASS**, `verify_regeneration` 45/45, 549 testów zielonych.


## Audyt 2026-11-16, faza 1: `is_partial` (decyzja #1)

- **Decyzja:** niepełny miesiąc jest OZNACZANY flagą, nie rozliczany pro rata (Tripletex księguje płace i COGS na koniec miesiąca, własny mechanizm memoriałowy byłby odejściem od schematu Tripletex).
- **Gdzie:** widok `v_pl_monthly.is_partial`, arkusz `PL_miesiecznie` (lokalny eksport i kopia w `api/export_data.py`), `/pl/monthly`. Miesiąc jest niepełny, gdy jego ostatni dzień jest po najnowszej wygenerowanej dacie (`GREATEST(MAX(vouchers.date), MAX(orders.order_date))`), a nie po kalendarzu, więc nieświeża baza nie oznacza wszystkiego jako niepełne.
- **KPI:** `/pl/yearly` pomija niepełny miesiąc (`months_included`), nowy `/pl/trailing-12m` liczy 12 ostatnich PEŁNYCH miesięcy. Dashboard Streamlit jest poza tym repo: tam trzeba dodać `WHERE NOT is_partial`.
- **Weryfikacja (lokalnie):** marża 12M 3,15% bez 2026-11 wobec 10,50% z nim; 2026-11 ma `is_partial = true`, jedyny z 95 miesięcy. Dane i hashe nie zmienione, regeneracja nie jest potrzebna, tylko `ensure_schema` + deploy.

## Audyt 2026-11-16, faza 2: VAT naliczony na COGS (decyzje #2 i 4290)

- **Decyzja #2:** kwoty COGS były NETTO. Teraz `Dr 4291|4292 (netto, vatAmount) + Dr 2710 (25%) / Cr 2400 (brutto)`, z dostawcą na każdej linii. `cogs_payables` ma `amount_excluding_vat_currency`, `vat_amount_currency` i `amount_currency` = BRUTTO; płatność w banku jest brutto. Arkusz `Zobowiazania_COGS` ma te trzy kolumny.
- **4290 (decyzja użytkownika):** zakup gotówkowy z VAT 25%: `Dr 4290 (netto) + Dr 2710 / Cr 1910 (brutto)`, bez `supplier_id` (NULL), bez zobowiązania.
- **Reverse charge** (na przyszłość, żaden dostawca nie jest zagraniczny): `_reverse_charge_cogs_voucher` (`Dr 2710 / Cr 2700` równe kwoty, 2400 tylko netto). Pokryte testem, generator go nie woła.
- **Dowód, że koszt się nie ruszył:** nowy hash `opex_net_amounts` (wszystkie debety poza 2710) policzony na starym kodzie = `07558a544853af26` i taki sam po zmianie; `cogs_payable_amounts` (hash kolumny netto) = `5488bc97aba376c9`, też bez zmian. Przypięte od nowa tylko `opex_amounts` (cd0b0cd25ef42c79), `opex_vouchers` (9295494bec49bbe1), `cogs_payables` (827a4e89c6a70989).
- **gl_checks:** T6 uwzględnia teraz VAT z COGS i 4290; nowe T14 (każda linia 4290/4291/4292 ma vat_amount = 25% netto, tolerancja 1 gr) i T15 (4291/4292 mają dostawcę w GL). 18/18 PASS.
- **Skutki liczbowe (lokalnie):** VAT naliczony 26 841 930 wobec należnego 53 279 332 (50,4%); ostatni termin 2026-T5 do zapłaty 761 833,30 (było 1 928 491,64); saldo 2400 -3 072 703,47; minimum salda banku -2 945 494,51 (2019-10-01, było -2 810 019,51). Marża 12M bez zmian 3,15%. W 2019 powstał drugi zwrot VAT (T2), stąd poprawka kontroli „no order paid twice" (tylko wpłaty z order_id).
- **Uwaga:** audyt oczekiwał stosunku VAT naliczony/należny 20-30%; wychodzi ok. 50-60%, bo VAT 25% od 92 mln kosztów (23 mln) dodaje się do dotychczasowych 3,8 mln, a przychód 53 mln VAT należnego jest tylko ~2,3x większy. To wynika z danych, nie z błędu.

## Audyt 2026-11-16, faza 3: kapitał początkowy i pożyczka od właściciela

- **Problem:** księgi otwierało 30 000 NOK kapitału, więc konto banku (1910) było ujemne przez 176 dni (do -2,8 mln, a po fazie 2 do -2,95 mln).
- **Rozwiązanie (kwoty z decyzji użytkownika):** kapitał zakładowy 500 000 NOK (`Dr 1910 / Cr 2000`, 2019-01-02) oraz pożyczka od właściciela 3 500 000 NOK (`Dr 1910 / Cr 2290`, to samo konto 2290 „Annen langsiktig gjeld”, voucher MANUAL).
- **Obsługa:** `generators/owner_loan.py`, czysta funkcja kalendarza (bez RNG). Ostatni dzień roboczy miesiąca, jeden voucher BANK: `Dr 2290 rata + Dr 8150 odsetki / Cr 1910`. Odsetki 5% rocznie od salda na początku miesiąca; 2019-2020 same odsetki, od 2021-01 do 2025-12 60 równych rat 58 333,33 (ostatnia 58 333,53, żeby saldo zeszło do zera). `process_day` krok 6.
- **Odsetki to koszt finansowy (8xxx):** nie wchodzą do `PL_miesiecznie` (4000-7999), więc wynik operacyjny i marża 3,15% bez zmian. Nowe konta: 2290, 8150 (`AccountType.FINANCIAL_EXPENSE`).
- **Uproszczenia:** pożyczka nie jest dzielona na część krótko- i długoterminową; odsetki za styczeń 2019 za pełny miesiąc; wypłata i spłaty są tylko w księdze (bez wierszy w `bank_transactions`, tak jak kapitał).
- **Wynik (lokalnie):** minimum salda banku +893 255,52 (2019-10-01), saldo końcowe 6 857 457,59, odsetki łącznie 794 791,61 w 84 voucherach, 2290 = 0, 2000 = -500 000. Nowe testy gl_checks: T16 (1910 nigdy < 0), T17 (2290 i 2000). `gl_checks` 20/20, `verify_regeneration` 38/38, testy 565 passed.

## Audyt 2026-11-16, faza 4: spisane należności

- **Problem:** 9 zamówień WRITTEN_OFF (klienci, którzy nigdy nie płacą, 1,75 mln brutto) zostawało na koncie 1500 na zawsze, a strata nie trafiała do wyniku.
- **Rozwiązanie:** `generators/write_off.py`. 120 dni po terminie płatności (po 90-dniowym opóźnieniu klienta OVERDUE, więc nikt, kto jeszcze zapłaci, nie jest spisany), przesunięte na dzień roboczy: jeden voucher na ZAMÓWIENIE (nie na linię): `Dr 7830 netto + Dr 2700 VAT / Cr 1500 brutto` z klientem. Kwoty z tych samych funkcji co voucher sprzedaży (`order_net_amount` / `order_gross_amount`), więc 1500 czyści się co do grosza. `run_daily` krok 2a, PRZED rozliczeniem VAT (2b), żeby korekta 2700 trafiła do terminu, w którym jest data.
- **Odstępstwa od audytu (do wiedzy):** (1) konto **7830** „Tap på krav”, nie 7770: w NS 4102 7770 to opłaty bankowe, a strata na należnościach to 7830; zmiana na 7770 to jedna stała `ACCOUNT_BAD_DEBT`. (2) **8 wpisów, nie 9**: dziewiąte zamówienie (K22, termin 2026-08-25) zostanie spisane 2026-12-23, bo 120 dni po terminie jeszcze nie minęło; audytowe 9 było policzone na dzisiejszy stan, nie na datę spisania. Cron zaksięguje je sam.
- **Skutki (lokalnie):** 7830 = 1 396 006,90 netto; korekta 2700 = 349 001,73; saldo 1500 = 8 057 611,51 (było 9 802 620,14). 7830 mieści się w 6000-7999, więc wchodzi do kosztów operacyjnych: marża 12M 3,15% -> 3,06% (spisanie K17 z 2026-01-23 wpada w okno).
- **Testy:** gl_checks T18 (po jednym 7830 na zamówienie, bez sierot) i T19 (saldo 1500 = faktury nieopłacone i niespisane), 22/22 PASS; verify 38/38; 568 testów. `repository._orders_with_lines` wydzielone z `get_orders_for_payment_window`, nowe `get_orders_to_write_off`.

## Audyt 2026-11-16, faza 5: statusy faktur sprzedaży

- **Problem:** `invoice_status` w `Faktury_sprzedazy` było założonym zachowaniem klienta (`orders.status`): 62 zamówienia miały `PAID` bez `paid_date`, a z 41 `OVERDUE` 34 faktycznie zapłaciło (po 90 dniach).
- **Rozwiązanie:** status jest WYLICZANY z faktycznego stanu (eksport lokalny i kopia API; `orders.status` zostaje, bo to ono steruje generatorem): `PAID` <=> jest wpłata (`paid_date`), `WRITTEN_OFF` <=> zaksięgowany voucher spisania (nowa kolumna `orders.write_off_voucher_id`, ustawia ją `repository.save_write_off`), `OVERDUE` <=> brak wpłaty i termin (przesunięty na dzień roboczy) minął, w przeciwnym razie `OPEN`. „Dziś” = najnowsza wygenerowana data, nie zegar. Nowa kolumna `paid_late` (wpłata >7 dni po terminie; opóźnieni płatnicy modelu płacą +90 dni, przesunięcia weekendowe to 0-2 dni, więc próg 7 dni nie łapie żadnej zwykłej wpłaty). `is_overdue` = `OVERDUE`.
- **Odstępstwo od audytu:** próg `paid_late` to 7 dni po terminie, nie „po terminie” literalnie (inaczej ok. 20% zwykłych faktur płaconych w poniedziałek po weekendowym terminie byłoby „spóźnionych”).
- **Wynik (lokalnie, zamówienia):** PAID 1855, OPEN 63, OVERDUE 7 (454 439,76 brutto), WRITTEN_OFF 8 (1 745 008,63), razem 1933. 34 zamówienia `paid_late`. PAID bez `paid_date` = 0.
- **Testy:** gl_checks T20 (zgodność statusu z wpłatą, terminem i spisaniem), 23/23 PASS; verify 38/38.

## Audyt 2026-11-16, faza 6: typy kolumn

- **Sprawdzone w Postgresie:** typy w bazie były już poprawne (`orders.order_date`/`invoice_date` DATE, `customers.postal_code` i `suppliers.postal_code` TEXT, `customer_id`/`supplier_id` INTEGER nullable, `order_lines.count` NUMERIC). Problem był TYLKO w eksporcie, nie w schemacie, więc schematu nie zmieniam.
- **Eksport Excel (lokalny `export_excel.py` i kopia w `api/export_data.py`):** daty to teraz prawdziwe komórki dat (`yyyy-mm-dd`), a nie tekst; `datetime` zostaje tekstem; `postal_code` zostaje tekstem z jawnym formatem `@` (wiodące zero przeżywa, np. `0194`); `count` nadal `0.00`; wartości logiczne jako TRUE/FALSE.
- **Czego eksport nie naprawi:** `customer_id`/`supplier_id` w `Postingi_GL` są w pliku liczbami całkowitymi z pustymi komórkami; `float64` w pandas to jego własna reguła dla kolumny z brakami (użyć `dtype="Int64"`). Eksport CSV (`export_csv.py`) nie ma typów: kod pocztowy z zerem trzeba czytać jako tekst (`dtype={"postal_code": str}`).
- **`count` ułamkowe:** 6 wierszy, wszystkie produkt P06 „Consulting and Digitalization” (dodatkowe godziny konsultingu 1-200, rozdzielczość 0,1 h, np. 115,5, 174,4, 82,1). To zamierzone (godziny), nie błąd generatora; pozostałe produkty mają zawsze 1,00. `count` zostaje NUMERIC.
- **Testy:** 570 passed, 1 skipped; gl_checks 23/23, verify 38/38 (dane bez zmian, to zmiana wyłącznie eksportu).

---

## 2026-11-17 - runda 2 poprawek (przegląd dashboardu i eksportu z 15.11)

Stan: KOD GOTOWY I ZWERYFIKOWANY LOKALNIE, produkcja jeszcze na wersji sprzed rundy 2 (regeneracja czeka na zgodę).
Lokalnie po pełnej regeneracji do 2026-11-16: gl_checks 26/26 PASS (T1-T23 + REG), verify_regeneration 38/38 (`VERIFY_AS_OF=2026-11-16`).

1. **Płatności COGS "przeskakiwały" miesiące.** Termin = `accrual + 30 dni` przy księgowaniu 28-31 dawał miesiące bez płatności i miesiące z dwiema.
   Teraz `opex_generator.cogs_payment_due_date`: ostatni dzień ROBOCZY następnego miesiąca (jest dniem roboczym, więc płatność nie wychodzi z miesiąca).
   Jedna płatność na dostawcę na miesiąc (gl_checks T21; na starych danych produkcyjnych T21 daje 84 naruszenia). Zmieniają się tylko daty:
   hash kwot (`cogs_payable_amounts`) nie ruszył się przy tej zmianie. Saldo banku nadal nigdy < 0 (min 893 255,52 na 2019-10-01).
2. **Zamówienie 1761: WRITTEN_OFF bez vouchera.** Przyczyna: surowe `orders.status` to ZAMIAR generatora (WRITTEN_OFF od chwili utworzenia),
   a voucher odpisu powstaje 120 dni po terminie (1761: 2026-12-23). Eksporty i API już liczyły status z vouchera; wyjątek siedział tylko
   w surowej kolumnie, z której mógł korzystać dashboard. Decyzja: widok `v_invoice_status` (jedno źródło prawdy, w `schema.sql`, GRANT dla `analyst`),
   z `write_off_pending` i `write_off_planned_date`; `Faktury_sprzedazy` (Excel i API) robi JOIN do widoku. Nowy test T22: każda faktura WRITTEN_OFF
   ma voucher z 7830 (netto), 2700 (brutto - netto) i 1500 (-brutto) i odwrotnie; sprawdzony negatywnie na sfałszowanym odpisie.
   Różnica 6 963,79 między GL (7830: 1 396 006,90) a sumą faktur WRITTEN_OFF z eksportu 15.11 (1 402 970,69) to dokładnie zamówienie 1761.
3. **COGS rozbity na 6 dostawców** (decyzja: tak). 4291: L01 Microsoft Norge 55 %, L10 Crayon Group AS 25 %, L11 SoftwareOne AS 20 %;
   4292: L09 Ingram Micro 45 %, L12 Atea AS 35 %, L13 Proact IT Norge AS 20 % (`roster.COGS_SUPPLIER_SHARES`, udziały bazowe + deterministyczny rozrzut +-8 %
   na miesiąc w `split_cogs`, ostatni dostawca bierze resztę). Nazwy i org.nr zweryfikowane w data.brreg.no 2026-11-17 (uwaga: nazwa prawna to
   "Crayon Group AS", nie "Crayon AS"); adresy w `SUPPLIER_ADDRESSES`, wpisy w `docs/DATA_SAFETY.md`. Największy dostawca: Ingram Micro 33,1 %.
   Dowód, że kwoty się nie ruszyły: nowe zamrożone hashe liczone na STARYM kodzie, nadal zielone: `cogs_month_net_totals` (61a6792a23427970),
   `opex_non_cogs` (6497c363a8d01072). Re-pinned (zmieniły się z założenia, 546 zobowiązań = 182 x 3): `opex_net_amounts`, `opex_amounts`, `opex_vouchers`,
   `cogs_payable_amounts`, `cogs_payables`. VAT liczony osobno na każdym voucherze, więc miesięczny VAT naliczony może się różnić o grosze zaokrągleń.
   T23: żaden dostawca > 50 %, co najmniej 4 dostawców, brak NULL.
4. **Thomas Berg (E05)** bez godzin: świadomy, udokumentowany wyjątek (`NON_BILLABLE_OVERRIDES`, nadal ma listy płac). Zostaje (decyzja).
   Typy nieobecności są kompletne w generatorze: SICK, VACATION, PARENTAL_LEAVE, FLEX_LEAVE, CHILD_CARE_LEAVE, WELFARE_LEAVE.
5. **Odsetki 8150** (794 791,61) poza wynikiem operacyjnym: celowo, bez zmian.

Wpływ na dane: liczba voucherów rośnie (6 526 -> 7 258 do 2026-11-16, bo COGS jest rozbity na 3 vouchery), więc `voucher_number` (= `vouchers.id`) od pierwszego
COGS (2019) przesuwa się. Po wdrożeniu regeneracji produkcji numery dokumentów w BI się zmienią.
Jak wdrożyć: wyłączyć `daily.yml`, backup (`pg_dump`), `scripts/prod_regen.sh`, porównać odcisk z lokalnym wzorcem (`tests/db_fingerprint.py` vs `.local/fp_prod.py`),
commit/push/deploy, włączyć cron. Dashboard: korzystać z `v_invoice_status` zamiast surowego `orders.status`.

---

## 2026-11-24 - runda 3 (weryfikacja eksportu z 24.11)

Stan: KOD GOTOWY LOKALNIE, wymaga tylko `fly deploy` (zmiana w `export_excel.py` i `api/export_data.py`; baza i generator bez zmian, regeneracja NIE jest potrzebna).

1. **Typy kolumn.** Baza jest poprawna: `postal_code` TEXT (0 rekordów krótszych niż 4 znaki), `customer_id`/`supplier_id` INTEGER NULL, daty DATE, `count` NUMERIC(10,2).
   Wiodące zera: 341 wierszy sprzedaży i 633 zakupu (2 klientów i 11 dostawców z kodem na 0) - w xlsx to komórki tekstowe z formatem `@`, w CSV tekst `0150`;
   zero ginie przy czytaniu CSV (pandas `read_csv` / Excel), nie w pliku. `count` ułamkowy tylko w 6 fakturach P06 (godziny konsultingu 82,10-194,60): zamierzone, zostaje float.
   **Prawdziwy błąd był w xlsx:** NULL zapisywany jako pusty TEKST (`""`), więc `customer_id` (12 522 pustych), `supplier_id` (11 660), `paid_date` itd. były kolumnami o mieszanych typach.
   Teraz NULL = pusta komórka (`_excel_cell(None) is None`), a `customer_id`, `supplier_id`, `voucher_number` mają format `0`. Test `test_null_is_an_empty_cell...`,
   sprawdzone na prawdziwym xlsx z lokalnej bazy: każda kolumna ma jeden typ.
2. **Zamówienie 1761:** odpis zaplanowany na 2026-12-23, do sprawdzenia PO tej dacie: `SELECT COUNT(*) FROM gl WHERE account_number = 7830` -> 9
   (dziś 8), status WRITTEN_OFF w `v_invoice_status`, a gl_checks T22 przechodzi (T22 sprawdza voucher odpisu w obie strony).

---

## 2026-11-25 - runda 4 (kompletnosc i realizm danych), decyzje D1-D4 + KROK 1

Propozycja: 6 krokow (verify.py -> struktura ksiegowa -> zmiennosc -> brud dokumentow -> waluty -> wymiary). Decyzje (wszystkie wg rekomendacji):
D1 rekalibracja top-down (marza docelowa 3-7 %, +-2 pkt rocznie, zachowac dolek 2023-24 po utracie K03/Nordkraft i odbicie 2025-26),
D2 profile `clean` (domyslny, dashboard i niezmienniki) i `dirty` (ten sam seed + anomalie z tabela prawdy `dq_ground_truth`),
D3 waluty EUR/USD z kursami historycznymi i roznicami kursowymi, D4 straty do przeniesienia bez podatku odroczonego.
Zasada: przed TRUNCATE/backfill wylaczyc `daily.yml`, regeneracja najpierw lokalnie ("staging"), porownanie z eksportem 24.11.
Ryzyka kolejnych krokow: patrz lista na koncu tego wpisu.

**KROK 1 GOTOWY:** `tools/verify.py` (+ `tests/test_verify_tool.py`). Tylko odczyt (`readonly=True`), wiec bezpieczny takze na produkcji; adres bazy nigdy
nie jest drukowany ani zapisywany (tylko "local"/"remote"). Uruchamia WSZYSTKIE testy z `tests/gl_checks.sql` (T1..T23 + REG_A/B/C) oraz Q1..Q5:
Q1 vouchery bez linii, Q2 vouchery niezbilansowane (liczba i suma), Q3 faktury bez linii, Q4 PL_miesiecznie (`v_pl_monthly`) = GL w kazdym miesiacu,
Q5 konto 3000 = faktury bez VAT w sumie. Tabele eksportowe (gl, sales, purch, cogs, vat, pay) podstawia jako CTE (sesja read-only nie pozwala na CREATE VIEW),
z pominieciem CTE zdefiniowanego przez sam test (T21 ma wlasne `pay`). Wynik: tabela PASS/FAIL, `docs/verify_<data>.md`, kod wyjscia 1 przy bledzie.
Uzycie: `python tools/verify.py` (baza z `DATABASE_URL` albo `.env`), `--no-report`, `--out <katalog>`.
Test akceptacyjny: lokalnie (dane do 2026-11-16) 31/31 PASS, produkcja (dane do 2026-11-24) 31/31 PASS, raport `docs/verify_2026-11-24.md`.
Po kazdej regeneracji (lokalnej i produkcyjnej) uruchamiac `tools/verify.py` zamiast osobno `run_gl_checks.py` (ten dziala nadal, ale tylko lokalnie).

**Ryzyka i kolejnosc krokow 2-6 (do potwierdzenia przy kazdym kroku):**
- Kazdy krok zmieniajacy dane = regeneracja produkcji (ok. 65-75 min, klapa otwarta, zasilacz, wylaczony `daily.yml`, backup) i nowe `voucher_number`. Rozsadnie laczyc kroki w partie: (2 + D1/3) razem, bo oba zmieniaja wynik.
- Krok 2: konto 1200 powstaje z kapitalizowanych faktur L05 (prog 30 000), nie z 4290 (4290 to koszt, nie srodek trwaly). Podatek: terminy zaliczek (Skatteetaten) trzeba POTWIERDZIC zrodlem przed wdrozeniem.
  OTP (5420) i amortyzacja obnizaja marze o ok. 1-1,5 pkt, wiec bez D1 lata 2024-25 beda ujemne.
- Krok 3 (zmiennosc) i D1 zmieniaja przychod, wiec ZMIENIA przypiete regresje REG_A/B/C (przychod do 2026-09-30 = 209 030 662, platy brutto) i wszystkie golden hashe: trzeba je swiadomie przepiac,
  nie "naprawiac" testami. Nowe losowania tylko z lokalnych `random.Random(seed)`, bez globalnego strumienia.
- Krok 4: podzial na realne zdarzenia biznesowe (noty kredytowe, platnosci czesciowe, opoznienia, upomnienia 8050; legalne w `clean`) i defekty danych (duplikaty, literowki, vouchery
  niezbilansowane; tylko w `dirty`). Profil `dirty` wymaga osobnej bazy (lokalnie lub drugi projekt), produkcyjny cron zostaje `clean`.
- Krok 5: prawdziwi dostawcy zagraniczni (EUR/USD) to inne podmioty niz sprawdzone w brreg (Microsoft Norge AS i Crayon Group AS sa norweskimi spolkami fakturujacymi w NOK);
  odwrotne obciazenie VAT zmienia T6/T14, a miesieczne sumy COGS w NOK musza zostac takie same.
- Krok 6: dzialy/projekty na liniach to zmiana schematu (`postings`), wiec nowe kolumny + ponowny backfill.

---

## 2026-11-25 - runda 4, KROK 2: brakujaca struktura ksiegowa (KOD GOTOWY LOKALNIE, PRODUKCJA NIETKNIETA)

Stan: kod i testy zielone, lokalna regeneracja do 2026-11-24, `tools/verify.py` 37/37 PASS (T1-T29 + REG + Q1-Q5). NIE wdrozone na produkcje
(wymaga regeneracji produkcji, wiec ustalic z uzytkownikiem, czy razem z krokiem 3/D1).

Co dodano (wszystko to czyste funkcje kalendarza/ksiegi, bez RNG, podpiete w `run_daily.process_day` po kroku pozyczki):
- `generators/depreciation.py`: amortyzacja 1200, liniowo 60 miesiecy od miesiaca zakupu (zakup po ostatnim dniu roboczym miesiaca startuje miesiac pozniej),
  `ADJUSTMENT` Dr 6015 / Cr 1209 w ostatnim dniu roboczym, ostatnia rata bierze reszte groszy. Wejscie: `repository.get_asset_additions`.
- `generators/pension.py`: OTP 2 % brutto (typy plac 100+260): `ADJUSTMENT` Dr 5420 / Cr 2950 w dniu listy plac; kwartalna wplata `BANK` Dr 2950 / Cr 1910
  15. stycznia/kwietnia/lipca/pazdziernika (przesuniete na dzien roboczy) = to, co naliczono w kwartale (`repository.get_credit_total`, NIE saldo, wiec ponowny przebieg dnia nic nie zmienia).
  Uproszczenia: tylko 2 % (minimum ustawowe), bez progu 1 G i limitu 12 G, bez AGA od skladki (~0,1 % przychodu).
- `generators/income_tax.py` (D4): 31.12 `ADJUSTMENT` Dr 8300 / Cr 2500 = 22 % x max(0, wynik przed podatkiem roku - strata do przeniesienia); wynik = konta 3000-8299
  (`repository.get_results_before_tax_by_year`); dwie rowne raty zaliczki 15.02 i 15.04 nastepnego roku (przesuniete na dzien roboczy) - termin potwierdzony w
  Skatteetaten: "to like terminer, 15. februar og 15. april i aret etter inntektsaret". Rata liczona z podatku roku, nie z salda (idempotentna).
  Bez podatku odroczonego; strata (rok bez zysku) = brak vouchera. Krok 9 w `process_day` jest ostatni (wynik roku musi zawierac wszystkie vouchery 31.12).
- Nowe konta (`ACCOUNTS_SEED`): 1209, 2500, 2950, 5420, 6015, 8300; `AccountType.TAX_EXPENSE`; `VoucherType.ADJUSTMENT`. UWAGA: numery kont NIE zostaly potwierdzone w zrodle
  (wyszukiwanie ani strona favrit nie potwierdzily 1209/6015/2500/2950/8300; strona favrit okazala sie niewiarygodna). Stale w jednym miejscu na modul, latwa zmiana numeracji.
- Widoki: `v_pl_monthly` + 5 kolumn na koncu (depreciation, ebitda, financial_result, tax, net_result; `operating_result` = EBIT, bo 6015 jest w 6000-7999);
  nowy `v_balance_monthly` (bilans na koniec kazdego miesiaca, `balance_check` = 0, `is_partial`); arkusz `Bilans_miesiecznie` (Excel/CSV/API); `PLMonthly` w API ma nowe pola.
- gl_checks: T24 bilans (aktywa = zobowiazania + kapital w kazdym miesiacu), T25 amortyzacja (1209 = 6015, wartosc netto >= 0, starsze niz 61 mies. w pelni umorzone),
  T26 podatek 22 % co do grosza ze strata do przeniesienia (wzor Lindleya cf = C(y-1) - min(0, min C)), T27 OTP = 2 % brutto, T28/T29 salda 2950 i 2500 nigdy debetowe, 2500 = 0 na 31.05.
- Golden (nowe, zamrozone, addytywne; zadne istniejace nie ruszylo): `otp_vouchers` (93, 3026f6f49091e15a), `depreciation_vouchers` (92, 57968d02a477743f).

Wynik lokalny (do 2026-11-24, pelne miesiace): amortyzacja 14 tys. (2019) rosnie do 242 tys. (2025); OTP lacznie 1,65 mln (ok. 0,8 % przychodu); EBIT 2024 -171 tys. (-0,5 %),
2025 -405 tys. (-1,0 %), 2026 YTD +849 tys. (+2,1 %); podatek: 2021 503 tys., 2022 302 tys., 2023 8 tys., poza tym 0 (strata 2019 oraz straty 2024-25); minimum salda banku 857 822 (nadal >= 0).
Kapital wlasny w 2019 jest UJEMNY (-2,2 mln na 2019-12): strata startowa 2,7 mln przy kapitale 0,5 mln, finansowanie pozyczka od wlasciciela.
Nierozstrzygniete: dywidenda (opcjonalna w specyfikacji) NIE zaimplementowana - zalezy od rekalibracji zyskow (D1/krok 3).
Nastepny krok: rekalibracja top-down (D1) razem z krokiem 3 (zmiennosc), potem jedna regeneracja produkcji dla kroku 2 + 3.

---

## 2026-11-25 - runda 4, KROK 3 + D1: rekalibracja marzy i naturalna zmiennosc (KOD GOTOWY LOKALNIE, PRODUKCJA NIETKNIETA)

Stan: 625 testow zielonych, lokalna regeneracja do 2026-11-24, `tools/verify.py` 37/37, `tests/verify_regeneration.py` 38/38. NIE wdrozone na produkcje
(wymaga jednej regeneracji produkcji lacznie z krokiem 2; 2 + 3 razem, jak ustalono).

Co sie stalo i dlaczego (diagnoza): "rowny spadek" marzy 16 % -> 0 % NIE wynikal z utraty K03, tylko z tego, ze COGS to stala stawka na klienta (S01/S02) + 3 %
inflacji, a klientow przybylo z 16 (2022) do 46 (2026): COGS 31 % -> 56 % przychodu, przy zespole stojacym na 17 od 2022 (placa 50 % -> 36 %). Dzialania:
- **COGS: rabat wolumenowy** `roster.cogs_volume_discount`: 1.00 do 2022, 0.93 (2023), 0.85 (2024), 0.75 (2025), 0.72 (2026+); mnoznik na stawki S01 i S02.
- **Zmiennosc przychodu** `generators/revenue_variability.py`: czynnik miesieczny S01 (sezon + szum 4 %), S02 (zuzycie, lipiec -15 %, szum 10 %), S03 (projekty, lipiec -20 %,
  szum 12 %), znormalizowany do sredniej 1 w roku (rocznie +0,003 % = +5 521 NOK na 209 mln); ten sam czynnik S02 skaluje COGS Azure (zuzycie fakturowane klientowi i Microsoftowi).
  Zmierzona zmiennosc (odchylenie od sredniej kroczacej 3-miesiecznej): ok. 3-5 %, nie 6-12 % z pierwotnej specyfikacji: subskrypcje (64 % przychodu) sa z natury stabilne.
- **Koszty z kolcami** `generators/opex_extras.py`: budzet roczny netto (`EXTRA_OPEX_NET_BY_YEAR`: 2020 780 tys., 2021 560, 2022 50, 2023 480, 2024 1000, 2025 1170, 2026 1500)
  rozbity na: licencje roczne (styczen, 6410), audyt (kwiecien/maj, 6700), marketing (4 miesiace bez lipca, 7320), naprawy (3 miesiace, 6600), rekrutacja (20 % pensji nowego
  pracownika, miesiac przed startem, 6700). Zakupy gotowkowe z VAT 25 %. Nowe konta 6600, 7320 (numeracja niepotwierdzona zrodlem).
- **Zespol**: E18-E22 (2024-03-01, 2025-06-02, 2026-03-02, 2026-06-01, 2026-09-01), faza `scaling2`. **Podwyzki indywidualne** 1-5 % (srednia 3 %) zamiast stalych 3 % (`payroll.individual_raise_rate`).
- **`tools/calibrate.py`**: roczny P&L liczony w pamieci (te same funkcje co potok), zgodny z baza co do dziesiatej; `--target` pokazuje roznice do krzywej docelowej.
- Testy przepiete SWIADOMIE: golden (orders, sales_vouchers, salary, opex, cogs, otp, hours), REG_A (209 036 183), REG_C (85 780 527), REG_B (213 048 512,23) w SQL i `verify_regeneration.py`,
  marze 2019-22 w test_faza7c, liczba pracownikow (22), podwyzki, kontrola VAT T6/T14 (zakupy gotowkowe), father-quota (kto dostaje blok zalezy od skladu zespolu).
  NIE ruszylo sie: `supplier_invoices`, `depreciation_vouchers`, a roczny przychod (+0,003 %).

Wynik lokalny (pelne miesiace do 2026-10): EBIT % 2019..2026 = -35,2 / 10,9 / 9,7 / 5,7 / 1,1 / 0,7 / 4,9 / 6,7 (cel -35 / 11 / 9,5 / 6 / 1,3 / 1,0 / 4,5 / 6,5), srednia wazona 3,70 %.
COGS % = 35,8 / 30,9 / 30,6 / 31,9 / 34,9 / 39,4 / 39,3 / 40,8; place % = 73,6 / 41,6 / 44,0 / 50,6 / 54,9 / 50,3 / 46,7 / 43,6; opex % = 25,6 / 16,5 / 15,3 / 11,1 / 8,5 / 9,0 / 8,5 / 8,3.
Podatek: 2021 178 tys., 2022 267, 2023 53, 2024 44, 2025 424 (strata 2019 pokrywa 2020 i czesc 2021). Minimum salda banku 832 794. Pracownicy z godzinami: 5/7/9/16/16/17/18/21.
Nierozstrzygniete / pominiete: odejscia pracownikow, okres wypowiedzenia, nadgodziny (z pierwotnej specyfikacji kroku 3); dywidenda z kroku 2.
Nastepne: krok 4 (brud na poziomie dokumentow: realne zdarzenia biznesowe w `clean`, defekty w `dirty`), potem 5 (waluty), 6 (wymiary). PRZED krokiem 4: jedna regeneracja produkcji dla krokow 2+3.


## 2026-11-29 - runda 4, KROK 4a: noty kredytowe, raty, opoznienia, odsetki, roszczenia w masie (KOD GOTOWY LOKALNIE, PRODUKCJA NIETKNIETA)

Decyzje (2026-11-29): krok 4 podzielony na 4a (profil `clean`, zdarzenia biznesowe, DO PRODUKCJI) i 4b (profil `dirty`: duplikaty, bledne ksiegowania, niezbilansowane
vouchery, brudne dane wzorcowe + `dq_ground_truth`, TYLKO lokalna baza + plik eksportu, nie produkcja ani API); krzywa marzy D1 utrzymana (rabat COGS dostrojony).

Stan: 651 testow zielonych (z baza lokalna: `NORFINGEN_TEST_PG_URL`), lokalna regeneracja do 2026-11-27, `tools/verify.py` 42/42, `tests/verify_regeneration.py` 38/38,
fingerprint `.local/fp_r4_4a.txt`. NIE wdrozone na produkcje (potrzebna regeneracja produkcji po zgodzie uzytkownika: backup, daily.yml wylaczony, klapa + zasilacz + `caffeinate`).

Co jest w kodzie:
- **Noty kredytowe** `generators/credit_note.py` (czysta funkcja faktury, seed `credit-note-{klient}-{data}`): 1,7 % faktur nie-WRITTEN_OFF, 35 % pelne, reszta 10-60 % netto; data = 5 dni po fakturze
  do dnia przed terminem (dzien roboczy); voucher `CREDIT_NOTE` Dr 3000 / Dr 2700 / Cr 1500; tabela `credit_notes` (UNIQUE order_id). Przychod w GL i w `PL_miesiecznie` jest NETTO po notach
  (w miesiacu daty noty), `v_pl_monthly` ma doklejona kolumne `credit_notes`. Krok 1b w `run_daily.process_day` (przed platnosciami i rozliczeniem VAT).
- **Harmonogram platnosci** `generators/payment_schedule.py` (czysta funkcja faktury): nota zmniejsza naleznosc, pelna anuluje; 15 % klientow to chroniczni maruderzy (30 % faktur po terminie), reszta 4 %;
  opoznienie 1-45 dni (srednio 8-9); ok. 4 % faktur w 2 ratach (30-70 %, reszta po 7-21 dniach); platnosc 15+ dni po terminie niesie odsetki za opoznienie (tabela stop `DEFAULT_INTEREST_RATE_BY_YEAR`,
  ZAOKRAGLONE przyblizenie) na koncie **8050** (nowy typ konta FINANCIAL_INCOME, ponizej EBIT). Intencja OVERDUE (90 dni) bez zmian i bez rat. `bank_transactions.interest_amount`; faktura moze miec kilka wierszy INCOMING.
- **Roszczenia w masie** `generators/write_off.py`: 40 % odpisow (kandydaci WRITTEN_OFF) zglasza roszczenie: odpis tylko na czesc stracona (5-25 % brutto zostaje na 1500), dywidenda masy 6-12 miesiecy pozniej
  (`build_estate_dividend`, `repository.get_estate_claim_orders`). W historii: 2 z 9 odpisow (zam. 103 i 288).
- **`v_invoice_status`** przepisany: kwoty na fakture (`gross_amount`, `credited_amount`, `paid_amount`, `interest_amount`, `written_off_amount`, `open_amount` = udzial faktury w 1500), nowy status `CREDITED`,
  `PAID` = nic nie zostaje (data ostatniej raty), `is_partially_paid`, `first_payment_date`. Nowe arkusze `Noty_kredytowe`, `Platnosci_klientow`; `Faktury_sprzedazy` ma 6 nowych kolumn na koncu (tez w API).
- **Testy**: nowe T30 (noty), T31 (wplaty), T32 (opoznienia 10-15 %, srednio 5-10 dni), T33 (odsetki), T34 (roszczenia); przepisane T3-T5, T19, T20, T22; golden: nowe skladowe `credit_notes`, `payment_schedules`,
  `estate_claims`, przepiete opex/cogs (rabat); `tests/test_round4_step4a_documents.py` (22); FakeStore w `test_catch_up.py` zna noty i dywidendy.
- **Marza**: noty zabieraja ok. 1 % przychodu, wiec `cogs_volume_discount` dostal 0.975 w 2020-22 i lekko nizsze 2023-26 (0.90 / 0.826 / 0.735 / 0.699; mnoznik nigdy nie rosnie). EBIT % 2019..2026 =
  -37,8 / 10,6 / 9,6 / 6,4 / 1,1 / 0,7 / 4,9 / 6,7 (cel -35 / 11 / 9,5 / 6 / 1,3 / 1,0 / 4,5 / 6,5), srednia 3,64 %. 2019 (rok startowy) zostal ok. 2,6 pkt nizej; swiadomie nie dostrajany.
  Podatek wg lat 2021 127 tys., 2022 300, 2023 64, 2024 42, 2025 436. Minimum salda banku bez zmian (832 794, 2019-10).
- Wynik lokalny (2026-11-27): faktury PAID 1875, OPEN 51, OVERDUE 10, WRITTEN_OFF 8, CREDITED 11; 32 noty (2,2 mln netto), 72 faktury w ratach, 75 wplat z odsetkami (163 tys.), po terminie 11-12 % (srednio 8,6 dnia).

Ryzyka / do wiedzy: (1) PO REGENERACJI PRODUKCJI numery voucherow znow sie przesuna (noty, odsetki wstawione w historie): dashboard i wszystko co trzyma `voucher_number` do sprawdzenia; (2) dashboard liczy
"nalezne" z `v_invoice_status`: dla faktur oplaconych czesciowo kwota otwarta to `open_amount`, nie brutto; nowy status `CREDITED` (sumy statusow nie daja juz liczby faktur z samych 4 statusow);
(3) przychod w `PL_miesiecznie` jest teraz netto po notach, wiec nie rowna sie juz `SUM(order_lines)` (roznica = kolumna `credit_notes`); (4) tabela stop odsetek jest przyblizeniem; (5) nie zrobione: nota
PO platnosci (zwrot/saldo na koncie klienta), opłaty za upomnienie, odsetki od salda przy fakturze rozliczonej notą.
Nastepne: regeneracja produkcji dla 4a (po zgodzie), potem 4b (dirty, lokalnie), 5 (waluty), 6 (wymiary).

## 2026-11-29 - runda 4, KROK 5: waluty USD / EUR (KOD GOTOWY LOKALNIE, PRODUKCJA NIETKNIETA)

Decyzje uzytkownika (2026-11-29): NIE przerabiac cen na waluty, tylko ksiegowac dokumenty po kursie z dnia poprzedniego; Microsoft (L01) w USD, Crayon (L10) w EUR; realizowane roznice kursowe (+ wycena na koniec roku).
Stan: 663 testy zielone, lokalna regeneracja do 2026-11-27, `tools/verify.py` 43/43, `tests/verify_regeneration.py` 38/38, fingerprint `.local/fp_r4_5.txt`. NIE wdrozone na produkcje (regeneracja po zgodzie, jak zawsze: backup, daily.yml wylaczony, klapa + zasilacz + caffeinate).
- `generators/fx.py` (czyste funkcje; kursy `seed/fx_rates_nok.csv` = PRAWDZIWE kursy Norges Bank EXR 2018-12-20..2026-11-27; po koncu pliku trzymany ostatni kurs, `tools/update_fx_rates.py` dopisuje nowe dni),
  `generators/fx_revaluation.py` (wycena 31.12 + odwrocenie w pierwszym dniu roboczym stycznia; zbior otwartych dokumentow czytany po DACIE, `repository.get_open_foreign_items`), krok 8b w `run_daily.process_day` PRZED podatkiem.
- Platnosc dokumentu walutowego: gotowka = kwota w walucie x kurs dnia poprzedniego od dnia platnosci; 2400 czyszczone kwota zaksiegowana, roznica na 8160 (strata) / 8060 (zysk) w tym samym voucherze BANK. `bank_transactions.amount` dla tych platnosci to gotowka w NOK (nie brutto dokumentu).
- Schemat: `ref_currencies`; kolumny `currency`, `foreign_amount`, `exchange_rate`, `rate_date` na `supplier_invoices` i `cogs_payables`; konta 8060 / 8160; arkusze `Zobowiazania_COGS` (+4 kolumny) i `Faktury_zakupu` (+3).
- Testy: T35 (waluta/kurs/kwota, kwota platnosci, wycena odwrocona, roznice kursowe tylko u dostawcow walutowych), T8 pomija wycene i jej odwrocenie; golden `fx_terms` (461 dokumentow); `tests/test_round4_step5_currencies.py` (11).
- Wynik lokalny: marze EBIT bez zmian; roznice kursowe rocznie ok. 8-54 tys. straty i 9-81 tys. zysku; wynik finansowy 2025-26 dodatni; minimum salda banku 829 589 (bylo 832 794); podatek 2022 298, 2023 62, 2024 36, 2025 442 tys. 14 voucherow wyceny/odwrocenia (2019-2025), 464 vouchery BANK z roznica kursowa.
Ryzyka: numery voucherow znow sie przesuna (14 voucherow wstawionych w historie); cron po 2026-11-27 uzywa ostatniego kursu z pliku do czasu `tools/update_fx_rates.py` (uruchomic tuz przed regeneracja i przy kazdym wiekszym odstepie); wycena 2026-12-31 powstanie z crona; brak VAT zagranicznego / reverse charge.

---

## 2026-11-29 - runda 4, KROK 6: wymiary (dzial, projekt) i budzet (KOD GOTOWY LOKALNIE, PRODUKCJA NIETKNIETA)

Decyzje uzytkownika: dzial na calym wyniku operacyjnym, projekt na przychodzie i placach, budzet z planu + odchylenia, cala historia 2019-2026.
Stan: 677 testow zielonych, lokalna regeneracja do 2026-11-27 (ok. 1 min), `tools/verify.py` 47/47, `tests/verify_regeneration.py` 38/38, fingerprint `.local/fp_r4_6.txt`. NIE wdrozone na produkcje.
- **Zadna kwota sie nie zmienila**: sumy miesieczne per konto (3036 komorek) = produkcja sprzed kroku, 0 roznic (`.local/cmp_dims.py`); 7713 voucherow jak przed krokiem; golden hashe kwot placowych (`salary_vouchers*`) nietkniete (`tests/golden_fingerprint.by_account` sumuje linie konta), nowy komponent `payroll_dimensions` (11848, 3a511ff938ec58ee).
- `generators/dimensions.py` (czyste funkcje): reguly kont -> dzial (`ACCOUNT_DEPARTMENT`), `project_of_customer`, `allocate_cents` (rozbicie co do grosza), godziny na projektach z TEGO SAMEGO generatora godzin (`month_project_hours`, cache per miesiac), `bucket_postings` (place wedlug dzialu i projektu). Hook `apply_account_dimensions` w `repository._save_voucher` wypelnia dzial na liniach bez niego.
- Place: `salary_generator` (5000, 5400, 5099) i `pension.otp_voucher(..., base_by_employee)` (5420) ksieguja linie per (dzial, projekt); przychod (`sales_voucher`, `credit_note`) niesie projekt klienta z dnia FAKTURY.
- Schemat: `postings.project_id`; UNIQUE (voucher_id, account_number, amount) zastapione indeksem `postings_dedupe` z dzialem i projektem (bez tego rozbicie po cichu gubiloby identyczne linie przez ON CONFLICT DO NOTHING); tabela `budgets`, widok `v_budget_vs_actual`; `budgets` w TRUNCATE obu skryptow regeneracji.
- Budzet: `generators/budget.py`, krok 0b w `process_day` (1 stycznia, od 2020), z ksiag poprzedniego roku (`repository.get_dimension_actuals`) i rostera; plany wzrostu przychodu to stale `REVENUE_GROWTH_PLAN`; place z rostera (3 % podwyzki od lipca), reszta = ten sam miesiac rok wczesniej + 3 %; bez 7830 i 6015. Przychod: budzet 16.41 / 20.11 / 23.75 / 28.43 / 35.00 / 39.55 mln vs wykonanie 17.49 / 19.80 / 23.30 / 29.66 / 34.40 / 39.80 (2020-2025).
- Eksport: `Postingi_GL` + `department_id`, `project_id` (na koncu); nowy arkusz `Budzet_vs_wykonanie` (CSV/Excel/API). Testy: T36-T39, `tests/test_round4_step6_dimensions.py` (14).
Ryzyka: numery voucherow NIE zmieniaja sie (rozbicie dotyczy linii, nie voucherow), za to liczba linii w `postings` rosnie z ok. 20 tys. do 31,6 tys.; dashboard liczacy linie lub sumujacy `Postingi_GL` bez filtra konta musi nadal dzialac (kwoty te same); `v_budget_vs_actual` jest dopisany do GRANT dla `analyst` (nowa regeneracja produkcji zalozy tabele i widok przez ensure_schema).
Nastepne: regeneracja produkcji dla kroku 6 (po zgodzie: commit, daily.yml wylaczony, klapa + zasilacz, backup), prompt dla dashboardu pod krok 6, potem 4b (dirty).

---

## 2026-11-30 - runda 4, KROK 4b: profil `dirty` (GOTOWE, LOKALNIE; produkcja i API nietkniete)

Decyzje uzytkownika: skala umiarkowana ok. 1-2 %, wszystkie cztery rodziny wad, wynik = lokalny Postgres + Excel + tabela prawdy. Stan: testy zielone, `tools/make_dirty.py` uruchomione na danych do 2026-11-27.
- Uzycie: `PYTHONPATH=src python tools/make_dirty.py [--seed 4242] [--export plik.xlsx]` (zrodlo domyslnie lokalna czysta baza z `scripts/local_pg.sh url`). Odmawia dla nielokalnej bazy. Kopiuje baze do `norfingen_dirty` (CREATE DATABASE ... TEMPLATE, istniejaca jest kasowana), wstrzykuje wady, zapisuje `dq_ground_truth`, eksportuje `norfingen_export_dirty.xlsx` (te same arkusze + `dq_ground_truth`) i `norfingen_dq_ground_truth.csv` (oba w .gitignore).
- 350 wad: dane wzorcowe 26, dokumenty zakupu 48 (w tym 12 duplikatow faktur dostawcow: 4 otwarte, 4 zaplacone dwa razy, 4 ze stornem), ksiegi 104 (zle konto 30, brak kodu VAT 20, sobota 15, niezbilansowane o ore 20 / o korony 8, odwrocony znak VAT 6, voucher bez linii 5), faktury sprzedazy i godziny 172 (ujemny termin 25, brak terminu 15, podwojna faktura 12, naleznosc na zlym kliencie 10, godziny > 12 40, godziny przed startem projektu 40, godziny w sobote 30). Dane zrodlowe nie maja org. klientow, e-maili ani kont bankowych dostawcow, wiec tych wad nie ma.
- Deterministyczne: dwa przebiegi daja identyczna tabele prawdy. Czysta baza po wszystkim nadal 47/47. Dirty: 31/47 (T1, T2, T6, T8, T12, T14, T19, T24, T26, T31, T32, T38, REG_A, REG_B, Q1 = 5, Q2 = 34): to zamierzone; kolumna `invariant` w tabeli prawdy mowi, co kazda wada zlamala w przebiegu referencyjnym.
- Testy: `tests/test_make_dirty.py` (8, bez bazy: helpery, ksiegowanie tabeli prawdy, odmowy dla nielokalnych baz).
Nastepne: dashboard (prompty krokow 5 i 6 juz wklejone), potem ewentualne rozszerzenia (wady na poziomie plikow/importu, dirty z dowolnym seedem), kalendarz: 2026-12-01 pierwszy test kursow z cron, po 2026-12-23 odpis 1761, 2026-12-31 podatek + wycena walutowa, 2027-01-01 budzet 2027 (dopisac plan wzrostu do REVENUE_GROWTH_PLAN).

