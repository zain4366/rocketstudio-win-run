"""Sidecar routes of T21: Monte Carlo advanced (MC-04, MC-06, MC-07, MC-09, UX-MC4) and the throat erosion fit (TST-08, SOL-12).
The Monte Carlo itself still runs through T16's routes and job (POST /v1/mc/inputs, /v1/mc/run; the sensitivity, the auto-stop,
the sampling and the motor rows are Monte Carlo inputs, so they stale and resume like the rest). All SI; errors
{code, message, why, fix, field}.

  GET  /v1/mc/advanced            what the T21 controls need: the motor rows the project offers (TST-07, TST-08, SOL-11) and why one
                                  is off, the inputs that can be correlated, the sensitivity's groups and run count, the defaults
                                  (band 0.5 %, window 100, at least 200 runs, base 128)
  POST /v1/mc/correlation/check   {ids, matrix}: refused with MC_CORRELATION_INVALID or MC_CORRELATION_NOT_PSD (the smallest
                                  eigenvalue named), else {ok: true}
  POST /v1/testdata/erosion       {erosion | null}: the TST-08 set-up (record, throat before and after, uncertainty), one undo step
  POST /v1/testdata/apply-erosion {material?}: the fitted coefficient into the solid motor's nozzle (SOL-12 pressure model), ONE undo
                                  step (the "apply" flow of T20)
"""

from __future__ import annotations

import copy
from typing import Any

from .ui_routes import RouteError

ROUTES = ("/v1/mc/advanced", "/v1/mc/correlation/check", "/v1/testdata/erosion", "/v1/testdata/apply-erosion")


def _peek(sc: Any, mid: str):
    return sc.session.peek(mid, lambda v, rs, st, why, err: v if rs == "solved" else None)


def _block_ids(inp: Any, motor_corr: dict | None) -> list[str]:
    return list(motor_corr["ids"]) if motor_corr and inp.propulsion is not None and inp.propulsion.on else []


def advanced(sc: Any) -> dict:
    """GET /v1/mc/advanced."""
    from ..mc import autostop, design as D, module as M, params as P, propulsion as PR
    from pydantic import ValidationError
    raw = sc.session.inputs_of("mc") or {}
    try:
        inp = M.McInputs.model_validate(raw)
    except ValidationError:
        inp = M.McInputs()
    solid_in = sc.session.inputs_of("solid")
    norm = None
    if isinstance(solid_in, dict):
        try:
            from ..solid.module import SolidInputs
            norm = SolidInputs.model_validate(solid_in).model_dump(mode="python")
        except ValidationError:
            norm = None
    td, sv = _peek(sc, "test_data"), _peek(sc, "solid")
    given = inp.propulsion.model_dump(mode="python") if inp.propulsion is not None else None
    rows, corr, notes = PR.rows(td, norm, sv, given)
    base = P.resolve({k: v.model_dump(mode="python") for k, v in (inp.parameters or {}).items()}, {})
    on_rows = [r for r in base if r.get("on")]
    if inp.propulsion is not None and inp.propulsion.on:
        on_rows += [r for r in rows if r["on"]]
    taken = _block_ids(inp, corr)                                # correlated by their calibration already
    scalar = [r["id"] for r in on_rows if r["id"] not in taken and not (r.get("items") == "devices" or (r.get("items") == "layers" and r.get("mode") == "per_layer"))]
    user_corr = inp.correlation.model_dump(mode="python") if inp.correlation is not None and inp.correlation.ids else None
    merged = PR.merge_corr(user_corr, corr if inp.propulsion is not None and inp.propulsion.on else None)
    groups = D.groups([(r["id"], None, r) for r in on_rows], merged)
    nb = inp.sensitivity.base_runs if inp.sensitivity is not None else 128
    return {"motor_rows": rows, "motor_correlation": corr, "motor_notes": notes, "propulsion_on": bool(inp.propulsion and inp.propulsion.on),
            "correlatable": scalar, "labels": {r["id"]: r.get("label") or r["id"] for r in base + rows},
            "sensitivity": {"groups": ["+".join(g) for g in groups], "base_runs": nb, "runs": nb * (len(groups) + 2),
                            "base_min": 16, "base_max": 4096, "bootstrap": inp.sensitivity.bootstrap if inp.sensitivity else 1000},
            "auto_stop": {"band": autostop.BAND, "window": autostop.WINDOW, "min_runs": autostop.MIN_RUNS,
                          "band_min": autostop.BAND_MIN, "band_max": autostop.BAND_MAX,
                          "rule": "the mean and sd of apogee and landing distance within the band over the last 100 runs (PLAN 8.9)"},
            "sampling": inp.sampling or "random", "correlation": user_corr}


def correlation_check(sc: Any, body: dict) -> dict:
    """POST /v1/mc/correlation/check."""
    from ..mc import design as D, module as M, params as P
    from pydantic import ValidationError
    raw = sc.session.inputs_of("mc") or {}
    try:
        inp = M.McInputs.model_validate(raw)
    except ValidationError:
        inp = M.McInputs()
    rows = P.resolve({k: v.model_dump(mode="python") for k, v in (inp.parameters or {}).items()}, {})
    adv = advanced(sc) if inp.propulsion is not None and inp.propulsion.on else {}
    extra = [r for r in adv.get("motor_rows") or [] if r["on"]]
    cols = D.columns(rows + extra, 1, ["device"])
    corr = {"ids": body.get("ids") or [], "matrix": body.get("matrix") or []}
    try:
        D.check_block(corr, _block_ids(inp, adv.get("motor_correlation")))
        D.validate(corr, cols)
    except D.DesignError as exc:
        d = exc.as_dict()
        raise RouteError(d["code"], d["message"], d["why"], d["fix"], "correlation", status=422) from None
    return {"ok": True}


def set_erosion(sc: Any, body: dict) -> dict:
    """POST /v1/testdata/erosion: the TST-08 set-up, one undo step (validated by TestDataInputs)."""
    from .t20 import set_block
    return set_block("erosion")(sc, body)


def apply_erosion(sc: Any, body: dict) -> dict:
    """POST /v1/testdata/apply-erosion: the fitted coefficient into the solid motor (SOL-12 pressure model), one undo step."""
    from .t20 import _module, _values
    m = _module(sc, "test_data")
    v = _values(m)
    er = (v or {}).get("erosion")
    if not er or m["status"] != "solved":
        raise RouteError("NO_EROSION_FIT", "there is no current erosion fit to apply", fix="fit the erosion on the Erosion tab first",
                         why="the test result is stale" if m["status"] == "stale" else "not fitted", field="erosion", status=409)
    if not er["value"] > 0:
        raise RouteError("NO_EROSION", "the fitted coefficient is not above zero: nothing to apply",
                         why="the throat did not grow (or shrank: slag, which SOL-12 does not model)", field="erosion", status=409)
    s = _module(sc, "solid")
    if not isinstance(s["inputs"], dict) or not (s["inputs"].get("nozzle")):
        raise RouteError("NO_DESIGN", "the project has no solid motor with a nozzle to apply the erosion to", field="solid", status=409)
    new = copy.deepcopy(s["inputs"])
    old = new["nozzle"].get("throat_erosion") or {}
    mat = body.get("material") or old.get("material") or "graphite"
    rec = er["parameters"][0]
    src = (f"TST-08 fit to test record {er.get('record_id')}: {rec['value']:.4g} m/(s Pa), {rec['level']:.0%} interval "
           f"[{rec['ci_low']:.4g}, {rec['ci_high']:.4g}] (throat {er['throat_pre_m'] * 1e3:.3f} -> {er['throat_post_m'] * 1e3:.3f} mm)")
    new["nozzle"]["throat_erosion"] = {"material": mat, "model": "pressure", "rate": float(rec["value"]), "source": src[:600]}
    from ..solid.module import SolidInputs
    try:
        SolidInputs.model_validate(new)
    except Exception as exc:  # noqa: BLE001
        raise RouteError("BAD_INPUTS", str(exc).splitlines()[0][:300], field="solid", status=422) from None
    st = sc.session.set_inputs("solid", inputs=new)
    return {"target": "solid", "changed": ["throat erosion (pressure model)"], "rate": float(rec["value"]), "material": mat, "status": st}


GET = {"/v1/mc/advanced": advanced}
POST = {"/v1/mc/correlation/check": correlation_check, "/v1/testdata/erosion": set_erosion, "/v1/testdata/apply-erosion": apply_erosion}


def handle(handler: Any, method: str, path: str) -> bool:
    if path not in ROUTES:
        return False
    sc = handler.sc
    if path in GET:
        if method != "GET":
            handler._err(405, "METHOD", f"use GET on {path}")
            return True
        handler._json(200, GET[path](sc))
        return True
    if method != "POST":
        handler._err(405, "METHOD", f"use POST on {path}")
        return True
    handler._json(200, POST[path](sc, handler._body()))
    return True
