"""Try versions of the Keras model on the three older periods (a-c); d is the check."""

import sys
import time

import numpy as np
import polars as pl

from houseprices.neural import SETTINGS, NeuralModel

# The starting point, so these stay the same whatever the package now uses.
BASE = SETTINGS | {
    "layers": (256, 128, 64), "rate": 1e-3, "max_epochs": 20, "area_penalty": 1e-6,
}  # fmt: skip
VERSIONS = {
    "small, no areas": {"areas": (), "layers": (128, 64)},
    "base": {},
    "bigger": {"layers": (512, 256, 128)},
    "bigger, slower": {"layers": (512, 256, 128), "rate": 3e-4, "max_epochs": 40},
    "dropout": {"layers": (512, 256, 128), "dropout": 0.1},
    "big batches": {"layers": (512, 256, 128), "batch": 8192, "max_epochs": 40},
    "areas held back": {"layers": (512, 256, 128), "area_penalty": 1e-4},
    "held back, slower": {"layers": (512, 256, 128), "area_penalty": 1e-4, "rate": 3e-4, "max_epochs": 40},
    "held back more": {"layers": (512, 256, 128), "area_penalty": 1e-3},
    "held back, more, slower": {"layers": (512, 256, 128), "area_penalty": 1e-3, "rate": 3e-4, "max_epochs": 40},
    "held back, big batches": {"layers": (512, 256, 128), "area_penalty": 1e-4, "batch": 8192, "max_epochs": 40},
}
periods = sys.argv[1]
for name in sys.argv[2:] or VERSIONS:
    start, out, ep = time.time(), [], []
    for s in periods:
        tr, ad, te = (pl.read_parquet(f"data/exp/{s}_{p}.parquet") for p in ("learn", "adjust", "test"))
        m = NeuralModel(settings=BASE | VERSIONS[name]).fit(tr, ad)
        low, mid, high = m.predict(te)
        y = te["y"].to_numpy()
        out.append((np.median(np.abs(np.exp(mid - y) - 1)), np.mean((y >= low) & (y <= high)),
                    np.median(np.exp(high - mid) - np.exp(low - mid))))  # fmt: skip
        ep.append(m.epochs)
    r = 100 * np.array(out)
    print(f"{name:18s} mean {r[:, 0].mean():.2f} | miss {r[:, 0].round(2)} right {r[:, 1].round(1)} "
          f"width {r[:, 2].round(1)} epochs {ep} {time.time() - start:.0f}s", flush=True)  # fmt: skip
