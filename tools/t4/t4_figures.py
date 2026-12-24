"""Figures for results/T4 (PNG 300 dpi + SVG, PLAN 9). Called by tools/run_T4.py report.

Colours: categorical slots in fixed order (RX 540 = slot 1 blue, UHD 620 = slot 2 orange); analytic
references are grey dashed (FoilStudio convention: baseline grey dashed, current solid).
"""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402,F401
import numpy as np  # noqa: E402

import analytic  # noqa: E402
import post  # noqa: E402

SLOT = ["#2a78d6", "#eb6834", "#1baf7a"]
REF = "#52514e"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
TAG = "Nonreacting · preliminary · T4 spike"

plt.rcParams.update({
    "figure.facecolor": "#fcfcfb", "axes.facecolor": "#fcfcfb", "savefig.facecolor": "#fcfcfb",
    "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.spines.top": False,
    "axes.spines.right": False, "font.size": 9, "axes.titlesize": 10, "legend.frameon": False,
    "lines.linewidth": 1.6,
})


def gpu_label(m, run):
    g = next((x for x in m["gpus"] if x["run"] == run), {})
    return (g.get("label") or g.get("description") or run).replace("(TM)", "").replace("(R)", "")


def colour(m, run):
    g = next((x for x in m["gpus"] if x["run"] == run), {})
    return SLOT[0] if g.get("vendor") == "amd" else SLOT[1]


def save(fig, out: Path, name: str):
    out.mkdir(parents=True, exist_ok=True)
    fig.text(0.995, 0.005, TAG, ha="right", va="bottom", fontsize=7, color=INK2)
    fig.savefig(out / f"{name}.png", dpi=300, bbox_inches="tight")
    fig.savefig(out / f"{name}.svg", bbox_inches="tight")
    plt.close(fig)


def fig_sod(m, raw, out, jload):
    runs = [r for r in ("hp", "lp") if jload(raw / r / f"{r}_sod.json")]
    if not runs:
        return
    f64 = jload(raw / "cpu" / "sod_f64.json")
    fig, (a, b) = plt.subplots(2, 1, figsize=(6.5, 5.2), sharex=True, gridspec_kw={"height_ratios": [3, 1.4]})
    xs = np.linspace(0, 1, 2001)
    ex = analytic.sod_exact(xs)
    a.plot(xs, [s[0] for s in ex["profile"]], color=REF, ls="--", lw=1.2, label="exact Riemann solution")
    for r in runs:
        d = jload(raw / r / f"{r}_sod.json")
        s = post.sod(d)
        a.plot(s["x"], s["rho"], color=colour(m, r), lw=2.6 if r == "hp" else 1.1, label=f"{gpu_label(m, r)} (f32)")
        if f64:
            diff = np.abs(np.asarray(s["rho"]) - np.asarray(f64["U"]).reshape(d["nj"], d["ni"], 4)[..., 0].mean(axis=0))
            b.semilogy(s["x"], np.maximum(diff, 1e-12), color=colour(m, r), lw=1.0, label=gpu_label(m, r))
    a.set_ylabel("density")
    a.set_title("Sod shock tube, 400 cells, t = 0.2")
    a.legend(loc="upper right")
    b.axhline(1e-4, color=REF, ls="--", lw=1.0)
    b.text(0.01, 1.4e-4, "K3 limit 1e-4", color=INK2, fontsize=7)
    b.set_ylabel("|ρ f32 − ρ f64|")
    b.set_xlabel("x")
    save(fig, out, "sod")


def column_means(d):
    F = post.fields(d)
    h = np.diff(F["Y"], axis=0)
    hc = 0.5 * (h[:, :-1] + h[:, 1:])
    x = F["xc"].mean(axis=0)
    w = F["rho"] * F["u"] * hc
    return x, np.sum(F["M"] * w, axis=0) / np.sum(w, axis=0), np.sum(F["p"] * hc, axis=0) / np.sum(hc, axis=0)


def fig_nozzle(m, raw, out, jload):
    fig, (a, b) = plt.subplots(1, 2, figsize=(9, 3.4))
    g = 1.4
    xx = np.linspace(-8, 16, 600)
    hx = 1 + 0.004 * xx ** 2
    Mq = [analytic.mach_from_area(h, g, x > 0) for x, h in zip(xx, hx)]
    a.plot(xx, Mq, color=REF, ls="--", lw=1.2, label="quasi-1D isentropic")
    bp = analytic.back_pressure_for_shock(1.5, 1 + 0.004 * 256, g)
    xs = math.sqrt(0.5 / 0.004)
    pq = []
    for x, h in zip(xx, hx):
        if x < xs:
            pq.append(analytic.p_over_p0(analytic.mach_from_area(h, g, x > 0), g))
        else:
            pq.append(bp["p02_p01"] * analytic.p_over_p0(analytic.mach_from_area(h * bp["p02_p01"], g, False), g))
    b.plot(xx, pq, color=REF, ls="--", lw=1.2, label="quasi-1D, shock at A/A* = 1.5")
    for r in ("hp", "lp"):
        d = jload(raw / r / f"{r}_nozzle_q1d.json")
        if d:
            x, M, _ = column_means(d)
            a.plot(x, M, color=colour(m, r), lw=2.6 if r == "hp" else 1.1, label=gpu_label(m, r))
        d = jload(raw / r / f"{r}_nozzle_shock.json")
        if d:
            x, _, p = column_means(d)
            b.plot(x, p, color=colour(m, r), lw=2.6 if r == "hp" else 1.1, label=gpu_label(m, r))
    a.set(xlabel="x / throat half-height", ylabel="mass-averaged Mach", title="C-D nozzle, supersonic exit (GPU lines coincide)")
    b.set(xlabel="x / throat half-height", ylabel="p / p0 (section mean)", title="Same nozzle, normal shock")
    a.legend(loc="upper left")
    b.legend(loc="lower left")
    save(fig, out, "nozzle_q1d")


def fig_wedge(m, raw, out, jload):
    r = next((r for r in ("hp", "lp") if jload(raw / r / f"{r}_wedge.json")), None)
    if not r:
        return
    d = jload(raw / r / f"{r}_wedge.json")
    F = post.fields(d)
    w = post.wedge(d)
    fig, ax = plt.subplots(figsize=(6.5, 4.4))
    pc = ax.pcolormesh(F["X"], F["Y"], F["p"] / d["meta"]["p1"], cmap="cividis", shading="flat")
    cb = fig.colorbar(pc, ax=ax)
    cb.set_label("p / p∞")
    x = np.array([0, 1.5])
    ax.plot(x, x * math.tan(math.radians(w["beta_ref_deg"])), color="#fcfcfb", ls="--", lw=1.2,
            label=f"θ–β–M: β = {w['beta_ref_deg']:.2f}°")
    ax.plot(x, w["shock_intercept"] + x * math.tan(math.radians(w["beta_deg"])), color=SLOT[2], lw=1.0,
            label=f"fitted ({gpu_label(m, r)}): β = {w['beta_deg']:.2f}°")
    ax.set(xlabel="x", ylabel="y", title="Wedge, M = 2.5, θ = 15°", aspect="equal")
    ax.legend(loc="upper left", labelcolor=INK)
    ax.grid(False)
    save(fig, out, "wedge")


def fig_conical(m, raw, out, jload):
    r = next((r for r in ("hp", "lp") if jload(raw / r / f"{r}_conical15_25k.json")), None)
    if not r:
        return
    d = jload(raw / r / f"{r}_conical15_25k.json")
    if "U" not in d:
        return
    F = post.fields(d)
    fig, ax = plt.subplots(figsize=(8, 3.6))
    for s in (1, -1):  # mirrored half for a full image (UX-CF2)
        pc = ax.pcolormesh(F["X"], s * F["Y"], F["M"], cmap="viridis", shading="flat", vmin=0, vmax=float(F["M"].max()))
    cb = fig.colorbar(pc, ax=ax)
    cb.set_label("Mach")
    ax.set(xlabel="x / r_t", ylabel="r / r_t", title=f"15° conical nozzle, ε = 10, γ = 1.2, 25,600 cells ({gpu_label(m, r)})",
           aspect="equal")
    ax.grid(False)
    save(fig, out, "conical_mach_25k")


def fig_residuals(m, raw, out, jload):
    runs = [r for r in ("hp", "lp") if any(jload(raw / r / f"{r}_conical15_{p}.json") for p in ("25k",))]
    if not runs:
        return
    fig, axs = plt.subplots(1, len(runs), figsize=(4.6 * len(runs), 3.4), sharey=True, squeeze=False)
    for ax, r in zip(axs[0], runs):
        for k, p in enumerate(("25k", "100k", "200k")):
            d = jload(raw / r / f"{r}_conical15_{p}.json")
            if not d or not d.get("res_hist"):
                continue
            h = np.asarray([e[:2] for e in d["res_hist"]])
            ax.semilogy(h[:, 0], h[:, 1] / d["res_max5"], color=SLOT[k], lw=1.2, label=f"{p} ({d['ni'] * d['nj']:,} cells)")
        ax.axhline(1e-4, color=REF, ls="--", lw=1.0)
        ax.text(0.02, 1.25e-4, "4 orders", transform=ax.get_yaxis_transform(), color=INK2, fontsize=7)
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:.0f}k"))
        ax.set(xlabel="iteration", title=f"Conical nozzle, {gpu_label(m, r)}")
        ax.legend(loc="upper right")
    axs[0][0].set_ylabel("density residual / max of first 5 it")
    save(fig, out, "residuals")


def fig_timing(m, raw, out, jload):
    fig, (a, b) = plt.subplots(1, 2, figsize=(9, 3.3))
    for r in ("hp", "lp"):
        t = (m["runs"].get(r) or {}).get("timing") or {}
        ps = [p for p in ("25k", "100k", "200k") if t.get(p) and t[p].get("ms_per_iter")]
        if not ps:
            continue
        cells = [t[p]["cells"] for p in ps]
        a.plot(cells, [t[p]["ms_per_iter"] for p in ps], color=colour(m, r), marker="o", ms=5, label=gpu_label(m, r))
        b.plot(cells, [t[p]["total_s"] / 60 for p in ps], color=colour(m, r), marker="o", ms=5, label=gpu_label(m, r))
    a.set(xlabel="cells", ylabel="ms per iteration", title="Time per iteration (2-stage RK)")
    for ax in (a, b):
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:.0f}k"))
    b.set(xlabel="cells", ylabel="minutes", title="Time to converge (or to the f32 floor)")
    for ax in (a, b):
        ax.set_ylim(bottom=0)
        ax.legend(loc="upper left")
    save(fig, out, "timing")


def make_all(m, raw: Path, out: Path, jload):
    for f in (fig_sod, fig_nozzle, fig_wedge, fig_conical, fig_residuals, fig_timing):
        try:
            f(m, raw, out, jload)
            print(f"figure {f.__name__}: ok")
        except Exception as e:  # a missing case must not stop the other figures
            print(f"figure {f.__name__}: skipped ({type(e).__name__}: {e})")
