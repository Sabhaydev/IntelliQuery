"""Turns pieces of a syntax tree into plain English."""
from sqlglot import exp

AGG_WORDS = {exp.Avg: "average", exp.Sum: "total", exp.Min: "lowest", exp.Max: "highest"}
AGGREGATES = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)
COMPARE = {
    exp.GT: "is more than", exp.GTE: "is at least", exp.LT: "is less than",
    exp.LTE: "is at most", exp.EQ: "is", exp.NEQ: "is not",
}
_EARNING = {
    exp.GT: "earning more than", exp.GTE: "earning at least", exp.LT: "earning less than",
    exp.LTE: "earning at most", exp.EQ: "earning exactly", exp.NEQ: "not earning",
}


def human(name: str) -> str:
    return name.replace("_", " ").strip()


def plural(text: str) -> str:
    if text.endswith("y") and text[-2:-1] not in "aeiou":
        return text[:-1] + "ies"
    if text.endswith(("s", "x", "ch")):
        return text if text.endswith("s") else text + "es"
    return text + "s"


def singular(text: str) -> str:
    if text.endswith("ies"):
        return text[:-3] + "y"
    return text[:-1] if text.endswith("s") and not text.endswith("ss") else text


def join_words(items: list[str], last: str = "and") -> str:
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} {last} {items[-1]}"


def number(value) -> str:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{int(n):,}" if n == int(n) else f"{n:,}"


def simple_subquery(node: exp.Expression) -> bool:
    """A comparison with one figure, such as salary > (SELECT AVG(salary) FROM employees)."""
    inner = node.this
    return (type(node.parent) in COMPARE and node is node.parent.expression and isinstance(inner, exp.Select)
            and len(inner.expressions) == 1 and isinstance(inner.expressions[0], (exp.Column, *AGGREGATES))
            and not any(inner.args.get(k) for k in ("group", "having", "order", "limit", "offset", "distinct"))
            and len(list(inner.find_all(exp.Select))) == 1)


def _figure(select: exp.Select) -> str:
    """The result of a simple subquery: 'the average salary', 'the salary of Priya'."""
    text, where = f"the {thing(select.expressions[0])}", select.args.get("where")
    for i, c in enumerate(flatten(where.this, exp.And) if where else []):
        both = isinstance(c, exp.EQ) and isinstance(c.this, exp.Column)
        if both and isinstance(c.expression, exp.Column) and c.this.name == c.expression.name:
            part = f"among rows with the same {human(c.this.name)}"
        elif both and i == 0 and isinstance(c.expression, exp.Literal) and c.this.name.endswith("_name") \
                and not select.find(*AGGREGATES):
            part = f"of {value(c.expression)}"
        else:
            part = f"where {condition(c)}"
        text += f"{' and' if i else ''} {part}"
    return text


def value(node: exp.Expression) -> str:
    if isinstance(node, exp.Subquery) and simple_subquery(node):
        return _figure(node.this)
    if isinstance(node, exp.Literal):
        return node.this if node.is_string else number(node.this)
    if isinstance(node, exp.Neg):
        return "-" + value(node.this)
    return thing(node)


def thing(node: exp.Expression) -> str:
    """A column, aggregate or other expression as a noun phrase."""
    if isinstance(node, exp.Alias):
        return thing(node.this)
    if isinstance(node, exp.Paren):
        return thing(node.this)
    if isinstance(node, exp.Star):
        return "every column"
    if isinstance(node, exp.Column):
        if isinstance(node.this, exp.Star):
            return f"every column of {node.table}"
        return human(node.name)
    if isinstance(node, exp.Count):
        inner = node.this
        if inner is None or isinstance(inner, exp.Star):
            return "number of rows"
        if isinstance(inner, exp.Distinct):
            return "number of different " + join_words([plural(thing(e)) for e in inner.expressions])
        return f"number of {human(inner.name)} values" if isinstance(inner, exp.Column) else "count"
    for kind, word in AGG_WORDS.items():
        if isinstance(node, kind):
            return f"{word} {thing(node.this)}"
    if isinstance(node, exp.Literal):
        return value(node)
    return node.sql(dialect="postgres")


def _pattern(text: str) -> str:
    core = text.strip("%")
    if "%" in core or "_" in core or not core:
        return f"matches the pattern {text}"
    if text.startswith("%") and text.endswith("%"):
        return f"contains “{core}”"
    if text.endswith("%"):
        return f"starts with “{core}”"
    if text.startswith("%"):
        return f"ends with “{core}”"
    return f"is exactly “{core}”"


def condition(node: exp.Expression, negated: bool = False) -> str:
    """A full clause such as 'salary is more than 40,000'."""
    no = "not " if negated else ""
    if isinstance(node, exp.Paren):
        return f"({condition(node.this, negated)})" if not negated else f"not ({condition(node.this)})"
    if isinstance(node, exp.And):
        text = f"{condition(node.this)} and {condition(node.expression)}"
        return f"not ({text})" if negated else text
    if isinstance(node, exp.Or):
        text = f"{condition(node.this)} or {condition(node.expression)}"
        return f"not ({text})" if negated else text
    if isinstance(node, exp.Not):
        return condition(node.this, not negated)
    if type(node) in COMPARE:
        text = f"{thing(node.this)} {COMPARE[type(node)]} {value(node.expression)}"
        return f"not ({text})" if negated else text
    if isinstance(node, exp.In) and node.expressions:
        return f"{thing(node.this)} is {no}one of {join_words([value(v) for v in node.expressions], 'or')}"
    if isinstance(node, exp.Between):
        return (f"{thing(node.this)} is {no}between {value(node.args['low'])} and "
                f"{value(node.args['high'])}, both included")
    if isinstance(node, (exp.Like, exp.ILike)):
        case = ", ignoring capital letters" if isinstance(node, exp.ILike) else ""
        if isinstance(node.expression, exp.Literal):
            text = f"{thing(node.this)} {_pattern(node.expression.this)}{case}"
        else:
            text = f"{thing(node.this)} matches {thing(node.expression)}{case}"
        return f"not ({text})" if negated else text
    if isinstance(node, exp.Is):
        missing = not (bool(node.args.get("negate")) ^ negated)
        if isinstance(node.expression, exp.Null):
            return f"{thing(node.this)} is {'missing' if missing else 'filled in'}"
    text = node.sql(dialect="postgres")
    return f"not ({text})" if negated else text


def people_phrase(node: exp.Expression) -> str:
    """The same condition phrased to follow a noun: 'employees earning more than 40,000'."""
    if type(node) in COMPARE and isinstance(node.this, exp.Column):
        if node.this.name == "salary" and isinstance(node.expression, (exp.Literal, exp.Subquery)):
            return f"{_EARNING[type(node)]} {value(node.expression)}"
        if node.this.name == "department_name" and isinstance(node.expression, exp.Literal):
            if isinstance(node, exp.EQ):
                return f"in the {value(node.expression)} department"
            if isinstance(node, exp.NEQ):
                return f"outside the {value(node.expression)} department"
    return f"whose {condition(node)}"


def flatten(node: exp.Expression, kind) -> list[exp.Expression]:
    if isinstance(node, kind):
        return flatten(node.this, kind) + flatten(node.expression, kind)
    return [node]
