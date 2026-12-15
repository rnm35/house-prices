# Load test

How much traffic the API takes before it slows down, measured in December 2026 with
`houseprices load-test`.

## How

Simulated visitors do what people do on the site, with no pause between requests: search for an
address (half of requests, a postcode or a number and street), open a home's estimate (three in
ten) and look at its similar sales (two in ten). Each keeps its connection open, as a browser
does. The number of visitors at once is stepped up (1, 4, 16, 32, 64, then 128), 20 seconds a
step, recording requests a second, response times and errors. The AI pages are left out: each use
costs money, and they're limited to 20 a day anyway.

It was run against the API on a desktop PC (12 threads), with PostgreSQL on the same PC, not
against the live site, so as not to run up cloud costs. The PC's database sits on a spinning hard
disk; Cloud SQL uses SSDs, which read a random page about ten times faster. So the test was run
two ways:

- **Cold:** 2,000 homes picked at random from the 16 million, so most of what is asked for has to
  be read from disk. The homes table (12 GB) is much bigger than the database's memory, so this is
  what a quiet site sees.
- **Cached:** 200 homes, all read into memory first, which measures the API and the queries
  themselves rather than the disk.

## Results

| Visitors at once | Cold: requests/s | Cold: 95% within | Cached: requests/s | Cached: 95% within |
|---:|---:|---:|---:|---:|
| 1 | 7.5 | 0.49 s | 25 | 0.27 s |
| 4 | 9.8 | 1.6 s | 122 | 0.10 s |
| 16 | 13 | 5.0 s | 372 | 0.13 s |
| 32 | 19 | 8.4 s | 418 | 0.23 s |
| 64 | 24 | 13.6 s | 413 | 0.33 s |
| 128 | | | 456 | 0.51 s |

No request failed in either run shown. In an earlier cold run, straight after the database
started, one request in 335 failed at 64 visitors. Raw numbers: [results/load_test.json](../results/load_test.json)
(cold) and [results/load_test_cached.json](../results/load_test_cached.json).

## What it shows

- **The API itself isn't the limit.** With the data in memory it served over 400 requests a
  second, most of them in a few milliseconds, sharing the PC with the program pretending to be
  visitors.
- **Reading homes from disk is.** Cold, nearly all the time goes on random reads: opening an
  estimate needs one home, but a postcode search reads every home at that postcode, one disk read
  each (16 reads, 0.2 s here, for a typical postcode). Street searches don't, because their index
  holds everything they show.
- **For the live site**, the limit is the smallest Cloud SQL machine (a share of one CPU and
  614 MB of memory) rather than the two copies of the API. With SSD reads, a cold postcode search
  should take a few tens of milliseconds rather than 0.2 s. A portfolio site's traffic is a few
  visitors at a time, well inside this.

## If it ever needed to go further

- An index for postcode searches that holds the address too, as the street one does, so they
  never read the homes table. About 1 GB more; the cloud disk (30 GB) is sized for two copies of
  the data during a reload, so it would need resizing first.
- A bigger database machine, so more of the homes table stays in memory.
- Keeping each estimate for a while: a home's estimate only changes when new data is loaded.
