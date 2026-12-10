"""Intake for raw primitive group descriptor lines.

A descriptor line is one leaf worth of geometry.  Every line is validated
against the same contract the independent reference reader uses, so a batch
built here selects exactly the same primitive groups as the ground truth:

* exactly six ``|`` separated segments;
* a name matching ``[a-z][a-z0-9_-]{1,15}``;
* a shape in :data:`KINDS` (case is folded, so ``TRI`` is accepted as ``tri``);
* four decimal integer fields, each one to seven digits (no signs or spaces);
* even width/height inside the tile-domain bounds;
* ray count and build time (``us``) inside their bounds.

A line that fails any check is dropped and counted under a stable reason code;
it never reaches the index and therefore cannot move any downstream counter or
byte count.

Accounting: one abstract unit is charged for every raw line touched.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("tri", "quad", "mesh", "inst")
KIND_SET = frozenset(KINDS)

NAME_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
DIGITS_RE = re.compile(r"[0-9]{1,7}\Z")

W_MIN, W_MAX = 128, 7680
H_MIN, H_MAX = 128, 4320
RAYS_MIN, RAYS_MAX = 200, 80000
US_MIN, US_MAX = 1000, 3600000

# Stable rejection codes.  The public contract only requires the counts to
# sum to the number of dropped lines, but the codes are part of the summary.
REASON_FIELDS = "bad_fields"
REASON_NAME = "bad_name"
REASON_SHAPE = "bad_shape"
REASON_NUMBER = "bad_number"
REASON_GEOMETRY = "bad_geometry"
REASON_RAYS = "bad_rays"
REASON_SPAN = "bad_span"


def clean_kind(kind):
    """Normalise a shape spelling to its canonical lower-case form."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def _digits(text):
    """Return the integer value of a strict decimal field, or ``None``."""
    if not isinstance(text, str) or not DIGITS_RE.match(text):
        return None
    return int(text)


def validate_line(line):
    """Validate one raw line.

    Returns ``(record, reason)``.  On success ``reason`` is ``None`` and
    ``record`` is the normalized primitive group (with ``id`` left unset; the
    caller assigns acceptance-order ids).  On failure ``record`` is ``None``
    and ``reason`` is one of the ``REASON_*`` codes.
    """
    if not isinstance(line, str):
        return None, REASON_FIELDS

    text = line.strip()
    parts = text.split("|")
    if len(parts) != 6:
        return None, REASON_FIELDS
    name, kind_text, w_text, h_text, rate_text, span_text = parts

    if not NAME_RE.match(name):
        return None, REASON_NAME

    shape = clean_kind(kind_text)
    if shape not in KIND_SET:
        return None, REASON_SHAPE

    width = _digits(w_text)
    height = _digits(h_text)
    rays = _digits(rate_text)
    us = _digits(span_text)
    if width is None or height is None or rays is None or us is None:
        return None, REASON_NUMBER

    if width % 2 or height % 2:
        return None, REASON_GEOMETRY
    if not (W_MIN <= width <= W_MAX and H_MIN <= height <= H_MAX):
        return None, REASON_GEOMETRY

    if not (RAYS_MIN <= rays <= RAYS_MAX):
        return None, REASON_RAYS
    if not (US_MIN <= us <= US_MAX):
        return None, REASON_SPAN

    return (
        {
            "name": name,
            "shape": shape,
            "w": width,
            "h": height,
            "rays": rays,
            "us": us,
        },
        None,
    )


def parse_lines(lines, meter=None):
    """Split and validate raw lines into records.

    Returns ``(records, reasons)`` where ``reasons`` maps a reason code to the
    number of lines dropped for it.  Record ids are assigned in acceptance
    order starting at zero.  The meter (if given) is charged one unit per raw
    line.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        record, reason = validate_line(line)
        if record is None:
            _bump(reasons, reason)
            continue
        record["id"] = len(records)
        records.append(record)
    return records, reasons
