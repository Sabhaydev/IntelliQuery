"""Whole-query summary and clause-by-clause explanation, in plain English."""
from sqlglot import exp

from . import english as en
from .analyzer import advanced_features, constructs, ident, join_kind, only_simple_subqueries, sources
from .catalogue import get_card
from .models import Construct, ExplainedClause
from .parser import Parsed

KINDS = {"IN": (exp.In,), "BETWEEN": (exp.Between,), "LIKE": (exp.Like, exp.ILike),
         "IS NULL": (exp.Is,), "AND": (exp.And,), "OR": (exp.Or,), "NOT": (exp.Not,),
         "COUNT": (exp.Count,), "SUM": (exp.Sum,), "AVG": (exp.Avg,), "MIN": (exp.Min,), "MAX": (exp.Max,)}
CLAUSE_KEYS = {"WHERE": "where", "GROUP BY": "group", "HAVING": "having", "ORDER BY": "order",
               "LIMIT": "limit", "OFFSET": "offset"}


def _outputs(tree: exp.Select, plural: bool = True) -> str:
    items = []
    for e in tree.expressions:
        core = e.unalias()
        text = en.thing(core)
        if isinstance(core, exp.Column) and plural and not isinstance(core.this, exp.Star):
            text = en.plural(text)
        elif isinstance(core, en.AGGREGATES):
            text = "the " + text
        items.append(text)
    return en.join_words(items)


def _direction(o: exp.Ordered) -> str:
    target = o.this
    name = target.name.lower() if isinstance(target, exp.Column) else ""
    down = bool(o.args.get("desc"))
    if name.endswith("name"):
        return "from Z to A" if down else "from A to Z"
    return "from highest to lowest" if down else "from lowest to highest"


def _order_text(tree: exp.Select) -> str:
    return en.join_words(
        [f"{en.thing(o.this)}, {_direction(o)}" for o in tree.args["order"].expressions], "and then by")


def _join_text(j: exp.Join, first: str) -> str:
    kind, table = join_kind(j), ident(j.this.this)
    on = j.args.get("on")
    match = ""
    if isinstance(on, exp.EQ) and isinstance(on.this, exp.Column) and isinstance(on.expression, exp.Column):
        a, b = on.this.name, on.expression.name
        match = f" by matching {a}" if a == b else f" by matching {a} with {b}"
    elif on is not None:
        match = f" where {en.condition(on)}"
    keep = {
        "INNER JOIN": "and keeps only rows that match in both",
        "LEFT JOIN": f"and keeps every row from the {first} side, even without a match",
        "RIGHT JOIN": f"and keeps every row of {table}, even without a match",
        "FULL OUTER JOIN": "and keeps every row from both sides, matched or not",
        "CROSS JOIN": "by pairing every row with every other row",
    }[kind]
    return f"adds {table}{match} {keep}"


def summary(tree: exp.Expression) -> str:
    extra = advanced_features(tree)
    if not isinstance(tree, exp.Select) or any(f != "CASE" for f in extra) and not only_simple_subqueries(tree):
        return (f"This query uses {en.join_words(extra) or 'syntax'} that IntelliQuery cannot explain "
                "reliably yet, so there is no summary for it.")
    src = list(sources(tree).values())
    base = src[0] if src else None
    where, group, having = (tree.args.get(k) for k in ("where", "group", "having"))
    aggregated = any(e.find(*en.AGGREGATES) for e in tree.expressions)
    out = _outputs(tree)
    lead = "different " if tree.args.get("distinct") else ""
    noun = en.human(base) if base else ""
    parts: list[str] = []

    clause = ""
    if where:
        conds = en.flatten(where.this, exp.And)
        if all(not isinstance(c, (exp.Or, exp.Paren)) for c in conds):
            clause = " " + en.join_words([en.people_phrase(c) for c in conds])
        else:
            clause = f" where {en.condition(where.this)}"
    if aggregated or group:
        verb = "calculates"
        aggs = [e for e in tree.expressions if e.find(*en.AGGREGATES)]
        shown = en.join_words(["the " + en.thing(e) for e in aggs]) if aggs else out
        if not aggs:
            verb = "lists"
        text = f"This query {verb} {lead}{shown}"
        if group:
            text += f" for each {en.join_words([en.thing(g) for g in group.expressions])}"
        text += f", using {noun}{clause}" if noun else ""
        parts.append(text + ".")
    else:
        star = isinstance(tree.expressions[0].unalias(), exp.Star) if tree.expressions else False
        text = f"This query retrieves {lead}{'every column' if star else out}"
        if noun:
            text += f" for {noun}{clause}" if clause else f" from the {base} table"
        parts.append(text + ".")
    joins = tree.args.get("joins") or []
    if joins:
        parts.append(f"To do that, it {en.join_words([_join_text(j, base or 'first') for j in joins], 'and then')}.")
    if having:
        parts.append(f"It keeps only the groups where the {en.condition(having.this)}.")
    if tree.args.get("order"):
        what = "groups" if group else noun if noun else "rows"
        parts.append(f"It then sorts {'those' if where or having else 'the'} {what} by {_order_text(tree)}.")
    if tree.args.get("offset"):
        parts.append(f"It skips the first {en.value(tree.args['offset'].expression)} rows.")
    if tree.args.get("limit"):
        n = en.value(tree.args["limit"].expression)
        parts.append(f"Finally, it returns at most {n} row{'' if n == '1' else 's'}.")
    return " ".join(parts)


def _describe(c: Construct, node: exp.Expression | None, tree: exp.Select) -> str:
    src = sources(tree)
    if c.name == "SELECT":
        named = [f"{en.thing(e.this)} is shown under the heading {e.alias}"
                 for e in tree.expressions if isinstance(e, exp.Alias)]
        text = f"The result shows {_outputs(tree, plural=False)}."
        return text + (f" Here, {en.join_words(named)}." if named else "")
    if c.name == "FROM":
        name = next(iter(src.values()), "")
        alias = next(iter(src), "")
        extra = f" The short name {alias} stands for {name} in the rest of the query." if alias != name else ""
        return f"Rows start from the {name} table.{extra}"
    if c.category == "join" and isinstance(node, exp.Join):
        text = _join_text(node, next(iter(src.values()), "first"))
        return text[0].upper() + text[1:] + "."
    if c.name == "DISTINCT":
        return "If two result rows are identical, only one is shown."
    if node is None:
        return "It is part of this query."
    if c.name == "WHERE":
        return f"Only rows where {en.condition(node.this)} are kept."
    if c.name == "HAVING":
        return f"Only groups where the {en.condition(node.this)} are kept."
    if c.name == "GROUP BY":
        return (f"All rows with the same {en.join_words([en.thing(g) for g in node.expressions])} "
                "are treated as one group, and each group becomes one result row.")
    if c.name == "ORDER BY":
        return f"The result is sorted by {_order_text(tree)}."
    if c.name == "LIMIT":
        return f"At most {en.value(node.expression)} rows are returned."
    if c.name == "OFFSET":
        return f"The first {en.value(node.expression)} rows are skipped."
    if c.category == "aggregate":
        scope = "each group" if tree.args.get("group") else "all the rows"
        return f"Works out the {en.thing(node)} for {scope}."
    if c.name == "AND":
        return f"Both sides must be true: {en.condition(node.this)}, and also {en.condition(node.expression)}."
    if c.name == "OR":
        return f"One side is enough: {en.condition(node.this)}, or {en.condition(node.expression)}."
    text = en.condition(node)
    return f"Checks that {text}."


def breakdown(p: Parsed) -> list[ExplainedClause]:
    tree = p.tree
    if not isinstance(tree, exp.Select) or any(f != "CASE" for f in advanced_features(tree)):
        return []
    joins = tree.args.get("joins") or []
    explicit = sum(s.name == "JOIN" for s in p.segments)
    joins = list(joins[len(joins) - explicit:])
    scope: exp.Expression = tree
    pools: dict[str, list[exp.Expression]] = {}
    out = []
    for c in constructs(p):
        node = None
        if c.category in ("clause", "join"):
            if c.category == "join":
                node = joins.pop(0) if joins else None
            elif c.name in CLAUSE_KEYS:
                node = tree.args.get(CLAUSE_KEYS[c.name])
            scope, pools = node if node is not None else tree, {}
        elif c.name in KINDS:
            if c.name not in pools:
                roots = tree.expressions if scope is tree else [scope]
                pools[c.name] = [n for r in roots for n in r.find_all(*KINDS[c.name], bfs=False)]
                if c.name in ("AND", "OR"):  # chains nest to the left
                    pools[c.name].sort(key=lambda n: n.depth, reverse=True)
            node = pools[c.name].pop(0) if pools[c.name] else None
        card = get_card(c.name)
        if card:
            out.append(ExplainedClause(construct=c, in_your_query=_describe(c, node, tree), card=card))
    return out
