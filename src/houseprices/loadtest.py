"""How much traffic the API takes before it slows down.

Simulated visitors, with no pause between requests, do what people do on the site: search for
an address, open a home's estimate, and look at its similar sales. The number of visitors is
stepped up, and each step records requests a second, response times and errors. The AI pages
are left out: each use costs money and they are limited to 20 a day anyway.
"""

from __future__ import annotations

import http.client
import json
import random
import statistics
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

# What a visit does, and how often: a search for every two estimates opened, roughly.
WEIGHTS = {"search": 5, "estimate": 3, "similar": 2}


def sample(count: int = 2000) -> tuple[list[int], list[str]]:
    """Homes to open, and searches to type, taken from the loaded homes."""
    import psycopg

    with psycopg.connect("") as db:
        rows = db.execute(
            "select id, postcode, paon, street from homes tablesample system (0.03) limit %s",
            (count,),
        ).fetchall()
    ids = [row[0] for row in rows]
    searches = []
    for _, postcode, paon, street in rows:
        if street and paon and random.random() < 0.5:
            searches.append(f"{paon} {street}".lower())
        else:
            searches.append(postcode.lower())
    return ids, searches


class Visitor(threading.Thread):
    """One simulated visitor, keeping its connection open between requests like a browser."""

    def __init__(self, url: str, ids: list[int], searches: list[str], stop: threading.Event):
        super().__init__(daemon=True)
        self.parts = urllib.parse.urlsplit(url)
        self.ids, self.searches, self.stop = ids, searches, stop
        self.results: list[tuple[str, float, int]] = []  # (what, seconds, status)
        self.random = random.Random()

    def _connect(self) -> http.client.HTTPConnection:
        return http.client.HTTPConnection(
            self.parts.hostname or "localhost", self.parts.port, timeout=30
        )

    def run(self) -> None:
        connection = self._connect()
        kinds, weights = list(WEIGHTS), list(WEIGHTS.values())
        while not self.stop.is_set():
            what = self.random.choices(kinds, weights)[0]
            if what == "search":
                query = urllib.parse.quote(self.random.choice(self.searches))
                path = f"/api/addresses?q={query}&limit=10"
            elif what == "estimate":
                path = f"/api/homes/{self.random.choice(self.ids)}"
            else:
                path = f"/api/homes/{self.random.choice(self.ids)}/similar-sales?limit=10"
            started = time.perf_counter()
            try:
                connection.request("GET", path)
                response = connection.getresponse()
                response.read()
                status = response.status
            except (OSError, http.client.HTTPException):
                status = 0
                connection.close()
                connection = self._connect()
            self.results.append((what, time.perf_counter() - started, status))
        connection.close()


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(p / 100 * len(values)))]


def step(
    url: str, visitors: int, seconds: float, ids: list[int], searches: list[str]
) -> dict[str, Any]:
    """Runs `visitors` at once for `seconds` and sums up what happened."""
    stop = threading.Event()
    crowd = [Visitor(url, ids, searches, stop) for _ in range(visitors)]
    for visitor in crowd:
        visitor.start()
    time.sleep(seconds)
    stop.set()
    for visitor in crowd:
        visitor.join(timeout=35)
    results = [r for v in crowd for r in v.results]
    ok = [r for r in results if r[2] == 200]
    summary: dict[str, Any] = {
        "visitors": visitors,
        "requests": len(results),
        "per_second": round(len(results) / seconds, 1),
        "errors": len(results) - len(ok),
        "median_ms": round(statistics.median([r[1] for r in ok]) * 1000, 1) if ok else None,
        "p95_ms": round(_percentile([r[1] for r in ok], 95) * 1000, 1),
        "p99_ms": round(_percentile([r[1] for r in ok], 99) * 1000, 1),
        "by_kind_p95_ms": {
            kind: round(_percentile([r[1] for r in ok if r[0] == kind], 95) * 1000, 1)
            for kind in WEIGHTS
        },
    }
    return summary


def run(
    url: str, steps: list[int], seconds: float, out: Path, homes: int = 2000
) -> list[dict[str, Any]]:
    ids, searches = sample(homes)
    # Warm up: first requests pay for loading and caches. With few homes, every one gets read
    # into memory first, so the steps measure the API rather than the disk.
    step(url, 4, 5 if homes > 500 else 30, ids, searches)
    summaries = []
    for visitors in steps:
        summary = step(url, visitors, seconds, ids, searches)
        print(json.dumps(summary), flush=True)
        summaries.append(summary)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {"url": url, "homes": homes, "seconds_per_step": seconds, "steps": summaries},
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    return summaries
