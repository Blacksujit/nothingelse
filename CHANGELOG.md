# Changelog

## 0.1.0 (2026-12-29)

First release.

- `expect_only`: fail a test when a block of code changes anything in the database that was not listed.
- `watch`: the same check as a score, for evals and rewards.
- `inserted`, `updated` and `deleted`, with exact values, types, functions or `ANY`; `ignore` for columns and tables.
- SQLite without dependencies, and Postgres (tested on 17 and 18).
