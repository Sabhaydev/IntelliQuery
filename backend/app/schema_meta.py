"""Schema metadata, read from the live sample database through SQLAlchemy."""
import difflib
import threading
from collections import deque
from dataclasses import dataclass, field

from sqlalchemy import MetaData, String, func, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.types import Integer, Numeric

from .datasets import DATASETS, Dataset
from .db import get_engine
from .models import ColumnInfo, ColumnRef, TableInfo


@dataclass
class Schema:
    tables: dict[str, TableInfo]
    # distinct text values, so "IT" can be recognised as a department name
    values: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    averages: dict[tuple[str, str], float] = field(default_factory=dict)
    # links where one row has several partners, such as a customer with many orders
    repeats: set[tuple[str, str]] = field(default_factory=set)
    # text columns with more values than were read, so an unknown value is no reason to warn
    partial: set[tuple[str, str]] = field(default_factory=set)
    dataset: Dataset = field(default_factory=lambda: DATASETS["sample"])

    @property
    def main(self) -> str:
        return self.dataset.tables[0]

    @property
    def default_table(self) -> str:
        """What a question is about when it names no table."""
        return list(self.dataset.main_figure or self.dataset.tables)[-1]

    def fans_out(self, start: str, goal: str) -> bool:
        """Would joining goal onto start repeat rows of start?"""
        return any((other, theirs) in self.repeats and (ref := self.column(other, theirs).references) and ref.table == table
                   for table, _, other, theirs in self.path(start, goal) or [])

    def column(self, table: str, column: str) -> ColumnInfo | None:
        info = self.tables.get(table)
        return next((c for c in info.columns if c.name == column), None) if info else None

    def tables_with(self, column: str) -> list[str]:
        return [t for t in self.tables if self.column(t, column)]

    def primary_key(self, table: str) -> str:
        cols = self.tables[table].columns
        return next((c.name for c in cols if c.primary_key), cols[0].name)

    def label_column(self, table: str) -> str:
        """The human-readable column, such as employee_name. A table without one uses its id."""
        cols = self.tables[table].columns
        for c in cols:
            if c.kind == "text" and c.name.endswith("name"):
                return c.name
        return self.primary_key(table)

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


def _load(dataset: Dataset) -> Schema:
    engine = get_engine(dataset.source)
    own = dataset.key not in DATASETS
    insp = inspect(engine)
    tables: dict[str, TableInfo] = {}
    home = dataset.pg_schema
    for name in dataset.tables:
        keys = set(insp.get_pk_constraint(name, schema=home).get("constrained_columns", []))
        refs = {
            fk["constrained_columns"][0]: ColumnRef(
                table=fk["referred_table"], column=fk["referred_columns"][0]
            )
            for fk in insp.get_foreign_keys(name, schema=home) if len(fk["constrained_columns"]) == 1
            and fk["referred_schema"] in (home, None) and fk["referred_table"] in dataset.tables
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
            for c in insp.get_columns(name, schema=home)
        ])
    schema = Schema(tables, dataset=dataset)
    meta = MetaData()
    meta.reflect(engine, schema=home, only=list(tables))
    with engine.connect() as conn:
        if own:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = '5s'"))
        for t, info in tables.items():
            for c in info.columns:
                col = meta.tables[f"{home}.{t}"].c[c.name]
                if own:  # someone else's table may be huge, so look at the first rows only
                    _peek(conn, schema, t, c, col)
                    continue
                if c.references and conn.execute(select(func.count(col) > func.count(col.distinct()))).scalar():
                    schema.repeats.add((t, c.name))
                if c.kind == "text":
                    rows = conn.execute(select(col).distinct().order_by(col).limit(200))
                    schema.values[(t, c.name)] = [r[0] for r in rows if r[0]]
                elif c.name in schema.measures(t):
                    avg = conn.execute(select(func.avg(col))).scalar()
                    if avg is not None:
                        schema.averages[(t, c.name)] = float(avg)
    return schema


OWN_ROWS, OWN_VALUES = 50_000, 1000


def _peek(conn, schema: Schema, t: str, c: ColumnInfo, col):
    some = select(col.label("v")).limit(OWN_ROWS).subquery().c.v
    if c.references:
        seen, different = conn.execute(select(func.count(some), func.count(some.distinct()))).one()
        if seen > different or seen == OWN_ROWS:
            schema.repeats.add((t, c.name))
    if c.kind == "text":
        found = [r[0] for r in conn.execute(select(some).distinct().where(some.is_not(None)).order_by(some).limit(OWN_VALUES + 1))]
        rows = conn.execute(select(func.count()).select_from(select(col).limit(OWN_ROWS).subquery())).scalar()
        kept = [v for v in found[:OWN_VALUES] if v.strip() and len(v) <= 80]
        if len(kept) < len(found) or rows == OWN_ROWS:
            schema.partial.add((t, c.name))
        schema.values[(t, c.name)] = kept
    elif c.name in schema.measures(t):
        avg = conn.execute(select(func.avg(some))).scalar()
        if avg is not None:
            schema.averages[(t, c.name)] = float(avg)


_cache: dict[str, Schema] = {}
_lock = threading.Lock()


def get_schema(key: str = "sample") -> Schema:
    if key not in _cache:
        with _lock:
            if key not in _cache:
                _cache[key] = _load(DATASETS[key]) if key in DATASETS else _load_own(key)
    return _cache[key]


def forget(key: str):
    """The tables changed, so read them again next time."""
    with _lock:
        _cache.pop(key, None)


def _load_own(key: str) -> Schema:
    from . import own_data  # it builds on the goal reader, which builds on this module
    try:
        schema = _load(own_data.dataset(key))
    except SQLAlchemyError as e:
        if key != "connected":
            raise
        raise own_data.ConnectionProblem("Your database is connected, but its tables could not be read in time.") from e
    own_data.personalise(schema)
    return schema
