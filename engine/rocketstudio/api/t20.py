"""Sidecar routes of T20: the Test Data module (TST-01..07, UX-TD1..TD3) and the hybrid pages' drawings, exports and sizing
proposal (HYB-06, UX-HY1..HY4). Solving goes through the generic project solve (job project.solve, module "test_data" or
"hybrid"), so both run through the stale graph like every other module. All SI; errors {code, message, why, fix, field}.

  POST /v1/testdata/sniff        {text}: format, columns, units from the header, 20 rows, a proposed mapping (UX-TD1)
  POST /v1/testdata/import       {text, mapping, name, file, kind, settings?, motor?}: the record into the project (one undo step)
  POST /v1/testdata/preview      {record_id, settings?, motor?}: tare, filter, burn and reduction without storing (handle drags)
  POST /v1/testdata/record       {record_id, name?, settings?, motor?, export?, coalesce?}: change a record (one undo step)
  POST /v1/testdata/remove       {record_id}
  POST /v1/testdata/active       {record_id}
  POST /v1/testdata/calibration  {calibration | null}: the calibration set-up (TST-04)
  POST /v1/testdata/coldflow     {coldflow | null}: the cold-flow set-up (TST-06)
  GET  /v1/testdata/view         records (without channels), status, values, warnings, credibility, design suggestions
  GET  /v1/testdata/design       fixed inputs for calibration taken from the project's solid or hybrid motor
  POST /v1/testdata/apply        calibrated values into the design motor (one undo step; TST-04 "Apply to design")
  POST /v1/testdata/export       {kind: eng | rse, record_id?}: the measured curve as a motor file (TST-05), trimmed and reduced
                                 by TST-09 unless the record's export block says trim: false
  POST /v1/testdata/trim         {record_id?, trim_fraction?, max_points?}: the TST-09 trim and reduction of the measured curve
                                 without storing (the Results tab's preview; the settings are kept with /v1/testdata/record export)
  GET  /v1/hybrid/drawings       the hybrid drawings (UX-HY4)
  GET  /v1/hybrid/tank           the tank over the burn for the Tank tab (UX-HY3): pressure, temperature, mass, quality, liquid level
  POST /v1/hybrid/export         {kind: eng | rse | csv | dxf_section | dxf_port} (HYB-06)
  POST /v1/hybrid/apply-proposal the sizing proposal as the simulate-mode motor (one undo step)
"""

from __future__ import annotations

import copy
import datetime as _dt
import math
import re
from typing import Any

from .ui_routes import RouteError, export_save

TD = "test_data"
HYBRID_ROUTES = ("/v1/hybrid/drawings", "/v1/hybrid/export", "/v1/hybrid/apply-proposal", "/v1/hybrid/tank")
SAFE = re.compile(r"[^A-Za-z0-9._ -]+")


def _err(exc: Exception, status: int = 422) -> RouteError:
    d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "T20_ERROR", "message": str(exc)}
    return RouteError(str(d.get("code") or "T20_ERROR"), str(d.get("message") or exc), str(d.get("why") or ""),
                      str(d.get("fix") or ""), str(d.get("field") or ""), status=status)


def _module(sc: Any, mid: str) -> dict:
    m = sc.session.module(mid)
    if m["inputs"] is None:
        m["status"] = "absent"
    return m


def _values(m: dict) -> dict | None:
    r = m.get("result") or {}
    return r.get("values") if r.get("status") == "solved" else None


def _inputs(sc: Any) -> dict:
    m = _module(sc, TD)
    return copy.deepcopy(m["inputs"]) if isinstance(m["inputs"], dict) else {"records": []}


def _write(sc: Any, inputs: dict, coalesce: str | None = None) -> dict:
    from ..testdata.module import TestDataInputs
    try:
        TestDataInputs.model_validate(inputs)
    except Exception as exc:  # noqa: BLE001 - pydantic's message is the answer
        raise RouteError("BAD_INPUTS", str(exc).splitlines()[0][:300], why=str(exc)[:1500], field="inputs", status=422) from None
    return sc.session.set_inputs(TD, inputs=inputs, coalesce=coalesce)


def _record(inputs: dict, rid: Any) -> dict:
    for r in inputs.get("records") or []:
        if r.get("id") == rid:
            return r
    raise RouteError("NO_RECORD", f"no record {rid!r} in the project", fix="import a record first", field="record_id", status=404)


def _stem(sc: Any, what: str) -> str:
    name = SAFE.sub("_", str(sc.session.status().get("name") or "project")).strip(" ._") or "project"
    return f"{name}_{what}"


# ------------------------------------------------------------------------------ test data

def sniff(sc: Any, body: dict) -> dict:
    from ..testdata import importer
    from ..testdata.errors import TestDataError
    try:
        return importer.sniff(body.get("text") if isinstance(body.get("text"), str) else b"")
    except TestDataError as exc:
        raise _err(exc) from None


def import_record(sc: Any, body: dict) -> dict:
    from ..testdata import importer
    from ..testdata.errors import TestDataError
    text = body.get("text")
    if not isinstance(text, str):
        raise RouteError("BAD_FILE", "give the file as text", field="text")
    mapping = body.get("mapping") if isinstance(body.get("mapping"), dict) else {}
    try:
        rec = importer.parse(text, mapping)
    except TestDataError as exc:
        raise _err(exc) from None
    inp = _inputs(sc)
    recs = inp.setdefault("records", [])
    ids = {r.get("id") for r in recs}
    k = len(recs) + 1
    while f"r{k}" in ids:
        k += 1
    rid = f"r{k}"
    kind = body.get("kind") if body.get("kind") in ("hot_fire", "cold_flow") else ("cold_flow" if "dp" in rec.channels else "hot_fire")
    entry = {"id": rid, "name": str(body.get("name") or body.get("file") or rid)[:80], "kind": kind, "file": str(body.get("file") or "")[:200],
             "imported": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "mapping": {"columns": mapping.get("columns"), "units": rec.units, "columns_used": rec.columns,
                         "ambient_Pa": mapping.get("ambient_Pa", 101325.0), "dropped_rows": len(rec.dropped_rows)},
             "channels": rec.channels, "settings": body.get("settings") if isinstance(body.get("settings"), dict) else {},
             "motor": body.get("motor") if isinstance(body.get("motor"), dict) else {}, "export": {}}
    recs.append(entry)
    inp["active"] = rid
    st = _write(sc, inp)
    return {"record_id": rid, "rows": rec.rows, "dropped_rows": rec.dropped_rows[:50], "notes": rec.notes, "status": st}


def preview(sc: Any, body: dict) -> dict:
    from ..testdata import module
    from ..testdata.errors import TestDataError
    inp = _inputs(sc)
    r = copy.deepcopy(_record(inp, body.get("record_id") or inp.get("active")))
    if isinstance(body.get("settings"), dict):
        r["settings"] = body["settings"]
    if isinstance(body.get("motor"), dict):
        r["motor"] = body["motor"]
    try:
        _, out = module.run_record(r)
    except TestDataError as exc:
        raise _err(exc) from None
    if not body.get("series"):
        out.pop("series", None)
    return out


def change_record(sc: Any, body: dict) -> dict:
    inp = _inputs(sc)
    r = _record(inp, body.get("record_id"))
    for k in ("name", "settings", "motor", "export", "kind"):
        if k in body:
            r[k] = body[k]
    co = body.get("coalesce")
    return _write(sc, inp, coalesce=str(co)[:60] if co else None)


def remove_record(sc: Any, body: dict) -> dict:
    inp = _inputs(sc)
    _record(inp, body.get("record_id"))
    inp["records"] = [r for r in inp["records"] if r.get("id") != body.get("record_id")]
    if inp.get("active") == body.get("record_id"):
        inp["active"] = inp["records"][0]["id"] if inp["records"] else None
    for k in ("calibration", "coldflow"):
        if isinstance(inp.get(k), dict) and inp[k].get("record_id") == body.get("record_id"):
            inp[k] = None
    return _write(sc, inp)


def set_active(sc: Any, body: dict) -> dict:
    inp = _inputs(sc)
    _record(inp, body.get("record_id"))
    inp["active"] = body["record_id"]
    return _write(sc, inp)


def set_block(name: str):
    def route(sc: Any, body: dict) -> dict:
        inp = _inputs(sc)
        inp[name] = body.get(name)
        return _write(sc, inp)
    return route


def _find(d: Any, key: str, depth: int = 0) -> Any:
    if depth > 6:
        return None
    if isinstance(d, dict):
        if key in d and isinstance(d[key], (int, float)) and not isinstance(d[key], bool):
            return d[key]
        for v in d.values():
            r = _find(v, key, depth + 1)
            if r is not None:
                return r
    return None


def _mean_ratio(cur: dict, num: str, den: str, at: float) -> float | None:
    try:
        xs = [f / (p * at) for f, p in zip(cur[num], cur[den]) if f and p and p > 0]
    except (KeyError, TypeError):
        return None
    xs = sorted(xs)
    if not xs:
        return None
    mid = xs[len(xs) // 5: max(len(xs) // 5 + 1, 4 * len(xs) // 5)]
    return sum(mid) / len(mid)


def design(sc: Any) -> dict:
    """Fixed inputs for the calibration models from the project's motor (the user can change every one)."""
    out: dict[str, Any] = {"solid": None, "hybrid": None}
    s = _module(sc, "solid")
    si = s["inputs"] if isinstance(s["inputs"], dict) else None
    if si and si.get("segments") and si.get("nozzle"):
        segs = si["segments"]
        bates = [g for g in segs if g.get("shape") == "bates"]
        f: dict[str, Any] = {"throat_diameter_m": si["nozzle"].get("throat_diameter_m"),
                             "density_kg_m3": (si.get("propellant") or {}).get("density_kg_m3")}
        if bates and len(bates) == len(segs):
            g = bates[0]
            f.update(segments=len(segs), outer_diameter_m=g.get("outer_diameter_m"), core_diameter_m=g.get("core_diameter_m"),
                     segment_length_m=g.get("length_m"))
        v = _values(s)
        note = []
        if v:
            cs = _find(v, "cstar_m_s")
            eff = float((si.get("propellant") or {}).get("combustion_efficiency") or 1.0)
            if cs:
                f["cstar_m_s"] = float(cs)
                note.append("c* from the solved motor's thermochemistry")
            nom = v.get("nominal") or {}
            at = nom.get("throat_area_m2")
            cf = _mean_ratio(nom.get("curves") or {}, "thrust_amb_N", "pc_Pa", at) if at else None
            if cf:
                f["cf"] = cf / float(si["nozzle"].get("efficiency") or 1.0)
                note.append("Cf from the solved motor's thrust / (Pc At), divided by the nozzle efficiency")
            _ = eff
        law = (si.get("propellant") or {}).get("burn_rate") or {}
        init = {}
        if law.get("ranges"):
            init = {"a": law["ranges"][0]["a_m_s_Pa_n"], "n": law["ranges"][0]["n"]}
        if si.get("more_propellants") and any(g.get("propellant_key") for g in segs):         # SOL-14 (T21a)
            note.append("this motor has segments of other propellants: the calibration model burns one propellant in every segment")
        out["solid"] = {"model": "solid_bates", "fixed": f, "init": init, "all_bates": bool(bates and len(bates) == len(segs)),
                        "note": "; ".join(note) or "simulate the motor to fill c* and Cf"}
    h = _module(sc, "hybrid")
    hi = h["inputs"] if isinstance(h["inputs"], dict) else None
    if hi and hi.get("grain") and hi.get("nozzle"):
        g, nz = hi["grain"], hi["nozzle"]
        f = {"port_diameter_m": g.get("port_diameter_m"), "outer_diameter_m": g.get("outer_diameter_m"), "length_m": g.get("length_m"),
             "fuel_density_kg_m3": (hi.get("propellant") or {}).get("fuel_density_kg_m3"), "throat_diameter_m": nz.get("throat_diameter_m")}
        v = _values(h)
        init = {}
        if v:
            nom = v.get("nominal") or {}
            cur = nom.get("curves") or {}
            eta_c = float((hi.get("propellant") or {}).get("combustion_efficiency") or 1.0)
            cs = [x for x in cur.get("cstar_m_s") or [] if x]
            if cs:
                f["cstar_m_s"] = sorted(cs)[len(cs) // 2] / eta_c
            at = nom.get("throat_area_m2")
            cf = _mean_ratio(cur, "thrust_amb_N", "pc_Pa", at) if at else None
            if cf:
                f["cf"] = cf / float(nz.get("efficiency") or 1.0)
            law = (v.get("regression") or {}).get("law") or {}
            if law.get("a_si"):
                init = {"a": law["a_si"], "n": law["n"]}
        out["hybrid"] = {"model": "hybrid_single_port", "fixed": f, "init": init,
                         "note": "c* is the solved burn's median c* over the combustion efficiency; Cf from thrust / (Pc At)" if v
                         else "simulate the motor to fill c* and Cf"}
    return out


def view(sc: Any) -> dict:
    m = _module(sc, TD)
    inp = m["inputs"] if isinstance(m["inputs"], dict) else None
    recs = []
    for r in (inp or {}).get("records") or []:
        ch = r.get("channels") or {}
        recs.append({k: r.get(k) for k in ("id", "name", "kind", "file", "imported", "mapping", "settings", "motor", "export")}
                    | {"channels": sorted(ch), "rows": len(ch.get("time") or [])})
    res = m.get("result") or {}
    return {"module": TD, "status": m["status"], "why": m.get("why") or [], "records": recs, "active": (inp or {}).get("active"),
            "calibration": (inp or {}).get("calibration"), "coldflow": (inp or {}).get("coldflow"), "erosion": (inp or {}).get("erosion"),
            "values": res.get("values") if res.get("status") == "solved" else None, "warnings": res.get("warnings") or [],
            "credibility": res.get("credibility") or [], "error": res.get("error"), "design": design(sc)}


def apply(sc: Any, body: dict) -> dict:
    """Calibrated values into the design motor, one undo step (TST-04 'Apply to design')."""
    m = _module(sc, TD)
    v = _values(m)
    cal = (v or {}).get("calibration")
    if not cal or m["status"] != "solved":
        raise RouteError("NO_CALIBRATION", "there is no current calibration to apply", fix="Reduce and calibrate first",
                         why="the test result is stale" if m["status"] == "stale" else "not calibrated", field="calibration", status=409)
    target = cal.get("target") or ("solid" if cal["model"] == "solid_bates" else "hybrid")
    d = _module(sc, target)
    if not isinstance(d["inputs"], dict):
        raise RouteError("NO_DESIGN", f"the project has no {target} motor to apply the calibration to", field="target", status=409)
    new = copy.deepcopy(d["inputs"])
    vals = {r["id"]: r for r in cal["parameters"]}
    changed, skipped = [], []
    if target == "solid" and any((g or {}).get("propellant_key") for g in new.get("segments") or []) and set(vals) & {"a", "n", "eta_cstar"}:
        skipped.append("the segments' other propellants keep their own burn rates and efficiencies: the calibration goes to the motor's first propellant")
    rec_name = cal.get("record_id")
    ci = ", ".join(f"{k} {r['value']:.4g} [{r['ci_low']:.4g}, {r['ci_high']:.4g}]" for k, r in vals.items())
    src = f"calibrated to test record {rec_name} (Test Data, {cal['level']:.0%} intervals: {ci})"

    def put(path: list[str], value: float, lo: float, hi: float, label: str):
        if not (lo < value <= hi):
            skipped.append(f"{label} {value:.4g} is outside {lo:g}..{hi:g}: not applied")
            return
        cur = new
        for k in path[:-1]:
            cur = cur.setdefault(k, {})
        cur[path[-1]] = float(value)
        changed.append(label)
    if "eta_cstar" in vals:
        put(["propellant", "combustion_efficiency"], vals["eta_cstar"]["value"], 0.0, 1.05, "combustion (c*) efficiency")
    if "eta_cf" in vals:
        put(["nozzle", "efficiency"], vals["eta_cf"]["value"], 0.0, 1.0, "nozzle (Cf) efficiency")
    a = (vals.get("a") or {}).get("value")
    n = (vals.get("n") or {}).get("value", cal["values"].get("n"))
    if a is not None:
        if target == "solid":
            br = new.setdefault("propellant", {}).get("burn_rate") or {}
            pcs = (v["records"].get(rec_name) or {}).get("kpis") or {}
            pmax = float((pcs.get("pc_max_Pa") or {}).get("value") or 1e7)
            new["propellant"]["burn_rate"] = {"ranges": [{"p_min_Pa": 0.0, "p_max_Pa": max(pmax * 1.2, 1e5), "a_m_s_Pa_n": float(a), "n": float(n)}],
                                              "source": src, **({"sigma_p_per_K": br["sigma_p_per_K"]} if br.get("sigma_p_per_K") is not None else {}),
                                              **({"T_ref_K": br["T_ref_K"]} if br.get("T_ref_K") else {})}
            changed.append("burn rate a and n")
        else:
            gox = cal.get("gox_span") or None
            old = (new.get("regression") or {})
            ox = (new.get("feed") or {}).get("oxidizer") or (new.get("propellant", {}).get("pair", "N2O/").split("/")[0])
            fuel = new.get("propellant", {}).get("pair", "/HTPB").split("/")[-1]
            lo, hi = (gox or [cal["x_ref"] * 0.5, cal["x_ref"] * 1.5])
            new["regression"] = {"custom": {"id": f"calibrated-{rec_name}", "name": f"Calibrated to {rec_name}", "oxidizer": ox if ox in ("N2O", "GOX", "LOX", "H2O2") else "N2O",
                                            "fuel": fuel, "a": float(a), "n": float(n), "units": "m/s, Gox in kg/m2-s", "gox_min_kg_m2s": float(lo),
                                            "gox_max_kg_m2s": float(hi), "conditions": "the calibrated static fire's flux span",
                                            "source": src + "; " + str(old.get("law_id") or "custom law") + " before"}}
            changed.append("regression law a and n (custom law)")
    if not changed:
        raise RouteError("NOTHING_APPLIED", "no calibrated value could be applied", why="; ".join(skipped), field="calibration", status=409)
    st = sc.session.set_inputs(target, inputs=new)
    return {"target": target, "changed": changed, "skipped": skipped, "status": st}


def export(sc: Any, body: dict) -> dict:
    from ..testdata import export as tx
    from ..testdata import module
    from ..testdata.errors import TestDataError
    kind = body.get("kind")
    if kind not in ("eng", "rse"):
        raise RouteError("BAD_KIND", f"unknown export kind {kind!r}", fix="eng or rse", field="kind", status=400)
    m = _module(sc, TD)
    if m["status"] != "solved":
        raise RouteError("NOT_SOLVED", "the test record has no current reduction to export", fix="Reduce first", field="test_data", status=409)
    inp = _inputs(sc)
    r = _record(inp, body.get("record_id") or inp.get("active"))
    try:
        p, red = module.run_record(r)
        vv = tx.values(p, red, r.get("export") or {}, r.get("name") or r["id"])
        text = tx.to_eng(vv) if kind == "eng" else tx.to_rse(vv)
    except TestDataError as exc:
        raise _err(exc) from None
    except Exception as exc:  # noqa: BLE001
        if hasattr(exc, "as_dict"):
            raise _err(exc) from None
        raise
    return dict(export_save(sc.export_dir, {"filename": _stem(sc, f"measured_{r['id']}") + "." + kind, "text": text}), kind=kind)


def trim_preview(sc: Any, body: dict) -> dict:
    from ..testdata import module, reduce
    from ..testdata import export as tx
    from ..testdata import trim as tr
    from ..testdata.errors import TestDataError
    inp = _inputs(sc)
    r = _record(inp, body.get("record_id") or inp.get("active"))
    hw = dict(r.get("export") or {})
    for k in ("trim_fraction", "max_points"):
        if body.get(k) is not None:
            hw[k] = body[k]
    try:
        p, _ = module.run_record(r)
        t, f = reduce.measured_curve(p)
        frac = hw.get("trim_fraction", tr.FRACTION_DEFAULT)
        if isinstance(frac, bool) or not isinstance(frac, (int, float)):
            raise TestDataError("BAD_TRIM", "trim_fraction must be a number (0.05 = 5 % of the peak)", field="export.trim_fraction")
        res = tr.trim_reduce(t, f, float(frac), hw.get("max_points", tr.MAX_POINTS_DEFAULT))
        cg = None
        try:                                       # the CG curve needs the motor's length and masses (export block)
            cg = tx.curve_values(t, f, dict(hw, propellant_mass_kg=hw.get("propellant_mass_kg") or (r.get("motor") or {}).get("propellant_mass_kg")),
                                 "preview")["curve_points"]
        except TestDataError:
            pass
    except TestDataError as exc:
        raise _err(exc) from None
    trm, rd = res["trimmed"], res["reduced"]
    step = max(1, len(trm["t_s"]) // 2000)
    return {"record_id": r["id"], "rule": res["rule"], "fraction": trm["fraction"], "max_points": rd["max_points"],
            "start_s": trm["start_s"], "end_s": trm["end_s"], "cut_before": trm["cut_before"], "cut_after": trm["cut_after"],
            "points_in": trm["points_in"], "points_trimmed": trm["points"], "points_reduced": rd["count"],
            "impulse_trimmed_Ns": rd["impulse_trimmed_Ns"], "impulse_reduced_Ns": rd["impulse_reduced_Ns"], "impulse_rel": res["impulse_rel"],
            "peak_trimmed_N": rd["peak_trimmed_N"], "peak_reduced_N": rd["peak_reduced_N"], "peak_rel": res["peak_rel"],
            "scale": rd["scale"], "shape_error_N": rd["shape_error_N"],
            "trimmed": {"t_s": trm["t_s"][::step] + ([trm["t_s"][-1]] if (len(trm["t_s"]) - 1) % step else []),
                        "thrust_N": trm["thrust_N"][::step] + ([trm["thrust_N"][-1]] if (len(trm["t_s"]) - 1) % step else [])},
            "reduced": {"t_s": [0.0] + [q[0] for q in rd["points"]], "thrust_N": [0.0] + [q[1] for q in rd["points"]]},
            "cg": ({"t_s": cg["t_s"], "cg_m": cg["cg_m"], "mass_kg": cg["mass_kg"], "cg_from": cg["cg_from"]} if cg else None),
            "can_export": cg is not None}


# ------------------------------------------------------------------------------ hybrid pages (HYB-06, UX-HY4, sizing proposal)

def hybrid_drawings(sc: Any) -> dict:
    from ..hybrid import export as hx
    m = _module(sc, "hybrid")
    if not isinstance(m["inputs"], dict):
        return {"drawings": [], "status": m["status"], "stale": False, "can_export": False, "files": [], "note": "No hybrid motor in the project yet."}
    st = sc.session.status()
    return hx.drawings(m["inputs"], _values(m), st.get("name") or "", m["status"], st.get("revision", 1))


def hybrid_export(sc: Any, body: dict) -> dict:
    from ..hybrid import export as hx
    kind = body.get("kind")
    if kind not in hx.EXPORTS:
        raise RouteError("BAD_KIND", f"unknown export kind {kind!r}", fix="one of: " + ", ".join(hx.EXPORTS), field="kind", status=400)
    m = _module(sc, "hybrid")
    values = _values(m)
    if values is None or m["status"] != "solved":
        raise RouteError("NOT_SOLVED", "the hybrid motor has no current result to export",
                         why="the result is stale: inputs changed since the last run" if m["status"] == "stale" else "it has not been solved",
                         fix="Simulate the motor, then export", field="hybrid", status=409)
    try:
        if kind.startswith("dxf_"):
            text = hx.to_dxf(values, m["inputs"])[kind[4:]]
        else:
            text = {"eng": hx.to_eng, "rse": hx.to_rse, "csv": hx.to_csv}[kind](values)
    except Exception as exc:  # noqa: BLE001
        if hasattr(exc, "as_dict"):
            raise _err(exc) from None
        raise
    return dict(export_save(sc.export_dir, {"filename": _stem(sc, "hybrid") + hx.EXPORTS[kind], "text": text}), kind=kind)


def hybrid_tank(sc: Any) -> dict:
    """UX-HY3: the tank's state at each stored instant. The liquid volume fraction is stored with the burn; for a result saved
    without it (about 5 s the first time: this process loads the property table) it follows from the stored mass and quality and the
    saturated liquid density at the stored temperature (CoolProp through rocketstudio.hybrid.n2o). A pressurant-topped tank stores
    no quality: its liquid follows from the N2O mass, with the ullage holding saturated N2O vapour beside the helium (as the feed)."""
    m = _module(sc, "hybrid")
    values = _values(m)
    out: dict[str, Any] = {"status": m["status"], "stale": m["status"] == "stale", "available": False}
    if values is None:
        out["note"] = "Simulate the motor to see its tank."
        return out
    tank, feed = values.get("tank") or {}, values.get("feed") or {}
    cur = values["nominal"]["curves"]
    out.update(kind=feed.get("kind"), tank=tank, t_s=cur["t_s"], p_tank_Pa=cur.get("p_tank_Pa"), T_tank_K=cur.get("T_tank_K"), **({"T_vapour_K": cur["T_vapour_K"]} if cur.get("T_vapour_K") else {}),
               quality=cur.get("quality"), m_oxidizer_kg=cur.get("m_oxidizer_kg"), pc_Pa=cur.get("pc_Pa"),
               liquid_runout_s=values["nominal"].get("liquid_runout_s"), events=values.get("events") or [])
    if feed.get("kind") not in ("n2o_blowdown", "n2o_pressurant") or not tank.get("volume_m3"):
        out["note"] = "This feed has no self-pressurising N2O tank: the readouts show the supply pressure only."
        return out
    stored = cur.get("liquid_fraction")
    if stored and len(stored) == len(cur["t_s"]):
        out.update(available=True, liquid_fraction=stored)
        return out
    from ..hybrid import n2o
    lf = []
    V, topped = float(tank["volume_m3"]), feed["kind"] == "n2o_pressurant"
    try:
        for T, x, mm in zip(cur["T_tank_K"], cur["quality"], cur["m_oxidizer_kg"]):
            if T is None or mm is None or (x is None and not topped):
                lf.append(None)
                continue
            s = n2o.sat(float(T))
            liquid = (float(mm) - s.rho_v * V) / (1.0 - s.rho_v / s.rho_l) if topped else float(mm) * (1.0 - float(x))
            lf.append(max(0.0, min(1.0, liquid / s.rho_l / V)))
    except Exception as exc:  # noqa: BLE001 - shown on the tab, not thrown
        out["note"] = f"liquid level not available: {getattr(exc, 'message', exc)}"
        return out
    out.update(available=True, liquid_fraction=lf)
    return out


def hybrid_apply_proposal(sc: Any, body: dict) -> dict:
    m = _module(sc, "hybrid")
    values = _values(m)
    sz = (values or {}).get("sizing") or {}
    prop, sim = sz.get("proposal"), sz.get("simulate_inputs")
    if not prop or not sim:
        raise RouteError("NO_PROPOSAL", "there is no sizing proposal to use", fix="run Size first", field="hybrid", status=409)
    new = copy.deepcopy(m["inputs"])
    new["mode"] = "simulate"
    new["grain"] = dict(sim["grain"])
    new["nozzle"] = dict(sim["nozzle"])
    new["feed"] = copy.deepcopy(sim["feed"])
    return sc.session.set_inputs("hybrid", inputs=new)


GET = {"/v1/testdata/view": view, "/v1/testdata/design": design, "/v1/hybrid/drawings": hybrid_drawings, "/v1/hybrid/tank": hybrid_tank}
POST = {"/v1/testdata/sniff": sniff, "/v1/testdata/import": import_record, "/v1/testdata/preview": preview,
        "/v1/testdata/record": change_record, "/v1/testdata/remove": remove_record, "/v1/testdata/active": set_active,
        "/v1/testdata/calibration": set_block("calibration"), "/v1/testdata/coldflow": set_block("coldflow"),
        "/v1/testdata/apply": apply, "/v1/testdata/export": export, "/v1/testdata/trim": trim_preview, "/v1/hybrid/export": hybrid_export,
        "/v1/hybrid/apply-proposal": hybrid_apply_proposal}
BODY_ROUTES = ("/v1/testdata/sniff", "/v1/testdata/import")


def handle(handler: Any, method: str, path: str) -> bool:
    if not (path.startswith("/v1/testdata/") or path in HYBRID_ROUTES):
        return False
    sc = handler.sc
    if path in GET:
        if method != "GET":
            handler._err(405, "METHOD", f"use GET on {path}")
            return True
        handler._json(200, GET[path](sc))
        return True
    if path in POST:
        if method != "POST":
            handler._err(405, "METHOD", f"use POST on {path}")
            return True
        handler._json(200, POST[path](sc, handler._body()))
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True


_ = math
