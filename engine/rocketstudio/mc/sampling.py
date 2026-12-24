"""MC-01, MC-02 (T16; PLAN 8.9): seeds and draws.

Seed of run i:            run_seed(master, i) = the first 8 bytes of SHA-256("rocketstudio-mc-v1|<master>|<i>") (PLAN 8.9:
                          per-run seed = hash(master seed, run index); the default master seed is 42)
Stream of a parameter:    a PCG64 generator seeded with 16 bytes of SHA-256("rocketstudio-mc-v1|<master>|<i>|<parameter id>"),
                          one per (run, parameter): a run's draws do not depend on which worker flies it, on the order the
                          runs finish in, or on which other parameters are switched on (common random numbers: switching a
                          parameter off changes only its own effect)
Sensor-noise seed:        the run's seed folded to 31 bits; the flight seeds NumPy's global generator with it inside the run
                          (RocketPy's parachute noise uses the global generator; T15's _Seeded)

A normal draw is nominal + sd z; a uniform one nominal + half_range (2u - 1); a custom one the first table value whose
cumulative weight exceeds u. Factors (scale parameters) must stay above SCALE_MIN: an unphysical draw is drawn again from the
same stream (a truncated distribution, reproducible); the page says how many draws were truncated.
"""

from __future__ import annotations

import hashlib

import numpy as np

from .params import REDRAW_MAX, SCALE_MIN, SPECS

TAG = "rocketstudio-mc-v1"


def run_seed(master: int, index: int) -> int:
    """PLAN 8.9: the seed of run `index` from the master seed (64 bits)."""
    return int.from_bytes(hashlib.sha256(f"{TAG}|{int(master)}|{int(index)}".encode()).digest()[:8], "little")


def sensor_seed(master: int, index: int) -> int:
    return run_seed(master, index) & 0x7FFFFFFF


def stream(master: int, index: int, key: str) -> np.random.Generator:
    seed = int.from_bytes(hashlib.sha256(f"{TAG}|{int(master)}|{int(index)}|{key}".encode()).digest()[:16], "little")
    return np.random.Generator(np.random.PCG64(seed))


def _one(row: dict, gen: np.random.Generator) -> float:
    d = row["dist"]
    if d == "normal":
        return float(row["sd"]) * float(gen.standard_normal())
    if d == "uniform":
        return float(row["half_range"]) * (2.0 * float(gen.random()) - 1.0)
    vals = [float(v) for v in row.get("values") or []]
    w = [float(x) for x in (row.get("weights") or [1.0] * len(vals))]
    u = float(gen.random()) * sum(w)
    acc = 0.0
    for v, wi in zip(vals, w):
        acc += wi
        if u < acc:
            return v - (1.0 if row["kind"] == "scale" else 0.0)       # custom tables hold factors (scale) or deltas
    return vals[-1] - (1.0 if row["kind"] == "scale" else 0.0)


def draw(row: dict, gen: np.random.Generator) -> tuple[float, int]:
    """One value in the parameter's space (a factor for scale parameters, an amount for delta ones) and how many draws an
    unphysical factor needed again."""
    redraw = 0
    for _ in range(REDRAW_MAX):
        x = _one(row, gen)
        if row["kind"] == "scale":
            f = 1.0 + x
            if f > SCALE_MIN:
                return f, redraw
            redraw += 1
            continue
        return x, redraw
    return 1.0 if row["kind"] == "scale" else 0.0, redraw          # never reached with a sane spread


def sample(rows: list[dict], master: int, index: int, n_layers: int, device_ids: list[str]) -> dict:
    """Run `index`'s values of every parameter that is on: {id: value | [value per layer] | {device id: value}}, plus
    "_sensor_seed" and "_redraws"."""
    out: dict = {}
    redraws = 0
    for row in rows:
        if not row.get("on"):
            continue
        pid = row["id"]
        gen = stream(master, index, pid)
        items = SPECS[pid]["items"]
        if items == "layers" and row.get("mode") == "per_layer":
            vals = []
            for _ in range(max(n_layers, 1)):
                v, r = draw(row, gen)
                vals.append(v)
                redraws += r
            out[pid] = vals
        elif items == "devices":
            dv = {}
            for did in sorted(device_ids):          # sorted ids: the same device gets the same draw whatever the list order
                v, r = draw(row, gen)
                dv[did] = v
                redraws += r
            out[pid] = dv
        else:
            v, r = draw(row, gen)
            out[pid] = v
            redraws += r
    out["_sensor_seed"] = sensor_seed(master, index)
    out["_redraws"] = redraws
    return out
