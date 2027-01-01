"""T32a (FLT-25; ADR-037 decisions 11 to 14): the board flies the rocket. A made-up world with constant air, wind and gravity, so nothing is flown with RocketPy here; the comparison with RocketPy's own
flights is tools/t32a/bench.py."""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest

from rocketstudio.bench import loop, mavlink, runner, settings, trace
from rocketstudio.flight import avionics
from t30a_helpers import Port, rule

G, RHO, WIND, GROUND, MASS = 9.81, 1.2, 4.0, 100.0, 2.0
V0, T_UP = 20.0, 20.0 / 9.81                                     # thrown straight up; the top at 2.04 s, 20.4 m
CFG = avionics.Avionics(pad_s=0.3, gnss=avionics.Gnss(enabled=False))
EVENTS = [{"key": "apogee", "role": "apogee", "kind": "apogee", "label": "Apogee", "t_s": T_UP, "altitude_agl_m": 20.4},
          {"key": "drogue", "role": "drogue", "kind": "deployment", "label": "Drogue", "t_s": T_UP, "altitude_agl_m": 20.4, "device": "d"},
          {"key": "main", "role": "main", "kind": "deployment", "label": "Main", "t_s": T_UP + 0.5, "altitude_agl_m": 19.0, "device": "m"}]


def const(v):
    return SimpleNamespace(get_value_opt=lambda z: v)


WORLD = SimpleNamespace(environment=SimpleNamespace(density=const(RHO), gravity=const(G), wind_velocity_x=const(WIND), wind_velocity_y=const(0.0), elevation=GROUND, earth_rotation_vector=[0.0, 0.0, 0.0],
                                                   pressure=SimpleNamespace(get_value_opt=lambda z: 101325.0 - 11.8 * z)),
                        rocket=SimpleNamespace(dry_mass=MASS, center_of_dry_mass_position=0.5))


class Thrown:
    """The flight without parachutes: no air at all on the way."""
    t0, t1 = 0.0, 2 * T_UP
    parts = [{"built": WORLD, "flight": None}]

    def at(self, t):
        t = min(max(t, self.t0), self.t1)
        return np.array([0, 0, GROUND + V0 * t - G * t * t / 2, 0, 0, V0 - G * t, 1, 0, 0, 0, 0, 0, 0], float), np.array([0, 0, V0 - G * t, 0, 0, -G, *[0.0] * 7], float), self.parts[0]


def chute(key, cd_s, delay=0.0):
    return loop.Chute(key, key[0], key.capitalize(), cd_s, 0.0, 0.0, 0.0, delay)


def base(burnout=0.0, **chutes):
    m = Thrown()
    rec = avionics.record(None, None, CFG, {"site": {"elevation_m": GROUND}}, motion=m)
    t, new, held = trace.merge(rec)
    path = [[float(x), float(m.at(x)[0][2] - GROUND)] for x in np.linspace(0, m.t1, 60)]
    tr = trace.Trace(t=t, new=new, values=held, velocity=np.zeros((len(t), 3)), rate_hz=100.0, planned=EVENTS, curve=path)
    down = {"t_s": m.t1, "x_m": 0.0, "y_m": 0.0, "distance_m": 0.0, "speed_m_s": V0}
    return loop.Base(motion=m, trace=tr, path=path, chutes=chutes or {"drogue": chute("drogue", 0.5), "main": chute("main", 3.0)}, cfg=CFG, env={"site": {"elevation_m": GROUND}}, burnout_s=burnout,
                     planned_landing=down, ballistic=down)


RULES = [rule("drogue"), rule("main")]


def flight(b=None, **kw):
    inp = settings.BenchInputs.model_validate({"board_flies": True, "player": "perfect", "rules": RULES, **kw})
    b = b or base()
    return loop.BoardFlight(b, inp, settings.rules_of(inp, b.trace.planned))


def all_of(f):
    while not f.extend(f.until + 1.0):
        pass
    return f


def test_the_way_down_against_a_solver_of_another_make():
    from scipy.integrate import solve_ivp
    f = flight()
    row = f.fire("main", 1.0)
    assert row["what"] == "opened" and row["open_s"] == pytest.approx(1.25) and row["speed_m_s"] == pytest.approx(V0 - G * 1.25)
    k = 0.5 * RHO * 3.0 / MASS

    def rhs(t, y):
        w = (y[2] - WIND, y[3], y[4])
        s = math.sqrt(sum(x * x for x in w))
        return [y[2], y[4], -k * s * w[0], -k * s * w[1], -k * s * w[2] - G]
    ground = lambda t, y: y[1] - GROUND  # noqa: E731
    ground.terminal = True
    y0 = Thrown().at(1.25)[0]
    s = solve_ivp(rhs, (1.25, 100), [0.0, y0[2], 0.0, 0.0, y0[5]], method="DOP853", rtol=1e-11, atol=1e-11, events=ground)
    land = f.landing()
    assert land["t_s"] == pytest.approx(s.t_events[0][0], rel=1e-4) and land["x_m"] == pytest.approx(s.y_events[0][0][0], rel=1e-3)
    assert land["speed_m_s"] == pytest.approx(math.hypot(math.sqrt(2 * MASS * G / (RHO * 3.0)), WIND), rel=1e-3)        # the fall rate in still air, carried by the wind
    assert not f.result()["ballistic"] and f.result()["never"] == ["Drogue"]


def test_a_silent_board_gets_the_flight_without_parachutes():
    f = flight()
    r = f.result()
    assert r["ballistic"] and r["landing"]["speed_m_s"] == V0 and r["never"] == ["Drogue", "Main"] and f.frames == loop.encode(f.base.trace, f.inp) and f.complete


@pytest.mark.parametrize("fmt", ["text", "mavlink"])
def test_the_stream_goes_on_without_a_seam(fmt):
    f = flight(format=fmt, **({"text": {"columns": [settings.column(k) for k in ("line", "clock", "accel_z", "pressure")]}} if fmt == "text" else {}))
    before = list(f.frames)
    row = f.fire("main", T_UP)
    all_of(f)
    keep = int(np.searchsorted(f.trace.t, row["open_s"], side="right"))
    assert f.frames[:keep] == before[:keep] and len(f.frames) > len(before) and len(f.frames) == len(f.trace) and f.trace.t[-1] <= f.t1
    assert np.allclose(np.diff(f.trace.t), 0.01) and not any(np.isnan(v).any() for v in f.trace.values.values())
    if fmt == "text":
        cells = [x.split(b"*")[0].split(b",") for x in f.frames]
        assert [int(c[1]) for c in cells] == list(range(len(cells))) and np.allclose([float(c[2]) for c in cells], f.trace.t - f.trace.t[0], atol=6e-4)
    else:
        p, numbers, data = mavlink.Parser(), [], b"".join(f.frames)
        packets = p.feed(data)
        at = 0
        while at < len(data):
            numbers.append(data[at + 4])
            at += 12 + data[at + 1]
        assert p.bad == 0 and all((b - a) % 256 == 1 for a, b in zip(numbers, numbers[1:]))
        assert sum(n == mavlink.HEARTBEAT for n, _ in packets) == int(f.trace.t[-1] - f.trace.t[0]) + 1                    # one at the start and one in every full second


def test_the_noise_of_a_reading_goes_by_its_number():
    m, env = Thrown(), {"site": {"elevation_m": GROUND}}
    whole, tail = avionics.record(None, None, CFG, env, motion=m), avionics.record(None, None, CFG, env, motion=m, after_s=1.0)
    for k, r in tail.items():
        n = len(r["t"])
        assert r["t"][0] > 1.0 and np.array_equal(r["t"], whole[k]["t"][-n:]) and np.array_equal(r["values"], whole[k]["values"][-n:])


@pytest.mark.parametrize("signal, what", [(-0.1, "on_pad"), (0.5, "burning"), (2 * T_UP - 0.1, "too_late"), (1.5, "opened")])
def test_a_signal_at_any_moment(signal, what):
    f = flight(base(burnout=1.2))
    row = f.fire("main", signal)
    assert row["what"] == what and (row["open_s"] is None) == (what in ("on_pad", "too_late")) and f.result()["ballistic"] == (row["open_s"] is None)
    assert what != "burning" or row["open_s"] == 1.2
    assert f.fire("main", 2.0) is None and f.fire("apogee", 2.0) is None                     # a charge fires once; apogee has no parachute


def test_a_small_parachute_beside_a_large_one():
    a, b = flight(), flight()
    a.fire("main", 1.0)
    b.fire("main", 1.0)
    b.fire("drogue", 1.5)
    assert b.landing()["t_s"] == pytest.approx(a.landing()["t_s"], rel=1e-4) and len(b.result()["opened"]) == 2 and b.result()["never"] == []
    c = flight()
    c.fire("drogue", 1.0)
    slow = c.landing()["t_s"]
    c = flight()
    c.fire("drogue", 1.0)
    c.fire("main", 1.5)
    assert c.landing()["t_s"] > slow


def test_the_parachutes_own_delay():
    f = flight(base(drogue=chute("drogue", 0.5, 0.1), main=chute("main", 3.0, 0.8)))
    assert f.fire("drogue", 1.0)["open_s"] == pytest.approx(1.0 + loop.REACT_S) and f.fire("main", 1.0)["open_s"] == pytest.approx(1.8)


def test_when_the_stream_may_stop():
    f = flight(stop_after_s=0.7)
    f.fire("drogue", 1.0)
    assert f.stop_at is None
    row = f.fire("main", 1.4)
    assert f.stop_at == pytest.approx(row["open_s"] + 0.7)
    g = flight(stop="landing")
    g.fire("drogue", 1.0)
    g.fire("main", 1.4)
    assert g.stop_at is None


def test_lines_that_are_out_stay():
    """A computer too busy to work the new flight out in time: what was sent is sent, and it is counted."""
    f = flight()
    sent = int(np.searchsorted(f.trace.t, 2.0))
    before = list(f.frames[:sent])
    f.fire("main", 1.0, sent)
    assert f.late_swaps == 1 and f.frames[:sent] == before and f.trace.t[sent] > f.trace.t[sent - 1]


@pytest.mark.parametrize("fmt", ["text", "mavlink"])
def test_a_test_with_the_clock_running(fmt):
    seen = []
    f = flight(format=fmt, stop_after_s=0.3)
    r = runner.run(f.trace, f.inp, emit=seen.append, flight=f)
    w = r["flown"]
    assert r["state"] == "finished" and [o["name"] for o in w["opened"]] == ["Drogue", "Main"] and all(o["what"] == "opened" for o in w["opened"]) and not w["ballistic"]
    assert w["opened"][0]["signal_s"] == pytest.approx(T_UP, abs=0.06) and r["until_s"] == pytest.approx(f.stop_at, abs=0.02) and r["lines"] == r["samples"]["accelerometer"]
    assert w["late_swaps"] == 0 and w["reaction_ms"] < 1e3 * loop.REACT_S and w["curve"][-1][0] == w["landing"]["t_s"]
    assert all("flown" in m["live"] for m in seen) and seen[-1]["live"]["flown"]["opened"]
    assert [e["verdict"] for e in r["events"]] == ["on_time", "on_time"]


def test_an_echoing_board():
    """The lines made during the test are known as the bench's own when they come back."""
    f = flight(stop_after_s=0.1, rules=[rule("main")])

    class Echo(Port):
        def write(self, data):
            super().write(data)
            self.answers.append(data + (b"EVENT MAIN\n" if len(self.sent) == 150 else b""))
    r = runner.Run(f.trace, f.inp, Echo(), flight=f)()
    assert r["echo"]["lines"] == r["lines"] and r["back"]["lines"] == 1 and r["flown"]["opened"][0]["event"] == "main"


def test_over_the_page(tmp_path):
    from t30a_helpers import ROOT
    from t17_helpers import Box
    b = Box(tmp_path)
    try:
        assert b.req("POST", "/v1/project/open", {"path": str(ROOT / "examples" / "knsb-dual-deploy.rocketstudio")})[0] == 200
        assert b.job("/v1/project/solve", {"module": "flight"})["state"] == "done"
        st, s = b.req("POST", "/v1/bench/inputs", {"inputs": {"board_flies": True, "pad_s": 0.5, "stop_after_s": 0.5, "rules": [rule("apogee"), rule("drogue", late_s=1.0)]}})
        assert st == 200 and s["unheard"] == ["Main parachute"]
        assert b.job("/v1/bench/run", {})["state"] == "done"
        t = b.req("GET", "/v1/bench/state")[1]["last"]
        assert [o["name"] for o in t["flown"]["opened"]] == ["Drogue"] and t["flown"]["never"] == ["Main parachute"] and not t["flown"]["ballistic"]
        assert t["flown"]["landing"]["speed_m_s"] > 2 * t["flown"]["planned_landing"]["speed_m_s"] and t["until_s"] < 20 < t["flown"]["landing"]["t_s"]
        kept = b.req("POST", "/v1/bench/keep", {"name": "a"})[1]["tests"][0]
        assert kept["flown"]["landing"] == t["flown"]["landing"] and kept["flown"]["curve"] == []
    finally:
        b.stop()
