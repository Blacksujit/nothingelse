"""Read every row of a Postgres database into memory."""
from __future__ import annotations

import re
from collections import Counter

from ._snapshot import Table

SCHEMA = "pg_schema"
IDLE, IN_TRANSACTION = 0, 2  # libpq transaction states, the same in psycopg and psycopg2

# row_security=off turns "rows silently hidden from this user" into an error. An empty search_path
# makes Postgres print the same definition whatever path the agent has set.
SETTINGS = {"row_security": "off", "search_path": "", "lock_timeout": "10s"}

USER_SCHEMA = "n.nspname <> 'information_schema' AND n.nspname !~ '^pg_'"
NOT_FROM_EXTENSION = "NOT EXISTS (SELECT FROM pg_depend d WHERE d.objid = {}.oid AND d.deptype = 'e')"

# Partitions are left out because their parent already returns their rows.
TABLES = f"""
SELECT c.oid, c.relkind::text, n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p') AND NOT c.relispartition AND {USER_SCHEMA} AND {NOT_FROM_EXTENSION.format('c')}
"""
COLUMNS = """
SELECT a.attrelid, a.attnum, a.attname, format_type(a.atttypid, a.atttypmod), pg_get_expr(d.adbin, d.adrelid)
FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
WHERE a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = '' ORDER BY a.attrelid, a.attnum
"""
# The primary key first, else any unique index that identifies every row.
KEYS = """
SELECT i.indrelid, i.indisprimary, array_to_string(i.indkey[0:i.indnkeyatts - 1], ' ') FROM pg_index i
WHERE i.indisunique AND i.indisvalid AND i.indpred IS NULL AND i.indexprs IS NULL
  AND NOT EXISTS (SELECT FROM pg_attribute a WHERE a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey) AND NOT a.attnotnull)
ORDER BY i.indisprimary DESC, i.indexrelid
"""
DEFINITIONS = f"""
SELECT 'table', n.nspname || '.' || c.relname, coalesce(string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
    || CASE WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END || coalesce(' DEFAULT ' || pg_get_expr(d.adbin, d.adrelid), ''),
    ', ' ORDER BY a.attnum), '')
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
WHERE c.relkind IN ('r', 'p', 'f') AND {USER_SCHEMA} GROUP BY n.nspname, c.relname
UNION ALL SELECT 'index', n.nspname || '.' || c.relname, pg_get_indexdef(c.oid)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('i', 'I') AND {USER_SCHEMA}
UNION ALL SELECT 'view', n.nspname || '.' || c.relname, pg_get_viewdef(c.oid)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('v', 'm') AND {USER_SCHEMA}
UNION ALL SELECT 'sequence', n.nspname || '.' || c.relname, ''
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'S' AND {USER_SCHEMA}
UNION ALL SELECT 'constraint', n.nspname || '.' || c.relname || '.' || k.conname, pg_get_constraintdef(k.oid)
FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {USER_SCHEMA}
UNION ALL SELECT 'trigger', n.nspname || '.' || c.relname || '.' || t.tgname, pg_get_triggerdef(t.oid) || ' ' || t.tgenabled::text
FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE NOT t.tgisinternal AND {USER_SCHEMA}
UNION ALL SELECT 'function', p.oid::regprocedure::text, pg_get_functiondef(p.oid)
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE p.prokind IN ('f', 'p') AND {USER_SCHEMA} AND {NOT_FROM_EXTENSION.format('p')}
"""
# Only plain values. Running any other default could have an effect: nextval() uses up a number.
LITERAL = re.compile(r"\(?(?:'(?:[^']|'')*'|-?\d+(?:\.\d+)?|true|false)\)?(?:::[\w .\"]+(?:\([\d,]+\))?(?:\[\])*)*")


def read_url(url, skip) -> dict[str, Table]:
    try:
        import psycopg
    except ImportError:
        raise ImportError("a postgresql:// URL needs psycopg: pip install 'nothingelse[postgres]'") from None
    with psycopg.connect(url) as conn:
        return read_connection(conn, skip)


def read_connection(conn, skip) -> dict[str, Table]:
    if hasattr(conn, "__aenter__"):
        raise TypeError("async connections are not supported: pass a postgresql:// URL instead")
    if conn.closed:
        raise ValueError("the Postgres connection is closed")
    state = conn.info.transaction_status
    if state == IDLE:
        return _read_idle(conn, skip)
    if state != IN_TRANSACTION:
        raise RuntimeError("the Postgres connection is in a failed transaction: roll it back before watching")
    # The caller's transaction is open: read what it sees, and hand its settings back.
    old = {name: _query(conn, f"SELECT current_setting('{name}')")[0][0] for name in SETTINGS}
    _set(conn, SETTINGS)
    tables = _read(conn, skip)
    _set(conn, old)
    return tables


def _read_idle(conn, skip):
    # Always ended again: a transaction left open could hide what others write later.
    try:
        if conn.autocommit:
            _execute(conn, "BEGIN")
        _execute(conn, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        _set(conn, SETTINGS)
        return _read(conn, skip)
    finally:
        if not conn.closed:
            if conn.autocommit:
                _execute(conn, "ROLLBACK")
            else:
                conn.rollback()


def _set(conn, settings):
    for name, value in settings.items():
        quoted = value.replace("'", "''")
        _execute(conn, f"SELECT set_config('{name}', '{quoted}', true)")


def _execute(conn, sql):
    if type(conn).__module__.startswith("psycopg2") or not hasattr(conn, "row_factory"):
        from psycopg2.extensions import cursor

        cur = conn.cursor(cursor_factory=cursor)
        cur.execute(sql)
    else:
        from psycopg.rows import tuple_row

        cur = conn.cursor(row_factory=tuple_row)
        cur.execute(sql, prepare=False)  # a precaution: no cached plans on a connection the agent may share
    return cur


def _query(conn, sql):
    return _execute(conn, sql).fetchall()


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _read(conn, skip) -> dict[str, Table]:
    columns, keys = {}, {}
    for oid, *column in _query(conn, COLUMNS):
        columns.setdefault(oid, []).append(column)
    for oid, _, numbers in _query(conn, KEYS):
        keys.setdefault(oid, [int(n) for n in numbers.split()])
    tables = {}
    for oid, kind, schema, relation in _query(conn, TABLES):
        name = relation if schema == "public" else f"{schema}.{relation}"
        info = columns.get(oid, [])
        names = {number: column for number, column, *_ in info}
        key = [names[n] for n in keys.get(oid, []) if n in names]
        if len(key) != len(keys.get(oid, [])):
            key = []  # the key uses a generated column
        table = tables[name] = Table(list(names.values()), key, {}, {})
        if not skip(name):
            table.defaults = _defaults(conn, info)
            # Without ONLY, an inherited-from table would repeat the rows of its children.
            only = "" if kind == "p" else "ONLY "
            table.rows = _rows(conn, table, f"{only}{_quote(schema)}.{_quote(relation)}")
    rows = {(kind, name): dict(type=kind, name=name, sql=sql) for kind, name, sql in _query(conn, DEFINITIONS)}
    tables[SCHEMA] = Table(["type", "name", "sql"], ["type", "name"], {}, rows)
    return tables


def _rows(conn, table, relation):
    rows, seen = {}, Counter()
    for values in _execute(conn, f"SELECT {', '.join(map(_quote, table.columns))} FROM {relation}"):
        row = {c: bytes(v) if isinstance(v, memoryview) else v for c, v in zip(table.columns, values)}
        if table.key:
            identity = tuple(_hashable(row[c]) for c in table.key)
        else:  # nothing names the row, so equal rows are told apart by counting them
            content = repr(row)
            seen[content] += 1
            identity = (content, seen[content])
        rows[identity] = row
    return rows


def _hashable(value):
    return repr(value) if isinstance(value, (list, dict)) else value


def _defaults(conn, info):
    literal = [(name, kind, default) for _, name, kind, default in info if default and LITERAL.fullmatch(default)]
    if not literal:
        return {}
    values = _query(conn, "SELECT " + ", ".join(f"({default})::{kind}" for _, kind, default in literal))[0]
    return {name: value for (name, *_), value in zip(literal, values)}
