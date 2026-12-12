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
    args = parser.parse_args()

    if args.command == "prepare":
        prepare(args.source, args.target)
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
