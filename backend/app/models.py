"""Typed request and response shapes shared by the API and the engine."""
import warnings
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

# "construct" is the field name the product spec uses; it only hides a deprecated method.
warnings.filterwarnings("ignore", message='Field name "construct"')

Dialect = Literal["postgres"]
DatasetKey = Literal["sample", "shop", "mine", "connected"]
AggregateName = Literal["COUNT", "SUM", "AVG", "MIN", "MAX"]
Operator = Literal[
    "=", "!=", ">", ">=", "<", "<=", "IN", "NOT IN", "BETWEEN",
    "LIKE", "NOT LIKE", "IS NULL", "IS NOT NULL",
]
Scalar = str | int | float


# ---------- structured query (used by the builder, the goal reader and suggestions)
class ColumnRef(BaseModel):
    table: str = Field(max_length=63)
    column: str = Field(max_length=63)  # "*" means every column of the table


class AggregateSpec(BaseModel):
    function: AggregateName
    table: str = Field(max_length=63)
    column: str | None = Field(None, max_length=63)  # None means COUNT(*)
    distinct: bool = False

    @model_validator(mode="after")
    def _column_needed(self):
        if self.column is None and self.function != "COUNT":
            raise ValueError(f"{self.function} needs a column")
        return self


class FilterSpec(ColumnRef):
    operator: Operator
    value: Scalar | None = None
    values: list[Scalar] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _values_needed(self):
        if self.operator in ("IN", "NOT IN") and not self.values:
            raise ValueError(f"{self.operator} needs at least one value")
        if self.operator == "BETWEEN" and len(self.values) != 2:
            raise ValueError("BETWEEN needs a low and a high value")
        if self.operator in ("=", "!=", ">", ">=", "<", "<=", "LIKE", "NOT LIKE") and (
            self.value is None or self.value == ""
        ):
            raise ValueError(f"{self.operator} needs a value to compare with")
        return self


class SubqueryFilter(FilterSpec):
    """Compares with a figure the database works out first. `value` describes that figure in words."""
    aggregate: Literal["AVG", "MIN", "MAX"] | None = None  # None means the column itself, for one named row
    where: FilterSpec | None = None
    same: ColumnRef | None = None  # work the figure out within the row's own group


class HavingSpec(BaseModel):
    aggregate: AggregateSpec
    operator: Literal["=", "!=", ">", ">=", "<", "<="]
    value: int | float


class OrderSpec(BaseModel):
    column: ColumnRef | None = None
    aggregate: AggregateSpec | None = None
    direction: Literal["ASC", "DESC"] = "ASC"

    @model_validator(mode="after")
    def _one_target(self):
        if (self.column is None) == (self.aggregate is None):
            raise ValueError("Sort by exactly one column or one aggregate")
        return self


class JoinSpec(BaseModel):
    table: str = Field(max_length=63)
    type: Literal["INNER", "LEFT", "RIGHT", "FULL"] = "INNER"


class QuerySpec(BaseModel):
    from_table: str | None = Field(None, max_length=63)
    distinct: bool = False
    columns: list[ColumnRef] = Field(default_factory=list, max_length=30)
    aggregates: list[AggregateSpec] = Field(default_factory=list, max_length=10)
    # the order to show them in: positions in columns followed by aggregates
    show_order: list[int] = Field(default_factory=list, max_length=40)
    joins: list[JoinSpec] = Field(default_factory=list, max_length=6)
    filters: list[FilterSpec] = Field(default_factory=list, max_length=20)
    filter_connector: Literal["AND", "OR"] = "AND"
    group_by: list[ColumnRef] = Field(default_factory=list, max_length=10)
    having: list[HavingSpec] = Field(default_factory=list, max_length=10)
    order_by: list[OrderSpec] = Field(default_factory=list, max_length=10)
    limit: int | None = Field(None, ge=0, le=10_000)
    offset: int | None = Field(None, ge=0, le=1_000_000)


# ---------- requests
class DatasetRequest(BaseModel):
    schema_name: DatasetKey = Field("sample", alias="schema")

    model_config = {"populate_by_name": True}


class QueryRequest(DatasetRequest):
    query: str = Field("", max_length=5000)
    dialect: Dialect = "postgres"
    user_goal: str | None = Field(None, max_length=500)


class CheckRequest(BaseModel):
    challenge: str = Field(max_length=20)
    query: str = Field("", max_length=5000)


class BuildRequest(DatasetRequest):
    spec: QuerySpec
    base_query: str | None = Field(None, max_length=5000)
    dialect: Dialect = "postgres"


class GenerateRequest(DatasetRequest):
    goal: str = Field(min_length=2, max_length=500)
    dialect: Dialect = "postgres"
    use_ai: bool = False
    ai_consent: bool = False


# ---------- responses
class Issue(BaseModel):
    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    hint: str | None = None
    start: int | None = None  # character offsets into the submitted query
    end: int | None = None
    line: int | None = None
    column: int | None = None


class Construct(BaseModel):
    name: str
    category: Literal["clause", "join", "operator", "aggregate", "modifier"]
    family: Literal["select", "source", "filter", "group", "sort"]
    text: str
    start: int
    end: int


class Predicate(BaseModel):
    clause: Literal["WHERE", "HAVING", "ON"]
    text: str
    meaning: str


class JoinInfo(BaseModel):
    type: str
    table: str
    alias: str | None
    condition: str | None


class OrderInfo(BaseModel):
    text: str
    direction: Literal["ASC", "DESC"]


class Suggestion(BaseModel):
    id: str
    construct: str
    category: Literal["relevant", "optional", "required"]
    source: Literal["goal", "query"]
    why_for_this_query: str
    when_to_use: str
    example: str
    revised_query: str
    expected_effect: str
    action: Literal["preview"] = "preview"


class GoalReading(BaseModel):
    status: Literal["none", "understood", "needs_clarification", "satisfied"]
    assumptions: list[str] = []
    question: str | None = None


class AnalyzeResponse(BaseModel):
    success: bool
    statement_type: str | None = None
    detected: list[str] = []
    constructs: list[Construct] = []
    tables: list[str] = []
    columns: list[str] = []
    aliases: dict[str, str] = {}
    joins: list[JoinInfo] = []
    predicates: list[Predicate] = []
    aggregates: list[str] = []
    group_by: list[str] = []
    order_by: list[OrderInfo] = []
    limit: str | None = None
    unsupported: list[str] = []
    suggestions: list[Suggestion] = []
    goal: GoalReading = GoalReading(status="none")
    warnings: list[Issue] = []
    errors: list[Issue] = []


class SuggestResponse(BaseModel):
    success: bool
    suggestions: list[Suggestion]
    goal: GoalReading
    errors: list[Issue] = []


class ClauseCard(BaseModel):
    name: str
    category: str
    family: str
    meaning: str
    why: str
    when: str
    syntax: str
    example: str
    mistakes: list[str]
    result_impact: str


class ExplainedClause(BaseModel):
    construct: Construct
    in_your_query: str
    card: ClauseCard


class ExplainResponse(BaseModel):
    success: bool
    summary: str | None = None
    breakdown: list[ExplainedClause] = []
    warnings: list[Issue] = []
    errors: list[Issue] = []


class SqlResponse(BaseModel):
    success: bool
    sql: str | None = None
    errors: list[Issue] = []


class GenerateResponse(SqlResponse):
    source: Literal["rules", "ai"] = "rules"
    explanation: str | None = None
    assumptions: list[str] = []
    needs_clarification: bool = False
    question: str | None = None


class ExecuteResponse(BaseModel):
    success: bool
    columns: list[str] = []
    rows: list[list[Any]] = []
    row_count: int = 0
    truncated: bool = False
    elapsed_ms: float | None = None
    errors: list[Issue] = []


class ColumnInfo(BaseModel):
    name: str
    type: str
    kind: Literal["number", "text", "other"]
    nullable: bool
    primary_key: bool
    references: ColumnRef | None = None


class TableInfo(BaseModel):
    name: str
    columns: list[ColumnInfo]


class HealthResponse(BaseModel):
    status: Literal["ok", "database_unavailable"]
    ai_available: bool
    ai_model: str | None = None


# ---------- the user's own tables
class OwnTable(BaseModel):
    name: str
    row_count: int
    columns: list[ColumnInfo]


class ConnectionState(BaseModel):
    configured: bool
    ok: bool = False
    title: str | None = None
    message: str | None = None
    left_out: list[str] = Field(default_factory=list)


class OwnData(BaseModel):
    tables: list[OwnTable]
    connection: ConnectionState


class Uploaded(BaseModel):
    table: OwnTable
    notes: list[str]
