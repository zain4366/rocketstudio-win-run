"""Validation page (HLP-03; T18): every reference case of validation/cases with its source, the quantity compared, the reference,
our value, our error and its tolerance, read from the results the verify scripts already use (no second copy of a number), plus
the CERT-05 .ork table (T11 mass and CG, T12 CP and margin vs OpenRocket 24.12) and the open failure the owner accepted: FR-T20-01
(T32; FR-T17-01 is a timed run by a person, not a number to compare; T32a closed FR-T15-01 and FR-T19-02).

The result files are read where they are: the repository's results/ in development, the copies the sidecar spec ships (the same
files, byte for byte, under the bundle's results/) in the installed app. RESULT_FILES is the one list of them (the spec reads it).
Tolerances are the ones the measurements were judged against: case.yaml's own, or the thresholds written into the result file;
the CERT-05 and FR-T15-01 tolerances are PLAN 8.6 / the T15 prompt's (verify_T18 V1 checks they equal the verify scripts').
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from ..core.appinfo import _bundle
from .words import plain

RESULT_FILES = ("results/T5/logs/golden_verify.json", "results/T3/metrics.json", "results/T12/engine.json", "results/T14/engine.json",
                "results/T11/cert05.json", "results/T12/cert05.json", "results/T15/engine.json", "results/T22/engine.json",
                "results/T23/engine.json", "results/T19/engine.json", "results/T20/engine.json", "results/T21/engine.json", "results/T32a/engine.json")
CERT05_TOL = {"mass": 0.01, "cg": 0.005, "cp": 0.01, "margin": 0.1}     # PLAN 8.6 CERT-05 (mass 1 %, CG and CP of length, cal)
FIN_LIFT_REFERENCE = {"wind_tunnel": "NACA wind tunnel", "shock_expansion": "exact flat plate", "exact_linear": "linear theory, closed form",
                      "swept_linear": "linear theory, solved numerically"}
FR_T15_01_TOL = 0.05                                                     # T15 prompt: ballistic impact vs our 3-DOF <= 5 %
QUANTITY = {"apogee_agl_m": "apogee", "max_speed_m_s": "maximum speed", "apogee_time_s": "apogee time", "burnout_altitude_m": "burnout altitude",
            "burnout_speed_m_s": "burnout speed", "apogee_m": "apogee", "apogee_t_s": "apogee time", "diameter_m": "parachute diameter",
            "force_lb": "opening force", "mass_g": "charge mass", "max_vz_m_s": "highest vertical speed"}
BLOW_P_TOL, BLOW_TB_TOL, BLOW_P_FLOOR = 0.10, 0.10, 0.25                  # V-HYB-05 (verify_T19 B1)
# "8 values, worst mdot_fuel_kg_s 2.3299% of 3.000% allowed": what a check that stores no pair of values says of its worst one (T32)
SUMMARY = re.compile(r"^(\d+) (values|optima), worst (.+?)(?: (?:of )?([-\d.e+]+)\s?(%?) of ([-\d.e+]+)\s?%? allowed| at [\d.]+ of its tolerance)(?:;|$)")


def _root() -> Path:
    return _bundle()


def _load(rel: str) -> dict:
    p = _root() / rel
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _short(text: str, n: int) -> str:
    """At most n characters, ended after a whole word with "…"."""
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0].rstrip(" ,;:(") + "…"


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _g(x, n: int = 6) -> str:
    v = _num(x)
    return "—" if v is None else f"{v:.{n}g}"


def _abs(x) -> float | None:
    v = _num(x)
    return None if v is None else abs(v)


def pct(e: float | None) -> str:
    return "—" if e is None else f"{100.0 * e:.3g} %"


def _case_meta(cid: str) -> dict:
    d = _root() / "validation" / "cases" / cid
    meta: dict[str, Any] = {"id": cid}
    try:
        c = json.loads((d / "case.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    meta["title"] = c.get("name") or c.get("title") or cid
    meta["kind"] = c.get("kind") or ""
    meta["tolerance"] = c.get("tolerance")
    src = ""
    try:
        for ln in (d / "source.md").read_text(encoding="utf-8").splitlines():
            s = ln.strip().lstrip("-*# ").strip()
            if s and not s.lower().startswith(cid.lower()):
                src += " " + re.sub(r"\*\*|`|\*", "", s)
            elif src:                                                    # the whole first paragraph, not its first line
                break
    except OSError:
        pass
    src = re.sub(r"^(?:Citation|Source|Sources):\s*", "", " ".join((src or str(c.get("source") or "")).split()))
    meta["source"], meta["title"] = _short(plain(src), 420), plain(meta["title"])
    return meta


def case_ids() -> list[str]:
    base = _root() / "validation" / "cases"
    return sorted(p.name for p in base.iterdir() if (p / "case.yaml").is_file()) if base.is_dir() else []


def _row(key: str, case: str, meta: dict, quantity: str, reference: str, ours: str, error: float | None, tolerance: float | None,
         status: str | None = None, unit: str = "rel", **extra) -> dict:
    if status is None:
        status = "reported" if tolerance is None or error is None else ("pass" if error <= tolerance else "fail")
    et = (f"{error:.3g} cal" if unit == "cal" else pct(error)) if error is not None else "—"
    tt = (f"{tolerance:g} cal" if unit == "cal" else pct(tolerance)) if tolerance is not None else "reported only"
    if extra.get("note"):
        extra["note"] = plain(extra["note"])
    r = {"key": key, "case": case, "title": meta.get("title", case), "source": meta.get("source") or "", "quantity": plain(quantity),
         "reference": reference, "ours": ours, "error": error, "tolerance": tolerance, "status": status, "unit": unit,
         "error_text": et, "tolerance_text": tt, "label": meta.get("label") or case}
    r.update(extra)
    return r


def rows() -> list[dict]:
    out: list[dict] = []
    metas = {c: _case_meta(c) for c in case_ids()}
    covered: set[str] = set()

    # QA-01 golden run (verify_T5): thermochemistry, nozzle and solid cases
    gv = _load("results/T5/logs/golden_verify.json")
    for c in gv.get("cases") or []:
        if not c.get("ran"):
            continue
        ref = c.get("reference") or {}
        w = (ref.get("worst") or [{}])[0] if ref.get("worst") else {}
        ratio = _num(ref.get("worst_ratio"))
        m = metas.get(c["id"], {"title": c.get("title", c["id"])})
        r = _row(c["id"], c["id"], m, f"worst of {ref.get('compared', '?')} values" + (f": {w.get('where')}" if w.get("where") else ""),
                 f"{w['ref']:.6g}" if _num(w.get("ref")) is not None else _short(m.get("source") or "", 80),
                 f"{w['ours']:.6g}" if _num(w.get("ours")) is not None else str(ref.get("summary") or ""),
                 _num(w.get("rel")) if w else None, _num(w.get("tol")) if w else None,
                 status="pass" if ref.get("status") == "pass" else "fail", error_ratio=ratio, summary=ref.get("summary") or "")
        r["error_text"] = (r["error_text"] + " · " if w else "") + (f"{100 * ratio:.0f} % of tolerance" if ratio is not None else "")
        if not w:
            hit = SUMMARY.match(str(ref.get("summary") or ""))
            if hit:
                n, what, where, err, percent, allowed = hit.groups()
                sign = " %" if percent else ""
                r.update(quantity=f"worst of {n} {what}: {where.replace('_', ' ')}", reference="published or exact values of the source above",
                         ours="inside the tolerance" if r["status"] == "pass" else "outside the tolerance",
                         tolerance_text=f"{_g(allowed)}{sign}" if allowed else "set for each value in its case file")
                r["error_text"] = (f"{_g(err, 3)}{sign} · " if err else "") + r["error_text"]
            else:                                                        # V-SOL-12 gives its three numbers in a sentence
                r.update(quantity=f"{ref.get('compared', 3)} values", reference="closed form", tolerance_text="in brackets beside each value")
        out.append(r)
        covered.add(c["id"])

    # T3 flight baseline: analytic cases, wrapper fidelity vs RocketPy's published numbers, measured flights, the 10-rocket set
    t3 = _load("results/T3/metrics.json")
    th = t3.get("thresholds") or {}
    for r in t3.get("analytic") or []:
        m = metas.get(r["id"], {})
        out.append(_row(f"{r['id']}|{r.get('engine')}|{r['quantity']}", r["id"], m, f"{QUANTITY.get(r['quantity'], r['quantity'])} "
                        f"({'RocketPy 6-DOF' if r.get('engine') == 'rocketpy' else 'own 3-DOF'})", f"{_g(r.get('reference'), 6)} (closed form)",
                        f"{_g(r.get('value'), 6)}", _abs(r.get("rel_err")), _num(th.get("analytic_rel"))))
        covered.add(r["id"])
    for r in t3.get("wrapper") or []:
        m = metas.get(r["id"], {})
        out.append(_row(f"{r['id']}|published|{r['quantity']}", r["id"], m, f"{QUANTITY.get(r['quantity'], r['quantity'])} vs RocketPy's published",
                        f"{_g(r.get('published'), 6)}", f"{_g(r.get('ours'), 6)}", _abs(r.get("rel_vs_published")),
                        _num(th.get("wrapper_rel"))))
        covered.add(r["id"])
    path_speed = {r["id"]: _num(r.get("ours")) for r in t3.get("wrapper") or [] if r.get("quantity") == "max_speed_m_s"}
    for r in t3.get("measured") or []:
        m = metas.get(r["id"], {})
        tol = _num(th.get("bella_lui_measured_rel")) if r["id"] == "V-FLT-01" else None
        out.append(_row(f"{r['id']}|measured|{r['quantity']}", r["id"], m, f"{QUANTITY.get(r['quantity'], r['quantity'])} vs the measured flight",
                        f"{_g(r.get('measured'), 6)} (measured)", f"{_g(r.get('ours'), 6)}", _abs(r.get("rel_err")), tol))
        v, ref = path_speed.get(r["id"]), _num(r.get("measured"))
        if r["quantity"] == "max_vz_m_s" and r.get("ours") is None and v and ref:
            out[-1].update(ours=f"{_g(v, 6)} (along the path)", error_text=pct(abs(v / ref - 1.0)), tolerance_text="reported only",
                           note="the result keeps the highest speed along the path; at the end of the burn it is within a few percent of the vertical part")
        covered.add(r["id"])
    for r in t3.get("set") or []:
        m = metas.get(r["id"], {})
        out.append(_row(f"{r['id']}|3dof", r["id"], m, "apogee, own 3-DOF vs RocketPy 6-DOF", f"{_g(r.get('apogee_rocketpy_m'), 6)} m (RocketPy)",
                        f"{_g(r.get('apogee_3dof_m'), 6)} m", _abs(r.get("rel_err")), _num(th.get("set_rel"))))
        covered.add(r["id"])

    # T12: Barrowman's worked examples (Centuri TIR-33)
    t12 = _load("results/T12/engine.json")
    m = metas.get("V-AERO-01", {})
    tol = _num(((m.get("tolerance") or {}).get("cp_rel_length")))
    for r in ((t12.get("barrowman_example") or {}).get("rows") or []):
        out.append(_row(f"V-AERO-01|{r['example']}", "V-AERO-01", m, f"CP, {r['example']} ({r.get('page', '')})", f"{_g(r.get('printed_cp'), 4)} in (printed)",
                        f"{_g(r.get('ours_cp'), 4)} in", _abs(r.get("err_rel_length")), tol, note="error as a share of the body length"))
        covered.add("V-AERO-01")

    # T12: fin lift above Mach 1 against a wind-tunnel wing, the exact flat plate and linear theory (FR-T12-01)
    m = metas.get("V-AERO-05", {})
    for r in ((t12.get("fin_lift") or {}).get("rows") or []):
        tol = _num((m.get("tolerance") or {}).get(f"{r.get('kind')}_rel")) if r.get("judged") else None
        unit = r.get("unit") or ""
        out.append(_row(f"V-AERO-05|{r.get('kind')}|{r.get('name')}|{r.get('mach')}", "V-AERO-05", m, f"fin lift slope, {r.get('name')}, Mach {r.get('mach')}",
                        f"{_g(r.get('reference'), 4)} {unit} ({FIN_LIFT_REFERENCE.get(r.get('kind'), 'reference')})", f"{_g(r.get('ours'), 4)} {unit}",
                        _abs(r.get("rel")), tol, note="" if r.get("judged") else "reported: swept fins are judged from Mach 2"))
        covered.add("V-AERO-05")

    # T14: recovery worked examples
    t14 = _load("results/T14/engine.json")
    for r in ((t14.get("worked") or {}).get("rows") or []):
        m = metas.get(r["case"], {})
        tol = _num((m.get("tolerance") or {}).get("rel"))
        key = f"{r['case']}|{r['example']}|{r['quantity']}"
        q = f"{QUANTITY.get(r['quantity'], r['quantity'])}, {r['example']}"
        if r.get("check") == "bracket":
            lo, hi, ours = _num(r.get("lo")), _num(r.get("hi")), _num(r.get("ours"))
            ok = lo is not None and hi is not None and ours is not None and lo <= ours <= hi
            row = _row(key, r["case"], m, q, f"{_g(r.get('printed'), 4)} (printed, rounded)", ours, None, None,
                       status="pass" if ok else "fail", bracket=[lo, hi], note="the printed value is rounded: ours must lie in its bracket")
            row["error_text"] = f"inside {lo:.4g} to {hi:.4g}" if ok else f"outside {lo:.4g} to {hi:.4g}"
            out.append(row)
        else:
            out.append(_row(key, r["case"], m, q, f"{_g(r.get('printed'), 6)} (printed)", f"{_g(r.get('ours'), 6)}",
                            _abs(r.get("rel_err")), tol))
        covered.add(r["case"])

    # CERT-05: every OpenRocket 24.12 example .ork (T11 mass and CG; T12 CP and stability margin)
    expl = {(e.get("file"), e.get("quantity")): e for e in (_load("docs/cert05_explanations.json").get("entries") or [])}

    def explained(row: dict, file: str, qty: str) -> dict:
        e = expl.get((file, qty))
        if row["status"] == "fail" and e:
            row.update(status="explained", note=plain(f"{e.get('cause')}: {e.get('why')}"), explained_by=e.get("status"))
        return row

    c11 = _load("results/T11/cert05.json")
    cm = {"title": "OpenRocket 24.12 example .ork files", "label": "OpenRocket", "source": "OpenRocket 24.12 (installed on the laptop), its own computed values"}
    for r in c11.get("rows") or []:
        for part in ("structure", "launch"):
            d = r.get(part) or {}
            base = f"CERT-05|{r.get('file')}|{part}"
            out.append(explained(_row(f"{base}|mass", "CERT-05", cm, f"{part} mass, {r.get('file')}", f"{_g(d.get('or_mass_kg'), 6)} kg (OpenRocket)",
                                      f"{_g(d.get('ours_mass_kg'), 6)} kg", _abs(d.get("mass_rel")), CERT05_TOL["mass"]), r.get("file"), f"{part}_mass"))
            out.append(explained(_row(f"{base}|cg", "CERT-05", cm, f"{part} CG, {r.get('file')}", f"{_g(d.get('or_cg_m'), 6)} m (OpenRocket)",
                                      f"{_g(d.get('ours_cg_m'), 6)} m", _abs(d.get("cg_rel_length")), CERT05_TOL["cg"],
                                      note="error as a share of the rocket length"), r.get("file"), f"{part}_cg"))
    c12 = _load("results/T12/cert05.json")
    for r in c12.get("rows") or []:
        base = f"CERT-05|{r.get('file')}|{r.get('config_name') or r.get('config')}"
        out.append(explained(_row(f"{base}|cp", "CERT-05", cm, f"CP, {r.get('file')} {r.get('config_name') or ''}".strip(), f"{_g(r.get('or_cp_m'), 6)} m (OpenRocket)",
                        f"{_g(r.get('ours_cp_m'), 6)} m", _abs(r.get("cp_rel_length")), CERT05_TOL["cp"], note="error as a share of the rocket length"), r.get("file"), "cp"))
        out.append(explained(_row(f"{base}|margin", "CERT-05", cm, f"stability margin, {r.get('file')} {r.get('config_name') or ''}".strip(),
                        f"{_g(r.get('or_margin_cal'), 4)} cal (OpenRocket)", f"{_g(r.get('ours_margin_cal'), 4)} cal",
                        _abs(r.get("margin_diff_cal")), CERT05_TOL["margin"], unit="cal"), r.get("file"), "margin"))

    # FR-T15-01 (owner's decision 2026-11-18): a known failure until RocketPy 1.14.0 and the quick model's own corrections closed it (T32a, ADR-037)
    fm = {"title": "Ballistic impact point, RocketPy 6-DOF vs our 3-DOF", "source": "The app's two flight models on the same rocket without a parachute"}
    for r in ((_load("results/T32a/engine.json").get("rocketpy") or {}).get("ballistic") or []):
        rel = _abs(r.get("rel"))
        out.append(_row(f"FR-T15-01|{r.get('case')}", "FR-T15-01", fm, f"impact point distance, {r.get('case')} (no parachute)", f"{_g(r.get('distance_6dof_m'), 4)} m from the pad (6-DOF)",
                        f"{_g(rel * r['distance_6dof_m'] if rel is not None else None, 4)} m apart", rel, FR_T15_01_TOL, note="with RocketPy 1.14.0; 5 to 11 % with the version before"))

    # T22: the published RASAero II case and its wind-tunnel drag beside ours; reported, no threshold is set
    t22 = _load("results/T22/engine.json")
    ra = t22.get("rasaero") or {}
    m = metas.get("V-AERO-02", {})
    for key, col, what, who, unit in (("cd", "rasaero", "CD, power off", "RASAero II", ""), ("cp", "rasaero", "CP from the nose tip", "RASAero II", " %"),
                                      ("tunnel", "tunnel", "CD, power off", "NASA wind tunnel", "")):
        for r in ra.get(key) or []:
            ref, ours = _num(r.get(col)), _num(r.get("ours"))
            d = None if ref is None or ours is None else abs(ours - ref) / (100.0 if key == "cp" else abs(ref) or 1.0)
            out.append(_row(f"V-AERO-02|{key}|{r.get('mach')}", "V-AERO-02", m, f"{what} at Mach {r.get('mach')}", f"{_g(ref, 4)}{unit} ({who})",
                            f"{_g(ours, 4)}{unit}", d, None, note="error as a share of the rocket length" if key == "cp" else
                            "reported beside the published value; no threshold is set"))
            covered.add("V-AERO-02")

    # T22: add-on drag (AER-13), the recovery factor (AER-12) and fin flutter (STR-02) against their published numbers
    def rel(ours: float | None, ref: float | None) -> float | None:
        return None if ours is None or not ref else abs(ours / ref - 1.0)

    ad, m = t22.get("addons") or {}, metas.get("V-AERO-03", {})
    tol = m.get("tolerance") or {}
    for r in ad.get("rows") or []:
        ours, ref = _num(r.get("c_w")), _num(r.get("reference"))
        out.append(_row(f"V-AERO-03|{r.get('kind')}|{r.get('item')}", "V-AERO-03", m, f"drag coefficient, {r.get('item')} ({str(r.get('kind')).replace('_', ' ')})",
                        f"{_g(ref, 3)} (NACA TM 1299)", f"{_g(ours, 3)}", rel(ours, ref), _num(tol.get("cw_free_rel")), note="on the item's own frontal area"))
        covered.add("V-AERO-03")
    for r in ad.get("q_rows") or []:
        ours, ref = _num(r.get("q_ratio")), _num(r.get("reference"))
        out.append(_row(f"V-AERO-03|q|{r.get('item')}|{r.get('delta_mm')}", "V-AERO-03", m,
                        f"mean dynamic pressure over the item, {r.get('item')}, boundary layer {_g(_num(r.get('delta_mm')), 3)} mm", f"{_g(ref, 3)} (printed)",
                        f"{_g(ours, 3)}", rel(ours, ref), _num(tol.get("q_ratio_rel"))))
        covered.add("V-AERO-03")

    m = metas.get("V-AERO-04", {})
    groups: dict[tuple, list] = {}
    for r in (t22.get("heating") or {}).get("table") or []:
        groups.setdefault((r.get("prandtl"), r.get("N")), []).append(r)
    for (pr, n), rr in groups.items():
        errs = [rel(_num(r.get("r")), _num(r.get("reference"))) for r in rr]
        machs = ", ".join(str(r.get("mach")) for r in rr)
        out.append(_row(f"V-AERO-04|{pr}|{n}", "V-AERO-04", m, f"turbulent recovery factor, Pr {pr}, N {n}, at Mach {machs}",
                        ", ".join(f"{_num(r.get('reference')) or 0:.3f}" for r in rr) + " (NACA TN 2296)", ", ".join(f"{_num(r.get('r')) or 0:.3f}" for r in rr),
                        None if None in errs else max(errs), _num((m.get("tolerance") or {}).get("recovery_factor_rel")), note="the largest error of the row"))
        covered.add("V-AERO-04")

    m = metas.get("V-STR-01", {})
    for r in (t22.get("flutter_example") or {}).get("rows") or []:
        ours, ref = _num(r.get("flutter_ft_s")), _num(r.get("reference"))
        out.append(_row(f"V-STR-01|{r.get('thickness_in')}", "V-STR-01", m, f"fin flutter speed, thickness {r.get('thickness_in')} in", f"{_g(ref, 5)} ft/s (printed)",
                        f"{_g(ours, 5)} ft/s", rel(ours, ref), _num((m.get("tolerance") or {}).get("flutter_speed_rel"))))
        covered.add("V-STR-01")

    # T23: RocketPy's published air-brake flight (FLT-07), flown through our wrapper
    ab = _load("results/T23/engine.json").get("airbrakes") or {}
    ours, ref = _num(ab.get("apogee_agl_m")), _num(ab.get("published_m"))
    if ours is not None and ref:
        out.append(_row("V-FLT-30|published|apogee_agl_m", "V-FLT-30", metas.get("V-FLT-30", {}), "apogee with air brakes vs RocketPy's published",
                        _g(ref, 7), _g(ours, 7), abs(ours / ref - 1.0), _num(ab.get("tolerance_rel"))))
        covered.add("V-FLT-30")

    out += _hybrid_blowdown(metas, covered) + _sobol(metas, covered) + _static_fire(metas, covered)
    for cid in case_ids():
        if cid not in covered:
            m = metas[cid]
            out.append(_row(cid, cid, m, "—", m.get("source") or "—", "—", None, None, status="not measured",
                            note="no result file holds this case yet"))
    return out


def _hybrid_blowdown(metas: dict, covered: set) -> list[dict]:
    """V-HYB-05: the tank pressure of a measured nitrous oxide blowdown and its burn time. T32a measured the tank with liquid and vapour apart, which closed FR-T19-02; the older tank stands below it."""
    t32, m = _load("results/T32a/engine.json").get("tank") or {}, metas.get("V-HYB-05", {})
    p = t32 or _load("results/T19/engine.json").get("blowdown") or {}
    p0, tb = _num(p.get("p0_measured_Pa")), p.get("burn_time") or {}
    pts = [q for q in p.get("points") or [] if p0 and (_num(q.get("p_meas_Pa")) or 0.0) >= BLOW_P_FLOOR * p0 and _num(q.get("p_model_Pa")) is not None]
    out = []
    if pts:
        worst = max(pts, key=lambda q: abs(q["p_model_Pa"] / q["p_meas_Pa"] - 1.0))
        err = abs(worst["p_model_Pa"] / worst["p_meas_Pa"] - 1.0)
        out.append(_row("V-HYB-05|tank_pressure", "V-HYB-05", m, f"tank pressure, worst of {len(pts)} points (at {worst['t_s']:g} s)", f"{worst['p_meas_Pa'] / 1e6:.3f} MPa (measured)",
                        f"{worst['p_model_Pa'] / 1e6:.3f} MPa", err, BLOW_P_TOL, status=None if err <= BLOW_P_TOL else "known failure",
                        note="tank model with liquid and vapour apart; the model with both in balance is up to 35 % high in the same test, most of it once the liquid has run out"))
        covered.add("V-HYB-05")
    a, b = _num(tb.get("model_s")), _num(tb.get("measured_s"))
    if a is not None and b:
        out.append(_row("V-HYB-05|burn_time", "V-HYB-05", m, "time until the liquid runs out", f"{b:.3f} s (measured)", f"{a:.3f} s", abs(a / b - 1.0), BLOW_TB_TOL))
        covered.add("V-HYB-05")
    return out


def _sobol(metas: dict, covered: set) -> list[dict]:
    """V-MC-01: the six sensitivity indices of the Ishigami function; ours is the seed that is furthest off."""
    p, m, out = _load("results/T21/engine.json").get("sobol_ishigami") or {}, metas.get("V-MC-01", {}), []
    tol = _num((m.get("tolerance") or {}).get("index_abs"))
    for kind, name in (("S", "first-order"), ("ST", "total")):
        for i, ref in enumerate((p.get("analytic") or {}).get(kind) or []):
            got = [_num(r[kind][i]) for r in p.get("rows") or [] if len(r.get(kind) or []) > i]
            if not got:
                continue
            ours = max(got, key=lambda v: abs(v - ref))
            row = _row(f"V-MC-01|{kind}{i + 1}", "V-MC-01", m, f"{name} index of x{i + 1}, worst of {len(got)} seeds", f"{ref:.4f} (exact)", f"{ours:.4f}", abs(ours - ref), tol,
                       unit="abs", note="the difference itself, because an index can be 0")
            row.update(error_text=f"{abs(ours - ref):.4f}", tolerance_text=f"{tol:g}" if tol is not None else "reported only")
            out.append(row)
            covered.add("V-MC-01")
    return out


def _static_fire(metas: dict, covered: set) -> list[dict]:
    """V-TST-01 (FR-T20-01): a published test-stand trace reduced by the app, beside totals that belong to another record of the motor."""
    p, m, out = _load("results/T20/engine.json").get("reduction_published") or {}, metas.get("V-TST-01", {}), []
    try:
        pub = json.loads((_root() / "validation" / "cases" / "V-TST-01" / "case.yaml").read_text(encoding="utf-8")).get("published_totals") or {}
    except (OSError, ValueError):
        pub = {}
    tol = m.get("tolerance") or {}
    for key, what, unit, tk in (("total_impulse_Ns", "total impulse", "N s", "total_impulse_rel"), ("average_thrust_N", "average thrust", "N", "average_thrust_rel"),
                                ("burn_time_s", "burn time", "s", "burn_time_rel"), ("isp_s", "specific impulse", "s", "isp_rel")):
        a, b = _num(p.get(key)), _num(pub.get(key))
        if a is None or not b:
            continue
        err, t = abs(a / b - 1.0), _num(tol.get(tk))
        out.append(_row(f"V-TST-01|{key}", "V-TST-01", m, f"{what} of a measured hybrid firing", f"{_g(b, 5)} {unit} (certified)", f"{_g(a, 5)} {unit}", err, t,
                        status=None if t is not None and err <= t else "known failure",
                        note="FR-T20-01: the certified totals are not those of this very recording, so the pair cannot judge the reduction; made-up recordings with known totals do"))
        covered.add("V-TST-01")
    return out


def page() -> dict:
    rs = rows()
    files = []
    for rel in RESULT_FILES:
        p = _root() / rel
        files.append({"file": rel, "present": p.is_file(), "bytes": p.stat().st_size if p.is_file() else 0})
    counts: dict[str, int] = {}
    for r in rs:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    known = sorted({k for r in rs if r["status"] == "known failure" for k in re.findall(r"FR-T\d+-\d+", f"{r['case']} {r.get('note') or ''}")})
    return {"rows": rs, "cases": case_ids(), "counts": counts, "result_files": files, "known_failures": known,
            "note": "Every number is read from the results of the app's own checks."
                    + (f" Known failures, still open: {', '.join(known)}. They are listed in the release notes." if known else "")}
