"""Tests of the two AI features against the running API: "Ask the data" on 100 questions and
"Read a listing" on 100 invented listings.

Both call the real model, so each run costs a little (see the totals they print). Run the API
with high limits, for example Ai__DailyLimit=1000 and Ai__PerVisitorHourly=1000.
"""

import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

JUDGE_MODEL = "claude-opus-5-5"  # grades the open questions: stronger than the model graded
PRICES = {  # dollars per million tokens: input, output, cache read
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}

NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(million|m\b|k\b|thousand)?", re.IGNORECASE
)


def numbers(text: str) -> list[float]:
    """Every number in an answer: "£1.2m", "245,800", "52%" and "£450k" all count."""
    found = []
    for whole, part, scale in NUMBER.findall(text):
        value = float(whole.replace(",", "") + (part or ""))
        scale = (scale or "").lower()
        if scale in ("million", "m"):
            value *= 1_000_000
        elif scale in ("k", "thousand"):
            value *= 1_000
        found.append(value)
    return found


def has_number(text: str, expected: float, rel: float, absolute: float = 0.0) -> bool:
    allowed = max(rel * abs(expected), absolute, 0.5)
    return any(abs(value - expected) <= allowed for value in numbers(text))


def _plain(name: str) -> str:
    return re.sub(r"[^A-Z0-9 ]", "", name.upper().replace("&", "AND")).strip()


def has_name(text: str, name: str) -> bool:
    """A district or place named, allowing "Westminster" for CITY OF WESTMINSTER."""
    words, wanted = f" {_plain(text)} ", _plain(name)
    short = re.sub(r"^CITY OF ", "", wanted)
    return f" {wanted} " in words or f" {short} " in words


def _post(url: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(
        url, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, {"problem": error.read().decode(errors="replace")}


def _asker_dsn() -> str:
    env = os.environ
    return (
        f"host={env.get('PGHOST', 'localhost')} port={env.get('PGPORT', '5432')} "
        f"dbname={env['PGDATABASE']} user=asker password={env['ASKER_PASSWORD']}"
    )


def _cost(tokens: dict[str, int], model: str) -> float:
    """Dollars: input counts only uncached tokens; writing the cache costs 1.25 times input."""
    rates = PRICES.get(model, (0.0, 0.0, 0.0))
    paid = (
        tokens["input"] * rates[0]
        + tokens.get("cacheWrite", 0) * rates[0] * 1.25
        + tokens["output"] * rates[1]
        + tokens.get("cacheRead", 0) * rates[2]
    )
    return paid / 1_000_000


def _judge(client: Any, prompt: str) -> tuple[bool, str]:
    """A pass or fail and a short reason, from the stronger model."""
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["passed", "reason"],
        "properties": {"passed": {"type": "boolean"}, "reason": {"type": "string"}},
    }
    response = client.beta.messages.create(
        model=JUDGE_MODEL,
        max_tokens=2000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": prompt}],
    )
    if response.stop_reason == "refusal":
        return False, "the grader refused"
    text = "".join(b.text for b in response.content if b.type == "text")
    graded = json.loads(text)
    return bool(graded["passed"]), str(graded["reason"])


def _plain_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


ASK_JUDGE = """You grade answers from a tool that answers questions about house sales in England
and Wales (June 2024 to May 2026, Land Registry data) by running SQL. Decide whether the answer
meets the expectation. Be fair: different reasonable choices (a slightly different distance or
area) are fine if the answer says what it did and its figures are right for that choice. Invented
figures, or figures that clearly disagree with the reference, fail.

<question>{question}</question>
<expectation>{expect}</expectation>
<reference_rows>{reference}</reference_rows>
<queries_the_tool_ran>
Every row each query returned to the tool ("more": true means rows past these weren't shown to
it either).
{queries}
</queries_the_tool_ran>
<answer>{answer}</answer>"""


def eval_ask(url: str, questions: Path, out: Path, workers: int = 4) -> dict[str, Any]:
    import psycopg

    items = json.loads(questions.read_text(encoding="utf-8"))
    with psycopg.connect(_asker_dsn()) as db:
        for item in items:
            rows = db.execute(item["sql"]).fetchall() if item.get("sql") else []
            item["reference"] = [[_plain_value(v) for v in row] for row in rows]

    def run(item: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        status, answer = _post(f"{url}/api/ask", {"question": item["question"]})
        return {**item, "status": status, "seconds": round(time.perf_counter() - started, 1),
                "answer": answer}  # fmt: skip

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(run, items))

    grade_ask(results)
    return _summarise(results, out, "ask", _model(url))


def grade_ask(results: list[dict[str, Any]]) -> None:
    """Marks each answer passed or not, with why. The judge sees every row the model saw."""
    import anthropic

    client = anthropic.Anthropic()
    for result in results:
        text = result["answer"].get("answer", "") if result["status"] == 200 else ""
        if result["status"] != 200:
            result["passed"], result["why"] = False, f"HTTP {result['status']}"
        elif result["kind"] == "number":
            rel, absolute = result["rel"], result.get("abs", 0)
            row = result["reference"][0]
            misses = [v for v in row if not has_number(text, float(v), rel, absolute)]
            result["passed"] = not misses
            result["why"] = f"missing {misses}" if misses else "all figures found"
        elif result["kind"] == "names":
            wanted = [str(row[0]) for row in result["reference"]]
            misses = [n for n in wanted if not has_name(text, n)]
            result["passed"] = not misses
            result["why"] = f"missing {misses}" if misses else "all named"
        else:
            queries = [
                {"sql": q["sql"], "problem": q.get("problem"), "rows": q["rows"], "more": q["more"]}
                for q in result["answer"].get("queries", [])
            ]
            result["passed"], result["why"] = _judge(client, ASK_JUDGE.format(
                question=result["question"], expect=result["expect"],
                reference=json.dumps(result["reference"][:15]), queries=json.dumps(queries),
                answer=text))  # fmt: skip


def regrade_ask(url: str, out: Path) -> dict[str, Any]:
    """Grades the answers of an earlier run again, without asking the questions again."""
    results = json.loads(out.read_text(encoding="utf-8"))["results"]
    grade_ask(results)
    return _summarise(results, out, "ask", _model(url))


def _model(url: str) -> str:
    """The model the API says it uses."""
    with urllib.request.urlopen(f"{url}/api/ai", timeout=30) as response:
        return str(json.load(response)["model"])


def _summarise(
    results: list[dict[str, Any]], out: Path, feature: str, model: str
) -> dict[str, Any]:
    tokens = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
    for result in results:
        used = (result.get("answer") or {}).get("tokens") or (result.get("read") or {}).get(
            "tokens"
        )
        for key in tokens:
            tokens[key] += (used or {}).get(key, 0)
    kinds: dict[str, list[bool]] = {}
    for result in results:
        kinds.setdefault(result.get("kind", feature), []).append(bool(result["passed"]))
    seconds = sorted(r["seconds"] for r in results)
    summary = {
        "feature": feature,
        "model": model,
        "count": len(results),
        "passed": sum(r["passed"] for r in results),
        "by_kind": {k: {"count": len(v), "passed": sum(v)} for k, v in sorted(kinds.items())},
        "median_seconds": seconds[len(seconds) // 2],
        "slowest_seconds": seconds[-1],
        "tokens": tokens,
        "cost_dollars": round(_cost(tokens, model), 4),
        "cost_per_use_dollars": round(_cost(tokens, model) / len(results), 5),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    report = json.dumps({"summary": summary, "results": results}, indent=1)
    out.write_text(report + "\n", encoding="utf-8")
    return summary


DETAILS = [
    "type",
    "tenure",
    "bedrooms",
    "asking_price",
    "floor_area_sqm",
    "lease_years_left",
    "postcode",
]


def _same(field: str, got: Any, want: Any) -> bool:
    if want is None or got is None:
        return got == want
    if field == "floor_area_sqm":
        return abs(float(got) - float(want)) <= max(1.0, 0.02 * float(want))
    if field == "lease_years_left":
        return abs(int(got) - int(want)) <= 1  # a year either way: when in the year it's read
    if field == "postcode":
        return str(got).replace(" ", "").upper() == str(want).replace(" ", "").upper()
    return got == want


def eval_listings(url: str, listings: Path, out: Path, workers: int = 4) -> dict[str, Any]:
    items = json.loads(listings.read_text(encoding="utf-8"))

    def run(item: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        status, read = _post(f"{url}/api/listing", {"text": item["text"]})
        return {**item, "status": status, "seconds": round(time.perf_counter() - started, 1),
                "read": read}  # fmt: skip

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(run, items))

    flags = {"right": 0, "missed": 0, "wrong": 0}
    fields = {f: [0, 0] for f in DETAILS}  # right, of
    for result in results:
        if result["status"] != 200:
            result["passed"], result["why"] = False, f"HTTP {result['status']}"
            for field in DETAILS:
                fields[field][1] += 1
            flags["missed"] += len(result["expect"]["flags"])
            continue
        got = result["read"]["details"]
        want = result["expect"]["details"]
        wrong = []
        for field in DETAILS:
            right = _same(field, got.get(_camel(field)), want.get(field))
            fields[field][0] += right
            fields[field][1] += 1
            if not right:
                wrong.append(f"{field}: {got.get(_camel(field))!r} not {want.get(field)!r}")
        found = {f["flag"] for f in result["read"]["flags"]}
        expected = set(result["expect"]["flags"])
        flags["right"] += len(found & expected)
        flags["missed"] += len(expected - found)
        flags["wrong"] += len(found - expected)
        if expected - found:
            wrong.append(f"missed {sorted(expected - found)}")
        if found - expected:
            wrong.append(f"wrongly flagged {sorted(found - expected)}")
        result["passed"], result["why"] = not wrong, "; ".join(wrong) or "all right"

    summary = _summarise(results, out, "listing", _model(url))
    caught = flags["right"] / max(1, flags["right"] + flags["missed"])
    correct = flags["right"] / max(1, flags["right"] + flags["wrong"])
    summary["flags"] = {**flags, "recall": round(caught, 3), "precision": round(correct, 3)}
    summary["fields"] = {f: round(r / max(1, n), 3) for f, (r, n) in fields.items()}
    data = json.loads(out.read_text(encoding="utf-8"))
    data["summary"] = summary
    out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return summary


def _camel(field: str) -> str:
    head, *rest = field.split("_")
    return head + "".join(w.title() for w in rest)
