"""The second sample database: questions, joins that repeat rows, and keeping the two databases apart."""
import pytest


@pytest.fixture(scope="module")
def shop(post):
    def call(path, **body):
        return post(path, schema="shop", **body)
    return call


@pytest.fixture(scope="module")
def ask(shop):
    """The rows a question ends up with, and the SQL behind them."""
    def call(goal):
        r = shop("generate", goal=goal)
        assert r["success"], r
        got = shop("execute", query=r["sql"])
        assert got["success"], got
        return got["rows"], r["sql"]
    return call


def names(rows):
    return sorted(r[0] for r in rows)


@pytest.mark.parametrize("goal,expected", [
    ("Total sales by city, highest first", [["Bengaluru", 43110], ["Mumbai", 38570], ["Delhi", 25150], ["Pune", 11790], [None, 2500]]),
    ("Top 3 customers by spending", [["Isha", 28150], ["Asha", 18460], ["Divya", 18340]]),
    ("Products never ordered", [["Wall Clock"]]),
    ("customers who have never ordered", [["Varun"]]),
    ("best selling product", [["Notebook", 26]]),
    ("which city has the most customers", [["Mumbai", 3]]),
    ("cheapest product", [["Notebook", 120]]),
    ("second most expensive product", [["Headphones", 2500]]),
    ("how much did Asha spend", [[18460]]),
    ("total revenue not cancelled", [[108410]]),
    ("products out of stock", [["Wall Clock", 0]]),
    ("customers without a city", [["Leela"]]),
    ("customers who spent more than 20000", [["Isha", 28150]]),
])
def test_shop_questions(ask, goal, expected):
    assert ask(goal)[0] == expected


def test_best_in_a_group_kept_in_the_same_table(ask):
    rows, _ = ask("Most expensive product in each category")
    assert sorted(rows) == [["Desk Lamp", "Home", 1250], ["Fountain Pen", "Stationery", 650],
                            ["Kettle", "Kitchen", 1400], ["Webcam", "Electronics", 3200]]


def test_people_are_not_listed_or_counted_once_per_order(ask):
    rows, sql = ask("customers in Mumbai who ordered Headphones")
    assert names(rows) == ["Asha", "Divya"] and "DISTINCT" in sql
    rows, sql = ask("how many customers ordered Headphones")
    assert rows == [[4]] and "COUNT(DISTINCT" in sql


def test_every_grouping_is_kept(ask):
    rows, sql = ask("sales by category and city")
    assert "GROUP BY p.category, c.city" in sql and sum(r[2] for r in rows) == 121120


@pytest.mark.parametrize("goal,word", [
    ("average price by city", "more than once"),
    ("customers who ordered Headphones and Keyboard", "either one"),
    ("highest spending customer in each city", "highest total"),
    ("customers who spent more than Asha", "not sure"),
    ("top customers", "top"),
    ("orders in March", "March"),
])
def test_shop_asks_instead_of_guessing(shop, goal, word):
    r = shop("generate", goal=goal)
    assert not r["success"] and word in r["question"]


def test_shop_examples_all_work(client, shop):
    for d in client.get("/api/datasets").json()[:2]:  # the built-in ones, not uploads another test run may be changing
        for goal in d["examples"] + [d["placeholder"].removeprefix("For example: ")]:
            r = client.post("/api/sql/generate", json={"goal": goal, "schema": d["key"]}).json()
            assert r["success"], (goal, r)
        assert client.post("/api/sql/execute", json={"query": d["starter"], "schema": d["key"]}).json()["success"]


def test_a_goal_about_other_tables_starts_afresh(shop):
    base = "SELECT product_name, price FROM products"
    s = shop("suggest", query=base, user_goal="how many customers")["suggestions"][0]
    assert s["revised_query"] == "SELECT COUNT(*) AS customer_count\nFROM customers;"
    again = shop("analyze", query=s["revised_query"], user_goal="how many customers")
    assert again["goal"]["status"] == "satisfied"


def test_the_databases_stay_apart(shop, post):
    assert not post("execute", query="SELECT * FROM customers")["success"]
    for sql in ("SELECT * FROM employees", "SELECT * FROM public.employees", "SELECT * FROM shop.customers; SELECT 1",
                "DELETE FROM orders", "SELECT * FROM pg_catalog.pg_user"):
        assert not shop("execute", query=sql)["success"], sql
    assert shop("execute", query="SELECT * FROM shop.customers")["row_count"] == 12
    assert not post("execute", query="SELECT * FROM shop.customers")["success"]


def test_shop_help_uses_shop_words(shop):
    for sql in ("SELECT", "SELECT price FROM", "SELECT city FROM customers WHERE", "SELECT city FROM customers WHERE city =",
                "SELECT product_name FROM products WHERE price >", "SELECT * ", "SELECT city FROM customers ORDER BY"):
        r = shop("analyze", query=sql)
        text = str(r["errors"]) + str(r["suggestions"])
        assert not any(w in text for w in ("employee", "salary", "department", "40000", "'IT'")), (sql, text)
