# House prices

Estimates what a home in England or Wales would sell for, with a range meant to be right 80% of the time.
Early development: there is no website yet.

| Sales in | Homes | Sales | Typical miss | Range right | Range width |
|---|---|---:|---:|---:|---:|
| **Jul-Aug 2025** | **All** | **134,710** | **8.9%** | **79.8%** | **38%** |
| | Sold before | 98,465 | 7.8% | 79.8% | 33% |
| | No earlier sale found | 36,245 | 13.1% | 79.8% | 55% |
| Jul-Aug 2026 | All | 95,528 | 8.2% | 80.3% | 35% |

2025 is the fairer guide. Many 2026 sales aren't registered yet, and the missing ones are more often homes
with no earlier sale, which are harder to estimate.

These are development results. A separate final test is [planned and locked](docs/evaluation.md).

## Run it

Needs [uv](https://docs.astral.sh/uv/) and about 15 GB of disk space.

```
uv run dagster job execute -m houseprices.pipeline.definitions -j update   # download, check and clean
uv run houseprices evaluate data/sales.parquet data/postcodes.parquet                     # train and score
```

[How the pipeline works](docs/pipeline.md). The official file is updated monthly, so your numbers may differ slightly. `uv run pytest` needs no download.

Data sources and credits: [docs/data.md](docs/data.md). Estimates are not valuations or advice.
