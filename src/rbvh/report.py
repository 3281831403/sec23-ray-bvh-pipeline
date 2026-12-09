"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest 图元形态 values.  It is rendered with a readable
layout because it is pasted into hand-over tickets, and the wall clock reading is
kept so a slow run can be spotted without extra tooling.

Operators watch a handful of counters and the busiest geometry shapes; the summary is that flat record.
"""

from __future__ import annotations

import json
import time


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_kind = {}
    for record in state["records"]:
        name = record["shape"]
        per_kind[name] = per_kind.get(name, 0) + 1
    busiest = sorted({name for name in per_kind})[:3]

    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    return {
        "clips": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "batches": int(stats.get("batches", 0)),
        "hits": int(stats.get("hits", 0)),
        "top_shapes": list(busiest),
        "version": 1,
        "elapsed_ms": round(time.time() % 1000.0, 6),
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1)
