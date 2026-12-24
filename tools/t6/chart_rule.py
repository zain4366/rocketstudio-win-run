"""Pre-registered chart-library decision rule (amendment A8, RQ10, ADR-008). Standard library only.

Written in the `T6: checks` commit, before any benchmark number existed. tools/run_T6.py report
applies it to results/T6/bench/bench.json; verify_T6 C1 applies it again and checks that ADR-008
and the plot component (UX-C10) follow its result.

Line, time and scatter plots (UX-C10 main use; linked hover UX-X2)
  1. Measured in WebView2 on the Intel UHD 620 with 4 linked plots x 10,000 points each, three
     runs per library; a library's figure is its WORST run.
  2. Eligible: pan/zoom >= 30 fps AND linked hover >= 30 fps (UX-PF1, PLAN 8.11), and no error.
  3. Chosen: the eligible library with the smallest shipped bundle (bytes of its vendored files;
     smaller means faster start-up, UX-S2, and a smaller installer). No eligible library -> no
     decision (failure report, PLAN 14.2).

Histograms, heat maps and contours (A8: "Plotly partial bundle or ECharts")
  1. Capable: renders a histogram (5,000 samples), a heat map (200 x 200) and a contour plot
     (200 x 200) with the library's own built-in series types, without error.
  2. Chosen: among capable libraries, the lowest median total render time over three runs; if the
     two are within 20 % of each other, the smaller bundle. None capable -> no decision.
"""

from __future__ import annotations

FPS_MIN = 30.0
POINTS = 10_000
PLOTS = 4
RUNS = 3
TIE = 0.20
LINE_CANDIDATES = ("uplot", "plotly", "echarts")
FIELD_CANDIDATES = ("plotly", "echarts")


def _worst(runs: list[dict], key: str) -> float | None:
    vals = [r.get(key) for r in runs]
    if not vals or any(not isinstance(v, (int, float)) for v in vals):
        return None
    return float(min(vals))


def line_decision(bench: dict) -> dict:
    rows = []
    for lib in LINE_CANDIDATES:
        d = (bench.get("libs") or {}).get(lib) or {}
        runs = [r for r in d.get("runs", []) if isinstance(r, dict)]
        pz, hv = _worst(runs, "panzoom_fps"), _worst(runs, "hover_fps")
        err = d.get("error") or next((r.get("error") for r in runs if r.get("error")), None)
        setup_ok = (d.get("plots") == PLOTS and d.get("points") == POINTS and len(runs) >= RUNS)
        elig = bool(setup_ok and not err and pz is not None and hv is not None
                    and pz >= FPS_MIN and hv >= FPS_MIN)
        rows.append({"lib": lib, "version": d.get("version"), "bundle_bytes": d.get("bundle_bytes"),
                     "runs": len(runs), "panzoom_fps_worst": pz, "hover_fps_worst": hv,
                     "setup_ok": setup_ok, "error": err, "eligible": elig})
    elig = [r for r in rows if r["eligible"] and isinstance(r["bundle_bytes"], int)]
    chosen = min(elig, key=lambda r: r["bundle_bytes"])["lib"] if elig else None
    return {"rule": "eligible = worst-of-3 pan/zoom and linked-hover fps >= 30; chosen = smallest bundle",
            "rows": rows, "chosen": chosen}


def field_decision(bench: dict) -> dict:
    rows = []
    for lib in FIELD_CANDIDATES:
        d = ((bench.get("fields") or {}).get(lib)) or {}
        runs = [r for r in d.get("runs", []) if isinstance(r, dict)]
        capable = bool(runs) and all(r.get("histogram_ok") and r.get("heatmap_ok") and r.get("contour_ok")
                                     for r in runs)
        totals = sorted(float(r["total_ms"]) for r in runs if isinstance(r.get("total_ms"), (int, float)))
        med = totals[len(totals) // 2] if totals else None
        rows.append({"lib": lib, "bundle_bytes": (bench.get("libs") or {}).get(lib, {}).get("bundle_bytes"),
                     "capable": capable, "median_total_ms": med, "runs": len(runs),
                     "notes": d.get("notes")})
    cap = [r for r in rows if r["capable"] and r["median_total_ms"] is not None]
    chosen = None
    if len(cap) == 1:
        chosen = cap[0]["lib"]
    elif len(cap) == 2:
        a, b = sorted(cap, key=lambda r: r["median_total_ms"])
        if b["median_total_ms"] <= a["median_total_ms"] * (1 + TIE):
            chosen = min(cap, key=lambda r: r["bundle_bytes"] or 1 << 62)["lib"]
        else:
            chosen = a["lib"]
    return {"rule": "capable = built-in histogram + heat map + contour; chosen = fastest median total "
                    "render (within 20 %: smaller bundle)", "rows": rows, "chosen": chosen}


def decide(bench: dict) -> dict:
    return {"line": line_decision(bench), "field": field_decision(bench)}
