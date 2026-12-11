"""Find and download HM Land Registry's files."""

import os
from dataclasses import dataclass
from datetime import date
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.request import Request, urlopen

BASE = "https://price-paid-data.publicdata.landregistry.gov.uk"
FULL_URL = f"{BASE}/pp-complete.csv"
CHANGES_URL = f"{BASE}/pp-monthly-update-new-version.csv"
CHUNK = 1 << 20


class BadFileError(Exception):
    """A file that must not be loaded."""


@dataclass(frozen=True)
class Release:
    url: str
    released: date
    size: int


def latest(url: str) -> Release:
    """What's published at this address now, without downloading it."""
    with urlopen(Request(url, method="HEAD"), timeout=60) as reply:
        released = parsedate_to_datetime(reply.headers["Last-Modified"]).date()
        return Release(url, released, int(reply.headers["Content-Length"]))


def download(release: Release, folder: Path) -> Path:
    """Fetch a release once. A part-finished download is never mistaken for a whole one."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{release.released}.csv"
    if target.exists() and target.stat().st_size == release.size:
        return target
    part = target.with_suffix(".part")
    with urlopen(release.url, timeout=60) as reply, part.open("wb") as out:
        if (size := int(reply.headers["Content-Length"])) != release.size:
            raise BadFileError(f"file changed while downloading: {release.size} -> {size} bytes")
        while chunk := reply.read(CHUNK):
            out.write(chunk)
    if (got := part.stat().st_size) != release.size:
        part.unlink()
        raise BadFileError(f"expected {release.size} bytes, got {got}")
    os.replace(part, target)
    return target
