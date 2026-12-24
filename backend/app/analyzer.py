"""Reads the syntax tree: what is in the query, and does it fit the schema?"""
from sqlglot import exp
from sqlglot.tokens import TokenType as T

from . import english
from .models import AnalyzeResponse, Construct, Issue, JoinInfo, OrderInfo, Predicate
from .names import ident
from .parser import DIALECT, Parsed, issue
from .schema_meta import Schema, closest
from .validator import check_policy

FAMILY = {"SELECT": "select", "FROM": "source", "WHERE": "filter", "GROUP BY": "group",
          "HAVING": "group", "ORDER BY": "sort", "LIMIT": "sort", "OFFSET": "sort"}
AGG_NAMES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}


def col_name(col: exp.Column) -> str:
    return ident(col.this)


def col_table(col: exp.Column) -> str:
    return ident(col.args.get("table"))


def sources(tree: exp.Select) -> dict[str, str]:
    """alias (or name) -> table name, in the order the tables appear."""
    out: dict[str, str] = {}
    frm = tree.args.get("from_") or tree.args.get("from")
    nodes = ([frm.this] if frm else []) + [j.this for j in tree.args.get("joins") or []]
    for t in nodes:
        if isinstance(t, exp.Table):
            alias = t.args.get("alias")
            out[ident(alias.this) if alias else ident(t.this)] = ident(t.this)
    return out


def select_aliases(tree: exp.Select) -> dict[str, exp.Expression]:
    return {ident(e.args["alias"]): e.this for e in tree.expressions if isinstance(e, exp.Alias)}


def advanced_features(tree: exp.Expression) -> list[str]:
    out = []
    if isinstance(tree, exp.SetOperation):
        out.append(type(tree).__name__.upper())
    if tree.args.get("with_") or tree.args.get("with") or tree.find(exp.CTE):
        out.append("WITH (common table expression)")
    if tree.find(exp.Window):
        out.append("window function")
    selects = len(list(tree.find_all(exp.Select)))
    if not out and selects > 1 or tree.find(exp.Subquery) and "WITH (common table expression)" not in out:
        out.append("subquery")
    if tree.find(exp.Case):
        out.append("CASE")
    return out


def only_simple_subqueries(tree: exp.Expression) -> bool:
    found = list(tree.find_all(exp.Subquery))
    return (isinstance(tree, exp.Select) and set(advanced_features(tree)) <= {"subquery", "CASE"}
            and all(english.simple_subquery(s) for s in found)
            and len(list(tree.find_all(exp.Select))) == len(found) + 1)


def join_kind(join: exp.Join) -> str:
    side, kind = (join.args.get("side") or "").upper(), (join.args.get("kind") or "").upper()
    if kind == "CROSS" or not (join.args.get("on") or join.args.get("using")):
        return "CROSS JOIN"
    if side == "FULL":
        return "FULL OUTER JOIN"
    return f"{side} JOIN" if side else "INNER JOIN"


def constructs(p: Parsed) -> list[Construct]:
    out: list[Construct] = []
    seg_joins = iter([])
    if isinstance(p.tree, exp.Select):
        # commas in FROM also become joins in the tree, so skip those without a keyword
        explicit = [s for s in p.segments if s.name == "JOIN"]
        joins = p.tree.args.get("joins") or []
        seg_joins = iter(joins[len(joins) - len(explicit):])
    for seg in p.segments:
        name, category = seg.name, "clause"
        if name == "JOIN":
            category = "join"
            node = next(seg_joins, None)
            words = " ".join(t.text.upper() for t in seg.tokens[:3])
            name = join_kind(node) if node is not None else next(
                (f"{s} JOIN" if s != "FULL" else "FULL OUTER JOIN"
                 for s in ("LEFT", "RIGHT", "FULL", "CROSS") if words.startswith(s)), "INNER JOIN")
        family = "source" if category == "join" else FAMILY[name]
        out.append(Construct(name=name, category=category, family=family,
                             text=p.sql[seg.start:seg.end], start=seg.start, end=seg.end))
        in_between = False
        for i, t in enumerate(seg.tokens):
            nxt = seg.tokens[i + 1] if i + 1 < len(seg.tokens) else None
            after = seg.tokens[i + 2] if i + 2 < len(seg.tokens) else None
            found = None
            if t.token_type == T.DISTINCT:
                found = ("DISTINCT", "modifier", "select")
            elif t.token_type == T.BETWEEN:
                in_between, found = True, ("BETWEEN", "operator", "filter")
            elif t.token_type == T.AND:
                if in_between:
                    in_between = False
                else:
                    found = ("AND", "operator", "filter")
            elif t.token_type == T.OR:
                found = ("OR", "operator", "filter")
            elif t.token_type == T.NOT and seg.tokens[i - 1].token_type != T.IS:
                found = ("NOT", "operator", "filter")
            elif t.token_type == T.IN:
                found = ("IN", "operator", "filter")
            elif t.token_type in (T.LIKE, T.ILIKE):
                found = ("LIKE", "operator", "filter")
            elif t.token_type == T.IS and nxt and (
                nxt.token_type == T.NULL or nxt.token_type == T.NOT and after and after.token_type == T.NULL
            ):
                found = ("IS NULL", "operator", "filter")
            elif t.text.upper() in AGG_NAMES and nxt and nxt.token_type == T.L_PAREN:
                found = (t.text.upper(), "aggregate", "group")
            if found:
                end = t.end + 1
                if found[0] == "IS NULL":
                    end = (nxt if nxt.token_type == T.NULL else after).end + 1
                if found[1] == "aggregate":
                    depth = 0
                    for u in seg.tokens[i + 1:]:
                        depth += (u.token_type == T.L_PAREN) - (u.token_type == T.R_PAREN)
                        if depth == 0:
                            end = u.end + 1
                            break
                out.append(Construct(name=found[0], category=found[1], family=found[2],
                                     text=p.sql[t.start:end], start=t.start, end=end))
    return out


def _span(node: exp.Expression) -> tuple[int | None, int | None]:
    meta = getattr(node, "meta", {}) or {}
    if "start" in meta and "end" in meta:
        return meta["start"], meta["end"] + 1
    return None, None


def check(p: Parsed, schema: Schema) -> list[Issue]:
    """Errors PostgreSQL would raise, plus warnings about likely mistakes."""
    tree, sql, out = p.tree, p.sql, []

    def add(code, message, hint=None, node=None, severity="error"):
        start, end = _span(node) if node is not None else (None, None)
        out.append(issue(sql, code, message, hint, start, end, severity))

    cte = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    known = join_tables(schema)
    for t in tree.find_all(exp.Table):
        name = ident(t.this)
        if name and name not in schema.tables and name not in cte:
            near = closest(name, schema.tables)
            add("unknown_table", f"There is no table called “{name}” in this database.",
                f"Did you mean {near}?" if near else f"Available tables: {known}.", t.this)
    if out or not isinstance(tree, exp.Select) or any(f != "CASE" for f in advanced_features(tree)):
        return out

    src, aliases = sources(tree), select_aliases(tree)
    if not src:
        for col in tree.find_all(exp.Column):
            if not isinstance(col.this, exp.Star):
                add("missing_from", f"“{col.name}” needs a table to come from.",
                    f"Add FROM with a table name, for example FROM {schema.main}.", col.this)
                break
        if tree.find(exp.Star) and not out:
            add("missing_from", "SELECT * needs a table to read from.", f"Add FROM {schema.main}.")
        return out

    def owner(col: exp.Column) -> str | None:
        table = col_table(col)
        if table:
            return src.get(table)
        hits = [t for t in dict.fromkeys(src.values()) if schema.column(t, col_name(col))]
        return hits[0] if len(hits) == 1 else None

    order, group = tree.args.get("order"), tree.args.get("group")
    for col in tree.find_all(exp.Column):
        name, table = col_name(col), col_table(col)
        if isinstance(col.this, exp.Star):
            if table and table not in src:
                add("unknown_alias", f"“{table}” is not a table or alias in this query.",
                    f"Use one of: {', '.join(src)}.", col.args["table"])
            continue
        if table and table not in src:
            hint = f"Use one of: {', '.join(src)}."
            alias = next((a for a, t in src.items() if t == table), None)
            if alias:
                hint = f"{table} was given the short name {alias}, so write {alias}.{name}."
            add("unknown_alias", f"“{table}” is not a table or alias in this query.", hint, col.args["table"])
            continue
        if not table and name in aliases and (
            col.find_ancestor(exp.Order) is not None or col.find_ancestor(exp.Group) is not None):
            continue
        tables = [src[table]] if table else list(dict.fromkeys(src.values()))
        hits = [t for t in tables if schema.column(t, name)]
        if len(hits) > 1:
            options = " or ".join(f"{a}.{name}" for a, t in src.items() if t in hits)
            add("ambiguous_column", f"“{name}” exists in more than one of these tables.",
                f"Say which one you mean: {options}.", col.this)
        elif not hits:
            _unknown_column(add, col, name, table, tables, aliases, schema)

    # column aliases that are probably a missing comma
    for e in tree.expressions:
        if isinstance(e, exp.Alias) and isinstance(e.this, exp.Column):
            name = ident(e.args["alias"])
            if any(schema.column(t, name) for t in src.values()) and not _has_as(p, name):
                add("missing_comma", f"There may be a comma missing before “{name}”.",
                    f"Right now SQL shows {e.this.name} under the heading {name}. "
                    f"Write {e.this.name}, {name} to get both columns.", e.args["alias"], "warning")

    where = tree.args.get("where")
    if where:
        agg = where.find(*english.AGGREGATES)
        if agg:
            add("aggregate_in_where",
                f"WHERE cannot use {agg.sql(dialect=DIALECT)}, because it filters rows before they are grouped.",
                "Move this condition to HAVING, after GROUP BY.",
                next(iter(agg.find_all(exp.Column)), agg).this if agg.find(exp.Column) else None)

    _check_grouping(add, tree, group, order, aliases, owner, schema)
    _check_conditions(add, tree, owner, schema)

    for j in tree.args.get("joins") or []:
        if not j.args.get("on") and not j.args.get("using"):
            add("cross_join", f"Every row is paired with every row of {j.this.name}.",
                "Add JOIN ... ON with matching columns, unless you really want all combinations.",
                j.this.this, "warning")
    if tree.args.get("limit") and not order:
        add("limit_without_order", "LIMIT without ORDER BY can return any rows.",
            "Add ORDER BY so that you control which rows are kept.", None, "info")
    return out


def join_tables(schema: Schema) -> str:
    return english.join_words(list(schema.tables))


def _has_as(p: Parsed, name: str) -> bool:
    return any(t.token_type == T.ALIAS and i + 1 < len(p.tokens) and p.tokens[i + 1].text.lower() == name
               for i, t in enumerate(p.tokens))


def _unknown_column(add, col, name, table, tables, aliases, schema: Schema):
    if col.this.args.get("quoted"):
        add("quoted_value", f'"{name}" is in double quotes, so SQL looks for a column with that name.',
            f"For a text value, use single quotes: '{name}'.", col.this)
        return
    if name in aliases:
        add("alias_not_available", f"“{name}” is a name you gave in SELECT. It is not available in this clause.",
            f"Repeat the full expression: {aliases[name].sql(dialect=DIALECT)}.", col.this)
        return
    for (t, c), values in schema.values.items():
        match = next((v for v in values if v.lower() == name), None)
        if match:
            add("unquoted_value", f"“{col.name}” looks like a value, but SQL reads it as a column name.",
                f"Put text in single quotes: '{match}'. It is stored in {t}.{c}.", col.this)
            return
    elsewhere = [t for t in schema.tables_with(name) if t not in tables]
    if elsewhere:
        add("column_elsewhere",
            f"“{name}” is not in {english.join_words(tables, 'or')}. It is stored in {elsewhere[0]}.",
            f"Join {elsewhere[0]} to use it.", col.this)
        return
    for t in schema.tables:  # "department" -> department_name, one join away
        label = schema.label_column(t)
        if name in (t, english.singular(t), label.removesuffix("_name")) and t not in tables:
            add("column_elsewhere", f"There is no “{name}” column here. Names are in {t}.{label}.",
                f"Join {t} and use {label}.", col.this)
            return
    options = [c.name for t in tables for c in schema.tables[t].columns]
    near = closest(name, options, 0.6)
    where = f" in {table or english.join_words(tables, 'or')}"
    add("unknown_column", f"There is no column called “{name}”{where}.",
        f"Did you mean {near}?" if near else f"Available columns: {', '.join(options)}.", col.this)


def _check_grouping(add, tree, group, order, aliases, owner, schema: Schema):
    def bare(node):
        """Columns that are not inside an aggregate."""
        return [c for c in node.find_all(exp.Column)
                if not c.find_ancestor(*english.AGGREGATES) and not isinstance(c.this, exp.Star)]

    has_agg = any(e.find(*english.AGGREGATES) for e in tree.expressions)
    having = tree.args.get("having")
    if having and not group and not has_agg and not having.find(*english.AGGREGATES):
        add("having_without_group", "HAVING filters groups, but this query has no groups.",
            "Use WHERE to filter individual rows.")
        return
    if not group and not has_agg:
        return
    if not group and tree.find(exp.Window):
        return
    keys, whole = set(), set()
    for g in group.expressions if group else []:
        if isinstance(g, exp.Literal) and not g.is_string and int(g.this) <= len(tree.expressions):
            g = tree.expressions[int(g.this) - 1].unalias()
        elif isinstance(g, exp.Column) and not col_table(g) and col_name(g) in aliases:
            g = aliases[col_name(g)]
        for c in ([g] if isinstance(g, exp.Column) else g.find_all(exp.Column)):
            keys.add((owner(c), col_name(c)))
            t = owner(c)
            if t and schema.primary_key(t) == col_name(c):
                whole.add(t)
    for e in tree.expressions:
        if isinstance(e.unalias(), exp.Star) or isinstance(e, exp.Column) and isinstance(e.this, exp.Star):
            add("ungrouped_column", "SELECT * cannot be combined with grouping.",
                "List the grouped columns and the aggregates you need.")
            continue
        for c in bare(e):
            if (owner(c), col_name(c)) not in keys and owner(c) not in whole and owner(c):
                if group:
                    msg = f"“{col_name(c)}” is neither grouped nor aggregated, so each group could have several values for it."
                else:
                    msg = f"“{col_name(c)}” has one value per row, but the aggregate gives one value for the whole table."
                add("ungrouped_column", msg,
                    f"Add {c.sql(dialect=DIALECT)} to GROUP BY, or use it inside an aggregate.", c.this)
    for part in (having, order):
        for c in bare(part) if part else []:
            if (owner(c), col_name(c)) not in keys and owner(c) not in whole and owner(c) \
                    and not (not col_table(c) and col_name(c) in aliases):
                add("ungrouped_column", f"“{col_name(c)}” is not grouped, so it cannot be used after grouping.",
                    "Use an aggregate such as AVG, or add the column to GROUP BY.", c.this)


def _check_conditions(add, tree, owner, schema: Schema):
    for node in tree.find_all(exp.EQ, exp.NEQ):
        if isinstance(node.expression, exp.Null):
            fix = "IS NULL" if isinstance(node, exp.EQ) else "IS NOT NULL"
            add("equals_null", "Comparing with NULL is never true, so this returns no rows.",
                f"Write {node.this.sql(dialect=DIALECT)} {fix}.",
                node.this.this if isinstance(node.this, exp.Column) else None, "warning")
    pairs = [(n.this, n.expression, n) for n in tree.find_all(exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE)]
    pairs += [(n.this, v, n) for n in tree.find_all(exp.In) for v in n.expressions]
    for left, right, node in pairs:
        if isinstance(left, exp.Literal) and isinstance(right, exp.Column):
            left, right = right, left
        if not (isinstance(left, exp.Column) and isinstance(right, exp.Literal)) or not owner(left):
            continue
        table, name = owner(left), col_name(left)
        info = schema.column(table, name)
        if not info:
            continue
        if info.kind == "number" and right.is_string:
            try:
                float(right.this)
            except ValueError:
                add("type_mismatch", f"{name} holds numbers, but '{right.this}' is text.",
                    "Compare it with a number, or choose a text column.", left.this)
        elif info.kind == "text" and not right.is_string:
            add("type_mismatch", f"{name} holds text, but {right.this} is a number.",
                f"Put the value in single quotes: '{right.this}'.", left.this)
        elif info.kind == "text" and isinstance(node, (exp.EQ, exp.In)):
            values = schema.values.get((table, name), [])
            if values and right.this not in values and (table, name) not in schema.partial:
                same = next((v for v in values if v.lower() == right.this.lower()), None)
                shown = ", ".join(values[:6])
                add("value_not_found", f"No {english.human(name)} is exactly '{right.this}' in this data.",
                    f"Capital letters matter. Try '{same}'." if same else f"Values include: {shown}.",
                    left.this, "warning")


def _local(i: Issue, sql: str, schema: Schema) -> Issue:
    """The parser knows no tables, so its examples are about the company. Reword them for the database in use."""
    def reword(text: str | None) -> str | None:
        head, example, tail = (text or "").partition("or example")
        for company, here in schema.dataset.hint_words:
            tail = tail.replace(company, here)
        return head + example + tail if text else text

    hint = reword(i.hint)
    if schema.dataset.hint_words and i.code == "incomplete_condition" and "LIKE" not in (hint or ""):
        left = sql[:i.start].split()[-1].split(".")[-1].lower()
        values = next((v for (_, c), v in schema.values.items() if c == left), None)
        if values:  # a text column: suggest a value it really holds
            hint = f"For example: {left} {sql[i.start:i.end]} '{values[0]}'"
    return i.model_copy(update={"message": reword(i.message), "hint": hint})


def analyze(p: Parsed, schema: Schema) -> AnalyzeResponse:
    found = constructs(p)
    res = AnalyzeResponse(
        success=not p.errors, constructs=found,
        detected=list(dict.fromkeys(c.name for c in found)), errors=[_local(i, p.sql, schema) for i in p.errors])
    tree = p.tree
    if tree is None:
        return res
    res.statement_type = type(tree).__name__.upper()
    if not isinstance(tree, exp.Query) and isinstance(tree, (exp.Condition, exp.Alias, exp.Tuple)):
        res.success = False
        res.constructs, res.detected, res.statement_type = [], [], None
        res.errors.append(issue(p.sql, "not_sql", "This does not look like a SQL query yet.",
                                "Start with SELECT, or describe what you want in the goal box.", 0, len(p.sql)))
        return res
    if not isinstance(tree, exp.Query):
        res.success = False
        res.constructs, res.detected = [], []
        res.errors.append(issue(
            p.sql, "not_select", f"IntelliQuery works with SELECT queries only. This is a {res.statement_type} statement.",
            "It would change data or settings, so it is never run here.", 0, p.tokens[0].end + 1))
        return res
    res.unsupported = advanced_features(tree)
    problems = check(p, schema)
    if not any(i.severity == "error" for i in problems):
        problems += check_policy(p, schema)
    res.errors += [i for i in problems if i.severity == "error"]
    res.warnings += [i for i in problems if i.severity != "error"]
    if any(c.name == "CROSS JOIN" for c in found):
        res.unsupported.append("CROSS JOIN")
    if res.unsupported:
        what = english.join_words(res.unsupported)
        res.warnings.append(issue(
            p.sql, "not_explained_yet",
            "IntelliQuery can summarise this query, but cannot explain its subquery clause by clause yet."
            if res.unsupported == ["subquery"] and only_simple_subqueries(tree) else
            f"This query uses {what}, which IntelliQuery cannot explain or make suggestions for yet.",
            "You can still run it if it only reads these tables.", severity="info"))
    res.success = not res.errors
    res.tables = list(dict.fromkeys(ident(t.this) for t in tree.find_all(exp.Table)))
    res.columns = list(dict.fromkeys(
        c.sql(dialect=DIALECT) for c in tree.find_all(exp.Column, bfs=False)))
    if not isinstance(tree, exp.Select):
        return res
    res.aliases = {a: t for a, t in sources(tree).items() if a != t}
    for j in tree.args.get("joins") or []:
        on = j.args.get("on")
        res.joins.append(JoinInfo(type=join_kind(j), table=j.this.name, alias=j.this.alias or None,
                                  condition=on.sql(dialect=DIALECT) if on else None))
        if on:
            res.predicates.append(Predicate(clause="ON", text=on.sql(dialect=DIALECT),
                                            meaning=english.condition(on)))
    for key, label in (("where", "WHERE"), ("having", "HAVING")):
        node = tree.args.get(key)
        for part in english.flatten(node.this, exp.And) if node else []:
            res.predicates.append(Predicate(clause=label, text=part.sql(dialect=DIALECT),
                                            meaning=english.condition(part)))
    res.aggregates = list(dict.fromkeys(
        a.sql(dialect=DIALECT) for a in tree.find_all(*english.AGGREGATES, bfs=False)))
    if tree.args.get("group"):
        res.group_by = [g.sql(dialect=DIALECT) for g in tree.args["group"].expressions]
    if tree.args.get("order"):
        res.order_by = [OrderInfo(text=o.this.sql(dialect=DIALECT), direction="DESC" if o.args.get("desc") else "ASC")
                        for o in tree.args["order"].expressions]
    if tree.args.get("limit"):
        res.limit = tree.args["limit"].expression.sql(dialect=DIALECT)
    return res
