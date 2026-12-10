"""Score estimates and per tier postings.

Every accepted primitive group is filed under the target 分块档 tiles it can
actually serve: a tile can only be served by a group whose extent covers it
(the builder never enlarges a node).  Each tier keeps its posting list ordered
by the reference score, best first, so a request walks only the prefix it can
use instead of the whole library.

The estimate is the integer score from the independent reference reader::

    unit = max(1, (tier.w * tier.h) // 32)
    rate = item rays capped at the tier rate (strict ``<`` rule)
    score = clamp(200 + 6 * ((rate * 1000) // unit), 0, 1000)

Serialization is a compact, deterministic binary codec (magic + version +
varint fields).  It carries the record table only; the sorted postings are
derived from it on load, so ``serialize(deserialize(data)) == data`` and two
builds of the same batch produce byte-identical payloads.  There is no global
revision counter, timestamp or randomness in the payload.

Accounting: one unit is charged per accepted primitive group compiled.
"""

from __future__ import annotations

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
SCORE_MIN = 0

_MAGIC = "RBV1"
_MAGIC_BYTES = _MAGIC.encode("ascii")
_FORMAT_VERSION = 2

_SHAPE_CODES = {"tri": 0, "quad": 1, "mesh": 2, "inst": 3}
_CODE_SHAPES = {code: shape for shape, code in _SHAPE_CODES.items()}


def unit_of(tier):
    """How much rays one score point costs at this tile."""
    return max(1, (tier["w"] * tier["h"]) // 32)


def score_of(record, tier):
    """Predicted integer score for one primitive group at one 分块档.

    Mirrors the independent reference calculation exactly (integer division
    and the inclusive ``[0, 1000]`` clamp).
    """
    unit = unit_of(tier)
    rate = record["rays"] if record["rays"] < tier["rate"] else tier["rate"]
    score = 200 + 6 * ((rate * 1000) // unit)
    return min(SCORE_MAX, max(SCORE_MIN, score))


def feeds(record, tier):
    """True when the group extent covers the tile (the target only reduces)."""
    return record["w"] >= tier["w"] and record["h"] >= tier["h"]


def build_postings(records):
    """Feed-only posting lists, each sorted best-first by ``(-score, name)``.

    Postings hold positions into ``records``; record ids equal those positions
    for intake-produced batches.
    """
    postings = {tier["name"]: [] for tier in TIERS}
    for position, record in enumerate(records):
        for tier in TIERS:
            if feeds(record, tier):
                postings[tier["name"]].append(position)
    for name, ids in postings.items():
        tier = TIER_BY_NAME[name]
        ids.sort(key=lambda pos: (-score_of(records[pos], tier), records[pos]["name"]))
    return postings


def _structure(records, postings):
    return {
        "records": list(records),
        "tiers": [dict(tier) for tier in TIERS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """Compile records into the tier posting structure.

    One abstract unit is charged per accepted primitive group compiled.
    """
    meter = meter if meter is not None else Meter()
    for _record in records:
        meter.charge(1)
    return _structure(records, build_postings(records))


# ---------------------------------------------------------------------------
# Compact deterministic binary codec
# ---------------------------------------------------------------------------

def _encode_varint(value):
    if value < 0:
        raise ValueError("varint needs a non-negative integer")
    out = bytearray()
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _decode_varint(data, pos):
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise ValueError("truncated index payload")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if byte < 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def serialize(index):
    """Write the record table out as canonical compact bytes."""
    records = index["records"]
    out = bytearray()
    out.extend(_MAGIC_BYTES)
    out.append(_FORMAT_VERSION)
    out.extend(_encode_varint(len(records)))
    for record in records:
        name = record["name"].encode("utf-8")
        if len(name) > 255:
            raise ValueError("name too long for payload")
        out.extend(_encode_varint(len(name)))
        out.extend(name)
        shape = record["shape"]
        if shape not in _SHAPE_CODES:
            raise ValueError("unknown shape %r" % (shape,))
        out.append(_SHAPE_CODES[shape])
        out.extend(_encode_varint(record["w"]))
        out.extend(_encode_varint(record["h"]))
        out.extend(_encode_varint(record["rays"]))
        out.extend(_encode_varint(record["us"]))
    return bytes(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    data = bytes(data)
    if len(data) < len(_MAGIC_BYTES) or data[: len(_MAGIC_BYTES)] != _MAGIC_BYTES:
        raise ValueError("unknown index payload")
    pos = len(_MAGIC_BYTES)
    version = data[pos]
    pos += 1
    if version != _FORMAT_VERSION:
        raise ValueError("unsupported index payload version %d" % version)
    count, pos = _decode_varint(data, pos)
    records = []
    for record_id in range(count):
        name_len, pos = _decode_varint(data, pos)
        name_end = pos + name_len
        if name_end > len(data):
            raise ValueError("truncated record name")
        name = data[pos:name_end].decode("utf-8")
        pos = name_end
        if pos >= len(data):
            raise ValueError("truncated record shape")
        shape_code = data[pos]
        pos += 1
        if shape_code not in _CODE_SHAPES:
            raise ValueError("unknown shape code %d" % shape_code)
        shape = _CODE_SHAPES[shape_code]
        width, pos = _decode_varint(data, pos)
        height, pos = _decode_varint(data, pos)
        rays, pos = _decode_varint(data, pos)
        us, pos = _decode_varint(data, pos)
        records.append(
            {
                "id": record_id,
                "name": name,
                "shape": shape,
                "w": width,
                "h": height,
                "rays": rays,
                "us": us,
            }
        )
    if pos != len(data):
        raise ValueError("trailing bytes in index payload")
    # Rebuild the derived posting structure through the same compiler.
    return build(records)
