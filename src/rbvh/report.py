"""Run summary.

The summary is the flat record operators look at: acceptance/rejection
counters, the indexed placement count, request accounting, cache counters and
the busiest canonical 图元形态 values as ``[shape, count]`` pairs.

It is fully deterministic: no wall clock, no randomness, no global counter and
a fixed key order, so rendering the same state twice (or two builds of the same
batch) yields byte-identical text.  :func:`render` emits JSON that parses back
to the report dict exactly.
"""

from __future__ import annotations

import json

VERSION = "1"

_REPORT_KEYS = (
    "clips",
    "rejected",
    "reject_reasons",
    "total",
    "indexed",
    "batches",
    "hits",
    "cache_hits",
    "cache_misses",
    "top_shapes",
    "version",
)


def build(state):
    """Collect the eleven documented counters for a run."""
    stats = state["stats"]
    records = state["records"]

    per_kind = {}
    for record in records:
        shape = record["shape"]
        per_kind[shape] = per_kind.get(shape, 0) + 1
    # Busiest first; ties broken by the canonical shape name for determinism.
    top_shapes = [
        [shape, count]
        for shape, count in sorted(per_kind.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    ]

    reasons = dict(stats.get("reject_reasons", {}))
    clips = len(records)
    rejected = sum(reasons.values())
    cache_stats = state["cache"].stats()

    report = {
        "clips": clips,
        "rejected": rejected,
        "reject_reasons": reasons,
        "total": clips + rejected,
        "indexed": int(state["index"].get("indexed", 0)),
        "batches": int(stats.get("batches", 0)),
        "hits": int(stats.get("hits", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_shapes": top_shapes,
        "version": VERSION,
    }
    # Guard against accidental schema drift: the contract is exactly these.
    assert tuple(report.keys()) == _REPORT_KEYS
    return report


def render(report):
    """Render a summary as deterministic JSON text."""
    return json.dumps(report, indent=1, ensure_ascii=False)
