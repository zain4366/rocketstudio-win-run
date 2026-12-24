"""Design diff (EXP-04, UX-DF1; T17): two projects or two versions of one, compared.

  changed inputs   every input leaf of every module (keys in sorted order, list items by index) whose value differs, with the
                   old and the new value; an input that exists on one side only is "absent" on the other. Numbers are the
                   project's own SI values; the display kind comes from the SI suffix of the key (as the input sheet does)
  key results      the solved results both sides hold, from their stored result records (never recomputed): new, old and
                   new - old, with which direction is better where one is
  overlays         the flight altitude and the solid motor's thrust against time of both sides, when stored, sampled on one time
                   base for drawing; the rocket outlines of both designs (rocketstudio.design.scene) for the overlaid side views

The only arithmetic on results is new - old (and the linear sampling of stored curves for the overlay plots).
"""

from __future__ import annotations

import math
import re
from typing import Any

SUFFIX = (("_m_s2", "acceleration"), ("_m_s", "speed"), ("_Pa", "pressure"), ("_Ns", "impulse"), ("_kg", "mass"), ("_K", "temperature"),
          ("_N", "thrust"), ("_s", "time"), ("_m", "length"), ("_rad", "angle"), ("_deg", "angle"))
ABSENT = "<absent>"
# (id, label, module, path in result values, display kind, which way is better, options)
KPIS = [
    ("apogee", "Apogee (AGL)", "flight", ("summary", "apogee_agl_m"), "apogee", None, None),
    ("max_speed", "Max speed", "flight", ("summary", "max_speed_m_s"), "speed", None, None),
    ("rail_exit", "Rail-exit speed", "flight", ("summary", "rail_exit_speed_m_s"), "speed", "higher", None),
    ("min_margin", "Min stability margin", "flight", ("summary", "min_stability_margin_cal"), "stability", "higher", None),
    ("max_q", "Max-Q", "flight", ("summary", "max_q_Pa"), "pressure", "lower", "kpa"),
    ("landing", "Landing distance", "flight", ("summary", "landing_distance_m"), "altitude", "lower", None),
    ("descent", "Descent rate (main)", "flight", ("summary", "main_descent_m_s"), "speed", None, None),
    ("flight_time", "Flight time", "flight", ("summary", "flight_time_s"), "time", None, None),
    ("liftoff_mass", "Lift-off mass", "flight", ("summary", "liftoff_mass_kg"), "mass", "lower", None),
    ("structure_mass", "Structure mass", "design", ("structure", "mass_kg"), "mass", "lower", None),
    ("length", "Length", "design", ("length_m",), "length", None, None),
    ("total_impulse", "Total impulse", "solid", ("nominal", "total_impulse_Ns"), "impulse", None, None),
    ("isp", "Delivered Isp", "solid", ("summary", "isp_vac_s"), "isp", "higher", None),
    ("mc_apogee_sd", "Apogee 1σ (Monte Carlo)", "mc", ("stats", "apogee_agl_m", "sd"), "apogee", "lower", None),
]


def kind_of_key(key: str) -> str | None:
    leaf = key.split(".")[-1].split("[")[0]
    for s, k in SUFFIX:
        if leaf.endswith(s):
            return k
    return None


def flat_inputs(doc: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}

    def walk(x, p):
        if isinstance(x, dict):
            for k in sorted(x):
                walk(x[k], f"{p}.{k}" if p else str(k))
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{p}[{i}]")
        else:
            out[p] = x

    for m, d in sorted((doc.get("modules") or {}).items()):
        walk((d or {}).get("inputs") or {}, m)
    return out


_TOKEN = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def humanize(path: str, doc: dict | None) -> str:
    """A readable name for an input path: components of the rocket by their names (Body tube › Parachute › diameter), list
    items counted from 1, unit suffixes left out (the value carries its unit)."""
    parts = [(a, int(b) if b else None) for a, b in _TOKEN.findall(path)]
    out: list[str] = []
    node: Any = (doc or {}).get("modules") or {}
    first = True
    for name, idx in parts:
        if idx is not None:
            node = node[idx] if isinstance(node, list) and idx < len(node) else None
            if isinstance(node, dict) and node.get("name") and node.get("type"):
                if out and out[-1] == "children":
                    out.pop()
                out.append(str(node["name"]))
            else:
                out.append(f"item {idx + 1}")
            continue
        node = node.get(name) if isinstance(node, dict) else None
        if first:
            out.append({"design": "Rocket", "environment": "Launch site", "flight": "Flight", "recovery": "Recovery", "solid": "Solid motor",
                        "motor_library": "Motors", "mc": "Monte Carlo", "aero": "Aerodynamics"}.get(name, name))
            first = False
            if isinstance(node, dict) and "inputs" in node:
                node = node["inputs"]
            continue
        if name in ("rocket", "inputs"):
            continue
        leaf = name
        for suf, _ in SUFFIX:
            if leaf.endswith(suf) and len(leaf) > len(suf):
                leaf = leaf[: -len(suf)]
                break
        out.append(leaf.replace("_", " "))
    return " › ".join(x for x in out if x)


def _get(values: dict | None, path: tuple) -> Any:
    x = values
    for k in path:
        if not isinstance(x, dict):
            return None
        x = x.get(k)
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _series(values: dict | None, var: str) -> tuple[list, list] | None:
    s = (values or {}).get("series") or {}
    t, y = s.get("t"), (s.get("vars") or {}).get(var)
    return (t, y) if t and y else None


def _status(doc: dict, mid: str) -> str:
    r = (doc.get("results") or {}).get(mid)
    return "absent" if not r else r.get("status") or "absent"


def diff(doc_a: dict, doc_b: dict, label_a: str = "A", label_b: str = "B", stale_a: dict | None = None, stale_b: dict | None = None) -> dict:
    """doc_a: the baseline (old), doc_b: the current (new); project documents as saved (rocketstudio.io.project_file)."""
    fa, fb = flat_inputs(doc_a), flat_inputs(doc_b)
    changed = []
    for p in sorted(set(fa) | set(fb)):
        a, b = fa.get(p, ABSENT), fb.get(p, ABSENT)
        if a == b:
            continue
        row = {"path": p, "label": humanize(p, doc_b if p in fb else doc_a), "module": p.split(".")[0].split("[")[0], "old": a, "new": b,
               "kind": kind_of_key(p)}
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
            row["delta"] = b - a
        changed.append(row)
    ra = {m: (r or {}).get("values") for m, r in (doc_a.get("results") or {}).items()}
    rb = {m: (r or {}).get("values") for m, r in (doc_b.get("results") or {}).items()}
    kpis = []
    for kid, lab, mod, path, kind, better, opt in KPIS:
        a, b = _get(ra.get(mod), path), _get(rb.get(mod), path)
        if a is None and b is None:
            continue
        row = {"id": kid, "label": lab, "module": mod, "kind": kind, "better": better, "opts": opt, "old": a, "new": b,
               "stale_old": bool((stale_a or {}).get(mod)), "stale_new": bool((stale_b or {}).get(mod))}
        if a is not None and b is not None:
            d = b - a
            row["delta"] = d
            row["verdict"] = "same" if d == 0 else (None if better is None else ("better" if (d > 0) == (better == "higher") else "worse"))
        kpis.append(row)
    overlays = []
    for mod, var, ylab, ykind, title in (("flight", "altitude", "Altitude AGL", "apogee", "Altitude against time"),
                                         ("solid", None, "Thrust", "thrust", "Thrust against time")):
        if mod == "flight":
            sa, sb = _series(ra.get(mod), var), _series(rb.get(mod), var)
        else:
            ca, cb = ((ra.get(mod) or {}).get("curves") or {}), ((rb.get(mod) or {}).get("curves") or {})
            sa = (ca.get("t_s"), ca.get("thrust_amb_N")) if ca.get("t_s") else None
            sb = (cb.get("t_s"), cb.get("thrust_amb_N")) if cb.get("t_s") else None
        if sa or sb:
            # one time base for drawing both curves on one plot (the page's chart needs a shared x): each curve sampled at 400 times
            # by linear interpolation of its own stored points; the stored results themselves are not changed
            import numpy as np
            t_end = max(float(x[0][-1]) for x in (sa, sb) if x)
            grid = np.linspace(0.0, t_end, 400)

            def on_grid(sv):
                if not sv:
                    return None
                t, y = np.asarray(sv[0], float), np.asarray(sv[1], float)
                out = np.interp(grid, t, y, left=np.nan, right=np.nan)
                return [None if not math.isfinite(v) else float(v) for v in out]
            overlays.append({"id": f"{mod}.{var or 'thrust'}", "title": title, "ylabel": ylab, "ykind": ykind, "t": [float(v) for v in grid],
                             "baseline": {"name": label_a, "values": on_grid(sa)} if sa else None,
                             "current": {"name": label_b, "values": on_grid(sb)} if sb else None})
    outlines = {}
    for side, doc in (("old", doc_a), ("new", doc_b)):
        d = ((doc.get("modules") or {}).get("design") or {}).get("inputs")
        if d:
            try:
                from ..design import scene
                sc = scene.build(d)
                outlines[side] = {"length_m": sc.get("length_m"), "max_radius_m": sc.get("max_radius_m"),
                                  "parts": [{"id": it.get("id"), "type": it.get("type"), "shapes": it.get("shapes") or [], "fins": it.get("fins") or []}
                                            for it in sc.get("side") or [] if not it.get("hidden")]}
            except Exception:  # noqa: BLE001 - a design the scene cannot draw leaves the side view out
                outlines[side] = None
    return {"label_old": label_a, "label_new": label_b, "changed": changed, "kpis": kpis, "overlays": overlays, "outlines": outlines,
            "modules_old": {m: _status(doc_a, m) for m in (doc_a.get("modules") or {})},
            "modules_new": {m: _status(doc_b, m) for m in (doc_b.get("modules") or {})}}
