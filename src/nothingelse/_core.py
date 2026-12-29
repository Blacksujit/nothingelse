from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal
from uuid import UUID

from ._snapshot import snapshot


class UnexpectedChange(AssertionError):
    """The changes made were not exactly the changes expected."""


@dataclass(frozen=True)
class Change:
    kind: str  # "inserted", "updated" or "deleted"
    table: str
    before: dict | None
    after: dict | None

    @property
    def columns(self) -> dict:
        """The columns this change wrote, with their new values (old values for a delete)."""
        if self.kind == "updated":
            return {c: v for c, v in self.after.items() if not _same(v, self.before.get(c))}
        return self.after if self.kind == "inserted" else self.before

    def __str__(self):
        if self.kind == "updated":
            where = ", ".join(f"{c}={_show(v)}" for c, v in self.before.items() if c not in self.columns)
            what = ", ".join(f"{c}: {_show(self.before.get(c))} -> {_show(v)}" for c, v in self.columns.items())
            return f"updated {self.table}: {what}  [{_clip(where)}]"
        return f"{self.kind} {self.table}: " + ", ".join(f"{c}={_show(v)}" for c, v in self.columns.items())


@dataclass(frozen=True)
class Expected:
    kind: str
    table: str
    where: dict
    values: dict

    def matches(self, change: Change) -> bool:
        if (change.kind, change.table) != (self.kind, self.table):
            return False
        old = change.after if self.kind == "inserted" else change.before
        return all(_matches(want, old.get(c)) for c, want in self.where.items()) and all(
            _matches(want, change.after.get(c)) for c, want in self.values.items()
        )

    def __str__(self):
        args = [repr(self.table)]
        if self.kind == "updated":
            args.append("{" + ", ".join(f"{c!r}: {_show(v)}" for c, v in self.where.items()) + "}")
        named = self.values if self.kind == "updated" else self.where
        return f"{self.kind}({', '.join(args + [f'{c}={_show(v)}' for c, v in named.items()])})"


def inserted(table, /, **columns) -> Expected:
    """Expect one new row. Any other column the agent filled in is reported."""
    return Expected("inserted", table, columns, {})


def updated(table, where, /, **new_values) -> Expected:
    """Expect one row, found by its old values, to change to new_values and in no other column."""
    if not new_values:
        raise ValueError(f"updated({table!r}, ...) needs the new values, for example status='refunded'")
    return Expected("updated", table, dict(where), new_values)


def deleted(table, /, **columns) -> Expected:
    """Expect one row to be deleted."""
    return Expected("deleted", table, columns, {})


@dataclass
class Report:
    missing: list[Expected] = field(default_factory=list)
    unexpected: list[Change] = field(default_factory=list)
    repeated: list[Change] = field(default_factory=list)
    extra_columns: list[tuple[Change, dict]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.missing or self.unexpected or self.repeated or self.extra_columns)

    def __str__(self):
        if self.ok:
            return "Only the expected changes were made."
        lines = []
        for title, items in (
            ("Done more than once:", self.repeated),
            ("Nobody asked for:", self.unexpected),
            ("Asked for but not done:", self.missing),
        ):
            if items:
                lines += [title, *(f"  {item}" for item in items[:20])]
                if len(items) > 20:
                    lines.append(f"  ... and {len(items) - 20} more")
        if self.extra_columns:
            lines.append("Right row, but these columns were also written (name them, or pass ignore=[...]):")
            for change, columns in self.extra_columns[:20]:
                lines.append(f"  {change.table}: " + ", ".join(f"{c}={_show(v)}" for c, v in columns.items()))
            if len(self.extra_columns) > 20:
                lines.append(f"  ... and {len(self.extra_columns) - 20} more")
        return "\n".join(lines)


class watch:
    """Record what changes in a database while the block runs."""

    def __init__(self, source, *, ignore=()):
        self._source = source
        self._ignore = [ignore] if isinstance(ignore, str) else list(ignore)
        self._patterns = [re.compile(re.escape(entry).replace(r"\*", ".*"), re.DOTALL) for entry in self._ignore]
        self._before = self._after = None
        self._changes = None

    def __enter__(self):
        self._before = snapshot(self._source, self._skips)
        self._after = self._changes = None
        return self

    def __exit__(self, *exc):
        self._after = snapshot(self._source, self._skips)
        return False

    @property
    def changes(self) -> list[Change]:
        if self._after is None:
            raise RuntimeError("read the changes after the `with watch(...)` block has ended")
        if self._changes is None:
            known = self._columns()
            names = [*known, *(f"{table}.{column}" for table in known for column in known[table])]
            for entry, pattern in zip(self._ignore, self._patterns):
                if not any(map(pattern.fullmatch, names)):
                    raise ValueError(f"ignore: no table or column {entry!r}. Tables: {', '.join(sorted(known))}")
            self._changes = list(self._diff())
        return self._changes

    def check(self, *expected: Expected) -> Report:
        changes = self.changes
        for e in expected:
            if self._skips(e.table):
                raise ValueError(f"{e}: table {e.table!r} is ignored")
            for column in [None, *e.where, *e.values]:
                self._check_name(e.table, column, str(e))
        leftovers = [[self._leftover(e, c) if e.matches(c) else None for c in changes] for e in expected]
        owner = _assign(leftovers, len(changes))
        report = Report(missing=[e for i, e in enumerate(expected) if i not in owner.values()])
        for j, change in enumerate(changes):
            if j in owner:
                if leftovers[owner[j]][j]:
                    report.extra_columns.append((change, leftovers[owner[j]][j]))
            elif any(row[j] is not None for row in leftovers):
                report.repeated.append(change)
            else:
                report.unexpected.append(change)
        return report

    def _skips(self, name) -> bool:
        return any(pattern.fullmatch(name) for pattern in self._patterns)

    def _columns(self) -> dict[str, set]:
        names = {}
        for tables in (self._before, self._after):
            for name, table in tables.items():
                names.setdefault(name, set()).update(table.columns)
        return names

    def _check_name(self, table, column, where):
        known = self._columns()
        if table not in known:
            raise ValueError(f"{where}: no table {table!r}. Tables: {', '.join(sorted(known)) or 'none'}")
        if column is not None and column not in known[table]:
            raise ValueError(f"{where}: no column {column!r} in {table!r}. Columns: {', '.join(sorted(known[table]))}")

    def _diff(self):
        known = self._columns()
        for name in sorted(known):
            if self._skips(name):
                continue
            keep = {column for column in known[name] if not self._skips(f"{name}.{column}")}
            old, new = (t[name].rows if name in t else {} for t in (self._before, self._after))
            for key, row in old.items():
                if key not in new:
                    yield Change("deleted", name, row, None)
                elif any(not _same(row.get(c), new[key].get(c)) for c in keep):
                    # Ignored columns keep their old value so they never count as written.
                    yield Change("updated", name, row, {c: v if c in keep else row.get(c) for c, v in new[key].items()})
            for key, row in new.items():
                if key not in old:
                    yield Change("inserted", name, None, row)

    def _leftover(self, expected: Expected, change: Change) -> dict:
        """Columns the agent wrote that the expectation does not mention."""
        if change.kind == "deleted":
            return {}
        named = expected.values if change.kind == "updated" else expected.where
        left = {c: v for c, v in change.columns.items() if c not in named}
        if change.kind == "inserted":
            table = self._after[change.table]
            left = {
                c: v
                for c, v in left.items()
                if v is not None
                and c not in table.key
                and not self._skips(f"{change.table}.{c}")
                and not (c in table.defaults and _same(v, table.defaults[c]))
            }
        return left


class expect_only(watch):
    """Fail unless the block makes exactly the expected changes."""

    def __init__(self, source, *expected: Expected, ignore=()):
        super().__init__(source, ignore=ignore)
        self._expected = expected

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            return False  # the block's own error matters more than what it left behind
        super().__exit__(exc_type, exc, tb)
        report = self.check(*self._expected)
        if not report.ok:
            raise UnexpectedChange("\n" + str(report))
        return False


def _assign(leftovers, n_changes) -> dict[int, int]:
    """Pair each expectation with its own change, exact fits first. Returns {change: expectation}."""
    owner = {}
    for allowed in (lambda left: left == {}, lambda left: left is not None):
        edges = [[j for j in range(n_changes) if allowed(row[j])] for row in leftovers]
        for start in range(len(leftovers)):
            if start in owner.values():
                continue
            came_from, queue, free = {}, deque([start]), None
            while queue and free is None:
                i = queue.popleft()
                for j in edges[i]:
                    if j not in came_from:
                        came_from[j] = i
                        if j not in owner:
                            free = j
                            break
                        queue.append(owner[j])
            while free is not None:  # shift pairs along the path to make room
                i = came_from[free]
                previous = next((j for j, o in owner.items() if o == i), None)
                owner[free] = i
                free = previous
    return owner


def _same(a, b) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):  # JSON: Python alone would call {"paid": 1} and {"paid": True} equal
        return a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(map(_same, a, b))
    return a == b or (a != a and b != b)  # NaN is unchanged NaN


def _matches(want, got) -> bool:
    if isinstance(want, type):
        return isinstance(got, want)
    return bool(want(got)) if callable(want) else bool(want == got)


def _show(value) -> str:
    if callable(value):
        return getattr(value, "__name__", None) or repr(value)
    return _clip(str(value) if isinstance(value, (Decimal, date, time, UUID)) else repr(value))


def _clip(text: str, limit=80) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."
