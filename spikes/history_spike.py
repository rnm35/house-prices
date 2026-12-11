"""Does a home's previous sale price make the estimate useful?

uv run --no-project --python 3.12 --with polars,scikit-learn python -I -X utf8 history_test.py data
Targets set beforehand: typical miss below 9%, typical 80% range below 35% of the estimate.
Same homes and dates as location_test.py. Sales in Sep 2026 are an extra check, unseen until now.
Every "history" value comes from sales before Jan 2025, plus the home's own sales to Apr 2026.
"""
import pathlib, sys
import numpy as np, polars as pl
from sklearn.ensemble import HistGradientBoostingRegressor as GB
D = pathlib.Path(sys.argv[1]); c = pl.col
COLS = "id price date postcode type new tenure paon saon street locality town district county cat status".split()
pq = D / "history.parquet"
if not pq.exists():
    lf = pl.scan_csv(D / "pp-complete.csv", has_header=False, infer_schema=False, new_columns=COLS)
    (lf.filter((c("cat") == "A") & c("type").is_in(["D", "S", "T", "F"]) & (c("postcode").fill_null("") != ""))
       .select("id", c("price").cast(pl.Int64), c("date").str.slice(0, 10).str.to_date(), "postcode", "type", "new", "tenure", "paon", "saon", "street", "district", "county")
       .sink_parquet(pq))
d = pl.read_parquet(pq).filter(c("price") >= 1000).sort("id")
print("history rows", d.height, d["date"].min(), d["date"].max())
d = d.with_columns(c("price").cast(float).log().alias("y"), ((c("date").dt.year() - 2025) * 12 + c("date").dt.month()).alias("month"),
    (c("date").dt.year() * 4 + (c("date").dt.month() - 1) // 3).alias("q"), c("postcode").str.extract(r"^([A-Z]+)").alias("area"),
    (c("postcode") + "|" + c("paon").fill_null("") + "|" + c("saon").fill_null("") + "|" + c("street").fill_null("")).alias("home"),
    c("postcode").str.split(" ").list.first().alias("out"), c("postcode").str.slice(0, c("postcode").str.len_chars() - 2).alias("sec"), (c("type") + c("tenure")).alias("k"))
# Local price level by postcode area, type and quarter, so old prices can be brought up to date.
lev = d.group_by("area", "type", "q").agg(c("y").median().alias("lev"), pl.len().alias("n")).filter(c("n") >= 5).drop("n")
d = d.join(lev, on=["area", "type", "q"], how="left", maintain_order="left").with_columns((c("y") - c("lev")).alias("rel"))
cur = d.filter((c("new") == "N") & (c("month") >= 1) & (c("month") <= 21)).with_row_index("rid")
# The home's own earlier sales (30+ days before, and no later than Apr 2026).
own = d.select("home", c("date").alias("pdate"), c("rel").alias("prel"), c("y").alias("py"), c("new").alias("pnew"), c("month").alias("pmonth"), c("type").alias("ptype"))
h = (cur.select("rid", "home", "date").join(own, on="home")
     .filter((c("pdate") < c("date") - pl.duration(days=30)) & (c("pmonth") <= 16) & c("prel").is_not_null()).sort("rid", "pdate"))
h = h.group_by("rid", maintain_order=True).agg(c("prel").last(), c("py").last(), c("pdate").last(), (c("pnew").last() == "Y").cast(float).alias("pnew"), c("prel").mean().alias("prel_mean"), pl.len().alias("n_prev"))
cur = cur.join(h, on="rid", how="left", maintain_order="left")
now = lev.select("area", "type", (c("q") + 2).alias("q"), c("lev").alias("now"))   # price level two quarters ago: known at the time
cur = cur.join(now, on=["area", "type", "q"], how="left", maintain_order="left")
cur = cur.with_columns((c("now") + c("prel")).alias("updated"), (c("now") + c("prel_mean")).alias("updated_mean"), ((c("date") - c("pdate")).dt.total_days() / 365.25).alias("years"))
old = d.filter(c("month") <= 0)
for g in ("postcode", "sec"):   # neighbours' history, before 2025
    cur = cur.join(old.group_by(g, "type").agg(c("rel").mean().alias("hist_" + g), pl.len().alias("hn_" + g)), on=[g, "type"], how="left", maintain_order="left")
cur = cur.with_columns((c("district") + "|" + c("k")).alias("g1"), (c("out") + "|" + c("k")).alias("g2"), (c("sec") + "|" + c("k")).alias("g3"), (c("street").fill_null("?") + "|" + c("sec")).alias("g4"), c("postcode").alias("g5"), (c("postcode") + "|" + c("k")).alias("g6"))
LEVELS = [("k", 1), ("g1", 10), ("g2", 8), ("g3", 5), ("g4", 3), ("g5", 2), ("g6", 1.5)]
def encode(src, dst):
    m = src["y"].mean(); s = src.with_columns(pl.lit(m).alias("e")); t = dst.with_columns(pl.lit(m).alias("e"))
    for g, w in LEVELS:
        a = s.group_by(g).agg((c("y") - c("e")).sum().alias("r"), pl.len().alias("n_" + g)).with_columns((c("r") / (c("n_" + g) + w)).alias("r"))
        f = lambda x: (x.join(a, on=g, how="left", maintain_order="left").with_columns((c("e") + c("r").fill_null(0)).alias("e"), c("n_" + g).fill_null(0)).with_columns(c("e").alias("e_" + g)).drop("r"))
        s, t = f(s), f(t)
    return t
tr, ca, te = (cur.filter(c("month").is_between(a, b)) for a, b in [(1, 16), (17, 18), (19, 21)])
tr = tr.with_columns(pl.Series("fold", np.random.default_rng(0).integers(0, 5, tr.height)))
TR = pl.concat([encode(tr.filter(c("fold") != k), tr.filter(c("fold") == k)) for k in range(5)])
CA, TE = encode(tr, ca), encode(tr, te)
BASE = ["t", "fh", "flat"] + ["e_" + g for g, _ in LEVELS] + ["n_" + g for g, _ in LEVELS]
NEIGH = ["now", "hist_postcode", "hn_postcode", "hist_sec", "hn_sec"]
PREV = ["updated", "updated_mean", "prel", "py", "years", "pnew", "n_prev"]
def X(q, f):
    q = q.with_columns(c("type").replace_strict({v: i for i, v in enumerate("DSTF")}, return_dtype=pl.Float64).alias("t"), (c("tenure") == "F").cast(float).alias("fh"), (c("saon").fill_null("") != "").cast(float).alias("flat"))
    return q.select(pl.col(f).cast(pl.Float64)).to_numpy()
y, yc = TE["y"].to_numpy(), CA["y"].to_numpy(); price = np.exp(y)
jul = (TE["month"] <= 20).to_numpy(); has = TE["prel"].is_not_null().to_numpy(); hasc = CA["prel"].is_not_null().to_numpy()
yrs = TE["years"].fill_null(999).to_numpy()
print("learn", tr.height, "range", ca.height, "test Jul-Aug", jul.sum(), "Sep", (~jul).sum(), "| test homes with a previous sale", round(100 * has[jul].mean(), 1), "%")
def line(n, e, m, lo=None, hi=None, p=None):
    s = f"  {n:34s} n {m.sum():6d}  miss {100*np.median(e[m]):.1f}%  in10 {100*(e[m]<=.1).mean():.0f}%  in20 {100*(e[m]<=.2).mean():.0f}%"
    if lo is not None: s += f"  range right {100*((y[m]>=lo[m])&(y[m]<=hi[m])).mean():.1f}%  width {100*np.median((np.exp(hi[m])-np.exp(lo[m]))/np.exp(p[m])):.0f}%"
    print(s)
up = TE["updated"].to_numpy(); e = np.abs(np.exp(up) / price - 1); print("No ML: previous price updated for local trend"); line("homes with a previous sale", np.where(np.isnan(e), 9, e), jul & has & ~np.isnan(e))
kw = dict(max_iter=300, learning_rate=.06, max_leaf_nodes=63, min_samples_leaf=50, random_state=0, categorical_features=[0])
for name, f in [("Location only", BASE), ("Location + neighbours' history", BASE + NEIGH), ("+ the home's own previous price", BASE + NEIGH + PREV)]:
    a, b, t = X(TR, f), X(CA, f), X(TE, f); P = {}
    for q in (.1, .5, .9):
        m = GB(loss="quantile", quantile=q, **kw).fit(a, TR["y"].to_numpy()); P[q] = (m.predict(b), m.predict(t))
    s = np.maximum(P[.1][0] - yc, yc - P[.9][0])
    adj = np.where(has, np.quantile(s[hasc], .8), np.quantile(s[~hasc], .8)); lo, hi, p = P[.1][1] - adj, P[.9][1] + adj, P[.5][1]
    e = np.abs(np.exp(p) / price - 1); print(name)
    line("all homes, Jul-Aug", e, jul, lo, hi, p); line("all homes, Sep", e, ~jul, lo, hi, p)
    line("with a previous sale", e, jul & has, lo, hi, p); line("no previous sale", e, jul & ~has, lo, hi, p)
for a, b in [(0, 3), (3, 5), (5, 10), (10, 20), (20, 40)]: line(f"last sold {a}-{b} years ago", e, jul & (yrs >= a) & (yrs < b), lo, hi, p)
for t in "DSTF": line("type " + t, e, jul & (TE["type"] == t).to_numpy(), lo, hi, p)
i = np.argsort(np.where(jul & has, np.abs(p - np.log(295000)), 99))[:4000]; print("example ~£295k, previous sale: £%.0f to £%.0f" % (np.exp(np.median(lo[i])), np.exp(np.median(hi[i]))))
np.savez(D / "history_result.npz", y=y, p=p, lo=lo, hi=hi, jul=jul, has=has)
