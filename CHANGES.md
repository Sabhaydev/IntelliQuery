# IntelliQuery: what changed

## New features

1. **Use and run button.** Puts a suggested query in the editor and shows its rows in one click.
2. **Online shop database.** A second dataset with 12 customers, 12 products and 60 orders. Switch from the Database menu. Each database remembers its own query.
3. **Practice tab.** 12 SQL challenges with hints, answers and saved progress. Any query that returns the right rows passes.

## Plain-English questions

1. Fixed wrong answers caused by ignored words like "not", "than" and "or". In a first check, 5 of 16 questions were silently wrong.
2. Harder questions now work: "earning more than the average", "earning more than Priya", "highest paid person in each department".
3. Grouping by two things works, such as "sales by category and city".
4. Shop questions work, such as "Top 3 customers by spending" and "Products never ordered".
5. It asks a question back in more cases where it used to guess.

## Smaller fixes

1. Simple subqueries now get a plain-English summary.
2. The top buttons no longer overflow on phones.
3. Error hints and the Build tab fit whichever database is open.
4. The README covers all of this.

## Testing

Automated tests went from 189 to 306, and all pass. The new features were also checked in the browser.

## Known limits

1. Questions about months or dates are not understood yet.
2. On narrow phones, you have to swipe the tab row to see all of the Tables tab.
3. The Docker setup and AI drafting were not tested.

## If you already use Docker for the database

Run this once to get the shop. It deletes the local sample database, which is created again the next time you start it.

```bash
docker compose down -v
```

## Try it

1. Run `npm start` and open http://localhost:8000. On a fresh copy, run `npm install` and `npm run setup` first.
2. Pick **Online shop** in the Database menu.
3. Click "Top 3 customers by spending", then **Use and run**.
