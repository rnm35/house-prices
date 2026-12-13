"""Save a trained Keras model as ONNX plus the settings needed to use it, and load it back.

The loaded model needs only numpy and onnxruntime, as a service in another language would.
"""

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from .model import HOME_TYPES, PRICES, QUANTILES, Array, RangeSetter
from .neural import CLIP, COUNTS, NeuralModel, Preparation, from_network

NETWORK, SETTINGS, PARITY = "model.onnx", "model.json", "parity.json"
PARITY_ROWS = 500
MOST_DIFFERENT = 1e-4  # in log price, about 0.01%


def save(model: NeuralModel, folder: Path, sample: pl.DataFrame, about: dict[str, Any]) -> float:
    """Write the bundle, check ONNX agrees with Keras and return the largest difference."""
    folder.mkdir(parents=True, exist_ok=True)
    model.net.export(str(folder / NETWORK), format="onnx", verbose=False)
    settings = {
        "about": about,
        "preparation": asdict(model.prep),
        "ranges": model.ranges.to_dict(),
        "quantiles": QUANTILES,
        "home_types": HOME_TYPES,
        "relative_to_simple_guess": sorted(PRICES),
        "simple_guess": ["updated_last", "postcode_kind_y"],
        # How inputs are prepared, for code in other languages: see `Preparation.inputs`.
        "squashed": [f for f in model.features if f.endswith(COUNTS)],
        "clip": CLIP,
    }
    (folder / SETTINGS).write_text(json.dumps(settings, indent=1) + "\n", encoding="utf-8")

    keras_out, onnx_out = model.predict(sample), OnnxModel(folder).predict(sample)
    difference = max(float(np.max(np.abs(a - b))) for a, b in zip(keras_out, onnx_out, strict=True))
    if difference > MOST_DIFFERENT:
        raise ValueError(f"ONNX and Keras disagree by up to {difference:.2g}")

    # Examples for checking a version written in another language gives the same answers.
    rows = sample.head(PARITY_ROWS)
    needed = sorted({*model.features, "type", "tenure", "saon", "earlier_sales", *model.prep.areas}
                    - {"type_code", "freehold", "is_flat"})  # fmt: skip
    low, mid, high = (a[:PARITY_ROWS].tolist() for a in keras_out)
    examples = {"homes": rows.select(needed).to_dicts(), "low": low, "mid": mid, "high": high}
    (folder / PARITY).write_text(json.dumps(examples) + "\n", encoding="utf-8")
    return difference


class OnnxModel:
    def __init__(self, folder: Path) -> None:
        import onnxruntime

        settings = json.loads((folder / SETTINGS).read_text(encoding="utf-8"))
        self.prep = Preparation(**settings["preparation"])
        self.ranges = RangeSetter.from_dict(settings["ranges"])
        self.session = onnxruntime.InferenceSession(str(folder / NETWORK))

    def predict(self, d: pl.DataFrame) -> tuple[Array, Array, Array]:
        out = self.session.run(None, self.prep.inputs(d))[0]
        return self.ranges.apply(d, *from_network(out, d, self.prep.scale))
