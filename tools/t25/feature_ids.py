"""The feature numbers the app holds at T25, from PLAN.md section 12 (every ID -> tier -> task).

`python tools/t25/feature_ids.py` reads the plan and rewrites feature_ids.json; verify_T25 X1 looks each of them up in the app's search. The file
stands in the repository because the public test copy has no plan. A feature counts when one of its tasks is T0 to T25; T21a, T23a and T24a come later."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILE = Path(__file__).with_name("feature_ids.json")
ONLY_LATER = {"SOL-14", "SOL-15", "SOL-16", "MOT-05", "MOT-06", "FLT-23", "FLT-24", "STR-14", "CERT-08"}      # T21a, T23a, T24a


def expand(cell: str) -> list[str]:
    out, group = [], ""
    for item in re.split(r",\s*", re.sub(r"\([^)]*\)", "", cell)):
        m = re.match(r"\s*(?:([A-Z]{2,4})-)?(\d\d)(?:…(\d\d))?", item)
        if m:
            group = m.group(1) or group
            out += [f"{group}-{n:02d}" for n in range(int(m.group(2)), int(m.group(3) or m.group(2)) + 1)]
    return out


def from_plan(text: str) -> list[str]:
    part = text[text.index("## 12. Coverage audit"):]
    part = part[:part.index("### UI_SPEC")]
    ids = set()
    for row in re.findall(r"^\| (.+?) \| (.+?) \| (.+?) \|$", part, re.M):
        tasks = [int(n) for n in re.findall(r"\bT(\d+)\b(?!a)", row[2])]
        if any(n <= 25 for n in tasks) and not row[2].startswith("Out of scope"):
            ids |= set(expand(row[0]))
    return sorted(ids - ONLY_LATER)


if __name__ == "__main__":
    ids = from_plan((ROOT / "PLAN.md").read_text(encoding="utf-8"))
    FILE.write_text(json.dumps(ids) + "\n", encoding="utf-8")
    print(len(ids), "features")
