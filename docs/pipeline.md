# The monthly pipeline

```
HM Land Registry -> download -> check -> raw tables -> dbt models and data tests -> sales.parquet
```

Dagster runs it each morning. New files appear once a month, so most days it finds nothing to do.

| Step | What it does | If something's wrong |
|---|---|---|
| `full_history` | Loads every sale since 1995, once | The old data stays |
| `monthly_changes` | Loads that month's additions, changes and deletions | The old data stays |
| dbt models | Builds clean tables and runs the data tests | Nothing is published |
| `published_sales` | Replaces the file the price model reads | - |
| `postcode_locations` | Downloads postcode positions, once | - |

- **Running it twice changes nothing.** Each file is saved by release date and loaded in one transaction.
- **A missed month is noticed.** Each monthly file covers only its own month, so a gap of over 45 days
  stops the pipeline until it's reloaded: run `full_history` with `reload: true`.
- **Tested both ways.** A monthly update must give exactly the same sales as a full reload. Checked on 11 Dec
  2026 with all 31,791,593 sales: October's file was rebuilt from November's, then updated with the 95,542
  monthly changes. There were no differences.

## Run it

```
uv run dagster dev -m houseprices.pipeline.definitions                 # web page, with the daily schedule
uv run dagster job execute -m houseprices.pipeline.definitions -j update   # once
```

It currently runs on one computer, using DuckDB as the database.
