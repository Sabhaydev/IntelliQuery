"""Contextual suggestions: what could help this query, for this goal, with this schema.

Every suggestion is produced by actually applying it to the user's query, so the example
and the revised query always use real names and always parse.
"""
import hashlib
from collections.abc import Callable

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from . import english as en
from .analyzer import advanced_features, check, col_name, col_table, only_simple_subqueries, select_aliases, sources
from .builder import BuildError, Query, build, format_sql, main_table
from .intent import Intent, read_goal
from .models import (
    AggregateSpec, ColumnRef, FilterSpec, GoalReading, Issue, OrderSpec, QuerySpec, SubqueryFilter, Suggestion,
)
from .names import ident
from .parser import DIALECT, Parsed, parse
from .schema_meta import Schema, closest

WHEN = {
    "WHERE": "Use WHERE when you want some of the rows, not all of them.",
    "JOIN": "Use JOIN when the facts you need are stored in two related tables.",
    "GROUP BY": "Use GROUP BY with an aggregate when you want one result line for each something.",
    "HAVING": "Use HAVING when the condition is about a group's total, average or count.",
    "ORDER BY": "Use ORDER BY whenever the order of the result matters.",
    "LIMIT": "Use LIMIT with ORDER BY for top-N questions.",
    "DISTINCT": "Use DISTINCT when you want each different value once.",
    "SELECT": "Add a column to SELECT when you want to see it in the result.",
    "SUBQUERY": "Use a subquery when a condition depends on a figure the database has to look up or work out first.",
    "AGGREGATE": "Use an aggregate when you want one figure that summarises many rows.",
}


def signature(q: Query) -> dict[str, list[str]]:
    """What the query does, ignoring aliases and layout, so two versions can be compared."""
    tree = q.tree.copy()
    src, names = sources(tree), select_aliases(tree)
    for col in list(tree.find_all(exp.Column)):
        table = col_table(col)
        real = src.get(table) if table else next(
            (t for t in src.values() if q.schema.column(t, col_name(col))), None)
        if real and not (not table and col_name(col) in names):
            col.set("table", exp.to_identifier(real))

    def text(node):
        node = node.unalias()
        if isinstance(node, exp.Column) and not col_table(node) and col_name(node) in names:
            node = select_aliases(tree)[col_name(node)]
        if isinstance(node, exp.Count) and isinstance(node.this, exp.Star):
            return "COUNT(*)"
        return node.sql(dialect=DIALECT).lower() if not isinstance(node, exp.Predicate) else node.sql(dialect=DIALECT)

    def conds(key):
        node = tree.args.get(key)
        return [text(c.unnest()) for c in en.flatten(node.this, exp.And)] if node else []

    group, order = tree.args.get("group"), tree.args.get("order")
    return {
        "select": [text(e) for e in tree.expressions],
        "joins": [f"{j.args.get('side') or ''} {j.this.name}" for j in tree.args.get("joins") or []],
        "where": conds("where"),
        "group": [text(g) for g in group.expressions] if group else [],
        "having": conds("having"),
        "order": ["; ".join(f"{text(o.this)} {'desc' if o.args.get('desc') else 'asc'}" for o in order.expressions)] if order else [],
        "limit": [str(tree.args.get("limit") or ""), str(tree.args.get("offset") or "")],
        "distinct": [str(bool(tree.args.get("distinct")))],
    }


def adds_nothing(before: dict, after: dict) -> bool:
    return all(set(after[k]) <= set(before[k]) for k in after if k != "joins")


def snippet(before: str, after: str, with_select: bool = False) -> str:
    """The lines a person would type to get from one query to the other."""
    first = lambda sql: sql.rstrip(";").splitlines()[0].strip()  # noqa: E731
    if with_select and first(before) != first(after) and len(after.splitlines()) - len(before.splitlines()) > 0:
        return after.rstrip(";")  # SELECT changed as well, so only the whole query reads correctly
    old = {line.strip().rstrip(";") for line in before.splitlines()}
    keep = []
    for line in after.rstrip(";").splitlines():
        text = line.strip()
        if text in old:
            continue
        if text.startswith(("SELECT", "FROM")) and not with_select:
            continue
        if text.startswith("FROM"):
            continue
        keep.append(line)
    return "\n".join(keep) or after.rstrip(";")


def make(construct, category, source, why, when, example, revised, effect) -> Suggestion:
    key = hashlib.sha1(f"{construct}|{revised}".encode()).hexdigest()[:12]
    return Suggestion(id=key, construct=construct, category=category, source=source,
                      why_for_this_query=why, when_to_use=when, example=example,
                      revised_query=revised, expected_effect=effect)


def clause_names(tree: exp.Select) -> list[str]:
    out = []
    if tree.args.get("distinct"):
        out.append("DISTINCT")
    for key, name in (("joins", "JOIN"), ("where", "WHERE"), ("group", "GROUP BY"), ("having", "HAVING"),
                      ("order", "ORDER BY"), ("limit", "LIMIT")):
        if tree.args.get(key):
            out.append(name)
    return out


def _label(schema: Schema, ref) -> str:
    return en.human(ref.column) if ref.column != "*" else f"every column of {ref.table}"


def _agg_text(a: AggregateSpec) -> str:
    if a.function == "COUNT":
        what = f"different {en.plural(en.human(a.column))}" if a.distinct and a.column else en.human(a.table)
        return f"number of {what}"
    word = {"AVG": "average", "SUM": "total", "MIN": "lowest", "MAX": "highest"}[a.function]
    return f"{word} {en.human(a.column)}"


# ---------------------------------------------------------------- goal-driven
def _goal_steps(intent: Intent, schema: Schema, base: exp.Select | None):
    """(construct, change, why, when, effect, shows_select) for each part of the goal."""
    spec, steps = intent.spec, []
    grouped = bool(spec.aggregates or spec.group_by)
    noun = en.human(main_table(spec) or "rows")

    def summarise(q: Query):
        for j in spec.joins:
            q.ensure_table(j.table, j.type)
        q.summarise(spec.aggregates, spec.group_by)

    for j in spec.joins:
        def left(q: Query, j=j):
            q.ensure_table(j.table, j.type)
        if not grouped and not spec.columns:
            steps.append((f"{j.type} JOIN", left, f"Your goal needs rows that may have no match in {j.table}.",
                          WHEN["JOIN"], "Rows without a match stay in the result.", False))

    if grouped:
        aggs = en.join_words([_agg_text(a) for a in spec.aggregates]) or "each group"
        functions = " + ".join(dict.fromkeys(a.function for a in spec.aggregates))
        if spec.group_by:
            keys = en.join_words([_label(schema, g) for g in spec.group_by])
            steps.append((
                f"GROUP BY + {functions}", summarise,
                f"You want the {aggs} for each {keys}. GROUP BY makes one group per {keys}, and "
                f"{functions.replace(' + ', ' and ')} works out the figure inside each group.",
                WHEN["GROUP BY"], f"One row per {keys}, showing the {aggs}.", True))
        else:
            steps.append((
                functions, summarise, f"You asked for the {aggs}. {functions.replace(' + ', ' and ')} turns many rows into that one figure.",
                WHEN["AGGREGATE"], f"A single row showing the {aggs}.", True))
    else:
        wanted = [c for c in spec.columns if c not in intent.implied_columns]
        for c in wanted:
            def column(q: Query, c=c):
                for j in spec.joins:
                    q.ensure_table(j.table, j.type)
                star = any(isinstance(e, exp.Star) or isinstance(e, exp.Column) and isinstance(e.this, exp.Star)
                           for e in q.tree.expressions)
                if star and c.table in q.sources.values():
                    return
                q.add_columns([c])
            home = next(iter(sources(base).values()), None) if base is not None else None
            if home and home != c.table:
                why = (f"You asked for the {_label(schema, c)}, which is stored in {c.table}. "
                       f"JOIN connects it to {home} so both can appear together.")
                steps.append(("JOIN", column, why, WHEN["JOIN"],
                              f"Each row also shows the {_label(schema, c)}.", True))
            else:
                steps.append(("SELECT", column, f"You asked for the {_label(schema, c)}, and it is not in the result yet.",
                              WHEN["SELECT"], f"Each row also shows the {_label(schema, c)}. The number of rows does not change.", True))

    for f in spec.filters:
        def filt(q: Query, f=f):
            for j in spec.joins:
                q.ensure_table(j.table, j.type)
            q.add_filters([f])
        probe = Query(schema)
        probe.start_from(f.table)
        cond = probe.condition(f)
        phrase = en.people_phrase(cond)
        operator = {"IN": " + IN", "NOT IN": " + NOT IN", "BETWEEN": " + BETWEEN", "LIKE": " + LIKE",
                    "IS NULL": " + IS NULL"}.get(f.operator, "")
        home = next(iter(sources(base).values()), None) if base is not None else None
        joined = base is not None and f.table not in sources(base).values()
        if spec.joins and f.operator == "IS NULL":
            other = en.singular(en.human(f.table))
            steps.append(("LEFT JOIN + WHERE + IS NULL", filt,
                          f"LEFT JOIN keeps every row of {spec.from_table}, matched or not. Where no {other} matched, "
                          f"{f.column} is empty, so IS NULL finds {en.human(spec.from_table)} with no {other}.",
                          WHEN["JOIN"], f"Only {en.human(spec.from_table)} with no {other} are returned.", False))
            continue
        if isinstance(f, SubqueryFilter):
            again = " It does this again for each row's own group." if f.same else ""
            steps.append(("WHERE + SUBQUERY", filt,
                          f"You only want {noun} {phrase}. That figure is not in the row itself, so the query in "
                          f"brackets finds it first, and WHERE compares each row with it.{again}",
                          WHEN["SUBQUERY"], f"Only {noun} {phrase} are returned.", False))
            continue
        if joined:
            why = (f"{en.plural(_label(schema, f)).capitalize()} are stored in the {f.table} table, not in {home}. "
                   f"JOIN brings them in, and WHERE keeps only {noun} {phrase}.")
        else:
            why = f"You only want {noun} {phrase}. WHERE checks every row and keeps the ones that match."
        steps.append((("JOIN + WHERE" if joined else "WHERE") + operator, filt, why, WHEN["WHERE"],
                      f"Only {noun} {phrase} are returned.", False))

    for h in spec.having:
        def having(q: Query, h=h):
            have = signature(q)
            probe = Query(schema, q.tree)
            summarise(probe)
            if not adds_nothing(have, signature(probe)):
                summarise(q)
            q.add_having([h])
        text = f"{_agg_text(h.aggregate)} {en.COMPARE[_op(h.operator)]} {en.number(h.value)}"
        ready = base is not None and base.args.get("group")
        steps.append((
            "HAVING" if ready else "GROUP BY + HAVING", having,
            f"Your condition is about each group: the {text}. WHERE runs before groups exist, so this needs HAVING.",
            WHEN["HAVING"], f"Only groups where the {text} remain.", not ready))

    if spec.order_by:
        def order(q: Query):
            if any(o.aggregate for o in spec.order_by):
                probe = Query(schema, q.tree)
                summarise(probe)
                if not adds_nothing(signature(q), signature(probe)):
                    summarise(q)
            q.set_order(spec.order_by)
        texts = [f"{_agg_text(o.aggregate) if o.aggregate else _label(schema, o.column)}, "
                 f"{_direction(o)}" for o in spec.order_by]
        how = en.join_words(texts, "and then")
        steps.append(("ORDER BY", order, f"You want the result sorted by {how}. Without ORDER BY the order is not guaranteed.",
                      WHEN["ORDER BY"], f"The same rows, sorted by {how}.", grouped))
    if spec.limit is not None:
        def limit(q: Query):
            if spec.order_by:
                order(q)
            q.set_limit(spec.limit, spec.offset)
        n = spec.limit
        rows = f"{n} row{'s' if n != 1 else ''}"
        skip = f" after skipping the first {spec.offset}" if spec.offset else ""
        steps.append(("ORDER BY + LIMIT" if spec.order_by else "LIMIT", limit,
                      f"You asked for {rows}{skip}. LIMIT stops there" + (", and ORDER BY decides which rows come first." if spec.order_by else "."),
                      WHEN["LIMIT"], f"At most {rows}{skip}.", False))
    if spec.distinct:
        steps.append(("DISTINCT", lambda q: q.set_distinct(), "You asked for each value once. DISTINCT removes the repeats.",
                      WHEN["DISTINCT"], "Repeated rows appear once.", True))
    return steps


def _op(symbol: str):
    return {"=": exp.EQ, "!=": exp.NEQ, ">": exp.GT, ">=": exp.GTE, "<": exp.LT, "<=": exp.LTE}[symbol]


def _direction(o: OrderSpec) -> str:
    if o.column and o.column.column.endswith("name"):
        return "from Z to A" if o.direction == "DESC" else "from A to Z"
    return "highest first" if o.direction == "DESC" else "lowest first"


def from_goal(intent: Intent, schema: Schema, base: exp.Select | None) -> tuple[list[Suggestion], bool]:
    """Suggestions for the goal, and whether the query already meets it."""
    full = build(intent.spec, schema)
    # Row-level columns and filters cannot simply be added to a query that returns groups.
    mismatch = base is not None and not (intent.spec.aggregates or intent.spec.group_by) and bool(
        base.args.get("group") or any(e.find(*en.AGGREGATES) for e in base.expressions))
    # Where no single table is at the centre, a query about other tables would add rows or columns nobody asked for.
    if base is not None and not schema.dataset.centre:
        here, needed = set(sources(base).values()), set(sources(full.tree).values())
        shown = {c.table for c in intent.spec.columns}
        elsewhere = not here <= needed or bool(shown) and not here & shown
    else:
        elsewhere = False
    if base is None or mismatch or elsewhere:
        names = clause_names(full.tree)
        from .explain import summary
        return [make(
            " + ".join(["SELECT", *names]), "relevant", "goal",
            "Your query returns one row per group, but your goal is about individual rows, so this starts afresh."
            if mismatch else "Your query is about other tables than your goal, so this starts afresh."
            if elsewhere else "This is a starting query for your goal, using the real tables and columns.",
            "Use a complete draft when you would like to see how the pieces fit together.",
            full.sql().rstrip(";"), full.sql(), summary(full.tree))], False
    start = Query(schema, base)
    before_sql, before = start.sql(), signature(start)
    out, everything = [], Query(schema, base)
    covered: set[str] = set()
    for construct, change, why, when, effect, shows_select in _goal_steps(intent, schema, base):
        try:
            q = Query(schema, base)
            change(q)
            change(everything)
        except BuildError:
            continue
        if adds_nothing(before, signature(q)) or q.sql() in covered:
            continue
        covered.add(q.sql())
        out.append(make(construct, "relevant", "goal", why, when,
                        snippet(before_sql, q.sql(), shows_select), q.sql(), effect))
    if len(out) > 1 and everything.sql() not in covered:
        names = clause_names(everything.tree)
        from .explain import summary
        out.insert(0, make(
            " + ".join(names) or "SELECT", "relevant", "goal",
            f"Your goal has {len(out)} parts. This applies all of them to your query in one step.",
            "Use this to see the finished query, or add the parts below one at a time.",
            snippet(before_sql, everything.sql(), True), everything.sql(), summary(everything.tree)))
    return out, not out


# ---------------------------------------------------------------- query-driven, optional
def from_shape(base: exp.Select, schema: Schema) -> list[Suggestion]:
    """Reasonable next steps when no goal is given. Kept short on purpose."""
    src = sources(base)
    if not src or not base.expressions:
        return []
    start = Query(schema, base)
    before = start.sql()
    out: list[Suggestion] = []

    def add(construct, change: Callable[[Query], None], why, when, effect, select=False):
        q = Query(schema, base)
        try:
            change(q)
        except BuildError:
            return
        out.append(make(construct, "optional", "query", why, when, snippet(before, q.sql(), select), q.sql(), effect))

    tables = list(dict.fromkeys(src.values()))
    columns: list[ColumnRef] = []
    star = False
    for e in base.expressions:
        c = e.unalias()
        if isinstance(c, exp.Star) or isinstance(c, exp.Column) and isinstance(c.this, exp.Star):
            star = True
        elif isinstance(c, exp.Column):
            t = src.get(col_table(c)) or next((t for t in tables if schema.column(t, col_name(c))), None)
            if t:
                columns.append(ColumnRef(table=t, column=col_name(c)))
    group, aggregated = base.args.get("group"), any(e.find(*en.AGGREGATES) for e in base.expressions)
    seen = [(c.table, c.column) for c in columns]

    # an id is on show, and its readable name is one join away
    for t in tables:
        for info in schema.tables[t].columns:
            r = info.references
            if r and r.table not in tables and ((t, info.name) in seen or star) and not aggregated and not group:
                label = schema.label_column(r.table)
                add("JOIN", lambda q, r=r, label=label: q.add_columns([ColumnRef(table=r.table, column=label)]),
                    f"Your result shows {info.name}, which is only a number. The matching {en.human(label)} is in {r.table}.",
                    WHEN["JOIN"], f"Each row also shows the {en.human(label)}. Rows with no {en.human(info.name)} drop out, because "
                    "INNER JOIN needs a match.", True)

    if not base.args.get("order"):
        if aggregated and group:
            agg = next(e for e in base.expressions if e.find(*en.AGGREGATES))
            target = exp.column(agg.alias) if agg.alias else agg.copy()

            def by_figure(q: Query):
                q.tree.set("order", exp.Order(expressions=[exp.Ordered(this=target, desc=True, nulls_first=True)]))
            add("ORDER BY", by_figure, f"Your query compares groups. Sorting by the {en.thing(agg)} puts the largest at the top.",
                WHEN["ORDER BY"], "The same groups, largest first.")
        elif not aggregated:
            label = next((c for c in columns if c.column == schema.label_column(c.table)), None)
            figure = next((c for c in columns if c.column in schema.measures(c.table)), None)
            pick, direction = (figure, "DESC") if figure else (label, "ASC")
            if star and not pick:
                pick = ColumnRef(table=tables[0], column=schema.label_column(tables[0]))
            if pick:
                how = "from highest to lowest" if direction == "DESC" else "alphabetically"
                add("ORDER BY", lambda q: q.set_order([OrderSpec(column=pick, direction=direction)]),
                    f"If you want the {en.human(tables[0])} listed {how} by {en.human(pick.column)}, add ORDER BY.",
                    WHEN["ORDER BY"], f"The same {en.human(tables[0])}, sorted by {en.human(pick.column)}.")

    if not base.args.get("where") and not aggregated and not group:
        for t in tables:
            m = next(iter(schema.measures(t)), None)
            avg = schema.averages.get((t, m)) if m else None
            if avg:
                near = int(round(avg, -4 if avg >= 10000 else -1)) or int(avg)
                add("WHERE", lambda q, t=t, m=m, near=near: q.add_filters([FilterSpec(table=t, column=m, operator=">", value=near)]),
                    f"Your query returns every row of {t}. If you only need some, filter on a column such as {m}.",
                    WHEN["WHERE"], f"Only {en.human(t)} with {en.human(m)} above {near:,}. Change the number to suit you.")
                break
        else:
            t = tables[0]
            label, values = schema.label_column(t), schema.values.get((t, schema.label_column(t)), [])
            if values:
                add("WHERE", lambda q: q.add_filters([FilterSpec(table=t, column=label, operator="=", value=values[0])]),
                    f"Your query returns every row of {t}. If you only need some, filter on {label}.",
                    WHEN["WHERE"], f"Only rows where {en.human(label)} is {values[0]}. Change the value to suit you.")
    if base.args.get("order") and not base.args.get("limit"):
        add("LIMIT", lambda q: q.set_limit(3), "Your result is already sorted, so LIMIT can keep just the top few rows.",
            WHEN["LIMIT"], "At most 3 rows, taken from the top of the sorted result.")
    return out[:3]


# ---------------------------------------------------------------- required fixes
def _reparse(sql: str) -> exp.Select | None:
    try:
        tree = sqlglot.parse_one(sql, dialect=DIALECT)
    except SqlglotError:
        return None
    return tree if isinstance(tree, exp.Select) else None


def fixes(p: Parsed, issues: list[Issue], schema: Schema) -> list[Suggestion]:
    out: list[Suggestion] = []

    def offer(construct, issue: Issue, revised: str, example: str | None, effect: str, when: str):
        if revised.strip() == p.sql.strip():
            return
        again = parse(revised)
        left = again.errors or [i for i in check(again, schema) if i.severity == "error"]
        if any((x.code, x.message) == (issue.code, issue.message) for x in left):
            return  # would not actually help
        if left and construct in WHEN:
            return  # a rewritten query must be fully correct; a small text fix may leave other problems
        out.append(make(construct, "required", "query", f"{issue.message} {issue.hint or ''}".strip(), when,
                        example or snippet(shape, revised, True), revised, effect))

    def text(i: Issue, new: str) -> str:
        return p.sql[:i.start] + new + p.sql[i.end:]

    tree = p.tree if isinstance(p.tree, exp.Select) else _reparse(p.sql)
    shape = format_sql(tree) if tree is not None else p.sql
    grouping_done = False
    for i in issues:
        word = p.sql[i.start:i.end] if i.start is not None and i.end is not None else ""
        if i.code == "misspelled_keyword":
            right = (i.hint or "").rsplit(" ", 1)[-1].strip(".")
            offer(f"Fix {right}", i, text(i, right), right, "The query can be read again.", "SQL only understands exact keywords.")
        elif i.code == "missing_by":
            offer(f"{word.upper()} BY", i, text(i, f"{word} BY"), f"{word.upper()} BY", "The query can be read again.",
                  "ORDER and GROUP are always followed by BY.")
        elif i.code == "trailing_comma":
            offer("Remove comma", i, text(i, ""), None, "The query can be read again.",
                  "Commas go between columns, never after the last one.")
        elif i.code == "incomplete_condition" and i.hint:
            sample = i.hint.rsplit(f" {word} ", 1)[-1]
            offer("Complete the condition", i, p.sql[:i.end] + f" {sample}" + p.sql[i.end:], f"{word} {sample}",
                  f"The filter can run. {sample} is only an example, so change it to the value you need.",
                  "A comparison always needs something on both sides.")
        elif i.code == "missing_comma" and i.start:
            head = p.sql[:i.start].rstrip()
            offer("SELECT", i, f"{head}, {p.sql[i.start:]}", f"{head.split()[-1]}, {word}",
                  "Both columns appear in the result.", "Put a comma between two columns.")
        elif i.code == "unquoted_value":
            value = (i.hint or "").split("'")[1]
            offer("Quotes", i, text(i, f"'{value}'"), f"'{value}'", "SQL compares against the text you meant.",
                  "Text values always need single quotes. Numbers do not.")
        elif i.code == "quoted_value":
            offer("Quotes", i, text(i, f"'{word.strip(chr(34))}'"), f"'{word.strip(chr(34))}'",
                  "SQL compares against the text you meant.", "Single quotes are for text. Double quotes are for names.")
        elif i.code in ("unknown_column", "unknown_table") and i.hint and i.hint.startswith("Did you mean"):
            right = i.hint.removeprefix("Did you mean ").rstrip("?")
            offer("Fix name", i, text(i, right), right, f"The query uses the real name, {right}.",
                  "Names must match the schema exactly.")
        elif i.code == "unknown_alias" and i.hint and "short name" in i.hint:
            alias = i.hint.split("short name ")[1].split(",")[0]
            offer("Alias", i, text(i, alias), f"{alias}.", "The column points at the right table.",
                  "Once a table has a short name, use it everywhere.")
        elif tree is None:
            continue
        elif i.code == "column_elsewhere":
            table = next((t for t in schema.tables if f"stored in {t}." in i.message or f"Names are in {t}." in i.message), None)
            if not table:
                continue
            q = Query(schema, tree)
            try:
                label = word.split(".")[-1].lower()
                if not schema.column(table, label):
                    new = schema.label_column(table)
                    for c in q.tree.find_all(exp.Column):
                        if col_name(c) == label:
                            c.set("this", exp.to_identifier(new))
                q.ensure_table(table)
                q._qualify()
            except BuildError:
                continue
            offer("JOIN", i, q.sql(), snippet(p.sql, q.sql()), f"Columns from {table} become available.", WHEN["JOIN"])
        elif i.code == "missing_join_condition":
            q = Query(schema, tree)
            joins = q.tree.args.get("joins") or []
            for n, j in enumerate(joins):
                if j.args.get("on") or j.args.get("using"):
                    continue
                src = sources(q.tree)
                me = ident(j.this.this)
                earlier = [t for t in list(src.values())[: n + 1] if t != me]
                route = next((r for t in earlier if t in schema.tables and me in schema.tables
                              and (r := schema.path(t, me)) and len(r) == 1), None)
                if route:
                    left, lc, right, rc = route[0]
                    q._qualify()
                    j.set("kind", None)
                    j.set("on", exp.EQ(this=exp.column(lc, table=q.alias_of(left)),
                                       expression=exp.column(rc, table=q.alias_of(right))))
                    offer("JOIN ... ON", i, q.sql(), "ON " + j.args["on"].sql(dialect=DIALECT),
                          "Each row is matched with its own partner.", "Every JOIN needs ON to say which columns match.")
        elif i.code == "equals_null":
            t = tree.copy()
            for n in list(t.find_all(exp.EQ, exp.NEQ)):
                if isinstance(n.expression, exp.Null):
                    node = exp.Is(this=n.this.copy(), expression=exp.Null())
                    n.replace(exp.Not(this=node) if isinstance(n, exp.NEQ) else node)
            offer("IS NULL", i, format_sql(t), None, "Rows with a missing value are found.",
                  "Use IS NULL or IS NOT NULL whenever you check for missing values.")
        elif i.code == "value_not_found" and i.hint and "Try '" in i.hint:
            right = i.hint.split("Try '")[1].split("'")[0]
            t = tree.copy()
            for lit in list(t.find_all(exp.Literal)):
                if lit.is_string and lit.this.lower() == right.lower():
                    lit.replace(exp.Literal.string(right))
            offer("Fix value", i, format_sql(t), f"'{right}'", "The filter matches the stored text.",
                  "Text comparisons are case-sensitive in PostgreSQL.")
        elif i.code == "aggregate_in_where":
            t = tree.copy()
            conds = en.flatten(t.args["where"].this, exp.And)
            moved = [c for c in conds if c.find(*en.AGGREGATES)]
            stay = [c for c in conds if c not in moved]
            t.set("where", exp.Where(this=exp.and_(*stay, copy=True)) if stay else None)
            _group_bare(t)
            if not t.args.get("group"):
                continue
            t.set("having", exp.Having(this=exp.and_(*moved, copy=True)))
            offer("HAVING", i, format_sql(t), None, "Groups are formed first, and then filtered by their figure.", WHEN["HAVING"])
        elif i.code == "ungrouped_column" and not grouping_done:
            grouping_done = True
            t = tree.copy()
            _group_bare(t)
            offer("GROUP BY", i, format_sql(t), None, "One row for each different value.", WHEN["GROUP BY"])
    unique = {s.revised_query: s for s in reversed(out)}
    return list(reversed(unique.values()))


def _group_bare(t: exp.Select):
    group = t.args.get("group")
    keys = list(group.expressions) if group else []
    for e in t.expressions:
        for c in e.find_all(exp.Column):
            if not c.find_ancestor(*en.AGGREGATES) and not isinstance(c.this, exp.Star) and c not in keys:
                keys.append(c.copy())
    if keys:
        t.set("group", exp.Group(expressions=[k.copy() for k in keys]))


# ---------------------------------------------------------------- entry point
def _runs(sql: str, schema: Schema) -> bool:
    p = parse(sql)
    return not p.errors and not any(i.severity == "error" for i in check(p, schema))


def suggest(p: Parsed, schema: Schema, goal: str | None, issues: list[Issue]) -> tuple[list[Suggestion], GoalReading]:
    required = fixes(p, issues, schema)
    broken = any(i.severity == "error" for i in issues)
    base = p.tree if isinstance(p.tree, exp.Select) and not broken else None
    too_advanced = base is not None and bool(advanced_features(base)) and not only_simple_subqueries(base)
    reading = GoalReading(status="none")
    wanted: list[Suggestion] = []
    if goal and goal.strip():
        intent = read_goal(goal, schema)
        reading = GoalReading(status="understood", assumptions=intent.assumptions, question=intent.question)
        if intent.question:
            reading.status = "needs_clarification"
        # When something is unclear, ask instead of suggesting a guess.
        if not intent.empty and not intent.question and not too_advanced:
            try:
                wanted, done = from_goal(intent, schema, base)
                if done:
                    reading.status = "satisfied"
            except BuildError as e:
                reading.status, reading.question = "needs_clarification", str(e)
    # Last safety net: never show a revised query that would not run.
    wanted = [s for s in wanted if _runs(s.revised_query, schema)]
    optional: list[Suggestion] = []
    if base is not None and not too_advanced and not wanted:
        optional = from_shape(base, schema)
        if reading.status == "satisfied":
            optional = optional[:1]
        elif reading.status == "needs_clarification":
            optional = []
    optional = [s for s in optional if _runs(s.revised_query, schema)]
    return [*required, *wanted, *optional], reading
