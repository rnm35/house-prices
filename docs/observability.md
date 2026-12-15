# Watching the live site

How the site's health is measured once it's live: logs, timings, metrics, targets and alerts.
Everything is set up in Terraform (`infra/monitoring.tf`) and the API (`api/HousePrices.Api/Telemetry.cs`).

## What is recorded

**Cloud Run's own metrics**, with nothing to set up: requests and their results, response times,
cold starts (how long a new copy of the app takes to start), copies running, and memory.

**One log line for each search, estimate, similar-sales lookup and use of the AI**, as JSON that
Cloud Logging reads:

```json
{"severity":"INFO","message":"estimate: 243.6 ms (84.7 database, 157.7 model)",
 "category":"HousePrices.Api.Events","Event":"estimate","Ms":243.6,"DbMs":84.7,"ModelMs":157.7,
 "logging.googleapis.com/trace":"projects/…/traces/0af7651916cd43dd8448eb211c80319c"}
```

An AI line has the feature, how it went (answered, not answered, read, unreadable, failed, daily
limit, visitor limit), how long it took, its tokens and what it cost. Each line carries the
request's trace, so in Cloud Logging it links to Cloud Run's trace of that request.

**A `Server-Timing` header** on searches, estimates and similar sales shows the same split in a
browser's developer tools (Network tab, Timing): for example `db;dur=84.7, model;dur=157.7`.

**What is never recorded:** the visitor's IP address, what they searched for, which home they
looked at, or what they asked the AI. Cloud Run's request logs, which would hold the first three,
aren't kept at all (`infra/app.tf`). The app's own lines hold only timings, counts and outcomes,
and leave out ASP.NET Core's logging scopes, which hold the request path. A test checks that no
log line contains the address searched for or the home's id.

## Metrics, targets and alerts

Log-based metrics turn the log lines into numbers: search, estimate and similar-sales times; AI
uses by result; AI time and cost per use.

Three targets, each over the last 28 days:

| Target | Measured from |
|---|---|
| 99.5% of requests don't fail (no 5xx answers) | Cloud Run's request counts |
| 95% of address searches answered within a second | the search log lines |
| 95% of estimates answered within a second | the estimate log lines |

The timings are measured inside the app, so they don't include waiting for a new copy of the app
to start. Cold starts have their own chart instead.

**Alerts:** an email (the same address as the scorecard's alerts) when a target has used three
quarters of its error budget, the share of requests allowed to fail or be slow. The usual
alerts fire on how fast the budget is being used up, but with a handful of visits a day, a single
slow request would set them off. A busier site should use them.

## Dashboard

"House prices" in Cloud Monitoring, linked from `terraform output dashboard`: requests by result,
response times, search and estimate times against the 1-second target, cold starts, copies
running, memory used of 1 GiB, AI uses by result, AI time and cost per use, and database CPU.

## Cost

Within Cloud Logging's and Cloud Monitoring's free allowances at this site's traffic. Google plans
to charge for alert policies from September 2027 at the earliest: about $0.35 a month for each
metric an alert uses, so about $1 a month for these three.

## Not done

- **Spans inside a request** (the database query as its own step of a trace). That needs
  OpenTelemetry and an exporter or collector sending to Cloud Trace. A collector would run
  alongside the app and need its own memory, on a 1 GiB instance. The `Server-Timing` split and
  the log lines answer the same question, where the time goes, for this site's few steps.
- **Checks from outside.** CI checks the live site after each deploy, but nothing checks it
  between deploys. A Cloud Monitoring uptime check would add that.
