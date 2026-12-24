# IntelliQuery

An interactive SQL query builder and learning assistant. Describe what you want in plain
English or write SQL yourself. IntelliQuery explains the query, suggests the next useful
clause using your real tables, and shows the rows before and after each change.

Built from `IntelliQuery_Complete_System_Design.pdf`.

## Start it

You need Node.js 20.11+ (or 22+) and Python 3.11+. PostgreSQL does **not** need to be installed.

```
npm install
npm run setup
npm start
```

Open http://localhost:8000. `npm install` and `npm run setup` are only needed once.

## What it does

| Area | What you can do |
|---|---|
| Goal box | Ask in plain English. If something is unclear or not in the data, it asks you instead of guessing. |
| Editor | Monaco editor with autocomplete, live checks and one colour for each family of clauses. |
| Suggestions | Why it fits, when to use it, the exact SQL and the expected effect, with Preview, Add, Use and run, and Dismiss. |
| Your query | A plain-English summary, plus every detected clause explained. |
| Build | Filter, add columns, sort, summarise, join and limit without typing SQL. |
| Practice | 12 short challenges with hints. Any query that returns the right rows passes, and solved ones are remembered. |
| Tables | The sample tables and how they connect. |
| Results | The rows, or a before and after comparison. |

Pick **Sample company** or **Online shop** at the top. Each has its own tables, examples and challenges.

The editor only changes when you accept something, and Undo takes it back.

## Development

Run each in its own terminal. The web app is then on http://localhost:4200 and reloads as you edit.

```
npm run db
backend/.venv/Scripts/python -m uvicorn app.main:app --app-dir backend --reload
npm --prefix frontend start
```

On macOS or Linux the Python path is `backend/.venv/bin/python`.

Tests use the real sample database, so start it first (`npm run db`), then run `npm test`.

```
backend/app/
  parser.py        SQL text to tokens, clause positions, tree and friendly syntax errors (SQLGlot)
  analyzer.py      what is in the query, and whether it fits the schema
  schema_meta.py   tables, columns, relationships and known values, read from PostgreSQL
  datasets.py      the two sample databases: tables, examples and everyday words
  challenges.py    practice tasks and how answers are checked
  intent.py        plain-English goal to a structured query (rules, no AI)
  suggestions.py   goal + query + schema to ranked suggestions and fixes
  catalogue.py     learning cards for 25 constructs
  explain.py, english.py   summaries and clause explanations
  builder.py       structured query to SQL, or changes to an existing query
  validator.py     execution policy (allow-lists on the syntax tree)
  executor.py      read-only, time-limited, row-limited execution
  ai.py            optional drafting with Claude
  api.py, main.py  REST endpoints and app setup
frontend/src/app/  Angular components, typed API service and workspace state
database/          schema, seed data and the read-only role
scripts/           setup, start, database and test commands
```

## API

Interactive documentation: http://localhost:8000/docs

| Method | Path |
|---|---|
| POST | `/api/sql/analyze`, `/explain`, `/suggest`, `/build`, `/execute`, `/format`, `/generate` |
| POST | `/api/challenges/check` |
| GET | `/api/datasets`, `/api/challenges`, `/api/challenges/{id}/answer` |
| GET | `/api/clauses`, `/api/clauses/{name}` |
| GET | `/api/schema/tables`, `/api/schema/tables/{name}/columns`, `/api/health` |

```json
POST /api/sql/analyze
{ "query": "SELECT employee_name FROM employees;", "dialect": "postgres",
  "schema": "sample", "user_goal": "Show IT department employees" }
```

`schema` is `sample` (the company, the default) or `shop`.

## Sample data

**Online shop** (`database/04_shop.sql`): 12 customers, 12 products and 60 orders, each for one product.
One customer never ordered, one product never sold and one customer has no city.

**Sample company**: the PDF's four employees are unchanged. Three more employees and an empty Marketing department
were added so that NULLs, unmatched joins and duplicates can be shown. All expected results in
the PDF still hold. To restore the tables, stop the database and run `npm run db -- --reset`.

## Safety

- Queries are parsed, then checked against allow-lists of statements, tables and functions.
- The app connects as a role that can only SELECT from the sample tables.
- Every run is a read-only transaction, limited to 3 seconds and 200 rows.
- Builder values become escaped SQL literals through the syntax tree, never by joining strings.

The passwords in this repository are for the local sandbox, which only listens on your own
computer. Change them before you host this anywhere.

## Optional AI drafting

Everything above works without AI. To add a "Draft with AI" button:

1. Copy `backend/.env.example` to `backend/.env` and set `AI_ENABLED=true`.
2. Sign in: `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`
3. Restart the app.

It sends your question and the table and column names, never rows, and only after you tick the
consent box. Drafts pass the same checks as any query and are never run automatically. The default
model, `claude-opus-5-6`, needs 30-day data retention on the Anthropic account. If a request is
declined, a fallback model chosen by the API may answer instead.

## Limits

- Two sample databases, PostgreSQL syntax only.
- Questions about months or dates are not understood yet, and totals cannot be compared between groups.
- Challenges compare rows on the sample data, so a query that is right only by luck also passes.
- Comparisons with one figure, such as the average salary, are summarised but not explained clause by clause.
- Other subqueries, CTEs, window functions and set operations can run, but are not explained yet.
- Plain-English goals are read by rules, so unusual wording may lead to a question back.

## Troubleshooting

| Problem | Fix |
|---|---|
| "The sample database is not running" | Run `npm start`, or `npm run db` during development. |
| Port 8000 or 5433 is in use | Set `PORT`, or set `DB_PORT` and the same port in `DATABASE_URL` in `backend/.env`. |
| `Run this first: npm run setup` | The Python environment or the web build is missing. |
| You prefer Docker for the database | Run `docker compose up -d` in place of `npm run db`. If you used it before the shop was added, run `docker compose down -v` first. |
| Database will not start after a crash | Delete the `.pgdata` folder. It only holds the sample data. |
