"""OPT-05 (T30, ADR-033): derivatives of the results that an iteration finds.

A root found by halving an interval, or an adaptive ODE solver's answer, depends on the inputs through the equation it solves, not
through the steps it took. These rules keep the production value and give it the derivative of that equation:

  roots of a step (rail exit, apogee, deployment, landing)   implicit function theorem, dx/dp = -(dg/dp) / (dg/dx)
  scipy.integrate.solve_ivp (ignition of a solid motor)      the production solver finds the values; the linear equation of the
                                                             derivatives is integrated along them (RK4 between its steps)
  thermochemistry (NASA CEA or its table)                    central differences in pressure, area ratio and mixture ratio
  burnback by fast marching (star, finocyl...)               central differences of the section's tables in its dimensions
  a curve stored with 7 digits                               the derivative of the unrounded number
  a burn-rate law in pressure ranges (Nakka's KNSB, KNDX)    the rate jumps from one range to the next; as an input moves, so does the
                                                             moment of the jump, which the march in web steps only shows as one step
                                                             more or less. The jump's movement is added (`patch_burnrate`)

The last three are not exact; `NOTES` names them, and a result whose derivative used one says so.
"""

from __future__ import annotations

import copy
import types
from typing import Any

import numpy as np

from .dual import Dual, DualArray, value

ODE_SUBSTEPS = 4
THERMO_STEP = 1e-3
NO_DELAY_S = 1e-9
SECTION_STEP = 2e-3
NOTES = {
    "thermo": "thermochemistry differentiated by central differences (step 0.1 %)",
    "section": "burnback of a star or finocyl type section differentiated by central differences of its fast-marching map (step 0.2 %): approximate",
}


# ----------------------------------------------------------------------------- roots

def _root(kit, g, th: float, slope: Any) -> Any:
    """The root th (a float, from the production search) of g, with the derivative of the equation."""
    s = value(slope)
    return kit.implicit(g, th, s) if s != 0.0 else th


def patch_fast3dof(world, m) -> None:
    kit = world.kit
    root0, peak0 = m._hermite_root, m._hermite_peak

    def root(p0, d0, p1, d1, h, target):
        th = root0(*[value(x) for x in (p0, d0, p1, d1, h, target)])
        a = th ** 3
        b = th ** 2
        g = (2 * a - 3 * b + 1) * p0 + (a - 2 * b + th) * h * d0 + (3 * b - 2 * a) * p1 + (a - b) * h * d1 - target
        return _root(kit, g, th, (6 * b - 6 * th) * p0 + (3 * b - 4 * th + 1) * h * d0 + (6 * th - 6 * b) * p1 + (3 * b - 2 * th) * h * d1)

    def peak(p0, d0, p1, d1, h):
        th = peak0(*[value(x) for x in (p0, d0, p1, d1, h)])
        b = th ** 2
        g = (6 * b - 6 * th) * p0 + (3 * b - 4 * th + 1) * h * d0 + (6 * th - 6 * b) * p1 + (3 * b - 2 * th) * h * d1
        return _root(kit, g, th, (12 * th - 6) * p0 + (6 * th - 4) * h * d0 + (6 - 12 * th) * p1 + (6 * th - 2) * h * d1)
    m._hermite_root, m._hermite_peak = root, peak


def patch_events(world, m) -> None:
    kit, bisect0 = world.kit, m._bisect

    def bisect(sysm, s, h, f):
        th = float(value(bisect0(sysm, s, h, f)))

        def g(x):
            return f(sysm.rk4(s, x * h))
        return _root(kit, g(th), th, kit.slope(g, th))
    m._bisect = bisect
    descend0 = m.descend

    def descend(start, mass_kg, devices, *a, **kw):
        """A device whose delay stands on 0 s opens at its trigger, in the same step; with the smallest delay it opens in a step of its
        own, which knows what a longer delay does. The values are the production's, the derivatives those of the smallest delay."""
        res = descend0(start, mass_kg, devices, *a, **kw)
        if not any(kit.moves(d.get("delay_s")) and value(d["delay_s"]) == 0.0 for d in devices):
            return res
        later = [dict(d, delay_s=kit.rebase(d["delay_s"], NO_DELAY_S)) if kit.moves(d.get("delay_s")) and value(d["delay_s"]) == 0.0 else d for d in devices]
        return _values_of(kit, descend0(start, mass_kg, later, *a, **kw), res)
    m.descend = descend


def _values_of(kit, x, ref):
    """x with ref's values, where both have the same shape."""
    if isinstance(x, dict) and isinstance(ref, dict):
        return {k: _values_of(kit, x[k], v) if k in x else v for k, v in ref.items()}
    if isinstance(x, (list, tuple)) and isinstance(ref, (list, tuple)) and len(x) == len(ref):
        return type(ref)(_values_of(kit, a, b) for a, b in zip(x, ref))
    if type(x) is kit.S:
        return kit.rebase(x, float(value(ref))) if isinstance(value(ref), (int, float)) else ref
    return ref


# ----------------------------------------------------------------------------- adaptive ODE solver

def integrate_shim(world) -> types.SimpleNamespace:
    """scipy.integrate for the twin: `solve_ivp` as the solid motor's ignition calls it (one terminal event)."""
    import scipy.integrate as si
    kit = world.kit

    def solve_ivp(fun, t_span, y0, method="RK45", events=None, **kw):
        t_span = tuple(value(t) for t in t_span)
        y_start = list(y0.tolist() if hasattr(y0, "tolist") else y0)

        def plain(t, y):
            return [value(v) for v in fun(t, [float(v) for v in y])]
        ev = None
        if events is not None:
            def ev(t, y):
                return value(events(t, [float(v) for v in y]))
            ev.terminal, ev.direction = getattr(events, "terminal", False), getattr(events, "direction", 0.0)
        sol = si.solve_ivp(plain, t_span, [value(v) for v in y_start], method=method, events=ev, **kw)
        try:
            return tangents(fun, t_span, y_start, events, sol)
        finally:
            if getattr(world, "after_ivp", None):
                world.after_ivp()

    def tangents(fun, t_span, y_start, events, sol):
        if not sol.success or not kit.moving(fun(t_span[0], y_start), y_start):
            return sol
        ends = [float(t) for t in sol.t]
        states = [y_start]
        for i in range(1, len(ends)):
            y = _carry(fun, ends[i - 1], states[-1], ends[i] - ends[i - 1])
            states.append([kit.rebase(v, float(p)) for v, p in zip(y, sol.y[:, i])])
        out = types.SimpleNamespace(success=sol.success, status=sol.status, message=sol.message, nfev=sol.nfev, t=sol.t,
                                    y=kit.A.of([list(row) for row in zip(*states)]), t_events=sol.t_events, y_events=sol.y_events)
        if events is not None and sol.t_events[0].size:
            te, ye = float(sol.t_events[0][0]), [float(v) for v in sol.y_events[0][0]]
            i = max(k for k, t in enumerate(ends) if t <= te)
            y = [kit.rebase(v, p) for v, p in zip(_carry(fun, ends[i], states[i], te - ends[i]), ye)] if te > ends[i] else states[i]
            rate = [value(v) for v in fun(te, ye)]
            slope = kit.slope(lambda x: events(te, [p + (x - te) * r for p, r in zip(ye, rate)]), te)
            t_ev = _root(kit, events(te, y), te, slope)
            shift = t_ev - te                                                # no value, only the derivative of the event's time
            out.t_events = [kit.A.of([t_ev])]
            there = [v + shift * r for v, r in zip(y, rate)]
            out.y_events = [kit.A.of([there])]
            if ends[-1] == te:                                               # a terminal event ends the solution: its last node is the event and moves with it
                out.t = kit.A.of([*ends[:-1], t_ev])
                out.y = kit.A.of([list(row) for row in zip(*states[:-1], there)])
        return out

    def missing(name):
        raise NotImplementedError(f"scipy.integrate.{name} has no derivative rule (rocketstudio.opt.ad.rules)")
    ns = types.SimpleNamespace(solve_ivp=solve_ivp)
    ns.__dict__["LSODA"] = lambda *a, **k: missing("LSODA")
    return ns


def _carry(fun, t: float, y: list, h: float) -> list:
    """The state with its derivatives a time h on, by RK4 in ODE_SUBSTEPS steps."""
    q = h / ODE_SUBSTEPS
    for k in range(ODE_SUBSTEPS):
        tt = t + k * q
        k1 = fun(tt, y)
        k2 = fun(tt + 0.5 * q, [a + 0.5 * q * b for a, b in zip(y, k1)])
        k3 = fun(tt + 0.5 * q, [a + 0.5 * q * b for a, b in zip(y, k2)])
        k4 = fun(tt + q, [a + q * b for a, b in zip(y, k3)])
        y = [a + (q / 6.0) * (b + 2.0 * c + 2.0 * d + e) for a, b, c, d, e in zip(y, k1, k2, k3, k4)]
    return y


# ----------------------------------------------------------------------------- stored curves

def patch_motor(world, m) -> None:
    kit, sig0 = world.kit, m._sig

    def sig(a):
        x = kit.A.of(a).tolist()
        return [r if r is None else kit.rebase(v, r) if type(v) is kit.S else r for v, r in zip(x, sig0([value(v) for v in x]))]
    m._sig = sig


# ----------------------------------------------------------------------------- burn-rate laws in ranges

class _March:
    """Where the quasi-steady march of a motor is, seen from the calls to its burn-rate law."""

    def __init__(self, cycle: int, rates: int, on: bool):
        self.cycle, self.rates, self.on = cycle, rates, on     # calls of steady_pressure and rate per web step
        self.calls = self.rate_calls = 0
        self.first = None                                      # (x, range) of the last web step's first call
        self.p1 = self.p2 = None                               # pressures of the last web step and of the one before
        self.flip = None


def patch_burnrate(world, m) -> None:
    cls = m.BurnRateLaw
    steady0, rate0 = cls.steady_pressure, cls.rate

    def steady(self, x, p_prev=None):
        p, i, ok = steady0(self, x, p_prev)
        st = self.__dict__.get("_march")
        if st is None or not st.on or len(self.ranges) == 1:
            return p, i, ok
        if st.calls % st.cycle == 0:                           # the first call at a new web step
            st.p2, st.p1, st.rate_calls = st.p1, p_prev, 0
            last, st.first, st.flip = st.first, (x, i), None
            if last is not None and last[1] != i and value(x) != value(last[0]):
                old = self.ranges[last[1]]
                po = value(x * old.a) ** (1.0 / (1.0 - value(old.n)))
                bound = old.p_max if po >= value(old.p_max) else old.p_min if po < value(old.p_min) else None
                if bound is not None:                          # x at which the old range stops, as a fraction of the web step
                    k = (bound ** (1.0 - old.n) / old.a - last[0]) / (x - last[0])
                    st.flip = (k - value(k), old)
        st.calls += 1
        if st.flip is not None:
            dk, old = st.flip
            p = p + (value(x * old.a) ** (1.0 / (1.0 - value(old.n))) - value(p)) * dk
        return p, i, ok

    def rate(self, p, T=None):
        r = rate0(self, p, T)
        st = self.__dict__.get("_march")
        if st is None or not st.on or st.rate_calls >= st.rates or len(self.ranges) == 1 or st.p1 is None or value(p) <= 0.0:
            return r
        st.rate_calls += 1
        ref = st.p2 if value(p) == value(st.p1) else st.p1
        if ref is None or value(ref) <= 0.0:
            return r
        q = self.index(ref)
        if q == self.index(p):
            return r
        old = self.ranges[q]
        k = ((old.p_max if value(p) > value(ref) else old.p_min) - ref) / (p - ref)
        was = value(old.a) * value(p) ** value(old.n) * (1.0 if T is None else value(self.temperature_factor(T)))
        return r + (was - value(r)) * (k - value(k))
    cls.steady_pressure, cls.rate = steady, rate


def patch_ballistics(world, m) -> None:
    sim0 = m.simulate

    def simulate(geo, law, *a, **kw):
        st = kw.get("transients", True)
        law._march = _March(7 if st else 1, 4 if st else 2, not st)
        world.after_ivp = lambda: setattr(law._march, "on", True)
        try:
            return sim0(geo, law, *a, **kw)
        finally:
            law._march = world.after_ivp = None
    m.simulate = simulate


# ----------------------------------------------------------------------------- thermochemistry

GAS = ("Tc", "M", "gamma", "cstar", "cf_vac", "pe_over_pc", "eps", "mu")


def patch_thermo(world, m) -> None:
    """thermo_link.evaluate: the production chain at the values, and central differences in each argument that moves."""
    kit = world.kit
    import importlib
    real = importlib.import_module("rocketstudio.solid.thermo_link")

    def evaluate(spec, pc, eps, ambient_p=101325.0, order=None):
        plain, moving = strip(spec)
        x = {"pc": pc, "eps": eps, **{f"/{'/'.join(map(str, p))}": v for p, v in moving}}

        def at(**new):
            sp = copy.deepcopy(plain)
            for p, v in moving:
                put(sp, p, new.get(f"/{'/'.join(map(str, p))}", value(v)))
            return real.evaluate(sp, new.get("pc", value(pc)), new.get("eps", value(eps)), value(ambient_p), order)
        g0 = at()
        vals = {k: getattr(g0, k) for k in GAS}
        tot = {k: vals[k] for k in GAS}
        for name, v in x.items():
            if type(v) is not kit.S or not kit.moves(v):
                continue
            v0 = value(v)
            if name == "/density_kg_m3" or name.startswith("/burn_rate"):
                continue                                                     # not an input of the thermochemistry
            h = THERMO_STEP * abs(v0) if v0 else THERMO_STEP
            a, b = at(**{name: v0 + h}), at(**{name: v0 - h})
            dv = v - v0                                                      # no value, only the derivatives
            for k in GAS:
                if vals[k] is not None:
                    tot[k] = tot[k] + ((getattr(a, k) - getattr(b, k)) / (2.0 * h)) * dv
            kit.notes.add("thermo")
        g = m.Gas(**{f: getattr(g0, f) for f in g0.__dataclass_fields__})
        for k in GAS:
            setattr(g, k, tot[k])
        g.pc_eval = pc
        return g
    m.evaluate = evaluate


def strip(x: Any, path: tuple = ()) -> tuple[Any, list]:
    """x with plain numbers, and [(path, number)] of those that carry derivatives."""
    if isinstance(x, dict):
        out, mv = {}, []
        for k, v in x.items():
            out[k], more = strip(v, path + (k,))
            mv += more
        return out, mv
    if isinstance(x, (list, tuple)):
        out, mv = [], []
        for i, v in enumerate(x):
            a, more = strip(v, path + (i,))
            out.append(a)
            mv += more
        return out, mv
    if hasattr(x, "chain"):
        return x.v, [(path, x)]
    return x, []


def put(x: Any, path: tuple, v: Any) -> None:
    for k in path[:-1]:
        x = x[k]
    x[path[-1]] = v


# ----------------------------------------------------------------------------- burnback

def patch_burnback(world, m) -> None:
    kit = world.kit
    import importlib
    real = importlib.import_module("rocketstudio.solid.burnback")
    grains = importlib.import_module("rocketstudio.solid.grains")
    analytic = m.cross_section

    def cross_section(seg, **kw):
        plain, moving = strip(dict(seg))
        if seg["shape"] == "end_burner" or (seg["shape"] in grains.ANALYTIC and not kw.get("force_map")):
            return analytic(seg, **kw)
        moving = [(p, v) for p, v in moving if p != ("length_m",) and kit.moves(v)]
        c0 = real.cross_section(plain, **kw)
        c = m.CrossSection(**{f: getattr(c0, f) for f in c0.__dataclass_fields__})
        c.seg = dict(seg)
        if not moving:
            return c
        kit.notes.add("section")
        names = ("web", "grain_area", "port_area0", "w", "per", "area")
        for p, v in moving:
            h = SECTION_STEP * abs(value(v)) if value(v) else SECTION_STEP
            side = []
            for s in (h, -h):
                q = copy.deepcopy(plain)
                put(q, p, value(v) + s)
                side.append(real.cross_section(q, **kw))
            dv = v - value(v)
            for k in names:
                a, b = getattr(side[0], k), getattr(side[1], k)
                setattr(c, k, getattr(c, k) + ((a - b) / (2.0 * h)) * dv)
        return c
    m.cross_section = cross_section
    key0 = m._key
    m._key = lambda seg, *a: key0(strip(dict(seg))[0], *a)                   # the front sets are told apart by their dimensions


def patch_export(world, m) -> None:
    """The motor file's own shortened curve is not what the project flies (motors.module.solid_motor takes the stored one)."""
    real = m.eng
    m.eng = types.SimpleNamespace(**{k: v for k, v in vars(real).items() if not k.startswith("__")})
    m.eng.reduce_curve = lambda t, f, *a, **kw: real.reduce_curve([value(x) for x in t], [value(x) for x in f], *a, **kw)


def patch_format(world, m) -> None:
    """Classes and designations are words."""
    import importlib
    real = importlib.import_module("rocketstudio.units.format")
    for name in ("motor_class", "motor_designation"):
        f = getattr(real, name)
        setattr(m, name, (lambda f: lambda *a, **kw: f(*[value(x) for x in a], **kw))(f))


OVERRIDES = {
    "units.format": (patch_format,),
    "solid.export": (patch_export,), "solid.burnrate": (patch_burnrate,), "solid.ballistics": (patch_ballistics,),
    "flight.fast3dof": (patch_fast3dof,),
    "recovery.events": (patch_events,),
    "solid.motor": (patch_motor,),
    "solid.thermo_link": (patch_thermo,),
    "solid.burnback": (patch_burnback,),
}
