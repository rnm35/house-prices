# The monthly scorecard

The site publishes how close its estimates have been, at [/scorecard](https://house-prices-xdslzgf2ea-nw.a.run.app/scorecard)
(`GET /api/scorecard` for the numbers).

## What is scored

Each month HM Land Registry publishes the sales registered in the month before. When a new file appears,
every sale it adds is checked against the estimate the site was already showing for that home:

- **Counted:** new records of standard sales of existing homes (not new builds, repossessions or bulk
  sales), made after the month the site's estimates are for, so the estimate was shown before the
  sale could be known. The model's development tests use the same rules.
- **Scored:** the counted sales of homes the site knows. A home that had never sold, or whose address is
  written differently, isn't on the site, so it can't be scored. The share known is shown.
- **Measures:** the same as the development tests: typical miss (the middle error as a share of the
  price), how often the price fell inside the 80% range, and the range's width. Then by type of home,
  estimate, month sold, and county (counties with 300 or more sales).

The estimates aren't updated between loads, so sales months after the estimates' date also show how
much prices have moved since.

## No hindsight

- The job notes the model in use every morning: a fingerprint (a hash of `model.onnx` and `model.json`),
  the date its estimates are for, and when it was first seen. `GET /api/about` gives the fingerprint
  the site is using.
- A file is scored only with a model first seen **before** the file was published. A model put in use
  after a file came out waits for the next one.
- Each file is scored once, and its scores and every scored sale are saved together or not at all.

Tried on November 2026's file (published 27 Nov, sales from Sep-Oct 2026), before the scorecard went
live, so not published: 36,050 sales scored, typical miss 7.8%, 79.2% within the range.

## How it runs

The site's own container, run as a Cloud Run job with `score`, so it uses exactly the site's model and
facts (`api/HousePrices.Api/ScorecardJob.cs`). Cloud Scheduler starts it at 10:00 every day; most days it
finds nothing new and stops. It runs for a few minutes once a month. Infrastructure: `infra/scorecard.tf`.

**Alerts** are emailed when the job writes an error: it failed, the file looks wrong (under 10,000 or
over 1,000,000 rows), or the scores are outside the alert levels (typical miss over 12%, or under 70% or
over 90% of prices within the range).

To score a file by hand, against the database in the `PG*` settings:

```
dotnet run --project api/HousePrices.Api -- score                       # the latest file
dotnet run --project api/HousePrices.Api -- score --file F --released YYYY-MM-DD
```

## Changing and rolling back the model

No new model is trained or put in use until the final test has been scored (end of January 2027; see
[evaluation.md](evaluation.md)). After that, a new model goes live only if it beats the current one on
the same recent sales, and the scorecard records it from the day it is first seen.

The model bundle in Cloud Storage keeps every earlier version, and each deploy is a Cloud Run
revision. To go back one step:

```
gcloud run revisions list --service house-prices --region europe-west2
gcloud run services update-traffic house-prices --region europe-west2 --to-revisions REVISION=100
gcloud run jobs update house-prices-score --region europe-west2 --image IMAGE_OF_THAT_REVISION
```
