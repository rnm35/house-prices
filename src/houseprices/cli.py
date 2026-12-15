import argparse
import json
from pathlib import Path

import polars as pl

from .evaluate import DEVELOPMENT, Model, dataset, evaluate, score
from .location import add_location
from .model import PriceModel
from .sales import add_keys, prepare
from .tracking import record


def make_model(name: str) -> Model:
    if name == "trees":
        return PriceModel()
    from .neural import NeuralModel  # slow to import

    return NeuralModel()


def export(sales: pl.DataFrame, period: str, folder: Path, track: bool) -> None:
    """Train on one development period, save the bundle, and score it as loaded from ONNX."""
    from .bundle import OnnxModel, save
    from .neural import NeuralModel

    split = DEVELOPMENT[period]
    data = dataset(sales, split)
    model = NeuralModel().fit(data["learn"], data["adjust"])
    about = {"trained_on": vars(split), "epochs": model.epochs, "settings": model.settings}
    difference = save(model, folder, data["test"], about)
    results = {"all homes": score(data["test"], *OnnxModel(folder).predict(data["test"]))}
    print(f"Saved to {folder}. ONNX and Keras differ by at most {difference:.1g} in log price.")
    print({k: round(v, 4) for k, v in results["all homes"].items()})
    if track:
        params = {"model": "neural", "period": period, "onnx_difference": difference, **about}
        record(f"export {period}", params, results, [folder])


def load_homes(sales: Path, postcodes: Path, period: str, counties: list[str] | None) -> None:
    """Uses PG* settings: `uv run --env-file .env houseprices load-homes ...`

    With counties, reads only the sales needed for them, which keeps memory use low.
    """
    from .serving import (
        as_of,
        homes_as_of,
        load,
        national_learn,
        read_region,
        recent_sales,
        region_areas,
        slim,
    )

    split, places = DEVELOPMENT[period], pl.read_parquet(postcodes)
    if counties:
        areas = region_areas(sales, places, counties)
        print(f"Reading postcode areas {', '.join(areas)}")
        region, national = read_region(sales, places, areas), national_learn(sales, split)
    else:
        region, national = slim(add_location(add_keys(pl.read_parquet(sales)), places)), None
    homes = homes_as_of(region, split, counties, national)
    recent = recent_sales(region, split, counties)
    about = {"as_of": as_of(split)[1], "trained_on": vars(split), "counties": counties or "all"}
    load(homes, recent, about)
    print(f"Loaded {homes.height:,} homes and {recent.height:,} sales, as of {about['as_of']}.")


def load_country(sales: Path, postcodes: Path, period: str, most: int, swap: bool) -> None:
    """Every home in England and Wales, loaded in batches of neighbouring postcode areas.

    Price levels and recent sales nearby are worked out once for the whole country; then each
    batch reads only its own areas and their districts, so memory stays near what one county
    takes. Uses PG* settings, like load-homes. Stopped part way, it carries on when run again.
    """
    from .serving import (
        Batch,
        area_batches,
        area_districts,
        as_of,
        homes_as_of,
        load_batches,
        national_learn,
        national_levels,
        national_pool,
        read_areas,
        recent_sales,
    )

    split, places = DEVELOPMENT[period], pl.read_parquet(postcodes)
    needs, sizes = area_districts(sales)
    centres = {
        a: (e, n)
        for a, e, n in places.group_by(pl.col("postcode_key").str.extract(r"^([A-Z]+)").alias("a"))
        .agg(pl.col("east").median(), pl.col("north").median())
        .drop_nulls()
        .iter_rows()
    }  # fmt: skip
    groups = area_batches(needs, sizes, centres, most)
    print(f"{len(needs)} postcode areas in {len(groups)} batches:")
    for number, group in enumerate(groups, 1):
        total = sum(sizes[d] for d in set().union(*(needs[a] for a in group)))
        print(f"  {number}: {' '.join(group)} (reads {total:,} sales)", flush=True)
    national = national_learn(sales, split)
    levels = national_levels(sales)
    pool = national_pool(sales, places, split, levels)
    print(f"Worked out {levels.height:,} price levels and {pool.height:,} sales to compare with.")

    def batch(group: list[str]) -> Batch:
        def make() -> tuple[pl.DataFrame, pl.DataFrame]:
            region = read_areas(sales, places, group)
            homes = homes_as_of(region, split, national=national, areas=group, levels=levels,
                                pool=pool)  # fmt: skip
            return homes, recent_sales(region, split, areas=group)

        return make

    about = {"as_of": as_of(split)[1], "trained_on": vars(split), "counties": "all",
             "batches": groups}  # fmt: skip
    load_batches([batch(g) for g in groups], about, swap=swap)
    print("Done." if swap else "Done: new tables ready. Put them in use with swap-in.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="houseprices")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("prepare", help="turn the official CSV into a smaller file")
    p.add_argument("source", type=Path)
    p.add_argument("target", type=Path)
    e = commands.add_parser("evaluate", help="train on the past and score later sales")
    e.add_argument("sales", type=Path)
    e.add_argument("postcodes", type=Path)
    e.add_argument("--model", choices=["neural", "trees"], default="neural")
    e.add_argument("--save", type=Path, help="write the results as JSON")
    e.add_argument("--track", action="store_true", help="record the run in MLflow")
    x = commands.add_parser("export", help="train the Keras model and save it as ONNX")
    x.add_argument("sales", type=Path)
    x.add_argument("postcodes", type=Path)
    x.add_argument("folder", type=Path)
    x.add_argument("--period", choices=list(DEVELOPMENT), default="Jul-Aug 2026")
    x.add_argument("--track", action="store_true", help="record the run in MLflow")
    h = commands.add_parser("load-homes", help="load homes and recent sales into PostgreSQL")
    h.add_argument("sales", type=Path)
    h.add_argument("postcodes", type=Path)
    h.add_argument("--period", choices=list(DEVELOPMENT), default="Jul-Aug 2026")
    h.add_argument("--county", action="append", help="only these counties (repeatable)")
    n = commands.add_parser("load-country", help="load every home, in batches of postcode areas")
    n.add_argument("sales", type=Path)
    n.add_argument("postcodes", type=Path)
    n.add_argument("--period", choices=list(DEVELOPMENT), default=list(DEVELOPMENT)[-1])
    n.add_argument("--most", type=int, default=4_200_000, help="sales read per batch")
    n.add_argument("--no-swap", action="store_true", help="leave the new tables for swap-in")
    dm = commands.add_parser("district-map", help="the home page's map of prices by district")
    dm.add_argument("sales", type=Path)
    dm.add_argument("postcodes", type=Path)
    dm.add_argument("--out", type=Path, default=Path("site/public/districts.json"))
    dm.add_argument(
        "--preview", type=Path, default=Path("site/public/preview.png"), help="link-preview picture"
    )
    fx = commands.add_parser("fixture-db", help="a small copy of the database for the API's tests")
    fx.add_argument("--out", type=Path, default=Path("api/HousePrices.Tests/fixture/database.sql"))
    fx.add_argument("--pg-bin", type=Path, required=True, help="the folder holding pg_dump")
    commands.add_parser("swap-in", help="put tables from load-country --no-swap in use")
    commands.add_parser("ask-setup", help='build what "Ask the data" may read, and its login')
    for name, what in (("eval-ask", "questions"), ("eval-listings", "listings")):
        e = commands.add_parser(name, help=f"test an AI feature of the running API on its {what}")
        e.add_argument("--url", default="http://localhost:5080")
        e.add_argument(
            "--items",
            type=Path,
            default=Path(f"evals/{'ask' if what == 'questions' else 'listings'}.json"),
        )
        e.add_argument("--out", type=Path, default=Path(f"results/{name.replace('-', '_')}.json"))
        if name == "eval-ask":
            e.add_argument(
                "--regrade", action="store_true", help="grade the last run's answers again"
            )
    lt = commands.add_parser("load-test", help="how much traffic the running API takes")
    lt.add_argument("--url", default="http://localhost:5080")
    lt.add_argument("--steps", default="1,4,16,32,64", help="visitors at once, step by step")
    lt.add_argument("--seconds", type=float, default=20)
    lt.add_argument("--out", type=Path, default=Path("results/load_test.json"))
    lt.add_argument(
        "--homes", type=int, default=2000, help="how many homes to visit; few stay cached"
    )
    k = commands.add_parser("check-loaded", help="Python's estimates for some loaded homes")
    k.add_argument("--model", type=Path, default=Path("model"))
    k.add_argument("--out", type=Path, default=Path("model/loaded_check.json"))
    k.add_argument("--count", type=int, default=300)
    args = parser.parse_args()

    if args.command == "prepare":
        prepare(args.source, args.target)
        return
    if args.command == "check-loaded":
        from .serving import check_loaded

        check_loaded(args.model, args.out, args.count)
        print(f"Wrote Python's estimates for {args.count} loaded homes to {args.out}.")
        return
    if args.command == "load-country":
        load_country(args.sales, args.postcodes, args.period, args.most, not args.no_swap)
        return
    if args.command in ("eval-ask", "eval-listings"):
        from . import ai_eval

        if args.command == "eval-ask" and args.regrade:
            print(json.dumps(ai_eval.regrade_ask(args.url, args.out), indent=1))
            return
        run = ai_eval.eval_ask if args.command == "eval-ask" else ai_eval.eval_listings
        print(json.dumps(run(args.url, args.items, args.out), indent=1))
        return
    if args.command == "load-test":
        from .loadtest import run as load_test

        steps = [int(n) for n in args.steps.split(",")]
        load_test(args.url, steps, args.seconds, args.out, args.homes)
        return
    if args.command == "ask-setup":
        from .serving import ask_setup

        ask_setup()
        return
    if args.command == "district-map":
        from .district_map import preview, write

        print(json.dumps(write(args.sales, args.postcodes, args.out)))
        preview(args.out, args.preview)
        return
    if args.command == "fixture-db":
        from .fixture_db import SECTORS, build

        print(json.dumps(build(args.out, SECTORS, args.pg_bin)))
        return
    if args.command == "swap-in":
        from .serving import swap_in

        swap_in()
        return
    if args.command == "load-homes":
        load_homes(args.sales, args.postcodes, args.period, args.county)
        return
    sales = add_location(add_keys(pl.read_parquet(args.sales)), pl.read_parquet(args.postcodes))
    if args.command == "export":
        export(sales, args.period, args.folder, args.track)
        return
    saved = {}
    for period, split in DEVELOPMENT.items():
        model = make_model(args.model)
        results = evaluate(sales, split, model)
        if args.track:
            settings = getattr(model, "settings", {})
            params = {"model": args.model, "period": period, **vars(split), **settings}
            if epochs := getattr(model, "epochs", None):
                params["epochs"] = epochs
            record(f"{args.model} {period}", params, results)
        saved[period] = {"split": vars(split), "results": results}
        print(f"\n{period}")
        for name, r in results.items():
            print(
                f"  {name:32s} {r['sales']:>7,.0f} sales  typical miss {r['typical_miss']:.1%}  "
                f"within 10% {r['within_10']:.0%}  range right {r['range_right']:.1%}  "
                f"range width {r['range_width']:.0%}"
            )
    if args.save:
        args.save.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
