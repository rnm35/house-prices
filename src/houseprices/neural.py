"""A Keras alternative to `PriceModel`, which also learns a short description of each area.

Needs the `neural` dependency group: `uv sync --group neural`.
"""

import os
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import polars as pl

from .model import FEATURES, QUANTILES, Array, RangeSetter, matrix, simple_guess

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

AREAS = {"district": 8, "outward": 8, "sector": 8}  # name: numbers used to describe each area
MIN_SALES_IN_AREA = 20
COUNTS = ("_n", "_sales", "near_km", "years_since")  # squashed, as a few are huge
CLIP = 6  # standardised inputs are limited to this many spreads from the middle
SETTINGS: dict[str, Any] = {
    "layers": (512, 256, 128), "dropout": 0.0, "batch": 2048, "rate": 3e-4, "max_epochs": 40,
    "patience": 3, "area_penalty": 1e-3, "areas": tuple(AREAS),
}  # fmt: skip


@dataclass
class Preparation:
    """Turns sales into the network's inputs. Saved with the model for other code to use."""

    features: list[str]
    middle: list[float]
    spread: list[float]
    sometimes_missing: list[bool]
    areas: dict[str, list[str]]  # names in code order; code 0 means not seen often enough
    scale: float  # the network predicts the gap from the simple guess, divided by this

    @classmethod
    def learn(cls, d: pl.DataFrame, features: list[str], areas: list[str]) -> "Preparation":
        x = numbers(d, features)
        spread = np.nanstd(x, 0)
        spread[spread == 0] = 1
        known = {}
        for area in areas:
            common = d.group_by(area).len().filter(pl.col("len") >= MIN_SALES_IN_AREA)
            known[area] = common[area].drop_nulls().sort().to_list()
        gap = d["y"].to_numpy() - simple_guess(d)
        return cls(
            features, np.nanmean(x, 0).tolist(), spread.tolist(), np.isnan(x).any(0).tolist(),
            known, float(np.median(np.abs(gap))) or 1.0,
        )  # fmt: skip

    def inputs(self, d: pl.DataFrame) -> dict[str, Any]:
        x = numbers(d, self.features)
        missing = np.isnan(x[:, np.array(self.sometimes_missing)])
        x = (x - np.array(self.middle)) / np.array(self.spread)
        x = np.nan_to_num(np.clip(x, -CLIP, CLIP))
        inputs: dict[str, Any] = {"numbers": np.hstack([x, missing]).astype("float32")}
        for area, names in self.areas.items():
            codes = pl.DataFrame({area: names, "_code": range(1, len(names) + 1)})
            coded = d.select(area).join(codes, on=area, how="left", maintain_order="left")
            inputs[area] = coded["_code"].fill_null(0).to_numpy().astype("int32")
        return inputs

    def width(self) -> int:
        return len(self.features) + sum(self.sometimes_missing)


def numbers(d: pl.DataFrame, features: list[str]) -> Array:
    x = matrix(d, features)
    squash = [f.endswith(COUNTS) for f in features]
    x[:, squash] = np.log1p(np.maximum(x[:, squash], 0))
    return x


@dataclass
class NeuralModel:
    settings: dict[str, Any] = field(default_factory=lambda: dict(SETTINGS))
    features: list[str] = field(default_factory=lambda: list(FEATURES))
    seed: int = 0
    epochs: int = 0
    ranges: RangeSetter = field(default_factory=RangeSetter)

    def fit(self, learn: pl.DataFrame, adjust: pl.DataFrame) -> "NeuralModel":
        # Find how long to train using the newest two months, then start again with everything.
        newest = learn["month"].max()
        assert isinstance(newest, int)
        is_new = (learn["month"] >= newest - 1).to_numpy()
        self.prep = Preparation.learn(learn, self.features, list(self.settings["areas"]))
        x = self.prep.inputs(learn)
        y = ((learn["y"].to_numpy() - simple_guess(learn)) / self.prep.scale).astype("float32")

        import keras

        stop = keras.callbacks.EarlyStopping(patience=self.settings["patience"])
        trial = self._build()
        history = trial.fit(
            {k: v[~is_new] for k, v in x.items()}, y[~is_new],
            validation_data=({k: v[is_new] for k, v in x.items()}, y[is_new]),
            epochs=self.settings["max_epochs"], batch_size=self.settings["batch"],
            callbacks=[stop], verbose=0,
        )  # fmt: skip
        self.epochs = int(np.argmin(history.history["val_loss"])) + 1
        self.net = self._build()
        self.net.fit(
            x, y, epochs=self.epochs, batch_size=self.settings["batch"], verbose=0
        )  # fmt: skip
        self.ranges.fit(adjust, *self._raw(adjust))
        return self

    def predict(self, d: pl.DataFrame) -> tuple[Array, Array, Array]:
        return self.ranges.apply(d, *self._raw(d))

    def _raw(self, d: pl.DataFrame) -> tuple[Array, Array, Array]:
        out = self.net.predict(self.prep.inputs(d), batch_size=16384, verbose=0)
        return from_network(out, d, self.prep.scale)

    def _build(self) -> Any:
        import keras
        from keras import layers, ops

        keras.utils.set_random_seed(self.seed)
        s = self.settings
        given = keras.Input((self.prep.width(),), name="numbers")
        inputs, parts = {"numbers": given}, [given]
        for area, names in self.prep.areas.items():
            inputs[area] = keras.Input((), dtype="int32", name=area)
            describe = layers.Embedding(
                len(names) + 1, AREAS[area], name=f"about_{area}",
                embeddings_regularizer=keras.regularizers.L2(s["area_penalty"]),
            )  # fmt: skip
            parts.append(describe(inputs[area]))
        x = layers.Concatenate()(parts) if len(parts) > 1 else given
        for size in s["layers"]:
            # The tanh form of GELU, because ONNX can't export the exact one.
            x = layers.Dense(size, activation=lambda v: keras.activations.gelu(v, True))(x)
            if s["dropout"]:
                x = layers.Dropout(s["dropout"])(x)
        # The low and high ends are built as gaps from the middle, so they can't cross it.
        mid = layers.Dense(1)(x)
        below = layers.Dense(1, activation="softplus")(x)
        above = layers.Dense(1, activation="softplus")(x)
        out = layers.Concatenate()(
            [layers.Subtract()([mid, below]), mid, layers.Add()([mid, above])]
        )

        def loss(actual: Any, guess: Any) -> Any:
            """Being wrong costs more on the side each output is meant to guard."""
            gap = ops.reshape(actual, (-1, 1)) - guess
            q = cast(Any, ops.convert_to_tensor([QUANTILES], dtype=gap.dtype))
            return ops.mean(ops.maximum(q * gap, (q - 1) * gap), axis=-1)

        net = keras.Model(inputs, out)
        net.compile(keras.optimizers.Adam(s["rate"]), loss=loss)
        return net


def from_network(out: Any, d: pl.DataFrame, scale: float) -> tuple[Array, Array, Array]:
    """The network's three outputs as low, middle and high log prices."""
    low, mid, high = (np.asarray(out, dtype=float) * scale + simple_guess(d)[:, None]).T
    return low, mid, high
