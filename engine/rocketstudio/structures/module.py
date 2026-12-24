"""STR-01, STR-02, STR-10, AER-12 (T22): the structures module's solver (module id "structures"; project inputs =
modules.structures.inputs through StructuresInputs).

It reads the solved flight and works out, for the flight as flown:

  loads      shear, bending moment and axial force along the body at instants between rail exit and apogee
             (rocketstudio.structures.loads); the worst instant is the one with the largest bending moment
  parts      stress and margin of every nose cone, transition and body tube at its own worst instant and section
  joints     what the joint between two parts carries, and the stress in its coupler or shoulder
  fins       the root of one fin: force, bending moment, stress and margin
  buckling   every tube against local buckling (NASA SP-8007) and as a column (Euler) (rocketstudio.structures.buckling)
  flutter    every fin set along the ascent (NACA TN 4197; rocketstudio.structures.flutter)
  heating    recovery and total temperature against the materials' service temperatures (rocketstudio.structures.heating)

The angle of attack of an instant is the flight's own plus a sideways gust, atan(gust / airspeed), at most 20 degrees. A flight
of the fast 3-DOF engine has no angle of attack of its own: the angle between its path and the air is used.

Inputs (AsGiven: only what was given is stored):
  gust_m_s           sideways gust, default 5 m/s (a design choice, not a standard)
  factor_of_safety   on every strength and buckling load, default 2.0
  flutter_warn, flutter_fail   margins, default 0.25 and 0.20
  euler_k            effective-length factor of the column, default 1.0 (both ends pinned)
  materials          the project's own material values {material name: {property: value}}
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from pydantic import ConfigDict, Field

from .. import plugins
from ..aero import barrowman as bm
from ..design.inputs import AsGiven
from . import buckling, flutter, heating, loads
from . import materials as mats

MODULE_ID = "structures"
BADGE = "ESTIMATE"
INSTANTS = 60
ALPHA_CAP = math.radians(20.0)
CURVE_POINTS = 300
METHOD = {
    "name": "structures and loads (rocketstudio.structures)",
    "loads": "free body with rigid-body inertial relief: slender-body, body-lift and fin loads at the flight's angle of attack plus a "
             "gust, drag from the build-up scaled to the flight's, thrust at the motor mount",
    "stress": "P/A + M r/I at the outer fibre, 2 V/A in shear; fin root as a solid clamped plate, 6 M/(c t^2)",
    "buckling": "NASA SP-8007 (1968) correlation factors and interaction; Euler column over the whole length",
    "flutter": "NACA TN 4197 (1958) eq. 16 with the fin's own centre of mass",
    "heating": heating.LABEL + "; NACA TN 2296 (1951) eq. 19",
    "references": ["Martin, NACA TN 4197 (1958)", "NASA SP-8007 (rev. 1968)", "Tucker and Maslen, NACA TN 2296 (1951)",
                   "Niskanen, OpenRocket technical documentation 13.05 (2013), section 3.2"],
    "effects_left_out": ["bending vibration and the dynamic part of a gust", "parachute opening and landing loads (Recovery tab)",
                         "stress around holes, slots, bolts and glue lines", "inner tubes sharing the load", "the skin's own warm-up",
                         "handling and transport loads"],
}


class MaterialValues(AsGiven):
    model_config = ConfigDict(extra="forbid")
    E_Pa: float | None = Field(None, gt=0, le=2e12)
    G_Pa: float | None = Field(None, gt=0, le=1e12)
    poisson: float | None = Field(None, gt=0, lt=0.5)
    tension_Pa: float | None = Field(None, gt=0, le=2e10)
    compression_Pa: float | None = Field(None, gt=0, le=2e10)
    shear_Pa: float | None = Field(None, gt=0, le=2e10)
    service_K: float | None = Field(None, gt=0, le=4000)


class StructuresInputs(AsGiven):
    """STR-01, STR-02, STR-10, AER-12: modules.structures.inputs (SI)."""
    model_config = ConfigDict(extra="forbid")
    gust_m_s: float = Field(5.0, ge=0, le=50, description="sideways gust added to the flight's angle of attack")
    factor_of_safety: float = Field(2.0, ge=1, le=20)
    flutter_warn: float = Field(flutter.MARGIN_WARN, ge=0, le=10)
    flutter_fail: float = Field(flutter.MARGIN_FAIL, ge=0, le=10)
    euler_k: float = Field(1.0, ge=0.5, le=2.0)
    materials: dict[str, MaterialValues] = Field(default_factory=dict)


# ----------------------------------------------------------------------------- the flight as the loads see it

def trajectory(fv: dict, env_values: dict, aero_values: dict, link: dict) -> dict:
    """The ascent's states as arrays from lift-off to apogee: airspeed, Mach, dynamic pressure, the flight's own angle of attack,
    thrust, drag, burnt fraction of the propellant, pressure, temperature and speed of sound; with the rail-exit time."""
    from ..flight import environment as envm
    s, sm = fv["series"], fv["summary"]
    t = np.array(s["t"], float)
    k = t <= float(sm["apogee_t_s"]) + 1e-9
    g = {n: np.array([math.nan if x is None else x for x in v], float)[k] for n, v in s["vars"].items()}
    t = t[k]
    prof = envm.profile_of(env_values)
    if fv["engine"] == "6dof":
        out = {"airspeed": g["airspeed"], "mach": g["mach"], "q": g["dynamic_pressure"], "alpha": np.abs(np.nan_to_num(g["alpha"])),
               "thrust": g["thrust"], "drag": g["drag"], "p": g["pressure"], "T": g["temperature"], "a": g["speed_of_sound"]}
    else:
        air = np.array([prof.at(z) for z in g["altitude_asl"]])
        T, p, rho, a = air.T
        wind = np.array([prof.wind(z) for z in g["altitude_asl"]])
        u = np.unique(t, return_index=True)[1]
        vx, vy = (np.interp(t, t[u], np.gradient(g[n][u], t[u])) for n in ("x_east", "y_north"))
        vel = np.stack([vx, vy, g["vz"]], axis=1)
        rel = vel - np.stack([wind[:, 0], wind[:, 1], np.zeros(len(t))], axis=1)
        va = np.linalg.norm(rel, axis=1)
        n = np.linalg.norm(vel, axis=1) * va
        cosa = np.divide((vel * rel).sum(axis=1), n, out=np.ones(len(t)), where=n > 1e-9)
        mach, q = va / a, 0.5 * rho * va * va
        thrust = np.interp(t, *np.array(link["thrust"], float).T, right=0.0)
        out = {"airspeed": va, "mach": mach, "q": q, "alpha": np.arccos(np.clip(cosa, -1, 1)), "thrust": thrust,
               "drag": q * _cd(fv, aero_values, mach, thrust) * float(aero_values["ref_area_m2"]), "p": p, "T": T, "a": a}
    m = g["mass"]
    burnt = (m[0] - m) / (m[0] - np.nanmin(m)) if m[0] - np.nanmin(m) > 1e-9 else np.ones(len(t))
    rail = sm.get("rail_exit_t_s")
    if rail is None:
        L = float(((env_values or {}).get("rail") or {}).get("length_m") or 0.0)
        d = np.sqrt(g["x_east"] ** 2 + g["y_north"] ** 2 + (g["altitude"] - g["altitude"][0]) ** 2)
        rail = float(t[min(int(np.searchsorted(np.maximum.accumulate(d), L)), len(t) - 1)])
    out.update(t=t, altitude=g["altitude"], burnt=np.clip(burnt, 0.0, 1.0), rail_exit_t_s=float(rail))
    return out


def _cd(fv: dict, aero_values: dict, mach, thrust):
    from ..flight import project_adapter as pa
    from ..flight.module import FlightInputs
    off, on, _ = pa._drag_tables(aero_values, FlightInputs.model_validate(fv["flown_inputs"]))
    c = [np.interp(mach, *np.array(sorted(tab), float).T) for tab in (off, on)]
    return np.where(thrust > 0, c[1], c[0])


def _finite(x: Any) -> Any:
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_finite(v) for v in x]
    if isinstance(x, np.ndarray):
        return [_finite(v) for v in x.tolist()]
    if isinstance(x, (float, np.floating)):
        return float(x) if math.isfinite(x) else None
    return x.item() if isinstance(x, np.generic) else x


class Case:
    """One flight's load case: the rocket's load model, the trajectory and the parts with their materials."""

    def __init__(self, upstream: dict, inputs: StructuresInputs):
        from ..core.modules import ModuleError
        from ..design.model import walk
        from ..flight import project_adapter as pa
        self.inp = inputs
        self.fv, self.aero = upstream.get("flight") or {}, upstream.get("aero") or {}
        self.env = {k: v for k, v in (upstream.get("environment") or {}).items() if k != "profile"}
        self.design = (upstream.get("design") or {}).get("design")
        if not self.fv.get("series") or not isinstance(self.design, dict):
            raise ModuleError("NO_FLIGHT_RESULT", "there is no flight to take the loads from", fix="run the flight first", field="flight")
        try:
            self.link, _, _ = pa.link_and_mass(self.design, upstream.get("motor_library"), (self.fv.get("configuration") or {}).get("id"))
        except pa.AdapterError as exc:
            d = exc.as_dict()
            raise ModuleError(d["code"], d["message"], d["why"], d["fix"], d["field"]) from None
        lit = [x["mount_id"] for x in self.link.get("linked") or [] if x.get("stage") == 1]
        self.motor_area = None
        self.rocket = loads.Rocket(self.design, self.link["motors"], lit=lit or None, aero_values=self.aero)
        self.comp = {c["id"]: c for c, _ in walk(self.design["rocket"])}
        self.traj = trajectory(self.fv, self.env, self.aero, self.link)
        self.own = {k: v.model_dump() for k, v in inputs.materials.items()}
        self.materials: dict[str, dict] = {}
        self.warnings: list[str] = []
        self.parts = [p for p in (self._part(b) for b in self.rocket.model.bodies) if p]
        self.parts.sort(key=lambda p: p["x0"])

    # -------------------------------------------------------------- materials and sections
    def material(self, c: dict) -> dict:
        name = str((c.get("material") or {}).get("name") or "")
        if name not in self.materials:
            self.materials[name] = mats.lookup(name, self.own)
        return self.materials[name]

    def _part(self, b) -> dict | None:
        on_axis = [i for i in b.instances if math.hypot(i[1], i[2]) < 1e-9]
        c = self.comp.get(b.id)
        if not on_axis or c is None:
            return None
        x0, x = on_axis[0][0], self.rocket.grid.nodes + self.rocket.x0
        k = np.flatnonzero((x >= x0 - 1e-9) & (x <= x0 + b.length + 1e-9))
        r = np.full(len(k), b.r_fore) if b.radius_fn is None and b.r_fore == b.r_aft else (
            b.r_fore + (b.r_aft - b.r_fore) * (x[k] - x0) / b.length if b.radius_fn is None else
            np.asarray(b.radius_fn(np.clip(x[k] - x0, 0.0, b.length)), float))
        keep = r > 0.1 * max(b.r_fore, b.r_aft)                      # the very tip of a nose carries nothing
        k, r = k[keep], r[keep]
        wall = float(c.get("thickness_m") or 0.0)
        ri = np.zeros_like(r) if c.get("filled") or wall <= 0 else np.maximum(r - wall, 0.0)
        return {"id": b.id, "name": b.name, "type": b.type, "x0": x0, "x1": x0 + b.length, "k": k, "ro": r, "ri": ri, "wall": wall,
                "filled": bool(c.get("filled")), "A": math.pi * (r ** 2 - ri ** 2), "I": math.pi / 4 * (r ** 4 - ri ** 4), "comp": c}

    # -------------------------------------------------------------- one instant
    def state(self, i: int) -> dict:
        t = self.traj
        gust = math.atan2(self.inp.gust_m_s, max(float(t["airspeed"][i]), 1e-6)) if self.inp.gust_m_s > 0 else 0.0
        own = float(t["alpha"][i])
        a = min(own + gust, ALPHA_CAP)
        return {"t_s": float(t["t"][i]), "q_Pa": float(t["q"][i]), "mach": float(t["mach"][i]), "alpha_rad": a, "alpha_flight_rad": own,
                "alpha_gust_rad": gust, "alpha_capped": own + gust > ALPHA_CAP, "airspeed_m_s": float(t["airspeed"][i]),
                "altitude_m": float(t["altitude"][i]), "thrust_N": max(float(t["thrust"][i]), 0.0), "drag_N": max(float(t["drag"][i]), 0.0),
                "burnt": float(t["burnt"][i])}

    def diagram(self, i: int) -> dict:
        d = self.rocket.at(self.state(i))
        d["i"] = i
        return d

    def pick(self) -> tuple[list[dict], dict]:
        """STR-01: the instants worked out, and the worst. The bending moment follows q sin(alpha): the instants are spread over
        the ascent, with rail exit, max-q and burnout, and every point of the flight around the largest moment is tried."""
        t = self.traj["t"]
        first = int(np.searchsorted(t, self.traj["rail_exit_t_s"] - 1e-9))
        first = min(first, len(t) - 1)
        ts = np.linspace(t[first], t[-1], INSTANTS)
        idx = {int(np.abs(t - x).argmin()) for x in ts} | {first}
        ev = {}
        sm = self.fv["summary"]
        ev[first] = "Rail exit"
        q = np.where(np.arange(len(t)) >= first, self.traj["q"], -1.0)
        ev[int(np.nanargmax(q))] = "Max-Q"
        if sm.get("burnout_t_s") is not None:
            ev.setdefault(int(np.abs(t - float(sm["burnout_t_s"])).argmin()), "Burnout")
        ev.setdefault(len(t) - 1, "Apogee")
        idx |= set(ev)
        idx = {i for i in idx if i >= first}
        done = {i: self.diagram(i) for i in sorted(idx)}
        for _ in range(4):
            best = max(done, key=lambda i: done[i]["max_moment_N_m"])
            keys = sorted(done)
            j = keys.index(best)
            lo, hi = keys[max(j - 1, 0)], keys[min(j + 1, len(keys) - 1)]
            new = {int(x) for x in np.linspace(lo, hi, 9)} - set(done)
            if not new:
                break
            done.update({i: self.diagram(i) for i in new})
        rows = [done[i] for i in sorted(done)]
        worst = max(rows, key=lambda r: r["max_moment_N_m"])
        for r in rows:
            r["label"] = ev.get(r["i"], "")
        return rows, worst

    # -------------------------------------------------------------- strength
    def _margin(self, stress: float, allowable: float | None) -> float | None:
        return None if allowable is None else (allowable / (self.inp.factor_of_safety * stress) - 1.0 if stress > 0 else math.inf)

    def part_row(self, p: dict, rows: list[dict]) -> dict:
        """STR-01: the part's largest fibre stress over the given instants, with the margin against its material."""
        best, shear = None, 0.0
        for d in rows:
            N, M, V = d["axial_N"][p["k"]], np.abs(d["moment_N_m"][p["k"]]), np.abs(d["shear_N"][p["k"]])
            b = M * p["ro"] / p["I"]
            c, t = N / p["A"] + b, -N / p["A"] + b
            j = int(np.maximum(c, t).argmax())
            s = float(max(c[j], t[j]))
            shear = max(shear, float((2 * V / p["A"]).max()))
            if best is None or s > best[0]:
                best = (s, d, j, float(c[j]), float(t[j]), float(N[j]), float(d["moment_N_m"][p["k"]][j]))
        _, d, j, c, t, N, M = best
        m = self.material(p["comp"])
        mc, mt, ms = (self._margin(max(s, 0.0), mats.value(m, k)) for s, k in ((c, "compression_Pa"), (t, "tension_Pa"), (shear, "shear_Pa")))
        known = [x for x in (mc, mt, ms) if x is not None]
        gone = [k for k, x, s in (("compression_Pa", mc, c), ("tension_Pa", mt, t)) if x is None and s > 0]
        return {"id": p["id"], "name": p["name"], "type": p["type"], "material": m["name"], "t_s": d["t_s"],
                "x_m": float(d["x_m"][p["k"]][j]), "outer_radius_m": float(p["ro"][j]), "inner_radius_m": float(p["ri"][j]),
                "area_m2": float(p["A"][j]), "I_m4": float(p["I"][j]), "axial_N": N, "moment_N_m": M, "compression_Pa": c, "tension_Pa": t,
                "shear_Pa": shear, "margin_compression": mc, "margin_tension": mt, "margin_shear": ms,
                "margin": min(known) if known and not gone else None, "verdict": _verdict(known, gone),
                "message": "; ".join(mats.missing(m, k) for k in gone)}

    def fin_rows(self, rows: list[dict]) -> list[dict]:
        """STR-01: the root of the most loaded fin of every set, at the instant with the largest fin force."""
        out = []
        for f in self.rocket.model.fins:
            best = max(rows, key=lambda d: _one_fin(d, f, self.rocket.model.ref_area))
            force = _one_fin(best, f, self.rocket.model.ref_area)
            c = self.comp[f.id]
            if not float(c.get("thickness_m") or 0.0) > 0:                      # a design imported without it (T25: was a division by zero)
                out.append({"id": f.id, "name": f.name, "material": "", "margin": None, "verdict": None,
                            "message": "no fin thickness is entered: the root stress is not worked out"})
                continue
            r = loads.fin_root(force, f.mac_span, f.root_chord, float(c["thickness_m"]))
            m = self.material(c)
            mt = self._margin(r["root_stress_Pa"], mats.value(m, "tension_Pa"))
            out.append({"id": f.id, "name": f.name, "material": m["name"], "t_s": best["t_s"], **r, "margin": mt,
                        "verdict": _verdict([] if mt is None else [mt], ["tension_Pa"] if mt is None else []),
                        "message": mats.missing(m, "tension_Pa") if mt is None else ""})
        for f in self.rocket.model.tube_fins:
            out.append({"id": f.id, "name": f.name, "material": "", "margin": None, "verdict": None,
                        "message": "tube fins: the root stress of a tube fin is not worked out"})
        return out

    def joints(self, rows: list[dict]) -> list[dict]:
        """STR-10: what every joint between two parts carries at its worst instant, and the bending stress in its coupler. The
        tube ends bear on each other, so the coupler carries the bending moment and the shear, not the thrust."""
        out = []
        nodes = self.rocket.grid.nodes + self.rocket.x0
        for a, b in zip(self.parts, self.parts[1:]):
            x = a["x1"]
            i = int(np.abs(nodes - x).argmin())
            d = max(rows, key=lambda r: abs(float(r["moment_N_m"][i])))
            V, M, N = (float(d[k][i]) for k in ("shear_N", "moment_N_m", "axial_N"))
            row = {"name": f"{a['name']} to {b['name']}", "x_m": float(nodes[i]), "t_s": d["t_s"], "shear_N": V, "moment_N_m": M, "axial_N": N,
                   "axial_max_N": max(float(r["axial_N"][i]) for r in rows), "coupler": None, "margin": None, "verdict": None}
            h = self._coupler(a, b, x)
            if h is None:
                row["message"] = "no coupler or shoulder found at this joint: the bending moment has nothing to carry it across"
            else:
                s = loads.section_stress(0.0, M, V, h["outer_radius_m"], h["inner_radius_m"])
                m = self.material(h.pop("comp"))
                st = s["compression_Pa"]
                mc, mt = self._margin(st, mats.value(m, "compression_Pa")), self._margin(st, mats.value(m, "tension_Pa"))
                gone = [k for k, v in (("compression_Pa", mc), ("tension_Pa", mt)) if v is None]
                row.update(coupler=h, material=m["name"], bending_Pa=st, shear_Pa=s["shear_Pa"], margin=None if gone else min(mc, mt),
                           verdict=_verdict([v for v in (mc, mt) if v is not None], gone), message="; ".join(mats.missing(m, k) for k in gone))
            out.append(row)
        return out

    def _coupler(self, a: dict, b: dict, x: float) -> dict | None:
        best = None
        for q in self.rocket.mass_parts:
            c = self.comp.get(q["id"]) or {}
            if q["type"] == "tube_coupler" and q["x0_m"] < x - 1e-4 and q["x1_m"] > x + 1e-4:
                ro, t = self._coupler_radius(c, a, b), float(c["thickness_m"])
                g = min(x - q["x0_m"], q["x1_m"] - x)
                if best is None or g > best["engagement_m"]:
                    best = {"name": c["name"], "kind": "coupler", "outer_radius_m": ro, "inner_radius_m": max(ro - t, 0.0), "engagement_m": g, "comp": c}
        for part, key in ((a, "aft_shoulder"), (b, "fore_shoulder")):
            s = part["comp"].get(key) or {}
            if float(s.get("length") or 0) > 1e-4 and float(s.get("radius") or 0) > 0:
                ro, t = float(s["radius"]), float(s.get("thickness") or 0)
                if best is None or float(s["length"]) > best["engagement_m"]:
                    best = {"name": f"{part['name']} shoulder", "kind": "shoulder", "outer_radius_m": ro,
                            "inner_radius_m": max(ro - t, 0.0) if t > 0 else 0.0, "engagement_m": float(s["length"]), "comp": part["comp"]}
        return best

    @staticmethod
    def _coupler_radius(c: dict, a: dict, b: dict) -> float:
        if not c.get("outer_radius_auto"):
            return float(c["outer_radius_m"])
        return min(float(p["ri"][-1 if p is a else 0]) for p in (a, b) if len(p["ri"])) or float(c["outer_radius_m"])

    def buckling(self, rows: list[dict]) -> dict:
        """STR-10: every tube against local buckling at its worst instant, and the rocket as a column of that tube."""
        out, L, k, fos = [], self.rocket.length, self.inp.euler_k, self.inp.factor_of_safety
        for p in self.parts:
            if p["type"] != "body_tube":
                continue
            m = self.material(p["comp"])
            E, nu = mats.value(m, "E_Pa"), mats.value(m, "poisson")
            row = {"id": p["id"], "name": p["name"], "material": m["name"], "verdict": None, "margin": None, "message": ""}
            if E is None:
                row["message"] = mats.missing(m, "E_Pa")
            elif p["filled"] or p["wall"] <= 0 or p["wall"] >= p["ro"][0]:
                row["message"] = "a solid part does not wrinkle: only the column load applies"
            if E is not None:
                I = float(p["I"][0])
                pe = buckling.euler(E, I, L, k)
                ax = max(float(d["axial_N"].max()) for d in rows)
                row.update(E_Pa=E, I_m4=I, k=k, length_m=L, euler_N=pe, max_axial_N=ax, euler_margin=pe / (fos * ax) - 1.0 if ax > 0 else math.inf)
                row["margin"] = row["euler_margin"]
            if E is not None and not row["message"]:
                r = float(p["ro"][0]) - p["wall"] / 2.0
                s = buckling.shell(r, p["wall"], E, mats.POISSON_ASSUMED if nu is None else nu)
                notes = [] if nu is not None else [f"Poisson's ratio of {m['name']} is not known: {mats.POISSON_ASSUMED} used"]
                if r / p["wall"] >= buckling.R_T_MAX:
                    notes.append(f"r/t {r / p['wall']:.0f} is beyond the report's range")
                if (p["x1"] - p["x0"]) / r > buckling.L_R_TESTED:
                    notes.append("longer than the cylinders tested (L/r above 5): the report warns its factors may be unconservative there")
                best = None
                for d in rows:
                    N, M = d["axial_N"][p["k"]], np.abs(d["moment_N_m"][p["k"]])
                    u = np.maximum(N, 0.0) / s["axial_critical_N"] + M / s["moment_critical_N_m"]
                    j = int(u.argmax())
                    if best is None or u[j] > best[0]:
                        best = (float(u[j]), d["t_s"], float(d["x_m"][p["k"]][j]), float(N[j]), float(d["moment_N_m"][p["k"]][j]))
                u, t_s, x, N, M = best
                row.update({k2: s[k2] for k2 in ("radius_m", "thickness_m", "poisson", "gamma_axial", "gamma_bending", "sigma_axial",
                                                 "sigma_bending", "axial_critical_N", "moment_critical_N_m")},
                           ratio=u, t_s=t_s, x_m=x, axial_N=N, moment_N_m=M, local_margin=1.0 / (fos * u) - 1.0 if u > 0 else math.inf, notes=notes)
                row["margin"] = min(row["local_margin"], row["euler_margin"])
            if row["margin"] is not None:
                row["verdict"] = "pass" if row["margin"] >= 0 else "fail"
            out.append(row)
        return {"tubes": out, "factor_of_safety": fos}

    # -------------------------------------------------------------- flutter and heating
    def curve_index(self) -> np.ndarray:
        """At most CURVE_POINTS points of the ascent off the rail's start, with the fastest and the hottest one."""
        n = len(self.traj["t"])
        k = np.flatnonzero(self.traj["airspeed"] > 1.0)
        if len(k) > CURVE_POINTS:
            k = k[np.unique(np.linspace(0, len(k) - 1, CURVE_POINTS).astype(int))]
        top = [int(np.nanargmax(self.traj[x])) for x in ("airspeed", "mach", "q")]
        return np.array(sorted(set(k.tolist()) | {i for i in top if 0 <= i < n}), int)

    def flutter(self) -> dict:
        """STR-02, UX-SR2: every fin set's flutter speed along the ascent."""
        k = self.curve_index()
        t = {n: self.traj[n][k].tolist() for n in ("t", "airspeed", "a", "p", "altitude", "mach")}
        fins = []
        for f in self.rocket.model.fins:
            c = self.comp[f.id]
            sh, m = flutter.fin_shape(c), self.material(c)
            G = mats.value(m, "G_Pa")
            row = {"id": f.id, "name": f.name, "material": m["name"], "shear_modulus_Pa": G, "verdict": None, "min_margin": None, "message": ""}
            if not sh.pop("ok"):
                row["message"] = "the fin has no area"
            else:
                row.update({q: sh[q] for q in sh})
                if sh["epsilon"] <= 0:
                    row["message"] = "the fin's centre of mass is ahead of its quarter chord: this formula gives no flutter"
                elif G is None:
                    row["message"] = mats.missing(m, "G_Pa")
                else:
                    r = flutter.along(sh, G, t["t"], t["airspeed"], t["a"], t["p"], self.inp.flutter_warn, self.inp.flutter_fail)
                    row.update(points=r["points"], min_margin=r["min_margin"], verdict=r["verdict"], worst=r["worst"])
            fins.append(row)
        for f in self.rocket.model.tube_fins:
            fins.append({"id": f.id, "name": f.name, "material": "", "verdict": None, "min_margin": None,
                         "message": "tube fins: the flutter formula is for flat fins"})
        top = max(t["mach"], default=0.0)
        return {"fins": fins, "altitude_m": t["altitude"], "airspeed_m_s": t["airspeed"], "t_s": t["t"], "warn": self.inp.flutter_warn,
                "fail": self.inp.flutter_fail, "max_mach": top, "outside_range": top > flutter.MACH_VALID, "mach_valid": flutter.MACH_VALID}

    def heating(self) -> dict:
        """AER-12: the largest total and recovery temperatures against every outer part's service temperature."""
        k = self.curve_index()
        h = heating.along(*(self.traj[n][k].tolist() for n in ("t", "T", "mach")))
        parts = []
        for p in [*self.parts, *({"comp": self.comp[f.id], "name": f.name, "id": f.id, "type": f.type} for f in self.rocket.model.fins)]:
            m = self.material(p["comp"])
            edge = p["type"] != "body_tube" and p["type"] != "transition"
            T, lim = h["max_total_K"] if edge else h["max_recovery_K"], mats.value(m, "service_K")
            parts.append({"id": p["id"], "name": p["name"], "where": ("tip" if p["type"] == "nose_cone" else "leading edge") if edge else "surface",
                          "material": m["name"], "temperature_K": T, "limit_K": lim, "margin_K": None if lim is None else lim - T,
                          "verdict": None if lim is None else ("pass" if T <= lim else "warn"),
                          "message": mats.missing(m, "service_K") if lim is None else ""})
        return {**h, "parts": parts, "label": heating.LABEL}


def _one_fin(d: dict, f, aref: float) -> float:
    """The normal force of the fin square to the flow, with the body's lift-raising effect (1 + tau)."""
    r = next(x for x in d["fins"] if x["id"] == f.id)
    return d["q_Pa"] * aref * r["extra"]["cna_one_fin"] * r["extra"]["k_fin_body"] * r["alpha_eff_rad"] * r["factor"]


def _verdict(margins: list, gone: list) -> str | None:
    if any(m < 0 for m in margins):
        return "fail"
    return None if gone or not margins else "pass"


SUMMARY = ("t_s", "label", "mach", "q_Pa", "airspeed_m_s", "altitude_m", "alpha_rad", "alpha_flight_rad", "alpha_gust_rad", "alpha_capped", "thrust_N",
           "drag_N", "burnt", "mass_kg", "cg_x_m", "side_force_N", "side_acceleration_m_s2", "axial_acceleration_m_s2", "max_shear_N",
           "max_moment_N_m", "max_moment_x_m", "max_axial_N", "shear_residual_rel", "moment_residual_rel", "axial_residual_rel")


def full(d: dict) -> dict:
    """An instant with its diagrams, as the page draws it."""
    return {**{k: d.get(k) for k in SUMMARY}, "x_m": d["x_m"], "shear_N": d["shear_N"], "bending_moment_N_m": d["moment_N_m"], "axial_N": d["axial_N"]}


def compute(upstream: dict, inputs: StructuresInputs) -> dict:
    """STR-01, STR-02, STR-10, AER-12: everything the Loads, Fin flutter and Heating tabs show."""
    c = Case(upstream, inputs)
    rows, worst = c.pick()
    parts = [c.part_row(p, rows) for p in c.parts]
    out = {"badge": BADGE, "method": METHOD, "engine": c.fv["engine"], "configuration": c.fv.get("configuration"),
           "inputs": {k: getattr(inputs, k) for k in ("gust_m_s", "factor_of_safety", "flutter_warn", "flutter_fail", "euler_k")},
           "x_front_m": c.rocket.x0, "length_m": c.rocket.length, "instants": [{k: r.get(k) for k in SUMMARY} for r in rows],
           "worst": full(worst), "parts": parts, "fins": c.fin_rows(rows), "joints": c.joints(rows), "buckling": c.buckling(rows),
           "flutter": c.flutter(), "heating": c.heating()}
    out["materials"] = list(c.materials.values())
    out["sources"] = {k: v for k, v in mats.sources().items() if any((m.get(p) or {}).get("source") == k for m in c.materials.values() for p in mats.PROPERTIES)}
    w = c.warnings
    if worst["alpha_capped"]:
        w.append("the worst instant's angle of attack is held at 20 degrees: a slow rail exit or a strong gust; the load model ends there")
    if c.fv["engine"] == "3dof":
        w.append("the flight was flown with the fast 3-DOF engine: its angle of attack is the one between the path and the air")
    if max(r["mach"] for r in rows) > bm.M_SUB and not (c.aero.get("flight_curves") or {}).get("cna"):       # an imported slope carries its own fin lift
        w.append(f"above Mach {bm.M_SUB:g} the fins' lift follows the supersonic formula of the Aerodynamics page, which gives about half of what linear "
                 "theory and RASAero II's published case do (V-AERO-02): the fin loads and the bending there may be up to twice as large. Import a CN_alpha "
                 "table to use better values")
    if out["flutter"]["outside_range"]:
        w.append(f"the flight reaches Mach {out['flutter']['max_mach']:.2f}: the flutter formula is a screening up to about Mach {flutter.MACH_VALID}")
    if any(p["verdict"] == "fail" for p in (*parts, *out["fins"], *out["joints"], *out["buckling"]["tubes"])):
        w.append("a part has less strength than the factor of safety asks for: see the stress and buckling tables")
    if any(f["verdict"] in ("warn", "fail") for f in out["flutter"]["fins"]):
        w.append("a fin set comes close to its flutter speed, or passes it")
    if any(p["verdict"] == "warn" for p in out["heating"]["parts"]):
        w.append("the air at a part's surface gets hotter than its material's service temperature (screening)")
    unknown = sorted({m["name"] for m in c.materials.values() if any(m[p] is None for p in ("tension_Pa", "compression_Pa", "E_Pa"))})
    if unknown:
        w.append("strength or stiffness not known for: " + "; ".join(n or "a part without a material" for n in unknown) + ". Enter your own values to get a margin")
    if c.fv.get("plugins"):                                                                    # T25 (FLT-16): the loads of a flight that plugins changed
        out["plugins"] = [{"name": p["name"], "sha256": p["sha256"], "mark": plugins.mark(p)} for p in c.fv["plugins"]]
        w.extend(plugins.marks_of(c.fv))
    out["warnings"] = w
    return _finite(out)


def instant(upstream: dict, inputs: StructuresInputs, t_s: float) -> dict:
    """UX-SR1: the diagrams and the stresses at the flight's point nearest to a time (the worst-instant picker)."""
    c = Case(upstream, inputs)
    t = c.traj["t"]
    first = int(np.searchsorted(t, c.traj["rail_exit_t_s"] - 1e-9))
    d = c.diagram(int(max(np.abs(t - t_s).argmin(), min(first, len(t) - 1))))
    d["label"] = ""
    return _finite({"instant": full(d), "parts": [c.part_row(p, [d]) for p in c.parts], "fins": c.fin_rows([d]), "joints": c.joints([d])})


def solve(inputs: Any, upstream: dict, settings: dict, ctx: Any):
    """The pipeline's solver."""
    from ..core.modules import SolverOutput
    inp = inputs if isinstance(inputs, StructuresInputs) else StructuresInputs.model_validate(inputs or {})
    v = compute(upstream, inp)
    return SolverOutput(values=v, warnings=list(v["warnings"]))


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, StructuresInputs, task="T22")
