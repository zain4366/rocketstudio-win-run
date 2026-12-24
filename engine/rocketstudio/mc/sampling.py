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
    lo, hi = row.get("min_delta"), row.get("max_delta")             # T21 motor rows (MC-06) only; T16 rows have no bounds
    for _ in range(REDRAW_MAX):
        x = _one(row, gen)
        if row["kind"] == "scale":
            f = 1.0 + x
            if f > SCALE_MIN:
                return f, redraw
            redraw += 1
            continue
        if (lo is not None and not x > lo) or (hi is not None and not x < hi):
            redraw += 1
            continue
        return x, redraw
    return 1.0 if row["kind"] == "scale" else 0.0, redraw          # never reached with a sane spread


def sample(rows: list[dict], master: int, index: int, n_layers: int, device_ids: list[str], key_prefix: str = "") -> dict:
    """Run `index`'s values of every parameter that is on: {id: value | [value per layer] | {device id: value}}, plus
    "_sensor_seed" and "_redraws". `key_prefix` (T21) gives the Sobol blocks their own streams; "" is T16's draws."""
    out: dict = {}
    redraws = 0
    for row in rows:
        if not row.get("on"):
            continue
        pid = row["id"]
        gen = stream(master, index, key_prefix + pid)
        items = (SPECS.get(pid) or {}).get("items")                  # T21 motor rows are scalar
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


# ----------------------------------------------------------------------------- T21: designs (MC-04, MC-06, MC-07)

def sample_run(case: dict, index: int) -> dict:
    """Run `index`'s draws for any design (T21). Without case["mc_design"] these are T16's independent draws (sample above), bit for
    bit. Designs (rocketstudio.mc.design, rocketstudio.mc.sobol):
      matrix    Latin hypercube and/or correlated inputs: row `index` of the whole design (N runs), cached per process
      sobol     MC-04: block b = index // N, row j = index % N: A (b = 0), B (b = 1), A with group b - 2 from B
      explicit  the given draws (the linearised estimate, MC-06)"""
    d = case.get("mc_design")
    if d and d.get("kind") == "explicit":
        s = dict(d["samples"][int(index)])
        s.setdefault("_sensor_seed", sensor_seed(int(case["seed"]), 0))
        s.setdefault("_redraws", 0)
        return s
    s = _sample_run(case, index)
    return s if d else motor_block(case, s)                       # a design has the motor block in its matrix (design.matrix)


def joint_normal(blk: dict, x) -> list[float]:
    """MC-06 (T21): the block's independent draws x (z sd, in the order of blk["ids"]) made jointly normal: (L z) sd with L L' = the
    calibration's correlation, clipped to the rows' physical bounds."""
    import numpy as np
    sd = np.asarray(blk["sd"], dtype=float)
    z = np.asarray(x, dtype=float) / np.where(sd > 0, sd, 1.0)
    out = []
    for v, lo, hi in zip(((np.asarray(blk["L"], dtype=float) @ z) * sd).tolist(), blk["lo"], blk["hi"]):
        if lo is not None and v <= lo:
            v = lo + 1e-12 * max(abs(lo), 1.0)
        if hi is not None and v >= hi:
            v = hi - 1e-12 * max(abs(hi), 1.0)
        out.append(float(v))
    return out


def motor_block(case: dict, s: dict) -> dict:
    """MC-06 (T21): the motor rows of one calibration drawn jointly normal with the calibration's correlation (TST-07), from each
    row's own stream (joint_normal). Nothing changes without a motor block."""
    blk = case.get("motor_block")
    if not blk or not all(i in s for i in blk["ids"]):
        return s
    return {**s, **dict(zip(blk["ids"], joint_normal(blk, [s[i] for i in blk["ids"]])))}


def _sample_run(case: dict, index: int) -> dict:
    d = case.get("mc_design")
    rows, master, nl, dev = case["rows"], int(case["seed"]), int(case["n_layers"]), list(case["device_ids"])
    if not d:
        return sample(rows, master, int(index), nl, dev)
    from . import design as D
    kind = d["kind"]
    corr, blk = d.get("correlation"), case.get("motor_block")
    if kind == "matrix":
        n = int(d["N"])
        key = "m|" + d.get("key", "")
        cols, V, _ = D.cached(key, lambda: D.matrix(rows, master, n, nl, dev, sampling_kind=d.get("sampling", "random"), corr=corr,
                                                   block=blk))
        s = D.to_sample(cols, V[int(index)], sensor_seed(master, int(index)), nl)
        return s
    if kind == "sobol":
        n = int(d["N"])
        b, j = int(index) // n, int(index) % n
        ka = "sa|" + d.get("key", "")
        kb = "sb|" + d.get("key", "")
        cols, VA, _ = D.cached(ka, lambda: D.matrix(rows, master, n, nl, dev, corr=corr, tag="sobol-A|", block=blk))
        _, VB, _ = D.cached(kb, lambda: D.matrix(rows, master, n, nl, dev, corr=corr, tag="sobol-B|", block=blk))
        if b == 0:
            row = VA[j]
        elif b == 1:
            row = VB[j]
        else:
            members = set(d["groups"][b - 2])
            row = VA[j].copy()
            for c, (pid, _, _) in enumerate(cols):
                if pid in members:
                    row[c] = VB[j, c]
        # sensor noise is not an input: one fixed sensor-noise seed for every run of the design (common random numbers)
        return D.to_sample(cols, row, sensor_seed(master, 0), nl)
    raise ValueError(f"unknown Monte Carlo design {kind!r}")
