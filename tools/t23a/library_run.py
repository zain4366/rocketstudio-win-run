"""verify_T23a F3: the finder ranks every ThrustCurve.org motor that fits, with no connection (python tools/run_T23a.py library [user data folder]).

The motors are the ones an app has: a data folder filled by its Download button (tools/ci/win_library.py on GitHub's Windows machines), or without a
folder the snapshot shipped in data/motors/thrustcurve. Only counts are written to results/T23a: no motor is named there and no file is kept."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import parts

SLACK_M = 1e-4


def _fitting(records: list[dict], bore: float, longest: float) -> set[str]:
    """The motors that go into the tube and have both masses, each once however many files it has."""
    out = set()
    for r in records:
        d, length, tot, prop = (float(r.get(k) or 0.0) for k in ("diameter_m", "length_m", "total_mass_kg", "propellant_mass_kg"))
        if 0.0 < d <= bore + SLACK_M and 0.0 < length <= longest + SLACK_M and 0.0 < prop < tot:
            out.add((r.get("source") or {}).get("motor_id") or r["key"])
    return out


def _explained(row: dict) -> bool:
    """Numbers, or a reason in words with a code of the app (an exception's bare name is not a reason)."""
    e = row.get("error")
    return bool(e and e.get("message") and e["code"].isupper()) if e else all(isinstance(row.get(k), float) for k in parts.NUMBERS)


def measure(folder: Path | None) -> dict:
    out = {"origin": "the app's Download button" if folder else "the snapshot in the app", "rockets": []}
    with parts.Guard() as guard:
        out["guard_catches"] = guard.catches()
        for name in parts.ROCKETS:
            with parts.app() as box:
                shutil.rmtree(box.tmp / "user", ignore_errors=True)              # the made-up motors of the other parts
                if folder:
                    shutil.copytree(folder, box.tmp / "user")
                box.sc.session.open_text(parts.text(name), f"{name}.rocketstudio")
                from rocketstudio.api import t10
                lib = t10.state(box.sc).library
                recs = lib.records()
                q = box.call("POST", "/v1/flier/finder", {})
                bore, longest = parts._mount(box.sc.session.inputs_of("design"))
                for m in box.call("GET", "/v1/motors/configs")["inputs"]["motors"].values():
                    bore, longest = max(bore, m["diameter_m"]), max(longest, m["length_m"])
                want = _fitting(recs, bore, longest)
                t = time.perf_counter()
                box.done("/v1/flier/finder/run", {})
                seconds = time.perf_counter() - t
                rows = box.call("POST", "/v1/flier/finder", {"limit": 5000})["rows"]
                height = [r["apogee_agl_m"] for r in rows if not r.get("error")]
                if height != sorted(height, reverse=True):
                    raise RuntimeError(f"{name}: the list is not in the order of the apogees")
                out["motors"] = len({(r.get("source") or {}).get("motor_id") or r["key"] for r in recs if r["origin"].startswith("thrustcurve")})
                out["rockets"].append({"rocket": name, "ranked": len(rows), "fitting": len(want), "with_numbers": len(height), "too_weak": sum(1 for r in rows if (r.get("error") or {}).get("code") == "NEVER_LEAVES_RAIL"),
                                       "other_reasons": sorted({e["message"] for r in rows if (e := r.get("error")) and e["code"] != "NEVER_LEAVES_RAIL"}),
                                       "failed_unexplained": [f"{r['key']} {(r.get('error') or {}).get('code')}: {(r.get('error') or {}).get('message')}" for r in rows if not _explained(r)], "seconds": seconds, "listed_by_the_app": q["wanted"]})
        out["connections_tried"] = guard.tried
    return out
