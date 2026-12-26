from fastapi import APIRouter, Depends, HTTPException, Query, Request

from . import ai, own_data
from .analyzer import analyze, check
from .builder import BuildError, build, format_sql
from .catalogue import CARDS, get_card
from .challenges import CHALLENGES, Challenge, CheckResponse, mark
from .config import get_settings
from .csv_table import BadFile, read_csv
from .datasets import DATASETS
from .executor import execute
from .explain import breakdown, summary
from .intent import read_goal
from .models import (
    AnalyzeResponse, BuildRequest, CheckRequest, ClauseCard, ColumnInfo, DatasetKey, ExecuteResponse, ExplainResponse,
    GenerateRequest, GenerateResponse, HealthResponse, QueryRequest, SqlResponse,
    ConnectionState, OwnData, SuggestResponse, TableInfo, Uploaded,
)
from .parser import issue, parse
from .schema_meta import forget, get_schema
from .steps import StepsResponse, steps
from .suggestions import suggest
from .validator import check_policy
from sqlglot import exp

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> HealthResponse:
    s = get_settings()
    try:
        for key in DATASETS:
            get_schema(key)
        status = "ok"
    except Exception:  # any failure here means the same thing to the page
        status = "database_unavailable"
    return HealthResponse(status=status, ai_available=s.ai_enabled, ai_model=s.ai_model if s.ai_enabled else None)


@router.post("/sql/analyze")
def analyze_sql(req: QueryRequest) -> AnalyzeResponse:
    schema, p = get_schema(req.schema_name), parse(req.query)
    res = analyze(p, schema)
    res.suggestions, res.goal = suggest(p, schema, req.user_goal, res.errors + res.warnings)
    return res


@router.post("/sql/suggest")
def suggest_sql(req: QueryRequest) -> SuggestResponse:
    schema, p = get_schema(req.schema_name), parse(req.query)
    res = analyze(p, schema)
    found, goal = suggest(p, schema, req.user_goal, res.errors + res.warnings)
    return SuggestResponse(success=True, suggestions=found, goal=goal, errors=res.errors)


@router.post("/sql/explain")
def explain_sql(req: QueryRequest) -> ExplainResponse:
    p = parse(req.query)
    if not req.query.strip():
        return ExplainResponse(success=False, errors=[
            issue("", "empty", "There is no query to explain yet.", "Write a SELECT query first.")])
    res = analyze(p, get_schema(req.schema_name))
    if res.errors:
        return ExplainResponse(success=False, errors=res.errors, warnings=res.warnings)
    return ExplainResponse(success=True, summary=summary(p.tree), breakdown=breakdown(p), warnings=res.warnings)


@router.post("/sql/build")
def build_sql(req: BuildRequest) -> SqlResponse:
    schema, base = get_schema(req.schema_name), None
    if req.base_query and req.base_query.strip():
        p = parse(req.base_query)
        errors = p.errors or [i for i in check(p, schema) if i.severity == "error"]
        if errors:
            return SqlResponse(success=False, errors=[issue(
                req.base_query, "base_query", "Fix the problem in the current query before adding to it.",
                errors[0].message)])
        if not isinstance(p.tree, exp.Select):
            return SqlResponse(success=False, errors=[issue(
                req.base_query, "base_query", "The builder can only add to a single SELECT query.")])
        base = p.tree
    try:
        sql = build(req.spec, schema, base).sql()
    except BuildError as e:
        return SqlResponse(success=False, errors=[issue("", "build", str(e))])
    made = parse(sql)
    errors = made.errors or [i for i in check(made, schema) if i.severity == "error"]
    if errors:
        return SqlResponse(success=False, sql=sql, errors=errors)
    return SqlResponse(success=True, sql=sql)


@router.post("/sql/format")
def format_query(req: QueryRequest) -> SqlResponse:
    p = parse(req.query)
    if p.errors or p.tree is None:
        return SqlResponse(success=False, errors=p.errors or [issue("", "empty", "There is nothing to format yet.")])
    return SqlResponse(success=True, sql=format_sql(p.tree))


@router.post("/sql/execute")
def execute_sql(req: QueryRequest) -> ExecuteResponse:
    return execute(req.query, get_schema(req.schema_name))


@router.post("/sql/steps")
def sql_steps(req: QueryRequest) -> StepsResponse:
    """The table after each clause, for the live panel."""
    return steps(req.query, get_schema(req.schema_name))


@router.post("/sql/generate")
def generate_sql(req: GenerateRequest) -> GenerateResponse:
    schema = get_schema(req.schema_name)
    if req.use_ai:
        if not get_settings().ai_enabled:
            raise HTTPException(409, "AI drafting is switched off on this server.")
        if not req.ai_consent:
            raise HTTPException(400, "Please agree to send your question and the table names to the AI service.")
        try:
            d = ai.draft(req.goal, schema)
        except ai.AIUnavailable as e:
            raise HTTPException(502, str(e)) from e
        out = GenerateResponse(success=bool(d.sql), source="ai", explanation=d.explanation, assumptions=d.assumptions,
                               needs_clarification=bool(d.clarifying_question), question=d.clarifying_question)
        if d.sql:
            p = parse(d.sql)
            errors = p.errors or check_policy(p, schema) or [i for i in check(p, schema) if i.severity == "error"]
            if errors:  # never hand over a draft that failed the checks
                return GenerateResponse(success=False, source="ai", errors=errors,
                                        explanation="The AI draft did not pass the safety and schema checks, so it was discarded.")
            out.sql = format_sql(p.tree)
        return out
    intent = read_goal(req.goal, schema)
    out = GenerateResponse(success=False, assumptions=intent.assumptions,
                           needs_clarification=bool(intent.question), question=intent.question)
    if not intent.empty:
        try:
            q = build(intent.spec, schema)
        except BuildError as e:
            out.needs_clarification, out.question = True, str(e)
            return out
        out.sql, out.explanation = q.sql(), summary(q.tree)
        out.success = not intent.question
    return out


@router.get("/clauses")
def clauses() -> list[ClauseCard]:
    return list(CARDS.values())


@router.get("/clauses/{name}")
def clause(name: str) -> ClauseCard:
    card = get_card(name)
    if not card:
        raise HTTPException(404, f"No learning card for “{name}”.")
    return card


def _challenge(key: str) -> Challenge:
    if key not in CHALLENGES:
        raise HTTPException(404, "There is no challenge with that name.")
    return CHALLENGES[key]


@router.get("/challenges")
def challenges(schema: DatasetKey = "sample") -> list[dict]:
    return [c.model_dump(exclude={"answer"}) for c in CHALLENGES.values() if c.dataset == schema]


@router.get("/challenges/{key}/answer")
def challenge_answer(key: str) -> SqlResponse:
    return SqlResponse(success=True, sql=_challenge(key).answer)


@router.post("/challenges/check")
def check_challenge(req: CheckRequest) -> CheckResponse:
    c = _challenge(req.challenge)
    return mark(c, req.query, get_schema(c.dataset))


@router.get("/datasets")
def datasets() -> list[dict]:
    found = list(DATASETS.values())
    for key in ("mine", "connected"):
        try:
            found.append(get_schema(key).dataset)
        except (own_data.NoOwnData, own_data.ConnectionProblem):
            continue  # /data says why
    return [d.model_dump(include={"key", "title", "note", "starter", "placeholder", "examples"}) for d in found]


# ---------------------------------------------------------------- the user's own tables
@router.get("/data")
def own() -> OwnData:
    try:
        tables = own_data.describe(get_schema("mine"))
    except own_data.NoOwnData:
        tables = []
    try:
        title = get_schema("connected").dataset.title
        state = ConnectionState(configured=True, ok=True, title=title, left_out=own_data.connected_tables()[1])
    except own_data.NoOwnData:
        state = ConnectionState(configured=False)
    except own_data.ConnectionProblem as e:
        state = ConnectionState(configured=True, message=str(e))
    return OwnData(tables=tables, connection=state)


async def _csv_body(request: Request) -> bytes:
    # A web page elsewhere cannot send this type here without the browser asking this server first.
    if request.headers.get("content-type", "").split(";")[0].strip() != "text/csv":
        raise HTTPException(415, "Send the file as text/csv.")
    return await request.body()


@router.post("/data/tables", status_code=201)
def add_table(data: bytes = Depends(_csv_body), name: str = Query(min_length=1, max_length=100), replace: bool = False) -> Uploaded:
    try:
        table = read_csv(data, name)
        if not own_data.save(table, replace):
            raise HTTPException(409, f"You already have a table called {table.name}.")
    except BadFile as e:
        raise HTTPException(422, str(e)) from e
    forget("mine")
    made = next(t for t in own_data.describe(get_schema("mine")) if t.name == table.name)
    return Uploaded(table=made, notes=table.notes)


@router.delete("/data/tables/{name}", status_code=204)
def remove_table(name: str) -> None:
    if not own_data.remove(name):
        raise HTTPException(404, f"You have no table called “{name}”.")
    forget("mine")


@router.get("/schema/tables")
def tables(schema: DatasetKey = "sample") -> list[TableInfo]:
    return list(get_schema(schema).tables.values())


@router.get("/schema/tables/{name}/columns")
def columns(name: str, schema: DatasetKey = "sample") -> list[ColumnInfo]:
    info = get_schema(schema).tables.get(name.lower())
    if not info:
        raise HTTPException(404, f"There is no table called “{name}”.")
    return info.columns
