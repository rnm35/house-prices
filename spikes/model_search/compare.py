"""Compare model ideas by typical miss. Choose on periods a-c; d is the check."""

import sys
import time

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingRegressor as GB

from houseprices.model import FEATURES, SETTINGS, matrix

TREND = ["updated_outward", "updated_district"]
NEAR = ["near_10", "near_30", "near_spread", "near_km", "near_drift"]
PRICES = [f for f in FEATURES if f.endswith("_y") and f != "last_y"] + [
    "updated_last", "updated_mean", "updated_outward", "updated_district", "near_10", "near_30",
    "level_now",
]  # fmt: skip


def anchor(d: pl.DataFrame) -> np.ndarray:
    """The best simple guess: the updated last price, or else the local average."""
    return d.select(pl.coalesce("updated_last", "postcode_kind_y")).to_numpy()[:, 0]


BIG = SETTINGS | {"max_iter": 800, "max_leaf_nodes": 127, "learning_rate": 0.05, "l2_regularization": 5, "max_features": 0.5}  # fmt: skip
IDEAS = {
    "0 current model": (FEATURES, False, SETTINGS),
    "1 predict the gap from a simple guess": (FEATURES, True, SETTINGS),
    "2 + local trends": (FEATURES + TREND, True, SETTINGS),
    "3 + nearby sales": (FEATURES + TREND + NEAR, True, SETTINGS),
    "4 + map position": (FEATURES + TREND + NEAR + ["east", "north"], True, SETTINGS),
    "5 + bigger model": (FEATURES + TREND + NEAR + ["east", "north"], True, BIG),
}


def features(d: pl.DataFrame, names: list[str], gap: bool) -> np.ndarray:
    x = matrix(d, names)
    if gap:
        a = anchor(d)
        for i, n in enumerate(names):
            if n in PRICES:
                x[:, i] -= a
    return x


for name, (feats, gap, kw) in IDEAS.items():
    if len(sys.argv) > 1 and name[0] not in sys.argv[1]:
        continue
    line, start = [], time.time()
    for s in "abcd":
        tr, te = (pl.read_parquet(f"data/exp/{s}_{p}.parquet") for p in ("learn", "test"))
        y, yt = tr["y"].to_numpy(), te["y"].to_numpy()
        off, offt = (anchor(tr), anchor(te)) if gap else (0, 0)
        m = GB(loss="quantile", quantile=0.5, **kw).fit(features(tr, feats, gap), y - off)
        miss = np.abs(np.exp(m.predict(features(te, feats, gap)) + offt - yt) - 1)
        b = (te["earlier_sales"] > 0).to_numpy()
        line.append((np.median(miss), np.median(miss[b]), np.median(miss[~b])))
    L = 100 * np.array(line)
    print(f"{name:40s} a-c {L[:3, 0].mean():.2f}  " + "  ".join(f"{v:.2f}" for v in L[:, 0])
          + f" | d: sold before {L[3, 1]:.2f}, not {L[3, 2]:.2f}  {time.time() - start:.0f}s", flush=True)  # fmt: skip
