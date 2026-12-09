"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
"""

from __future__ import annotations

import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rbvh import Meter, index, pipeline  # noqa: E402

GEOMETRIES = (
    (3840, 2160),
    (2560, 1440),
    (1920, 1080),
    (1600, 900),
    (1280, 720),
    (960, 540),
    (640, 360),
    (320, 180),
)
RATES = (320, 480, 700, 1100, 1800, 2800, 4200, 6800, 12000)
KINDS = ("tri", "quad", "mesh", "inst")
SPANS = (2000, 6000, 12000, 24000, 48000, 96000)
FLOORS = (250, 400, 550, 700)
TIGHT_FLOORS = (200, 300, 400, 500, 600, 700, 800, 900)
LIMITS = (3, 5, 8, 12)

TIERS = index.TIERS
TIER_BY_NAME = index.TIER_BY_NAME
SCORE_MAX = 1000
PREFIX = "g"

CORPUS = 200
BAD = 20
PLANS = 36
CAPACITY = 8

SCALE_CORPUS = 2000
SCALE_BAD = 200

BUILD_OPS_MAX = 399
INDEX_BYTES_MAX = 3204
PLAN_OPS_MAX = 557
TIGHT_OPS_MAX = 72
WARM_RATIO_MAX = 0.05
ACC_MIN = 0.95
SCALE_BUILD_OPS_MAX = 3990
SCALE_BYTES_MAX = 30860
SCALE_PLAN_OPS_MAX = 530
SCALE_TIGHT_OPS_MAX = 72
ACCEPTED_EXPECT = CORPUS - BAD
SCALE_ACCEPTED_EXPECT = SCALE_CORPUS - SCALE_BAD

_NAME = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def _seed(position):
    return 2300 + 37 * position


def make_lines(seed, n):
    """Deterministic batch of well formed descriptor lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        width, height = rng.choice(GEOMETRIES)
        kind = rng.choice(KINDS)
        if rng.random() < 0.15:
            kind = kind.upper()
        lines.append(
            "%s%04d|%s|%d|%d|%d|%d"
            % (PREFIX, position + 1, kind, width, height, rng.choice(RATES), rng.choice(SPANS))
        )
    return lines


def bad_lines():
    """Twenty malformed descriptor lines, covering every rejection reason."""
    return [
        "not-a-primitive group-line",
        "g0001|tri|1920|1080|8000",
        "g0001|tri|1920|1080|8000|120000|extra",
        "",
        "G0001|tri|1920|1080|8000|120000",
        "0001|tri|1920|1080|8000|120000",
        "g|tri|1920|1080|8000|120000",
        "g0001|zz9|1920|1080|8000|120000",
        "g0001||1920|1080|8000|120000",
        "g0001|trix|1920|1080|8000|120000",
        "g0001|tri|1921|1080|8000|120000",
        "g0001|tri|1920|1081|8000|120000",
        "g0001|tri|0|1080|8000|120000",
        "g0001|tri|1920|99999|8000|120000",
        "g0001|tri|abcdef|1080|8000|120000",
        "g0001|tri|1920|1080|100|120000",
        "g0001|tri|1920|1080|90000|120000",
        "g0001|tri|1920|1080|8000|500",
        "g0001|tri|1920|1080|8000|5000000",
        "g0001|tri|1920|1080|8000|1s",
    ]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    items = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        name, kind, w_text, h_text, rate_text, span_text = parts
        if not _NAME.match(name):
            continue
        kind = kind.lower()
        if kind not in KINDS:
            continue
        if not _DIGITS.match(w_text) or not _DIGITS.match(h_text):
            continue
        if not _DIGITS.match(rate_text) or not _DIGITS.match(span_text):
            continue
        width, height = int(w_text), int(h_text)
        rate, span = int(rate_text), int(span_text)
        if width % 2 or height % 2:
            continue
        if not (128 <= width <= 7680 and 128 <= height <= 4320):
            continue
        if not (200 <= rate <= 80000):
            continue
        if not (1000 <= span <= 3600000):
            continue
        items.append(
            {
                "id": len(items),
                "name": name,
                "shape": kind,
                "w": width,
                "h": height,
                "rays": rate,
                "us": span,
            }
        )
    return items


def reference_score(item, tier):
    unit = max(1, (tier["w"] * tier["h"]) // 32)
    rate = item["rays"] if item["rays"] < tier["rate"] else tier["rate"]
    return min(1000, max(0, 200 + 6 * ((rate * 1000) // unit)))


def reference_hits(items, spec):
    tier = TIER_BY_NAME[spec["tier"]]
    rows = []
    for item in items:
        if item["w"] < tier["w"] or item["h"] < tier["h"]:
            continue
        score = reference_score(item, tier)
        if score < spec["min_score"]:
            continue
        rows.append((score, item))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["name"]))
    return [
        {"id": item["name"], "tile": tier["name"], "score": score, "rays": item["rays"]}
        for score, item in rows[: spec["limit"]]
    ]


def make_plans(seed, n, limit=None):
    rng = random.Random(seed)
    floors = FLOORS if limit is None else TIGHT_FLOORS
    plans = []
    seen = set()
    attempts = 0
    while len(plans) < n:
        attempts += 1
        if attempts > 20000:
            raise ValueError("cannot build %d distinct requests" % n)
        spec = {
            "tier": rng.choice([tier["name"] for tier in TIERS]),
            "min_score": rng.choice(floors),
            "limit": limit if limit is not None else rng.choice(LIMITS),
        }
        key = (spec["tier"], spec["min_score"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        plans.append(spec)
    return plans


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def rows():
    out = []
    lines = batch_with_rejects(_seed(13), CORPUS, BAD)

    build_meter = Meter()
    state = pipeline.build(lines, capacity=CAPACITY, meter=build_meter)
    out.append(("intake ops", build_meter.ops, "<=", BUILD_OPS_MAX))

    report = pipeline.summarize(state)
    out.append(("items accepted", report.get("clips"), "==", ACCEPTED_EXPECT))
    out.append(("lines rejected", report.get("rejected"), "==", BAD))
    out.append(("summary fields", len(report), "==", 11))
    out.append(("indexed placements", report.get("indexed", -1), ">=", 1))

    payload_lines = batch_with_rejects(_seed(11), CORPUS, BAD)
    payload_state = pipeline.build(payload_lines, capacity=CAPACITY)
    out.append(("serialized bytes", len(index.serialize(payload_state["index"])), "<=", INDEX_BYTES_MAX))

    plan_lines = batch_with_rejects(_seed(5), CORPUS, BAD)
    plan_reference = parse_reference(plan_lines)
    plan_state = pipeline.build(plan_lines, capacity=CAPACITY)
    plans = make_plans(_seed(6), PLANS)
    scores = []
    for spec in plans:
        got = pipeline.plan(plan_state, spec)["hits"]
        scores.append(f1(got, reference_hits(plan_reference, spec)))
    out.append(("mean score f1", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("request ops (%d)" % PLANS, plan_state["meter"].ops, "<=", PLAN_OPS_MAX))

    tight_lines = batch_with_rejects(_seed(7), CORPUS, BAD)
    tight_state = pipeline.build(tight_lines, capacity=CAPACITY)
    for spec in make_plans(_seed(8), PLANS, limit=1):
        pipeline.plan(tight_state, spec)
    out.append(("request ops (limit 1)", tight_state["meter"].ops, "<=", TIGHT_OPS_MAX))

    warm_lines = batch_with_rejects(_seed(9), CORPUS, BAD)
    warm_reference = parse_reference(warm_lines)
    warm_state = pipeline.build(warm_lines, capacity=CAPACITY)
    warm_specs = [
        {"tier": TIERS[position % 5]["name"], "min_score": FLOORS[position % 4], "limit": 5}
        for position in range(8)
    ]
    before = warm_state["meter"].ops
    first = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    first_cost = warm_state["meter"].ops - before
    before = warm_state["meter"].ops
    second = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    second_cost = warm_state["meter"].ops - before
    ratio = 1.0 if not first_cost else second_cost / first_cost
    out.append(("warm/cold ops ratio", round(ratio, 3), "<=", WARM_RATIO_MAX))
    warm_wrong = sum(
        1
        for spec, hits in zip(warm_specs, second)
        if f1(hits, reference_hits(warm_reference, spec)) < 1.0
    )
    out.append(("warm requests wrong", warm_wrong, "==", 0))

    cold = pipeline.build(plan_lines, capacity=CAPACITY)
    mismatches = 0
    for spec in plans[:12]:
        want = reference_hits(plan_reference, spec)
        a = pipeline.plan(cold, spec)["hits"]
        b = pipeline.plan(cold, spec)["hits"]
        if a != b or f1(a, want) < 1.0:
            mismatches += 1
    out.append(("consistency mismatches", mismatches, "==", 0))

    capacity_wrong = 0
    for capacity in (0, 1, 3, 8):
        probe = pipeline.build(plan_lines, capacity=capacity)
        for spec in plans[:8]:
            if pipeline.plan(probe, spec)["hits"] != reference_hits(plan_reference, spec):
                capacity_wrong += 1
    out.append(("answers vs capacity", capacity_wrong, "==", 0))

    store = pipeline.build(plan_lines, capacity=4)
    for spec in make_plans(_seed(21), 20):
        pipeline.plan(store, spec)
    out.append(("store size at cap 4", store["cache"].stats()["size"], "<=", 4))

    poisoned = pipeline.build(
        make_lines(_seed(14), CORPUS - BAD)[: (CORPUS - BAD) // 2]
        + ["zzitem|zz9|1920|1080|9000|60000"]
        + make_lines(_seed(14), CORPUS - BAD)[(CORPUS - BAD) // 2:],
        capacity=CAPACITY,
    )
    poison_report = pipeline.summarize(poisoned)
    out.append(("items kept", poison_report.get("clips"), "==", ACCEPTED_EXPECT))

    probe = pipeline.build(plan_lines, capacity=CAPACITY)
    before_text = pipeline.text(probe)
    before_bytes = index.serialize(probe["index"])
    leaked = 0
    for spec in (
        {"tier": TIERS[3]["name"], "min_score": 400, "limit": 5, "extra": 1},
        {"tier": "zzz", "min_score": 400, "limit": 5},
        {"tier": TIERS[3]["name"], "min_score": -1, "limit": 5},
        {"tier": TIERS[3]["name"], "min_score": 400, "limit": 0},
        {"tier": TIERS[3]["name"], "min_score": 400, "limit": 99},
        {"tier": TIERS[3]["name"], "min_score": True, "limit": 5},
        {"tier": TIERS[3]["name"], "min_score": 400, "limit": "5"},
        {"tier": 7, "min_score": 400, "limit": 5},
        {"tier": TIERS[3]["name"], "min_score": 400},
        "not a request",
    ):
        try:
            answer = pipeline.plan(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    if pipeline.text(probe) != before_text or index.serialize(probe["index"]) != before_bytes:
        leaked += 1
    out.append(("bad requests accepted", leaked, "==", 0))

    malformed_state = pipeline.build(bad_lines(), capacity=CAPACITY)
    malformed_report = pipeline.summarize(malformed_state)
    out.append(("malformed rejected", malformed_report.get("rejected"), "==", len(bad_lines())))

    one = pipeline.build(plan_lines, capacity=CAPACITY)
    two = pipeline.build(plan_lines, capacity=CAPACITY)
    same_bytes = index.serialize(one["index"]) == index.serialize(two["index"])
    out.append(("identical bytes", 1 if same_bytes else 0, "==", 1))
    same_text = pipeline.text(one) == pipeline.text(two)
    out.append(("identical summary", 1 if same_text else 0, "==", 1))

    scale_lines = batch_with_rejects(_seed(31), SCALE_CORPUS, SCALE_BAD)
    scale_meter = Meter()
    scale_state = pipeline.build(scale_lines, capacity=CAPACITY, meter=scale_meter)
    out.append(("intake ops (%d)" % SCALE_CORPUS, scale_meter.ops, "<=", SCALE_BUILD_OPS_MAX))
    out.append(
        (
            "items accepted (%d)" % SCALE_CORPUS,
            pipeline.summarize(scale_state).get("clips"),
            "==",
            SCALE_ACCEPTED_EXPECT,
        )
    )
    out.append(
        ("serialized bytes (%d)" % SCALE_CORPUS, len(index.serialize(scale_state["index"])), "<=", SCALE_BYTES_MAX)
    )
    for spec in make_plans(_seed(32), PLANS):
        pipeline.plan(scale_state, spec)
    out.append(("request ops (%d)" % SCALE_CORPUS, scale_state["meter"].ops, "<=", SCALE_PLAN_OPS_MAX))
    scale_tight = pipeline.build(scale_lines, capacity=CAPACITY)
    for spec in make_plans(_seed(33), PLANS, limit=1):
        pipeline.plan(scale_tight, spec)
    out.append(("request ops (%d, limit 1)" % SCALE_CORPUS, scale_tight["meter"].ops, "<=", SCALE_TIGHT_OPS_MAX))
    return out


def main():
    print("%-28s %14s %5s %-10s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value is not None and value <= limit
        elif op == ">=":
            ok = value is not None and value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        print(
            "%-28s %14s %5s %-10s %s"
            % (name, value, "", op + " " + str(limit), "PASS" if ok else "FAIL")
        )
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
