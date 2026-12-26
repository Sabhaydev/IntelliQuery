import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import ai
from app.config import get_settings
from app.db import get_engine

E, D = "employees", "departments"


def col(t, c):
    return {"table": t, "column": c}


def test_builder_adds_a_filter_to_the_current_query(post, rows):
    r = post("build", base_query="SELECT employee_name FROM employees;",
             spec={"filters": [{**col(E, "salary"), "operator": ">", "value": "40000"}]})
    assert r["sql"] == "SELECT employee_name\nFROM employees\nWHERE salary > 40000;"
    assert len(rows(r["sql"])) == 2


def test_builder_from_scratch_with_everything(post, rows):
    avg = {"function": "AVG", "table": E, "column": "salary"}
    r = post("build", spec={
        "columns": [col(D, "department_name")], "aggregates": [avg], "from_table": E,
        "having": [{"aggregate": avg, "operator": ">", "value": 36000}],
        "order_by": [{"aggregate": avg, "direction": "DESC"}], "limit": 2})
    assert r["success"] and rows(r["sql"]) == [["IT", 50000], ["Finance", 37500]]


def test_builder_keeps_or_groups_together(post):
    base = "SELECT employee_name FROM employees WHERE salary > 1 OR department_id = 2"
    r = post("build", base_query=base, spec={"filters": [{**col(E, "employee_name"), "operator": "LIKE", "value": "a"}]})
    assert "(salary > 1 OR department_id = 2)" in r["sql"] and "LIKE '%a%'" in r["sql"]


def test_builder_escapes_values(post, rows):
    evil = "x'; DROP TABLE employees; --"
    r = post("build", spec={"columns": [col(E, "employee_name")],
                            "filters": [{**col(E, "employee_name"), "operator": "=", "value": evil}]})
    assert "'x''; DROP TABLE employees; --'" in r["sql"]
    assert rows(r["sql"]) == [] and len(rows("SELECT * FROM employees")) == 7


@pytest.mark.parametrize("spec,word", [
    ({"columns": [col(E, "email")]}, "no column called email"),
    ({"columns": [col("secrets", "x")]}, "no table called secrets"),
    ({"columns": [col(E, "employee_name")], "filters": [{**col(E, "salary"), "operator": ">", "value": "lots"}]}, "Enter a number"),
    ({}, "Choose a table"),
])
def test_builder_errors_are_readable(post, spec, word):
    r = post("build", spec=spec)
    assert not r["success"] and word in r["errors"][0]["message"]


def test_incomplete_filter_is_a_clear_422(post):
    r = post("build", status=422, spec={"filters": [{**col(E, "salary"), "operator": "BETWEEN", "values": [1]}]})
    assert r["detail"] == "BETWEEN needs a low and a high value"


@pytest.mark.parametrize("sql", [
    "INSERT INTO departments VALUES (9, 'X')", "UPDATE employees SET salary = 1", "DELETE FROM employees",
    "DROP TABLE employees", "ALTER TABLE employees ADD x int", "TRUNCATE employees", "CREATE TABLE x (a int)",
    "GRANT ALL ON employees TO PUBLIC", "SET statement_timeout = 0", "COPY employees TO '/tmp/x'",
    "SELECT * INTO copy FROM employees", "SELECT * FROM employees FOR UPDATE",
    "WITH gone AS (DELETE FROM employees RETURNING *) SELECT * FROM gone",
    "SELECT 1; DROP TABLE employees", "SELECT pg_sleep(5)", "SELECT * FROM pg_shadow",
    "SELECT * FROM pg_catalog.pg_user", "SELECT * FROM information_schema.tables",
    "SELECT pg_read_file('/etc/passwd')", "SELECT current_setting('data_directory')",
    "SELECT * FROM generate_series(1, 100000000)", "SELECT version()", "SELECT current_user",
    "WITH RECURSIVE n AS (SELECT 1 AS a UNION ALL SELECT a + 1 FROM n) SELECT * FROM n",
    "SELECT * FROM employees /* */ ; /**/ DELETE FROM employees",
])
def test_unsafe_statements_are_rejected(post, rows, sql):
    r = post("execute", query=sql)
    assert not r["success"] and r["errors"] and r["rows"] == []
    assert len(rows("SELECT * FROM employees")) == 7


@pytest.mark.parametrize("sql", ["DELETE FROM employees", "CREATE TABLE x (a int)", "SELECT * FROM pg_authid"])
def test_database_role_refuses_even_without_our_checks(sql):
    with get_engine().connect() as conn, pytest.raises(DBAPIError):
        conn.execute(text("SET TRANSACTION READ WRITE"))
        conn.execute(text(sql))


def test_row_limit_and_timeout(post, monkeypatch):
    big = "SELECT a.employee_id FROM " + ", ".join(f"employees {x}" for x in "abcd")
    r = post("execute", query=big)
    assert r["success"] and r["truncated"] and r["row_count"] == 200
    monkeypatch.setattr(get_settings(), "statement_timeout_ms", 150)
    slow = "SELECT COUNT(*) FROM " + ", ".join(f"employees t{x}" for x in range(12))
    assert post("execute", query=slow)["errors"][0]["code"] == "timeout"


def test_percent_sign_and_nulls_and_empty(rows):
    assert rows("SELECT employee_name FROM employees WHERE employee_name LIKE '%hul'") == [["Rahul"]]
    assert rows("SELECT department_id FROM employees WHERE employee_id = 105") == [[None]]
    assert rows("SELECT employee_name FROM employees WHERE salary > 999999") == []


def test_errors_hide_internals(post):
    r = post("execute", query="SELECT salary / 0 FROM employees")
    assert r["errors"][0]["code"] == "division_by_zero" and "Traceback" not in str(r)


def test_request_limits(client, post):
    post("analyze", status=422, query="x" * 5001)
    assert client.post("/api/sql/analyze", content=b"{" + b" " * 40_000).status_code == 413
    post("analyze", status=422, query="SELECT 1", dialect="oracle")


def test_ai_is_optional_and_needs_consent(post, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ai_enabled", False)
    post("generate", status=409, goal="people in IT", use_ai=True, ai_consent=True)
    monkeypatch.setattr(s, "ai_enabled", True)
    post("generate", status=400, goal="people in IT", use_ai=True)


def test_ai_drafts_go_through_the_same_checks(post, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_enabled", True)

    def reply(sql):
        monkeypatch.setattr(ai, "draft", lambda goal, schema: ai.Draft(
            sql=sql, explanation="x", assumptions=[], clarifying_question=None))
        return post("generate", goal="anything", use_ai=True, ai_consent=True)

    assert reply("SELECT employee_name FROM employees")["success"]
    for bad in ("DROP TABLE employees", "SELECT email FROM employees", "SELECT pg_sleep(9)"):
        r = reply(bad)
        assert not r["success"] and r["sql"] is None and r["errors"]


def test_ai_prompt_has_no_row_data(schema):
    sent = ai.describe(schema)
    assert "employees(" in sent and "Rahul" not in sent and "55000" not in sent


def test_builder_shows_columns_in_the_order_asked_for(post, rows):
    spec = {"columns": [col(D, "department_name")], "aggregates": [{"function": "AVG", "table": E, "column": "salary"}],
            "order_by": [{"column": col(D, "department_name"), "direction": "ASC"}], "limit": 1}
    assert rows(post("build", spec={**spec, "show_order": [1, 0]})["sql"]) == [[37500, "Finance"]]
    for ignored in ([], [0], [0, 0], [5, 1], [-1, 0]):
        assert rows(post("build", spec={**spec, "show_order": ignored})["sql"]) == [["Finance", 37500]]
