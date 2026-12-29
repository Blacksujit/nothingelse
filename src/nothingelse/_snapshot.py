"""Pick the right reader for a database."""
from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Table:
    columns: list[str]
    key: list[str]
    defaults: dict[str, object]
    rows: dict[tuple, dict[str, object]]


def snapshot(source, skip: Callable[[str], bool]) -> dict[str, Table]:
    """Every row of every table. Tables that `skip` accepts are listed without their rows."""
    if isinstance(source, str) and "://" in source:
        scheme, rest = source.split("://", 1)
        if not re.fullmatch(r"postgres(ql)?(\+\w+)?", scheme):
            # The URL may hold a password, so only the scheme is shown.
            raise ValueError(f"cannot read a {scheme}:// database. Use postgresql://... or the path of a SQLite file")
        from . import _postgres

        return _postgres.read_url("postgresql://" + rest, skip)
    if isinstance(source, (str, os.PathLike, sqlite3.Connection)):
        from . import _sqlite

        return _sqlite.read(source, skip)
    if any(base.__module__.partition(".")[0] in ("psycopg", "psycopg2") for base in type(source).__mro__):
        from . import _postgres

        return _postgres.read_connection(source, skip)
    raise TypeError(
        "expected a SQLite path, a postgresql:// URL, or an open sqlite3, psycopg or psycopg2 connection, "
        f"got {type(source).__name__}"
    )
