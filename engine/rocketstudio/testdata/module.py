"""The Test Data module of the project pipeline (TST-01..07; SH-06; ADR-020).

Project inputs (modules.test_data.inputs)
  records       [{id, name, kind "hot_fire" | "cold_flow", file, imported, mapping (as imported: provenance and the stale hash),
                  channels {quantity: [SI values]}, settings {tare, despike, filter, burn, time_zero_s} (process.py),
                  motor {throat_diameter_m, propellant_mass_kg, oxidizer_mass_kg, fuel_mass_kg, injector {...}} (reduce.py),
                  export {outer_diameter_m, length_m, propellant_mass_kg, dry_mass_kg, designation, manufacturer} (TST-05)}]
  active        id of the record the pages show
  calibration   {record_id, model "solid_bates" | "hybrid_single_port", fixed {...}, init {...}, free [...], level,
                 fuel_mass {kg, sigma_kg}, target "solid" | "hybrid" (the design module "Apply to design" writes)}
  coldflow      {record_id | points [{dp_Pa, mdot_kg_s}], area_m2 | holes + hole_diameter_m, density_kg_m3, level}
  erosion       {record_id, throat_pre_m, throat_post_m, diameter_sd_m, pressure_cal_rel, level} (TST-08, T21)
Result values
  records {id: {burn, kpis, residuals, missing, series (decimated raw and processed channels), notes, tare, filter}}
  calibration {parameters [value, std_error, ci, level, ...], correlation, overlay, ...}; coldflow {parameters, residuals}
  uncertainty  the calibrated parameters with their uncertainties, the form Monte Carlo reads (MC-06); TST-08's
               erosion coefficient among them (T21)
  erosion      the TST-08 fit: coefficient, uncertainty, window, integral, calculation (T21)
"""

from __future__ import annotations

import math
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from ..core import credibility as cr
from ..core.modules import SolverOutput

MODULE_ID = "test_data"
MAX_STORED_ROWS = 400_000
SERIES_POINTS = 4000


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RecordIn(_M):
    id: str = Field(min_length=1, max_length=64)
    name: str = ""
    kind: Literal["hot_fire", "cold_flow"] = "hot_fire"
    file: str = ""
    imported: str = ""
    mapping: dict[str, Any] = Field(default_factory=dict)
    channels: dict[str, list[float]]
    settings: dict[str, Any] = Field(default_factory=dict)
    motor: dict[str, Any] = Field(default_factory=dict)
    export: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _rows(self):
        n = len(self.channels.get("time") or [])
        if n > MAX_STORED_ROWS:
            raise ValueError(f"a record holds at most {MAX_STORED_ROWS} rows ({n} given): decimate it before import")
        return self


class Calibration(_M):
    record_id: str
    model: Literal["solid_bates", "hybrid_single_port"]
    fixed: dict[str, float]
    init: dict[str, float] = Field(default_factory=dict)
    free: list[Literal["a", "n", "eta_cstar", "eta_cf"]] = Field(default_factory=lambda: ["a", "n", "eta_cstar", "eta_cf"])
    level: float = Field(0.95, gt=0.5, lt=1.0)
    fuel_mass: dict[str, float] = Field(default_factory=dict)
    target: Literal["solid", "hybrid"] | None = None


class ColdFlow(_M):
    record_id: str | None = None
    points: list[dict[str, float]] | None = None
    area_m2: float | None = Field(None, gt=0)
    holes: int | None = Field(None, ge=1)
    hole_diameter_m: float | None = Field(None, gt=0)
    density_kg_m3: float = Field(gt=0)
    level: float = Field(0.95, gt=0.5, lt=1.0)

    @model_validator(mode="after")
    def _src(self):
        if (self.record_id is None) == (self.points is None):
            raise ValueError("give exactly one of record_id or points")
        if self.area_m2 is None and (self.holes is None or self.hole_diameter_m is None):
            raise ValueError("give area_m2 or holes and hole_diameter_m")
        return self


class ErosionFit(_M):
    """TST-08 (T21; rocketstudio.testdata.erosion): the throat erosion coefficient from a hot fire's pressure trace and the throat
    measured before and after it."""
    record_id: str
    throat_pre_m: float = Field(gt=0, le=1.0)
    throat_post_m: float = Field(gt=0, le=1.0)
    diameter_sd_m: float = Field(gt=0, le=0.01)
    pressure_cal_rel: float = Field(0.0, ge=0, le=0.5)
    level: float = Field(0.95, gt=0.5, lt=1.0)


class TestDataInputs(_M):
    __test__ = False
    records: list[RecordIn] = Field(default_factory=list)
    active: str | None = None
    calibration: Calibration | None = None
    coldflow: ColdFlow | None = None
    erosion: ErosionFit | None = None          # TST-08 (T21); left out of the dump when absent (T20 projects unchanged)

    @model_serializer(mode="wrap")
    def _drop_absent(self, handler):
        d = handler(self)
        if isinstance(d, dict) and d.get("erosion") is None:
            d.pop("erosion", None)
        return d

    @model_validator(mode="after")
    def _ids(self):
        ids = [r.id for r in self.records]
        if len(set(ids)) != len(ids):
            raise ValueError("record ids must be unique")
        for what, rid in (("active", self.active), ("calibration", self.calibration and self.calibration.record_id),
                          ("coldflow", self.coldflow and self.coldflow.record_id), ("erosion", self.erosion and self.erosion.record_id)):
            if rid and rid not in ids:
                raise ValueError(f"{what} names record {rid!r}, which is not in the project")
        return self


def decimate(t: np.ndarray, ys: dict[str, np.ndarray], n: int = SERIES_POINTS, keep: tuple[int, ...] = ()) -> dict[str, list[float]]:
    """At most about n points per channel, keeping each block's min and max of the first channel (spikes stay visible)."""
    m = len(t)
    if m <= n:
        idx = np.arange(m)
    else:
        block = int(math.ceil(2 * m / n))
        first = next(iter(ys.values()))
        sel = {0, m - 1, *[k for k in keep if 0 <= k < m]}
        for s in range(0, m, block):
            seg = first[s:s + block]
            sel.add(s + int(np.argmin(seg)))
            sel.add(s + int(np.argmax(seg)))
        idx = np.array(sorted(sel))
    out = {"t_s": t[idx].tolist()}
    for q, y in ys.items():
        out[q] = y[idx].tolist()
    return out


def run_record(r: RecordIn | dict) -> tuple[Any, dict[str, Any]]:
    from . import importer, process, reduce
    d = r if isinstance(r, dict) else r.model_dump(mode="python")
    rec = importer.from_channels(d["channels"])
    p = process.prepare(rec, d.get("settings") or {})
    red = reduce.reduce(p, d.get("motor") or {})
    red["motor"] = d.get("motor") or {}
    def burn_first(ch: dict[str, np.ndarray]) -> dict[str, np.ndarray]:          # the plotted channel keeps its peaks
        return {p.burn_channel: ch[p.burn_channel], **ch}

    # each has its own t_s: the kept rows differ between the raw and the processed channel
    series = {"raw": decimate(p.t, burn_first(p.raw), keep=(p.start_index, p.end_index)),
              "processed": decimate(p.t, burn_first(p.processed), keep=(p.start_index, p.end_index))}
    out = dict(red, series=series, tare=p.tare, filter=p.filter, despiked=p.despiked, noise_sigma=p.noise_sigma, notes=p.notes,
               rows=rec.rows, kind=d.get("kind", "hot_fire"), name=d.get("name") or d["id"],
               time_range_s=[float(p.t[0]), float(p.t[-1])])
    return p, out


def solve(inputs: TestDataInputs, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    from . import calibrate, coldflow
    from .errors import TestDataError
    if not inputs.records:
        raise TestDataError("NO_RECORD", "no test record in the project", fix="import a CSV on the Import tab", field="records")
    warnings: list[str] = []
    vals: dict[str, Any] = {"records": {}, "calibration": None, "coldflow": None, "uncertainty": [], "errors": {}}
    prepared = {}
    for r in inputs.records:
        try:
            p, out = run_record(r)
        except TestDataError as exc:
            vals["errors"][r.id] = exc.as_dict()
            warnings.append(f"record {r.name or r.id}: {exc.message}")
            continue
        prepared[r.id] = p
        vals["records"][r.id] = out
        warnings += [f"record {r.name or r.id}: {n}" for n in p.notes]
    c = inputs.calibration
    if c is not None:
        if c.record_id not in prepared:
            warnings.append(f"calibration: record {c.record_id} could not be reduced")
        else:
            p = prepared[c.record_id]
            cal = calibrate.calibrate(p, c.model, c.fixed, c.init, tuple(c.free), vals["records"][c.record_id], c.level, c.fuel_mass)
            cal["overlay"] = calibrate.overlay(p, cal)
            cal["record_id"] = c.record_id
            cal["target"] = c.target or ("solid" if c.model == "solid_bates" else "hybrid")
            vals["calibration"] = cal
            if not cal["converged"]:
                warnings.append(f"calibration did not converge: {cal['message']}")
            for rec in cal["parameters"]:
                vals["uncertainty"].append(dict(rec, source=f"test_data:{c.record_id}", target=cal["target"]))
    cf = inputs.coldflow
    if cf is not None:
        area = cf.area_m2 or (cf.holes * math.pi * cf.hole_diameter_m ** 2 / 4.0)
        try:
            pts = cf.points if cf.points is not None else coldflow.points_from_record(prepared[cf.record_id])
            res = coldflow.fit_cd(pts, area, cf.density_kg_m3, cf.level)
            res["record_id"] = cf.record_id
            vals["coldflow"] = res
            for rec in res["parameters"]:
                vals["uncertainty"].append(dict(rec, source=f"test_data:coldflow:{cf.record_id or 'points'}", target="injector"))
        except (TestDataError, KeyError) as exc:
            msg = exc.message if isinstance(exc, TestDataError) else f"record {cf.record_id} could not be reduced"
            warnings.append(f"cold flow: {msg}")
            vals["errors"]["coldflow"] = exc.as_dict() if isinstance(exc, TestDataError) else {"code": "NO_RECORD", "message": msg}
    er = inputs.erosion
    if er is not None:                                                  # TST-08 (T21)
        from . import erosion as erosion_fit
        if er.record_id not in prepared:
            warnings.append(f"erosion fit: record {er.record_id} could not be reduced")
        else:
            try:
                res = erosion_fit.fit(prepared[er.record_id], er.throat_pre_m, er.throat_post_m, er.diameter_sd_m, er.pressure_cal_rel,
                                      er.level)
                res["record_id"] = er.record_id
                vals["erosion"] = res
                warnings += [f"erosion fit: {n}" for n in res["notes"]]
                for rec in res["parameters"]:
                    vals["uncertainty"].append(dict(rec, source=f"test_data:erosion:{er.record_id}", target="solid"))
            except TestDataError as exc:
                warnings.append(f"erosion fit: {exc.message}")
                vals["errors"]["erosion"] = exc.as_dict()
    vals["active"] = inputs.active or inputs.records[0].id
    creds = [cr.CredibilityRecord(method_id="testdata.reduction", badge=cr.ESTIMATE, validation_case="V-TST-01",
                                  reference="V-TST-01 (doubtful: FR-T20-01) and planted records (verify_T20 R2)",
                                  verification=["V-TST-01"], input_sources={"record": "imported test data"})]
    if vals["calibration"]:
        creds.append(cr.CredibilityRecord(method_id=f"testdata.calibration.{vals['calibration']['model']}", badge=cr.ESTIMATE,
                                          reference="synthetic recovery (verify_T20 C1)", verification=["verify_T20 C1"],
                                          input_sources={"record": vals["calibration"]["record_id"]}))
    if vals.get("erosion"):
        creds.append(cr.CredibilityRecord(method_id="testdata.erosion.pressure", badge=cr.ESTIMATE, validation_case="V-SOL-12",
                                          reference="openMotor's erosion model inverted (V-SOL-12); synthetic recovery (verify_T21 F1)",
                                          verification=["verify_T21 F1"], input_sources={"record": vals["erosion"]["record_id"],
                                                                                         "throat diameters": "user input"}))
    return SolverOutput(values=vals, warnings=warnings, credibility=creds)


def engines() -> dict[str, str]:
    out = {}
    for name in ("numpy", "scipy"):
        try:
            from importlib.metadata import version
            out[name] = str(version(name))
        except Exception:  # noqa: BLE001
            out[name] = "?"
    return out


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, TestDataInputs, engines, task="T20")
