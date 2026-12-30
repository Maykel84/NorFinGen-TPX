"""Golden hash of the generated history up to 2026-09-30 (docs/SPEC_poprawki_ksiegowe.md, phase 0.5).

Frozen BEFORE any change to the pipeline and re-run after every step. Pins two
things at once:

* determinism - the same value under any PYTHONHASHSEED / call order;
* the regression rule agreed for the accounting fixes: up to 2026-09-30 nothing
  changes - revenue 209 030 662 NOK, payroll gross 81 422 455 NOK, same invoices to the grosz.

If this test fails after a refactor, a drawn value moved. Do NOT just paste the
new hashes: find the reordered/split generator call. Only a deliberate change of
history (e.g. the Decimal-end-to-end migration in the README backlog) justifies a new version
of these constants, and then in its own commit.

Amounts are the generators' in-memory values (Python rounding), not the values
read back from Postgres - the two differ by <= 0.02 NOK per order, see the
pg_round2 notes in docs/SPEC_poprawki_ksiegowe.md.
"""

import pytest

from tests.golden_fingerprint import CUTOFF, build

GOLDEN = {
    # Round 5b (2026-12-27) re-pinned on purpose: #6 subscription lines are users x unit price, #7 invoices are dated on the first / last working
    # day, D4 six more departures each replaced by a new customer the next month. Subscription revenue moved by about 0.01 % (rounding of the
    # quantity), the total by +0.05 % (S04 projects of the replacement customers). Supplier invoices, salary vouchers and payroll gross did not move.
    "orders": (1852, "d8338484c67b25d1"),
    "supplier_invoices": (745, "4a571fa9fea764a7"),
    # Phase 5 moved operating costs off "the 1st of the month" onto realistic days. The hash is therefore split:
    #   opex_amounts          - descriptions + postings WITHOUT dates. 40e3213e20e9d7e9 was computed on the pre-phase-5 code
    #                           and MUST NOT change: not one amount moved, only the day.
    #   opex_vouchers         - the same with dates; re-pinned (was 892715817cd39468 with every entry on the 1st).
    # Audit 2026-11-16, phase 2 (VAT on COGS and on 4290): the vouchers gained a 2710 line and the 2400 / 1910 credit became
    # gross, so opex_amounts / opex_vouchers / cogs_payables are re-pinned. What MUST NOT move is the NET cost, and it did
    # not: opex_net_amounts (every debit except 2710) was computed on the pre-phase-2 code and is unchanged, as is
    # cogs_payable_amounts (now hashed on the net column).
    # Re-pinned in round 2, point 3 (COGS split over 3 suppliers per account: 91 months x 2 accounts x 3 = 546 accrual vouchers):
    # these five moved BY DESIGN; what must NOT move is pinned above them: cogs_month_net_totals and opex_non_cogs.
    "opex_net_amounts": (900, "7bd79bc4a810bb23"),  # round 4, step 4a: COGS volume discount 0.975 in 2020-22 (was c61acc2030452f32);  # was (469, 07558a544853af26)
    "opex_amounts": (900, "5e1e7b0517d043b9"),  # step 4a (was 835eabfee6f4c24f);  # was (469, cd0b0cd25ef42c79) before the split
    "opex_vouchers": (900, "acd0035fc91daa45"),  # step 4a (was f21f3eeeb33f2036);  # was (469, 9295494bec49bbe1) before the split
    # Round 2, point 3 (COGS split between several suppliers). Computed on the code BEFORE the split and never changed since:
    # the TOTAL net COGS per month and account (91 months x 2 accounts) and every operating-cost voucher that is not a COGS accrual.
    "cogs_month_net_totals": (182, "9f577f455b638004"),  # step 4a (was 9dfd3138eb89540b), the discount scales the monthly COGS
    "opex_non_cogs": (354, "6ced55e2b2b7a61a"),
    # Round 4, step 3 (2026-11-25, decision D1) re-pinned on purpose, in one go: the COGS volume discount, the extra operating costs
    # (opex_extras: 6410 / 6700 / 7320 / 6600 cash purchases, 64 more vouchers), the usage variability of S01-S03 (orders, sales vouchers,
    # the S02 share of the Azure COGS), five hires and individual raises (salary, OTP, hours). What did NOT move: supplier_invoices and
    # depreciation_vouchers (the capitalised L05 invoices are unchanged) - the proof that the rest of the model is the same.
    # Round 4, step 2 (2026-11-25): the new structure, additive - no existing hash above moved. 93 payroll months of OTP (2 % of the
    # gross pay) and 92 monthly depreciation vouchers from the capitalised L05 invoices (60 months straight line, last working day).
    "otp_vouchers": (93, "e42f1cbaef8ec0fe"),
    "depreciation_vouchers": (92, "57968d02a477743f"),
    "cogs_payable_amounts": (546, "556f53598189cb72"),  # step 4a (was 56405ec36d3544a3);  # no dates; was (182, 5488bc97aba376c9) before the split
    # Phase 3: the sales voucher of every invoice (Dr 1500 / Cr 3000 / Cr 2700). Same count as the orders, and the
    # revenue it books equals the 209 030 662 of the regression rule (to the cent: the exact figure is 661.93).
    # (Pinned after pg_round2 was corrected to the psycopg2 literal path: the first value, 47c32992810ab004, had 137
    # gross amounts one cent off the stored ones. Revenue - the net side - was already right and did not move.)
    # Phase 4: one payable per COGS accrual (4291 / 4292): 182 over 91 months, due 30 days after the accrual. The opex /
    # salary / sales hashes above did not move: the payables are new, no existing amount changed.
    "cogs_payables": (546, "ea5d24546bf5945c"),  # step 4a (was 134ea2f9676c1dc9);  # was (182, a9624a0e7f05d59e) before the split;  # gross since phase 2; dates: accrual at month end, due = last working day of the NEXT month (round 2, point 1; was 827a4e89c6a70989 with due +30 days). Amounts hash above is unchanged.
    # Round 4, step 4a (new, frozen): the decisions about credit notes, payment schedules (lateness, instalments, interest) and bankruptcy claims.
    # Round 5a (2026-12-21) re-pinned on purpose: the hours changed (see hour_entries), so the split of 5000/5099/5400/5420 over PROJECTS changed
    # (S04 projects, E05) and there are more lines. salary_vouchers, otp_vouchers and payroll_gross above did not move: no amount changed.
    "payroll_dimensions": (13859, "443daa2edcc33840"),  # was (11848, 3a511ff938ec58ee) since round 4, step 6
    "fx_terms": (461, "cb44cbc4f8d67ea7"),  # round 4, step 5: Microsoft (USD) / Crayon (EUR) documents with their Norges Bank rate
    "credit_notes": (30, "79aac2214cdab948"),
    "payment_schedules": (1852, "c294e1b596b71aa9"),
    "estate_claims": (3, "522240cfda106718"),
    "sales_vouchers": (1852, "e870854b83454f87"),
    "revenue_in_gl": 209_140_266.97,
    # With the phase-1 accounts mapped back to the old ones this is the hash frozen BEFORE phase 1 (see
    # golden_fingerprint.PHASE1_TO_LEGACY_ACCOUNTS): phase 1 renumbered accounts and changed nothing else.
    "salary_vouchers": (279, "3e8a7228948c20e2"),
    # The real phase-1 accounts: 2930 net pay / 2600 tax / 2770 AGA / 2940 feriepenger.
    "salary_vouchers_phase1_accounts": (279, "dc614f7511d4773a"),
    # Round 5a (2026-12-21) re-pinned on purpose (was (54513, fb183225d5f67f3c)): E05 logs hours; subscription work is CONTRACT, BILLABLE is only
    # the S04 project hours; 15 % non-billable project time; no hours on Norwegian public holidays. Nothing that carries money moved.
    # Same day, #10: Salg and Okonomi log full INTERNAL days (was (92347, 931facd07960779c)); payroll_dimensions did not move.
    "hour_entries": (93445, "7b6c28635f36a5a6"),
    "revenue_net": 209_140_267,
    "payroll_gross": 85_780_527,
}


@pytest.fixture(scope="module")
def fingerprint():
    return build(CUTOFF)


@pytest.mark.parametrize("component", list(GOLDEN))
def test_golden_component_unchanged(fingerprint, component):
    assert fingerprint[component] == GOLDEN[component]


def test_regression_revenue_and_payroll_up_to_2026_09_30(fingerprint):
    # Round 4, step 3 (2026-11-25, D1): re-pinned on purpose. Revenue +5 521 NOK (+0.003 %): the monthly usage variability is zero-sum
    # over a year, so the yearly revenue is what the price list says (it was 209 030 662). Payroll +4.36 mln (+5.3 %): the five hires of
    # 2024-26 and the individual raises (1-5 %, mean 3 %) instead of a flat 3 % (it was 81 422 455).
    assert fingerprint["revenue_net"] == 209_140_267
    assert fingerprint["payroll_gross"] == 85_780_527
    assert abs(fingerprint["revenue_in_gl"] - 209_140_267) < 0.5  # the ledger's revenue is the regression revenue
