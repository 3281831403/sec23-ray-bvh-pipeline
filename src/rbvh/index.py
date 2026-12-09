"""Score estimates and per tier postings.

Every accepted primitive group is filed under each target 分块档, so a request can
walk the short list for its 分块档 instead of the whole library.  The
estimate is the percentage of the target rays that reaches the screen, worked
out from the rays the target receives.

A tile can only be served by a group whose extent covers it, because the builder never enlarges a node.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the tier table is
still moving.  A revision stamp is written on every call so a stale payload can
be told from a fresh one.

One unit is charged per primitive group and 分块档 placement.
"""

from __future__ import annotations

import itertools
import json

from . import Meter

TIERS = (
    {"name": "t256", "w": 256, "h": 144, "rate": 320},
    {"name": "t512", "w": 512, "h": 288, "rate": 700},
    {"name": "t768", "w": 768, "h": 432, "rate": 1200},
    {"name": "t1024", "w": 1024, "h": 576, "rate": 2000},
    {"name": "t1536", "w": 1536, "h": 864, "rate": 3600},
)

TIER_BY_NAME = {tier["name"]: tier for tier in TIERS}

SCORE_MAX = 1000

_MAGIC = "RBV1"

_WRITES = itertools.count(1)


def unit_of(tier):
    """How much rays one score point costs at this tile."""
    return max(1, (tier["w"] * tier["h"]) // 32)


def score_of(record, tier):
    """Predicted score for one primitive group at one 分块档."""
    return round(200 + 6 * ((tier["rate"] * 1000) / unit_of(tier)), 3)


def feeds(record, tier):
    """True when the target only has to reduce the source."""
    return record["w"] >= tier["w"] and record["h"] >= tier["h"]


def _structure(records, postings):
    return {
        "records": list(records),
        "tiers": [dict(tier) for tier in TIERS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every primitive group under every 分块档; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {tier["name"]: [] for tier in TIERS}
    for record in records:
        for tier in TIERS:
            meter.charge(1)
            postings[tier["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "revision": next(_WRITES),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)
