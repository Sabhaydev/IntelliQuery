"""SQL text -> tokens, clause positions, syntax tree and friendly syntax errors.

SQLGlot does the parsing. It is more lenient than PostgreSQL in places (trailing
commas, clause order, JOIN without ON), so a token pass catches those as well and
turns the common beginner mistakes into specific advice.
"""
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, SqlglotError
from sqlglot.tokens import Token, TokenType as T

from .models import Issue
from .schema_meta import closest

DIALECT = "postgres"

CLAUSES = {
    T.SELECT: "SELECT", T.FROM: "FROM", T.WHERE: "WHERE", T.GROUP_BY: "GROUP BY",
    T.HAVING: "HAVING", T.ORDER_BY: "ORDER BY", T.LIMIT: "LIMIT", T.OFFSET: "OFFSET",
    T.JOIN: "JOIN",
}
ORDER = ["SELECT", "FROM", "JOIN", "WHERE", "GROUP BY", "HAVING", "ORDER BY", "LIMIT"]
JOIN_WORDS = {T.INNER, T.LEFT, T.RIGHT, T.FULL, T.OUTER, T.CROSS, T.NATURAL}
COMPARISONS = {T.GT, T.GTE, T.LT, T.LTE, T.EQ, T.NEQ, T.LIKE, T.ILIKE}
SET_OPS = {T.UNION, T.EXCEPT, T.INTERSECT}
NEEDS_MORE = {
    T.SELECT: "SELECT needs at least one column, for example SELECT employee_name.",
    T.FROM: "FROM needs a table name, for example FROM employees.",
    T.WHERE: "WHERE needs a condition, for example WHERE salary > 40000.",
    T.HAVING: "HAVING needs a condition on a group, for example HAVING AVG(salary) > 40000.",
    T.GROUP_BY: "GROUP BY needs a column, for example GROUP BY department_id.",
    T.ORDER_BY: "ORDER BY needs a column, for example ORDER BY salary DESC.",
    T.LIMIT: "LIMIT needs a number, for example LIMIT 5.",
    T.OFFSET: "OFFSET needs a number, for example OFFSET 5.",
    T.JOIN: "JOIN needs a table name, for example JOIN departments d ON e.department_id = d.department_id.",
    T.ON: "ON needs a matching condition, for example ON e.department_id = d.department_id.",
    T.AND: "AND needs another condition after it, for example AND salary > 40000.",
    T.OR: "OR needs another condition after it, for example OR salary > 40000.",
}
KEYWORDS = ["select", "from", "where", "group", "order", "having", "limit", "join",
            "distinct", "between", "offset", "inner"]


@dataclass
class Segment:
    """One top-level clause and where it sits in the text."""
    name: str
    start: int
    end: int  # exclusive
    tokens: list[Token]


@dataclass
class Parsed:
    sql: str
    tokens: list[Token] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    tree: exp.Expression | None = None
    errors: list[Issue] = field(default_factory=list)


def issue(sql: str, code: str, message: str, hint: str | None = None,
          start: int | None = None, end: int | None = None, severity: str = "error") -> Issue:
    line = col = None
    if start is not None:
        line = sql.count("\n", 0, start) + 1
        col = start - (sql.rfind("\n", 0, start) + 1) + 1
    return Issue(code=code, severity=severity, message=message, hint=hint,
                 start=start, end=end, line=line, column=col)


def _depths(tokens: list[Token]) -> list[int]:
    depth, out = 0, []
    for t in tokens:
        if t.token_type == T.R_PAREN:
            depth -= 1
        out.append(depth)
        if t.token_type == T.L_PAREN:
            depth += 1
    return out


def _segments(tokens: list[Token]) -> list[Segment]:
    depths, starts = _depths(tokens), []
    for i, t in enumerate(tokens):
        if depths[i] == 0 and t.token_type in CLAUSES:
            j = i
            if t.token_type == T.JOIN:
                while j > 0 and tokens[j - 1].token_type in JOIN_WORDS:
                    j -= 1
            starts.append((j, CLAUSES[t.token_type]))
    out = []
    for n, (i, name) in enumerate(starts):
        stop = starts[n + 1][0] if n + 1 < len(starts) else len(tokens)
        part = [t for t in tokens[i:stop] if t.token_type != T.SEMICOLON]
        out.append(Segment(name, part[0].start, part[-1].end + 1, part))
    return out


def _lint(sql: str, tokens: list[Token], segments: list[Segment]) -> list[Issue]:
    found: list[Issue] = []

    def add(code, message, hint=None, tok=None):
        found.append(issue(sql, code, message, hint,
                           tok.start if tok else None, tok.end + 1 if tok else None))

    depths = _depths(tokens)
    enders = {T.SEMICOLON, T.R_PAREN, *CLAUSES, *(JOIN_WORDS - {T.LEFT, T.RIGHT}), *SET_OPS}
    for i, t in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        ends = nxt is None or nxt.token_type in enders
        # a subquery or nested SELECT may follow these legitimately
        if nxt is not None and nxt.token_type == T.SELECT:
            ends = False
        kind = t.token_type
        if kind in COMPARISONS and (ends or nxt.token_type in (T.AND, T.OR)):
            seg = next((s.name for s in segments if s.start <= t.start < s.end), "WHERE")
            left = tokens[i - 1].text if i else "salary"
            sample = "'A%'" if kind in (T.LIKE, T.ILIKE) else (
                "40000" if left == "salary" or left == ")" or not left.endswith("name") else "'IT'")
            add("incomplete_condition",
                f"The {seg} condition is incomplete. The comparison operator {t.text} needs a value "
                "on its right side.",
                f"For example: {left if left != ')' else 'AVG(salary)'} {t.text} {sample}", t)
        elif kind in NEEDS_MORE and ends:
            add("incomplete_clause", NEEDS_MORE[kind], None, t)
        elif kind == T.COMMA and ends:
            add("trailing_comma", "There is an extra comma here, with nothing after it.",
                "Remove the comma, or add another column after it.", t)
        elif t.text.upper() in ("ORDER", "GROUP") and kind not in (T.ORDER_BY, T.GROUP_BY):
            word = t.text.upper()
            add("missing_by", f"{word} must be followed by BY.",
                f"Write {word} BY and then the column name.", t)
        elif kind == T.BETWEEN:
            level, has_and = depths[i], False
            for k in range(i + 1, len(tokens)):
                if tokens[k].token_type in CLAUSES or depths[k] < level:
                    break
                if tokens[k].token_type == T.AND and depths[k] == level:
                    has_and = True
                    break
            if not has_and:
                add("incomplete_between", "BETWEEN needs a low value and a high value joined by AND.",
                    "For example: salary BETWEEN 35000 AND 45000", t)

    opened = [t for t in tokens if t.token_type == T.L_PAREN]
    closed = [t for t in tokens if t.token_type == T.R_PAREN]
    if len(opened) != len(closed):
        more = "opening" if len(opened) > len(closed) else "closing"
        add("unbalanced_parentheses",
            f"There are {len(opened)} opening and {len(closed)} closing parentheses. "
            f"One {more} parenthesis has no partner.",
            "Every ( needs a matching ).", (opened if more == "opening" else closed)[-1])

    if not any(t.token_type in SET_OPS for t in tokens):
        last, seen = -1, set()
        for s in segments:
            name = "LIMIT" if s.name == "OFFSET" else s.name
            rank = ORDER.index(name)
            if s.name in seen and s.name != "JOIN":
                hint = {"WHERE": "Combine the conditions with AND or OR in a single WHERE.",
                        "SELECT": "Separate two statements with a semicolon and run one at a time."}
                add("repeated_clause", f"{s.name} appears more than once.",
                    hint.get(s.name, f"Keep a single {s.name}."), s.tokens[0])
            elif rank < last:
                add("clause_order", f"{s.name} must come before {ORDER[last]}.",
                    "The order is: SELECT, FROM, JOIN, WHERE, GROUP BY, HAVING, ORDER BY, LIMIT.",
                    s.tokens[0])
            seen.add(s.name)
            last = max(last, rank)

    for s in segments:
        if s.name == "JOIN" and len(s.tokens) > 1:
            kinds = {t.token_type for t in s.tokens}
            if not kinds & {T.ON, T.USING, T.CROSS, T.NATURAL}:
                add("missing_join_condition",
                    "This JOIN does not say how the two tables match. It needs an ON condition.",
                    "For example: ON e.department_id = d.department_id", s.tokens[0])
    return found


def _typo(sql: str, tokens: list[Token]) -> Issue | None:
    for t in tokens:
        word = t.text.lower()
        if t.token_type == T.VAR and len(word) >= 4 and word not in KEYWORDS:
            anagram = next((k for k in KEYWORDS if sorted(k) == sorted(word)), None)
            fix = anagram or closest(word, KEYWORDS, 0.8)
            if fix:
                return issue(sql, "misspelled_keyword",
                             f"“{t.text}” looks like a misspelling of {fix.upper()}.",
                             f"Change {t.text} to {fix.upper()}.", t.start, t.end + 1)
    return None


def parse(sql: str) -> Parsed:
    out = Parsed(sql)
    if not sql.strip():
        return out
    try:
        out.tokens = sqlglot.tokenize(sql, dialect=DIALECT)
    except SqlglotError:
        quote = '"' if sql.count('"') % 2 else "'"
        at = sql.rfind(quote)
        known = at >= 0 and sql.count(quote) % 2 == 1
        out.errors.append(issue(
            sql, "unclosed_quote" if known else "unreadable",
            "A quote is opened but never closed." if known
            else "This text could not be read as SQL.",
            "Text values need a quote at both ends, like 'IT'." if known
            else "Check for unusual symbols or an unfinished comment.",
            at if known else None, at + 1 if known else None))
        return out
    if not out.tokens:
        return out
    out.segments = _segments(out.tokens)

    first = out.tokens[0]
    statements = 1 + sum(
        1 for i, t in enumerate(out.tokens) if t.token_type == T.SEMICOLON and i + 1 < len(out.tokens)
    )
    if statements > 1:
        semi = next(t for t in out.tokens if t.token_type == T.SEMICOLON)
        out.errors.append(issue(sql, "multiple_statements",
                                "There is more than one statement here.",
                                "Work with one SELECT statement at a time.", semi.start, semi.end + 1))
        return out

    out.errors = _lint(sql, out.tokens, out.segments)
    failure: SqlglotError | None = None
    try:
        # ErrorLevel default raises on the first problem
        out.tree = sqlglot.parse_one(sql, dialect=DIALECT)
    except SqlglotError as e:
        failure = e
    except RecursionError:
        failure = ParseError("The query is nested too deeply.")

    # An alias that is really a misspelled keyword: FROM employees WEHRE
    suspicious = failure or (
        out.tree is not None and any(
            a.name and sorted(a.name.lower()) in [sorted(k) for k in KEYWORDS]
            for a in out.tree.find_all(exp.TableAlias)))
    if suspicious and (typo := _typo(sql, out.tokens)):
        out.errors.insert(0, typo)
        out.tree = None
    elif failure and not out.errors:
        info = (getattr(failure, "errors", None) or [{}])[0]
        word, start = info.get("highlight"), None
        if word and info.get("start_context") is not None:
            before = info["start_context"]
            at = sql.find(before + word)
            start = at + len(before) if at >= 0 else None
        if not re.match(r"[a-z]+$", first.text.lower()) or not out.segments:
            message = "This does not look like a SQL query yet."
            hint = "Start with SELECT, or describe what you want in the goal box above."
        elif word:
            message, hint = f"The query stops making sense near “{word}”.", \
                "Check for a missing comma, operator or quote just before it."
        else:
            message, hint = "This query could not be understood.", "Check the clause just before the end."
        out.errors.append(issue(sql, "syntax", message, hint, start,
                                start + len(word) if start is not None else None))
    if out.errors:
        out.tree = None
    return out
