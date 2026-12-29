import sqlite3
import pytest
import shop
from openadapt_flow.verifier import capture_database, diff_database


@pytest.mark.parametrize("case", shop.CASES)
def test_refund(case, tmp_path):
    db = tmp_path / "shop.db"
    shop.make(db)
    # --- what a user writes
    read = {"sqlite_database": str(db)}
    before = capture_database(read, "sqlite")
    shop.act(db, shop.CASES[case][0])
    moved = diff_database(before, capture_database(read, "sqlite"))
    assert {t: (d.added, d.removed, d.changed, d.changed_columns) for t, d in moved.items()} == {
        "orders": (0, 0, 1, ["status"]), "refunds": (1, 0, 0, [])}
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT status FROM orders WHERE id = 1").fetchone() == ("refunded",)
    assert conn.execute("SELECT order_id, amount FROM refunds").fetchall() == [(1, 40)]
