"""tools/verify.py, round 5: the three layers. No database: a fake cursor stands in for it."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import verify  # noqa: E402


class FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, sql):
        pass

    def fetchall(self):
        return self._rows


def test_check_ids_are_unique_and_every_check_selects_its_own_id():
    ids = [c[0] for c in verify.EXTRA_CHECKS + verify.LAYER2_CHECKS + verify.LAYER3_CHECKS]
    assert len(ids) == len(set(ids))
    for check_id, _description, sql in verify.LAYER2_CHECKS + verify.LAYER3_CHECKS:
        assert f"'{check_id}'" in sql, f"{check_id} must return its own id in the first column"


def test_layer_2_violation_is_a_fail_and_layer_3_violation_only_a_warning():
    rows = [("x", 1)]
    assert verify.run_check(FakeCursor(rows), "L2-99", "d", "select", layer=2).status == "FAIL"
    assert verify.run_check(FakeCursor(rows), "L3-99", "d", "select", layer=3).status == "WARN"
    assert verify.run_check(FakeCursor([]), "L3-99", "d", "select", layer=3).status == "PASS"


def test_a_warning_never_changes_the_exit_code_but_a_fail_or_error_does():
    ok = verify.Result("T1", "", "PASS", 0, layer=1)
    warn = verify.Result("L3-01", "", "WARN", 3, layer=3)
    assert verify.exit_code([ok, warn]) == 0
    assert verify.exit_code([ok, verify.Result("L2-01", "", "FAIL", 1, layer=2)]) == 1
    assert verify.exit_code([ok, verify.Result("L2-02", "", "ERROR", 0, layer=2)]) == 1


def test_layer_checks_are_read_only_selects():
    for _id, _desc, sql in verify.LAYER2_CHECKS + verify.LAYER3_CHECKS:
        head = sql.lstrip().split(None, 1)[0].upper()
        assert head in ("SELECT", "WITH")
        for word in ("INSERT ", "UPDATE ", "DELETE ", "TRUNCATE", "DROP ", "ALTER ", "CREATE "):
            assert word not in sql.upper()
