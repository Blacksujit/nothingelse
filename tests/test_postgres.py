"""Runs against a real server: set NOTHINGELSE_PG_URL to one where databases may be created."""
import os
import uuid
from contextlib import closing
from unittest.mock import ANY

import pytest

from nothingelse import UnexpectedChange, deleted, expect_only, inserted, updated, watch

SERVER = os.environ.get("NOTHINGELSE_PG_URL")
if not SERVER:
    pytest.skip("NOTHINGELSE_PG_URL is not set", allow_module_level=True)
psycopg = pytest.importorskip("psycopg")
psycopg2 = pytest.importorskip("psycopg2")

SCHEMA = """
CREATE TABLE orders (id serial PRIMARY KEY, status text, total numeric(10,2), created_at timestamptz DEFAULT now());
CREATE TABLE refunds (id serial PRIMARY KEY, order_id int, amount numeric(10,2), note text,
    state varchar(10) DEFAULT 'open', tries int DEFAULT 0, meta jsonb DEFAULT '{}', created_at timestamptz DEFAULT now());
CREATE SCHEMA audit;
CREATE TABLE audit.log (line text);
INSERT INTO orders (status, total) VALUES ('paid', 40), ('paid', 15);
INSERT INTO audit.log VALUES ('same'), ('same');
"""
REFUND = "INSERT INTO refunds (order_id, amount) VALUES (1, 40)"
MARK = "UPDATE orders SET status = 'refunded' WHERE id = 1"
ASKED = (updated("orders", {"id": 1}, status="refunded"), inserted("refunds", order_id=1, amount=40))
TIMES = "*.created_at"


@pytest.fixture
def db():
    name = f"ne_{uuid.uuid4().hex}"
    run(SERVER, f"CREATE DATABASE {name}")
    url = psycopg.conninfo.conninfo_to_dict(SERVER)
    url = f"postgresql://{url['user']}:{url['password']}@{url['host']}:{url['port']}/{name}"
    run(url, SCHEMA)
    yield url
    run(SERVER, f"DROP DATABASE {name} WITH (FORCE)")


def run(url, *statements):
    with psycopg.connect(url, autocommit=True) as conn:
        for statement in statements:
            conn.execute(statement)


def failure(db, statements, *expected, **options):
    with pytest.raises(UnexpectedChange) as caught:
        with expect_only(db, *expected, **options):
            run(db, *statements)
    return str(caught.value)


def test_exactly_what_was_asked_passes(db):
    with expect_only(db, *ASKED, ignore=TIMES):
        run(db, REFUND, MARK)
    with expect_only(db.replace("postgresql://", "postgresql+psycopg://")):
        pass


def test_repeated_and_unasked_changes_fail(db):
    message = failure(db, [REFUND, REFUND, MARK, "INSERT INTO audit.log VALUES ('x')"], *ASKED, ignore=TIMES)
    assert "Done more than once:\n  inserted refunds: id=2, order_id=1, amount=40.00" in message
    assert "Nobody asked for:\n  inserted audit.log: line='x'" in message


def test_filled_in_columns_fail_but_plain_defaults_do_not(db):
    assert "refunds: created_at=" in failure(db, [REFUND, MARK], *ASKED)
    message = failure(db, [REFUND, MARK, "UPDATE refunds SET state='shut', tries=1, meta='{\"a\":1}'"], *ASKED, ignore=TIMES)
    assert "refunds: state='shut', tries=1, meta={'a': 1}" in message


def test_watching_does_not_use_up_sequence_numbers(db):
    run(db, "CREATE SEQUENCE s", "CREATE TABLE t (id int PRIMARY KEY, n int DEFAULT nextval('s'))")
    with expect_only(db):
        pass
    with psycopg.connect(db) as conn:
        with expect_only(conn):
            conn.execute("SELECT 1")
        assert conn.execute("SELECT nextval('s')").fetchone() == (1,)


def test_json_true_is_not_one_and_nan_is_unchanged(db):
    run(db, "CREATE TABLE t (id int PRIMARY KEY, j jsonb, f float8)", "INSERT INTO t VALUES (1, '{\"paid\": 1}', 'NaN')")
    with expect_only(db):
        pass
    assert "j: {'paid': 1} -> {'paid': True}" in failure(db, ["UPDATE t SET j = '{\"paid\": true}'"])


def test_tables_without_a_primary_key(db):
    assert "deleted audit.log: line='same'" in failure(
        db, ["DELETE FROM audit.log WHERE ctid = (SELECT min(ctid) FROM audit.log)"])
    run(db, "CREATE TABLE u (code text NOT NULL UNIQUE, v int)", "INSERT INTO u VALUES ('a', 1)")
    with expect_only(db, updated("u", {"code": "a"}, v=2)):
        run(db, "UPDATE u SET v = 2")


def test_partitions_and_inherited_tables_are_counted_once(db):
    run(db, "CREATE TABLE p (id int, v int, PRIMARY KEY (id)) PARTITION BY RANGE (id)",
        "CREATE TABLE p1 PARTITION OF p FOR VALUES FROM (0) TO (10)",
        "CREATE TABLE parent (v int)", "CREATE TABLE child () INHERITS (parent)")
    with expect_only(db, inserted("p", v=1), inserted("child", v=2)):
        run(db, "INSERT INTO p VALUES (1, 1)", "INSERT INTO child VALUES (2)")


def test_odd_names_and_keys(db):
    run(db, 'CREATE SCHEMA "a.b"', 'CREATE TABLE "a.b"."it\'s ""x%s" (k int[] PRIMARY KEY, "c d" bytea, g int GENERATED ALWAYS AS (1) STORED)')
    with expect_only(db, inserted('a.b.it\'s "x%s', **{"c d": b"\x01"})):
        run(db, 'INSERT INTO "a.b"."it\'s ""x%s" VALUES (\'{1,2}\', \'\\x01\')')


@pytest.mark.parametrize("statement", [
    "CREATE TABLE extra (x int)", "DROP TABLE refunds", "ALTER TABLE orders ADD COLUMN x int",
    "ALTER TABLE orders ALTER status SET NOT NULL", "CREATE INDEX i ON orders (status)",
    "ALTER TABLE orders ADD CHECK (total > 0)", "CREATE VIEW v AS SELECT 1", "CREATE SEQUENCE s",
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'SELECT 1'",
])  # fmt: skip
def test_schema_changes_are_changes(db, statement):
    assert "pg_schema" in failure(db, [statement])


def test_changed_trigger_and_search_path(db):
    run(db, "CREATE FUNCTION f() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END'",
        "CREATE TRIGGER t BEFORE INSERT ON orders FOR EACH ROW EXECUTE FUNCTION f()")
    with closing(psycopg.connect(db, autocommit=True)) as conn, expect_only(conn):
        conn.execute("SET search_path = audit")
    assert "pg_schema" in failure(db, ["ALTER TABLE orders DISABLE TRIGGER t"])


def test_rows_hidden_from_the_user_are_an_error(db):
    role = f"r_{uuid.uuid4().hex}"
    run(db, f"CREATE ROLE {role} LOGIN PASSWORD 'pw'", "ALTER TABLE orders ENABLE ROW LEVEL SECURITY",
        f"GRANT USAGE ON SCHEMA audit TO {role}", f"GRANT SELECT ON ALL TABLES IN SCHEMA public, audit TO {role}")
    try:
        limited = db.replace(db.split("//")[1].split("@")[0], f"{role}:pw")
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
            with expect_only(limited):
                pass
        with expect_only(limited, ignore="orders"):
            pass
    finally:
        run(db, f"DROP OWNED BY {role}", f"DROP ROLE {role}")


@pytest.mark.parametrize("driver", [psycopg, psycopg2])
@pytest.mark.parametrize("autocommit", [False, True])
def test_idle_connection_sees_later_commits_and_stays_idle(db, driver, autocommit):
    with closing(driver.connect(db)) as conn:
        conn.autocommit = autocommit
        with pytest.raises(UnexpectedChange, match="Done more than once"):
            with expect_only(conn, *ASKED, ignore=TIMES):
                assert conn.info.transaction_status == 0
                run(db, REFUND, REFUND, MARK)
        assert conn.info.transaction_status == 0


@pytest.mark.parametrize("driver", [psycopg, psycopg2])
def test_open_transaction_is_read_and_left_as_it_was(db, driver):
    with closing(driver.connect(db)) as conn, conn.cursor() as cursor:
        cursor.execute("SET search_path = audit, public")
        with expect_only(conn, *ASKED, ignore=TIMES):
            cursor.execute(REFUND)
            cursor.execute(MARK)
        cursor.execute("SELECT count(*), current_setting('search_path'), current_setting('row_security') FROM refunds")
        assert cursor.fetchone() == (1, "audit, public", "on")
        conn.rollback()
    with watch(db) as seen:
        pass
    assert not seen.changes


def test_custom_row_factory(db):
    with closing(psycopg.connect(db, row_factory=psycopg.rows.dict_row)) as conn:
        with expect_only(conn, deleted("orders", id=2, total=15, created_at=ANY)):
            run(db, "DELETE FROM orders WHERE id = 2")


def test_failed_closed_and_async_connections_are_errors(db):
    conn = psycopg.connect(db)
    with pytest.raises(psycopg.Error):
        conn.execute("SELECT nope")
    with pytest.raises(RuntimeError, match="failed transaction"):
        watch(conn).__enter__()
    conn.close()
    with pytest.raises(ValueError, match="closed"):
        watch(conn).__enter__()


def test_unique_index_that_cannot_name_every_row_is_not_used(db):
    run(db, "CREATE TABLE n (code text UNIQUE, v int)",
        "CREATE TABLE g (a int, b int, d int GENERATED ALWAYS AS (b * 2) STORED, PRIMARY KEY (a, d))")
    assert failure(db, ["INSERT INTO n VALUES (NULL, 1), (NULL, 2)"]).count("inserted n") == 2
    assert failure(db, ["INSERT INTO g VALUES (1, 1), (1, 2)"]).count("inserted g") == 2


def test_primary_key_wins_over_an_older_unique_index(db):
    run(db, "CREATE TABLE t (code text NOT NULL UNIQUE, id int)", "ALTER TABLE t ADD PRIMARY KEY (id)", "INSERT INTO t VALUES ('a', 1)")
    with expect_only(db, updated("t", {"id": 1}, code="b")):
        run(db, "UPDATE t SET code = 'b'")


def test_generated_column_is_not_an_extra_change(db):
    run(db, "CREATE TABLE t (id int PRIMARY KEY, v int, d int GENERATED ALWAYS AS (v * 2) STORED)", "INSERT INTO t VALUES (1, 1)")
    with expect_only(db, updated("t", {"id": 1}, v=2)):
        run(db, "UPDATE t SET v = 2")


def test_bytes_are_readable_with_psycopg2(db):
    run(db, "CREATE TABLE t (id int PRIMARY KEY, v bytea)")
    with closing(psycopg2.connect(db)) as conn, pytest.raises(UnexpectedChange) as caught:
        with expect_only(conn):
            run(db, "INSERT INTO t VALUES (1, '\\x01')")
    assert r"v=b'\x01'" in str(caught.value)


def test_column_type_change_in_a_long_transaction(db):
    with closing(psycopg.connect(db)) as conn:
        conn.execute("SELECT 1")
        for _ in range(6):
            with expect_only(conn):
                pass
        with pytest.raises(UnexpectedChange, match="updated pg_schema"):
            with expect_only(conn):
                conn.execute("ALTER TABLE orders ALTER total TYPE text")
