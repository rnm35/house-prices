# House prices

Estimates what a home in England or Wales would sell for, with a range meant to be right 80% of the time.
Early development: there is no website yet.

| Jul-Aug 2026 sales | Sales | Typical miss | Range right | Range width |
|---|---:|---:|---:|---:|
| All existing homes | 95,528 | 8.7% | 80.5% | 37% |
| Sold before | 82,605 | 8.1% | 80.5% | 35% |
| No earlier sale found | 12,923 | 13.8% | 80.4% | 58% |

These are development results. A separate final test is [planned and locked](docs/evaluation.md).

## Run it

Needs [uv](https://docs.astral.sh/uv/) and about 15 GB of disk space.

```
uv run dagster job execute -m houseprices.pipeline.definitions -j update   # download, check and clean
uv run houseprices evaluate data/sales.parquet                             # train and score
```

[How the pipeline works](docs/pipeline.md). The official file is updated monthly, so your numbers may differ slightly. `uv run pytest` needs no download.

Data sources and credits: [docs/data.md](docs/data.md). Estimates are not valuations or advice.
