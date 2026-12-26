import pytest

from app.challenges import CHALLENGES
from app.executor import execute
from app.schema_meta import get_schema
from app.steps import steps


@pytest.fixture
def walk(schema):
    return lambda sql: steps(sql, schema).steps


def kept(step):
    return [r for i, r in enumerate(step.rows) if step.keep is None or step.keep[i]]


@pytest.mark.parametrize("id", CHALLENGES)
def test_the_last_step_is_what_run_returns(id):
    c = CHALLENGES[id]
    s = get_schema(c.dataset)
    last, real = steps(c.answer, s).steps[-1], execute(c.answer, s)
    assert last.problem is None and last.columns == real.columns and kept(last) == real.rows


def test_every_clause_has_its_own_table(walk):
    found = walk("SELECT d.department_name AS dept, AVG(e.salary) FROM employees e JOIN departments d USING (department_id) "
                 "GROUP BY dept HAVING AVG(e.salary) > 37000 ORDER BY 2 DESC LIMIT 1")
    assert [(s.name, s.row_count) for s in found] == [
        ("FROM", 7), ("JOIN", 6), ("GROUP BY", 3), ("HAVING", 2), ("SELECT", 2), ("ORDER BY", 2), ("LIMIT", 1)]
    assert kept(found[-1]) == [["IT", 50000]] and "rows_in_group" in found[2].columns


def test_where_marks_the_rows_that_go(walk):
    step = walk("SELECT employee_name FROM employees WHERE department_id <> 1 -- not IT")[1]
    assert step.row_count == 4 and step.keep.count(False) == 3  # the row without a department goes too
    assert "iq_keep" not in step.columns and len(step.rows[0]) == len(step.columns) == 4


@pytest.mark.parametrize("sql,names,words", [
    ("SELECT employee_name FROM", ["FROM"], "FROM needs a table"),
    ("SELECT employee_name FROM employees WHERE", ["FROM", "WHERE"], "WHERE needs a condition"),
    ("SELECT employee_name FROM employees WHERE sal", ["FROM", "WHERE"], "salary"),
    ("SELECT employee_name FROM employees WHERE salary >", ["FROM", "WHERE"], "incomplete"),
    ("SELECT employee_name FROM employees WHERE employee_name = 'Ra", ["FROM", "WHERE"], "quote"),
    ("SELECT employee_name, FROM employees", ["FROM", "SELECT"], "comma"),
    ("SELECT * FROM employees e JOIN departments d ON", ["FROM", "JOIN"], "ON needs"),
    ("SELECT department_id FROM employees GROUP BY", ["FROM", "GROUP BY"], "GROUP BY needs"),
    ("SELECT department_id FROM employees GROUP BY 1 HAVING", ["FROM", "GROUP BY", "HAVING"], "HAVING needs"),
    ("SELECT employee_name FROM employees LIMIT", ["FROM", "SELECT", "LIMIT"], "LIMIT needs"),
])
def test_a_half_typed_clause_keeps_the_steps_before_it(walk, sql, names, words):
    found = walk(sql)
    assert [s.name for s in found] == names and words in found[-1].problem
    assert not any(s.problem for s in found[:-1])


@pytest.mark.parametrize("sql", [
    "SELECT * FROM pg_user", "SELECT * FROM employees WHERE pg_sleep(9) IS NULL",
    "SELECT * FROM employees WHERE 1=1) , (SELECT 1", "SELECT * FROM employees; DROP TABLE employees",
    "DELETE FROM employees", "SELECT * FROM employees WHERE salary IN (SELECT 1 FROM pg_user)",
])
def test_the_same_rules_as_run_apply(schema, sql):
    r = steps(sql, schema)
    assert r.message or r.steps[-1].problem


@pytest.mark.parametrize("sql", ["", "SEL", "SELECT", "SELECT employee_name", "SELECT 1 UNION SELECT 2", "WITH a AS (SELECT 1) SELECT * FROM a"])
def test_other_text_gets_advice(schema, sql):
    r = steps(sql, schema)
    assert r.message and not r.steps


def test_long_tables_do_not_claim_a_count(monkeypatch, schema):
    from app import executor
    monkeypatch.setattr(executor.get_settings(), "row_limit", 5)
    found = steps("SELECT department_id, COUNT(*) FROM employees GROUP BY department_id", schema).steps
    assert found[0].more and "first 5" in found[0].note and found[1].note.startswith("The rows fall into 4 groups")


def test_steps_over_the_api(post):
    assert [s["name"] for s in post("steps", query="SELECT * FROM employees")["steps"]] == ["FROM", "SELECT"]
