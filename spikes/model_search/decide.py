"""scikit-learn, Keras and a 50/50 blend, on every period."""

import numpy as np
import polars as pl

from houseprices.model import RangeSetter
from houseprices.neural import NeuralModel

rng = np.random.default_rng(0)
for s in "abcd":
    tr, ad, te = (pl.read_parquet(f"data/exp/{s}_{p}.parquet") for p in ("learn", "adjust", "test"))
    z = np.load(f"data/exp/{s}_trees.npz")
    raw = {"trees": (z["adjust"], z["test"])}
    for seed in (0, 1) if s in "ad" else (0,):
        m = NeuralModel(seed=seed).fit(tr, ad)
        raw[f"keras{seed}"] = (np.array(m._raw(ad)), np.array(m._raw(te)))
    raw["blend"] = tuple((x + w) / 2 for x, w in zip(raw["trees"], raw["keras0"], strict=True))
    y, before = te["y"].to_numpy(), (te["earlier_sales"] > 0).to_numpy()
    miss = {}
    for name, (on_adjust, on_test) in raw.items():
        r = RangeSetter()
        r.fit(ad, *on_adjust)
        low, mid, high = r.apply(te, *on_test)
        miss[name] = np.abs(np.exp(mid - y) - 1)
        width = np.median(np.exp(high - mid) - np.exp(low - mid))
        right = np.mean((y >= low) & (y <= high))
        i = rng.integers(0, len(y), (300, len(y))) if name != "trees" else None
        ci = "" if i is None else np.percentile(
            [100 * (np.median(miss[name][k]) - np.median(miss["trees"][k])) for k in i], [2.5, 97.5]).round(2)
        print(f"{s} {name:7s} miss {100*np.median(miss[name]):.2f} (sold before {100*np.median(miss[name][before]):.2f}, "
              f"not {100*np.median(miss[name][~before]):.2f}) in10 {100*np.mean(miss[name]<=.1):.1f} right {100*right:.1f} "
              f"width {100*width:.1f} vs trees {ci}", flush=True)  # fmt: skip
