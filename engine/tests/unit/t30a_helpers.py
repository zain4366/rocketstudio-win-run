"""Shared by the T30a tests: a short made-up flight's readings (no flight is flown), and a test in the loop-back."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from rocketstudio.bench import runner, settings, trace

ROOT = Path(__file__).resolve().parents[3]
G0 = 9.80665
PLANNED = [{"key": "apogee", "role": "apogee", "kind": "apogee", "label": "Apogee", "t_s": 0.20, "altitude_agl_m": 120.0},
           {"key": "main", "role": "main", "kind": "deployment", "label": "Main", "t_s": 0.30, "altitude_agl_m": 60.0},
           {"key": "landing", "role": "landing", "kind": "landing", "label": "Landing", "t_s": 0.50, "altitude_agl_m": 0.0}]


def small(seconds: float = 0.5, hz: float = 100.0, pad: float = 0.1, planned=None, late_gnss: bool = False) -> trace.Trace:
    """Readings that are easy to tell apart: accelerometer and gyroscope at `hz`, barometer at half and GNSS at a tenth of it."""
    n = int(round((seconds + pad) * hz)) + 1
    t = np.arange(n) / hz - pad
    k = np.arange(n, dtype=float)
    rec = {"accelerometer": {"t": t, "values": np.stack([0.01 * k, -0.02 * k, G0 + 0.03 * k], 1)}, "gyroscope": {"t": t, "values": np.stack([0.001 * k, 0.002 * k, -0.003 * k], 1)},
           "barometer": {"t": t[::2], "values": (101325.0 - 1.5 * k[::2])[:, None]},
           "gnss": {"t": t[(5 if late_gnss else 0)::10], "values": np.stack([32.94 + 1e-6 * k, -106.91 - 1e-6 * k, 1401.0 + 0.5 * k], 1)[(5 if late_gnss else 0)::10]}}
    at, new, held = trace.merge(rec)
    vel = np.zeros((len(at), 3))
    vel[:, 2] = 12.0
    return trace.Trace(t=at, new=new, values=held, velocity=vel, rate_hz=hz, planned=[dict(e) for e in (PLANNED if planned is None else planned)],
                       curve=[[-pad, 0.0], [0.0, 0.0], [0.2, 120.0], [0.5, 0.0]], gnss_sd=(1.0, 2.0))


def inputs(**kw) -> settings.BenchInputs:
    return settings.BenchInputs.model_validate({"player": "perfect", "stop": "landing", **kw})


def rule(event: str = "main", **kw) -> dict:
    return {"id": kw.pop("id", event), "event": event, "way": "text", "text": "EVENT " + event.upper(), "early_s": 0.05, "late_s": 0.05, **kw}


class Port:
    """The other end of the line in a test: keeps what was written, and gives back what it is told to. `slow`: {number of the write: seconds it takes}."""

    name = "test"

    def __init__(self, slow: dict[int, float] | None = None):
        self.sent, self.answers, self.closed, self.slow = [], [], False, slow or {}
        self.state = {"cts": False, "dsr": False, "cd": False, "ri": False}

    def write(self, data: bytes) -> None:
        import time
        time.sleep(self.slow.get(len(self.sent), 0.0))
        self.sent.append(data)

    def read(self) -> bytes:
        import time
        time.sleep(0.001)
        return self.answers.pop(0) if self.answers else b""

    def pins(self):
        return dict(self.state)

    def left(self) -> int:
        return 0

    def close(self) -> None:
        self.closed = True


def test_of(tr=None, port=None, emit=lambda m: None, cancelled=lambda: False, **kw) -> dict:
    tr = tr or small()
    inp = inputs(**kw)
    return runner.run(tr, inp, emit=emit, cancelled=cancelled) if port is None else runner.Run(tr, inp, port, emit, cancelled)()


test_of.__test__ = False
