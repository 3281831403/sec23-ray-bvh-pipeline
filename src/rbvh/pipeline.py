"""End to end wiring.

``build`` turns a batch of descriptor lines into the state every later call
works against; ``plan`` answers one request; ``summarize`` and ``text`` expose
the run summary.

The batch goes through intake once and every later request works against the
same compiled state.  Invalid requests are rejected at the door: they return
``{"ok": False, "error": code}`` and never touch the meter, cache, counters,
index bytes or the rendered summary.

The intake is fed one line at a time so a very large batch never has to be
materialised twice, which keeps peak memory flat when the collector replays a
busy frame.
"""

from __future__ import annotations

from . import Meter
from . import cache as cache_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, meter=None):
    """Build the state for a batch of descriptor lines.

    The supplied meter (when given) accounts the whole build: one unit per
    raw line and one per accepted primitive group.  The request meter stored
    on the state is separate and only accumulates work from ``plan`` calls.
    """
    meter = meter if meter is not None else Meter()
    records, reasons = ingest_mod.parse_lines(lines, meter=meter)
    for position, record in enumerate(records):
        record["id"] = position
    index_obj = index_mod.build(records, meter=meter)
    rejected = sum(reasons.values())
    return {
        "capacity": capacity,
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        "meter": Meter(),
        "stats": {
            "total": len(records) + rejected,
            "accepted": len(records),
            "rejected": rejected,
            "reject_reasons": reasons,
            "batches": 0,
            "hits": 0,
        },
    }


def plan(state, spec):
    """Answer one request.

    Returns ``{"ok": True, "hits": [...]}`` for a valid request or
    ``{"ok": False, "error": code}`` for a malformed one.  Rejected requests
    leave all state unchanged.
    """
    ok, reason = query_mod.validate(spec)
    if not ok:
        return {"ok": False, "error": reason}
    hits = query_mod.run(state["index"], state["cache"], spec, meter=state["meter"])
    state["stats"]["batches"] += 1
    state["stats"]["hits"] += len(hits)
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
