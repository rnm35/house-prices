# House prices

Estimates what a home in England or Wales would sell for, with a range meant to be right 80% of the time.
Early development: there is no website yet.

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

## Run it

Needs [uv](https://docs.astral.sh/uv/) and about 15 GB of disk space.

```
uv run dagster job execute -m houseprices.pipeline.definitions -j update   # download, check and clean
uv run houseprices evaluate data/sales.parquet data/postcodes.parquet --track   # train and score
uv run houseprices export data/sales.parquet data/postcodes.parquet model     # save as ONNX
uv run --group viewer mlflow ui --backend-store-uri sqlite:///mlruns/runs.db   # see past runs
```

The C# service in `api/` runs the exported model and is tested to give the same answers as Python:
`dotnet test api/HousePrices.slnx`.

[How the pipeline works](docs/pipeline.md). The official file is updated monthly, so your numbers may differ slightly. `uv run pytest` needs no download.

Data sources and credits: [docs/data.md](docs/data.md). Estimates are not valuations or advice.
