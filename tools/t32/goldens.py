"""All ten example projects solved through the app's own routes and compared with their stored results (SH-09, QA-01; verify_T32 E1, V1).

`python tools/t32/goldens.py compare`   solves every example, four sidecars side by side -> results/T32/parts/goldens.json (raw material of tools/run_T32.py)
`python tools/t32/goldens.py seed`      writes examples/goldens/<id>.json for an example that has none, and never touches one that exists (QA-01: seeded once, not edited).
                                        Only on Windows, where the app runs, and only from the real engines; anywhere else the file goes to results/T32/parts/ and does not count.
`python tools/t32/goldens.py replace "<reason>" <id> ...`   stores the named examples again, under the same rules, when a change of an engine moved them (QA-01: a change needs a recorded reason).
                                        The reason, the largest change and the digest of the file it replaces stand in the new file."""

from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [p for p in (str(ROOT / "engine"), str(ROOT / "tools")) if p not in sys.path]
from t30.routes import App  # noqa: E402
import verify_T18 as v18  # noqa: E402

GDIR, OUT = ROOT / "examples" / "goldens", ROOT / "results" / "T32" / "parts"
# examples that take long stand apart, so that the four shares end at about the same time
SHARES = (("rocketpy-valetudo", "l1-generic-h", "hybrid-gox-htpb-regulated"), ("knsb-dual-deploy", "l2-generic-j"), ("three-stage-model", "l3-generic-m"), ("hybrid-n2o-htpb-blowdown", "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class"))
ORDER = ("solid", "flight", "recovery")          # as tools/run_T18.py solved the first six; the engine examples are solved module by module below


def engines_ready(a: App, timeout: float = 180.0) -> dict:
    """An engine that is not up yet lets a fallback answer: a golden is not made of those."""
    end = time.monotonic() + timeout
    while True:
        st = {k: v.get("state") for k, v in (a.get("/v1/status").get("engines") or {}).items() if k in ("thermo", "flight")}
        if (st and all(v == "ready" for v in st.values())) or time.monotonic() > end:
            return st
        time.sleep(0.2)


def solve(a: App, eid: str, modules: list[str]) -> dict:
    t0, errors = time.perf_counter(), []
    a.post("/v1/examples/open", {"id": eid})
    todo = [("/v1/project/solve", {"module": "solid", "force": True})] if "solid" in modules else []
    todo += [("/v1/flight/solve", {}), ("/v1/recovery/solve", {})] if "flight" in modules else [("/v1/project/solve", {"module": "all"})]
    for path, body in todo:
        j = a.wait(a.post(path, body)["job_id"])
        if j["state"] != "done":
            errors.append(f"{path}: {j['state']} {str(j.get('error'))[:200]}")
    v = a.get("/v1/examples/values")
    return {"id": eid, "seconds": round(time.perf_counter() - t0, 2), "values": v["values"], "sources": v.get("sources") or {}, "states": v["states"], "errors": errors}


def all_solved() -> dict[str, dict]:
    from rocketstudio import examples
    mods = {e["id"]: e.get("modules") or [] for e in examples.index()["examples"]}
    left = [x for x in mods if x not in {y for s in SHARES for y in s}]

    def share(ids):
        a = App("goldens")
        try:
            st = engines_ready(a)
            return [{**solve(a, eid, mods[eid]), "engines": st} for eid in ids]
        finally:
            a.close()
    with ThreadPoolExecutor(4) as pool:
        return {r["id"]: r for rows in pool.map(share, [(*SHARES[0], *left), *SHARES[1:]]) for r in rows}


def row(eid: str, r: dict) -> dict:
    f = GDIR / f"{eid}.json"
    g = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
    bad = [m for m, s in r["states"].items() if s != "solved"] + r["errors"]
    if g is None:
        return {"example": eid, "values": 0, "worst_rel": None, "missing": ["no stored result"], "new": [], "not_solved": bad}
    c = v18.compare_golden(g, r["values"])
    return {"example": eid, "values": c["n"], "worst_rel": c["max_rel"], "worst": c["worst"], "missing": c["missing"], "new": c["new"], "not_solved": bad, "source": g.get("source")}


def seed(rows: dict[str, dict], again: tuple[str, ...] = (), reason: str = "") -> int:
    import hashlib
    from measured_on import GITHUB
    import rocketpy, numpy, scipy, cea  # noqa: E401
    import os
    windows = sys.platform == "win32"
    where = (GITHUB["laptop"] if os.environ.get("GITHUB_ACTIONS") else "laptop") if windows else "cloud"
    n = 0
    for eid, r in rows.items():
        f = GDIR / f"{eid}.json"
        if f.is_file() and eid not in again:
            continue
        before = f.read_bytes().replace(b"\r\n", b"\n") if f.is_file() else None
        fallback = {k: v for k, v in r["sources"].items() if v != "cea"}
        if r["errors"] or fallback or any(s != "solved" for s in r["states"].values()):
            print(f"{eid}: not stored: {r['errors']} {r['states']} {fallback}")
            continue
        g = {"example": eid, "source": where, "seeded_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tolerance_rel": 1e-9,
             "engines": {m.__name__: getattr(m, "__version__", None) for m in (rocketpy, numpy, scipy, cea)},
             "note": "Seeded once by tools/t32/goldens.py on Windows (QA-01). Never edited by hand; a change needs a recorded reason.",
             "engine_states": r["engines"], "sources": r["sources"], "values": r["values"]}
        if before is not None:
            c = v18.compare_golden(json.loads(before), r["values"])
            if not c["missing"] and not c["new"] and c["max_rel"] <= 1e-9:
                print(f"{eid}: as stored, nothing replaced")
                continue
            g["replaced"] = {"reason": reason, "largest_change_rel": c["max_rel"], "of": c["worst"], "sha256_before": hashlib.sha256(before).hexdigest()}
        out = f if windows else OUT / f"golden_{eid}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(g, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        n += 1
        print(f"{eid}: {len(r['values'])} values stored in {out.relative_to(ROOT)}")
    return n


def main(argv: list[str]) -> int:
    if argv[:1] == ["replace"]:
        ids = tuple(argv[2:])
        if len(argv) < 3 or len(argv[1]) < 20 or any(not (GDIR / f"{x}.json").is_file() for x in ids):
            print('replace "<reason, 20 letters or more>" <id of an example with a stored result> ...')
            return 2
    rows = all_solved()
    if argv[:1] == ["seed"]:
        seed(rows)
    elif argv[:1] == ["replace"]:
        seed(rows, ids, argv[1])
    table = [row(eid, r) for eid, r in rows.items()]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "goldens.json").write_text(json.dumps({"rows": table, "values": {e: r["values"] for e, r in rows.items()}, "seconds": {e: r["seconds"] for e, r in rows.items()}}, indent=1) + "\n", encoding="utf-8")
    for t in table:
        print(t["example"], rows[t["example"]]["seconds"], "s", t["values"], t["worst_rel"], t["missing"][:3], t["new"][:3], t["not_solved"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
