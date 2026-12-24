"""Builds a query, or adds to an existing one, from structured input.

Values only ever enter as syntax-tree literals, so quoting and escaping are handled by
SQLGlot, and every table and column is checked against the schema first.
"""
from sqlglot import exp

from .analyzer import col_name, col_table, select_aliases, sources
from .english import AGGREGATES, flatten
from .models import AggregateSpec, ColumnRef, FilterSpec, HavingSpec, OrderSpec, QuerySpec, SubqueryFilter
from .parser import DIALECT
from .schema_meta import Schema

_COMPARE = {"=": exp.EQ, "!=": exp.NEQ, ">": exp.GT, ">=": exp.GTE, "<": exp.LT, "<=": exp.LTE}
_AGG = {"COUNT": exp.Count, "SUM": exp.Sum, "AVG": exp.Avg, "MIN": exp.Min, "MAX": exp.Max}
_AGG_WORD = {"SUM": "total", "AVG": "average", "MIN": "lowest", "MAX": "highest"}


class BuildError(ValueError):
    """A problem the user can fix, phrased for them."""


def format_sql(tree: exp.Expression) -> str:
    """One clause per line, the way the clauses are taught."""
    simple = isinstance(tree, exp.Select) and not (tree.args.get("with_") or tree.args.get("with"))
    if not simple or any(n.comments for n in tree.walk()):
        return tree.sql(dialect=DIALECT, pretty=True) + ";"

    def s(node):
        return node.sql(dialect=DIALECT)

    def source(t):
        if isinstance(t, exp.Table) and t.args.get("alias"):
            bare = t.copy()
            bare.set("alias", None)
            return f"{s(bare)} {t.args['alias'].this.sql(dialect=DIALECT)}"
        return s(t)

    columns = [s(e) for e in tree.expressions]
    word = "SELECT DISTINCT" if tree.args.get("distinct") else "SELECT"
    distinct = tree.args.get("distinct")
    if distinct and distinct.args.get("on"):
        return tree.sql(dialect=DIALECT, pretty=True) + ";"
    one = f"{word} {', '.join(columns)}"
    lines = [one if len(one) <= 88 else word + "\n  " + ",\n  ".join(columns)]
    frm = tree.args.get("from_") or tree.args.get("from")
    if frm:
        lines.append(f"FROM {source(frm.this)}")
    for j in tree.args.get("joins") or []:
        side, kind = (j.args.get("side") or "").upper(), (j.args.get("kind") or "").upper()
        if kind in ("INNER", "") or side:
            word = f"{side} {'OUTER ' if side == 'FULL' else ''}JOIN".strip()
        else:
            word = f"{kind} JOIN"
        text = f"{word} {source(j.this)}"
        if j.args.get("on"):
            text += f" ON {s(j.args['on'])}"
        elif j.args.get("using"):
            text += f" USING ({', '.join(s(u) for u in j.args['using'])})"
        lines.append(text)
    for key, word in (("where", "WHERE"), ("group", "GROUP BY"), ("having", "HAVING"), ("order", "ORDER BY")):
        node = tree.args.get(key)
        if key in ("where", "having") and node:
            lines.append(f"{word} " + "\n  AND ".join(s(c) for c in flatten(node.this, exp.And)))
        elif node:
            lines.append(f"{word} " + ", ".join(s(e) for e in node.expressions))
    handled = {"expressions", "distinct", "from_", "from", "joins", "where", "group", "having", "order", "limit", "offset", "kind"}
    if any(v for k, v in tree.args.items() if k not in handled):
        return tree.sql(dialect=DIALECT, pretty=True) + ";"
    for key in ("limit", "offset"):
        if tree.args.get(key):
            lines.append(s(tree.args[key]).strip())
    return "\n".join(lines) + ";"


def aggregate_alias(a: AggregateSpec) -> str:
    if a.function == "COUNT":
        base = a.column if a.distinct and a.column else a.table
        base = base.removesuffix("_name").removesuffix("_id").rstrip("s") if base.endswith("s") or a.distinct else base
        return f"{base}_count"
    return f"{_AGG_WORD[a.function]}_{a.column}"


class Query:
    """A mutable query. Every method leaves the tree valid."""

    def __init__(self, schema: Schema, tree: exp.Select | None = None):
        self.schema = schema
        self.tree = tree.copy() if tree is not None else exp.Select()

    # ---- tables
    @property
    def sources(self) -> dict[str, str]:
        return sources(self.tree)

    def alias_of(self, table: str) -> str | None:
        return next((a for a, t in self.sources.items() if t == table), None)

    def _need(self, table: str, column: str | None = None):
        if table not in self.schema.tables:
            raise BuildError(f"There is no table called {table}.")
        if column and column != "*" and not self.schema.column(table, column):
            names = ", ".join(c.name for c in self.schema.tables[table].columns)
            raise BuildError(f"{table} has no column called {column}. It has: {names}.")

    def start_from(self, table: str):
        self._need(table)
        if not self.sources:
            self.tree = self.tree.from_(exp.to_table(table))

    def _new_alias(self, table: str) -> str:
        taken = set(self.sources)
        initials = "".join(w[0] for w in table.split("_"))
        n, name = 1, initials
        while name in taken:
            n += 1
            name = f"{initials}{n}"
        return name

    def _qualify(self):
        """Give the first table a short name and say which table each column is from."""
        src = self.sources
        renamed: dict[str, str] = {}
        nodes = [(self.tree.args.get("from_") or self.tree.args["from"]).this]
        nodes += [j.this for j in self.tree.args.get("joins") or []]
        for t in nodes:
            if isinstance(t, exp.Table) and not t.args.get("alias"):
                alias = self._new_alias(t.name)
                t.set("alias", exp.TableAlias(this=exp.to_identifier(alias)))
                renamed[t.name] = alias
        aliases = select_aliases(self.tree)
        now = self.sources
        for col in list(self.tree.find_all(exp.Column)):
            table = col_table(col)
            if table:
                if table in renamed:
                    col.set("table", exp.to_identifier(renamed[table]))
                continue
            if col.find_ancestor(exp.Subquery):  # it belongs to the subquery's own table
                continue
            name = col_name(col)
            if name in aliases and (col.find_ancestor(exp.Order) or col.find_ancestor(exp.Group)):
                continue
            hit = next((a for a, t in now.items() if self.schema.column(t, name)), None)
            if hit:
                col.set("table", exp.to_identifier(hit))
        if len(src) == 1:
            only = next(iter(now))
            for e in list(self.tree.expressions):
                if isinstance(e, exp.Star):  # keep the same columns once a table is joined
                    e.replace(exp.Column(this=exp.Star(), table=exp.to_identifier(only)))

    def ensure_table(self, table: str, how: str = "INNER"):
        self._need(table)
        if not self.sources:
            self.start_from(table)
        if self.alias_of(table):
            return
        routes = [r for t in self.sources.values() if (r := self.schema.path(t, table))]
        if not routes:
            raise BuildError(f"No relationship links {table} to the tables already in the query.")
        for left, left_col, right, right_col in min(routes, key=len):
            if self.alias_of(right):
                continue
            self._qualify()
            alias = self._new_alias(right)
            target = exp.to_table(right)
            target.set("alias", exp.TableAlias(this=exp.to_identifier(alias)))
            join = exp.Join(this=target, on=exp.EQ(
                this=exp.column(left_col, table=self.alias_of(left)),
                expression=exp.column(right_col, table=alias)))
            if how != "INNER":
                join.set("side", how)
            self.tree.append("joins", join)

    # ---- pieces
    def col(self, ref: ColumnRef, how: str = "INNER") -> exp.Expression:
        self._need(ref.table, ref.column)
        self.ensure_table(ref.table, how)
        alias = self.alias_of(ref.table)
        qualify = len(self.sources) > 1
        if ref.column == "*":
            return exp.Column(this=exp.Star(), table=exp.to_identifier(alias)) if qualify else exp.Star()
        return exp.column(ref.column, table=alias if qualify else None)

    def agg(self, a: AggregateSpec) -> exp.Expression:
        if a.column is None:
            self._need(a.table)
            self.ensure_table(a.table)
            outer = any((j.args.get("side") or "") for j in self.tree.args.get("joins") or [])
            if outer:  # COUNT(*) would count the empty, unmatched row as 1
                return exp.Count(this=self.col(ColumnRef(table=a.table, column=self.schema.primary_key(a.table))))
            return exp.Count(this=exp.Star())
        info = self.schema.column(a.table, a.column)
        self._need(a.table, a.column)
        if a.function in ("SUM", "AVG") and info.kind != "number":
            raise BuildError(f"{a.function} needs a numeric column, and {a.column} holds text.")
        inner = self.col(ColumnRef(table=a.table, column=a.column))
        if a.distinct:
            inner = exp.Distinct(expressions=[inner])
        return _AGG[a.function](this=inner)

    def _literal(self, ref: ColumnRef, value) -> exp.Expression:
        info = self.schema.column(ref.table, ref.column)
        if info.kind == "number":
            try:
                n = float(str(value).replace(",", ""))
                if n != n or n in (float("inf"), float("-inf")):
                    raise ValueError
            except ValueError:
                raise BuildError(f"{ref.column} holds numbers, so “{value}” will not work. Enter a number.") from None
            return exp.convert(int(n) if n == int(n) else n)
        return exp.Literal.string(str(value))

    def _subquery(self, f: SubqueryFilter) -> exp.Subquery:
        inner = Query(self.schema)
        inner.start_from(f.table)
        conds, alias = [], None
        if f.same:
            key = f.same
            # the row already holds department_id, so the subquery needs no join
            link = next((c.name for c in self.schema.tables[f.table].columns
                         if c.references and c.references.table == key.table), None)
            if link:
                key = ColumnRef(table=f.table, column=link)
            self.ensure_table(key.table)
            self._qualify()
            inner.ensure_table(key.table)
            inner._qualify()
            for t in inner.tree.find_all(exp.TableAlias):  # e2 inside, e outside
                t.set("this", exp.to_identifier(f"{t.name}2"))
            for c in inner.tree.find_all(exp.Column):
                c.set("table", exp.to_identifier(f"{c.table}2"))
            alias = inner.alias_of(f.table)
            conds.append(exp.EQ(this=exp.column(key.column, table=inner.alias_of(key.table)),
                                expression=exp.column(key.column, table=self.alias_of(key.table))))
        if f.where:
            conds.append(inner.condition(f.where))
        figure = exp.column(f.column, table=alias)
        inner.tree.set("expressions", [_AGG[f.aggregate](this=figure) if f.aggregate else figure])
        if conds:
            inner.tree.set("where", exp.Where(this=exp.and_(*conds)))
        return exp.Subquery(this=inner.tree)

    def condition(self, f: FilterSpec) -> exp.Expression:
        self._need(f.table, f.column)
        if f.column == "*":
            raise BuildError("Choose a single column to filter on.")
        if isinstance(f, SubqueryFilter):
            inner = self._subquery(f)  # first, because it can give the tables short names
            c = self.col(f)
            if f.same:
                c.set("table", exp.to_identifier(self.alias_of(f.table)))
            return _COMPARE[f.operator](this=c, expression=inner)
        c = self.col(f)
        info = self.schema.column(f.table, f.column)
        if f.operator in _COMPARE:
            return _COMPARE[f.operator](this=c, expression=self._literal(f, f.value))
        if f.operator in ("IN", "NOT IN"):
            node = exp.In(this=c, expressions=[self._literal(f, v) for v in f.values])
            return exp.Not(this=node) if f.operator == "NOT IN" else node
        if f.operator == "BETWEEN":
            return exp.Between(this=c, low=self._literal(f, f.values[0]), high=self._literal(f, f.values[1]))
        if f.operator in ("LIKE", "NOT LIKE"):
            if info.kind != "text":
                raise BuildError(f"LIKE works on text, and {f.column} holds numbers.")
            text = str(f.value)
            node = exp.Like(this=c, expression=exp.Literal.string(text if "%" in text or "_" in text else f"%{text}%"))
            return exp.Not(this=node) if f.operator == "NOT LIKE" else node
        node = exp.Is(this=c, expression=exp.Null())
        return exp.Not(this=node) if f.operator == "IS NOT NULL" else node

    # ---- changes
    def add_columns(self, refs: list[ColumnRef], how: str = "INNER"):
        for r in refs:
            c = self.col(r, how)
            if c not in [e.unalias() for e in self.tree.expressions]:
                self.tree.append("expressions", c)

    def add_filters(self, filters: list[FilterSpec], connector: str = "AND"):
        # Build after all joins exist, so that every column is qualified the same way.
        for f in filters:
            self._need(f.table, f.column)
            self.ensure_table(f.table)
        nodes = [self.condition(f) for f in filters]
        if not nodes:
            return
        if connector == "OR" and len(nodes) > 1:
            group = nodes[0]
            for n in nodes[1:]:
                group = exp.Or(this=group, expression=n)
            nodes = [exp.Paren(this=group) if self.tree.args.get("where") else group]
        where = self.tree.args.get("where")
        kept = flatten(where.this, exp.And) if where else []
        for n in nodes:
            # a new value for the same column and operator replaces the old one
            kept = [k for k in kept if k != n and not (
                type(k) is type(n) and not isinstance(n, (exp.Or, exp.Not)) and k.this == n.this
                and not k.find(exp.Subquery) and not n.find(exp.Subquery))]
            kept.append(n)
        root = None
        for k in kept:
            k = exp.Paren(this=k.copy()) if isinstance(k, exp.Or) and len(kept) > 1 else k.copy()
            root = k if root is None else exp.And(this=root, expression=k)
        self.tree.set("where", exp.Where(this=root))

    def summarise(self, aggregates: list[AggregateSpec], group_by: list[ColumnRef]):
        """Turn the SELECT list into 'group columns + aggregates'."""
        for ref in group_by:
            self._need(ref.table, ref.column)
            self.ensure_table(ref.table)
        for a in aggregates:
            self.ensure_table(a.table)
        keys = [self.col(r) for r in group_by]
        items = [k.copy() for k in keys]
        for a in aggregates:
            items.append(exp.alias_(self.agg(a), aggregate_alias(a)))
        self.tree.set("expressions", items)
        self.tree.set("distinct", None)
        if keys:
            self.tree.set("group", exp.Group(expressions=keys))
        order = self.tree.args.get("order")
        if order:  # a sort on a column that is gone would now be an error
            allowed = [k.sql() for k in keys]
            left = [o for o in order.expressions if o.this.sql() in allowed or o.find(*AGGREGATES)]
            self.tree.set("order", exp.Order(expressions=left) if left else None)

    def add_having(self, having: list[HavingSpec]):
        for h in having:
            node = _COMPARE[h.operator](this=self.agg(h.aggregate), expression=exp.convert(h.value))
            old = self.tree.args.get("having")
            kept = [k for k in (flatten(old.this, exp.And) if old else []) if k.this != node.this]
            root = node
            for k in reversed(kept):
                root = exp.And(this=k.copy(), expression=root)
            self.tree.set("having", exp.Having(this=root))

    def set_order(self, orders: list[OrderSpec]):
        items = []
        aliases = select_aliases(self.tree)
        for o in orders:
            target = self.col(o.column) if o.column else self.agg(o.aggregate)
            name = next((a for a, e in aliases.items() if e == target), None)
            if o.aggregate and name:
                target = exp.column(name)
            items.append(exp.Ordered(this=target, desc=o.direction == "DESC", nulls_first=False))
        # SQLGlot would spell out NULLS LAST for DESC; PostgreSQL's default is what we want.
        for i in items:
            i.set("nulls_first", bool(i.args["desc"]))
        self.tree.set("order", exp.Order(expressions=items))

    def set_limit(self, limit: int | None, offset: int | None = None):
        if limit is not None:
            self.tree = self.tree.limit(limit)
        if offset:
            self.tree = self.tree.offset(offset)

    def set_distinct(self):
        self.tree.set("distinct", exp.Distinct())

    def sql(self) -> str:
        return format_sql(self.tree)


def main_table(spec: QuerySpec) -> str | None:
    if spec.from_table:
        return spec.from_table
    for group in (spec.aggregates, spec.columns, spec.filters, spec.group_by):
        if group:
            return group[0].table
    return None


def build(spec: QuerySpec, schema: Schema, base: exp.Select | None = None) -> Query:
    q = Query(schema, base)
    start = main_table(spec)
    if base is None and not start:
        raise BuildError("Choose a table or at least one column first.")
    if base is None or not q.sources:
        if not start:
            raise BuildError("Choose a table first.")
        q.start_from(start)
    for j in spec.joins:
        q.ensure_table(j.table, j.type)
    # Join everything first so that all columns come out qualified the same way.
    aggs = [*spec.aggregates, *[h.aggregate for h in spec.having],
            *[o.aggregate for o in spec.order_by if o.aggregate]]
    for ref in [*spec.columns, *spec.filters, *spec.group_by, *aggs,
                *[o.column for o in spec.order_by if o.column]]:
        q.ensure_table(ref.table)

    if spec.aggregates or spec.group_by:
        if spec.having and not (spec.group_by or spec.columns) and not q.tree.args.get("group"):
            raise BuildError("HAVING filters groups. Choose a column to group by first.")
        keys = list(spec.group_by)
        for c in spec.columns:  # plain columns next to an aggregate must be grouped
            if c.column == "*":
                raise BuildError("Choose individual columns when you use an aggregate.")
            if c not in keys:
                keys.append(c)
        q.summarise(spec.aggregates, keys)
        shown = q.tree.expressions
        if sorted(spec.show_order) == list(range(len(shown))):
            q.tree.set("expressions", [shown[i] for i in spec.show_order])
    else:
        q.add_columns(spec.columns)
        if not q.tree.expressions:
            q.tree.append("expressions", exp.Star())
    q.add_filters(spec.filters, spec.filter_connector)
    if spec.having:
        if not q.tree.args.get("group"):
            raise BuildError("HAVING filters groups. Choose a column to group by first.")
        q.add_having(spec.having)
    if spec.order_by:
        q.set_order(spec.order_by)
    q.set_limit(spec.limit, spec.offset)
    if spec.distinct:
        q.set_distinct()
    return q
