"""The home page's map: every postcode sector's median sale price over the last year (a sector is
a district plus the first figure of the rest, like DH5 9), as dots at the sector's middle, written
as a JSON file the site serves itself. Sectors rather than districts, so the dots fill the country:
large rural districts left gaps."""

import json
from datetime import timedelta
from pathlib import Path

import polars as pl

WIDTH = 1000  # the map's width in its own units; the height follows the shape
FEWEST = 5  # sales a sector needs in the year to get a median


def districts(sales: pl.DataFrame, postcodes: pl.DataFrame) -> tuple[pl.DataFrame, dict]:
    """Each sector's median price and sales over the year to the latest sale, placed at the
    middle of its postcodes (British National Grid metres). The column is still called district."""
    latest = sales["date"].max()
    start = latest - timedelta(days=365)  # type: ignore[operator]
    recent = (
        sales.filter(pl.col("date") > start, pl.col("postcode").is_not_null())
        .with_columns(
            district=pl.col("postcode").str.slice(0, pl.col("postcode").str.len_chars() - 2)
        )
        .group_by("district")
        .agg(median=pl.col("price").median(), sales=pl.len())
        .filter(pl.col("sales") >= FEWEST)
    )
    middles = (
        postcodes.with_columns(
            district=pl.col("postcode_key").str.slice(0, pl.col("postcode_key").str.len_chars() - 3)
            + " "
            + pl.col("postcode_key").str.slice(pl.col("postcode_key").str.len_chars() - 3, 1)
        )
        .group_by("district")
        .agg(east=pl.col("east").mean(), north=pl.col("north").mean())
    )
    found = recent.join(middles, on="district").sort("district")
    return found, {"from": str(start + timedelta(days=1)), "to": str(latest)}  # type: ignore[operator]


def write(sales_file: Path, postcodes_file: Path, out: Path) -> dict:
    found, period = districts(pl.read_parquet(sales_file), pl.read_parquet(postcodes_file))
    west, east = found["east"].min(), found["east"].max()
    south, north = found["north"].min(), found["north"].max()
    scale = WIDTH / (east - west)  # type: ignore[operator]
    height = round((north - south) * scale)  # type: ignore[operator]
    # Five shades, each with a fifth of the districts, so the whole range of colours is used.
    bands = [round(found["median"].quantile(q, "nearest")) for q in (0.2, 0.4, 0.6, 0.8)]  # type: ignore[arg-type]
    rows = [
        [d, round((e - west) * scale), round((north - n) * scale), round(m), s]  # type: ignore[operator]
        for d, e, n, m, s in found.select(
            "district", "east", "north", "median", "sales"
        ).iter_rows()
    ]
    answer = {**period, "width": WIDTH, "height": height, "bands": bands, "districts": rows}
    out.write_text(json.dumps(answer, separators=(",", ":")), encoding="utf-8")
    return {**period, "districts": len(rows), "bands": bands, "bytes": out.stat().st_size}


SHADES = ["#f6d9a8", "#efa83f", "#c97f17", "#8f560e", "#4a2905"]  # as on the site


def preview(map_file: Path, out: Path, fonts: Path = Path("C:/Windows/Fonts")) -> None:
    """The picture shown when the site's link is shared (1200 x 630): headline beside map."""
    from PIL import Image, ImageDraw, ImageFont

    data = json.loads(map_file.read_text(encoding="utf-8"))

    def font(name: str, size: int):
        try:
            return ImageFont.truetype(str(fonts / name), size)
        except OSError:
            return ImageFont.load_default(size)

    image = Image.new("RGB", (1200, 630), "#f4f6f8")
    draw = ImageDraw.Draw(image)
    scale = 570 / data["height"]
    left = 1200 - 40 - data["width"] * scale
    for _, x, y, median, _ in data["districts"]:
        shade = sum(median > b for b in data["bands"])
        cx, cy, r = left + x * scale, 30 + y * scale, 2.1
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=SHADES[shade])
    ink, muted, accent = "#1d2733", "#56616e", "#8f560e"
    draw.text((70, 70), "House prices", font=font("segoeuib.ttf", 34), fill=accent)
    draw.multiline_text(
        (70, 150), "What would\nit sell for?", font=font("segoeuib.ttf", 76), fill=ink, spacing=8
    )
    draw.multiline_text(
        (70, 355),
        "Estimates for any home in England\nand Wales, from Land Registry sales,\n"
        "checked each month in public.",
        font=font("segoeui.ttf", 32),
        fill=muted,
        spacing=10,
    )
    draw.text((70, 530), "houseprices.manrajsandhu.dev", font=font("segoeuib.ttf", 30), fill=accent)
    image.save(out, optimize=True)
