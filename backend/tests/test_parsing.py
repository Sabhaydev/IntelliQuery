import pytest


def codes(r):
    return [e["code"] for e in r["errors"]]


def test_simple_query(post):
    r = post("analyze", query="SELECT employee_name FROM employees;", dialect="postgres", schema="sample")
    assert r["success"] and r["detected"] == ["SELECT", "FROM"]
    assert r["tables"] == ["employees"] and r["columns"] == ["employee_name"]


@pytest.mark.parametrize("sql,expected", [
    ("SELECT DISTINCT role_name FROM job_roles", "DISTINCT"),
    ("SELECT employee_name FROM employees WHERE salary > 1 AND salary < 9", "AND"),
    ("SELECT employee_name FROM employees WHERE salary = 1 OR salary = 9", "OR"),
    ("SELECT employee_name FROM employees WHERE department_id IN (1, 2)", "IN"),
    ("SELECT employee_name FROM employees WHERE salary BETWEEN 1 AND 9", "BETWEEN"),
    ("SELECT employee_name FROM employees WHERE employee_name LIKE 'R%'", "LIKE"),
    ("SELECT employee_name FROM employees WHERE department_id IS NOT NULL", "IS NULL"),
    ("SELECT employee_name FROM employees ORDER BY salary LIMIT 2 OFFSET 1", "OFFSET"),
    ("SELECT COUNT(*) FROM employees", "COUNT"),
    ("SELECT MIN(salary) FROM employees", "MIN"),
    ("SELECT e.employee_name FROM employees e LEFT JOIN departments d ON e.department_id = d.department_id", "LEFT JOIN"),
    ("SELECT e.employee_name FROM employees e RIGHT JOIN departments d ON e.department_id = d.department_id", "RIGHT JOIN"),
    ("SELECT e.employee_name FROM employees e FULL OUTER JOIN departments d ON e.department_id = d.department_id", "FULL OUTER JOIN"),
    ("SELECT e.employee_name FROM employees e INNER JOIN departments d ON e.department_id = d.department_id", "INNER JOIN"),
])
def test_supported_constructs(post, sql, expected):
    r = post("analyze", query=sql)
    assert r["success"], r["errors"]
    assert expected in r["detected"]


def test_operators_are_not_clauses_and_between_and_is_not_and(post):
    r = post("analyze", query="SELECT employee_name FROM employees WHERE salary BETWEEN 1 AND 9 OR salary IN (3)")
    kinds = {c["name"]: c["category"] for c in r["constructs"]}
    assert kinds["OR"] == kinds["IN"] == kinds["BETWEEN"] == "operator"
    assert kinds["WHERE"] == "clause" and "AND" not in kinds


def test_positions_point_into_the_text(post):
    sql = "SELECT employee_name\nFROM employees\nWHERE salary > 40000;"
    for c in post("analyze", query=sql)["constructs"]:
        assert sql[c["start"]:c["end"]] == c["text"]


def test_incomplete_condition_from_the_spec(post):
    r = post("analyze", query="SELECT employee_name\nFROM employees\nWHERE salary >;")
    e = r["errors"][0]
    assert e["message"].startswith("The WHERE condition is incomplete. The comparison operator > needs a value on its right side.")
    assert "salary > 40000" in e["hint"] and (e["line"], e["column"]) == (3, 14)


@pytest.mark.parametrize("sql,code", [
    ("SELCT employee_name FROM employees", "misspelled_keyword"),
    ("SELECT employee_name FORM employees", "misspelled_keyword"),
    ("SELECT employee_name FROM employees WEHRE salary > 4", "misspelled_keyword"),
    ("SELECT employee_name, FROM employees", "trailing_comma"),
    ("SELECT employee_name FROM employees ORDER salary", "missing_by"),
    ("SELECT employee_name FROM employees WHERE", "incomplete_clause"),
    ("SELECT employee_name FROM employees WHERE salary BETWEEN 3", "incomplete_between"),
    ("SELECT employee_name FROM employees WHERE (salary > 3", "unbalanced_parentheses"),
    ("SELECT employee_name FROM employees WHERE employee_name = 'IT", "unclosed_quote"),
    ("SELECT employee_name FROM employees ORDER BY salary WHERE salary > 1", "clause_order"),
    ("SELECT employee_name FROM employees e JOIN departments d", "missing_join_condition"),
    ("SELECT 1; SELECT 2", "multiple_statements"),
    ("hello there", "not_sql"),
    ("DROP TABLE employees", "not_select"),
])
def test_mistakes_get_specific_feedback(post, sql, code):
    r = post("analyze", query=sql)
    assert not r["success"] and code in codes(r)


@pytest.mark.parametrize("sql,code,hint", [
    ("SELECT employee_nme FROM employees", "unknown_column", "employee_name"),
    ("SELECT employee_name FROM employes", "unknown_table", "employees"),
    ("SELECT department_name FROM employees", "column_elsewhere", "departments"),
    ("SELECT employee_name FROM employees WHERE employee_name = Rahul", "unquoted_value", "'Rahul'"),
    ('SELECT employee_name FROM employees WHERE employee_name = "Rahul"', "quoted_value", "'Rahul'"),
    ("SELECT employees.salary FROM employees e", "unknown_alias", "e.salary"),
    ("SELECT department_id FROM employees e JOIN departments d ON e.department_id = d.department_id", "ambiguous_column", "e.department_id"),
    ("SELECT employee_name FROM employees WHERE AVG(salary) > 1", "aggregate_in_where", "HAVING"),
    ("SELECT employee_name, AVG(salary) FROM employees", "ungrouped_column", "GROUP BY"),
    ("SELECT employee_name FROM employees WHERE salary > 'lots'", "type_mismatch", "number"),
])
def test_schema_checks(post, sql, code, hint):
    r = post("analyze", query=sql)
    found = [e for e in r["errors"] if e["code"] == code]
    assert found and hint in found[0]["hint"]


@pytest.mark.parametrize("sql", [
    "SELECT department_id, AVG(salary) AS a FROM employees GROUP BY department_id ORDER BY a",
    "SELECT department_id AS d, COUNT(*) FROM employees GROUP BY d",
    "SELECT department_id, COUNT(*) FROM employees GROUP BY 1",
    "SELECT employee_id, employee_name, COUNT(*) FROM employees GROUP BY employee_id",
    "select EMPLOYEE_NAME from EMPLOYEES",
    "SELECT employee_name FROM employees -- a comment\nWHERE salary > 1",
])
def test_valid_queries_are_not_flagged(post, rows, sql):
    assert post("analyze", query=sql)["errors"] == []
    assert rows(sql)


def test_unsupported_syntax_is_reported_honestly(post):
    sql = "SELECT employee_name FROM employees WHERE department_id IN (SELECT department_id FROM departments)"
    assert post("analyze", query=sql)["unsupported"] == ["subquery"]
    r = post("explain", query=sql)
    assert "cannot explain" in r["summary"] and r["breakdown"] == []


def test_a_simple_subquery_is_summarised(post):
    sql = "SELECT employee_name FROM employees WHERE salary > (SELECT AVG(salary) FROM employees)"
    assert post("analyze", query=sql)["unsupported"] == ["subquery"]
    assert "earning more than the average salary" in post("explain", query=sql)["summary"]


def test_explain_matches_the_spec(post):
    r = post("explain", query="SELECT employee_name\nFROM employees\nWHERE salary > 40000\nORDER BY salary DESC;")
    assert r["summary"] == (
        "This query retrieves employee names for employees earning more than 40,000. "
        "It then sorts those employees by salary, from highest to lowest.")
    assert [b["construct"]["name"] for b in r["breakdown"]] == ["SELECT", "FROM", "WHERE", "ORDER BY"]
    for b in r["breakdown"]:
        assert all(b["card"][k] for k in ("meaning", "why", "when", "syntax", "example", "mistakes", "result_impact"))


def test_every_learning_card_example_runs(client, rows):
    cards = client.get("/api/clauses").json()
    assert len(cards) == 25
    for c in cards:
        rows(c["example"])
    assert client.get("/api/clauses/group-by").json()["name"] == "GROUP BY"
    assert client.get("/api/clauses/nonsense").status_code == 404


def test_format(post):
    r = post("format", query="select employee_name from employees where salary>1 and salary<9 order by salary desc")
    assert r["sql"] == "SELECT employee_name\nFROM employees\nWHERE salary > 1\n  AND salary < 9\nORDER BY salary DESC;"


def test_schema_endpoints(client):
    assert [t["name"] for t in client.get("/api/schema/tables").json()] == ["employees", "departments", "job_roles"]
    cols = client.get("/api/schema/tables/employees/columns").json()
    assert [c["name"] for c in cols] == ["employee_id", "employee_name", "department_id", "salary"]
    assert cols[2]["references"] == {"table": "departments", "column": "department_id"}
    assert client.get("/api/schema/tables/nope/columns").status_code == 404
