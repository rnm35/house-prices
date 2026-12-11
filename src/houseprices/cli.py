import argparse
import json
from pathlib import Path

import polars as pl

from .evaluate import DEVELOPMENT, Model, evaluate
from .location import add_location
from .model import PriceModel
from .sales import add_keys, prepare


def make_model(name: str) -> Model:
    if name == "trees":
        return PriceModel()
    from .neural import NeuralModel  # slow to import

    return NeuralModel()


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
    args = parser.parse_args()

    if args.command == "prepare":
        prepare(args.source, args.target)
        return
    sales = add_location(add_keys(pl.read_parquet(args.sales)), pl.read_parquet(args.postcodes))
    saved = {}
    for period, split in DEVELOPMENT.items():
        results = evaluate(sales, split, make_model(args.model))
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
