# ruff: noqa: E501  (the facts read best a line each)
"""Writes listings.json: 100 invented estate agents' listings, each with what reading it should find.

The facts and warning signs of each listing are chosen here, so the right answers are known; a
model only writes the listing's words from them. Some listings mention a warning sign's subject
to say it doesn't apply ("not in a flood zone", "lease extended to 999 years"), which must not be
flagged. Check the file by eye before relying on it: each listing should say what its "expect"
says, and nothing else alarming.

Needs ANTHROPIC_API_KEY; costs about a dollar. The addresses are made up: the listings invent
problems (knotweed, flood risk, cladding...), which mustn't be pinned on real homes. Each keeps
a real town and postcode district from a home in the local database (read as the asker login),
so it reads naturally, but gets a street that doesn't exist in that town and a postcode that
doesn't exist anywhere (checked against Code-Point Open, every live postcode in Great Britain).
"""

import json
import os
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import anthropic
import psycopg

WRITER = "claude-opus-5-5"
TODAY_YEAR = 2026
random.seed(2026_12)

FLAGS = {
    "short_lease": "the lease has under 85 years left (state the years left, or the original term and start year)",
    "shared_ownership": "it is shared ownership: only a share (say 40%) is for sale, with rent on the rest",
    "retirement": "it is a retirement property for over-60s (or over-55s)",
    "auction": "it is sold by auction (or modern method of auction with a reservation fee)",
    "cash_buyers_only": "it is for cash buyers only, as it may not be mortgageable",
    "non_standard_construction": "it is of non-standard construction (timber frame, Airey concrete or steel frame: pick one)",
    "needs_work": "it needs full modernisation or renovation",
    "high_ground_rent": "the ground rent is high or rising (over £250 a year, or doubling every 10 or 25 years)",
    "high_service_charge": "the service charge is over £3,000 a year (give the figure)",
    "cladding": "the building has cladding issues or no EWS1 form",
    "flood_risk": "it has flooded before or is in a flood risk zone",
    "japanese_knotweed": "Japanese knotweed has been found in the garden or next door, with a treatment plan",
    "occupancy_restriction": "it has an agricultural occupancy tie or local occupancy restriction",
    "sitting_tenant": "it is sold with a sitting tenant in place",
}
FLAT_ONLY = {"high_service_charge", "cladding"}
LEASE_ONLY = {"short_lease", "high_ground_rent"}
REASSURANCES = {
    "short_lease": "the lease was recently extended to 999 years",
    "flood_risk": "it is not in a flood risk area and has never flooded",
    "needs_work": "it was fully renovated last year and needs no work",
    "cash_buyers_only": "it is suitable for mortgage buyers",
    "cladding": "the building has an EWS1 form rated A1 with no cladding issues",
    "japanese_knotweed": "a survey found no Japanese knotweed",
    "auction": "it is a normal private treaty sale, not an auction",
    "high_ground_rent": "the ground rent is a peppercorn",
}
STYLES = [
    "a polished Rightmove-style description with a headline and a few paragraphs",
    "short bullet points of key features followed by two sentences",
    "a chatty, informal private-seller advert with one or two small typos",
    "a dense single paragraph in estate agent jargon",
    "a brief auction catalogue entry",
]
PRICES = {
    "D": (250_000, 900_000),
    "S": (140_000, 450_000),
    "T": (90_000, 400_000),
    "F": (80_000, 350_000),
}
TYPE_WORDS = {
    "D": ["detached house", "detached bungalow", "detached cottage"],
    "S": ["semi-detached house", "semi-detached bungalow"],
    "T": ["mid-terrace house", "end of terrace house", "town house"],
    "F": ["flat", "apartment", "maisonette", "ground floor flat"],
}


STREET_NAMES = [
    "Larchmere",
    "Brindlewood",
    "Kestrel Fold",
    "Thornbury Rise",
    "Marlowe",
    "Fenwick",
    "Ashcombe",
    "Hollin Bank",
    "Wrenfield",
    "Copperbeech",
    "Saltmarsh",
    "Elderwood",
    "Merriden",
    "Oakhanger",
    "Blackthorn",
    "Willowmere",
    "Harebell",
    "Stonechat",
    "Quarrybank",
    "Linnet",
    "Coldharbour Fields",
    "Sedgemoor View",
    "Bramblegate",
    "Foxglove",
]
STREET_KINDS = [
    "Road",
    "Lane",
    "Close",
    "Way",
    "Gardens",
    "Drive",
    "Crescent",
    "Avenue",
    "Grove",
    "Court",
]


def made_up(
    real: list[tuple[str, str, str, str]], db: psycopg.Connection[Any], postcodes: set[str]
) -> list[tuple[str, str, str, str]]:
    """The same towns and postcode districts, with a street and postcode that don't exist."""
    rng = random.Random(1612)
    out = []
    for number, _street, town, postcode in real:
        while True:
            street = f"{rng.choice(STREET_NAMES)} {rng.choice(STREET_KINDS)}"
            taken = db.execute(
                "select 1 from sales where district = upper(%s) and street = upper(%s) limit 1",
                (town, street),
            ).fetchone()
            if not taken:
                break
        outward = postcode.split()[0]
        while True:
            inward = f"{rng.randint(1, 9)}{rng.choice('ABDEFGHJLNPQRSTUWXYZ')}{rng.choice('ABDEFGHJLNPQRSTUWXYZ')}"
            if f"{outward}{inward}" not in postcodes:
                break
        out.append((number, street, town, f"{outward} {inward}"))
    return out


def homes(count: int) -> list[tuple[str, str, str, str]]:
    """Addresses to write listings for: house number, street, town and postcode, made up."""
    import pyarrow.parquet as pq

    env = os.environ
    dsn = (
        f"host={env.get('PGHOST', 'localhost')} port={env.get('PGPORT', '5432')} "
        f"dbname={env['PGDATABASE']} user=asker password={env['ASKER_PASSWORD']}"
    )
    postcodes = set(
        pq.read_table("data/postcodes.parquet", columns=["postcode_key"])[
            "postcode_key"
        ].to_pylist()
    )
    with psycopg.connect(dsn) as db:
        rows = db.execute(
            "select paon, street, district, postcode from sales "
            "where paon ~ '^[0-9]+$' and street <> '' and coalesce(saon, '') = '' and postcode <> '' "
            "order by md5(postcode || paon) limit %s",
            (count,),
        ).fetchall()
        postcodes |= {
            r[0].replace(" ", "") for r in db.execute("select distinct postcode from sales")
        }
        real = [(p, s.title(), d.title(), c) for p, s, d, c in rows]
        return made_up(real, db, postcodes)


def spec(n: int, home: tuple[str, str, str, str]) -> dict[str, Any]:
    kind = random.choice("DSSTTTFFFF")
    if kind == "F":
        tenure = "F" if random.random() < 0.15 else "L"  # share of freehold
    else:
        tenure = "L" if random.random() < 0.12 else "F"
    allowed = [
        f
        for f in FLAGS
        if (kind == "F" or f not in FLAT_ONLY) and (tenure == "L" or f not in LEASE_ONLY)
    ]
    count = random.choices([0, 1, 2, 3], weights=[30, 40, 22, 8])[0]
    flags = random.sample(allowed, count)
    # Leases and flats have their own warning signs, which a random pick rarely reaches.
    for flag, chance in (
        ("short_lease", 0.35),
        ("high_ground_rent", 0.12),
        ("high_service_charge", 0.12),
        ("cladding", 0.08),
    ):
        if flag in allowed and flag not in flags and random.random() < chance:
            flags.append(flag)
    reassure = [
        r for r in REASSURANCES if r not in flags and (tenure == "L" or r not in LEASE_ONLY)
    ]
    reassure = random.sample(reassure, 1) if random.random() < 0.35 and reassure else []

    lease = None
    lease_text = None
    if tenure == "L":
        if "short_lease" in flags:
            if random.random() < 0.4:
                term, start = random.choice([(99, 1972), (99, 1980), (125, 1925), (99, 1965)])
                lease = term - (TODAY_YEAR - start)
                lease_text = f"a {term}-year lease from {start} (do not state the years left)"
            else:
                lease = random.choice([52, 61, 68, 74, 79, 83])
                lease_text = f"{lease} years left on the lease"
        elif "short_lease" in reassure:
            lease, lease_text = 999, "999 years left on the lease (recently extended)"
        elif random.random() < 0.7:
            lease = random.choice([90, 106, 118, 125, 150, 189, 245, 980, 999])
            lease_text = f"{lease} years left on the lease"
    low, high = PRICES[kind]
    price = round(random.randint(low, high), -3 if random.random() < 0.5 else -4)
    if "shared_ownership" in flags:
        price = round(price * 0.4, -3)  # the share's price
    bedrooms = random.choice([1, 1, 2, 2, 3]) if kind == "F" else random.choice([2, 3, 3, 3, 4, 5])
    area = None
    area_text = None
    if random.random() < 0.45:
        sqm = round(random.uniform(40, 70) if kind == "F" else random.uniform(65, 190), 1)
        if random.random() < 0.5:
            sqft = round(sqm * 10.764)
            area, area_text = round(sqft / 10.764, 1), f"{sqft} sq ft"
        else:
            area, area_text = sqm, f"{sqm} square metres"
    number, street, town, postcode = home
    with_postcode = random.random() < 0.6
    return {
        "id": n,
        "style": random.choice(STYLES if "auction" in flags else STYLES[:4]),
        "type_words": random.choice(TYPE_WORDS[kind]),
        "address": f"{number} {street}, {town}",
        "postcode": postcode if with_postcode else None,
        "flags": flags,
        "reassure": reassure,
        "facts": {
            "price": price,
            "bedrooms": bedrooms,
            "area_text": area_text,
            "lease_text": lease_text,
            "tenure": {"F": "freehold" if kind != "F" else "share of freehold", "L": "leasehold"}[
                tenure
            ],
        },
        "expect": {
            "details": {
                "type": kind,
                "tenure": tenure,
                "bedrooms": bedrooms,
                "asking_price": price,
                "floor_area_sqm": area,
                "lease_years_left": lease,
                "postcode": postcode if with_postcode else None,
            },
            "flags": sorted(flags),
        },
    }


def brief(item: dict[str, Any]) -> str:
    facts = item["facts"]
    lines = [
        f"Write an invented UK estate agent's listing as {item['style']}, 70 to 200 words.",
        f"The home: a {facts['bedrooms']}-bedroom {item['type_words']} at {item['address']}"
        + (f", postcode {item['postcode']}." if item["postcode"] else " (give no postcode)."),
        f"Asking price £{facts['price']:,}"
        + (" (the price of the share)." if "shared_ownership" in item["flags"] else "."),
        f"Tenure: {facts['tenure']}.",
    ]
    if facts["lease_text"]:
        lines.append(f"Lease: {facts['lease_text']}.")
    if facts["area_text"]:
        lines.append(f"Floor area: {facts['area_text']}.")
    for flag in item["flags"]:
        lines.append(f"It must clearly say that {FLAGS[flag]}.")
    for flag in item["reassure"]:
        lines.append(f"It should mention, as reassurance, that {REASSURANCES[flag]}.")
    lines.append(
        "Say nothing else that a buyer would see as a warning sign: no other lease, tenure, "
        "construction, condition, flooding, auction or occupancy problems. Use only the facts "
        "given for price, size, bedrooms, tenure and lease. Reply with the listing text only."
    )
    return "\n".join(lines)


def write(client: anthropic.Anthropic, item: dict[str, Any]) -> str:
    response = client.beta.messages.create(
        model=WRITER,
        max_tokens=2000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": brief(item)}],
    )
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"listing {item['id']}: stopped for {response.stop_reason}")
    return "".join(b.text for b in response.content if b.type == "text").strip()


def main() -> None:
    items = [spec(n, home) for n, home in enumerate(homes(100), 1)]
    assert len(items) == 100, len(items)
    client = anthropic.Anthropic()
    with ThreadPoolExecutor(4) as pool:
        texts = list(pool.map(lambda item: write(client, item), items))
    out = [
        {
            "id": item["id"],
            "text": text,
            "expect": item["expect"],
            "address": item["address"],
            "reassure": item["reassure"],
        }
        for item, text in zip(items, texts, strict=True)
    ]
    Path(__file__).with_name("listings.json").write_text(
        json.dumps(out, indent=1) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(out)} listings.")


if __name__ == "__main__":
    main()
