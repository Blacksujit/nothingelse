"""Read every row of a SQLite database into memory."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from ._snapshot import Table


SCHEMA = "sqlite_schema"


def read(source, skip) -> dict[str, Table]:
    if isinstance(source, sqlite3.Connection):
        return _read(source, skip)
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f"no SQLite database at {path.resolve()}")
    # Read-only, so watching can never create or alter the database under test.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.text_factory = lambda raw: raw.decode("utf-8", "surrogateescape")
        conn.execute("BEGIN")  # one transaction: all tables are read at the same moment
        return _read(conn, skip)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _query(conn, sql):
    cursor = conn.cursor()
    cursor.row_factory = None  # a caller's connection may use sqlite3.Row or a custom factory
    return cursor.execute(sql)


def _read(conn, skip) -> dict[str, Table]:
    if sqlite3.sqlite_version_info < (3, 37):
        raise RuntimeError(f"nothingelse needs SQLite 3.37 or newer, this Python has {sqlite3.sqlite_version}")
    tables = {}
    for schema, name, kind, _, without_rowid, _ in _query(conn, "PRAGMA table_list").fetchall():
        # Views are derived and shadow tables belong to a virtual table that is read itself.
        if schema == "main" and kind in ("table", "virtual") and not name.startswith("sqlite_"):
            tables[name] = _read_table(conn, name, bool(without_rowid), skip(name))
    # The schema is watched like a table, so a new table or a dropped index is a change too.
    schema = _query(conn, "SELECT type, name, sql FROM main.sqlite_master WHERE name NOT LIKE 'sqlite\\_%' ESCAPE '\\'")
    rows = {(kind, name): {"type": kind, "name": name, "sql": sql} for kind, name, sql in schema}
    tables[SCHEMA] = Table(["type", "name", "sql"], ["type", "name"], {}, rows)
    return tables


def _read_table(conn, name, without_rowid, skipped) -> Table:
    # hidden != 0 marks generated columns, which only repeat a change made elsewhere.
    info = [c for c in _query(conn, f"PRAGMA table_xinfo({_quote(name)})").fetchall() if c[6] == 0]
    columns = [c[1] for c in info]
    key = [c[1] for c in sorted((c for c in info if c[5]), key=lambda c: c[5])]
    taken = {c.lower() for c in columns}
    rowid = None if without_rowid else next((r for r in ("rowid", "_rowid_", "oid") if r not in taken), None)
    if skipped:
        return Table(columns, key, {}, {})
    if not key and rowid is None:
        raise RuntimeError(f"cannot tell the rows of table {name!r} apart: it has no primary key and hides its rowid")

    rows = {}
    select = ", ".join([rowid or "NULL", *map(_quote, columns)])
    for row_id, *values in _query(conn, f"SELECT {select} FROM {_quote(name)}"):
        row = dict(zip(columns, values))
        identity = tuple(row[c] for c in key)
        if not identity or None in identity:  # SQLite allows several NULLs in a primary key
            identity += (row_id,)
        rows[identity] = row
    return Table(columns, key, _defaults(conn, info), rows)


def _defaults(conn, info) -> dict[str, object]:
    defaults = {}
    for _, column, _, _, expression, *_ in info:
        if expression is not None:
            try:
                defaults[column] = _query(conn, f"SELECT {expression}").fetchone()[0]
            except sqlite3.Error:
                pass  # unknown default: the column is then reported, never skipped
    return defaults
