"""Runs an approved SELECT with a time limit, a row limit and a read-only transaction."""
import datetime
import decimal
import time

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError, TimeoutError as PoolTimeout

from .analyzer import check
from .config import get_settings
from .db import get_engine
from .models import ExecuteResponse
from .parser import DIALECT, issue, parse
from .schema_meta import Schema
from .validator import check_policy


class DatabaseUnavailable(RuntimeError):
    pass


def _json(v):
    if isinstance(v, decimal.Decimal):
        return int(v) if v == v.to_integral_value() else round(float(v), 4)
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat()
    return v if isinstance(v, (int, float, str, bool, type(None))) else str(v)


_FRIENDLY = {
    "57014": ("timeout", "The query took too long and was stopped.", "Add a filter, or check that every JOIN has an ON condition."),
    "42703": ("unknown_column", "The database could not find one of the columns.", None),
    "42P01": ("unknown_table", "The database could not find one of the tables.", None),
    "42803": ("ungrouped_column", "A column is neither grouped nor aggregated.", "Add it to GROUP BY."),
    "42883": ("type_mismatch", "Two values of different types are being compared or combined.", "Check that text is in single quotes and numbers are not."),
    "22P02": ("type_mismatch", "A text value was used where a number is needed.", "Compare numeric columns with plain numbers."),
    "22012": ("division_by_zero", "The query divides by zero.", "Use NULLIF(column, 0) in the divisor."),
    "42501": ("not_allowed", "The database refused this. It is read-only.", None),
    "25006": ("not_allowed", "The database refused this. It is read-only.", None),
}


def execute(sql: str, schema: Schema) -> ExecuteResponse:
    p = parse(sql)
    if not p.errors and p.tree is None:
        return ExecuteResponse(success=False, errors=[
            issue(sql, "empty", "There is no query to run yet.", "Write a SELECT query first.")])
    errors = p.errors or check_policy(p, schema) or [
        i for i in check(p, schema) if i.severity == "error"]
    if errors:
        return ExecuteResponse(success=False, errors=errors)

    settings = get_settings()
    # Run the text generated from the checked tree, so what was checked is what runs.
    statement = p.tree.sql(dialect=DIALECT, comments=False)
    started = time.perf_counter()
    try:
        with get_engine(schema.dataset.source).connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text("SELECT set_config('statement_timeout', :ms, true), set_config('search_path', :home, true)"),
                         {"ms": str(settings.statement_timeout_ms), "home": schema.dataset.pg_schema})
            # no_parameters: a % in LIKE must not be treated as a placeholder.
            # stream_results: only the rows we keep ever leave the database.
            result = conn.execution_options(no_parameters=True, stream_results=True).exec_driver_sql(statement)
            columns = list(result.keys())
            rows = result.fetchmany(settings.row_limit + 1)
            result.close()
            conn.rollback()
    except (OperationalError, PoolTimeout) as e:
        if getattr(getattr(e, "orig", None), "sqlstate", None) != "57014":
            raise DatabaseUnavailable("Your own database is not answering. Check that it is running."
                                      if schema.dataset.source == "connected" else "") from e
        return _failed(sql, e)
    except DBAPIError as e:
        return _failed(sql, e)
    truncated = len(rows) > settings.row_limit
    rows = rows[:settings.row_limit]
    return ExecuteResponse(
        success=True, columns=columns, rows=[[_json(v) for v in r] for r in rows],
        row_count=len(rows), truncated=truncated,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1))


def _failed(sql: str, e: DBAPIError) -> ExecuteResponse:
    state = getattr(e.orig, "sqlstate", None)
    diag = getattr(e.orig, "diag", None)
    detail = getattr(diag, "message_primary", None)
    code, message, hint = _FRIENDLY.get(state, ("database_error", "The database could not run this query.", None))
    if detail and state not in ("57014", "42501", "25006"):
        message = f"{message} It said: {detail}."
    return ExecuteResponse(success=False, errors=[issue(sql, code, message, hint)])
