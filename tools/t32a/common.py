"""What the parts of T32a share."""

from __future__ import annotations

import json
from pathlib import Path


def unchanged(part: str, now: dict) -> list[dict]:
    """Each thing hashed before T32a (tools/t32a/before.py) beside the same thing now."""
    before = json.loads(Path(__file__).with_name("before.json").read_text(encoding="utf-8"))[part]
    return [{"what": k, "before": v, "now": now.get(k)} for k, v in before.items()]
