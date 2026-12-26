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
| Live table | A panel on the left that follows your typing and shows the table after each clause. Rows that a filter drops are crossed out. |
| Suggestions | Why it fits, when to use it, the exact SQL and the expected effect, with Preview, Add, Use and run, and Dismiss. |
| Your query | A plain-English summary, plus every detected clause explained. |
| Build | Drag columns into boxes and watch the SQL appear in the editor, or change your query one step at a time. On a phone, tap a column and then a box. |
| Practice | 12 short challenges in three levels, with badges and a daily streak. Hints open one by one as you try, and the answer opens after three tries. Any query that returns the right rows passes. |
| Tables | A map of the tables and how they link. Pick one to see its columns and first rows. You also add your own tables here. |
| History | The last 50 queries that ran, favourites you can name, and links that open a query. |
| Results | The rows, or a before and after comparison. Download them as CSV, copy them into a spreadsheet, or draw them as bars or a line and save the picture. |

Pick **Sample company** or **Online shop** at the top. Each has its own tables, examples and challenges.

Click **Add your data** to use your own tables instead. See [Use your own data](#use-your-own-data).

The editor only changes when you accept something or build by dragging, and Undo takes it back. The drag
and drop builder never replaces a query you wrote unless you tell it to.

A short tour starts on your first visit. Press `?` to see it again, or to list the shortcuts:

| Keys | What they do |
|---|---|
| `Ctrl` + `Enter` | Run the query |
| `/` | Go to the question box |
| `Alt` + `1` to `6` | Open a tab |
| `Alt` + `L` | Show or hide the live table |
| `Alt` + `T` | Switch between light and dark |
| `?` | Help and shortcuts |

## Use your own data

### Upload CSV files

1. Click **Add your data** at the top.
2. Choose one or more CSV files. The first line must hold the column names. Each file becomes one table.
3. Check the table name and click **Add table**.
4. Click **Write queries for my tables**, or pick **My tables** in the Database menu.

To try it, upload `examples/students.csv` and `examples/marks.csv`, then ask "Average score for each student".

- **Excel:** File, Save As, then "CSV UTF-8". Save each sheet as its own file.
- **Google Sheets:** File, Download, then "Comma-separated values".
- **MySQL, SQLite and others:** export each table as CSV with column names.
- **Links between tables:** use the same id column name in both files. `marks.student_id` is linked to `students.student_id`
  (or `students.id`) if every student has a different id.
- **Changing data:** upload the file again with the same table name and choose **Replace the table**.
- **Limits:** 5 MB, 50,000 rows and 60 columns per file, and 25 tables.

Names become lower case with underscores, so "First Name" is `first_name`. Dates such as 03/04/2026 could mean two things, so
they are kept as text unless the file makes the order clear. Dates like 2026-04-03 always work.

### Connect a PostgreSQL database

1. Copy `backend/.env.example` to `backend/.env` if you have no `.env` yet.
2. Add your details. In the password, write `@` as `%40`, `#` as `%23`, `/` as `%2F` and `%` as `%25`.

   ```
   MY_DATABASE_URL=postgresql://name:password@localhost:5432/database
   ```

   If the tables are not in the `public` schema, also set `MY_DATABASE_SCHEMA`.
3. Stop the app with Ctrl + C and run `npm start` again. Your database is now in the Database menu.

IntelliQuery never writes to it, but an account that can only read is still the safest choice. Run this in your database, with
your own password and database name:

```sql
CREATE ROLE intelliquery_guest LOGIN PASSWORD 'choose-a-password';
GRANT CONNECT ON DATABASE your_database TO intelliquery_guest;
GRANT USAGE ON SCHEMA public TO intelliquery_guest;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO intelliquery_guest;
```

Tables whose names need quotes, such as `"Order Items"`, are left out, and so are views. If you add tables or columns later,
restart the app to see them.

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
  csv_table.py     CSV text to safe column names, types and rows
  own_data.py      uploaded tables, and a PostgreSQL database of your own
  challenges.py    practice tasks and how answers are checked
  intent.py        plain-English goal to a structured query (rules, no AI)
  suggestions.py   goal + query + schema to ranked suggestions and fixes
  catalogue.py     learning cards for 25 constructs
  explain.py, english.py   summaries and clause explanations
  steps.py         the table after each clause, for the live table
  builder.py       structured query to SQL, or changes to an existing query
  validator.py     execution policy (allow-lists on the syntax tree)
  executor.py      read-only, time-limited, row-limited execution
  ai.py            optional drafting with Claude
  api.py, main.py  REST endpoints and app setup
frontend/src/app/  Angular components, typed API service and workspace state
database/          schema, seed data, the read-only role and the place for uploads
examples/          two small CSV files to try uploading
scripts/           setup, start, database and test commands
```

## API

Interactive documentation: http://localhost:8000/docs

| Method | Path |
|---|---|
| POST | `/api/sql/analyze`, `/explain`, `/suggest`, `/build`, `/execute`, `/steps`, `/format`, `/generate` |
| POST | `/api/challenges/check` |
| GET, POST, DELETE | `/api/data`, `/api/data/tables?name=…` (body: `text/csv`), `/api/data/tables/{name}` |
| GET | `/api/datasets`, `/api/challenges`, `/api/challenges/{id}/answer` |
| GET | `/api/clauses`, `/api/clauses/{name}` |
| GET | `/api/schema/tables`, `/api/schema/tables/{name}/columns`, `/api/health` |

```json
POST /api/sql/analyze
{ "query": "SELECT employee_name FROM employees;", "dialect": "postgres",
  "schema": "sample", "user_goal": "Show IT department employees" }
```

`schema` is `sample` (the company, the default), `shop`, `mine` (uploaded tables) or `connected` (your own database).

## Sample data

**Online shop** (`database/04_shop.sql`): 12 customers, 12 products and 60 orders, each for one product.
One customer never ordered, one product never sold and one customer has no city.

**Sample company**: the PDF's four employees are unchanged. Three more employees and an empty Marketing department
were added so that NULLs, unmatched joins and duplicates can be shown. All expected results in
the PDF still hold. To restore the tables, stop the database and run `npm run db -- --reset`.
Your uploaded tables are kept.

## Safety

- Queries are parsed, then checked against allow-lists of statements, tables and functions.
- Queries run as a role that can only SELECT from the sample tables and your uploads.
- Uploads are written by a second role that can only reach the uploads. A connected database is only read.
- Every run is a read-only transaction, limited to 3 seconds and 200 rows.
- Builder values become escaped SQL literals through the syntax tree, never by joining strings.

The passwords in this repository are for the local sandbox, which only listens on your own
computer. Change them before you host this anywhere. There are no user accounts: everyone who can open the app
sees, and can replace or remove, the same uploaded tables.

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

- PostgreSQL syntax only. Only PostgreSQL databases can be connected; other data comes in as CSV.
- Plain-English questions know fewer everyday words for your own tables, so use the table and column names.
- The Practice tab is for the sample databases. Progress is kept in your browser, so it does not follow you to another one.
- History and favourites are also kept in your browser. They hold the SQL, never the rows.
- A shared link points at the address you use. A link made at `localhost` only works on a computer that is running IntelliQuery, and one for your own tables needs the same tables there.
- The live table runs read-only queries while you type, under the same rules and limits as Run. For your own PostgreSQL database it asks first. Queries with `WITH` or `UNION` are not shown step by step.
- Exports and charts use the rows shown, so a long result is cut at the row limit.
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
| "The place for your tables is not ready" | Stop the app with Ctrl + C and run `npm start` again. With Docker, run `docker compose exec -T db psql -U postgres -d intelliquery < database/05_my_data.sql`. |
| Database will not start after a crash | Delete the `.pgdata` folder. This also deletes your uploaded tables, so keep the CSV files. |
