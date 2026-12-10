"""Bounded store for assembled primitive group results.

The key of an entry is the complete request identity -- tier, score floor and
limit -- because every one of those decides the answer.  Two requests that
differ in any field are different questions and must never share a result.

When the store is full one resident is dropped (FIFO, deterministic insertion
order), so a burst of distinct requests cannot grow the store without bound.
``capacity=0`` disables residency entirely while keeping lookup semantics.

Values are stored as the canonical result lists; the query layer hands out
private copies so a caller can never mutate a resident answer.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        if self.capacity < 0:
            self.capacity = 0
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        """Full request key; the floor and limit are part of the identity."""
        return (spec.get("tier"), spec.get("min_score"), spec.get("limit"))

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def put(self, spec, value):
        key = self.key_of(spec)
        if key in self._data:
            self._data[key] = value
            return
        if self.capacity <= 0:
            return
        while len(self._data) >= self.capacity:
            # Dict iteration is insertion ordered; drop the oldest resident.
            oldest = next(iter(self._data))
            del self._data[oldest]
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data.keys())
