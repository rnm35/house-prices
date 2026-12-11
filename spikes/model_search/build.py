"""Build features for four past test periods, saved so model ideas can be tried quickly."""

import sys
import time
import zipfile

import numpy as np
import polars as pl
from scipy.spatial import cKDTree

from houseprices.evaluate import Split
from houseprices.features import add_history, add_neighbours, price_levels
from houseprices.model import own_averages, place_averages
from houseprices.months import month_index
from houseprices.sales import add_keys

c = pl.col
SPLITS = {
    "a": Split("2024-01", "2025-05", "2025-07", "2025-08"),
    "b": Split("2024-05", "2025-09", "2025-11", "2025-12"),
    "c": Split("2024-09", "2026-01", "2026-03", "2026-04"),
    "d": Split("2025-01", "2026-05", "2026-07", "2026-08"),
}


def postcodes() -> pl.DataFrame:
    z = zipfile.ZipFile("data/raw/postcodes/codepo.zip")
    parts = [
        pl.read_csv(z.read(n), has_header=False, infer_schema=False).select(
            c("column_0").str.replace_all(" ", "").alias("pc"),
            c("column_1").cast(pl.Int32).alias("quality"),
            c("column_2").cast(pl.Float64).alias("east"),
            c("column_3").cast(pl.Float64).alias("north"),
        )
        for n in z.namelist()
        if "/CSV/" in n and n.endswith(".csv")
    ]
    return pl.concat(parts).filter(c("quality") < 90).drop("quality")


def rolling_level(sales: pl.DataFrame, place: str) -> pl.DataFrame:
    """Average log price over four quarters ending at each quarter."""
    g = sales.group_by(place, "type", "quarter").agg(c("y").sum().alias("s"), pl.len().alias("n"))
    g = pl.concat([g.with_columns(c("quarter") + k) for k in range(4)])
    g = g.group_by(place, "type", "quarter").agg(c("s").sum(), c("n").sum())
    return g.filter(c("n") >= 20).select(place, "type", "quarter", (c("s") / c("n")).alias("lev"))


def trends(t: pl.DataFrame, sales: pl.DataFrame) -> pl.DataFrame:
    t = t.with_columns(
        pl.min_horizontal(
            (c("last_date").dt.year() * 4 + (c("last_date").dt.month() - 1) // 3).cast(pl.Int32),
            c("known_quarter").cast(pl.Int32),
        ).alias("last_q")
    )
    for place in ("outward", "district"):
        lev = rolling_level(sales, place).with_columns(c("quarter").cast(pl.Int32))
        now = lev.rename({"quarter": "known_quarter", "lev": "_now"})
        then = lev.rename({"quarter": "last_q", "lev": "_then"})
        t = t.with_columns(c("known_quarter").cast(pl.Int32))
        t = t.join(now, on=[place, "type", "known_quarter"], how="left", maintain_order="left")
        t = t.join(then, on=[place, "type", "last_q"], how="left", maintain_order="left")
        t = t.with_columns((c("last_y") + c("_now") - c("_then")).alias(f"updated_{place}"))
        t = t.drop("_now", "_then")
    return t


def nearby(t: pl.DataFrame, pool: pl.DataFrame, levels: pl.DataFrame, trained_to: int):
    """Recent sales of the same type closest to each home."""
    out = []
    for (known_to, kind), group in t.group_by("known_to", "type"):
        q = (known_to + 1) // 3 - 1
        now = levels.filter(c("quarter") == q).rename({"level": "now"}).drop("quarter")
        near = pool.filter(
            c("month").is_between(known_to - 23, known_to) & (c("type") == kind)
        ).with_columns(pl.min_horizontal("quarter", pl.lit(q)).alias("q"))
        near = (
            near.join(levels, left_on=["area", "type", "q"], right_on=["area", "type", "quarter"])
            .join(now, on=["area", "type"])
            .with_columns((c("y") - c("level") + c("now")).alias("price_now"))
        )
        g = group.filter(c("east").is_not_null())
        if near.height < 100 or not g.height:
            continue
        d, i = cKDTree(near.select("east", "north").to_numpy()).query(
            g.select("east", "north").to_numpy(), k=30, workers=-1
        )
        p = near["price_now"].to_numpy()[i]
        w = 1 / (d + 50)
        feats = {
            "row": g["row"],
            "near_10": (p[:, :10] * w[:, :10]).sum(1) / w[:, :10].sum(1),
            "near_30": (p * w).sum(1) / w.sum(1),
            "near_spread": p.std(1),
            "near_km": d[:, 9] / 1000,
        }
        rep = near.filter(c("drift").is_not_null())
        if rep.height >= 100:
            d, i = cKDTree(rep.select("east", "north").to_numpy()).query(
                g.select("east", "north").to_numpy(), k=30, workers=-1
            )
            feats["near_drift"] = np.median(rep["drift"].to_numpy()[i], axis=1)
        out.append(pl.DataFrame(feats))
    return t.join(pl.concat(out, how="diagonal"), on="row", how="left", maintain_order="left")


def main() -> None:
    sales = add_keys(pl.read_parquet("data/sales.parquet"))
    sales = sales.with_columns(c("postcode").str.replace_all(" ", "").alias("pc"))
    sales = sales.join(postcodes(), on="pc", how="left", maintain_order="left")
    levels = price_levels(sales)
    recent = sales.filter((c("month") >= month_index("2021-10")) & (c("new") == "N"))
    pool = add_history(recent, sales, trained_to=10**6).with_columns(
        (c("y") - c("updated_last")).alias("drift")
    )
    pool = pool.filter(c("east").is_not_null()).select(
        "month", "quarter", "type", "area", "y", "east", "north", "drift"
    )
    for name in sys.argv[1:] or SPLITS:
        start = time.time()
        split = SPLITS[name]
        split.check()
        a, b, cc, d = (month_index(m) for m in vars(split).values())
        homes = sales.filter((c("new") == "N") & c("month").is_between(a, d))
        homes = add_history(homes, sales, trained_to=b - 1)
        homes = add_neighbours(homes, sales, (a - 3 + 1) // 3 * 3 - 1)
        homes = nearby(trends(homes, sales), pool, levels, b - 1)
        parts = [
            homes.filter(c("month").is_between(x, y - 1)) for x, y in ((a, b), (b, cc), (cc, d + 1))
        ]
        learn = own_averages(parts[0])
        for part, data in (("learn", learn), ("adjust", place_averages(parts[0], parts[1])),
                           ("test", place_averages(parts[0], parts[2]))):  # fmt: skip
            data.write_parquet(f"data/exp/{name}_{part}.parquet")
        print(name, [p.height for p in parts], "located", homes["east"].is_not_null().mean(),
              f"{time.time() - start:.0f}s", flush=True)  # fmt: skip


main()
