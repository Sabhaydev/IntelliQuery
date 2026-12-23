"""Schema metadata, read from the live sample database through SQLAlchemy."""
import difflib
import threading
from collections import deque
from dataclasses import dataclass, field

from sqlalchemy import MetaData, String, func, inspect, select
from sqlalchemy.types import Integer, Numeric

from .db import get_engine
from .models import ColumnInfo, ColumnRef, TableInfo


@dataclass
class Schema:
    tables: dict[str, TableInfo]
    # distinct text values, so "IT" can be recognised as a department name
    values: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    averages: dict[tuple[str, str], float] = field(default_factory=dict)

    def column(self, table: str, column: str) -> ColumnInfo | None:
        info = self.tables.get(table)
        return next((c for c in info.columns if c.name == column), None) if info else None

    def tables_with(self, column: str) -> list[str]:
        return [t for t in self.tables if self.column(t, column)]

    def primary_key(self, table: str) -> str:
        cols = self.tables[table].columns
        return next((c.name for c in cols if c.primary_key), cols[0].name)

    def label_column(self, table: str) -> str:
        """The human-readable column: employee_name, department_name, role_name."""
        cols = self.tables[table].columns
        for c in cols:
            if c.kind == "text" and c.name.endswith("name"):
                return c.name
        return next((c.name for c in cols if c.kind == "text"), cols[0].name)

    def measures(self, table: str) -> list[str]:
        """Numeric columns worth comparing or averaging (so, not ids)."""
        return [
            c.name for c in self.tables[table].columns
            if c.kind == "number" and not c.primary_key and not c.references
            and not c.name.endswith("_id")
        ]

    def links(self, table: str) -> list[tuple[str, str, str]]:
        """Neighbouring tables as (other_table, my_column, their_column)."""
        out = [
            (c.references.table, c.name, c.references.column)
            for c in self.tables[table].columns if c.references
        ]
        for other, info in self.tables.items():
            out += [
                (other, c.references.column, c.name)
                for c in info.columns if c.references and c.references.table == table
            ]
        return out

    def path(self, start: str, goal: str) -> list[tuple[str, str, str, str]] | None:
        """Shortest foreign-key route as (from_table, from_col, to_table, to_col) steps."""
        queue, seen = deque([(start, [])]), {start}
        while queue:
            table, steps = queue.popleft()
            if table == goal:
                return steps
            for other, mine, theirs in self.links(table):
                if other not in seen:
                    seen.add(other)
                    queue.append((other, [*steps, (table, mine, other, theirs)]))
        return None


def closest(word: str, options, cutoff: float = 0.7) -> str | None:
    found = difflib.get_close_matches(word.lower(), list(options), n=1, cutoff=cutoff)
    return found[0] if found else None


def _load() -> Schema:
    engine = get_engine()
    insp = inspect(engine)
    tables: dict[str, TableInfo] = {}
    order = {"employees": 0, "departments": 1, "job_roles": 2}
    for name in sorted(insp.get_table_names("public"), key=lambda n: (order.get(n, 9), n)):
        keys = set(insp.get_pk_constraint(name).get("constrained_columns", []))
        refs = {
            fk["constrained_columns"][0]: ColumnRef(
                table=fk["referred_table"], column=fk["referred_columns"][0]
            )
            for fk in insp.get_foreign_keys(name) if len(fk["constrained_columns"]) == 1
        }
        tables[name] = TableInfo(name=name, columns=[
            ColumnInfo(
                name=c["name"],
                type=str(c["type"]).lower(),
                kind="number" if isinstance(c["type"], (Integer, Numeric))
                else "text" if isinstance(c["type"], String) else "other",
                nullable=c["nullable"],
                primary_key=c["name"] in keys,
                references=refs.get(c["name"]),
            )
            for c in insp.get_columns(name)
        ])
    schema = Schema(tables)
    meta = MetaData()
    meta.reflect(engine, only=list(tables))
    with engine.connect() as conn:
        for t, info in tables.items():
            for c in info.columns:
                col = meta.tables[t].c[c.name]
                if c.kind == "text":
                    rows = conn.execute(select(col).distinct().order_by(col).limit(200))
                    schema.values[(t, c.name)] = [r[0] for r in rows if r[0]]
                elif c.name in schema.measures(t):
                    avg = conn.execute(select(func.avg(col))).scalar()
                    if avg is not None:
                        schema.averages[(t, c.name)] = float(avg)
    return schema


_cache: Schema | None = None
_lock = threading.Lock()


def get_schema() -> Schema:
    global _cache
    if _cache is None:
        with _lock:
            if _cache is None:
                _cache = _load()
    return _cache
