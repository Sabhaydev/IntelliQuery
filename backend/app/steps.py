"""The table after each clause, in the order the database works: FROM, JOIN, WHERE, GROUP BY, HAVING, SELECT, ORDER BY, LIMIT.

Every step is an ordinary SELECT that goes through the same checks as Run. A half-typed clause stops
there and says what is missing, so the steps before it can still be shown.
"""
import time

import sqlglot
from pydantic import BaseModel
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .analyzer import FAMILY
from .executor import execute
from .models import ExecuteResponse
from .names import ident
from .parser import DIALECT, NEEDS_MORE, SET_OPS, Parsed, Segment, _depths, parse
from .schema_meta import Schema

KEEP = "iq_keep"
BUDGET = 4.0  # seconds for all steps together
FEW = 100  # rows sent for each step


class Step(BaseModel):
    name: str
    family: str
    start: int
    end: int
    note: str | None = None
    problem: str | None = None
    columns: list[str] = []
    rows: list[list] = []
    keep: list[bool] | None = None  # for filters: which rows stay
    row_count: int = 0  # rows left after this step
    more: bool = False  # there are more rows than were looked at


class StepsResponse(BaseModel):
    steps: list[Step] = []
    message: str | None = None


class _Stop(Exception):
    pass


def _s(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _outer(tree: exp.Expression, kind) -> list[exp.Expression]:
    """Nodes of this kind that are not inside a subquery."""
    return [n for n in tree.find_all(kind) if n.parent_select in (None, tree)]


class _Walk:
    def __init__(self, p: Parsed, schema: Schema):
        self.p, self.schema, self.steps = p, schema, []
        self.one = {s.name: s for s in reversed(p.segments)}
        self.joins = [s for s in p.segments if s.name == "JOIN"]
        self.deadline = time.monotonic() + BUDGET

    def text(self, s: Segment) -> str:
        return self.p.sql[s.start:s.end] + "\n"  # the new line ends a -- comment

    def body(self, s: Segment) -> str:
        first = s.tokens[0]
        return self.p.sql[first.end + 1:s.end] + "\n"

    def fail(self, seg: Segment, problem: str):
        self.steps.append(Step(name=seg.name, family=self.family(seg), start=seg.start, end=seg.end, problem=problem))
        raise _Stop

    def family(self, seg: Segment) -> str:
        return "source" if seg.name == "JOIN" else FAMILY[seg.name]

    def run(self, seg: Segment, shown: str, plain: str | None = None) -> ExecuteResponse:
        if len(seg.tokens) == 1:
            self.fail(seg, NEEDS_MORE[seg.tokens[0].token_type])
        # the clause as it was typed gives better advice than the query made from it
        problems = parse(plain).errors if plain else []
        if problems:
            self.fail(seg, problems[0].message)
        if time.monotonic() > self.deadline:
            self.fail(seg, "This is taking too long to show live. Press Run to see the result.")
        r = execute(shown, self.schema)
        if not r.success:
            e = r.errors[0]
            self.fail(seg, " ".join(x for x in (e.message, e.hint) if x))
        return r

    def add(self, seg: Segment, r: ExecuteResponse, note: str, keep: list[bool] | None = None, end: int | None = None) -> int | None:
        """Returns how many rows are left, or None when there were too many to count."""
        count = sum(keep) if keep is not None else r.row_count
        rows = list(range(len(r.rows)))
        if keep is not None and len(rows) > 10:
            rows.sort(key=lambda i: not keep[i])  # in a long list the rows that stay come first
        rows = rows[:FEW]
        if r.truncated:
            note += f" Only the first {r.row_count} rows are looked at here."
        self.steps.append(Step(
            name=seg.name, family=self.family(seg), start=seg.start, end=end or seg.end, note=note, columns=r.columns,
            rows=[r.rows[i] for i in rows], keep=None if keep is None else [keep[i] for i in rows], row_count=count, more=r.truncated))
        return None if r.truncated else count

    def split(self, r: ExecuteResponse) -> list[bool]:
        """Takes the extra column off again and returns it."""
        keep = [row.pop() is True for row in r.rows]
        r.columns.pop()
        return keep

    def walk(self):
        one = self.one
        source = one.get("FROM")
        if not source:
            return
        base = self.text(source)
        r = self.run(source, f"SELECT * {base}", f"SELECT * {base}")
        have = self.add(source, r, "Start here." if r.truncated else f"Start here, with {_s(r.row_count, 'row')}.")

        for j in self.joins:
            if len(j.tokens) and j.tokens[-1].token_type in NEEDS_MORE:
                self.fail(j, NEEDS_MORE[j.tokens[-1].token_type])
            base += self.text(j)
            r = self.run(j, f"SELECT * {base}", f"SELECT * {base}")
            n = r.row_count
            change = ("Matching rows are placed side by side." if have is None or r.truncated
                      else f"Matching rows are placed side by side: still {_s(n, 'row')}." if n == have
                      else f"{_s(have, 'row')} became {n}. " + ("Rows without a match are dropped." if n < have
                                                               else "A row is repeated for every match."))
            have = self.add(j, r, change)

        if w := one.get("WHERE"):
            r = self.run(w, f"SELECT *, ({self.body(w)}) AS {KEEP} {base}", f"SELECT * {base}{self.text(w)}")
            keep = self.split(r)
            have = self.add(w, r, f"{sum(keep)} of {_s(len(keep), 'row')} stay. The crossed out ones are dropped."
                            if not all(keep) else "Every row meets this condition.", keep)
            base += self.text(w)

        chosen = one["SELECT"]
        tail = base
        if g := one.get("GROUP BY"):
            show, by = self.groups(g, chosen, base)
            r = self.run(g, f"SELECT {show} {base} GROUP BY {by}")
            have = self.add(g, r, (f"{_s(have, 'row')} became" if have is not None else "The rows fall into") + f" {_s(r.row_count, 'group')}. Each group is one row now.")
            tail += self.text(g)
            if h := one.get("HAVING"):
                r = self.run(h, f"SELECT {show}, ({self.body(h)}) AS {KEEP} {base} GROUP BY {by}",
                             f"SELECT * {tail}{self.text(h)}")
                keep = self.split(r)
                have = self.add(h, r, f"{sum(keep)} of {_s(len(keep), 'group')} stay."
                                if not all(keep) else "Every group meets this condition.", keep)
        if h := one.get("HAVING"):
            tail += self.text(h)

        last = self.run(chosen, f"{self.text(chosen)} {tail}", f"{self.text(chosen)} {tail}")
        names = ", ".join(last.columns[:4]) + (" and more" if len(last.columns) > 4 else "")
        note = "Shows every column." if len(chosen.tokens) == 2 and chosen.tokens[1].text == "*" else f"Shows only {names}."
        if have is not None and last.row_count < have:
            note = f"{_s(have, 'row')} became {last.row_count}. " + (
                "Repeated rows are shown once." if parse(self.text(chosen) + tail).tree.args.get("distinct") else f"Shows {names}.")
        self.add(chosen, last, note)
        full = f"{self.text(chosen)} {tail}"

        if o := one.get("ORDER BY"):
            full += self.text(o)
            last = self.run(o, full, full)
            self.add(o, last, "The same rows, in a new order.")

        ends = [one[k] for k in ("LIMIT", "OFFSET") if k in one]
        if ends:
            ends.sort(key=lambda s: s.start)
            for s in ends:
                if len(s.tokens) == 1:
                    self.fail(s, NEEDS_MORE[s.tokens[0].token_type])
            full += "".join(self.text(s) for s in ends)
            r = self.run(ends[0], full, full)
            tree, bounds = parse(full).tree, []
            for part in ("offset", "limit"):
                node = tree.args.get(part)
                value = node.args.get("expression") if node else None
                bounds.append(int(value.this) if isinstance(value, exp.Literal) and value.is_int else None)
            skip, size = bounds[0] or 0, bounds[1]
            keep = [skip <= i < (skip + size if size is not None else len(last.rows)) for i in range(len(last.rows))]
            note = f"Only {_s(r.row_count, 'row')} {'is' if r.row_count == 1 else 'are'} kept."
            if sum(keep) == r.row_count and not last.truncated:
                self.add(ends[0], last, note, keep, ends[-1].end)
            else:
                self.add(ends[0], r, note, None, ends[-1].end)

    def groups(self, g: Segment, chosen: Segment, base: str) -> tuple[str, str]:
        """What to show for each group, and what to group by, with SELECT names and numbers spelled out."""
        if len(g.tokens) == 1:
            self.fail(g, NEEDS_MORE[g.tokens[0].token_type])
        p = parse(f"SELECT * {base}{self.text(g)}")
        if p.errors:
            self.fail(g, p.errors[0].message)
        keys = p.tree.args["group"].expressions
        if not keys:
            self.fail(g, "This kind of grouping cannot be shown step by step.")
        picked = self.loose(self.text(chosen))
        columns = picked.expressions if picked else []
        named = {ident(e.args["alias"]): e.this for e in columns if isinstance(e, exp.Alias)}
        known = {c.name for t in self.schema.tables.values() for c in t.columns}
        show, by = [], []
        for k in keys:
            label = None
            if isinstance(k, exp.Literal) and k.is_int and 0 < int(k.this) <= len(columns):
                k = columns[int(k.this) - 1]
                if isinstance(k, exp.Alias):
                    label, k = k.args["alias"], k.this
            elif isinstance(k, exp.Column) and not k.table and ident(k.this) in named and ident(k.this) not in known:
                label, k = k.this, named[ident(k.this)]
            by.append(k.sql(dialect=DIALECT))
            show.append(exp.alias_(k.copy(), label.copy()).sql(dialect=DIALECT) if label else by[-1])
        show.append("COUNT(*) AS rows_in_group")
        seen = {"COUNT(*)"}
        having = self.one.get("HAVING")
        for tree in (picked, self.loose("SELECT 1 " + self.text(having)) if having else None):
            for a in _outer(tree, exp.AggFunc) if tree else []:
                sql = a.sql(dialect=DIALECT)
                if sql not in seen and not a.find_ancestor(exp.Window):
                    seen.add(sql)
                    show.append(exp.alias_(a.copy(), a.parent.alias if isinstance(a.parent, exp.Alias) else sql.lower(), quoted=True).sql(dialect=DIALECT))
        return ", ".join(show), ", ".join(by)

    @staticmethod
    def loose(sql: str) -> exp.Select | None:
        try:
            tree = sqlglot.parse_one(sql, dialect=DIALECT)
        except (SqlglotError, RecursionError):
            return None
        return tree if isinstance(tree, exp.Select) else None


def steps(sql: str, schema: Schema) -> StepsResponse:
    p = parse(sql)
    quote = next((e for e in p.errors if e.code == "unclosed_quote" and e.start is not None), None)
    if quote:  # still typing a value: show everything before it
        p = parse(sql[:quote.start])
    if not p.segments:
        return StepsResponse(message="Start with SELECT, and the table appears here as you type.")
    if any(e.code == "multiple_statements" for e in p.errors):
        return StepsResponse(message="Keep one statement in the editor to follow it here.")
    names = [s.name for s in p.segments]
    depths = _depths(p.tokens)
    together = any(t.token_type in SET_OPS and d == 0 for t, d in zip(p.tokens, depths))
    if together or names[0] != "SELECT" or p.tokens[0].start != p.segments[0].start or names.count("SELECT") > 1:
        return StepsResponse(message="Queries that use WITH or join several SELECTs are not shown step by step. Press Run to see the rows.")
    if "FROM" not in names:
        return StepsResponse(message="Add FROM and a table name to see its rows here.")
    w = _Walk(p, schema)
    try:
        w.walk()
    except _Stop:
        pass
    if quote and w.steps and w.steps[-1].problem:
        w.steps[-1].problem = "Close the quote to finish this value, like 'IT'."
    return StepsResponse(steps=w.steps)
