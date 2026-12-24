"""Rewrite the network-exception texts of data/help/about.json from docs/offline.md's table (verify_T17 K2: word for word).
Usage: python tools/t17/sync_about.py"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
md = (ROOT / "docs" / "offline.md").read_text(encoding="utf-8")
exc = json.loads((ROOT / "shared" / "offline_exceptions.json").read_text(encoding="utf-8"))
p = ROOT / "data" / "help" / "about.json"
about = json.loads(p.read_text(encoding="utf-8"))
rows = []
for e in exc["exceptions"]:
    row = next(ln for ln in md.splitlines() if ln.startswith(f"| {e['id']} |"))
    cells = [c.strip() for c in row.strip().strip("|").split("|")]
    rows.append({"id": e["id"], "host": e["host"], "process": e["process"], "what": cells[1], "why": cells[2], "decided": cells[3]})
about["network_exceptions"] = rows
p.write_text(json.dumps(about, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"{len(rows)} exceptions written to {p.relative_to(ROOT).as_posix()}")
