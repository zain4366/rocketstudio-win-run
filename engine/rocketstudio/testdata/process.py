"""TST-02 (UX-TD2): tare, despiking, zero-phase low-pass filtering and burn start/end detection.

settings (all optional; ADR-020)
  tare          {"mode": "auto" | "constant" | "linear" | "window" | "value" | "none", "window_s": [t0, t1], "value": x}
                auto: the mean of the quiet record before the burn, and linear between that and the quiet record after it
                when both exist (a load cell that drifts); applied to thrust and the tank-mass channel only
  despike       true (default): Hampel filter, 7 samples, 5 scaled MADs, never below 5 noise sigmas
  filter        {"mode": "auto" | "butterworth" | "none", "cutoff_hz": f}; auto: 2nd-order Butterworth run forward and back
                (zero phase), cutoff fs/20 within 2..100 Hz
  burn          {"threshold_fraction": 0.05, "channel": "thrust" | "pc", "start_s": t, "end_s": t}
                start and end: the crossings of the fraction of the peak around the peak on the processed channel (linear
                interpolation between samples); a given start_s / end_s (the dragged handles) is used exactly, in the record's
                own clock (before time_zero_s shifts it). On chamber pressure the fraction is taken above the quiet level
                before the burn: an absolute transducer reads the ambient there, 5 % of a 2 MPa peak on its own
  time_zero_s   shifts time so that this instant is 0 (UX-TD1 "time zero"); "burn_start" puts 0 at the detected start
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np

from .errors import TestDataError
from .importer import Record

DEFAULT_FRACTION = 0.05
HAMPEL_HALF = 3
HAMPEL_K = 5.0
TARE_MARGIN_S = 0.05
TARE_MIN_SAMPLES = 5
AMBIENT_MAX_PA = 1.2e5          # a quiet chamber reads at most the ambient; a higher level is a record that starts in the burn


@dataclass
class Prepared:
    t: np.ndarray
    raw: dict[str, np.ndarray]
    processed: dict[str, np.ndarray]
    start_s: float
    end_s: float
    start_index: int
    end_index: int
    burn_channel: str
    threshold: float
    peak: float
    tare: dict[str, Any]
    filter: dict[str, Any]
    despiked: dict[str, int]
    noise_sigma: dict[str, float]
    manual: dict[str, bool]
    notes: list[str] = field(default_factory=list)
    fraction: float = DEFAULT_FRACTION
    baseline: float = 0.0          # the quiet level the threshold is measured from (chamber pressure only)
    time_shift_s: float = 0.0      # record clock = t + time_shift_s

    @property
    def dt(self) -> float:
        return float(np.median(np.diff(self.t)))


def noise_sigma(y: np.ndarray) -> float:
    """White-noise sigma from the first differences (robust: scaled MAD / sqrt 2)."""
    if len(y) < 4:
        return 0.0
    d = np.diff(y)
    return float(1.4826 * np.median(np.abs(d - np.median(d))) / math.sqrt(2.0))


def hampel(y: np.ndarray, sigma: float) -> tuple[np.ndarray, int]:
    n = len(y)
    if n < 2 * HAMPEL_HALF + 1:
        return y.copy(), 0
    from numpy.lib.stride_tricks import sliding_window_view
    w = sliding_window_view(np.pad(y, HAMPEL_HALF, mode="edge"), 2 * HAMPEL_HALF + 1)
    med = np.median(w, axis=1)
    mad = 1.4826 * np.median(np.abs(w - med[:, None]), axis=1)
    thr = np.maximum(HAMPEL_K * mad, HAMPEL_K * sigma)
    bad = np.abs(y - med) > np.maximum(thr, 1e-300)
    out = y.copy()
    out[bad] = med[bad]
    return out, int(bad.sum())


def lowpass(t: np.ndarray, y: np.ndarray, spec: Mapping[str, Any] | None) -> tuple[np.ndarray, dict[str, Any]]:
    spec = dict(spec or {})
    mode = spec.get("mode", "auto")
    if mode == "none":
        return y.copy(), {"mode": "none"}
    if mode not in ("auto", "butterworth"):
        raise TestDataError("BAD_SETTING", f"filter mode {mode!r} unknown", fix="auto, butterworth or none", field="filter.mode")
    dt = float(np.median(np.diff(t)))
    fs = 1.0 / dt
    fc = spec.get("cutoff_hz")
    if fc is None:
        fc = min(max(fs / 20.0, 2.0), 100.0)
    if isinstance(fc, bool) or not isinstance(fc, (int, float)) or not (0 < fc):
        raise TestDataError("BAD_SETTING", "cutoff_hz must be a positive number", field="filter.cutoff_hz")
    fc = float(fc)
    if fc >= 0.45 * fs:
        return y.copy(), {"mode": "none", "note": f"cutoff {fc:g} Hz is not below the Nyquist limit {fs / 2:g} Hz: not filtered"}
    if len(y) < 16:
        return y.copy(), {"mode": "none", "note": "too few samples to filter"}
    from scipy.signal import butter, sosfiltfilt
    sos = butter(2, fc / (fs / 2.0), output="sos")
    jitter = float(np.max(np.abs(np.diff(t) - dt)) / dt)
    out = sosfiltfilt(sos, y, padtype="odd", padlen=min(len(y) - 1, int(3 * fs / fc)))
    info = {"mode": "butterworth", "order": 2, "zero_phase": True, "cutoff_hz": fc, "fs_hz": fs}
    if jitter > 0.1:
        info["note"] = f"sampling is uneven (worst step {jitter:.0%} off the median): filtered by sample index"
    return out, info


def _crossings(t: np.ndarray, y: np.ndarray, thr: float, ip: int | None = None) -> tuple[float, float, int, int]:
    ip = int(np.argmax(y)) if ip is None else ip
    if y[ip] < thr:                                    # the peak sample itself dipped (noise): start from the highest near it
        lo, hi = max(0, ip - 5), min(len(y), ip + 6)
        ip = lo + int(np.argmax(y[lo:hi]))
    i = ip
    while i > 0 and y[i - 1] >= thr:
        i -= 1
    if i == 0:
        ts = float(t[0])
    else:
        a, b = y[i - 1], y[i]
        ts = float(t[i - 1] + (thr - a) / (b - a) * (t[i] - t[i - 1])) if b != a else float(t[i])
    j = ip
    n = len(y)
    while j < n - 1 and y[j + 1] >= thr:
        j += 1
    if j == n - 1:
        te = float(t[-1])
    else:
        a, b = y[j], y[j + 1]
        te = float(t[j] + (a - thr) / (a - b) * (t[j + 1] - t[j])) if a != b else float(t[j])
    return ts, te, i, j


def quiet_level(ch: str, y: np.ndarray) -> float:
    """The ambient an absolute chamber-pressure channel reads before the burn (median of the record's first 2 %); 0 for every
    other channel, for a gauge channel, and for a record that starts inside the burn."""
    if ch != "pc":
        return 0.0
    b = float(np.median(y[: max(3, len(y) // 50)]))
    return b if 0.0 < b <= AMBIENT_MAX_PA and b < 0.5 * float(np.max(y)) else 0.0


def _tare_windows(t: np.ndarray, ts: float, te: float) -> tuple[np.ndarray, np.ndarray]:
    pre = t <= ts - TARE_MARGIN_S
    post = t >= te + max(TARE_MARGIN_S, 0.1 * (te - ts))
    return pre, post


def prepare(rec: Record, settings: Mapping[str, Any] | None = None) -> Prepared:
    s = dict(settings or {})
    t = np.asarray(rec.channels["time"], dtype=float)
    raw = {q: np.asarray(v, dtype=float) for q, v in rec.channels.items() if q != "time"}
    notes: list[str] = []
    burn = dict(s.get("burn") or {})
    frac = burn.get("threshold_fraction", DEFAULT_FRACTION)
    if isinstance(frac, bool) or not isinstance(frac, (int, float)) or not (0.0 < frac < 0.5):
        raise TestDataError("BAD_SETTING", "threshold_fraction must be between 0 and 0.5", field="burn.threshold_fraction")
    ch = burn.get("channel") or ("thrust" if "thrust" in raw else "pc" if "pc" in raw else "mdot" if "mdot" in raw else None)
    if ch is None or ch not in raw:
        raise TestDataError("NO_CHANNEL", "no thrust, chamber-pressure or mass-flow channel to detect the burn on",
                            fix="map thrust or chamber pressure", field="burn.channel")
    # despike and filter every channel
    sig = {q: noise_sigma(y) for q, y in raw.items()}
    despiked, proc, desp = {}, {}, {}
    finfo: dict[str, Any] = {}
    for q, y in raw.items():
        y2, k = hampel(y, sig[q]) if s.get("despike", True) else (y.copy(), 0)
        despiked[q] = k
        desp[q] = y2
        y3, info = lowpass(t, y2, s.get("filter"))
        proc[q] = y3
        finfo[q] = info
    # tare (thrust and tank mass), on a first detection
    tspec = dict(s.get("tare") or {})
    mode = tspec.get("mode", "auto")
    if mode not in ("auto", "constant", "linear", "window", "value", "none"):
        raise TestDataError("BAD_SETTING", f"tare mode {mode!r} unknown", field="tare.mode")
    base = proc[ch]
    y0 = base - (np.median(base[: max(3, len(base) // 50)]) if ch == "thrust" and mode != "none" else quiet_level(ch, base))
    ts, te, _, _ = _crossings(t, y0, frac * float(np.max(y0)))
    tare_info: dict[str, Any] = {"mode": "none", "channels": []}
    if mode != "none":
        pre, post = _tare_windows(t, ts, te)
        for q in ("thrust", "m_tank"):
            if q not in proc:
                continue
            y = proc[q]
            if mode == "value":
                v = tspec.get("value")
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise TestDataError("BAD_SETTING", "tare value must be a number", field="tare.value")
                off = np.full_like(y, float(v))
                how = f"value {float(v):g}"
            elif mode == "window":
                w = tspec.get("window_s")
                if not (isinstance(w, (list, tuple)) and len(w) == 2 and all(isinstance(x, (int, float)) for x in w) and w[0] < w[1]):
                    raise TestDataError("BAD_SETTING", "tare window_s must be [t0, t1] with t0 < t1", field="tare.window_s")
                m = (t >= w[0]) & (t <= w[1])
                if m.sum() < TARE_MIN_SAMPLES:
                    raise TestDataError("TARE_WINDOW", f"the tare window holds {int(m.sum())} samples (at least {TARE_MIN_SAMPLES})",
                                        field="tare.window_s")
                off = np.full_like(y, float(np.mean(raw[q][m])))
                how = f"mean of {w[0]:g}..{w[1]:g} s"
            else:
                npre, npost = int(pre.sum()), int(post.sum())
                if npre < TARE_MIN_SAMPLES:
                    off = np.zeros_like(y)
                    how = "none: fewer than 5 samples before the burn"
                    notes.append(f"{q}: not tared (no quiet record before the burn)")
                else:
                    a = float(np.mean(raw[q][pre]))
                    if mode in ("auto", "linear") and npost >= TARE_MIN_SAMPLES:
                        b = float(np.mean(raw[q][post]))
                        ta, tb_ = float(np.mean(t[pre])), float(np.mean(t[post]))
                        off = a + (b - a) * (t - ta) / (tb_ - ta)
                        how = f"linear between the means before ({npre} samples) and after ({npost}) the burn"
                    else:
                        off = np.full_like(y, a)
                        how = f"mean of {npre} samples before the burn"
            proc[q] = y - off
            raw[q] = raw[q] - off
            desp[q] = desp[q] - off
            tare_info["channels"].append({"channel": q, "how": how, "offset_start": float(off[0]), "offset_end": float(off[-1])})
        tare_info["mode"] = mode
    # final burn detection on the processed (tared) channel
    # threshold and crossings on the processed (despiked, zero-phase filtered) channel: a zero-phase filter leaves a ramp where it
    # is, and noise on a slow ignition or tail-off would otherwise move the crossing by several samples; a hard step is spread by
    # the filter's half-width (2-3 samples at the default cutoff), which is why the handles can be dragged
    yb = proc[ch]
    peak = float(np.max(yb))
    if not peak > 0:
        raise TestDataError("NO_BURN", f"the {ch} channel never rises above zero after the tare", field="burn")
    level = quiet_level(ch, yb)
    thr = level + frac * (peak - level)
    ts, te, i0, i1 = _crossings(t, yb, thr)
    manual = {"start": False, "end": False}
    slack = 1e-9 * max(1.0, abs(float(t[0])), abs(float(t[-1])))          # a handle at the very end of a shifted record, rounded
    for key in ("start_s", "end_s"):
        v = burn.get(key)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (t[0] - slack <= v <= t[-1] + slack):
            raise TestDataError("BAD_SETTING", f"{key} must be a time inside the record ({t[0]:g}..{t[-1]:g} s)", field=f"burn.{key}")
        v = min(max(float(v), float(t[0])), float(t[-1]))
        if key == "start_s":
            ts, manual["start"] = float(v), True
        else:
            te, manual["end"] = float(v), True
    if not te > ts:
        raise TestDataError("BAD_BURN", f"burn end {te:g} s is not after its start {ts:g} s", field="burn")
    i0 = int(np.searchsorted(t, ts, side="left"))
    i1 = int(np.searchsorted(t, te, side="right") - 1)
    tz = s.get("time_zero_s")
    shift = 0.0
    if tz is not None:
        shift = ts if tz == "burn_start" else tz
        if isinstance(shift, bool) or not isinstance(shift, (int, float)) or not math.isfinite(shift):
            raise TestDataError("BAD_SETTING", "time_zero_s must be a number or 'burn_start'", field="time_zero_s")
        shift = float(shift)
        t = t - shift
        ts, te = ts - shift, te - shift
    return Prepared(t=t, raw=raw, processed=proc, start_s=ts, end_s=te, start_index=i0, end_index=i1, burn_channel=ch,
                    threshold=thr, peak=peak, tare=tare_info, filter=finfo, despiked=despiked, noise_sigma=sig, manual=manual,
                    notes=notes, fraction=float(frac), baseline=level, time_shift_s=shift)


def window(t: np.ndarray, y: np.ndarray, ts: float, te: float) -> tuple[np.ndarray, np.ndarray]:
    """The samples inside [ts, te] with the two end points interpolated, for integrals over the burn."""
    m = (t > ts) & (t < te)
    tt = np.concatenate(([ts], t[m], [te]))
    yy = np.concatenate(([np.interp(ts, t, y)], y[m], [np.interp(te, t, y)]))
    return tt, yy


def integral(t: np.ndarray, y: np.ndarray, ts: float, te: float) -> float:
    tt, yy = window(t, y, ts, te)
    return float(np.trapezoid(yy, tt))
