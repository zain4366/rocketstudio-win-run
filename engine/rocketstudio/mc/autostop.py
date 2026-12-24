"""MC-09 (T21; PLAN 8.9, frozen at T21; ADR-021 decision 5): Monte Carlo auto-stop.

Rule. At count k (successful runs, taken in run-index order), for apogee and for landing distance, the running mean and the
running sd (ddof 1) at every count m in k - window .. k lie within `band` of their value at k:
    max over m of |s(m) - s(k)| / |s(k)| < band          for s in (mean, sd), for both outputs
The run stops at the first k >= min_runs at which the rule holds (PLAN 8.9: band 0.5 %, window 100, at least 200 runs); N stays
the cap. The statistics are T16's running ones (stats.running: Welford's update), evaluated on the contiguous prefix of runs by
index, so the stop is the same for any pool size and any finishing order, and a seeded run reproduces it bit for bit.
"""

from __future__ import annotations

import math
from typing import Any

BAND = 0.005
WINDOW = 100
MIN_RUNS = 200
BAND_MIN, BAND_MAX = 1e-6, 0.2


def settings(given: dict | None) -> dict | None:
    """The auto-stop in force ({on, band, window, min_runs}), or None when it is off (the default)."""
    if not given or not given.get("on"):
        return None
    return {"on": True, "band": float(given.get("band") or BAND), "window": int(given.get("window") or WINDOW),
            "min_runs": int(given.get("min_runs") or MIN_RUNS)}


class Running:
    """Running mean and sd of one output, Welford's update (as stats.running), keeping every count's values."""

    def __init__(self):
        self.k, self.m, self.s2 = 0, 0.0, 0.0
        self.means: list[float] = []
        self.sds: list[float | None] = []

    def add(self, x: float) -> None:
        self.k += 1
        d = x - self.m
        self.m += d / self.k
        self.s2 += d * (x - self.m)
        self.means.append(self.m)
        self.sds.append(math.sqrt(self.s2 / (self.k - 1)) if self.k > 1 else None)


def holds(means: list, sds: list, k: int, band: float, window: int) -> bool:
    if k < window + 1 or k > len(means):
        return False
    for s in (means, sds):
        ref = s[k - 1]
        if ref is None:
            return False
        for m in range(k - window, k + 1):
            v = s[m - 1]
            if v is None:
                return False
            d = abs(v - ref)
            if ref == 0.0:
                if d != 0.0:
                    return False
            elif not d / abs(ref) < band:
                return False
    return True


class Watch:
    """Feeds the runs in index order as they finish (any order) and finds the stop. `stop` = (k, index + 1) once found."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.next = 0
        self.pending: dict[int, dict] = {}
        self.ap, self.di = Running(), Running()
        self.stop: tuple[int, int] | None = None

    def feed(self, rec: dict) -> tuple[int, int] | None:
        if self.stop is not None:
            return self.stop
        self.pending[int(rec["index"])] = rec
        while self.next in self.pending and self.stop is None:
            r = self.pending.pop(self.next)
            self.next += 1
            o = (r.get("out") or {}) if r.get("ok") else {}
            a, d = o.get("apogee_agl_m"), o.get("landing_distance_m")
            if a is None or d is None or not (math.isfinite(a) and math.isfinite(d)):
                continue                                   # a failed run, or one without both outputs, is not counted
            self.ap.add(float(a))
            self.di.add(float(d))
            k = self.ap.k
            c = self.cfg
            if k >= c["min_runs"] and all(holds(x.means, x.sds, k, c["band"], c["window"]) for x in (self.ap, self.di)):
                self.stop = (k, self.next)
        return self.stop


def scan(records: dict[int, dict], cfg: dict) -> tuple[int, int] | None:
    """The stop of a set of runs (by index), as Watch would find it."""
    w = Watch(cfg)
    for i in sorted(records):
        if i != w.next:
            break
        w.feed(records[i])
        if w.stop:
            break
    return w.stop


def mark(cfg: dict | None, stop: tuple[int, int] | None, cap: int) -> dict[str, Any] | None:
    if cfg is None:
        return None
    return {"rule": f"stop when the mean and sd of apogee and landing distance stay within {cfg['band'] * 100:g} % over the last "
                    f"{cfg['window']} runs, after at least {cfg['min_runs']} runs (PLAN 8.9, MC-09)",
            "band": cfg["band"], "window": cfg["window"], "min_runs": cfg["min_runs"], "cap": int(cap),
            "stopped": stop is not None, "k": stop[0] if stop else None, "runs": stop[1] if stop else None}
