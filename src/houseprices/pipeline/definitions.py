"""The monthly pipeline. Run `uv run dagster dev -m houseprices.pipeline.definitions`."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import dagster as dg
from dagster_dbt import DbtCliResource, DbtProject, dbt_assets

from ..location import read_postcodes
from . import load, releases

ROOT = Path(__file__).resolve().parents[3]
DATA = Path(os.environ.get("HOUSEPRICES_DATA", ROOT / "data")).resolve()
WAREHOUSE = DATA / "warehouse.duckdb"
os.environ["HOUSEPRICES_WAREHOUSE"] = str(WAREHOUSE)  # read by warehouse/profiles.yml

project = DbtProject(project_dir=ROOT / "warehouse", profiles_dir=ROOT / "warehouse")
if not project.manifest_path.exists():
    project.preparer.prepare(project)
project.prepare_if_dev()

retry = dg.RetryPolicy(max_retries=2, delay=60, backoff=dg.Backoff.EXPONENTIAL)


class FullHistoryConfig(dg.Config):
    reload: bool = False


@dg.asset(group_name="raw", retry_policy=retry)
def full_history(context: dg.AssetExecutionContext, config: FullHistoryConfig) -> None:
    """Every sale since 1995. Loaded once, then kept up to date by the monthly files."""
    with load.connect(WAREHOUSE) as con:
        loaded = load.last_loaded(con, "full")
        if loaded and not config.reload:
            context.log.info(f"already loaded: {loaded}")
            return
        release = releases.latest(releases.FULL_URL)
        path = releases.download(release, DATA / "raw" / "full")
        rows = load.load_full(con, path, release.released)
    context.add_output_metadata({"released": str(release.released), "rows": rows})


@dg.asset(group_name="raw", deps=[full_history], retry_policy=retry)
def monthly_changes(context: dg.AssetExecutionContext) -> None:
    """Additions, changes and deletions from the newest monthly file."""
    release = releases.latest(releases.CHANGES_URL)
    with load.connect(WAREHOUSE) as con:
        path = releases.download(release, DATA / "raw" / "changes")
        rows = load.load_changes(con, path, release.released)
    context.add_output_metadata({"released": str(release.released), "changes": rows})


@dbt_assets(manifest=project.manifest_path)
def warehouse(context: dg.AssetExecutionContext, dbt: DbtCliResource) -> Iterator[Any]:
    """Clean tables. If a data test fails, nothing after it runs."""
    yield from dbt.cli(["build"], context=context).stream()


@dg.asset(group_name="published", deps=[dg.AssetKey(["core", "home_sales"])])
def published_sales(context: dg.AssetExecutionContext) -> None:
    """Checked sales, ready for the price model."""
    with load.connect(WAREHOUSE) as con:
        rows = load.publish(con, DATA / "sales.parquet")
    context.add_output_metadata({"rows": rows})


@dg.asset(group_name="published", retry_policy=retry)
def postcode_locations(context: dg.AssetExecutionContext) -> None:
    """Where every postcode is. Delete the file to fetch a newer copy."""
    target = DATA / "postcodes.parquet"
    if target.exists():
        return
    source = DATA / "raw" / "postcodes" / "codepo.zip"
    if not source.exists():
        releases.fetch(releases.POSTCODES_URL, source)
    postcodes = read_postcodes(source)
    part = target.with_suffix(".part")
    postcodes.write_parquet(part)
    part.replace(target)
    context.add_output_metadata({"postcodes": postcodes.height})


# One step at a time: DuckDB allows a single writer.
update = dg.define_asset_job(
    "update", selection=dg.AssetSelection.all(), executor_def=dg.in_process_executor
)

# New files appear on the 20th working day of each month. Checking daily costs almost nothing.
daily = dg.ScheduleDefinition(
    job=update, cron_schedule="0 9 * * *", execution_timezone="Europe/London"
)

defs = dg.Definitions(
    assets=[full_history, monthly_changes, warehouse, published_sales, postcode_locations],
    jobs=[update],
    schedules=[daily],
    resources={"dbt": DbtCliResource(project_dir=project)},
)
