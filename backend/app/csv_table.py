"""Turns the text of a CSV file into a table: safe names, a type for each column, and clean rows."""
import csv
import datetime
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal

from sqlglot import exp

from .names import ident
from .parser import parse

MAX_ROWS, MAX_COLUMNS = 50_000, 60
# Words PostgreSQL does not accept as a plain column or table name
RESERVED = set("""
all analyse analyze and any array as asc asymmetric authorization binary both case cast check collate collation column
concurrently constraint create cross current_catalog current_date current_role current_schema current_time
current_timestamp current_user default deferrable desc distinct do else end except false fetch for foreign freeze from
full grant group having ilike in initially inner intersect into is isnull join lateral leading left like limit localtime
localtimestamp natural not notnull null offset on only or order outer overlaps placing primary references returning right
select session_user similar some symmetric system_user table tablesample then to trailing true union unique user using
variadic verbose when where window with
""".split())
INTEGER = re.compile(r"[+-]?(?:0|[1-9]\d{0,17})")
DECIMAL = re.compile(r"[+-]?(?:0|[1-9]\d{0,17})\.\d{1,12}")
GROUPED = re.compile(r"[+-]?[1-9]\d{0,2}(?:,\d{2,3})*,\d{3}(?:\.\d{1,12})?")  # 40,000 and 1,20,000
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
OTHER_DATE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")


class BadFile(ValueError):
    """The message is written for the person who chose the file."""


@dataclass
class Column:
    name: str
    type: str = "text"  # text, bigint, numeric or date
    values: list = field(default_factory=list)


@dataclass
class CsvTable:
    name: str
    columns: list[Column]
    row_count: int
    notes: list[str]


def _usable(name: str) -> bool:
    """Can the name be typed as it is, both in PostgreSQL and in this app's own SQL reader?"""
    if name in RESERVED or name.startswith("pg_"):
        return False
    p = parse(f"SELECT t.{name}, {name} FROM {name} t WHERE {name} = 1 GROUP BY {name} ORDER BY {name}")
    if p.errors or p.tree is None:
        return False
    table = p.tree.find(exp.Table)
    return table is not None and ident(table.this) == name \
        and [c.name for c in p.tree.find_all(exp.Column)] == [name] * 5


def safe_name(raw: str, fallback: str, spare: str) -> str:
    name = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")[:50].strip("_") or fallback
    if name[0].isdigit():
        name = f"{fallback.split('_')[0]}_{name}"
    for option in (name, *([f"{name}s"] if spare == "table" else []), f"{name}_{spare}"):
        if _usable(option):
            return option
    raise BadFile(f"“{raw.strip()[:60]}” cannot be used as a name. Please rename it.")


def _decode(data: bytes) -> str:
    if data.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
        raise BadFile("This is an Excel workbook, not a CSV file. In Excel choose File, Save As, then “CSV UTF-8”.")
    try:
        text = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # older Excel on Windows
    if "\0" in text:
        raise BadFile("This does not look like a text file. Please save the table as CSV first.")
    return text


def _delimiter(text: str) -> str:
    first = next((line for line in text.splitlines() if line.strip()), "")
    return max(",;\t|", key=lambda d: len(next(csv.reader([first], delimiter=d), [])))


def _number(v: str) -> Decimal:
    return Decimal(v.replace(",", ""))


def _dates(values: list[str]) -> tuple[list | None, str | None]:
    """Reads the column as dates, or explains why the order of day and month is unclear."""
    if all(ISO_DATE.fullmatch(v) for v in values):
        try:
            return [datetime.date.fromisoformat(v) for v in values], None
        except ValueError:
            return None, None
    parts = [OTHER_DATE.fullmatch(v) for v in values]
    if not all(parts):
        return None, None
    found = []
    for day, month in ((1, 2), (2, 1)):
        try:
            found.append([datetime.date(int(m[3]), int(m[month]), int(m[day])) for m in parts])
        except ValueError:
            continue
    if len(found) == 2 and found[0] != found[1]:
        return None, "could be day/month or month/day, so it was kept as text. Use dates like 2026-12-25 to fix this."
    return (found[0], None) if found else (None, None)


def _set_type(col: Column) -> str | None:
    """Picks the narrowest type that fits every value. Returns a note if the reader should know something."""
    filled = [v for v in col.values if v is not None]
    if not filled:
        return f"{col.name} has no values."
    if all(INTEGER.fullmatch(v) for v in filled):
        col.type, convert = "bigint", int
    elif all(INTEGER.fullmatch(v) or DECIMAL.fullmatch(v) or GROUPED.fullmatch(v) for v in filled):
        numbers = [_number(v) for v in filled]
        col.type, convert = ("bigint", lambda v: int(_number(v))) \
            if all("." not in v for v in filled) and all(abs(n) < 10**18 for n in numbers) else ("numeric", _number)
    else:
        dates, note = _dates(filled)
        if dates is None:
            return f"{col.name} {note}" if note else None
        col.type, ready = "date", iter(dates)
        convert = lambda v: next(ready)  # noqa: E731
    col.values = [None if v is None else convert(v) for v in col.values]
    return None


def read_csv(data: bytes, name: str) -> CsvTable:
    text = _decode(data)
    csv.field_size_limit(100_000)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text), strict=True)
    header, rows = None, []
    try:
        for cells in reader:
            cells = [c.strip() for c in cells]
            if not any(cells):
                continue
            if header is None:
                header = cells
                while not header[-1]:  # empty columns at the right edge of a spreadsheet
                    header.pop()
                if len(header) > MAX_COLUMNS:
                    raise BadFile(f"The table has {len(header)} columns. The limit is {MAX_COLUMNS}.")
                continue
            if any(cells[len(header):]):
                raise BadFile(f"Line {reader.line_num} has {len(cells)} values, but there are only {len(header)} column names. "
                              "A value that contains a comma needs double quotes around it.")
            if len(rows) == MAX_ROWS:
                raise BadFile(f"The file has more than {MAX_ROWS:,} rows, which is the limit.")
            rows.append([c or None for c in cells[:len(header)]] + [None] * (len(header) - len(cells)))
    except csv.Error as e:
        raise BadFile(f"Line {reader.line_num} could not be read. Check for a missing double quote.") from e
    if header is None:
        raise BadFile("The file is empty.")
    if not rows:
        raise BadFile("The file has column names but no rows.")
    if all(re.fullmatch(r"[\d.,/+-]*", h) for h in header):
        raise BadFile("The first line must hold the column names, such as student_id, student_name.")

    columns, notes, taken = [], [], set()
    for i, raw in enumerate(header):
        base = col = safe_name(raw, f"column_{i + 1}", "value")
        n = 1
        while col in taken:
            n += 1
            col = f"{base}_{n}"
        taken.add(col)
        if col != re.sub(r"\s+", "_", raw.lower()):
            notes.append(f"Column “{raw}” is called {col} here." if raw else f"Column {i + 1} had no name, so it is called {col}.")
        columns.append(Column(col, values=[r[i] for r in rows]))
    for c in columns:
        if note := _set_type(c):
            notes.append(note)
    return CsvTable(safe_name(name, "table_1", "table"), columns, len(rows), notes)
