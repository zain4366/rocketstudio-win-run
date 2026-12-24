"""STR-04, STR-06, STR-12 (T14): deployment events and the descent from apogee, with the drift computed layer by layer
from the multi-level wind table.

Model (own; ADR-014 decision 3). Point mass m (the burnout mass) from apogee to the ground in the environment's atmosphere:
    dv/dt = g_vec - (rho |v_rel| CdA / (2 m)) v_rel,   v_rel = v - w(z)
with w(z) the wind (rocketstudio.flight.environment.Profile: linear in u and v between levels) and CdA the rocket's
power-off axial drag (Cd(Mach) x reference area; it falls nose first) until a device opens, then the sum of the open
devices' drag areas (the body's drag under the canopy is left out: a faster, conservative descent). Classical RK4, 10 ms
for 3 s after apogee and after each deployment and while no device is open, 50 ms under a canopy; every event lands
exactly on the step: a scheduled time (apogee + delay, the timer after launch, motor ejection, a trigger's delay) ends the
step there, and a crossing (an altitude trigger, the ground, the accelerometer's estimate reaching zero)
is found inside the step by bisection of the RK4 step length (48 halvings).

Drift (STR-12): the wind drift is integrated as its own state, d(drift)/dt = w(z), and booked per layer of the wind table. The total ground displacement from apogee is that wind
drift plus the carry, the integral of the rocket's own motion through the air (v - w), which the apogee's horizontal speed
starts. A step crossing a level is shared between the layers in proportion to the height it spent in each, so the steps
never depend on the table's levels: a table whose levels are all equal flies exactly the steps of the one-level table, and
with one wind everywhere the wind drift is exactly wind x descent time.

Events (deploy fields of the design, per motor configuration; ADR-014 decision 4): apogee (+ delay), altitude (passing the
altitude during the descent, + delay), launch = a timer from lift-off (t = delay), ejection = the motor's ejection charge
(burnout + the configuration's ejection delay, + the device's delay), accelerometer = an altimeter that integrates its
single-axis accelerometer as if the flight were vertical and deploys when that velocity reaches zero (+ delay): exactly at
apogee for a vertical flight, after it on a tilted one (the gravity it does not see along the path). never: no deployment.
"""

from __future__ import annotations

import math
from typing import Any, Callable

from ..flight.atmosphere import G0

DT_FINE = 0.01
DT_CANOPY = 0.05
TRACK_MAX = 4000        # samples kept of a descent's track; a longer descent is kept whole with fewer samples a second
FINE_AFTER_S = 3.0
T_MAX_S = 3600.0
BISECT_ITER = 48


def _cda_fn(body_cda: Any) -> Callable[[float], float]:
    if callable(body_cda):
        return body_cda
    c = float(body_cda)
    return lambda mach: c


class _Sys:
    def __init__(self, mass_kg, atm, cda_body):
        self.m, self.atm, self.cda_body = mass_kg, atm, cda_body
        self.cda_open = 0.0

    def deriv(self, s):
        x, y, z, vx, vy, vz, dwx, dwy, ve = s
        T, p, rho, a = self.atm.at(z)
        wu, wv = self.atm.wind(z)
        rx, ry, rz = vx - wu, vy - wv, vz
        vr = math.sqrt(rx * rx + ry * ry + rz * rz)
        cda = self.cda_open if self.cda_open > 0 else self.cda_body(vr / a if a > 0 else 0.0)
        k = 0.5 * rho * cda / self.m
        return (vx, vy, vz, -k * vr * rx, -k * vr * ry, -k * vr * rz - G0, wu, wv, -k * vr * vr - G0)

    def rk4(self, s, h):
        k1 = self.deriv(s)
        k2 = self.deriv(tuple(a + 0.5 * h * b for a, b in zip(s, k1)))
        k3 = self.deriv(tuple(a + 0.5 * h * b for a, b in zip(s, k2)))
        k4 = self.deriv(tuple(a + h * b for a, b in zip(s, k3)))
        return tuple(a + h / 6.0 * (b + 2.0 * c + 2.0 * d + e) for a, b, c, d, e in zip(s, k1, k2, k3, k4))

    def state_info(self, s):
        x, y, z, vx, vy, vz = s[:6]
        T, p, rho, a = self.atm.at(z)
        wu, wv = self.atm.wind(z)
        vr = math.sqrt((vx - wu) ** 2 + (vy - wv) ** 2 + vz ** 2)
        return {"speed_m_s": vr, "vertical_m_s": -vz, "q_Pa": 0.5 * rho * vr * vr, "rho_kg_m3": rho, "mach": vr / a if a > 0 else 0.0}


def _bisect(sysm, s, h, f) -> float:
    """Fraction of the step at which f(state) changes sign from >0 to <=0 (f(s) > 0 >= f(rk4(s, h)))."""
    lo, hi = 0.0, 1.0
    for _ in range(BISECT_ITER):
        mid = 0.5 * (lo + hi)
        if f(sysm.rk4(s, mid * h)) > 0:
            lo = mid
        else:
            hi = mid
    return hi


def descend(start: dict, mass_kg: float, devices: list[dict], body_cda: Any, atm: Any, elevation_m: float, layers_agl: list[float],
            opened: list[dict] | None = None, t_max_s: float = T_MAX_S) -> dict:
    """STR-04 / STR-06 / STR-12: the descent from `start` (apogee: t_s, x_m, y_m, z_asl_m, vx, vy, vz; v_est the accelerometer
    altimeter's velocity estimate there) with `devices` [{id, name, kind, cda_m2, event, altitude_m, delay_s, t_trigger_s?}]
    (t_trigger_s: an absolute trigger time known before the descent: the timer, motor ejection, an accelerometer crossing in
    the ascent) and `opened` (devices already open at the start, deployed during the ascent). `atm` gives at(z) and wind(z)."""
    sysm = _Sys(mass_kg, atm, _cda_fn(body_cda))
    t0 = float(start["t_s"])
    s = (float(start["x_m"]), float(start["y_m"]), float(start["z_asl_m"]), float(start.get("vx", 0.0)), float(start.get("vy", 0.0)),
         float(start.get("vz", 0.0)), 0.0, 0.0, float(start.get("v_est", 0.0)))
    t = t0
    deployments: list[dict] = []
    open_ids: set[str] = set()
    for d in opened or []:
        open_ids.add(d["id"])
        sysm.cda_open += float(d["cda_m2"])
    sched: list[tuple[float, str]] = []           # (time, device id): deploy at that time
    pending_alt: dict[str, dict] = {}
    pending_acc: dict[str, dict] = {}
    by_id = {d["id"]: d for d in devices}
    notes: list[str] = []
    for d in devices:
        if d["id"] in open_ids:
            continue
        ev, delay = d["event"], float(d.get("delay_s") or 0.0)
        if d.get("t_trigger_s") is not None:
            sched.append((max(t0, float(d["t_trigger_s"]) + delay), d["id"]))
        elif ev == "apogee":
            sched.append((t0 + delay, d["id"]))
        elif ev == "launch":                      # a timer from lift-off (t = 0)
            sched.append((max(t0, delay), d["id"]))
        elif ev == "altitude":
            if float(start["z_asl_m"]) - float(elevation_m) <= float(d["altitude_m"]):
                sched.append((t0 + delay, d["id"]))
                notes.append(f"{d.get('name') or d['id']}: apogee is below its deployment altitude; it deploys at apogee")
            else:
                pending_alt[d["id"]] = d
        elif ev == "accelerometer":
            if float(start.get("v_est", 0.0)) <= 0.0:
                sched.append((t0 + delay, d["id"]))
            else:
                pending_acc[d["id"]] = d
    elev = float(elevation_m)
    bounds = sorted({float(h) for h in layers_agl}) or [0.0]
    lay = [{"from_m": bounds[i], "to_m": (bounds[i + 1] if i + 1 < len(bounds) else None), "time_s": 0.0, "drift_m": [0.0, 0.0]}
           for i in range(len(bounds))]

    def layer_of(z_agl: float) -> int:
        i = 0
        while i + 1 < len(bounds) and z_agl >= bounds[i + 1]:
            i += 1
        return i

    def book(sa: tuple, sb: tuple, hh: float) -> None:
        """Book a step's time and wind drift in the wind-table layers it crossed, in proportion to the height it spent in
        each (a step inside one layer goes wholly to it). The steps do not end on the levels, so a table whose levels are
        all equal flies exactly the steps of the one-level table."""
        za, zb = sa[2] - elev, sb[2] - elev
        dt_, dx_, dy_ = hh, sb[6] - sa[6], sb[7] - sa[7]
        ia, ib = layer_of(za), layer_of(zb)
        if ia == ib or za == zb:
            L = lay[ia]
            L["time_s"] += dt_
            L["drift_m"][0] += dx_
            L["drift_m"][1] += dy_
            return
        hi_, lo_ = max(za, zb), min(za, zb)
        span = hi_ - lo_
        left = [dt_, dx_, dy_]
        for i in range(min(ia, ib), max(ia, ib) + 1):
            a_ = max(lo_, bounds[i] if i > 0 else -math.inf)
            b_ = min(hi_, bounds[i + 1] if i + 1 < len(bounds) else math.inf)
            if b_ <= a_:
                continue
            if i == max(ia, ib):
                part = left
            else:
                fr = (b_ - a_) / span
                part = [dt_ * fr, dx_ * fr, dy_ * fr]
            L = lay[i]
            L["time_s"] += part[0]
            L["drift_m"][0] += part[1]
            L["drift_m"][1] += part[2]
            if i != max(ia, ib):
                left = [left[0] - part[0], left[1] - part[1], left[2] - part[2]]

    last_event_t = t0
    traj = {"t_s": [t], "z_agl_m": [s[2] - elev], "x_m": [s[0]], "y_m": [s[1]], "vertical_m_s": [-s[5]]}
    every, steps = 1, 0
    rate_before: dict[str, float] = {}

    def deploy(d: dict, tt: float, ss: tuple):
        if d["id"] in open_ids:
            return
        info = sysm.state_info(ss)
        rate_before[d["id"]] = info["vertical_m_s"]
        open_ids.add(d["id"])
        sysm.cda_open += float(d["cda_m2"])
        deployments.append({"id": d["id"], "name": d.get("name"), "t_s": tt, "altitude_agl_m": ss[2] - elev, "x_m": ss[0], "y_m": ss[1],
                            "phase": "descent", **info})

    while t < t0 + t_max_s:
        z_agl = s[2] - elev
        fine = (not open_ids) or (t - last_event_t) < FINE_AFTER_S
        h = DT_FINE if fine else DT_CANOPY
        nxt = min((tt for tt, _ in sched), default=math.inf)
        if nxt - t < h:
            h = max(nxt - t, 0.0)
        s1 = sysm.rk4(s, h) if h > 0 else s
        # crossings inside the step: ground, wind-table levels, altitude triggers (descending), accelerometer zero
        targets: list[tuple[str, Any, Callable]] = []
        if s1[2] <= elev:
            targets.append(("ground", None, lambda q: q[2] - elev))
        for did, d in pending_alt.items():
            za = elev + float(d["altitude_m"])
            if s[2] > za >= s1[2]:
                targets.append(("altitude", did, (lambda za_: (lambda q: q[2] - za_))(za)))
        if pending_acc and s[8] > 0 >= s1[8]:
            targets.append(("accel", None, lambda q: q[8]))
        hit = None
        if targets and h > 0:
            best = None
            for kind, ref, f in targets:
                fr = _bisect(sysm, s, h, f) if f(s) > 0 else 0.0
                if best is None or fr < best[0]:
                    best = (fr, kind, ref)
            fr, kind, ref = best
            h = fr * h
            s1 = sysm.rk4(s, h)
            hit = (kind, ref)
        book(s, s1, h)
        t, s = t + h, s1
        steps += 1
        if steps % every == 0:
            traj["t_s"].append(t); traj["z_agl_m"].append(s[2] - elev); traj["x_m"].append(s[0]); traj["y_m"].append(s[1])
            traj["vertical_m_s"].append(-s[5])
            if len(traj["t_s"]) > TRACK_MAX:                # full: every second sample goes, and from here on only every second step is kept
                every *= 2
                for k in traj:
                    traj[k] = traj[k][::2]
        if hit and hit[0] == "ground":
            break
        if hit and hit[0] == "altitude":
            d = pending_alt.pop(hit[1])
            delay = float(d.get("delay_s") or 0.0)
            if delay > 0:
                sched.append((t + delay, d["id"]))
            else:
                deploy(d, t, s)
                last_event_t = t
        if hit and hit[0] == "accel":
            for did, d in list(pending_acc.items()):
                delay = float(d.get("delay_s") or 0.0)
                pending_acc.pop(did)
                if delay > 0:
                    sched.append((t + delay, did))
                else:
                    deploy(d, t, s)
                    last_event_t = t
        due = [x for x in sched if x[0] <= t + 1e-12]
        if due:
            sched = [x for x in sched if x[0] > t + 1e-12]
            for _, did in sorted(due):
                deploy(by_id[did], t, s)
            last_event_t = t
        if s[2] <= elev:
            break
    else:
        notes.append(f"no landing within {t_max_s:g} s of apogee")
    for did in list(pending_alt) + list(pending_acc) + [d for _, d in sched]:
        notes.append(f"{by_id[did].get('name') or did} did not deploy before landing")
    if traj["t_s"][-1] != t:                                # the last sample is the landing, whatever was thinned
        for k, v in (("t_s", t), ("z_agl_m", s[2] - elev), ("x_m", s[0]), ("y_m", s[1]), ("vertical_m_s", -s[5])):
            traj[k].append(v)
    info = sysm.state_info(s)
    T = t - t0
    return {"t_land_s": t, "descent_time_s": T,
            "landing": {"x_m": s[0], "y_m": s[1], "speed_m_s": info["speed_m_s"], "vertical_m_s": -s[5], "t_s": t},
            "wind_drift_m": [s[6], s[7]], "carry_m": [s[0] - float(start["x_m"]) - s[6], s[1] - float(start["y_m"]) - s[7]],
            "layers": lay, "deployments": deployments, "rate_before_m_s": rate_before, "notes": notes, "trajectory": traj,
            "v_est_land": s[8]}
