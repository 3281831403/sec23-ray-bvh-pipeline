"""Request validation and result assembly.

A batch request names a tile (``tier``), a score floor (``min_score``) and a
cap (``limit``).  The contract is strict and exact: the three keys must all be
present with no extras, the tier must be one of the five table names, the
floor is a real (non-bool) integer in ``[0, 1000]`` and the limit is a real
integer in ``[1, LIMIT_MAX]``.  A malformed request is rejected by the pipeline
before any state, cache, counter or meter is touched.

Assembly walks the tier's best-first posting list and stops as soon as the
caller's cap is filled or the score drops below the floor (the list is sorted
by descending score, so nothing later can qualify).  The result is therefore
exactly the independent reference ordering: eligibility, floor,
``(-score, name)`` order and the limit slice.

Accounting: one unit per posting entry examined plus one unit per emitted
hit.  A cache hit touches no posting and charges nothing, which is what makes
replays cheap.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = index_mod.SCORE_MAX
LIMIT_MAX = 50

_FIELDS = ("tier", "min_score", "limit")
_FIELD_SET = frozenset(_FIELDS)


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if frozenset(spec.keys()) != _FIELD_SET:
        return False, "bad_keys"
    tier = spec["tier"]
    if not isinstance(tier, str) or tier not in index_mod.TIER_BY_NAME:
        return False, "bad_tier"
    floor = spec["min_score"]
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_floor"
    if floor < 0 or floor > SCORE_MAX:
        return False, "bad_floor"
    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if limit < 1 or limit > LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["name"],
        "tile": name,
        "score": score,
        "rays": record["rays"],
    }


def _private(hits):
    """Return an isolated copy of a hit list (list and dicts)."""
    return [dict(hit) for hit in hits]


def run(index, cache, spec, meter=None):
    """Assemble the hits for an already validated request."""
    meter = meter if meter is not None else Meter()
    name = spec["tier"]
    limit = spec["limit"]
    floor = spec["min_score"]

    cached = cache.get(spec)
    if cached is not None:
        # Hand back a private copy so callers can never mutate the resident.
        return _private(cached)

    hits = []
    records = index["records"]
    tier = index_mod.TIER_BY_NAME[name]
    for position in index["postings"][name]:
        meter.charge(1)  # one posting entry examined
        record = records[position]
        score = index_mod.score_of(record, tier)
        if score < floor:
            # Postings are best-first by score; every later entry is weaker.
            break
        hits.append(_hit(record, name, score))
        meter.charge(1)  # one emitted hit
        if len(hits) >= limit:
            break

    cache.put(spec, hits)
    return _private(hits)
