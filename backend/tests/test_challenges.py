import pytest

from app.challenges import CHALLENGES, mark
from app.schema_meta import get_schema


def check(id, sql):
    c = CHALLENGES[id]
    return mark(c, sql, get_schema(c.dataset))


@pytest.mark.parametrize("id", CHALLENGES)
def test_every_answer_passes_and_the_starter_does_not(id):
    c = CHALLENGES[id]
    assert check(id, c.answer).passed
    assert not check(id, get_schema(c.dataset).dataset.starter).passed


def test_any_correct_query_passes():
    assert check("co-3", "SELECT e.employee_name FROM employees e WHERE NOT e.department_id IS NOT NULL").passed
    assert check("co-1", "SELECT salary, employee_name FROM employees WHERE salary >= 40001").passed  # columns swapped
    assert check("co-5", "SELECT d.department_name, ROUND(AVG(e.salary), 2) FROM departments d "
                         "JOIN employees e USING (department_id) GROUP BY 1").passed
    assert check("sh-5", "SELECT product_name FROM products WHERE product_id NOT IN (SELECT product_id FROM orders)").passed


@pytest.mark.parametrize("id,sql,word", [
    ("co-2", "SELECT employee_name, salary FROM employees ORDER BY salary DESC", "too many"),
    ("co-2", "SELECT employee_name FROM employees ORDER BY salary DESC LIMIT 3", "2 columns"),
    ("sh-1", "SELECT product_name, price FROM products WHERE price < 1000 ORDER BY price DESC", "order"),
    ("co-1", "SELECT employee_name, salary FROM employees WHERE salary < 35000 OR salary = 55000", "values are different"),
    ("co-1", "SELECT employee_name FROM", "did not run"),
    ("co-1", "", "did not run"),
    ("co-1", "DROP TABLE employees", "did not run"),
    ("sh-3", "SELECT customer_name, 1 FROM customers", "too many"),
])
def test_wrong_answers_say_what_is_wrong(id, sql, word):
    r = check(id, sql)
    assert not r.passed and word in r.message


def test_answers_are_only_sent_when_asked_for(client):
    listed = client.get("/api/challenges", params={"schema": "shop"}).json()
    assert len(listed) == 6 and all("answer" not in c for c in listed)
    assert [c["level"] for c in listed] == ["Easy", "Easy", "Medium", "Medium", "Hard", "Hard"]
    assert client.get("/api/challenges/sh-1/answer").json()["sql"].startswith("SELECT")
    assert client.get("/api/challenges/nope/answer").status_code == 404
    r = client.post("/api/challenges/check", json={"challenge": "sh-1", "query": CHALLENGES["sh-1"].answer}).json()
    assert r["passed"] and r["result"]["row_count"] == 5
