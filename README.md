# House prices

Estimates what a home in England or Wales would sell for, with a range meant to be right 80% of the time.
Online for all of England and Wales, on Google Cloud: https://houseprices.manrajsandhu.dev.
Firebase Hosting answers on that domain and passes every request to Cloud Run.
Deployed automatically when checks pass on main.

```
Land Registry sales (30M) ─┐
ONS postcode positions ────┴─> Dagster + dbt: download, check, clean ─> Keras model ─> ONNX
                                                                                         │
React site <── C# API on Cloud Run ──> PostgreSQL + PostGIS on Cloud SQL <── load-country
                │      │
                │      └─> Claude Haiku: Ask the data, Read a listing (20 uses a day)
                └─> Ordnance Survey map tiles (kept for a week)
Cloud Scheduler ─> scorecard job (same container): each month's new sales vs the estimates shown
```

| Sales in | Homes | Sales | Typical miss | Range right | Range width |
|---|---|---:|---:|---:|---:|
| **Jul-Aug 2025** | **All** | **134,710** | **8.8%** | **80.1%** | **37%** |
| | Sold before | 98,465 | 7.7% | 80.0% | 33% |
| | No earlier sale found | 36,245 | 12.9% | 80.2% | 53% |
| Jul-Aug 2026 | All | 95,528 | 8.1% | 80.5% | 35% |

2025 is the fairer guide. Many 2026 sales aren't registered yet, and the missing ones are more often homes
with no earlier sale, which are harder to estimate.

A Keras neural network makes the estimates; it beat scikit-learn's gradient-boosted trees
([comparison](docs/evaluation.md#scikit-learn-or-keras)). How it works and where it does worse: [model card](docs/model-card.md). These are development results. A separate final test is [planned and locked](docs/evaluation.md).

## Results and checks

| What | Result | More |
|---|---|---|
| Estimates, sales the model never saw | 8.8% typical miss, range right 80.1% of the time | [model card](docs/model-card.md) |
| Ask the data | 99 of 100 test questions answered right, about $0.0003 each | [AI features](docs/ai.md) |
| Read a listing | 100 of 100 invented listings read right | [AI features](docs/ai.md) |
| Model choice | Haiku 97-99, Sonnet 100, Opus 99 on the same questions; Haiku kept, at a 13th of Sonnet's cost | [which model](docs/ai.md#which-model-haiku-sonnet-or-opus) |
| Load (one PC, not the live site) | Over 400 requests a second from memory, no errors; cold from a hard disk, about 20 | [load test](docs/load-test.md) |
| Security review | 5 problems fixed | [security](docs/security.md) |
| Accessibility (WCAG 2.2 AA) | 4 problems fixed | [accessibility](docs/accessibility.md) |
| Watching the live site | Targets: 99.5% of requests work, 95% of searches and estimates within a second; timings logged without anything about visitors | [observability](docs/observability.md) |

## Limits

- **England and Wales only**, and only the homes Land Registry has a sale for or can place:
  new builds, repossessions and bulk sales are left out.
- **It can't see inside.** An extension, a renovation or a home in poor repair is invisible to
  it. Floor area isn't used yet.
- **Weaker where there's less to go on:** homes with no earlier sale (misses about two-thirds
  bigger), cheap and expensive homes, and detached homes.
- **Estimates lag.** They are as of the latest sales loaded, and Land Registry registers sales
  weeks to months after they happen.
- **The AI pages can be wrong.** Every answer shows the queries behind it to check, and listing
  flags don't change the estimate. They're limited to 20 uses a day across everyone.
- **One small database** (the smallest Cloud SQL machine) and at most 2 copies of the API. Fine
  for a portfolio's traffic, but the homes table is far bigger than the database's memory, so a
  home nobody has looked at lately is slower the first time.
- **Not a valuation or advice.**

## Run it

Needs [uv](https://docs.astral.sh/uv/) and about 15 GB of disk space.

```
uv run dagster job execute -m houseprices.pipeline.definitions -j update   # download, check and clean
uv run houseprices evaluate data/sales.parquet data/postcodes.parquet --track   # train and score
uv run houseprices export data/sales.parquet data/postcodes.parquet model     # save as ONNX
uv run houseprices district-map data/sales.parquet data/postcodes.parquet      # the home page's map
uv run --group viewer mlflow ui --backend-store-uri sqlite:///mlruns/runs.db   # see past runs
```

### The API

A C# (ASP.NET Core) service in `api/` answers from PostgreSQL with PostGIS, using the exported model.
It gives the same estimates as Python: tests check this on made-up homes, on the real model's examples
and, locally, on 300 homes read back from the database.

| Endpoint | Gives |
|---|---|
| `GET /api/addresses?q=dl14 0ja` | Homes at a postcode, or matching a number and street, even misspelt |
| `GET /api/homes/{id}` | The estimate and range, and why: the last sale, local prices since, then the model's adjustment |
| `GET /api/homes/{id}/similar-sales` | Sales of the same type of home in the last two years, closest first (within 2 km) |
| `GET /api/about` | The date the estimates are for, and what the model was trained on |

For example, a detached home in DL14 that sold for £180,000 in 2017: local prices are up 40% since,
and the model adds 4%, giving £261,000 (range £212,000 to £336,000).

To run it, set the usual `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` and `PGDATABASE` (a `.env` file
works with `uv run --env-file .env`), then:

```
uv run --env-file .env houseprices load-country data/sales.parquet data/postcodes.parquet
uv run --env-file .env houseprices check-loaded     # Python's estimates, for the API's tests
dotnet test api/HousePrices.slnx
dotnet run --project api/HousePrices.Api
```

**The API's SQL is tested on a real database, on every push.** CI starts a throwaway PostgreSQL
with PostGIS, the version Cloud SQL runs, and the tests load a small real extract into a new
database each run: 316 homes and 539 sales from two postcode sectors, built by the load's own
scripts (`houseprices fixture-db`). They check search (postcodes, numbers and streets, misspellings),
estimates, similar sales by distance, the scorecard's saving, the daily AI limit, and the `asker`
login's limits at the database itself: read-only, 8 seconds, its own schema only. Locally they use
the PostgreSQL in `.env`, and drop their database when done.

**The whole site is tested in a browser too**, with Playwright, on a desktop and a phone screen:
searching by postcode, example and keyboard, an estimate with its map and similar sales, the
price map's hover and tap, Ask the data and Read a listing, and an accessibility check (axe,
WCAG 2.2 AA) of every page. They run the built site and API on the same small database; the AI,
map tiles and scorecard are stood in for in the browser, so CI spends nothing. After each deploy,
the search-to-estimate test runs again on the live site.

```
cd site && npm run build && npx playwright install chromium && npm run e2e
```

Working out every home's facts at once would take far more memory than a normal PC has. So
`load-country` first works out the two things that need the whole country: price levels for each
postcode area, and the recent sales that nearby homes are compared with. Then it goes through 22
batches of neighbouring postcode areas, each reading only its own areas and their districts. That
stays under 4 GB of memory and gives exactly the same facts as using every sale at once, which a
test checks. The batches go into new tables that replace the old ones in one step at the end, so
the site never shows a half-loaded country. A load that stops part way carries on from the last
finished batch when run again.

`load-homes --county "COUNTY DURHAM"` loads a single county instead, for trying things out.

**Search across 16 million homes:** matching typed text against every address took up to 30 seconds
for a common street name. The load also builds a table of the 0.8 million streets, each with its
town and postcode district. The API holds the streets in memory and matches them by shared letter
triples, as PostgreSQL's pg_trgm does, so misspelt streets still match. The smallest Cloud SQL
machine was too slow to do that matching itself. The database then only looks up the homes on the
closest few streets, through an index that holds their addresses, so the homes themselves aren't
read. A search takes 0.02 to 0.4 seconds. It tries the first one to three words as the
house ("24", "ROSE COTTAGE", "FLAT 2"), and ranks a house number above a flat number. The model's
inputs are stored as 32-bit numbers, as the model uses them, which keeps the homes table smaller.

### The site

A React and TypeScript site in `site/`: search by postcode or address, see the estimate, range and
reasons, check an asking price against the range, and see similar sales nearby on a map and in a
table. It works by keyboard
and on phones, sets no cookies, and loads nothing from other sites. `npm run build` puts it in the
API's `wwwroot`, so `dotnet run` serves both; `npm run dev` runs it on its own against the API.
`npm test` runs its tests with no API needed.

**Privacy:** no cookies or tracking ([privacy page](site/public/privacy.html)). Visits are counted on
the server as two daily totals, pages opened and estimates looked at, with nothing about the visitor
kept; robots and scripts aren't counted. Cloud Run's request logs, which would hold IP addresses and
searches, are switched off. `GET /api/visits` gives the daily totals.

The map uses the Ordnance Survey Maps API (free OS OpenData, zoom 7 to 16 only). The API fetches the
tiles and keeps copies for a week, so the key stays on the server and visitors' browsers never contact
Ordnance Survey. Put a key from the [OS Data Hub](https://osdatahub.os.uk/) (free OpenData plan) in
`.env` as `OsMaps__Key`; without one the site works as before, with no map.

### Ask the data and read a listing

Two pages use an AI model (Claude Haiku 5.5, through Anthropic's C# SDK). **Ask the data**
answers a question such as "Where near Durham can I buy a semi under £200k?" by writing SQL,
running it as a login that can only read a few tables, and showing every query and its rows
under the answer. **Read a listing** picks the details and 14 kinds of warning sign (short lease,
shared ownership, cash buyers only...) out of a pasted estate agent's listing, quoting the words
that show each, and links to the home's estimate. Both are limited to 20 uses a day across all
visitors. Tested on 100 questions (99 right) and 100 invented listings (100 right): see
[docs/ai.md](docs/ai.md) for how they are fenced in and how the tests were graded.

### The scorecard

Every month the site checks itself against the sales Land Registry has just registered: each sale of a
home the site knows is compared with the estimate it was already showing. The model in use is recorded
before each file comes out, so nothing is scored with hindsight. Results are public at `/scorecard`. It runs
unattended: a Cloud Run job, using the site's own container, started daily by Cloud Scheduler, with an email
if anything looks wrong. On November 2026's file, as a trial: 36,050 sales, 7.8% typical miss, 79.2% within
the range. [How it works](docs/scorecard.md).

[How the pipeline works](docs/pipeline.md). The official file is updated monthly, so your numbers may differ slightly. `uv run pytest` needs no download.

Data sources and credits: [docs/data.md](docs/data.md). Estimates are not valuations or advice.
