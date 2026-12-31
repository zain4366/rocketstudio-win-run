"""The measurements of T27 (tools/run_T27.py engine; verify_T27 reads what they return from results/T27/engine.json).

Every part drives the code the app runs: rocketstudio.nozzle for contours and solids, the sidecar over HTTP and the command line for the pages' routes. What the numbers should be is worked out in
verify_T27 itself, or is published (validation/cases/V-MOC-*, V-LIQ-01). A part returns only what the check needs, in SI (angles in degrees where the name says so)."""

from __future__ import annotations

import base64
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "engine" / "tests" / "unit", ROOT / "tools", ROOT / "tools" / "t27"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import before_t27 as before  # noqa: E402

FILES = ROOT / "results" / "T27" / "logs" / "files"
CONTOURS = ("conical", "bell", "tic", "moc")
RAD = math.degrees


# ----------------------------------------------------------------------------- flow

def p_prandtl_meyer() -> dict:
    from rocketstudio.nozzle import moc
    rows = []
    for g in (1.1, 1.2, 1.3, 1.4, 5.0 / 3.0):
        for m in (1.0, 1.05, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 7.0, 10.0):
            a = moc.prandtl_meyer(m, g)
            rows.append({"gamma": g, "mach": m, "angle_deg": RAD(a), "mach_back": moc.mach_from_prandtl_meyer(a, g)})

    def refused(f, *a) -> bool:
        try:
            f(*a)
        except moc.FlowError as exc:
            return bool(str(exc))
        return False
    top = [moc.prandtl_meyer_limit(g) for g in (1.2, 1.4)]
    return {"rows": rows, "one_at_mach_one": all(moc.prandtl_meyer(1.0, g) == 0.0 and moc.mach_from_prandtl_meyer(0.0, g) == 1.0 for g in (1.1, 1.4)),
            "limit_angle": all(abs(x - 0.5 * math.pi * (math.sqrt((g + 1.0) / (g - 1.0)) - 1.0)) < 1e-12 and moc.prandtl_meyer(1e4, g) < x for x, g in zip(top, (1.2, 1.4))),
            "subsonic_refused": refused(moc.prandtl_meyer, 0.8, 1.4), "beyond_limit_refused": refused(moc.mach_from_prandtl_meyer, top[1] * 1.001, 1.4)}


def p_minimum_length() -> dict:
    from rocketstudio.nozzle import moc
    rows = []
    for g in (1.15, 1.2, 1.25, 1.4):
        for m in (1.5, 2.4, 3.5, 5.0):
            for plane in (True, False):
                w = moc.ideal(g, m, plane=plane)
                a = w.turn[:, 2]
                rows.append({"gamma": g, "design_mach": m, "plane": plane, "area_ratio": w.lip if plane else w.lip ** 2, "exit_wall_mach": float(w.turn[-1, 3]), "exit_axis_mach": w.axis_mach, "cf_vac": w.thrust(),
                             "exit_wall_angle_deg": RAD(float(a[-1])), "throat_angle_deg": RAD(w.throat_angle), "angle_falls": bool(np.all(np.diff(a) <= 1e-9)), "mass_error": w.mass_error})
    return {"rows": rows}


def p_published_tic() -> dict:
    from rocketstudio.core.golden import CASES_DIR, load_case
    from rocketstudio.nozzle import golden
    return {name: golden.truncated_at(load_case(CASES_DIR / case).data["data"]) for name, case in (("DLR", "V-MOC-02"), ("Pprime", "V-MOC-03"))}


# ----------------------------------------------------------------------------- walls

RT = 0.02
WALLS = [("tic", g, eps, {}) for g in (1.15, 1.25, 1.4) for eps in (5.0, 12.0, 30.0)] + [("tic", 1.2, 9.0, {"tic_fraction": 0.85}), ("tic", 1.2, 9.0, {"tic_fraction": 1.4}), ("tic", 1.22, 25.0, {"tic_design_mach": 5.0})] + [
    ("moc", g, eps, {}) for g in (1.15, 1.25, 1.4) for eps in (4.0, 12.0, 30.0)]


def asked(kind: str, gamma: float, eps: float, **more) -> dict:
    return {"type": kind, "throat_diameter_m": 2.0 * RT, "exit_diameter_m": 2.0 * RT * math.sqrt(eps), "gamma": gamma, **more}


def _wall(row: tuple) -> dict:
    from rocketstudio.nozzle import contour, moc
    kind, g, eps, more = row
    ask = asked(kind, g, eps, **more)
    c = contour.build(ask)
    x, r, a = c.x[c.divergent_from:], c.r[c.divergent_from:], np.degrees(c.angle[c.divergent_from:])
    rt, re_ = 0.5 * ask["throat_diameter_m"], 0.5 * ask["exit_diameter_m"]
    start = c.stations["inflection" if kind == "tic" else "corner"]["x_m"]
    behind = x > start + 1e-12                                                            # after the arc, or after the corner itself
    rise = np.sign(np.diff(a[behind]))
    turns = int(np.sum(np.diff(rise[rise != 0]) != 0))
    kd = c.dims["downstream_radius_m"] / rt
    if kind == "tic":
        L = c.dims["length_m"] / rt
        fine = moc.truncated(g, re_ / rt, None if "tic_design_mach" in more else L, kd, more.get("tic_design_mach"), 2 * moc.LINES).wall
    else:
        fine = moc.minimum_length(g, re_ / rt, 2 * moc.LINES)
    at = x[behind]
    at = at[at <= fine.length * rt]
    moved = np.abs(fine.sample(at / rt)[:, 1] * rt - r[behind][:len(at)])
    ref = c.dims["reference_cone_length_m"]
    out = {"type": kind, "gamma": g, "area_ratio": eps, "throat_radius_m": float(np.min(c.r)), "asked_throat_radius_m": rt, "exit_radius_m": float(r[-1]), "asked_exit_radius_m": re_, "length_m": float(x[-1]),
           "largest_step_deg": float(np.max(np.abs(np.diff(a[x >= start]))[1 if kind == "moc" else 0:])), "one_steepest_point": turns <= 1, "steepest_at_throat_radii": float(x[behind][int(np.argmax(a[behind]))] / rt),
           "radius_grows": bool(np.all(np.diff(r) > -1e-12)), "net_doubled_rel": float(np.max(moved)) / re_, "divergence_factor": c.divergence["factor"],
           "cone_factor_same_length": 0.5 * (1.0 + math.cos(math.atan((re_ - rt) / float(x[-1])))), "design_mach": c.dims["design_mach"]}
    if kind == "tic":
        # with a design Mach number the length follows from the flow: it is asked of the fine net
        out["asked_length_m"] = more.get("tic_fraction", 1.0) * ref if "tic_design_mach" not in more else c.stations["exit"]["x_m"]
    return out


def p_walls() -> dict:
    from rocketstudio.nozzle import contour

    def refusal(ask: dict) -> dict:
        try:
            contour.build(ask)
        except contour.NozzleError as exc:
            return {"code": exc.code, "message": exc.message, "why": exc.why, "fix": exc.fix, "field": exc.field}
        return {}
    no_gas = {k: v for k, v in asked("tic", 1.2, 9.0).items() if k != "gamma"}
    return {"rows": [_wall(w) for w in WALLS],
            "refused": {"tic_too_short": refusal(asked("tic", 1.4, 5.0, tic_fraction=0.4)), "tic_needs_gamma": refusal(no_gas), "moc_needs_gamma": refusal({**no_gas, "type": "moc"}),
                        "exit_not_larger": refusal({**asked("moc", 1.2, 9.0), "exit_diameter_m": 0.03})}}


# ----------------------------------------------------------------------------- the nozzle as a solid

BASE = {"conical": {"type": "conical", "half_angle_rad": math.radians(15.0)}, "bell": {"type": "bell", "bell_fraction": 0.8}, "tic": {"type": "tic", "gamma": 1.22}, "moc": {"type": "moc", "gamma": 1.22}}
SHAPE = {"throat_diameter_m": 0.030, "exit_diameter_m": 0.030 * math.sqrt(12.0), "inlet_diameter_m": 0.070, "upstream_radius_ratio": 1.5, "downstream_radius_ratio": 0.382, "convergent_half_angle_rad": math.radians(35.0)}
WALL_M, CHAMBER_M = 0.004, 0.120


def of(kind: str) -> dict:
    from rocketstudio.nozzle import contour, module
    return module.contour_values(contour.build({**SHAPE, **BASE[kind]}))


def triangles(raw: bytes) -> np.ndarray:
    """(n, 3, 3) corners of a binary STL, as stored (millimetres)."""
    n = struct.unpack("<I", raw[80:84])[0]
    if len(raw) != 84 + 50 * n:
        raise ValueError(f"{len(raw)} bytes for {n} triangles")
    return np.frombuffer(raw, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84)["v"].astype(float)


def edges(t: np.ndarray) -> tuple[int, int]:
    """(edges that only one triangle has, edges that more than two have), corners taken as one where they are stored alike."""
    keys = np.unique(t.reshape(-1, 3), axis=0, return_inverse=True)[1].reshape(-1, 3)
    c = Counter()
    for a, b in ((0, 1), (1, 2), (2, 0)):
        c.update(map(tuple, np.sort(keys[:, (a, b)], axis=1).tolist()))
    return sum(v == 1 for v in c.values()), sum(v > 2 for v in c.values())


def signed_volume(t: np.ndarray) -> float:
    return float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6.0)


def measured(raw: bytes) -> dict:
    t = triangles(raw)
    o, d = edges(t)
    p = t.reshape(-1, 3)
    return {"open_edges": o, "doubled_edges": d, "triangles": len(t), "volume_m3": signed_volume(t) * 1e-9, "length_m": float(np.ptp(p[:, 0])) * 1e-3, "largest_diameter_m": 2e-3 * float(np.max(np.hypot(p[:, 1], p[:, 2])))}


def p_solids() -> dict:
    """The ten solids of X1 and X2, as the files a user saves; FreeCAD reads the STEP files in the next stage."""
    import verify_T27 as V
    from rocketstudio.nozzle import solid
    FILES.mkdir(parents=True, exist_ok=True)
    for f in [*FILES.glob("*.step"), *FILES.glob("*.stl")]:
        f.unlink()
    values, out = {k: of(k) for k in CONTOURS}, {}
    for name in V.SOLIDS:
        kind = name.split(",")[0].split()[0]
        opt = {"what": "wall" if name.endswith("wall") else "gas", "wall": WALL_M if name.endswith("wall") else None, "chamber": CHAMBER_M if "chamber" in name else 0.0}
        v = values[kind]
        raw = solid.to_stl(v, **opt)
        (FILES / f"{name}.stl").write_bytes(raw)
        (FILES / f"{name}.step").write_text(solid.to_step(v, **opt), encoding="ascii", newline="\n")
        g = v["geometry"]
        dims = {**SHAPE, "type": kind, "length_m": g["length_m"], "half_angle_rad": BASE[kind].get("half_angle_rad"), "theta_n_rad": g.get("theta_n_rad"), "theta_e_rad": g.get("theta_e_rad"), "wall_m": opt["wall"], "chamber_length_m": opt["chamber"] or None}
        out[name] = {**solid.dimensions(v, **opt), "dims": dims, "stl": measured(raw)}
        if kind in ("tic", "moc"):
            out[name]["contour"] = {k: v["contour"][k] for k in ("x_m", "r_m")}
    return out


# ----------------------------------------------------------------------------- the sidecar

@contextmanager
def sidecar(folder: Path):
    """get, post and run against a sidecar of its own; NASA CEA works in this process, as in the installed app's sidecar."""
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines, wait_job
    old = os.environ.get("ROCKETSTUDIO_EXPORT_DIR")
    os.environ["ROCKETSTUDIO_EXPORT_DIR"] = str(folder / "saved")
    httpd, _, _ = start(folder, engines=DownEngines())
    port = httpd.server_port

    class Api:
        @staticmethod
        def get(path):
            return req(port, "GET", path)[1]

        @staticmethod
        def ask(path, body=None):
            return req(port, "POST", path, body or {})

        @staticmethod
        def post(path, body=None):
            st, b = req(port, "POST", path, body or {})
            if st not in (200, 202):
                raise RuntimeError(f"{path}: {st} {json.dumps(b)[:300]}")
            return b

        @classmethod
        def run(cls, module):
            return wait_job(port, cls.post("/v1/project/solve", {"module": module})["job_id"], timeout=180.0)["result"]["outcomes"]

        @classmethod
        def put(cls, module, inputs):
            return cls.post("/v1/project/inputs", {"module": module, "inputs": inputs})
    try:
        yield Api
    finally:
        stop(httpd)
        os.environ.pop("ROCKETSTUDIO_EXPORT_DIR", None)
        if old is not None:
            os.environ["ROCKETSTUDIO_EXPORT_DIR"] = old


def alone(api, kind: str = "bell") -> dict:
    """A nozzle on its own, solved."""
    d = api.get("/v1/nozzle/defaults")["standalone"]
    d["contour"]["type"] = kind
    d["geometry"].update(throat_diameter_m=0.030, exit_diameter_m=0.100)
    api.put("nozzle", d)
    last = api.run("nozzle")[-1]
    if last["status"] != "solved":
        raise RuntimeError(json.dumps(last)[:300])
    return d


def p_saved() -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sidecar(Path(tmp)) as api:
        api.post("/v1/project/new", {"name": "saved"})
        d = alone(api)
        here = [str(Path(tmp)), str(Path.home()), str(ROOT)]
        words = {"dxf": lambda t: re.search(r"\$INSUNITS\s+70\s+4\b", t), "csv": lambda t: "SI units" in t.splitlines()[0] and "\nx_m,r_m," in t, "stl": lambda t: " mm" in t[:80], "step": lambda t: re.search(r"SI_UNIT\(\.MILLI\.,\.METRE\.\)", t)}
        rows = []
        for k in ("dxf", "csv", "stl", "step"):
            a = api.post("/v1/nozzle/export", {"kind": k})
            raw = Path(a["path"]).read_bytes()
            b = api.post("/v1/nozzle/export", {"kind": k})
            text = raw.decode("latin-1")
            rows.append({"kind": k, "filename": Path(a["path"]).name, "bytes": len(raw), "units_named": bool(words[k](text)), "no_path_of_this_computer": not any(h in text or h.replace("\\", "\\\\") in text for h in here), "same_bytes_twice": Path(b["path"]).read_bytes() == raw})
        d["geometry"]["exit_diameter_m"] = 0.09
        api.put("nozzle", d)
        refused = [api.ask("/v1/nozzle/export", {"kind": k}) for k in ("dxf", "csv", "stl", "step")]
    return {"rows": rows, "outdated_refused": all(st == 409 and b["code"] == "NOT_SOLVED" and "stale" in b["why"] for st, b in refused)}


def shown(scene: dict) -> np.ndarray:
    """The triangles of a scene as the page draws them."""
    m = scene["meshes"][scene["keys"][0]]
    v = np.frombuffer(base64.b64decode(m["v"]), dtype="<f4").reshape(-1, 6)[:, :3].astype(float)
    return v[np.frombuffer(base64.b64decode(m["i"]), dtype="<u4" if m["i32"] else "<u2").reshape(-1, 3).astype(int)]


def p_scene() -> dict:
    """Runs alone: it measures time."""
    from rocketstudio.nozzle import contour, moc
    rows, took = [], {}
    contour.build({**SHAPE, **BASE["tic"]})                                                # imports
    for k in CONTOURS:
        moc.truncated.cache_clear()
        t = time.perf_counter()
        contour.build({**SHAPE, **BASE[k], "exit_diameter_m": 0.0973})
        took[k] = time.perf_counter() - t
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sidecar(Path(tmp)) as api:
        api.post("/v1/project/new", {"name": "scene"})
        for k in CONTOURS:
            alone(api, k)
            t = time.perf_counter()
            s = api.post("/v1/nozzle/scene", {})
            sec = time.perf_counter() - t
            tri = shown(s["scene"])
            stl = measured(Path(api.post("/v1/nozzle/export", {"kind": "stl"})["path"]).read_bytes())
            rows.append({"type": s["type"], "open_edges": edges(tri)[0], "volume_m3": signed_volume(tri), "stl_volume_m3": stl["volume_m3"], "seconds": sec, "triangles": len(tri)})
    return {"rows": rows, "contour_s": took}


# ----------------------------------------------------------------------------- examples

def p_examples() -> dict:
    import verify_T27 as V
    from rocketstudio import examples
    out = {}
    entries = {e["id"]: e for e in examples.index()["examples"]}
    tutorials = {t["id"]: t for t in json.loads((ROOT / "data" / "help" / "tutorials.json").read_text(encoding="utf-8"))["tutorials"]}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sidecar(Path(tmp)) as api:
        for eid in V.EXAMPLES_NEW:
            api.post("/v1/examples/open", {"id": eid, "discard": True})
            doc = json.loads(api.get("/v1/project/document")["text"])
            api.run("nozzle")
            states = {m: s["status"] for m, s in api.get("/v1/project/status")["modules"].items()}
            v = api.get("/v1/liquid/view")
            p, x, n = v["values"]["performance"], v["values"], api.get("/v1/nozzle/view")
            e = entries[eid]
            out[eid] = {"states": states, "converged": api.get("/v1/liquid/page")["results"]["solve"]["state"] == "converged", "inputs_only": not doc.get("results"), "sources": e.get("sources"),
                        "tutorial": e["tutorial"] if (tutorials.get(e["tutorial"]) or {}).get("example") == eid else None, "propellant": f"{v['inputs']['propellant']['oxidizer']}/{v['inputs']['propellant']['fuel']}",
                        "feed": v["inputs"]["feed"]["kind"], "ambient_p_Pa": v["inputs"]["operating"]["ambient_p_Pa"], "separates": bool(n["screening"]["rows"][0]["criteria"]["summerfield"]["separates"]),
                        "pe_over_pa": n["operating"]["pe_Pa"] / 101325.0, "pc_Pa": p["pc_Pa"], "throat_area_m2": p["throat_area_m2"], "cstar_m_s": p["cstar_m_s"], "mdot_oxidizer_kg_s": p["mdot_oxidizer_kg_s"], "mdot_fuel_kg_s": p["mdot_fuel_kg_s"],
                        "thrust_vac_N": p["thrust_vac_N"], "isp_vac_s": p["isp_vac_s"], "exit_diameter_m": x["chamber"]["exit_diameter_m"], "warnings": v["warnings"]}
    return out


# ----------------------------------------------------------------------------- routes, help, command line

def _cli(*args: str, home: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "rocketstudio", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(home), env={**os.environ, "PYTHONPATH": str(ROOT / "engine")}, timeout=300)


def p_api() -> dict:
    import verify_T18 as V18
    import verify_T27 as V
    from rocketstudio import examples
    from rocketstudio.help import search
    from rocketstudio.units import format as uf
    res: dict = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sidecar(Path(tmp)) as api:
        api.post("/v1/project/new", {"name": "api"})
        # the Propellants page's point, then the engine from it
        api.put("thermo", {"propellants": {"fuel": [{"name": "RP-1"}], "oxidizer": [{"name": "LOX"}]}, "of": 2.3, "pc_Pa": 3.1e6, "pe_Pa": 7.0e4})
        pt = api.post("/v1/liquid/point")
        d = api.get("/v1/liquid/defaults?preset=pressure_fed")["inputs"]
        d.update(propellant={**d["propellant"], **pt["propellant"]}, operating=pt["operating"])
        api.post("/v1/liquid/inputs", {"inputs": d})
        solved = api.run("liquid")[-1]["status"] == "solved"
        page = api.get("/v1/liquid/page")
        got = api.get("/v1/liquid/view")["values"]
        res["liquid_point_from_propellants"] = solved and pt["operating"] == {"pc_Pa": 3.1e6, "of": 2.3, "pe_Pa": 7.0e4, "ambient_p_Pa": 101325.0} and got["propellant"]["fuel"]["id"] == "RP-1"

        def kinds(o) -> set:
            if isinstance(o, dict):
                own = {(o["kind"], o.get("unit"), o.get("unit_si"))} if isinstance(o.get("kind"), str) and ("title" in o) and ("value" in o or "key" in o) else set()
                return own.union(*[kinds(x) for x in o.values()], set())
            return set().union(*[kinds(x) for x in o], set()) if isinstance(o, list) else set()
        asked_kinds, failed = kinds(page["results"]) - {("text", None, None)}, []
        for system in ("SI", "Imperial"):
            for k, unit, unit_si in asked_kinds:
                try:
                    if k != "text" and "nan" in uf.format_quantity(1.234, k, system, unit or (unit_si if system == "SI" else None)):
                        failed.append((system, k, unit))
                except uf.UnitError:
                    failed.append((system, k, unit))
        res["liquid_page_table_units"] = len(asked_kinds) >= 15 and not failed or f"{len(asked_kinds)} kinds, failed {failed[:4]}"
        steps = {}
        for k in page["results"]["kpis"]:
            st, b = api.ask("/v1/help/calc", {"id": f"liquid-kpi-{k['id']}"})
            steps[k["id"]] = st == 200 and bool(b["formula"]) and len(b["inputs"]) >= 1 and all(x.get("value") is not None for x in b["inputs"]) and abs(b["result"]["value"] - k["value"]) <= 1e-9 * abs(k["value"]) and bool(b["references"]) or f"{st} {json.dumps(b)[:160]}"
        res["liquid_calc_steps"] = len(steps) >= 8 and all(v is True for v in steps.values()) or steps
        found = {q: json.dumps(search.find(q, None, None, 12)) for q in ("gas generator", "chugging", "minimum length nozzle", "STEP")}
        res["liquid_search_finds"] = "Cycle" in found["gas generator"] and "Stability" in found["chugging"] and "nozzle" in found["minimum length nozzle"].lower() and "nozzle" in found["STEP"].lower() or found
        # the nozzle of the engine
        n = api.get("/v1/nozzle/defaults")
        res["nozzle_defaults_liquid"] = n["has_engine"] is True and n["with_engine"]["engine"] == {"source": "liquid"} and n["with_engine"]["contour"]["type"] == got["chamber"]["nozzle_type"]
        api.put("nozzle", n["with_engine"])
        out = api.run("nozzle")[-1]["status"]
        v = api.get("/v1/nozzle/view")
        res["nozzle_reads_liquid"] = out == "solved" and all(abs(a / b - 1.0) < 1e-9 for a, b in ((v["geometry"]["throat_diameter_m"], got["chamber"]["throat_diameter_m"]), (v["geometry"]["length_m"], got["chamber"]["nozzle_length_m"]), (v["operating"]["thrust_vac_N"], got["performance"]["thrust_vac_N"]))) and v["engine_note"] is None
        st, b = api.ask("/v1/nozzle/geometry", {"throat_diameter_m": 0.02})
        res["nozzle_liquid_refuses_geometry"] = st == 409 and b["code"] == "SET_BY_ENGINE" and bool(b["fix"])
        for k in ("tic", "moc"):
            n["with_engine"]["contour"]["type"] = k
            api.put("nozzle", n["with_engine"])
            before_solve = api.post("/v1/nozzle/preview")
            ok = api.run("nozzle")[-1]["status"] == "solved"
            v = api.get("/v1/nozzle/view")
            g = v["geometry"]
            res[f"nozzle_{k}_solves"] = ok and g["type"] == k and abs(g["gamma"] - got["performance"]["gamma"]) < 1e-12 and g["design_mach"] > 1 and bool(v["engine_note"]) and any("not changed" in w for w in v["warnings"]) and any(c["method_id"] == "nozzle.moc" for c in v["credibility"])
            if k == "moc":
                res["nozzle_preview_uses_the_gas"] = before_solve["geometry"]["gamma"] == g["gamma"] and abs(before_solve["geometry"]["length_m"] / g["length_m"] - 1.0) < 1e-9
        s = api.post("/v1/nozzle/scene")
        res["nozzle_scene"] = s["status"] == "solved" and s["stale"] is False and s["type"] == "moc" and edges(shown(s["scene"]))[0] == 0 and s["scene"]["parts"][0]["id"] == "nozzle"
        w = api.post("/v1/nozzle/scene", {"solid": "wall", "wall_m": 0.004, "chamber": True})
        res["nozzle_scene_wall"] = w["options"] == {"what": "wall", "wall": 0.004, "chamber": got["chamber"]["cylinder_length_m"]} and abs(w["dimensions"]["length_m"] - s["dimensions"]["length_m"] - got["chamber"]["cylinder_length_m"]) < 1e-12 and 0 < w["volume_m3"]
        files = {}
        for name, body in (("stl", {"kind": "stl"}), ("step", {"kind": "step"}), ("chamber", {"kind": "step", "chamber": True}), ("wall", {"kind": "stl", "solid": "wall", "wall_m": 0.004})):
            r = api.post("/v1/nozzle/export", body)
            files[name] = (Path(r["path"]).name, Path(r["path"]).read_bytes())
        res["nozzle_export_stl"] = files["stl"][0].endswith("_gas.stl") and measured(files["stl"][1])["open_edges"] == 0 and measured(files["wall"][1])["open_edges"] == 0
        res["nozzle_export_step"] = files["step"][0].endswith("_gas.step") and files["step"][1].startswith(b"ISO-10303-21;") and b"AUTOMOTIVE_DESIGN" in files["step"][1]
        res["nozzle_export_chamber"] = files["chamber"][0].endswith("_gas_chamber.step") and b"with chamber" in files["chamber"][1] and files["chamber"][1] != files["step"][1]
        st, b = api.ask("/v1/nozzle/export", {"kind": "step", "solid": "wall"})
        res["nozzle_export_wall_refused"] = st == 422 and b["code"] == "WALL_NEEDED" and b["field"] == "wall_m" and bool(b["fix"])
        st, b = api.ask("/v1/nozzle/export", {"kind": "iges"})
        res["nozzle_export_unknown_refused"] = st == 400 and b["code"] == "BAD_KIND" and "step" in b["fix"]
        d["operating"]["pc_Pa"] = 2.9e6
        api.post("/v1/liquid/inputs", {"inputs": d})
        refused = [api.ask("/v1/nozzle/export", {"kind": k}) for k in ("dxf", "csv", "stl", "step")]
        res["nozzle_export_stale_refused"] = all(st == 409 and b["code"] == "NOT_SOLVED" for st, b in refused) and api.post("/v1/nozzle/scene")["stale"] is True
        # examples, tutorials, a new project
        listed = {e["id"]: e for e in api.get("/v1/examples")["examples"]}
        res["examples_listed"] = set(V.EXAMPLES_NEW) <= listed.keys() and all(listed[e]["description"] and listed[e]["modules"] == ["liquid", "nozzle"] for e in V.EXAMPLES_NEW) and all(api.get(f"/v1/home/picture?example={e}")["picture"]["shapes"] for e in V.EXAMPLES_NEW)
        tut = {t["id"]: t for t in api.get("/v1/help/tutorials")["tutorials"]}
        ids, pages = V18._ui_ids(ROOT), V18._nav_pages(ROOT)
        lost = [f"{e}: {s.get('page')} {s.get('controls')}" for e in V.EXAMPLES_NEW for s in (tut.get(listed[e]["tutorial"]) or {"steps": [{}]})["steps"] if s.get("page") not in pages or not s.get("text") or any(c not in ids for c in s.get("controls") or [])]
        res["examples_tutorials"] = all(len(tut[listed[e]["tutorial"]]["steps"]) >= V18.TUTORIAL_STEPS_MIN for e in V.EXAMPLES_NEW) and not lost or lost
        api.post("/v1/project/new", {"name": "New liquid engine", "discard": True})
        blank = api.get("/v1/liquid/page")
        api.post("/v1/liquid/inputs", {"inputs": api.get("/v1/liquid/defaults?preset=gas_generator")["inputs"]})
        res["new_project_liquid"] = blank["status"] == "absent" and blank["results"] is None and api.run("liquid")[-1]["status"] == "solved" and api.get("/v1/liquid/page")["results"]["solve"]["state"] == "converged"
        from rocketstudio.io import project_file
        path = Path(tmp) / "lm.rocketstudio"
        path.write_text(examples.text_of(V.EXAMPLES_NEW[1])[1], encoding="utf-8", newline="\n")
        r = _cli("solve", "nozzle", str(path), "--no-store", "--json", home=Path(tmp))
        p = project_file.load(path).results
        res["cli_solves_example"] = r.returncode == 0 and {m: x.status for m, x in p.items()} == {"liquid": "solved", "nozzle": "solved"} or f"{r.returncode} {r.stdout[-200:]} {r.stderr[-200:]}"
    return res


def p_golden() -> dict:
    import verify_T27 as V
    from rocketstudio.core import golden
    rep = golden.run(golden.CASES_DIR, golden.GOLDEN_DIR, only=list(V.GOLDEN_CASES), seed_missing=False)
    rows = []
    for c in rep["cases"]:
        ref, gold = c.get("reference") or {}, c.get("golden") or {}
        ok = ref.get("status") == "pass" and gold.get("status") == "pass"
        rows.append({"id": c.get("id") or c.get("case"), "status": "pass" if ok else "fail", "summary": f"{ref.get('summary')}; golden values: {gold.get('status')}"})
    return {"cases": rows}


def p_unchanged() -> dict:
    """verify_T27 Z1 against tools/t27/before.json. Another system rounds the last bits of a sine its own way: there the old commit is solved again, where it is at hand."""
    doc = json.loads(before.FILE.read_text(encoding="utf-8"))
    old = doc if doc.get("system") == before.system() else before.of_commit(doc["commit"])
    now, rows = before.hashes(), []
    for name, kinds in old["cases"].items():
        rows += [{"case": name, "what": k, "before": h, "now": (now.get(name) or {}).get(k)} for k, h in kinds.items()]
    return {"before_commit": doc["commit"], "system": before.system(), "rows": rows}


PARTS = [("prandtl_meyer", p_prandtl_meyer), ("minimum_length", p_minimum_length), ("published_tic", p_published_tic), ("walls", p_walls), ("solids", p_solids), ("saved", p_saved), ("scene", p_scene),
         ("examples", p_examples), ("api", p_api), ("golden", p_golden), ("unchanged", p_unchanged)]
ALONE = ("scene",)
