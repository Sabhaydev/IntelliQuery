"""The user's own tables: CSV uploads kept in the local database, and an optional PostgreSQL connection.

Uploads are written by a separate role that can only touch that one schema. Everything is still read
through the same checks, read-only transaction and limits as the sample tables.
"""
import re

import psycopg
from psycopg import sql
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from .analyzer import check
from .builder import BuildError, build
from .config import get_settings
from .csv_table import BadFile, CsvTable, _usable
from .datasets import Dataset
from .db import get_engine
from .english import human, plural, singular
from .intent import read_goal
from .models import OwnTable
from .parser import parse

MAX_TABLES = 25  # uploaded
MAX_CONNECTED = 40


class NoOwnData(LookupError):
    pass


class ConnectionProblem(RuntimeError):
    """The user's own database could not be used. The message never contains the address or password."""


# ---------------------------------------------------------------- uploads
def _home() -> str:
    return get_settings().uploads_schema


def _in_home(name: str) -> sql.Identifier:
    return sql.Identifier(_home(), name)


def _loader() -> psycopg.Connection:
    s = get_settings()
    url = make_url(s.database_url)
    try:
        return psycopg.connect(host=url.host, port=url.port or 5432, dbname=url.database, user="intelliquery_loader",
                               password=s.loader_password, connect_timeout=3)
    except psycopg.OperationalError as e:
        raise ConnectionProblem("The place for your tables is not ready. Stop the app with Ctrl + C, "
                                "then run npm start again to finish the update.") from e


def _keys(cur) -> dict[str, str]:
    """The primary key column of each uploaded table that has one."""
    cur.execute("""SELECT c.relname, a.attname FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
                   JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.conkey[1]
                   WHERE k.contype = 'p' AND k.connamespace = %s::regnamespace""", (_home(),))
    return dict(cur.fetchall())


def _choose_key(t: CsvTable) -> str | None:
    """An id column whose values are all present and all different."""
    names = [f"{singular(t.name)}_id", "id", f"{t.name}_id", t.columns[0].name]
    for name in dict.fromkeys(names):
        c = next((c for c in t.columns if c.name == name), None)
        if c and re.search(r"(?:^|_)id$|_?(?:no|code|number)$", name) and None not in c.values \
                and len(set(c.values)) == len(c.values):
            return name
    return None


def _link(cur) -> None:
    """Works out again which columns point to which table: marks.student_id points to students.student_id."""
    cur.execute("""SELECT c.relname, k.conname FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
                   WHERE k.contype = 'f' AND k.connamespace = %s::regnamespace""", (_home(),))
    for table, name in cur.fetchall():
        cur.execute(sql.SQL("ALTER TABLE {} DROP CONSTRAINT {}").format(_in_home(table), sql.Identifier(name)))
    keys = _keys(cur)
    cur.execute("""SELECT table_name, column_name, data_type FROM information_schema.columns
                   WHERE table_schema = %s ORDER BY table_name, ordinal_position""", (_home(),))
    columns = cur.fetchall()
    types = {(t, c): kind for t, c, kind in columns}
    for table, column, kind in columns:
        if column == "id" or keys.get(table) == column:
            continue
        for other, key in keys.items():
            named = {f"{singular(other)}_id", f"{other}_id"} if key == "id" else {key}
            if other != table and column in named and types[(other, key)] == kind:
                # NOT VALID: a few rows without a partner should not hide the link
                cur.execute(sql.SQL("ALTER TABLE {} ADD FOREIGN KEY ({}) REFERENCES {} ({}) NOT VALID").format(
                    _in_home(table), sql.Identifier(column), _in_home(other), sql.Identifier(key)))
                break


def table_names() -> list[str]:
    try:
        return sorted(inspect(get_engine()).get_table_names(schema=_home()))
    except SQLAlchemyError:
        return []


def save(t: CsvTable, replace: bool) -> bool:
    """Stores the table. Returns False if the name is taken and replacing was not agreed to."""
    ident = _in_home(t.name)
    with _loader() as conn, conn.cursor() as cur:  # one transaction: a failure leaves everything as it was
        cur.execute("SELECT pg_advisory_xact_lock(5433)")
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = %s", (_home(),))
        existing = {r[0] for r in cur.fetchall()}
        if t.name in existing and not replace:
            return False
        if t.name not in existing and len(existing) >= MAX_TABLES:
            raise BadFile(f"You already have {MAX_TABLES} tables, which is the limit. Remove one first.")
        cur.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(ident))
        cur.execute(sql.SQL("CREATE TABLE {} ({})").format(ident, sql.SQL(", ").join(
            sql.SQL("{} {}").format(sql.Identifier(c.name), sql.SQL(c.type)) for c in t.columns)))
        with cur.copy(sql.SQL("COPY {} FROM STDIN").format(ident)) as copy:
            for row in zip(*(c.values for c in t.columns)):
                copy.write_row(row)
        if key := _choose_key(t):
            cur.execute(sql.SQL("ALTER TABLE {} ADD PRIMARY KEY ({})").format(ident, sql.Identifier(key)))
        _link(cur)
        cur.execute(sql.SQL("GRANT SELECT ON {} TO intelliquery_reader").format(ident))
    return True


def remove(name: str) -> bool:
    with _loader() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(5433)")
        cur.execute("SELECT 1 FROM pg_tables WHERE schemaname = %s AND tablename = %s", (_home(), name))
        if not cur.fetchone():
            return False
        cur.execute(sql.SQL("DROP TABLE {} CASCADE").format(_in_home(name)))
        _link(cur)
    return True


def describe(schema) -> list[OwnTable]:
    out = []
    with get_engine().connect() as conn:
        for t, info in schema.tables.items():
            rows = conn.execute(text(f'SELECT count(*) FROM "{_home()}"."{t}"')).scalar()
            out.append(OwnTable(name=t, row_count=rows, columns=info.columns))
    return out


# ---------------------------------------------------------------- the user's own PostgreSQL
def connected_url():
    raw = get_settings().my_database_url.strip()
    if not raw:
        return None
    try:
        url = make_url(raw)
    except (SQLAlchemyError, ValueError) as e:
        raise ConnectionProblem("MY_DATABASE_URL could not be read. It should look like "
                                "postgresql://name:password@localhost:5432/database. Symbols such as @ or # in the "
                                "password must be written as %40 or %23.") from e
    if url.get_backend_name() not in ("postgresql", "postgres"):
        raise ConnectionProblem("Only PostgreSQL databases can be connected. For MySQL, SQLite or Excel, "
                                "save each table as a CSV file and upload it.")
    return url.set(drivername="postgresql+psycopg")


def connected_tables() -> tuple[list[str], list[str]]:
    """Tables that can be used, and those left out."""
    home = get_settings().my_database_schema
    try:
        with get_engine("connected").connect() as conn:
            found = [r[0] for r in conn.execute(text(
                "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = :s "
                "AND c.relkind IN ('r', 'p') AND NOT c.relispartition "
                "AND has_schema_privilege(n.oid, 'USAGE') AND has_table_privilege(c.oid, 'SELECT') ORDER BY 1"), {"s": home})]
    except SQLAlchemyError as e:
        raise ConnectionProblem("Your database did not accept the connection. Check that it is running, and check the "
                                "name, password, port and database in MY_DATABASE_URL.") from e
    good = [t for t in found if re.fullmatch(r"[a-z_][a-z0-9_]*", t) and _usable(t)]
    if not good:
        raise ConnectionProblem(f"The connection works, but there are no tables this account can read in the schema “{home}”. "
                                "Set MY_DATABASE_SCHEMA if they are in another one.")
    return good[:MAX_CONNECTED], [t for t in found if t not in good[:MAX_CONNECTED]]


# ---------------------------------------------------------------- shared
def dataset(key: str) -> Dataset:
    if key == "mine":
        tables, home = table_names(), _home()
        title, note = "My tables", "The tables you uploaded. A link shows which columns connect them."
        if not tables:
            raise NoOwnData("You have not added any tables yet.")
    else:
        url = connected_url()
        if url is None:
            raise NoOwnData("No database of your own is connected.")
        tables, home = connected_tables()[0], get_settings().my_database_schema
        title, note = f"{url.database} (your database)", "Your own database. IntelliQuery only reads from it."
    return Dataset(key=key, title=title, note=note, starter="", placeholder="", examples=[], pg_schema=home, tables=tables,
                   try_filter="", try_values="", try_best="", centre=None, main_figure={}, source="app" if key == "mine" else "connected")


def personalise(schema) -> None:
    """Fills in the starter query, examples and hints from the real tables, keeping only questions that work."""
    d = schema.dataset
    # tables that point to others hold the facts, so they come last: the last one is the default
    order = sorted(schema.tables, key=lambda t: sum(bool(c.references) for c in schema.tables[t].columns))
    d.main_figure = {t: schema.measures(t)[0] for t in order if schema.measures(t)}
    d.tables = [*reversed(order)]
    schema.tables = {t: schema.tables[t] for t in d.tables}

    def value(t):  # a short text column people would filter on, with one of its values
        best = [(len(vs), c, vs[0]) for (table, c), vs in schema.values.items()
                if table == t and vs and c != schema.label_column(t) and c not in _id_columns(schema, t)
                and re.fullmatch(r"[A-Za-z][A-Za-z ]{1,24}", vs[0])]
        return min(best)[1:] if best else None

    filters, values, bests, groups = [], [], [], []
    for t in d.tables:
        many, found = plural(singular(human(t))), value(t)
        if t in d.main_figure:
            m = d.main_figure[t]
            avg = schema.averages.get((t, m))
            if avg is not None:
                filters.append(f"{many} with {human(m)} more than {_round(avg)}")
            bests.append(f"{singular(human(t))} with the highest {human(m)}")
            if found:
                groups.append(f"Average {human(m)} for each {human(found[0])}")
            for other, _, _ in schema.links(t):
                if schema.label_column(other) != schema.primary_key(other) and schema.path(t, other) \
                        and not schema.fans_out(t, other):
                    groups.append(f"Average {human(m)} for each {human(schema.label_column(other))}")
        if found:
            values.append(f"{many} with {human(found[0])} {found[1]}")
        groups.append(f"How many {many}")
        values.append(f"show all {many}")

    def works(goal: str) -> bool:
        got = read_goal(goal, schema)
        if got.question or got.empty or got.unresolved:
            return False
        try:
            p = parse(build(got.spec, schema).sql())
        except BuildError:
            return False
        return not p.errors and not any(i.severity == "error" for i in check(p, schema))

    main = d.tables[0]
    plain = f"SELECT * FROM {main}"
    d.try_filter = d.try_values = d.try_best = plain  # so that a question asked meanwhile has something to show
    kept = [[g for g in dict.fromkeys(goals) if works(g)] for goals in (filters, values, groups, bests)]
    d.try_filter = next(iter(kept[0]), next(iter(kept[1]), plain))
    d.try_values = next(iter(kept[1]), d.try_filter)
    d.try_best = next(iter(kept[3]), d.try_filter)
    d.examples = [g[0][0].upper() + g[0][1:] for g in kept if g]
    d.placeholder = f"For example: {d.try_filter}"
    d.starter = f"SELECT *\nFROM {main};"

    label = schema.label_column(main)
    figure = d.main_figure.get(main)
    link = next(((mine, other, theirs) for other, mine, theirs in schema.links(main)), None)
    a, b = main[0], f"{link[1][0]}2" if link and link[1][0] == main[0] else link[1][0] if link else ""
    d.hint_words = [("e.department_id = d.department_id", f"{a}.{link[0]} = {b}.{link[2]}"),
                    ("departments d", f"{link[1]} {b}")] if link else []
    d.hint_words += [("employee_name", label), ("employees", main), ("salary", figure or label)]


def _id_columns(schema, table: str) -> set[str]:
    return {c.name for c in schema.tables[table].columns if c.primary_key or c.references or c.name.endswith("_id")}


def _round(n: float):
    size = 10 ** max(len(str(int(abs(n)))) - 2, 0)
    return int(n // size * size)
