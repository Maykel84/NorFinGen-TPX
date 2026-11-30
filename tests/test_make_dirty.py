"""Round 4, step 4b: tools/make_dirty.py - the profile `dirty`. No database needed: the pure helpers, the ground truth bookkeeping and the safety refusals.

The injection itself is checked on a real local database (the reference run: 350 defects, seed 4242, tools/verify.py 47/47 on the clean source and 31/47 on the dirty copy).
"""

import random
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import make_dirty  # noqa: E402


def test_the_profile_is_moderate_and_every_family_has_defects():
    counts = make_dirty.COUNTS
    assert sum(counts.values()) == 350  # ~1-2 % of the records of each area (customers 18, suppliers 8, purchase 48, ledger 104, sales 62, hours 110)
    families = {"customer": 0, "supplier": 0, "purchase": 0, "gl": 0, "sales": 0, "hours": 0}
    for key, value in counts.items():
        families[key.split("_")[0]] += value
    assert all(v > 0 for v in families.values()) and families["gl"] == 104 and families["hours"] == 110


def test_a_typo_changes_the_text_but_keeps_it_recognisable():
    rng = random.Random(1)
    for name in ("Bergström Industri AS", "Halvorsen & Partnere AS", "Nordkraft Energi AS"):
        dirty = make_dirty.typo(rng, name)
        assert dirty != name and dirty[0] == name[0] and abs(len(dirty) - len(name)) <= 1
    assert make_dirty.typo(rng, "AB") == "AB."  # nothing to swap: it still changes


def test_case_variants_differ_from_the_original():
    rng = random.Random(7)
    assert all(make_dirty.case_variant(rng, "Atea AS") != "Atea AS" for _ in range(20))


def test_previous_saturday_is_a_saturday_not_after_the_day():
    for day in (date(2026, 11, 2), date(2026, 11, 6), date(2026, 11, 7), date(2026, 11, 8)):  # Mon, Fri, Sat, Sun
        saturday = make_dirty.previous_saturday(day)
        assert saturday.weekday() == 5 and saturday <= day and (day - saturday).days < 7
    assert make_dirty.previous_saturday(date(2026, 11, 7)) == date(2026, 11, 7)


def test_pick_is_deterministic_distinct_and_remembers_what_it_used():
    candidates = [(i, f"c{i}") for i in range(1, 21)]
    first = make_dirty.pick(random.Random(5), candidates, 5, set())
    assert first == make_dirty.pick(random.Random(5), candidates, 5, set()) and len({c[0] for c in first}) == 5
    used: set = set()
    a = make_dirty.pick(random.Random(5), candidates, 12, used)
    b = make_dirty.pick(random.Random(6), candidates, 12, used)
    assert not ({c[0] for c in a} & {c[0] for c in b}) and len(b) == 8  # only 8 were left
    assert make_dirty.pick(random.Random(1), [3, 1, 2], 2) in ([3, 1], [1, 3], [3, 2], [2, 3], [1, 2], [2, 1])


class FakeCursor:
    def __init__(self):
        self.statements = []

    def execute(self, sql, params=None):
        self.statements.append((sql, params))


def test_the_ground_truth_numbers_defects_in_order_and_records_original_and_dirty_values():
    cursor = FakeCursor()
    truth = make_dirty.Truth(cursor)
    truth.add("master_data", "name_typo", "customers", 7, "name", "Atea AS", "Aeta AS", "typing error", "fuzzy match", "low")
    truth.add("general_ledger", "unbalanced_voucher", "postings", 99, "amount", 10, 12, "off by 2", "SUM(amount) <> 0", "high", "T1, T2, Q2")
    inserts = [p for sql, p in cursor.statements if sql.startswith("INSERT INTO dq_ground_truth")]
    assert [p[0] for p in inserts] == ["DQ0001", "DQ0002"]
    assert inserts[0][1:9] == ("master_data", "name_typo", "customers", "7", "name", "Atea AS", "Aeta AS", "typing error")
    assert inserts[1][5:8] == ("amount", "10", "12") and inserts[1][-1] == "T1, T2, Q2" and inserts[0][-1] is None


def test_only_local_databases_are_accepted_and_the_source_and_target_must_differ():
    assert make_dirty.is_local("postgresql://u@127.0.0.1:54329/norfingen_local") and make_dirty.is_local("postgresql://u@localhost/x")
    assert not make_dirty.is_local("postgresql://u@aws-1-eu-central-1.pooler.supabase.com:5432/postgres")
    assert make_dirty.admin_url("postgresql://u@127.0.0.1:54329/norfingen_local", "postgres") == "postgresql://u@127.0.0.1:54329/postgres"
    try:
        make_dirty.recreate_database("postgresql://u@127.0.0.1:54329/" + make_dirty.DIRTY_DB, make_dirty.DIRTY_DB)
    except SystemExit as stop:
        assert "same" in str(stop)
    else:
        raise AssertionError("must refuse to copy a database onto itself")


def test_main_refuses_a_remote_source(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["make_dirty.py", "--source-url", "postgresql://u@db.example.com:5432/prod", "--export", ""])
    assert make_dirty.main() == 2
    assert "not local" in capsys.readouterr().err
