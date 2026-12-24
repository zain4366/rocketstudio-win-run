"""MOT-05 (T23a; ADR-027 decisions 2 and 3): the motor finder. Every motor of the library that fits a mount of the rocket, flown and ranked.

Each candidate is put into the mount (one per mount instance and cluster tube, as the motor configurations do; every other mount keeps its motor)
and flown by the project's own 3-DOF (flight.module.run_3dof) with the project's aerodynamics, site, rail and wind. There is no second flight model.

  mounts(design, ml)       the rocket's motor mounts: bore, length, motors in them. A mount that already holds a wider or longer motor counts with
                           that motor's size (a tube drawn a little too narrow is common, and the motor in it plainly fits)
  fits(record, mount)      "" when the motor fits, else "diameter", "length" or "mass" (a motor file without masses cannot be flown)
  facts(library)           certification, availability and adjustable delay of the ThrustCurve.org files (they stand in its catalogue, not in the file)
  card(record, ...)        what the list shows of a motor before it is flown
  fly(case, mount, card)   its numbers
  row(card, numbers, ...)  a row of the list, with the recommended delay and the safety checks
  matches / order          the filters and the orders of the list

A smaller motor needs an adapter; the list says so. ThrustCurve.org often has several files of one motor: the one from the certification test is
flown first, then the maker's, then a user's; `one_file` picks it.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from . import curve
from .. import units

SLACK_M = 1e-4                                   # a "38 mm" motor in a tube entered as 38.0 mm fits
ADAPTER_M = 3e-3                                 # this much smaller than the bore: it needs an adapter
ORDERS = {"apogee_agl_m": True, "rail_exit_speed_m_s": True, "thrust_weight": True, "max_mach": True, "max_speed_m_s": True, "delay_s": True,
          "total_impulse_Ns": False, "launch_mass_kg": False, "distance_m": False, "name": False}      # key -> greatest first unless asked
CHECKS = ("stability", "rail_exit", "thrust_weight", "max_mach", "altitude_ceiling", "motor_class")
SOURCE_RANK = {"cert": 0, "mfr": 1, "user": 2}
AVAILABILITY = {"regular": "In production", "occasional": "Made now and then", "OOP": "Out of production"}
FILTERS = ("class_min", "class_max", "certified", "cert_org", "availability", "same_diameter", "manufacturer", "checks_pass", "text")


class FinderError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 409):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


# ----------------------------------------------------------------------------- the mounts

def _stage_index(design: dict, mount_id: str) -> int:
    """The mount's stage counted from the bottom (0: lit at lift-off)."""
    from ..design.model import walk
    stages = [c for c in design["rocket"].get("children") or [] if c.get("type") == "stage"]
    for i, st in enumerate(stages):
        if any(c["id"] == mount_id for c, _ in walk(st)):
            return len(stages) - 1 - i
    return 0


def _entry(conf: dict | None, mount_id: str, only: bool) -> tuple[int, int] | None:
    """Where the configuration holds this mount: (stage, mount) indices."""
    for si, st in enumerate((conf or {}).get("stages") or []):
        for mi, m in enumerate(st.get("mounts") or []):
            name = (m.get("name") or "").strip()
            if name == mount_id or (not name and only):
                return si, mi
    return None


def active(ml: dict | None, config_id: str | None = None) -> dict | None:
    confs = (ml or {}).get("configurations") or []
    want = config_id if any(c["id"] == config_id for c in confs) else (ml or {}).get("active")
    return next((c for c in confs if c["id"] == want), confs[0] if confs else None)


def mounts(design: dict, ml: dict | None = None, config_id: str | None = None) -> list[dict]:
    from ..design import massprops
    from ..design.mounts import _placements, mount_components
    comps = mount_components(design)
    places, conf, out = _placements(design), active(ml, config_id), []
    for c in comps:
        pl = places.get(c["id"])
        if pl is None or not pl.instances:
            continue
        over = float((c.get("motor_mount") or {}).get("overhang_m") or 0.0)
        at = _entry(conf, c["id"], len(comps) == 1)
        now = conf["stages"][at[0]]["mounts"][at[1]] if at else None
        bore, longest, note = 2.0 * massprops.inner_radius(pl.comp), float(pl.length) + max(over, 0.0), None
        if now and float(now["diameter_m"]) > bore + SLACK_M:                    # the rocket already flies a wider one: its size counts
            note = f"the tube is {bore * 1000:.1f} mm wide inside, but it holds a {float(now['diameter_m']) * 1000:.0f} mm motor: motors up to that size are listed"
            bore = float(now["diameter_m"])
        if now:
            longest = max(longest, float(now["length_m"]))
        out.append({"id": c["id"], "name": c.get("name") or "Motor mount", "bore_m": bore, "length_m": float(pl.length),
                    "overhang_m": over, "longest_m": longest, "count": len(pl.instances), "note": note,
                    "stage": at[0] if at else _stage_index(design, c["id"]),
                    "motor": now and {"key": now["motor"], "designation": now["designation"], "ejection_delay": now.get("ejection_delay")}})
    return out


# ----------------------------------------------------------------------------- the motors

def fits(rec: dict, mount: dict, longest_m: float | None = None) -> str:
    d, length = rec.get("diameter_m"), rec.get("length_m")
    if not d or float(d) > mount["bore_m"] + SLACK_M:
        return "diameter"
    if not length or float(length) > (longest_m if longest_m is not None else mount["longest_m"]) + SLACK_M:
        return "length"
    tot, prop = rec.get("total_mass_kg"), rec.get("propellant_mass_kg")
    if not tot or not prop or float(prop) >= float(tot):
        return "mass"
    return ""


def one_file(records: list[dict]) -> tuple[list[dict], int]:
    """(one record per motor, how many further files were left out)."""
    best: dict[Any, dict] = {}
    order: list[Any] = []
    for r in records:
        src = r.get("source") or {}
        k = ("tc", src["motor_id"]) if src.get("motor_id") else ("key", r["key"])
        rank = (SOURCE_RANK.get(src.get("data_source"), 3), str(r["key"]))
        if k not in best:
            order.append(k)
            best[k] = r
        elif rank < (SOURCE_RANK.get((best[k].get("source") or {}).get("data_source"), 3), str(best[k]["key"])):
            best[k] = r
    return [best[k] for k in order], len(records) - len(order)


def facts(lib: Any) -> dict[str, dict]:
    """{ThrustCurve.org file id: {cert_org, certified, availability, adjustable}} from the manifests of the downloaded and the shipped files."""
    from . import thrustcurve
    out: dict[str, dict] = {}
    for folder in (lib.bundled_tc_dir, lib.tc_dir):                              # the download, the fresher one, last
        for e in (thrustcurve.read_manifest(folder) or {}).get("files") or []:
            cat = e.get("catalogue") or {} if isinstance(e, dict) else {}
            if cat:
                out[str(e.get("simfile_id"))] = _facts(cat)
    return out


def _facts(cat: dict) -> dict:
    org = str(cat.get("certOrg") or "").strip()
    none = org.lower() in ("", "none", "unknown") or org.lower().startswith(("uncert", "not cert"))
    return {"cert_org": None if none else org, "certified": (None if org.lower() in ("", "unknown") else not none),
            "availability": cat.get("availability") if cat.get("availability") in AVAILABILITY else None,
            "adjustable": bool(cat.get("delayAdjustable")) if cat.get("delayAdjustable") is not None else None}


NO_FACTS = {"cert_org": None, "certified": None, "availability": None, "adjustable": None}


def card(rec: dict, mount: dict, known: dict[str, dict]) -> dict:
    """What the list knows of a motor without flying it, and the curve and masses `fly` needs."""
    from ..flight import delay
    st = rec["stats"]
    f = known.get(str((rec.get("source") or {}).get("simfile_id"))) or (dict(NO_FACTS, certified=False) if rec["origin"] in ("generic", "project") else NO_FACTS)
    return {"key": rec["key"], "designation": rec["designation"], "manufacturer": rec.get("manufacturer") or "", "origin": rec["origin"],
            "licence": rec["licence"]["class"], "class": st.get("class"), "class_designation": st.get("designation"), "diameter_m": float(rec["diameter_m"]),
            "length_m": float(rec["length_m"]), "total_impulse_Ns": st["total_impulse_Ns"], "average_thrust_N": st["average_thrust_N"], "burn_time_s": st["burn_time_s"],
            "total_mass_kg": float(rec["total_mass_kg"]), "propellant_mass_kg": float(rec["propellant_mass_kg"]), "count": mount["count"],
            "adapter": mount["bore_m"] - float(rec["diameter_m"]) > ADAPTER_M, **f, "delays": rec.get("delays") or "",
            "sold": delay.sold(rec.get("delays"), rec.get("manufacturer"), f["adjustable"]), "data_source": (rec.get("source") or {}).get("data_source"),
            "points": rec["points"]}


def candidates(records: list[dict], mount: dict, known: dict[str, dict], longest_m: float | None = None, every_file: bool = False) -> dict:
    """{cards, left_out: {diameter, length, mass, other_files}}: the motors that can be flown in this mount."""
    out: dict[str, int] = {"diameter": 0, "length": 0, "mass": 0, "other_files": 0}
    good = []
    for r in records:
        why = fits(r, mount, longest_m)
        if why:
            out[why] += 1
        else:
            good.append(r)
    if not every_file:
        good, out["other_files"] = one_file(good)
    return {"cards": [card(r, mount, known) for r in good], "left_out": out}


# ----------------------------------------------------------------------------- flying them

def put(ml: dict | None, mount: dict, motor: dict, delay_s: float | str | None = None, config_id: str | None = None, only: bool = True) -> dict:
    """The solved motor configurations with this motor in the mount: the active configuration alone, everything else in it untouched."""
    conf = copy.deepcopy(active(ml, config_id)) or {"id": "default", "name": "Default", "stages": []}
    n = int(mount["count"])
    st = curve.stats(motor["points"])
    row = {"motor": motor["key"], "designation": motor["designation"], "class_designation": units.motor_designation(st["total_impulse_Ns"] * n, st["average_thrust_N"] * n),
           "count": n, "name": mount["id"], "ejection_delay": delay_s, "ignition_delay_s": 0.0, "total_impulse_Ns": st["total_impulse_Ns"] * n,
           "diameter_m": motor["diameter_m"], "length_m": motor["length_m"], "total_mass_kg": motor["total_mass_kg"] * n,
           "propellant_mass_kg": motor["propellant_mass_kg"] * n, "thrust_curve": curve.scaled(curve.full(motor["points"]), n), "burn_time_s": st["burn_time_s"]}
    at = _entry(conf, mount["id"], only)
    if at:
        old = conf["stages"][at[0]]["mounts"][at[1]]
        conf["stages"][at[0]]["mounts"][at[1]] = {**old, **row, "ignition_delay_s": old.get("ignition_delay_s", 0.0),
                                                  "ejection_delay": old.get("ejection_delay") if delay_s is None else delay_s}
    else:
        while len(conf["stages"]) <= mount["stage"]:
            conf["stages"].append({"name": "", "index": len(conf["stages"]) + 1, "mounts": []})
        conf["stages"][mount["stage"]]["mounts"].append(row)
    tot = sum(float(m.get("total_impulse_Ns") or 0.0) for s in conf["stages"] for m in s["mounts"])
    conf["total_impulse_Ns"], conf["class"] = tot, units.motor_class(tot) if tot > 0 else None
    return {**(ml or {}), "configurations": [conf], "active": conf["id"]}


NUMBERS = ("apogee_agl_m", "apogee_t_s", "rail_exit_speed_m_s", "max_speed_m_s", "max_mach", "distance_m")
FLIES_M_S = 1.0       # a rocket that never gets faster than this only creeps to the end of the rail (it would rise 5 cm from there): not a flight


def fly(case: dict, mount: dict, motor: dict, only: bool = True) -> dict:
    """The numbers of one flight with this motor in the mount, or {error: {code, message}} with the reason it has none."""
    from ..flight import case as C, project_adapter as pa
    from ..flight.atmosphere import G0
    try:
        c = C.with_motors(case, put(case["ml"], mount, motor, None, case["inputs"].configuration, only))
        c["inputs"] = c["inputs"].model_copy(update={"configuration": None})
        link, mp, _ = pa.link_and_mass(c["design"], c["ml"], None)
        th, mass = link["thrust"], float(mp["launch"]["mass_kg"])
        r = C.fly_fast(c, keep=True)
        if not (r.get("rail_exit_speed_m_s") and r["apogee_agl_m"] > 0.0):
            raise pa.AdapterError("NEVER_LEAVES_RAIL", "the rocket does not leave the rail")
        if r["max_speed_m_s"] < FLIES_M_S:
            return {"error": {"code": "NEVER_LEAVES_RAIL", "message": "too weak: the rocket only just reaches the end of the rail"}}
        if not all(math.isfinite(r[k]) for k in NUMBERS):
            raise pa.AdapterError("NOT_FLOWN", "the flight with this motor did not reach the ground")
        burnout = max((float(b["t_burnout_s"]) for b in r.get("_burns") or []), default=float(r["burnout_t_s"]))
        if not math.isfinite(burnout):                                           # it still burns at the highest point, where the ascent ends
            burnout = float(th[-1][0])
    except Exception as exc:  # noqa: BLE001 - one motor that cannot be flown is a row with its reason, the others go on
        d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": type(exc).__name__, "message": str(exc) or type(exc).__name__}
        if "leave the rail" in d["message"] or "leaves the rail" in d["message"]:
            d = {"code": "NEVER_LEAVES_RAIL", "message": "too weak: the rocket does not leave the rail"}
        elif type(exc) in (ValueError, RuntimeError):                            # what the 3-DOF says about a curve it cannot fly
            why = "the rocket is still climbing after 10 minutes" if "no apogee before" in str(exc) else exc
            d = {"code": "NOT_FLOWN", "message": f"its file cannot be flown: {why}"}
        return {"error": {"code": d["code"], "message": d["message"]}}
    cp, ref = c["aero"].get("cp_x_alpha0_m"), float(c["aero"].get("ref_length_m") or 0.0)
    return {**{k: float(r[k]) for k in NUMBERS}, "burnout_t_s": burnout,
            "thrust_weight": curve.impulse(th) / float(th[-1][0]) / (mass * G0), "launch_mass_kg": mass, "total_class": active(c["ml"])["class"],
            "margin_cal": (float(cp) - float(mp["launch"]["cg_m"][0])) / ref if cp is not None and ref > 0 else None, "error": None}


def row(motor: dict, numbers: dict | None, limits: dict, lag_s: float = 0.0) -> dict:
    """One row of the list: the motor's card (without its curve), its numbers, the recommended delay and the safety checks. The checks and the delay
    are worked out when the list is read, so a changed limit shows at once and flies nothing again."""
    from ..flight import delay
    from ..recovery import safety
    out = {k: v for k, v in motor.items() if k not in ("points", "sold")}
    if not numbers or numbers.get("error"):
        return {**out, "error": (numbers or {}).get("error")}
    out.update(numbers)
    d = delay.recommend(out["apogee_t_s"] - out["burnout_t_s"] - lag_s, motor["sold"])
    chk = safety.evaluate({"margin_cal": out["margin_cal"], "rail_exit_m_s": out["rail_exit_speed_m_s"], "thrust_weight": out["thrust_weight"], "max_mach": out["max_mach"],
                           "apogee_m": out["apogee_agl_m"], "motor_class": out["total_class"]}, limits)
    out["checks"] = [{"id": x["id"], "title": x["title"], "verdict": x["verdict"], "why": x["why"]} for x in chk if x["id"] in CHECKS]
    return {**out, "delay": d, "delay_s": d["delay_s"], "checks_pass": not any(x["verdict"] == "warn" for x in out["checks"])}


# ----------------------------------------------------------------------------- the list

def matches(row: dict, f: dict) -> bool:
    """The filters (UX-ML4). They work on a card before it is flown as well; `checks_pass` needs the flight."""
    from .library import _letter_rank
    rank = _letter_rank(row.get("class"))
    if f.get("class_min") and rank < _letter_rank(f["class_min"]):
        return False
    if f.get("class_max") and rank > _letter_rank(f["class_max"]):
        return False
    if f.get("certified") and row.get("certified") is not True:
        return False
    if f.get("cert_org") and row.get("cert_org") != f["cert_org"]:
        return False
    if f.get("availability") and row.get("availability") not in _list(f["availability"]):
        return False
    if f.get("same_diameter") and row.get("adapter"):
        return False
    if f.get("manufacturer") and row.get("manufacturer") not in _list(f["manufacturer"]):
        return False
    if f.get("checks_pass") and "checks_pass" in row and not row["checks_pass"]:
        return False
    text = str(f.get("text") or "").strip().lower()
    return not text or text in f"{row['designation']} {row['manufacturer']} {row.get('class_designation') or ''}".lower()


def _list(x: Any) -> list:
    return x if isinstance(x, list) else [x]


def order(rows: list[dict], key: str = "apogee_agl_m", descending: bool | None = None) -> list[dict]:
    """Sorted by one column; motors without that number come last in either direction, equal ones by name."""
    if key not in ORDERS:
        raise FinderError("BAD_ORDER", f"the list has no column {str(key)[:40]!r}", field="sort", status=422)
    down = ORDERS[key] if descending is None else bool(descending)
    name = lambda r: (r["manufacturer"].lower(), r["designation"].lower(), r["key"])  # noqa: E731
    if key == "name":
        return sorted(rows, key=name, reverse=down)
    have = [r for r in rows if isinstance(r.get(key), (int, float)) and math.isfinite(r[key])]
    rest = [r for r in rows if not (isinstance(r.get(key), (int, float)) and math.isfinite(r[key]))]
    return sorted(sorted(have, key=name), key=lambda r: r[key], reverse=down) + sorted(rest, key=name)


def choices(cards: list[dict]) -> dict:
    """What each filter can be set to, with the number of motors."""
    from .library import _letter_rank

    def count(key):
        out: dict[str, int] = {}
        for c in cards:
            if c.get(key):
                out[c[key]] = out.get(c[key], 0) + 1
        return out
    cls = count("class")
    return {"class": dict(sorted(cls.items(), key=lambda kv: _letter_rank(kv[0]))), "cert_org": dict(sorted(count("cert_org").items())),
            "availability": count("availability"), "availability_titles": AVAILABILITY, "manufacturer": dict(sorted(count("manufacturer").items())),
            "certified": sum(1 for c in cards if c.get("certified") is True), "same_diameter": sum(1 for c in cards if not c["adapter"]), "all": len(cards)}


COLUMNS = (("designation", ""), ("manufacturer", ""), ("class_designation", ""), ("count", ""), ("diameter_m", "m"), ("length_m", "m"), ("total_impulse_Ns", "N s"),
           ("cert_org", ""), ("availability", ""), ("apogee_agl_m", "m"), ("rail_exit_speed_m_s", "m/s"), ("thrust_weight", ""), ("max_speed_m_s", "m/s"),
           ("max_mach", ""), ("margin_cal", "cal"), ("launch_mass_kg", "kg"), ("distance_m", "m"), ("delay_s", "s"), ("ideal_delay_s", "s"), ("checks", ""), ("note", ""))


def to_csv(rows: list[dict]) -> str:
    """The list as shown, SI, 15 significant digits."""
    import csv
    import io
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    w.writerow([k for k, _ in COLUMNS])
    for r in rows:
        x = dict(r, ideal_delay_s=(r.get("delay") or {}).get("ideal_s"), checks="; ".join(c["title"] for c in r.get("checks") or [] if c["verdict"] == "warn"),
                 note=(r.get("error") or {}).get("message") or (r.get("delay") or {}).get("warning") or "")
        cells = []
        for k, _ in COLUMNS:
            v = x.get(k)
            s = "" if v is None else repr(float(v)) if isinstance(v, float) else str(v)
            cells.append("'" + s if isinstance(v, str) and s[:1] in "=+-@\t" else s)            # a spreadsheet must not run a name as a formula
        w.writerow(cells)
    return f.getvalue()
