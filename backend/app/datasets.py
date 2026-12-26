"""The sample databases a learner can pick. Each one is a schema inside the same PostgreSQL database."""
import re
from collections.abc import Callable

from pydantic import BaseModel


class Dataset(BaseModel):
    key: str
    title: str
    note: str
    starter: str
    placeholder: str
    examples: list[str]
    # used by the server only
    source: str = "app"  # which connection holds it, see db.get_engine
    pg_schema: str
    tables: list[str]  # the first one is what people mean when they name no table
    try_filter: str  # goals that work, shown when a question could not be read
    try_values: str
    try_best: str
    # The table every question is about unless it says otherwise. None: whichever table the question names first.
    centre: str | None
    main_figure: dict[str, str]  # the number people mean when they only say "over 3,000"
    notes: dict[str, tuple[str, str]] = {}  # table: (column, what to say when totals ignore that column)
    hint_words: list[tuple[str, str]] = []  # turns the company examples in error messages into this database's words
    rewrites: list[tuple[str, str | Callable[[re.Match], str]]] = []  # everyday phrases, reworded into column names before reading


_BEST, _WORST = r"(?:best|top|highest|most)[- ]selling", r"(?:worst|least|lowest)[- ]selling"
_WHO = r"(customer|product|city|category)s?"
_COUNT = r"(?:\d+|two|three|four|five|six|seven|eight|nine|ten)"


def _latest(m: re.Match) -> str:
    n = next((g for g in m.groups() if g and re.fullmatch(_COUNT, g, re.I)), None)
    return f"{f'only {n} rows ' if n else ''}orders sort by order date descending"


_SHOP = [
    (r"\border(?:ed)? by (?=price|amount|quantity|stock|date|name|city|category|status)", "sort by "),
    (r"\b(products|orders) by (?=(?:price|amount|quantity|stock|date|order date)\b)", r"\1 sort by "),
    (r"\borders (?:with|of|for) ([a-z ]{0,20}\d+) (?:items|units|products)\b", r"orders with quantity \1"),
    (r"\b(?:who |that )?ordered ([a-z ]{0,20}\d+) times\b", r"with \1 orders"),
    (r"\bhow many units (?:of )?", "total quantity "), (r"\bcosting\b", "price"),
    (r"\bamount (?:spent|sold|paid|ordered)\b", "amount"),
    (rf"\b{_WHO} (?:that |which )?(?:sells|sold|is selling) (?:the )?(most|least)\b", r"\1 with the \2 total quantity"),
    (r"^order (?=\w+ by\b)", "sort "),
    (r"\borders (?:by|per) (?=(?:the |each |every )?(?:cit|categor|customer|product|status))", "orders for each "),
    (r"\borders (?:placed |made )?by\b", "orders from"),
    (r"\b(?:who|that|which)?\s*(?:(?:have|has|had|were|was|are) )?(?:never|not) (?:been )?(?:ordered|sold|bought|purchased)(?: (?:anything|yet))?\b", " with no orders"),
    (r"\b(?:who )?(?:have|has|did|do|does)(?:n't| not) (?:ordered|order|sold|bought|buy)(?: (?:anything|yet))?$", "with no orders"),
    (r"\b(?:who|that) (?:buy|bought|purchased|order)\b", "who ordered"),
    (r"\bout of stock\b", "with stock exactly 0"),
    (r"\bin stock$", "with stock more than 0"),
    (r"^what (?:did|has|does) (\w+) (?:buy|bought|order|ordered|purchase|purchased)\b", r"products ordered from \1"),
    (r"^(customers|products|orders) (?:per|for each|for every) ", r"number of \1 per "),
    (r"^(?:the )?(?:(\w+) )?(?:latest|newest|most recent|recent|last) (?:(\w+) )?orders\b", _latest),
    (r"^(?:the )?(?:latest|newest|most recent|last) order\b", "only 1 rows orders sort by order date descending"),
    (rf"\b({_COUNT}|second|third|fourth|fifth|2nd|3rd|4th|5th) (?:most expensive|costliest|priciest)\b", r"\1 highest price"),
    (rf"\b({_COUNT}|second|third|fourth|fifth|2nd|3rd|4th|5th) cheapest\b", r"\1 lowest price"),
    (r"\b(?:most expensive|costliest|priciest) (products|items)$", r"\1 sort by price highest first"),
    (r"\bcheapest (products|items)$", r"\1 sort by price lowest first"),
    (r"\b(?:most expensive|costliest|priciest) (product|item)s?\b(?! first)", r"\1 with the highest price"),
    (r"\bcheapest (product|item)s?\b(?! first)", r"\1 with the lowest price"),
    (r"\b(?:most expensive|costliest|priciest)\b", "highest price"), (r"\bcheapest\b", "lowest price"),
    (r"\b(?:more expensive|costlier) than\b", "price more than"), (r"\bcheaper than\b", "price less than"),
    (r"\b(?:biggest|largest) order\b", "order with the highest amount"), (r"\bsmallest order\b", "order with the lowest amount"),
    (rf"\b{_BEST} {_WHO}\b", r"\1 with the highest total quantity"), (rf"\b{_WORST} {_WHO}\b", r"\1 with the lowest total quantity"),
    (rf"\b(top \w+ )(?:best[- ])?selling (products|categories|cities)\b", r"\1\2 by total quantity"),
    (rf"\b{_BEST} (products|categories|cities)\b", r"\1 by total quantity highest first"),
    (r"\bmost popular (product|category)\b", r"\1 with the most orders"),
    (rf"\b(?:highest|top|biggest)[- ]spending {_WHO}\b", r"\1 with the highest total amount"),
    (rf"\b{_WHO} (?:who|that|which) spent the (most|least)\b", r"\1 with the \2 total amount"),
    (r"\b(?:units|items|quantity) (?:sold|ordered)\b", "total quantity"), (r"\btotal total\b", "total"),
    (r"\b(?:average|avg|mean) (?:sales?|spend(?:ing)?|revenue|order value|order size|order amount)\b", "average amount"),
    (r"\border values?\b", "amount"),
    (r"\b(?:total )?(?:sales|revenue|turnover|spending|spend|spent|takings)\b", "total amount"),
]
DATASETS = {d.key: d for d in (
    Dataset(
        key="sample", title="Sample company", note="Three small tables. A link shows which columns connect them.",
        starter="SELECT employee_name\nFROM employees;", placeholder="For example: employees in HR earning less than 40,000",
        examples=["Show IT department employees", "Employees earning more than 40,000, highest salary first",
                  "Average salary for each department", "Highest paid person in each department"],
        pg_schema="public", tables=["employees", "departments", "job_roles"],
        try_filter="employees earning more than 40,000", try_values="people not in IT",
        try_best="highest paid person in each department",
        centre="employees", main_figure={"employees": "salary"}),
    Dataset(
        key="shop", title="Online shop", note="Customers, products and 60 orders. Each order is for one product.",
        starter="SELECT product_name, price\nFROM products;", placeholder="For example: customers in Mumbai who ordered Headphones",
        examples=["Total sales by city, highest first", "Top 3 customers by spending",
                  "Most expensive product in each category", "Products never ordered"],
        pg_schema="shop", tables=["customers", "products", "orders"],
        try_filter="orders over 3,000", try_values="customers not in Delhi",
        try_best="most expensive product in each category",
        centre=None, main_figure={"products": "price", "orders": "amount"}, rewrites=_SHOP,
        hint_words=[("e.department_id = d.department_id", "o.product_id = p.product_id"), ("departments d", "products p"),
                    ("employee_name", "product_name"), ("employees", "products"), ("department_id", "category"),
                    ("salary", "price"), ("40000", "1000"), ("35000", "500"), ("45000", "1500")],
        notes={"orders": ("status", "Cancelled orders are counted too. Add “not cancelled” to leave them out.")}),
)}
