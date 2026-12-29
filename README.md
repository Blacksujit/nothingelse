# nothingelse

**Test that your AI agent did what you asked, and nothing else.**

An agent refunds a customer. The payment tool times out, the agent tries again, and the customer is paid twice.
Your test checks "is the order refunded?" and passes.

`nothingelse` compares the database before and after the agent runs. You list the changes you asked for.
Any other change fails the test.

```
pip install nothingelse
```

```python
from nothingelse import expect_only, inserted, updated

def test_refund():
    with expect_only(
        "shop.db",
        updated("orders", {"id": 1}, status="refunded"),
        inserted("refunds", order_id=1, amount=40),
    ):
        my_agent("Refund order 1 in full")
```

```
UnexpectedChange:
Done more than once:
  inserted refunds: id=2, order_id=1, amount=40.0
```

## Does this really happen?

`examples/refund_agent.py` gives a real local model (qwen2.5:3b) one refund to make, 20 times.

| | usual check passed | nothingelse passed |
|---|---|---|
| payment tool answers normally | 20 of 20 | 20 of 20 |
| payment tool times out once, after the money moved | 20 of 20 | **4 of 20** |

In the other 16 runs the customer was refunded twice. This is one small model and one planted timeout: it shows the
kind of mistake, not how often your agent makes it.

## Use

- `inserted(table, **columns)`: one new row.
- `updated(table, {old values}, **new_values)`: one changed row.
- `deleted(table, **columns)`: one deleted row.
- A value can be exact, a type (`int`), a function (`lambda a: a <= 40`) or `unittest.mock.ANY`.
- `expect_only(db)` with no changes listed means nothing may change.
- `ignore=["orders.updated_at", "logs"]` skips a column or a table. `*` matches anything: `"*.created_at"`, `"audit.*"`.
- `db` is a SQLite file, a `postgresql://` URL, or an open `sqlite3`, `psycopg` or `psycopg2` connection.
- For a Postgres URL, install `nothingelse[postgres]`.

Each expected change covers one row. Columns the agent wrote but you did not list also fail the test, except the primary
key, empty values and column defaults. Created, altered or dropped tables and indexes are changes to `sqlite_schema`.

### Postgres

- Tables outside the `public` schema are named `schema.table`.
- Columns filled by `now()` or another function count as written, so most apps want `ignore="*.created_at"`.
- Changed tables, constraints, indexes, views, sequences, triggers and functions are changes to `pg_schema`.
- An idle connection or a URL sees what has been committed. A connection with an open transaction sees that transaction.
- If row-level security hides rows from your user, you get an error, not a pass. The same goes for a table you may not read:
  use a user that may read everything, or `ignore` the table.
- With no primary key or unique index without empty values, an update shows as one row deleted and one inserted.
- Not watched: roles, grants, row-level security policies, types, sequence counters, foreign tables, the rows of
  materialized views, and tables that belong to an extension.

To score a run instead of failing it, for evals or RL rewards:

```python
with watch("shop.db") as seen:
    my_agent("Refund order 1 in full")
reward = float(seen.check(updated(...), inserted(...)).ok)
```

## Limits

- SQLite and Postgres only. Tested on Postgres 17 and 18.
- It sees the database, not emails or calls to other services, unless your test tools record those in a table.
- It compares the start and the end. A change that was undone in between is not seen.
- It cannot tell who made a change, so use a database nothing else writes to.
- It reads the whole database twice, into memory: about 1 second for 100,000 rows. One million SQLite
  rows took 11 seconds and 860 MB.
- SQLite rows in a table with no primary key are told apart by SQLite's internal row number.

Python 3.10+ with SQLite 3.37 or newer. SQLite needs no other packages.

## Other tools

[OpenAdapt](https://github.com/OpenAdaptAI/OpenAdapt) also compares the whole database before and after an agent runs,
and does much more: MySQL and MariaDB, signed receipts, attributing changes to other users, and checking writes in
production. If you need any of that, use it.

`nothingelse` is only the test part. On the same small SQLite shop with one right and five wrong refunds
(openadapt-flow 4.3.0, December 2026):

| | lines in the test | judged correctly | what a failure shows |
|---|---|---|---|
| `nothingelse` | 5 | 6 of 6 | the row and its values |
| `capture_database` + `diff_database` | 5 | 5 of 6 (not a wrong amount) | counts and column names |
| the same, plus two `SELECT` checks | 8 | 6 of 6 | the same, plus the wrong value |
| a full contract | about 27 | 6 of 6 | which kind of write was refuted, and counts |

The code is in `examples/compare`. The author of `nothingelse` wrote all four, so check them against your own case.

## Development

- `pip install -e ".[dev]"`, then `pytest`. Postgres tests are skipped unless `NOTHINGELSE_PG_URL` is set.
- `tools/test-in-docker.sh 17 3.10` runs everything against a real Postgres.

MIT licence.
