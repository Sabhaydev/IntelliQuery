"""Execution policy. Works on the syntax tree with allow-lists, not on text matching.

The read-only database role is the final control if anything slips past this.
"""
from sqlglot import exp

from .models import Issue
from .names import ident
from .parser import Parsed, issue
from .schema_meta import Schema

ALLOWED_FUNCTIONS = (
    exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.And, exp.Or, exp.Upper, exp.Lower,
    exp.Length, exp.Round, exp.Abs, exp.Ceil, exp.Floor, exp.Coalesce, exp.Nullif, exp.Concat,
    exp.Trim, exp.Substring, exp.Cast, exp.Case, exp.If, exp.RowNumber, exp.Rank, exp.DenseRank,
    exp.Exists, exp.Any,
)
FORBIDDEN = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
    exp.TruncateTable, exp.Command, exp.Into, exp.Lock, exp.Set, exp.Copy, exp.Transaction,
    exp.Commit, exp.Rollback, exp.Parameter, exp.Placeholder,
)
MAX_NODES = 600


def check_policy(p: Parsed, schema: Schema) -> list[Issue]:
    tree, out = p.tree, []

    def deny(code, message, hint=None):
        out.append(issue(p.sql, code, message, hint))

    if tree is None or not isinstance(tree, exp.Query):
        kind = type(tree).__name__.upper() if tree is not None else "empty"
        deny("not_select", f"Only SELECT queries can run here. This is {kind}.",
             "The sample database is read-only.")
        return out
    nodes = list(tree.walk())
    if len(nodes) > MAX_NODES:
        deny("too_complex", "This query is too large for the sample database.", "Try a shorter one.")
        return out
    ctes = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    for n in nodes:
        if isinstance(n, FORBIDDEN):
            deny("not_allowed", f"{type(n).__name__.upper()} is not allowed in the sample database.",
                 "Only reading data is permitted.")
        elif isinstance(n, exp.With) and n.args.get("recursive"):
            deny("not_allowed", "Recursive queries are not allowed in the sample database.")
        elif isinstance(n, exp.Table):
            name = ident(n.this)
            outside = (n.db and n.db.lower() != schema.dataset.pg_schema) or n.catalog
            if outside or not isinstance(n.this, exp.Identifier) or name not in schema.tables and name not in ctes:
                deny("table_not_allowed", f"“{n.sql(dialect='postgres')}” is not one of the sample tables.",
                     f"Available tables: {', '.join(schema.tables)}.")
        elif isinstance(n, exp.Func) and not isinstance(n, ALLOWED_FUNCTIONS):
            name = n.name if isinstance(n, exp.Anonymous) else n.sql_name()
            deny("function_not_allowed", f"The function {name} is not available in this version.",
                 "Supported: COUNT, SUM, AVG, MIN, MAX, UPPER, LOWER, LENGTH, ROUND, ABS, COALESCE, CONCAT.")
    return out
