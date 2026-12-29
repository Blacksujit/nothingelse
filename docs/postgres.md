# Postgres

Install `nothingelse[postgres]` and pass a `postgresql://` URL or an open `psycopg` or `psycopg2` connection.

- Tables outside the `public` schema are named `schema.table`.
- Columns filled by `now()` or another function count as written, so most apps want `ignore="*.created_at"`.
- Changed tables, constraints, indexes, views, sequences, triggers and functions are changes to `pg_schema`.
- An idle connection or a URL sees what has been committed. A connection with an open transaction sees that transaction.
- If row-level security hides rows from your user, you get an error, not a pass. The same goes for a table you may not read:
  use a user that may read everything, or `ignore` the table.
- With no primary key or unique index without empty values, an update shows as one row deleted and one inserted.
- Not watched: roles, grants, row-level security policies, types, sequence counters, foreign tables, the rows of
  materialized views, and tables that belong to an extension.
