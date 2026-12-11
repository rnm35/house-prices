"""Save scikit-learn's predictions for every period, to compare and blend."""

import numpy as np
import polars as pl

from houseprices.model import PriceModel

for s in "abcd":
    tr, ad, te = (pl.read_parquet(f"data/exp/{s}_{p}.parquet") for p in ("learn", "adjust", "test"))
    m = PriceModel().fit(tr, ad)
    np.savez(f"data/exp/{s}_trees.npz", adjust=np.array(m._raw(ad)), test=np.array(m._raw(te)))
    print(s, "saved", flush=True)
