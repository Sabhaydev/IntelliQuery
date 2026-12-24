"""The core differentiator: suggestions tied to the goal, the query and the real schema."""
import pytest

IT_QUERY = ("SELECT e.employee_name\nFROM employees e\nJOIN departments d ON e.department_id = d.department_id\n"
            "WHERE d.department_name = 'IT';")


@pytest.mark.parametrize("goal,expected", [
    ("Show employee names of people who work in the IT department.", [["Amit"], ["Rahul"]]),
    ("Show employees earning more than 40,000, highest salary first.", [["Amit", 55000], ["Rahul", 45000]]),
    ("Show the average salary for each department, but only departments whose average is above 40,000.", [["IT", 50000]]),
    ("how many employees are in each department?", [["Finance", 2], ["HR", 2], ["IT", 2]]),
    ("employees without a department", [["Vikram"]]),
    ("departments with no employees", [["Marketing"]]),
    ("top 3 highest paid employees", [["Amit", 55000], ["Neha", 40000], ["Rahul", 45000]]),
    ("highest paid employee in HR", [["Sara", 38000]]),
    ("who earns the most", [["Amit", 55000]]),
    ("second highest salary", [["Rahul", 45000]]),
    ("names starting with R", [["Rahul"]]),
    ("employees in IT or HR", [["Amit"], ["Priya"], ["Rahul"], ["Sara"]]),
    ("people not in IT", [["Karan"], ["Neha"], ["Priya"], ["Sara"]]),
    ("employees with salary at least 40000", [["Amit", 55000], ["Neha", 40000], ["Rahul", 45000]]),
    ("employees with department id 1", [["Amit"], ["Rahul"]]),
    ("which department does Rahul work in", [["IT"]]),
    ("how many developers are there", [[1]]),
    ("how many different roles", [[4]]),
    ("total salary by department, highest first", [["Finance", 75000], ["HR", 73000], ["IT", 100000]]),
    ("average salary of employees earning more than 35k in each department", [["Finance", 40000], ["HR", 38000], ["IT", 50000]]),
    ("salry of employes in finance", [["Karan", 35000], ["Neha", 40000]]),
    ("which department has the highest average salary", [["IT", 50000]]),
    ("salary not above 40k", [["Karan", 35000], ["Neha", 40000], ["Priya", 35000], ["Sara", 38000], ["Vikram", 30000]]),
    ("employees who don't earn more than 35k", [["Karan", 35000], ["Priya", 35000], ["Vikram", 30000]]),
    ("people whose salary isn't below 45000", [["Amit", 55000], ["Rahul", 45000]]),
    ("salary less than or equal to 35000", [["Karan", 35000], ["Priya", 35000], ["Vikram", 30000]]),
    ("salary greater than or equal to 45000", [["Amit", 55000], ["Rahul", 45000]]),
    ("employees not in IT earning more than 38k", [["Neha", 40000]]),
    ("departments with more than one employee", [["Finance", 2], ["HR", 2], ["IT", 2]]),
    ("departments with two employees", [["Finance", 2], ["HR", 2], ["IT", 2]]),
    ("departments with fewer than two employees", [["Marketing", 0]]),
    ("show me the three lowest salaries", [["Karan", 35000], ["Priya", 35000], ["Vikram", 30000]]),
    ("employees in IT or HR earning 45000 or more", [["Amit", 55000], ["Rahul", 45000]]),
    ("highest paid person in each department", [["Amit", "IT", 55000], ["Neha", "Finance", 40000], ["Sara", "HR", 38000]]),
    ("lowest paid employee per department", [["Karan", "Finance", 35000], ["Priya", "HR", 35000], ["Rahul", "IT", 45000]]),
    ("highest paid person in each department except IT", [["Neha", "Finance", 40000], ["Sara", "HR", 38000]]),
    ("highest paid person in each role", [["Amit", "Senior Developer", 55000], ["Neha", "Analyst", 40000],
                                          ["Rahul", "Developer", 45000], ["Sara", "HR Executive", 38000]]),
    ("employees earning more than the average salary", [["Amit", 55000], ["Neha", 40000], ["Rahul", 45000]]),
    ("people paid less than average", [["Karan", 35000], ["Priya", 35000], ["Sara", 38000], ["Vikram", 30000]]),
    ("employees earning above their department average", [["Amit", 55000], ["Neha", 40000], ["Sara", 38000]]),
    ("how many people earn more than the average salary", [[3]]),
    ("employees who earn more than Priya", [["Amit", 55000], ["Neha", 40000], ["Rahul", 45000], ["Sara", 38000]]),
    ("employees earning more than Priya but less than Amit", [["Neha", 40000], ["Rahul", 45000], ["Sara", 38000]]),
    ("employees in IT earning more than Priya", [["Amit", 55000], ["Rahul", 45000]]),
    ("people who don't earn more than Sara", [["Karan", 35000], ["Priya", 35000], ["Vikram", 30000]]),
    ("employees with the same salary as Priya", [["Karan", 35000]]),
    ("names not starting with R", [["Amit"], ["Karan"], ["Neha"], ["Priya"], ["Sara"], ["Vikram"]]),
    ("employees except those in IT", [["Karan"], ["Neha"], ["Priya"], ["Sara"]]),
    ("highest salary in each department", [["Finance", 40000], ["HR", 38000], ["IT", 55000]]),
])
def test_goal_to_sql_returns_the_right_rows(post, rows, goal, expected):
    r = post("generate", goal=goal)
    assert r["success"] and r["source"] == "rules", r
    assert sorted(rows(r["sql"])) == expected


def test_pdf_scenarios_word_for_word(post):
    assert post("generate", goal="Show employee names of people who work in the IT department.")["sql"] == IT_QUERY
    assert post("generate", goal="Show employees earning more than 40,000, highest salary first.")["sql"] == (
        "SELECT employee_name, salary\nFROM employees\nWHERE salary > 40000\nORDER BY salary DESC;")
    assert post("generate", goal="Show the average salary for each department, but only departments whose average is above 40,000.")["sql"] == (
        "SELECT d.department_name, AVG(e.salary) AS average_salary\nFROM employees e\n"
        "JOIN departments d ON e.department_id = d.department_id\nGROUP BY d.department_name\n"
        "HAVING AVG(e.salary) > 40000\nORDER BY average_salary DESC;")


@pytest.mark.parametrize("goal,word", [
    ("show employee email and phone", "email"),
    ("employees in the sales department", "sales"),
    ("hello", "could not"),
    ("top 2 highest paid employees per department", "each group"),
    ("second highest salary in each department", "each group"),
    ("highest paid developer in each department", "other conditions"),
    ("employees earning more than Priya and Amit", "one person"),
    ("employees earning more than the average salary in HR", "which average"),
    ("departments with above average salary", "whole groups"),
    ("employees earning twice as much as Priya", "twice"),
    ("employees earning more than people in HR", "than"),
    ("salary not between 35000 and 45000", "not"),
    ("employees with salary over 40k or in HR", "“or”"),
    ("employees earning under 35k or over 50k", "“or”"),
])
def test_asks_instead_of_inventing(post, goal, word):
    r = post("generate", goal=goal)
    assert not r["success"] and r["needs_clarification"] and word in r["question"]
    a = post("analyze", query="SELECT employee_name FROM employees", user_goal=goal)
    assert a["goal"]["status"] == "needs_clarification" and a["suggestions"] == []


def test_it_the_word_is_not_it_the_department(post):
    r = post("generate", goal="show employee salary and sort it by salary")
    assert "department" not in r["sql"]


def test_core_suggestion(post):
    r = post("analyze", query="SELECT employee_name FROM employees;", user_goal="Show IT department employees")
    s = r["suggestions"][0]
    assert s["construct"] == "JOIN + WHERE" and s["category"] == "relevant" and s["action"] == "preview"
    assert "stored in the departments table" in s["why_for_this_query"]
    assert s["example"] == "JOIN departments d ON e.department_id = d.department_id\nWHERE d.department_name = 'IT'"
    assert s["revised_query"] == IT_QUERY
    assert s["expected_effect"] == "Only employees in the IT department are returned."


def test_no_over_suggesting(post):
    r = post("suggest", query="SELECT employee_name FROM employees;")
    names = [s["construct"] for s in r["suggestions"]]
    assert names == ["ORDER BY", "WHERE"] and {s["category"] for s in r["suggestions"]} == {"optional"}


def test_goal_already_met(post):
    r = post("analyze", query=IT_QUERY, user_goal="Show employee names in the IT department")
    assert r["goal"]["status"] == "satisfied"
    assert not [s for s in r["suggestions"] if s["category"] == "relevant"]


@pytest.mark.parametrize("goal", ["highest paid person in each department", "employees earning more than the average salary",
                                  "employees who earn more than Priya"])
def test_goal_is_met_after_using_the_subquery_suggestion(post, goal):
    s = post("suggest", query="SELECT employee_name FROM employees", user_goal=goal)["suggestions"][0]
    again = post("analyze", query=s["revised_query"], user_goal=goal)
    assert again["goal"]["status"] == "satisfied"
    assert not [x for x in again["suggestions"] if x["category"] == "relevant"]


def test_multi_part_goal_offers_everything_and_each_part(post, rows):
    r = post("suggest", query="SELECT employee_name FROM employees", user_goal="employees earning more than 40k in IT, highest salary first")
    assert [s["construct"] for s in r["suggestions"]] == ["JOIN + WHERE + ORDER BY", "WHERE", "JOIN + WHERE", "ORDER BY"]
    assert rows(r["suggestions"][0]["revised_query"]) == [["Amit"], ["Rahul"]]


@pytest.mark.parametrize("goal,expected", [
    ("employees and their department earning more than the average", [["Amit", "IT"], ["Neha", "Finance"], ["Rahul", "IT"]]),
    ("employees and their department earning above their department average", [["Amit", "IT"], ["Neha", "Finance"], ["Sara", "HR"]]),
    ("highest paid person in each department", [["Amit", "IT"], ["Neha", "Finance"], ["Sara", "HR"]]),
])
def test_subquery_added_to_an_existing_query(post, rows, goal, expected):
    s = post("suggest", query="SELECT employee_name FROM employees", user_goal=goal)["suggestions"][0]
    assert sorted(r[:2] for r in rows(s["revised_query"])) == expected
    assert "cannot explain" not in s["expected_effect"]


QUERIES = ["", "SELECT employee_name FROM employees", "SELECT * FROM employees e WHERE e.salary > 30000",
           "SELECT department_name FROM departments", "SELECT role_name FROM job_roles ORDER BY role_name",
           "SELECT department_id, COUNT(*) FROM employees GROUP BY department_id"]
GOALS = [None, "people in HR", "average salary per department above 38000", "top 2 highest paid employees",
         "employee names with their roles", "departments with no employees", "list unique roles", "names containing a",
         "highest paid person in each department", "highest paid person in each role", "people in IT earning more than Priya",
         "employees and their department earning above their department average"]


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("query", QUERIES)
def test_every_suggestion_is_complete_and_runs(post, query, goal):
    for s in post("suggest", query=query, user_goal=goal)["suggestions"]:
        assert all(s[k] for k in ("construct", "why_for_this_query", "when_to_use", "example", "revised_query", "expected_effect"))
        r = post("execute", query=s["revised_query"])
        assert r["success"], (s["revised_query"], r["errors"])


@pytest.mark.parametrize("sql,result", [
    ("SELECT employee_name FORM employees", 7),
    ("SELECT employee_name, FROM employees", 7),
    ("SELECT employee_name FROM employees ORDER salary", 7),
    ("SELECT employee_name FROM employees WHERE salary >;", 2),
    ("SELECT employee_name FROM employees e JOIN departments d", 6),
    ("SELECT employee_name FROM employees WHERE department_name = 'IT'", 2),
    ("SELECT employee_name, department FROM employees", 6),
    ("SELECT employee_name FROM employees WHERE employee_name = Rahul", 1),
    ("SELECT employee_name FROM employees WHERE department_id = NULL", 1),
    ("SELECT department_id FROM employees WHERE AVG(salary) > 40000", 1),
    ("SELECT department_id, AVG(salary) FROM employees", 4),
    ("SELECT department_id FROM departments WHERE department_name = 'it'", 1),
    ("SELECT employee_nme FROM employees", 7),
])
def test_required_fixes_really_fix(post, rows, sql, result):
    fix = post("suggest", query=sql)["suggestions"][0]
    assert fix["category"] == "required"
    assert len(rows(fix["revised_query"])) == result
