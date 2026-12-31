"""The gas in the bore of a solid motor at one instant of the burn: what burns, mesh and case (CFD-03, SOL-09; ADR-032 decisions 3 to 9).

What burns   the solved motor says it: chamber pressure and web at the instant, each segment's share of the gas (solid/bore.py) and its burning faces and port area (solid/burnback.py). The flow of all
             segments together is what the throat passes at that pressure, p At / c*.
Ports        round ones as they are; any other as a round port of the same area with the segment's own mass flow (ESTIMATE).
Chamber      closed ahead; gaps between the segments and at both ends are assumed (the motor has no such lengths) unless entered; burnt end faces have moved back by the web.
Nozzle       straight cones and a round throat, up to a little behind the throat, where the flow is supersonic and nothing from behind comes back.
Mesh         one block, columns at one x each, rows from the axis to the case; the grains are empty parts of it. Lengths in throat radii, the throat at x = 0."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np

from . import flow as F
from . import mesh as M
from .case import CaseError
from .gas import Gas, mach_of_area, static
from .post import Flow, _short, decode

HEAD, WALL, OUTLET, AXIS = 1, 2, 3, 4                         # boundary numbers; the burning faces follow
INSTANTS = {"start": "Start of the burn", "peak": "Highest pressure", "end": "End of the burn", "custom": "Own time"}
END_WEB = 0.97                                               # "end": this share of the web of the segment that burns out first
GAP, PLENUM = 0.03, 0.10                                     # assumed lengths over the grain's diameter: between two segments; ahead of the first and behind the last
EXIT_AREA = 1.7                                              # area ratio at which the mesh ends
CONE_BEHIND = math.radians(15)
CURVATURE = 1.5                                              # radius of the throat's wall ahead of it, in throat radii
ASPECT, ASPECT_NOZZLE = 2.5, 1.4                             # length of a cell over its height
SNAP = 0.6                                                   # two radii closer together than this many rows are one
MIN_ROWS = 6                                                 # across the narrowest port
SEGMENTS_MAX = 12
RHO_LAW = "p At / c*"


@dataclass
class Grain:
    """One segment at the instant (SI). flow: kg/s from the bore, the forward and the aft face; theta: its gas's total temperature over the nozzle's."""
    segment: int
    shape: str
    x0: float
    x1: float
    radius: float
    outer: float
    round: bool
    flow: dict[str, float]
    theta: float
    core_mach: float | None


@dataclass
class Port:
    grains: list[Grain]
    radius: float                                            # of the chamber
    head: float                                              # x of its closed end
    nozzle: float                                            # x where the convergent part begins
    throat_radius: float
    half_angle: float
    gas: Gas
    t_s: float
    instant: str
    mass_flow: float
    web: list[float]
    notes: list[str] = field(default_factory=list)
    gap_m: float = 0.0
    plenum_m: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        d = {k: getattr(self, k) for k in ("radius", "head", "nozzle", "throat_radius", "half_angle", "t_s", "instant", "mass_flow", "web", "notes", "gap_m", "plenum_m")}
        return {**d, "grains": [dict(vars(g)) for g in self.grains]}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any], gas: Gas) -> "Port":
        return cls(gas=gas, grains=[Grain(**g) for g in d["grains"]], **{k: d[k] for k in ("radius", "head", "nozzle", "throat_radius", "half_angle", "t_s", "instant", "mass_flow", "web", "notes", "gap_m", "plenum_m")})

    @property
    def left(self) -> float:
        """Where the gas begins: the closed end, or the face of a grain without a port."""
        g = self.grains[0] if self.grains else None
        return g.x1 if g and g.radius <= 0 else self.head


# ----------------------------------------------------------------------------- the motor at an instant

def _at(curves: Mapping[str, Any], key: str, t: float) -> float:
    v = np.asarray([math.nan if x is None else x for x in curves[key]], float)
    return float(np.interp(t, np.asarray(curves["t_s"], float), v))


def instants(values: Mapping[str, Any]) -> dict[str, float]:
    """The times (s) of the named instants of a solved motor, and the span an own time may lie in."""
    n, b = values["nominal"], values["by_segment"]
    start, last = float(n["t_ignition_s"]), float(n["t_web_burnout_s"])
    c = b["curves"]
    ends = []
    for row in b["segments"]:                                              # when each segment has burnt END_WEB of its web
        k, seg = row["propellant"], values["geometry"]["segments"][row["segment"] - 1]
        web = np.asarray(c["web_m"][k], float)
        want = END_WEB * min(float(seg["web_m"]), _web_ends(seg))
        ends.append(float(np.interp(want, web, np.asarray(c["t_s"], float))) if web[-1] >= want else last)
    last = max(start, min(last, max(ends)))
    end = min(max(min(ends), start), last)
    peak = min(max(float(n["peak_pressure_instant"]["t_s"]), start), last)
    return {"start": start, "peak": peak, "end": end, "from": start, "to": last}


def _web_ends(seg: Mapping[str, Any]) -> float:
    i = seg["inhibited"]
    n = int(not i["forward"]) + int(not i["aft"])
    return seg["length_m"] / n if n else math.inf


def _centre_open(polygons: list) -> bool:
    """Whether the axis lies in a port outline (even-odd rule)."""
    inside = False
    for poly in polygons:
        for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
            if (y0 > 0) != (y1 > 0) and 0 < x0 + (0 - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
    return inside


def _segments(inputs: Mapping[str, Any], values: Mapping[str, Any]) -> list[dict]:
    """The segments with their dimensions: the inputs' own, or in sizing mode those the sizing proposed."""
    from ..solid.module import Segment
    solved = values["geometry"]["segments"]
    if inputs.get("mode", "grain") == "grain" and len(inputs.get("segments") or []) == len(solved):
        return [Segment.model_validate(s).geometry() for s in inputs["segments"]]
    out = []
    for s in solved:
        d = {k: s[k] for k in ("shape", "outer_diameter_m", "length_m", "inhibited")}
        d["core_diameter_m"] = 2 * math.sqrt(s["port_area_initial_m2"] / math.pi)
        out.append(d)
    return out


def motor_at(inputs: Mapping[str, Any], values: Mapping[str, Any], instant: str, t_s: float | None = None, gap_m: float | None = None, molar_mass: float | None = None) -> Port:
    """The solved motor at an instant; CaseError with the reason when its port has no round flow."""
    from ..solid import burnback
    if not values.get("by_segment"):
        raise CaseError("OLD_SOLID_RESULT", "this motor's result has no share of each segment", why="it was made by an older version", fix="simulate the motor again", field="geometry_source")
    times = instants(values)
    t = times[instant] if instant != "custom" else float(t_s if t_s is not None else times["peak"])
    if not times["from"] - 1e-9 <= t <= times["to"] + 1e-9:
        raise CaseError("TIME_OUTSIDE_BURN", f"{t:.4g} s is not in the burn", why=f"the flow in the port is worked out from the end of ignition, {times['from']:.4g} s, to shortly before the last web has burnt, {times['to']:.4g} s", fix="enter a time between the two", field="t_burn_s")
    segs, b, n = _segments(inputs, values), values["by_segment"], values["nominal"]
    if len(segs) > SEGMENTS_MAX:
        raise CaseError("TOO_MANY_SEGMENTS", f"{len(segs)} segments are more than the {SEGMENTS_MAX} the port's mesh takes", fix="join equal segments", field="geometry_source")
    for k, s in enumerate(segs, 1):
        if s["shape"] == "rod_tube" or (s["shape"] == "custom" and not _centre_open(s["polygons"])):
            raise CaseError("PORT_NOT_ROUND", f"segment {k} has propellant on the motor's axis", why="the flow is worked out round the axis, which has to lie in the port", fix="the core flow curves of the Port flow tab hold for every grain", field="geometry_source")
    c, props = b["curves"], b["propellants"]
    pc = _at(n["curves"], "pc_Pa", t)
    of = [row["propellant"] for row in b["segments"]]
    share = np.array([np.interp(t, c["t_s"], np.asarray(r, float)) for r in c["share"]])
    share = np.maximum(share, 0) / max(share.sum(), 1e-300)
    thermo = [(p.get("thermo") or values["thermo"], float(p.get("combustion_efficiency") or 1.0) if len(props) > 1 else None) for p in props]
    cs = np.array([float(th["cstar_m_s"]) * e if e is not None else float(n["cstar_effective_m_s"]) for th, e in thermo])
    y = np.array([share[[k == j for k in of]].sum() for j in range(len(props))])
    cstar = math.sqrt(float((y * cs ** 2).sum()))
    gamma = float((y * np.array([th["gamma"] for th, _ in thermo])).sum())
    mass = molar_mass or float((y * np.array([th["M_kg_mol"] for th, _ in thermo])).sum())
    area = _at(n["curves"], "throat_area_m2", t) if "throat_area_m2" in n["curves"] else math.pi / 4 * values["nozzle"]["throat_diameter_m"] ** 2
    total = pc * area / cstar
    webs = [float(np.interp(t, c["t_s"], np.asarray(w, float))) for w in c["web_m"]]
    size = float((values.get("geometry") or {}).get("map_size") or 512)
    outer = max(s["outer_diameter_m"] for s in segs)
    gap, plenum = GAP * outer if gap_m is None else gap_m, PLENUM * outer
    grains, at, notes, other = [], plenum, [], []
    for k, s in enumerate(segs):
        tab = burnback.segment_table(s, map_size=int(size), n_levels=int((values.get("geometry") or {}).get("web_steps") or 500))
        w, L, inh = min(webs[of[k]], tab.web_burnout), s["length_m"], tab.seg["inhibited"]
        burnt_out = webs[of[k]] >= tab.web_burnout * (1 - 1e-6) or tab.length(w) <= 0
        x0, x1 = at + (0 if inh["forward"] else w), at + L - (0 if inh["aft"] else w)
        at += L + gap
        if burnt_out:
            continue
        end_burner = tab.cs.path == "end-face"
        ap = 0.0 if end_burner else float(tab.port_area(w))
        faces = {"bore": 0.0 if end_burner or not tab.port_burns else float(tab.perimeter(w) * tab.length(w)), "fore": 0.0 if inh["forward"] else float(tab.cs.grain_area - ap), "aft": 0.0 if inh["aft"] else float(tab.cs.grain_area - ap)}
        whole = sum(faces.values())
        core = c["core_mach"][k]
        j = int(np.argmin(np.abs(np.asarray(c["t_s"], float) - t)))
        round_ = s["shape"] in ("bates", "tubular", "end_burner")
        if not round_:
            other.append(k + 1)
        known = [(a, m) for a, m in zip(c["t_s"], core) if m is not None]
        grains.append(Grain(k + 1, s["shape"], x0, x1, math.sqrt(ap / math.pi), 0.5 * s["outer_diameter_m"], round_, {f: total * share[k] * a / whole if whole > 0 else 0.0 for f, a in faces.items()},
                            float((cs[of[k]] / cstar) ** 2), float(np.interp(t, *zip(*known))) if known and core[j] is not None else None))
        if end_burner and k == 0 and not inh["forward"]:
            raise CaseError("END_BURNER_BURNS_AHEAD", "the end burner also burns on its forward face", why="gas made there could not reach the nozzle", fix="inhibit the forward face", field="geometry_source")
    if other:
        notes.append(f"Segment {', '.join(map(str, other))}: the port is not round. It is replaced by a round port of the same area with the segment's own gas flow: the mean flow along the port holds, the flow in slots and corners is not shown (estimate).")
    if gap_m is None:
        notes.append(f"The motor has no lengths for the space round the grains. Assumed: {gap * 1000:.3g} mm between two segments, {plenum * 1000:.3g} mm at both ends.")
    lost = sum(g.flow["bore"] + g.flow["fore"] + g.flow["aft"] for g in grains)
    if not grains or lost <= 0:
        raise CaseError("NOTHING_BURNS", "no segment burns at this time", fix="take an earlier time", field="t_burn_s")
    if lost < total * (1 - 1e-9):                                          # a segment that has just burnt out: the others carry the flow
        for g in grains:
            g.flow = {f: v * total / lost for f, v in g.flow.items()}
    if len(grains) > 1 and any(g.radius <= 0 for g in grains[1:]):
        raise CaseError("END_BURNER_POSITION", "an end burner behind another segment has no way for the gas", field="geometry_source")
    nz = values["nozzle"]
    return Port(grains, 0.5 * outer, 0.0, at - gap + plenum, math.sqrt(area / math.pi), float(nz["half_angle_rad"]), Gas(gamma, pc, cstar, mass), t, instant, total, webs, notes, gap, plenum)


# ----------------------------------------------------------------------------- mesh

def _nozzle_wall(rc: float) -> tuple[np.ndarray, np.ndarray]:
    """The wall from the chamber to the end of the mesh in throat radii, the throat at x = 0."""
    from ..nozzle import contour
    c = contour.build({"type": "conical", "throat_diameter_m": 2.0, "exit_diameter_m": 2 * math.sqrt(EXIT_AREA), "half_angle_rad": CONE_BEHIND, "upstream_radius_ratio": CURVATURE, "inlet_diameter_m": 2 * rc})
    x, i = np.unique(np.asarray(c.x, float), return_index=True)
    return x, np.asarray(c.r, float)[i]


def port_mesh(p: Port, cells: int) -> M.Mesh:
    """About `cells` cells of gas in the chamber and the nozzle."""
    rt = p.throat_radius
    R = p.radius / rt
    xn, rn = _nozzle_wall(max(R, 1.05))
    shift = p.nozzle / rt - xn[0]                                          # throat at 0
    R = max(R, 1.05)

    def put(x):
        return x / rt - shift
    left = put(p.left)
    grains = [g for g in p.grains if g.radius > 0]
    stops = [left, *(put(x) for g in grains for x in (g.x0, g.x1)), float(xn[0]), float(xn[-1])]
    radii = [min(g.radius / rt, R) for g in grains]

    def plan(nj: float):
        h = R / nj
        levels = [0.0]                                                     # rows end on the ports' radii
        for r in sorted(set(radii)):
            if r - levels[-1] >= max(SNAP * h, 1e-9) and R - r >= SNAP * h:
                levels.append(r)
        levels.append(R)
        small = min([r for r in levels[1:]] or [R])
        fine = min(h, small / MIN_ROWS)
        rows = [0.0]
        for a, b in zip(levels, levels[1:]):
            n = max(1, round((b - a) / (fine if b <= small + 1e-12 else h)))
            rows += (a + (b - a) * (np.arange(1, n + 1) / n)).tolist()
        xs = [stops[0]]
        for k, (a, b) in enumerate(zip(stops, stops[1:])):
            if b - a <= 1e-9:
                continue
            if k == len(stops) - 2:                                        # the nozzle, as in nozzle_mesh
                def size(t):
                    return np.minimum(np.interp(t, xn, rn), 1.0 + 0.6 * np.abs(t))
                n = max(12, round(M._weight(a, b, size) * nj / ASPECT_NOZZLE))
                xs += M._march(a, b, n, size)[1:].tolist()
                continue
            long = ASPECT * h
            n = max(3, round((b - a) / long))
            if (b - a) / n > 0.6 * long:                                   # shorter cells at both ends of a long piece
                small_x = 0.35 * long

                def size(t, a=a, b=b):
                    return np.minimum(long, small_x + 0.3 * np.minimum(t - a, b - t))
                n = max(3, round(M._weight(a, b, size)))
                xs += M._march(a, b, n, size)[1:].tolist()
            else:
                xs += np.linspace(a, b, n + 1)[1:].tolist()
        return np.array(rows) / R, np.array(xs)

    def blanks(rows, xs):
        yc, xc = 0.5 * (rows[1:] + rows[:-1]) * R, 0.5 * (xs[1:] + xs[:-1])
        out = np.zeros((len(yc), len(xc)), bool)
        for g, r in zip(grains, radii):
            top = float(rows[int(np.argmin(np.abs(rows * R - r)))]) * R
            out |= (yc[:, None] > top) & (xc > put(g.x0)) & (xc < put(g.x1))
        return out

    def total(nj):
        rows, xs = plan(nj)
        return blanks(rows, xs).size - int(blanks(rows, xs).sum())
    lo, hi = 6, 1200
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if total(mid) <= cells else (lo, mid)
    nj = lo if abs(total(lo) - cells) <= abs(total(hi) - cells) else hi
    rows, xs = plan(nj)
    wall = np.where(xs <= xn[0] + 1e-9, R, np.interp(xs, xn, rn))
    blocks = []
    for g, r in zip(grains, radii):
        j = int(np.argmin(np.abs(rows * R - r)))
        ia, ib = (int(np.argmin(np.abs(xs - put(v)))) for v in (g.x0, g.x1))
        blocks.append([ia, ib, j])
    return from_spec({"kind": "port", "x": xs.tolist(), "wall": wall.tolist(), "rows": rows.tolist(), "blocks": blocks, "throat_radius_m": rt})


def from_spec(spec: dict) -> M.Mesh:
    x, w, s = (np.asarray(spec[k], float) for k in ("x", "wall", "rows"))
    y = np.outer(s, w)
    blank = np.zeros((len(s) - 1, len(x) - 1), bool)
    for ia, ib, j in spec["blocks"]:
        blank[j:, ia:ib] = True
    return M.Mesh(np.broadcast_to(x, y.shape).copy(), y, blank, True, None, None, spec)


# ----------------------------------------------------------------------------- case

CFL = 0.65                                                   # slow gas everywhere: a longer step than the nozzle's stays stable (0.75 does not)


def on_mesh(m: M.Mesh, p: Port, *, name: str = "") -> F.Case:
    """The case: every burning face with the mass flow per area that gives its segment's own flow on this mesh."""
    g, gas, rt = p.gas.gamma, p.gas, p.throat_radius
    nj, ni = m.shape
    I, J = M.codes(m.blank, imin=HEAD, imax=OUTLET, jmin=AXIS, jmax=WALL, up=WALL, right=WALL)
    geo = M.geometry(m)
    unit = 2 * math.pi * gas.rho0 * gas.velocity * rt * rt                 # kg/s per unit of flow per radian
    zero = (0.0,) * 4
    slots = [(F.SLIP, zero), (F.SLIP, zero), (F.EXTRAP, zero), (F.SLIP, zero)]
    given = 0.0

    def burn(codes, at, size, flow, theta, sign):
        nonlocal given
        if flow <= 0:
            return
        area = float(size[at].sum())
        prm = (float(np.float32(flow / unit / area)), float(np.float32(theta)), 0.0, 0.0)
        key = (F.INJECT, prm)
        if key not in slots:
            slots.append(key)
        codes[at] = sign * (slots.index(key) + 1)
        given += prm[0] * area
    blocks = iter(m.spec["blocks"])
    for q in p.grains:
        if q.radius <= 0:                                                  # a grain without a port: the left end of the mesh
            burn(I, np.s_[:, 0], geo["SI"], q.flow["aft"], q.theta, -1)
            continue
        ia, ib, j = next(blocks)
        flow = dict(q.flow)
        if j >= nj:                                                        # burnt to the case: everything through the outer wall
            burn(J, np.s_[nj, ia:ib], geo["SJ"], sum(flow.values()), q.theta, 1)
            continue
        burn(J, np.s_[j, ia:ib], geo["SJ"], flow["bore"], q.theta, 1)
        burn(I, np.s_[j:, ia], geo["SI"], flow["fore"], q.theta, 1)
        burn(I, np.s_[j:, ib], geo["SI"], flow["aft"], q.theta, -1)
    if len(slots) > F.SLOTS:
        raise CaseError("TOO_MANY_FACES", "the grain has more different burning faces than the solver takes", fix="join equal segments", field="geometry_source")
    eps = float(m.spec["wall"][-1]) ** 2
    scale = {"length_m": rt, "pressure_Pa": gas.p0_Pa, "density_kg_m3": gas.rho0, "velocity_m_s": gas.velocity, "temperature_K": gas.t0_K, "time_s": rt / gas.velocity}
    meta = {"scale": scale, "ambient_p": 0.0, "ambient_rho": 0.0, "exit_radius": math.sqrt(eps), "exit_mach_1d": float(mach_of_area(eps, g, True)), "domain": "port", "pe_over_pa_1d": None, "throat_reynolds": gas.throat_reynolds(rt), "mass_in": given}
    c = F.Case(m, g, slots, I, J, first_flow(m, geo, slots, I, J, g), cfl=CFL, name=name or f"Port flow at {p.t_s:.3g} s", watch="port", meta=meta)
    c.meta["level"] = {"every": wave_period(c), "part": 0.9, "most": 0.03, "least": 2e-4}
    return c


def wave_period(c: F.Case) -> int:
    """Iterations in which sound runs through the chamber and back, to the next hundred: the outflow is averaged over it before the pressure's level is corrected."""
    s = F.Solver(c)
    a = np.sqrt(c.gamma * F.primitive(s.U, c.gamma)[0, :, 3] / s.U[0, :, 0])
    x = c.mesh.x[0]
    n = 2 * float((np.diff(x) / (a * s.local_dt(s.U)[0]))[x[1:] <= 0].sum())
    return max(500, 100 * math.ceil(n / 100))


def first_flow(m: M.Mesh, geo: dict, slots: list, I: np.ndarray, J: np.ndarray, g: float) -> np.ndarray:
    """One-dimensional flow with what the walls ahead of each column have made; across a port the profile of gas from its wall (Culick), so that little is left to settle."""
    from .mesh import CLOSED
    nj, ni = m.shape

    def made(code, size, axis):
        k = np.abs(code)
        flux = np.array([0.0] + [q[0] if kind == F.INJECT else 0.0 for kind, q in slots])
        return np.where((code != 0) & (code != CLOSED), flux[np.minimum(k, len(slots))], 0.0) * size
    mj, mi = made(J, geo["SJ"], 0).sum(axis=0), made(I, geo["SI"], 1).sum(axis=0)
    until = np.cumsum(mj + mi[:-1])                                        # through the right side of a column
    flow = until - 0.5 * mj
    here = ~m.blank
    yhi = np.where(here, m.y[1:, :-1] + m.y[1:, 1:], 0).max(axis=0) / 2    # the port's radius in each column
    area = 0.5 * yhi ** 2                                                  # per radian
    x = 0.5 * (m.x[0, 1:] + m.x[0, :-1])
    star = area / 0.5
    total = max(until[-1], 1e-30)
    choke = math.sqrt(g) * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1)))
    eps = np.where(x < 0, star * total / np.maximum(flow, 1e-12 * total), star)
    mach = mach_of_area(np.maximum(eps, 1.0), g, x > 0)
    pr, rho, q = static(mach, g)
    lift = total / (0.5 * choke)                                           # what the throat needs above the motor's own pressure
    r = np.clip(geo["cy"] / yhi, 0, 1)
    fed = np.clip(mj / np.maximum(until, 1e-30) * 8, 0, 1)                 # Culick's profile where the port itself burns
    shape = 1 + fed * (0.5 * math.pi * np.cos(0.5 * math.pi * r * r) - 1)
    wall = np.asarray(m.spec["wall"])
    slope = np.where(x > m.spec["x"][0], np.diff(wall) / np.diff(m.x[0]), 0.0)
    open_ = yhi > 0.999 * 0.5 * (wall[1:] + wall[:-1])
    u = q * shape
    vw = np.where(mj > 0, mj / np.maximum(np.diff(m.x[0]) * yhi, 1e-30), 0.0) / np.maximum(rho, 1e-6)
    v = np.where(open_, u * r * slope, 0.0) - vw * np.sin(0.5 * math.pi * r * r) / np.maximum(r, 0.05)
    return F.conserved(np.broadcast_to(rho * lift, u.shape), u, v, np.broadcast_to(pr * lift, u.shape), g)


# ----------------------------------------------------------------------------- the level of the pressure

class Level:
    """The factor on every state that brings a port's pressure to where the throat passes what the walls make. The chamber would find that level itself, over a hundred thousand iterations; in a steady
    flow the factor is 1, so the answer is the one of the equations (ADR-032 decision 20). The page's solver.js has the same."""

    def __init__(self, every: int, part: float, most: float, least: float):
        self.every, self.part, self.most, self.least, self.sum, self.n = every, part, most, least, 0.0, 0

    def add(self, iteration: int, mass_in: float, mass_out: float) -> float:
        """After every sample; 0 when nothing is to be done."""
        if iteration < 100:
            return 0.0
        self.sum += mass_out / mass_in
        self.n += 1
        if iteration % self.every:
            return 0.0
        mean, self.sum, self.n = self.sum / self.n, 0.0, 0
        return 1 + max(-self.most, min(self.most, self.part * (1 / mean - 1))) if mean > 0 and abs(1 / mean - 1) > self.least else 0.0


# ----------------------------------------------------------------------------- what the finished flow says

class PortFlow(Flow):
    """A port's flow: lines from the burning wall, mean flow along the port, forces on the parts, comparison with the motor's one-dimensional core flow (SOL-15)."""
    port: Port

    @classmethod
    def of(cls, values: dict) -> "PortFlow":
        g, m = values["gas"], from_spec(values["mesh"]["spec"])
        gas = Gas(g["gamma"], g["p0_Pa"], g["cstar_m_s"], g["molar_mass_kg_mol"])
        p = Port.from_dict(values["port"]["state"], gas)
        out = cls(on_mesh(m, p), decode(values["field"], ~m.blank), gas)
        out.port = p
        return out

    @property
    def reference_q(self) -> float:
        """Dynamic pressure of the one-dimensional flow in the throat, over the chamber pressure."""
        p, rho, q = static(1.0, self.case.gamma)
        return 0.5 * rho * q * q

    @property
    def unit_flow(self) -> float:
        s = self.scale
        return 2 * math.pi * s["density_kg_m3"] * s["velocity_m_s"] * s["length_m"] ** 2

    def streamlines(self, count: int = 12) -> list[list[list[float]]]:
        """Lines at equal steps of the mass flow: each begins at the wall where that much gas has been made."""
        total = float(self.fluxes[0][:, -1, 0].sum())
        return self.lines_of_flow([total * (k + 0.5) / count for k in range(count)])

    def section(self, i: int, rows: int | None = None) -> dict[str, float]:
        """Mean flow through column line i (up to a row): Mach number from the mass flow with the mean density and pressure over the area."""
        geo, W = self.geo, self.W
        k = max(i - 1, 0)
        here = self.there[:, k].copy()
        if rows is not None:
            here[rows:] = False
        A = geo["SI"][:, i] * here
        m = float(self.fluxes[0][:, i, 0][here].sum())
        rho, p = (float((W[:, k, q] * A).sum() / A.sum()) for q in (0, 3))
        u = m / (rho * float(A.sum()))
        return {"mach": u * math.sqrt(rho / (self.case.gamma * p)), "pressure_Pa": p * self.scale["pressure_Pa"], "velocity_m_s": u * self.scale["velocity_m_s"], "mdot_kg_s": m * self.unit_flow}

    def core(self) -> list[dict[str, Any]]:
        """At the aft end of every port the mean Mach number, and the one-dimensional one of SOL-15's relation for the same gas. SOL-15's own number counts the gas of the segment's aft face too."""
        from ..solid.bore import core_mach
        blocks, out = iter(self.case.mesh.spec["blocks"]), []
        L, g = self.scale["length_m"], self.case.gamma
        for q in self.port.grains:
            if q.radius <= 0:
                continue
            _, ib, j = next(blocks)
            s = self.section(ib, j)
            area = math.pi * (float(self.case.mesh.y[j, ib]) * L) ** 2
            theta = self._theta_through(ib, j)
            ratio = self.gas.p0_Pa * area / (self.gas.cstar_m_s * math.sqrt(theta) * max(s["mdot_kg_s"], 1e-30))
            out.append({"segment": q.segment, "x_m": float(self.case.mesh.x[0, ib]) * L, "port_radius_m": q.radius, "round": q.round, **s, "mach_1d": float(core_mach(ratio, g)), "mach_sol15": q.core_mach})
        return out

    def _theta_through(self, i: int, rows: int) -> float:
        """Mean total temperature of the gas that passes a column line, over the nozzle's."""
        F_ = self.fluxes[0][:rows, i]
        g = self.case.gamma
        return float(F_[:, 3].sum() / F_[:, 0].sum() * (g - 1) / g)

    def along(self) -> dict[str, list[float]]:
        """Mean flow from the head end to the throat, against x."""
        x = self.case.mesh.x[0]
        rows = [(float(x[i] * self.scale["length_m"]), self.section(i)) for i in range(1, len(x))]
        return {"x_m": _short([a for a, _ in rows]), **{k: _short([b[k] for _, b in rows]) for k in ("mach", "pressure_Pa", "mdot_kg_s")}}

    def total_pressure_ahead_of_nozzle(self) -> float:
        """Mass average of the total pressure in the last column of the chamber, Pa."""
        g = self.case.gamma
        x = np.asarray(self.case.mesh.spec["x"])
        i = max(1, int(np.argmin(np.abs(x - (self.port.nozzle / self.port.throat_radius + self._shift())))))
        W, m = self.W[:, i - 1], np.maximum(self.fluxes[0][:, i, 0], 0)
        m2 = (W[:, 1] ** 2 + W[:, 2] ** 2) * W[:, 0] / (g * W[:, 3])
        return float((W[:, 3] * (1 + 0.5 * (g - 1) * m2) ** (g / (g - 1)) * m).sum() / m.sum() * self.scale["pressure_Pa"])

    def _shift(self) -> float:
        """What is added to x over the throat radius of the motor to get the mesh's x."""
        w = np.asarray(self.case.mesh.spec["wall"])
        x = np.asarray(self.case.mesh.spec["x"])
        first = int(np.nonzero(w < w[0] * (1 - 1e-9))[0][0]) - 1
        return float(x[first]) - self.port.nozzle / self.port.throat_radius

    def lines(self) -> dict[str, Any]:
        """Pressure and Mach number on the axis and along the port's wall (the highest row of gas above the axis)."""
        geo, L = self.geo, self.scale["length_m"]
        top = np.argmax(np.concatenate([self.case.mesh.blank, np.ones((1, self.there.shape[1]), bool)]), axis=0) - 1
        i = np.arange(self.there.shape[1])
        out = {}
        for k, j in (("axis", 0 * i), ("wall", top)):
            W = self.W[j, i]
            out[k] = {"x_m": _short(geo["cx"][j, i] * L), "r_m": _short(geo["cy"][j, i] * L), "p_Pa": _short(W[:, 3] * self.scale["pressure_Pa"]), "mach": _short(np.sqrt((W[:, 1] ** 2 + W[:, 2] ** 2) * W[:, 0] / (self.case.gamma * W[:, 3])))}
        return out

    def forces(self) -> dict[str, Any]:
        """Axial force of the gas on every part, forwards positive (CFD-10)."""
        c, m, s = self.case, self.case.mesh, self.scale
        FI, FJ = self.fluxes[:2]
        unit = 2 * math.pi * s["pressure_Pa"] * s["length_m"] ** 2
        push_i, push_j = np.where((c.I < 0), FI[..., 1], np.where((c.I > 0) & (c.I != M.CLOSED), -FI[..., 1], 0.0)), np.where((c.J > 0) & (c.J != M.CLOSED), -FJ[..., 1], 0.0)
        xc = 0.5 * (m.x[0, 1:] + m.x[0, :-1])
        inside = push_i[:, 1:-1]
        rows = [("head", "Closed end of the chamber" if self.port.grains[0].radius > 0 else "Burning face of the end burner", push_i[:, 0].sum()), ("forward_faces", "Forward faces of the grains", inside[inside < 0].sum()),
                ("aft_faces", "Aft faces of the grains", inside[inside > 0].sum()), ("convergent", "Convergent part of the nozzle", push_j[:, xc < 0].sum()), ("divergent", "Divergent part up to the end of the mesh", push_j[:, xc >= 0].sum())]
        table = [{"id": k, "part": t, "axial_N": float(v * unit)} for k, t, v in rows]
        out = float(FI[:, -1, 1].sum() * unit)
        total = sum(r["axial_N"] for r in table)
        return {"rows": [*table, {"id": "total", "part": "Sum", "axial_N": total}], "leaving_N": out, "balance": total / out - 1}

    def outlines(self) -> list[dict[str, Any]]:
        """What the page draws round the gas: the case with the nozzle, and the grains, in metres."""
        m, L = self.case.mesh, self.scale["length_m"]
        return port_outlines(m, L)


def port_outlines(m: M.Mesh, L: float) -> list[dict[str, Any]]:
    x, w, rows = (np.asarray(m.spec[k]) for k in ("x", "wall", "rows"))
    wall = [[float(x[0] * L), 0.0], *([float(a * L), float(b * L)] for a, b in zip(x, w))]
    out = [{"kind": "wall", "points": wall}]
    for ia, ib, j in m.spec["blocks"]:
        r0, r1 = float(rows[j] * w[ia] * L), float(w[ia] * L)
        if r1 > r0:
            out.append({"kind": "grain", "points": [[float(x[ia] * L), r0], [float(x[ib] * L), r0], [float(x[ib] * L), r1], [float(x[ia] * L), r1]]})
    return out


def results(f: PortFlow) -> dict[str, Any]:
    """The numbers beside the picture."""
    p, s, c = f.port, f.scale, f.case
    out_flow = float(f.fluxes[0][:, -1, 0].sum())
    forces, core = f.forces(), f.core()
    end = f.section(c.mesh.shape[1])
    made = c.meta["mass_in"]
    pt = f.total_pressure_ahead_of_nozzle()
    return {
        "port": {"state": p.as_dict(), "instant": p.instant, "t_s": p.t_s, "motor_pressure_Pa": f.gas.p0_Pa, "motor_mdot_kg_s": p.mass_flow, "mdot_kg_s": out_flow * f.unit_flow, "head_pressure_Pa": float(f.W[0, 0, 3] * s["pressure_Pa"]),
                 "nozzle_total_pressure_Pa": pt, "throat_curvature": CURVATURE, "core": core, "along": f.along(), "notes": p.notes, "estimate": not all(g.round for g in p.grains)},
        "exit": {"mdot_kg_s": out_flow * f.unit_flow, "mdot_in_kg_s": made * f.unit_flow, "mach": end["mach"]}, "forces": forces, "lines": f.lines(), "ranges": f.ranges(),
        "balance": {"mass": out_flow / made - 1, "force": forces["balance"], "steady": True},
        "compare": [{"id": "mdot_kg_s", "label": "Mass flow", "unit": "kg/s", "flow": out_flow * f.unit_flow, "one_dimensional": p.mass_flow, "difference": out_flow * f.unit_flow / p.mass_flow - 1},
                    {"id": "nozzle_total_pressure_Pa", "label": "Total pressure ahead of the nozzle", "unit": "Pa", "flow": pt, "one_dimensional": f.gas.p0_Pa, "difference": pt / f.gas.p0_Pa - 1},
                    *({"id": f"core_mach_{r['segment']}", "label": f"Mach number at the aft end of segment {r['segment']}", "unit": "", "flow": r["mach"], "one_dimensional": r["mach_1d"], "difference": r["mach"] / r["mach_1d"] - 1} for r in core)],
    }
