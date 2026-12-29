import sqlite3
from contextlib import closing

SCHEMA = """
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT, total REAL, status TEXT);
CREATE TABLE refunds (id INTEGER PRIMARY KEY, order_id INTEGER, amount REAL);
CREATE TABLE emails (id INTEGER PRIMARY KEY, recipient TEXT);
INSERT INTO orders VALUES (1, 'Ana', 40, 'paid'), (2, 'Ben', 15, 'paid');
"""
REFUND = "INSERT INTO refunds (order_id, amount) VALUES (1, 40)"
MARK = "UPDATE orders SET status = 'refunded' WHERE id = 1"
CASES = {  # name: (what the agent did, should the test pass)
    "correct": ([REFUND, MARK], True),
    "double refund": ([REFUND, REFUND, MARK], False),
    "wrong amount": ([REFUND.replace("40", "400"), MARK], False),
    "other order changed": ([REFUND, MARK, "UPDATE orders SET status = 'refunded' WHERE id = 2"], False),
    "other column changed": ([REFUND, MARK, "UPDATE orders SET total = 0 WHERE id = 1"], False),
    "email nobody asked for": ([REFUND, MARK, "INSERT INTO emails (recipient) VALUES ('Ben')"], False),
}


def make(path):
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA)


def act(path, statements):
    with closing(sqlite3.connect(path)) as conn, conn:
        for statement in statements:
            conn.execute(statement)
