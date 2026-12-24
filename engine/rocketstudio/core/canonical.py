"""Canonical JSON text for hashing (SH-04 input hashes, EXP-03 cache keys).

Hashing uses sorted keys and no whitespace, so the key order of an input dictionary never changes
its hash; floats are written by repr (shortest round trip), so equal doubles hash equally.
The project *file* keeps schema order instead (rocketstudio.io.project_file, PLAN 8.12).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(obj: Any) -> str:
    """Sorted-key, compact JSON; refuses NaN and infinities (ValueError)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_of(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def ordered_json(obj: Any) -> str:
    """Compact JSON that keeps key order (stored results: a cache hit restores the same order)."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
