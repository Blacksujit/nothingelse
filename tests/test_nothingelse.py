import sqlite3
from contextlib import closing
from unittest.mock import ANY

import pytest

from nothingelse import UnexpectedChange, deleted, expect_only, inserted, updated, watch

SCHEMA = """
CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, total REAL, updated_at TEXT);
CREATE TABLE refunds (id INTEGER PRIMARY KEY, order_id INT, amount REAL, note TEXT, state TEXT DEFAULT 'open');
CREATE TABLE log (line TEXT);
INSERT INTO orders VALUES (1, 'paid', 40, 't0'), (2, 'paid', 15, 't0');
INSERT INTO log VALUES ('same'), ('same');
"""
REFUND = "INSERT INTO refunds (order_id, amount) VALUES (1, 40)"
MARK = "UPDATE orders SET status = 'refunded' WHERE id = 1"
ASKED = (updated("orders", {"id": 1}, status="refunded"), inserted("refunds", order_id=1, amount=40))


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "my shop #1%.db"
    run(path, SCHEMA)
    return path


def run(path, *statements):
    with closing(sqlite3.connect(path)) as conn:
        for statement in statements:
            conn.executescript(statement)
        conn.commit()


def failure(db, statements, *expected, **options):
    with pytest.raises(UnexpectedChange) as caught:
        with expect_only(db, *expected, **options):
            run(db, *statements)
    return str(caught.value)


def test_exactly_what_was_asked_passes(db):
    with expect_only(db, *ASKED):
        run(db, REFUND, MARK)


def test_repeated_action_fails(db):
    message = failure(db, [REFUND, REFUND, MARK], *ASKED)
    assert "Done more than once:\n  inserted refunds: id=2, order_id=1, amount=40.0" in message
    assert "Nobody asked for" not in message


def test_change_to_another_row_fails(db):
    message = failure(db, [REFUND, "UPDATE orders SET status = 'refunded'"], *ASKED)
    assert "Nobody asked for:\n  updated orders: status: 'paid' -> 'refunded'  [id=2" in message


def test_change_to_another_table_fails(db):
    assert "inserted log: line='x'" in failure(db, [REFUND, MARK, "INSERT INTO log VALUES ('x')"], *ASKED)


def test_missing_change_fails(db):
    message = failure(db, [REFUND], *ASKED)
    assert "Asked for but not done:\n  updated('orders', {'id': 1}, status='refunded')" in message


def test_nothing_expected_means_nothing_may_change(db):
    with expect_only(db):
        pass
    assert "deleted orders: id=2" in failure(db, ["DELETE FROM orders WHERE id = 2"])


def test_delete_can_be_expected(db):
    with expect_only(db, deleted("orders", id=2)):
        run(db, "DELETE FROM orders WHERE id = 2")


@pytest.mark.parametrize(
    "statement, column",
    [
        ("UPDATE refunds SET note = 'VIP'", "refunds: note='VIP'"),
        ("UPDATE refunds SET state = 'closed'", "refunds: state='closed'"),
        ("UPDATE orders SET total = 0 WHERE id = 1", "orders: total=0.0"),
    ],
)
def test_extra_column_on_the_right_row_fails(db, statement, column):
    message = failure(db, [REFUND, MARK, statement], *ASKED)
    assert "these columns were also written" in message and column in message


def test_ignored_column_and_table(db):
    noise = ["UPDATE orders SET updated_at = 't1'", "INSERT INTO log VALUES ('x')"]
    with expect_only(db, *ASKED, ignore=["orders.updated_at", "log"]):
        run(db, REFUND, MARK, *noise)


def test_values_can_be_any_a_type_or_a_function(db):
    with expect_only(
        db, updated("orders", {"id": 1}, status=ANY), inserted("refunds", order_id=int, amount=lambda a: 0 < a <= 40)
    ):
        run(db, REFUND, MARK)
    assert "not done" in failure(db, [REFUND], inserted("refunds", order_id=str, amount=ANY))


def test_one_change_cannot_satisfy_two_expectations(db):
    assert "not done" in failure(db, [REFUND], inserted("refunds", order_id=1, amount=40), inserted("refunds", order_id=1, amount=40))


@pytest.mark.parametrize("flip", [False, True])
def test_vague_expectation_does_not_steal_the_exact_ones_row(db, flip):
    expected = [inserted("refunds", order_id=ANY, amount=ANY), inserted("refunds", order_id=1, amount=40)]
    with expect_only(db, *(reversed(expected) if flip else expected)):
        run(db, REFUND, "INSERT INTO refunds (order_id, amount) VALUES (2, 15)")


def test_each_expectation_gets_the_row_it_fits_best(db):
    with expect_only(
        db, inserted("refunds", order_id=ANY, amount=ANY), inserted("refunds", order_id=ANY, amount=ANY, note=ANY)
    ):
        run(db, "INSERT INTO refunds (order_id, amount, note) VALUES (1, 40, 'VIP'), (2, 15, NULL)")


@pytest.mark.parametrize(
    "statement", ["CREATE TABLE extra (x)", "DROP TABLE refunds", "ALTER TABLE orders ADD COLUMN x", "CREATE INDEX i ON orders (status)"]
)
def test_schema_changes_are_changes(db, statement):
    assert "sqlite_schema" in failure(db, [statement])


def test_identical_rows_without_a_primary_key_are_counted(db):
    assert "deleted log: line='same'" in failure(db, ["DELETE FROM log WHERE rowid = 2"])


def test_null_primary_keys_do_not_hide_rows(db):
    run(db, "CREATE TABLE t (k TEXT PRIMARY KEY, v)")
    assert failure(db, ["INSERT INTO t VALUES (NULL, 1), (NULL, 2)"]).count("inserted t") == 2


def test_type_change_is_a_change(db):
    run(db, "CREATE TABLE t (k INTEGER PRIMARY KEY, v); INSERT INTO t VALUES (1, 1)")
    assert "v: 1 -> 1.0" in failure(db, ["UPDATE t SET v = 1.0"])


def test_without_rowid_quoted_names_and_invalid_text(db):
    run(db, 'CREATE TABLE "a ""b.c" (rowid TEXT, "x y" BLOB, PRIMARY KEY (rowid)) WITHOUT ROWID')
    change = "INSERT INTO \"a \"\"b.c\" VALUES ('k', CAST(x'ff' AS TEXT))"
    assert "inserted a \"b.c" in failure(db, [change])
    run(db, 'DELETE FROM "a ""b.c"')
    with expect_only(db, ignore='a "b.c'):
        run(db, change)


def test_typos_are_errors_not_failures(db):
    for expected, options in [
        ([inserted("refund", amount=1)], {}),
        ([inserted("refunds", amout=1)], {}),
        ([], {"ignore": ["orders.updatedat"]}),
    ]:
        with pytest.raises(ValueError, match="no (table|column)"):
            with expect_only(db, *expected, **options):
                pass
    with pytest.raises(ValueError, match="needs the new values"):
        updated("orders", {"id": 1})


def test_error_in_the_block_is_not_replaced(db):
    with pytest.raises(ZeroDivisionError):
        with expect_only(db):
            run(db, REFUND)
            1 / 0


def test_missing_database_is_an_error_and_is_not_created(tmp_path):
    with pytest.raises(FileNotFoundError, match="no SQLite database"):
        with expect_only(tmp_path / "typo.db"):
            pass
    assert not (tmp_path / "typo.db").exists()


def test_open_connection_and_row_factory():
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.row_factory = lambda cursor, row: {c[0]: v for c, v in zip(cursor.description, row)}
        conn.executescript(SCHEMA)
        with expect_only(conn, *ASKED):
            conn.execute(REFUND)
            conn.execute(MARK)


def test_report_as_a_score(db):
    with watch(db) as seen:
        run(db, REFUND, REFUND, MARK)
    report = seen.check(*ASKED)
    assert not report.ok and len(report.repeated) == 1 and len(seen.changes) == 3


def test_long_reports_are_cut(db):
    many = "INSERT INTO log SELECT 'n' FROM (WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c LIMIT 500) SELECT x FROM c)"
    assert "... and 480 more" in failure(db, [many])


def test_ignore_accepts_a_star_and_skips_the_table(db):
    with expect_only(db, *ASKED, ignore=["*.updated_at", "lo*"]):
        run(db, REFUND, MARK, "UPDATE orders SET updated_at = 't1'", "DELETE FROM log")
    with pytest.raises(ValueError, match="is ignored"):
        with expect_only(db, inserted("log", line="x"), ignore="log"):
            pass


def test_database_urls_are_never_printed():
    with pytest.raises(ValueError) as caught:
        watch("mysql://root:secret@host/db").__enter__()
    assert "secret" not in str(caught.value) and "mysql" in str(caught.value)
