"""Uploading tables, connecting a database, and using both with the rest of the app."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from app import own_data
from app.config import get_settings
from app.csv_table import BadFile, read_csv
from app.db import get_engine
from app.schema_meta import forget, get_schema

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def upload(client, name, data, status=201, **params):
    data = data.encode() if isinstance(data, str) else data
    r = client.post("/api/data/tables", params={"name": name, **params}, content=data, headers={"Content-Type": "text/csv"})
    assert r.status_code == status, r.text
    return r.json()


@pytest.fixture
def empty(client):
    def wipe():
        for t in own_data.table_names():
            own_data.remove(t)
        forget("mine")
    assert get_settings().uploads_schema == "mydata_test"
    wipe()
    yield
    wipe()


@pytest.fixture
def school(client, empty):
    # marks first: the link must be found whichever file comes first
    upload(client, "marks", (EXAMPLES / "marks.csv").read_bytes())
    upload(client, "students", (EXAMPLES / "students.csv").read_bytes())


# ---------------------------------------------------------------- reading files
def columns(text, name="t"):
    return {c.name: (c.type, c.values) for c in read_csv(text if isinstance(text, bytes) else text.encode(), name).columns}


@pytest.mark.parametrize("cells,expected", [
    (["1", "", "-3"], ("bigint", [1, None, -3])),
    (["1.50", "2"], ("numeric", [Decimal("1.50"), Decimal("2")])),
    (['"40,000"', '"1,20,000"'], ("bigint", [40000, 120000])),
    (["00123", "456"], ("text", ["00123", "456"])),  # a postcode keeps its zeros
    (["2026-01-31", ""], ("date", [date(2026, 1, 31), None])),
    (["31/01/2026", "02/03/2026"], ("date", [date(2026, 1, 31), date(2026, 3, 2)])),
    (["01/31/2026", "02/03/2026"], ("date", [date(2026, 1, 31), date(2026, 2, 3)])),
    (["01/02/2026", "03/04/2026"], ("text", ["01/02/2026", "03/04/2026"])),  # unclear, so not guessed
    (["2026-02-30"], ("text", ["2026-02-30"])),
    (["12", "n/a"], ("text", ["12", "n/a"])),
    (["1234567890123456789012"], ("text", ["1234567890123456789012"])),
])
def test_types(cells, expected):
    text = "x,keep\n" + "\n".join(f"{c},y" for c in cells)
    assert columns(text)["x"] == expected


def test_unclear_dates_are_explained():
    assert any("day/month" in n for n in read_csv(b"d\n01/02/2026\n", "t").notes)


@pytest.mark.parametrize("data", ["a;b\n1;x", "a\tb\n1\tx", "\ufeffa,b\r\n1,x\r\n\r\n", "a|b\n1|x", "a,b,,\n1,x,,"])
def test_separators_and_spreadsheet_leftovers(data):
    assert columns(data) == {"a": ("bigint", [1]), "b": ("text", ["x"])}


def test_encodings():
    assert columns("a\nनमस्ते".encode())["a"][1] == ["नमस्ते"]
    assert columns("a\ncafé".encode("cp1252"))["a"][1] == ["café"]
    assert columns("a\ncafé".encode("utf-16"))["a"][1] == ["café"]


def test_names_are_made_safe():
    t = read_csv(b"Order,First Name,first-name,2024,,date,user\n1,a,b,c,d,2026-01-01,f", "order")
    assert t.name == "orders"
    assert [c.name for c in t.columns] == ["order_value", "first_name", "first_name_2", "column_2024", "column_5", "date", "user_value"]
    assert read_csv(b'"x""; DROP TABLE employees; --"\n1', "a'b").columns[0].name == "x_drop_table_employees"


@pytest.mark.parametrize("data,words", [
    (b"", "empty"), (b"a,b\n", "no rows"), (b"1,2\n3,4", "column names"), (b"a,b\n1,2,3", "Line 2"),
    (b"PK\x03\x04rest", "Excel"), (b"a\n1\x002", "text file"), (b'a,b\n"open,1', "quote"),
    (",".join(f"c{i}" for i in range(61)).encode() + b"\n1", "limit is 60"),
])
def test_bad_files_are_explained(data, words):
    with pytest.raises(BadFile, match=words):
        read_csv(data, "t")


# ---------------------------------------------------------------- uploading and asking
def test_nothing_added_yet(client, empty):
    assert "mine" not in [d["key"] for d in client.get("/api/datasets").json()]
    assert client.get("/api/schema/tables", params={"schema": "mine"}).status_code == 404
    assert client.get("/api/data").json() == {"tables": [], "connection": {
        "configured": False, "ok": False, "title": None, "message": None, "left_out": []}}


def test_tables_are_linked_and_listed(client, school):
    tables = {t["name"]: t for t in client.get("/api/data").json()["tables"]}
    assert tables["marks"]["row_count"] == 10 and tables["students"]["row_count"] == 6
    link = next(c for c in tables["marks"]["columns"] if c["name"] == "student_id")
    assert link["references"] == {"table": "students", "column": "student_id"}


@pytest.mark.parametrize("goal,expected", [
    ("Average score for each class name", [["Class A", 84], ["Class B", 76.75], ["Class C", 58]]),
    ("students in Mumbai", [["Aarav"], ["Ishaan"]]),
    ("students with no marks", [["Zoya"]]),
    ("how many students", [[6]]),
    ("highest score in each subject", [["Maths", 95], ["Science", 92]]),
    ("students who scored more than 80 in Maths", [["Aarav", 88], ["Saanvi", 95]]),
    ("students without a city", [["Zoya"]]),
])
def test_questions_about_uploaded_tables(post, school, goal, expected):
    r = post("generate", schema="mine", goal=goal)
    assert r["success"], r
    got = post("execute", schema="mine", query=r["sql"])
    assert got["success"], got
    assert sorted(got["rows"]) == expected, r["sql"]


SETS = {
    "school": None,
    "one table": {"expenses": "date,category,amount\n2026-01-01,Food,250.50\n2026-01-02,Travel,900\n2026-01-03,Food,120"},
    "no numbers": {"contacts": "name,city\nAsha,Pune\nRavi,Delhi"},
    "only numbers": {"readings": "a,b\n1,2\n3,4"},
    "only dates": {"holidays": "day\n2026-01-26\n2026-08-15"},
    "not linked": {"books": "id,title,price\n1,Sea,200\n2,Sky,350", "pets": "id,name,age\n1,Rex,3\n2,Mia,5"},
    "awkward names": {"Order": "id,User,Group,Select,Count,Name\n1,a,b,c,4,d", "class": "id,Order Id,Value,Table\n1,1,10,x\n2,9,12,y"},
}


@pytest.mark.parametrize("name", SETS)
def test_every_panel_works_with_any_tables(client, post, empty, name):
    for table, text in (SETS[name] or {p.stem: p.read_text() for p in EXAMPLES.glob("*.csv")}).items():
        upload(client, table, text)
    d = next(x for x in client.get("/api/datasets").json() if x["key"] == "mine")
    assert d["examples"] and post("execute", schema="mine", query=d["starter"])["success"]
    for goal in d["examples"]:
        for query in ("", d["starter"]):
            r = post("analyze", schema="mine", query=query, user_goal=goal)
            assert r["goal"]["status"] != "needs_clarification", (goal, r["goal"])
            for s in r["suggestions"]:
                assert post("execute", schema="mine", query=s["revised_query"])["success"], s
    for goal in ("highest paid", "how many", "average", "top 3", "more than 5", "sort by name", "everything", "zebra", "not"):
        post("analyze", schema="mine", query="", user_goal=goal)  # a question back is fine, a crash is not
        post("generate", schema="mine", goal=goal)
    for query in ("SELECT", "SELECT * FROM", "SELECT * FROM t WHERE x >", "SELECT nope FROM employees"):
        assert post("analyze", schema="mine", query=query)["errors"]


@pytest.mark.parametrize("goal", ["biggest expense", "total food expenses", "latest expenses"])
def test_it_asks_instead_of_dropping_a_word(client, post, empty, goal):
    upload(client, "expenses", SETS["one table"]["expenses"])
    r = post("generate", schema="mine", goal=goal)
    assert not r["success"] and r["question"]


def test_a_broken_link_is_still_a_link(client, post, empty):
    upload(client, "teams", "id,name\n1,Red\n2,Blue")
    upload(client, "players", "id,name,team_id\n1,Asha,1\n2,Ravi,99")
    r = post("build", schema="mine", base_query="SELECT name FROM players", spec={"joins": [{"table": "teams", "type": "LEFT"}]})
    assert "p.team_id = t.id" in r["sql"]
    assert post("execute", schema="mine", query=r["sql"])["row_count"] == 2


def test_replacing_needs_a_yes(client, post, school):
    assert "already have" in upload(client, "Marks", "mark_id,score\n1,5", 409)["detail"]
    assert post("execute", schema="mine", query="SELECT * FROM marks")["row_count"] == 10
    upload(client, "Marks", "mark_id,score\n1,5", replace=True)
    assert post("execute", schema="mine", query="SELECT * FROM marks")["rows"] == [[1, 5]]


def test_a_failed_replacement_keeps_the_old_table(client, post, school, monkeypatch):
    def fail(cur):
        raise RuntimeError
    monkeypatch.setattr(own_data, "_link", fail)
    with pytest.raises(RuntimeError):
        own_data.save(read_csv(b"mark_id\n1", "marks"), True)
    assert post("execute", schema="mine", query="SELECT * FROM marks")["row_count"] == 10


def test_removing(client, school):
    assert client.delete("/api/data/tables/students").status_code == 204
    assert client.delete("/api/data/tables/students").status_code == 404
    assert client.delete("/api/data/tables/employees").status_code == 404
    assert [t["name"] for t in client.get("/api/data").json()["tables"]] == ["marks"]


def test_long_columns_do_not_cause_false_warnings(client, post, empty):
    upload(client, "people", "id,name\n" + "\n".join(f"{i},P{i:05}" for i in range(3000)))
    assert post("analyze", schema="mine", query="SELECT * FROM people WHERE name = 'P02999'")["warnings"] == []


# ---------------------------------------------------------------- safety
def test_uploads_must_say_they_are_csv(client, empty):
    r = client.post("/api/data/tables", params={"name": "x"}, content=b"a\n1", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415
    assert client.post("/api/data/tables", params={"name": "x"}, content=b"a" * 5_000_001,
                       headers={"Content-Type": "text/csv"}).status_code == 413


def test_databases_stay_apart_and_read_only(post, school):
    assert not post("execute", schema="mine", query="SELECT * FROM employees")["success"]
    assert not post("execute", schema="sample", query="SELECT * FROM marks")["success"]
    assert not post("execute", schema="mine", query="DELETE FROM marks")["success"]


@pytest.mark.parametrize("statement", [
    "SELECT * FROM public.employees", "DROP TABLE public.employees", "CREATE TABLE public.x (a int)",
    "CREATE SCHEMA other", "CREATE ROLE x", "SELECT * FROM shop.orders"])
def test_the_loader_role_is_confined(statement):
    with own_data._loader() as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(statement)


def test_the_reader_role_cannot_write_uploads(school):
    with get_engine().connect() as conn, pytest.raises(Exception, match="read-only|permission denied"):
        conn.exec_driver_sql("DELETE FROM mydata_test.marks")


# ---------------------------------------------------------------- a database of your own
@pytest.fixture
def connect(monkeypatch):
    def use(url, home="public"):
        monkeypatch.setattr(get_settings(), "my_database_url", url)
        monkeypatch.setattr(get_settings(), "my_database_schema", home)
        get_engine.cache_clear()
        forget("connected")
    yield use
    get_engine.cache_clear()
    forget("connected")


def test_connecting_a_database(client, post, connect):
    connect(get_settings().database_url.replace("+psycopg", ""), "shop")
    state = client.get("/api/data").json()["connection"]
    assert state["ok"] and state["title"] == "intelliquery (your database)"
    r = post("generate", schema="connected", goal="How many customers")
    assert post("execute", schema="connected", query=r["sql"])["rows"] == [[12]]
    assert not post("execute", schema="connected", query="DELETE FROM orders")["success"]
    assert {"customers", "orders"} <= set(get_schema("connected").tables)


@pytest.mark.parametrize("url,words", [
    ("mysql://me:secret9@localhost/x", "Only PostgreSQL"), ("not a url secret9", "could not be read"),
    ("postgresql://me:secret9@127.0.0.1:1/x", "did not accept"),
    ("postgresql://me:secret9@127.0.0.1:port/x", "could not be read"),
])
def test_connection_problems_are_explained_without_the_password(client, connect, url, words):
    connect(url)
    r = client.get("/api/data")
    assert words in r.json()["connection"]["message"] and "secret9" not in r.text
    assert client.get("/api/health").json()["status"] == "ok"
    assert len(client.get("/api/datasets").json()) >= 2


def test_a_wrong_schema_is_explained(client, connect):
    connect(get_settings().database_url, "nothing_here")
    assert "MY_DATABASE_SCHEMA" in client.get("/api/data").json()["connection"]["message"]
