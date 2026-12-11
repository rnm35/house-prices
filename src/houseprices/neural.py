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
SETTINGS: dict[str, Any] = {
    "layers": (512, 256, 128), "dropout": 0.0, "batch": 2048, "rate": 3e-4, "max_epochs": 40,
    "patience": 3, "area_penalty": 1e-3, "areas": tuple(AREAS),
}  # fmt: skip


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
        self._prepare(learn)
        x, y = self._inputs(learn), learn["y"].to_numpy() - simple_guess(learn)
        self.scale = float(np.median(np.abs(y))) or 1.0
        y = (y / self.scale).astype("float32")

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
        out = self.net.predict(self._inputs(d), batch_size=16384, verbose=0)
        low, mid, high = (out.astype(float) * self.scale + simple_guess(d)[:, None]).T
        return low, mid, high

    def _numbers(self, d: pl.DataFrame) -> Array:
        x = matrix(d, self.features)
        squash = [f.endswith(COUNTS) for f in self.features]
        x[:, squash] = np.log1p(np.maximum(x[:, squash], 0))
        return x

    def _prepare(self, learn: pl.DataFrame) -> None:
        x = self._numbers(learn)
        self.middle, self.spread = np.nanmean(x, 0), np.nanstd(x, 0)
        self.spread[self.spread == 0] = 1
        self.sometimes_missing = np.isnan(x).any(0)
        self.known: dict[str, pl.DataFrame] = {}
        for area in self.settings["areas"]:
            common = learn.group_by(area).len().filter(pl.col("len") >= MIN_SALES_IN_AREA)
            names = common.select(area).drop_nulls().sort(area)
            self.known[area] = names.with_row_index("_code", offset=1)  # 0 means unknown

    def _inputs(self, d: pl.DataFrame) -> dict[str, Any]:
        x = self._numbers(d)
        missing = np.isnan(x[:, self.sometimes_missing])
        x = np.nan_to_num(np.clip((x - self.middle) / self.spread, -6, 6))
        inputs: dict[str, Any] = {"numbers": np.hstack([x, missing]).astype("float32")}
        for area, known in self.known.items():
            coded = d.select(area).join(known, on=area, how="left", maintain_order="left")
            inputs[area] = coded["_code"].fill_null(0).to_numpy().astype("int32")
        return inputs

    def _build(self) -> Any:
        import keras
        from keras import layers, ops

        keras.utils.set_random_seed(self.seed)
        s = self.settings
        numbers = keras.Input(
            (len(self.features) + int(self.sometimes_missing.sum()),), name="numbers"
        )
        inputs, parts = {"numbers": numbers}, [numbers]
        for area, known in self.known.items():
            inputs[area] = keras.Input((), dtype="int32", name=area)
            describe = layers.Embedding(
                known.height + 1, AREAS[area], name=f"about_{area}",
                embeddings_regularizer=keras.regularizers.L2(s["area_penalty"]),
            )  # fmt: skip
            parts.append(describe(inputs[area]))
        x = layers.Concatenate()(parts) if len(parts) > 1 else numbers
        for size in s["layers"]:
            x = layers.Dense(size, activation="gelu")(x)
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
