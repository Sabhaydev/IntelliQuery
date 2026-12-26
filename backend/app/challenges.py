"""Practice tasks. An answer counts when it returns the right rows, however the query is written."""
from collections import Counter
from itertools import permutations
from typing import Literal

from pydantic import BaseModel

from .executor import execute
from .models import DatasetKey, ExecuteResponse
from .schema_meta import Schema


class Challenge(BaseModel):
    id: str
    dataset: DatasetKey
    title: str
    practises: str
    level: Literal["Easy", "Medium", "Hard"]
    task: str
    hints: list[str]
    answer: str
    ordered: bool = False


class CheckResponse(BaseModel):
    passed: bool
    message: str
    result: ExecuteResponse


def _c(id, dataset, level, title, practises, task, answer, *hints, ordered=False):
    return Challenge(id=id, dataset=dataset, title=title, practises=practises, level=level, task=task, answer=answer,
                     hints=list(hints), ordered=ordered)


CHALLENGES = {c.id: c for c in (
    _c("co-1", "sample", "Easy", "Above 40,000", "WHERE", "Show the name and salary of everyone who earns more than 40,000.",
       "SELECT employee_name, salary\nFROM employees\nWHERE salary > 40000;",
       "WHERE keeps only the rows that match a condition.", "Write numbers without a comma: 40000."),
    _c("co-2", "sample", "Easy", "Top three", "ORDER BY + LIMIT", "Show the names and salaries of the three best-paid employees, highest first.",
       "SELECT employee_name, salary\nFROM employees\nORDER BY salary DESC\nLIMIT 3;",
       "Sort first, then cut the list short.", "DESC puts the largest number at the top. LIMIT 3 keeps three rows.", ordered=True),
    _c("co-3", "sample", "Easy", "Nobody's team", "IS NULL", "Find the name of the employee who has no department.",
       "SELECT employee_name\nFROM employees\nWHERE department_id IS NULL;",
       "A missing value is called NULL.", "= NULL never matches anything. There is a special way to ask: IS NULL."),
    _c("co-4", "sample", "Medium", "Who works where", "JOIN", "Show each employee's name next to the name of their department. Leave out anyone without one.",
       "SELECT e.employee_name, d.department_name\nFROM employees e\nJOIN departments d ON e.department_id = d.department_id;",
       "The two names are in two tables, so you need a JOIN.", "Match the tables with ON e.department_id = d.department_id."),
    _c("co-5", "sample", "Medium", "Average by department", "GROUP BY + AVG", "Show each department's name and its average salary. Leave out departments with no employees.",
       "SELECT d.department_name, AVG(e.salary) AS average_salary\nFROM employees e\nJOIN departments d ON e.department_id = d.department_id\nGROUP BY d.department_name;",
       "Join the two tables first.", "GROUP BY the department name, and use AVG(salary) in SELECT."),
    _c("co-6", "sample", "Hard", "Better than average", "SUBQUERY", "Show the names of employees who earn more than the average salary of all employees.",
       "SELECT employee_name\nFROM employees\nWHERE salary > (SELECT AVG(salary) FROM employees);",
       "WHERE cannot use AVG directly, because it looks at one row at a time.",
       "Put a whole query in brackets after the > sign. It should return just the average."),
    _c("sh-1", "shop", "Easy", "Under 1,000", "WHERE + ORDER BY", "Show the name and price of products that cost less than 1,000, cheapest first.",
       "SELECT product_name, price\nFROM products\nWHERE price < 1000\nORDER BY price;",
       "Filter first with WHERE, then sort.", "ORDER BY sorts from low to high unless you say DESC.", ordered=True),
    _c("sh-2", "shop", "Easy", "Where customers live", "DISTINCT", "List every city that has a customer, once each. Leave out missing cities.",
       "SELECT DISTINCT city\nFROM customers\nWHERE city IS NOT NULL;",
       "DISTINCT removes repeated rows.", "One customer has no city. IS NOT NULL leaves that row out."),
    _c("sh-3", "shop", "Medium", "Orders per customer", "GROUP BY + COUNT", "Show each customer's name and how many orders they placed. Leave out customers with no orders.",
       "SELECT c.customer_name, COUNT(*) AS order_count\nFROM orders o\nJOIN customers c ON o.customer_id = c.customer_id\nGROUP BY c.customer_name;",
       "Orders only hold a customer_id, so join customers to get the name.", "GROUP BY the name, and COUNT(*) the rows in each group."),
    _c("sh-4", "shop", "Medium", "Big spenders", "HAVING", "Show the names and total spending of customers whose orders add up to more than 15,000.",
       "SELECT c.customer_name, SUM(o.amount) AS total_amount\nFROM orders o\nJOIN customers c ON o.customer_id = c.customer_id\nGROUP BY c.customer_name\nHAVING SUM(o.amount) > 15000;",
       "Add up amount for each customer with SUM and GROUP BY.", "WHERE runs before the groups exist. HAVING filters the groups afterwards."),
    _c("sh-5", "shop", "Hard", "Never sold", "LEFT JOIN + IS NULL", "Find the name of every product that has never been ordered.",
       "SELECT p.product_name\nFROM products p\nLEFT JOIN orders o ON p.product_id = o.product_id\nWHERE o.order_id IS NULL;",
       "An ordinary JOIN drops products with no orders. LEFT JOIN keeps them.",
       "Where no order matched, every orders column is NULL. Look for that."),
    _c("sh-6", "shop", "Hard", "Best in each category", "CORRELATED SUBQUERY", "Show the name, category and price of the most expensive product in each category.",
       "SELECT product_name, category, price\nFROM products p\nWHERE price = (SELECT MAX(p2.price) FROM products p2 WHERE p2.category = p.category);",
       "For each product, compare its price with the highest price in its own category.",
       "The query in brackets needs its own short name for products, such as p2, and WHERE p2.category = p.category."),
)}


def _rows(r: ExecuteResponse) -> list[tuple]:
    # 40000 and 40000.0 are the same answer, and so is an average rounded to two places
    return [tuple(round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) else v for v in row) for row in r.rows]


def mark(challenge: Challenge, sql: str, schema: Schema) -> CheckResponse:
    got, want = execute(sql, schema), execute(challenge.answer, schema)

    def say(message: str, passed: bool = False) -> CheckResponse:
        return CheckResponse(passed=passed, message=message, result=got)

    if not got.success:
        return say(f"The query did not run. {got.errors[0].message}")
    mine, theirs = _rows(got), _rows(want)
    if len(got.columns) != len(want.columns):
        n = len(want.columns)
        return say(f"The answer has {n} column{'s' if n > 1 else ''} ({', '.join(want.columns)}), and yours has {len(got.columns)}.")
    if len(mine) != len(theirs) or got.truncated:
        more = "too many" if len(mine) > len(theirs) else "too few"
        return say(f"Your query returns {len(mine)}{'+' if got.truncated else ''} rows, which is {more}. Look at the condition or the join again.")
    # the columns may come in any order
    turned = [[tuple(row[i] for i in order) for row in mine] for order in permutations(range(len(want.columns)))]
    if theirs in turned or not challenge.ordered and Counter(theirs) in map(Counter, turned):
        return say("Correct. Your query returns exactly the right rows.", True)
    if Counter(theirs) in map(Counter, turned):
        return say("The rows are right, but the order is not. Check ORDER BY.")
    return say("The number of rows is right, but some values are different. Check which columns you show and how you filter.")
