"""Can we estimate a sale price from location and type alone? (the weakest case)

uv run --no-project --python 3.12 --with polars,scikit-learn python -I -X utf8 location_test.py data
Existing homes, standard sales, England and Wales. Learn from sales to Apr 2026, set the width of
the range on May-Jun, score once on Jul-Aug 2026. No settings were tuned on the Jul-Aug sales.
"""
import sys
import numpy as np, polars as pl
from sklearn.ensemble import HistGradientBoostingRegressor as GB

d = pl.read_csv(sys.argv[1] + "/pp-202*.csv", has_header=False, infer_schema=False)
d.columns = "id price date postcode type new tenure paon saon street locality town district county cat status".split()
d = (d.filter((pl.col("cat") == "A") & (pl.col("new") == "N") & pl.col("type").is_in(["D", "S", "T", "F"]) & (pl.col("postcode").fill_null("") != ""))
      .with_columns(pl.col("price").cast(float).log().alias("y"), pl.col("date").str.slice(0, 7).alias("ym"))
      .with_columns(((pl.col("ym").str.slice(0, 4).cast(int) - 2025) * 12 + pl.col("ym").str.slice(5, 2).cast(int)).alias("month"))
      .filter(pl.col("month") <= 20).sort("id").with_row_index("rid"))
c = pl.col
d = d.with_columns((c("type") + c("tenure")).alias("k"), c("postcode").str.split(" ").list.first().alias("out"))
d = d.with_columns((c("district") + "|" + c("k")).alias("g1"), (c("out") + "|" + c("k")).alias("g2"),
    c("postcode").str.slice(0, c("postcode").str.len_chars() - 2).alias("sec"))
d = d.with_columns((c("sec") + "|" + c("k")).alias("g3"), (c("street").fill_null("?") + "|" + c("sec")).alias("g4"), c("postcode").alias("g5"), (c("postcode") + "|" + c("k")).alias("g6"))
LEVELS = [("k", 1), ("g1", 10), ("g2", 8), ("g3", 5), ("g4", 3), ("g5", 2), ("g6", 1.5)]

def encode(src, dst):
    """Average price at each level, broad to narrow, each pulled towards the level above."""
    m = src["y"].mean(); s = src.with_columns(pl.lit(m).alias("e")); t = dst.with_columns(pl.lit(m).alias("e"))
    for g, w in LEVELS:
        a = s.group_by(g).agg((c("y") - c("e")).sum().alias("r"), pl.len().alias("n_" + g)).with_columns((c("r") / (c("n_" + g) + w)).alias("r"))
        f = lambda x: (x.join(a, on=g, how="left", maintain_order="left").with_columns((c("e") + c("r").fill_null(0)).alias("e"), c("n_" + g).fill_null(0)).with_columns(c("e").alias("e_" + g)).drop("r"))
        s, t = f(s), f(t)
    return t
tr, ca, te = (d.filter(c("month").is_between(a, b)) for a, b in [(1, 16), (17, 18), (19, 20)])
fold = np.random.default_rng(0).integers(0, 5, tr.height); tr = tr.with_columns(pl.Series("fold", fold))
TR = pl.concat([encode(tr.filter(c("fold") != k), tr.filter(c("fold") == k)) for k in range(5)])
CA, TE = encode(tr, ca), encode(tr, te)
codes = {v: i for i, v in enumerate("DSTF")}
def X(q):
    q = q.with_columns(c("type").replace_strict(codes, return_dtype=pl.Float64).alias("t"), (c("tenure") == "F").cast(float).alias("fh"), (c("saon").fill_null("") != "").cast(float).alias("flat"))
    return q.select(["t", "fh", "flat"] + ["e_" + g for g, _ in LEVELS] + ["n_" + g for g, _ in LEVELS]).to_numpy().astype(float)
print("sales: learn", tr.height, "range", ca.height, "test", te.height)
kw = dict(max_iter=300, learning_rate=.06, max_leaf_nodes=63, min_samples_leaf=50, random_state=0, categorical_features=[0])
P = {}
for q in (.1, .5, .9):
    m = GB(loss="quantile", quantile=q, **kw).fit(X(TR), TR["y"].to_numpy()); P[q] = (m.predict(X(CA)), m.predict(X(TE)))
yc, y = CA["y"].to_numpy(), TE["y"].to_numpy(); price = np.exp(y)
med = tr.group_by("g3").agg(c("y").median().alias("m3")); md = tr.group_by("g1").agg(c("y").median().alias("m1"))
bl = TE.join(md, on="g1", how="left", maintain_order="left").join(med, on="g3", how="left", maintain_order="left").with_columns(c("m1").fill_null(tr["y"].median()))
def score(n, p):
    e = np.abs(np.exp(p) / price - 1); print(f"{n:45s} typical miss {100*np.median(e):.1f}%  within 10%: {100*(e<=.1).mean():.0f}%  within 20%: {100*(e<=.2).mean():.0f}%"); return e
score("Same type in the district (median)", bl["m1"].to_numpy())
score("Same type in the postcode sector (median)", bl["m3"].fill_null(c("m1") if False else bl["m1"]).to_numpy())
score("Location averages, broad to narrow", TE["e_g6"].to_numpy())
e = score("scikit-learn model", P[.5][1])
s = np.maximum(P[.1][0] - yc, yc - P[.9][0]); adj = np.quantile(s, .8)
lo, hi = P[.1][1] - adj, P[.9][1] + adj; cov = (y >= lo) & (y <= hi)
print(f"80% range: right {100*cov.mean():.1f}% of the time; adjustment {adj:+.3f}; typical width {100*np.median((np.exp(hi)-np.exp(lo))/np.exp(P[.5][1])):.0f}% of the estimate")
med_p = np.median(price); i = np.argsort(np.abs(P[.5][1] - np.log(med_p)))[:5000]
print(f"around the median price: £{np.exp(np.median(P[.5][1][i])):,.0f}, range £{np.exp(np.median(lo[i])):,.0f} to £{np.exp(np.median(hi[i])):,.0f}")
T = TE.select("type", "county").with_columns(pl.Series("e", e), pl.Series("cov", cov), pl.Series("w", np.exp(hi - lo)))
print(T.group_by("type").agg(pl.len(), c("e").median().round(3), c("cov").mean().round(3)).sort("type").rows())
r = T.group_by("county").agg(pl.len().alias("n"), c("e").median().round(3), c("cov").mean().round(3)).filter(c("n") >= 500).sort("e"); print(r.head(4).rows(), r.tail(4).rows())
print("signed bias", round(float(np.median(np.exp(P[.5][1]) / price - 1)), 4), "test homes with a same-postcode sale:", round(float((TE["n_g5"] > 0).mean()), 3))
h = (c("postcode") + "|" + c("paon").fill_null("") + "|" + c("saon").fill_null(""))
print("test homes also sold Jan 2025-Apr 2026:", round(te.with_columns(h.alias("h"))["h"].is_in(tr.with_columns(h.alias("h"))["h"].to_list()).mean(), 4))
