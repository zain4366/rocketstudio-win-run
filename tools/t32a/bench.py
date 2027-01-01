"""T32a B1 to B3: a board that flies the rocket, in its own time (no pace to keep) against RocketPy's flight with those parachutes, and one test with the clock running."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FILES = ("engine/rocketstudio/bench/*.py", "engine/rocketstudio/flight/avionics.py", "engine/rocketstudio/flight/project_adapter.py", "engine/rocketstudio/flight/module.py",
         "examples/l2-generic-j.rocketstudio", "examples/l3-generic-m.rocketstudio", "examples/knsb-dual-deploy.rocketstudio")
PROJECTS = ("l2-generic-j", "l3-generic-m", "knsb-dual-deploy")


class Kept:
    """The other end of the line, for a test without a clock."""
    name = "dry"

    def __init__(self):
        self.out: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.out.append(data)


def dry(base, inp, player=None) -> tuple[dict, object]:
    """A test as the runner does it, line by line, but without waiting: (result, the flight). `player(inp, trace, rules)` makes the board."""
    from rocketstudio.bench import loop, players, runner, settings
    rules = settings.rules_of(inp, base.trace.planned)
    f = loop.BoardFlight(base, inp, rules)
    port = Kept()
    board = player(inp, f.trace, rules) if player else players.make(inp, f.trace, rules)
    board.port = port
    board.begin()
    r = runner.Run(f.trace, inp, port, flight=f)
    r.start, i = 0.0, 0
    t0 = float(f.trace.t[0])
    while True:
        if i >= len(f.frames):
            if f.complete:
                break
            f.extend(f.until + 5.0)
            continue
        t = float(f.trace.t[i])
        if f.stop_at is not None and t > f.stop_at:
            break
        board.receive(f.frames[i], t)
        r._late.append(0.0)
        i += 1
        r.sent = i
        for data in port.out:
            r._take(data, t - t0)
        port.out.clear()
        while not r.signals.empty():
            f.fire(*r.signals.get(), i)
    return r.result("finished"), f


def board_that(at_apogee=None, at_height=None):
    """The practice computer with its two outputs wired otherwise: the events it fires at apogee, and those at their height."""
    from rocketstudio.bench.players import Practice

    def make(inp, trace, rules):
        p = Practice(inp, trace.planned)
        p.at_apogee = list(at_apogee or [])
        p.at_height = [(k, h) for k, h in p.at_height if k in (at_height or [])]
        return p
    return make


def solved(name: str):
    from rocketstudio.core import pipeline
    from rocketstudio.io import project_file
    p = project_file.loads((ROOT / "examples" / f"{name}.rocketstudio").read_text(encoding="utf-8"))
    bad = [o.error for o in pipeline.solve(p, "flight") if o.status == "failed"]
    assert not bad, bad
    return p


def reference(p, devices: list[str], retrigger: dict) -> dict:
    """RocketPy's own flight with these parachutes and nothing else."""
    from rocketstudio.flight import module as fm
    from rocketstudio.flight.project_adapter import Variant
    fl, built, _ = fm.run_6dof(p.results["design"].values["design"], p.results["motor_library"].values, p.results["aero"].values, p.results["environment"].values,
                               fm.FlightInputs.model_validate(p.modules["flight"].inputs), Variant(devices=devices, retrigger=retrigger))
    return fm.impact_6dof(fl, built)


def row(name: str, board: str, result: dict, ref: dict) -> dict:
    land = result["flown"]["landing"]
    return {"project": name, "board": board, "time_s": land["t_s"], "ref_time_s": ref["landing_t_s"], "speed_m_s": land["speed_m_s"], "ref_speed_m_s": ref["impact_speed_m_s"],
            "place_off_m": math.hypot(land["x_m"] - ref["impact_m"][0], land["y_m"] - ref["impact_m"][1]), "ref_drift_m": ref["distance_m"],
            "ballistic_said": result["flown"]["ballistic"], "opened": [[o["name"], o["open_s"]] for o in result["flown"]["opened"]]}


def measure() -> dict:
    from rocketstudio.bench import loop, settings
    from rocketstudio.io import project_file
    out: dict = {"perfect": [], "wrong": []}
    for name in PROJECTS:
        p = solved(name)
        inp = settings.BenchInputs(player="perfect", board_flies=True, pad_s=1.0)
        base = loop.prepare(project_file.dumps(p), inp)
        plan = base.planned_landing
        r, _ = dry(base, inp)
        out["perfect"].append(row(name, "perfect", r, {"landing_t_s": plan["t_s"], "impact_speed_m_s": plan["speed_m_s"], "impact_m": [plan["x_m"], plan["y_m"]], "distance_m": plan["distance_m"]}))
        drogue, main = base.chutes["drogue"], base.chutes["main"]
        for board, wired, ref in (("main at apogee", board_that([main.key]), ([main.id], {main.id: "apogee"})), ("drogue only", board_that([drogue.key]), ([drogue.id], {})), ("nothing", board_that(), ([], {}))):
            r, _ = dry(base, inp, wired)
            out["wrong"].append(row(name, board, r, reference(p, *ref)))
        if name == PROJECTS[0]:
            out["stream"] = stream(project_file.dumps(p))
    return out


def stream(document: str) -> dict:
    """With the clock running: a board that opens both parachutes at apogee, and writes down the number of every line it gets."""
    from rocketstudio.bench import loop, players, runner, settings
    from rocketstudio.bench.ports import LoopPort
    inp = settings.BenchInputs(board_flies=True, pad_s=0.5, stop_after_s=3.0, text={"columns": [settings.column(k) for k in ("line", "time", "accel_x", "accel_y", "accel_z", "pressure", "fresh")]})
    base = loop.prepare(document, inp)
    rules = settings.rules_of(inp, base.trace.planned)
    f = loop.BoardFlight(base, inp, rules)
    got: list[int] = []

    class Board(players.Practice):
        def reading(self, r):
            got.append(int(r["line"]))
            super().reading(r)
    b = Board(inp, base.trace.planned)
    b.at_apogee, b.at_height = ["main", "drogue"], []
    r = runner.Run(f.trace, inp, LoopPort(b), flight=f)()
    jump, jump_v = 0.0, 0.0
    for leg in f.legs:
        k = int(np.searchsorted(f.trace.t, leg.start, side="right"))
        a, c = float(f.trace.t[k - 1]), float(f.trace.t[k])
        (y0, d0, _), (y1, _, _), (ys, ds, _) = f.at(a), f.at(c), leg.at(leg.start)
        v = y0[3:6] + d0[3:6] * (leg.start - a)
        jump = max(jump, float(np.linalg.norm(y1[:3] - y0[:3] - y0[3:6] * (c - a))))
        jump_v = max(jump_v, float(np.linalg.norm(ys[3:6] - v)))
    return {"lines": r["lines"], "received": len(got), "out_of_order": sum(1 for i, n in enumerate(got) if n != i), "late_99_ms": r["timing"]["late_99_ms"], "late_max_ms": r["timing"]["late_max_ms"],
            "jump_m": jump, "jump_m_s": jump_v, "opened": r["flown"]["opened"], "reaction_ms": r["flown"]["reaction_ms"], "late_swaps": r["flown"]["late_swaps"], "landing": r["flown"]["landing"]}
