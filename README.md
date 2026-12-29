<p align="center">
  <a href="https://github.com/Blacksujit/nothingelse"><img src="https://raw.githubusercontent.com/Blacksujit/nothingelse/main/docs/images/hero.png" width="840"
  alt="nothingelse. A whistling robot hands over the 40 dollar coin it was asked for, while a third arm slips out a second one."></a>
</p>

<p align="center">
  <a href="https://pypi.org/project/nothingelse/"><img src="https://img.shields.io/pypi/v/nothingelse" alt="PyPI version"></a>
  <a href="https://github.com/Blacksujit/nothingelse/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/Blacksujit/nothingelse/test.yml?branch=main&label=tests" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10 or newer">
  <img src="https://img.shields.io/badge/dependencies-0-blue" alt="No dependencies for SQLite">
  <a href="https://github.com/Blacksujit/nothingelse/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT licence"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#does-this-really-happen">Proof</a> ·
  <a href="#use">Use</a> ·
  <a href="https://github.com/Blacksujit/nothingelse/blob/main/docs/postgres.md">Postgres</a> ·
  <a href="#limits">Limits</a> ·
  <a href="https://github.com/Blacksujit/nothingelse/blob/main/CONTRIBUTING.md">Contributing</a>
</p>

# nothingelse

**Test that your AI agent did what you asked, and nothing else.**

An agent refunds a customer. The payment tool times out, the agent tries again, and the customer is paid twice.
Your test checks "is the order refunded?" and passes.

`nothingelse` compares the database before and after the agent runs. You list the changes you asked for.
Any other change fails the test.

## Quick start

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

## How it works

1. Read every table before your agent runs.
2. Let the agent do its work.
3. Read every table again and compare.
4. Match each change to one you listed. Anything extra, missing or repeated fails the test, and the message names the row.

It works with any agent or framework, because it looks only at the database. No model, no account, nothing leaves your machine.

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

Postgres details, such as schemas, `now()` columns and row-level security, are in [docs/postgres.md](https://github.com/Blacksujit/nothingelse/blob/main/docs/postgres.md).

### Score a run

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

## Contributing

Bug reports with a small failing example help most. See [CONTRIBUTING.md](https://github.com/Blacksujit/nothingelse/blob/main/CONTRIBUTING.md) to run the tests,
[SECURITY.md](https://github.com/Blacksujit/nothingelse/blob/main/SECURITY.md) to report a security problem, and [CHANGELOG.md](https://github.com/Blacksujit/nothingelse/blob/main/CHANGELOG.md) for what changed.

## Star history

<a href="https://star-history.com/#Blacksujit/nothingelse&Date">
  <img src="https://api.star-history.com/svg?repos=Blacksujit/nothingelse&type=Date" width="600" alt="Star history chart">
</a>

## Licence

[MIT](https://github.com/Blacksujit/nothingelse/blob/main/LICENSE)
