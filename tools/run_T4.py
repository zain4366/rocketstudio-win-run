"""T4 CFD spike: helper steps for tools/run_T4.ps1 (laptop) and the report (cloud or laptop).

Subcommands
  gpuinfo   parse results/T4/raw/dxdiag.txt + gpu_info_ps.json -> raw/gpu_info.json  (stdlib)
  cpuref    NumPy f64 (and f32) run of the Sod case the GPU ran -> raw/cpu/sod_f64.json (numpy)
  pack      gzip raw/<run>/*.json in place                                          (stdlib)
  report    metrics.json, summary tables, figures (numpy; matplotlib for figures)

Raw layout (written by app/gpu-spike via app/ui/gpu/spike.js):
  raw/<run>/<run>_adapters.json, <run>_<case>.json, <run>_conical15_<preset>.json, <run>_sod_case.json,
  progress.log, gpu_mem.json, finished.json      run = hp (high-performance) | lp (low-power)
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "t4"))
OUT = Path(os.environ.get("RS_T4_RESULTS", ROOT / "results" / "T4"))  # override for cloud tests only
RAW = OUT / "raw"
FIG = OUT / "figures"
RUNS = ("hp", "lp")
PRESETS = ("25k", "100k", "200k")
CASES = ("sod", "nozzle_q1d", "nozzle_shock", "wedge")


def jload(p: Path):
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    gz = p.with_suffix(p.suffix + ".gz")
    if gz.is_file():
        with gzip.open(gz, "rt", encoding="utf-8") as f:
            return json.load(f)
    return None


# ------------------------------------------------------------------ gpuinfo

def read_text_any(p: Path) -> str:
    b = p.read_bytes()
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16")
    for enc in ("utf-8", "cp1252"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("latin-1")


def parse_dxdiag(text: str) -> list[dict]:
    """Every 'Card name:' block in the Display Devices and Render Devices sections."""
    out, cur, section = [], None, ""
    for line in text.splitlines():
        s = line.strip()
        if re.fullmatch(r"-{3,}", s):
            continue
        if s in ("Display Devices", "Render Devices", "Sound Devices", "Video Capture Devices"):
            section = s
            continue
        m = re.match(r"([A-Za-z ]+):\s*(.*)$", s)
        if not m or section not in ("Display Devices", "Render Devices"):
            continue
        k, v = m.group(1).strip(), m.group(2).strip()
        if k == "Card name":
            cur = {"section": section, "card_name": v}
            out.append(cur)
        elif cur is not None and k in ("Manufacturer", "Chip type", "Dedicated Memory", "Shared Memory",
                                       "Display Memory", "Driver Version", "Device Type", "Driver Date/Size"):
            cur[k.lower().replace(" ", "_").replace("/", "_")] = v
    for c in out:
        for k in ("dedicated_memory", "shared_memory", "display_memory"):
            mm = re.match(r"([\d.]+)\s*MB", c.get(k, ""))
            c[k + "_bytes"] = int(float(mm.group(1)) * 2**20) if mm else None
    return out


def cmd_gpuinfo() -> int:
    dx = RAW / "dxdiag.txt"
    ps = jload(RAW / "gpu_info_ps.json") or {}
    cards = parse_dxdiag(read_text_any(dx)) if dx.is_file() else []
    info = {"dxdiag": cards, **ps}
    (RAW / "gpu_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    for c in cards:
        print(f"{c['section']}: {c['card_name']}: dedicated {c.get('dedicated_memory')}, shared {c.get('shared_memory')}")
    for r in ps.get("registry", []):
        q = r.get("qw_memory_size")
        print(f"registry {r.get('key')}: {r.get('driver_desc')}: {q / 2**30:.2f} GiB" if isinstance(q, (int, float)) and q
              else f"registry {r.get('key')}: {r.get('driver_desc')}: no memory size")
    return 0


# ------------------------------------------------------------------ cpuref

def cmd_cpuref() -> int:
    import numpy as np
    import euler_ref
    case = None
    for run in RUNS:
        case = jload(RAW / run / f"{run}_sod_case.json")
        if case:
            break
    if not case:
        print("no <run>_sod_case.json in raw/hp or raw/lp (run the GPU stage first)")
        return 1
    (RAW / "cpu").mkdir(parents=True, exist_ok=True)
    for dt, tag in ((np.float64, "f64"), (np.float32, "f32")):
        cs, hist, rmax, secs = euler_ref.run(case, dt)
        res = {"case": "sod", "dtype": tag, "ni": cs.ni, "nj": cs.nj, "seconds": secs,
               "U": [float(x) for x in cs.U.reshape(-1)]}
        (RAW / "cpu" / f"sod_{tag}.json").write_text(json.dumps(res), encoding="utf-8")
        print(f"sod NumPy {tag}: {case['steps']} steps in {secs:.2f} s")
    return 0


# ------------------------------------------------------------------ pack

def cmd_pack() -> int:
    n = 0
    for p in sorted(RAW.rglob("*.json")):
        if p.name in ("gpu_info.json", "gpu_info_ps.json"):
            continue
        with gzip.open(p.with_suffix(".json.gz"), "wt", encoding="utf-8", compresslevel=9) as f:
            f.write(p.read_text(encoding="utf-8"))
        p.unlink()
        n += 1
    print(f"packed {n} files")
    return 0


# ------------------------------------------------------------------ report

def code_hash() -> str:
    import verify_T4
    return verify_T4.code_hash()


def vendor_of(ad) -> str:
    v = ((ad or {}).get("chosen") or {}).get("vendor", "")
    return v.lower()


def match_dxdiag(cards, vendor):
    key = {"amd": ("amd", "radeon", "advanced micro"), "intel": ("intel",)}.get(vendor, (vendor,))
    for c in cards:
        name = (c.get("card_name", "") + " " + c.get("manufacturer", "")).lower()
        if any(k in name for k in key):
            return c
    return {}


def match_registry(reg, vendor):
    key = {"amd": ("amd", "radeon"), "intel": ("intel",)}.get(vendor, (vendor,))
    for r in reg or []:
        if any(k in str(r.get("driver_desc", "")).lower() for k in key):
            return r
    return {}


def gpu_entry(run, ad, info):
    vendor = vendor_of(ad)
    ch = (ad or {}).get("chosen") or {}
    card = match_dxdiag(info.get("dxdiag", []), vendor)
    reg = match_registry(info.get("registry"), vendor)
    ded = card.get("dedicated_memory_bytes")
    qw = reg.get("qw_memory_size")
    vram = qw if isinstance(qw, (int, float)) and qw and qw > 0 else ded
    shared = card.get("shared_memory_bytes")
    if vendor == "amd":
        budget, kind = vram, "dedicated VRAM"
    else:
        budget, kind = shared, "shared system memory (dxdiag)"
    return {"run": run, "vendor": vendor, "description": ch.get("description") or card.get("card_name"),
            "architecture": ch.get("architecture"), "label": card.get("card_name") or reg.get("driver_desc"),
            "driver": reg.get("driver_version") or card.get("driver_version"), "vram_dedicated_bytes": vram,
            "dxdiag_dedicated_bytes": ded, "registry_memory_bytes": qw, "shared_bytes": shared,
            "memory_budget_bytes": budget, "memory_budget_kind": kind, "limits": ch.get("limits"),
            "features": ch.get("features"), "is_fallback": ch.get("isFallback"),
            "adapters_seen": {k: (v or {}).get("description") or (v or {}).get("vendor")
                              for k, v in ((ad or {}).get("adapters") or {}).items()}}


def gpu_mem_peak(mem, t0, t1):
    """Peak per-process GPU memory (dedicated, shared) summed over the spike's WebView2 processes,
    over the samples taken while one case ran."""
    if not mem:
        return None, None
    by_t = {}
    for s in mem.get("samples", []):
        t = s.get("t_ms")
        if t is None or not (t0 <= t <= t1):
            continue
        d = by_t.setdefault(t, {"dedicated": 0, "shared": 0})
        d[s["kind"]] += s["bytes"]
    if not by_t:
        return None, None
    return max(v["dedicated"] for v in by_t.values()), max(v["shared"] for v in by_t.values())


def timing_entry(d, mem):
    import post
    drop, _ = post.res_drop(d)
    conv = d.get("status") == "converged"
    ded, sh = gpu_mem_peak(mem, d.get("t_start_ms", 0), d.get("t_end_ms", 0))
    it4 = d.get("it_floor") if conv else None
    return {"cells": d["ni"] * d["nj"], "ni": d["ni"], "nj": d["nj"], "ms_per_iter": d.get("ms_per_iter"),
            "status": d.get("status"), "iters_run": d.get("iters"), "iters_to_4": it4 if conv else d.get("it_floor"),
            "reached_4_orders": conv, "res_drop_orders": drop,
            "total_s": (d.get("ms_floor") or d.get("total_ms") or 0) / 1000.0, "run_s": (d.get("total_ms") or 0) / 1000.0,
            "mem_alloc_bytes": d.get("mem_bytes"), "bytes_per_cell": d.get("mem_bytes") / (d["ni"] * d["nj"]),
            "mem_peak_dedicated_bytes": ded, "mem_peak_shared_bytes": sh}


def extrap3d(gpus, timing):
    """3-D inviscid 2,183,040-cell extrapolation from the measured 2-D numbers (RX 540)."""
    cells = 2_183_040
    hp = next((r for r, g in gpus.items() if g.get("vendor") == "amd"), None)
    t = (timing.get(hp) or {}).get("200k") if hp else None
    g = gpus.get(hp, {}) if hp else {}
    if not t or not t.get("ms_per_iter"):
        return None
    ns_cell_2d = t["ms_per_iter"] * 1e6 / t["cells"]
    b2d = t["bytes_per_cell"]
    # 3-D structured: 5 conserved variables instead of 4, three face families instead of two
    b3d_struct = b2d * (5 / 4) * (5 / 4)
    # unstructured (vehicle with fins): face list with owner/neighbour indices, ~3 faces per cell,
    # gradient storage for MUSCL (5 vars x 3 components) and limiter (estimate; checked up to 500 B/cell)
    b3d_unstr = 3 * (20 + 16 + 8) + 4 * (5 + 5) + 60 + 20 + 16 + 8
    work = (3 / 2) * (5 / 4)          # flux work per cell: 3 vs 2 face families, 5 vs 4 variables
    indirect = 1.6                   # gather/scatter penalty of unstructured indexing (assumed)
    ms_struct = ns_cell_2d * work * cells / 1e6
    ms_unstr = ms_struct * indirect
    it200 = t.get("iters_to_4") or t.get("iters_run")
    # iterations scale with the number of cells along the flow (explicit, no multigrid); 2-D 200k
    # preset has 896 cells along the nozzle. Assume ~1.5x that along a vehicle plus wake.
    it3d = it200 * 1.5
    mem_central = b3d_unstr * cells
    vram = g.get("vram_dedicated_bytes") or g.get("memory_budget_bytes")
    time_central = ms_unstr * it3d / 60000.0
    sens = {"time_min_at_plan_cap_unstructured": ms_unstr * 1.5 * 50000 / 60000.0,
            "time_min_at_plan_cap_structured": ms_struct * 1.5 * 50000 / 60000.0,
            "iters_for_30_min_unstructured": 30 * 60000.0 / ms_unstr,
            "iters_for_30_min_structured": 30 * 60000.0 / ms_struct,
            "mem_frac_at_500_B_per_cell": 500 * cells / vram if vram else None}
    return {
        "sensitivity": sens,
        "cells": cells, "based_on": f"{g.get('label')} 200k preset", "ns_per_cell_iter_2d": ns_cell_2d,
        "bytes_per_cell_2d": b2d, "bytes_per_cell_3d_structured": b3d_struct, "bytes_per_cell_3d_unstructured": b3d_unstr,
        "mem_bytes_structured": b3d_struct * cells, "mem_bytes": mem_central, "mem_frac": mem_central / vram if vram else None,
        "ms_per_iter_structured": ms_struct, "ms_per_iter": ms_unstr, "iters": it3d,
        "time_min_structured": ms_struct * it3d / 60000.0, "time_min": time_central,
        "assumptions": [
            "Same scheme (HLLC, MUSCL-minmod, 2-stage RK, local time stepping), f32, inviscid, one species (RPL's case is 3-D inviscid).",
            "Cost per cell-iteration scales with face families x variables: x(3/2)(5/4) = 1.875 over the measured 2-D value.",
            "Unstructured indexing (needed for fins) costs x1.6 more (gathers through face lists); memory 3 faces/cell with "
            "owner/neighbour indices, gradients and limiter: about %.0f B/cell (an estimate; the memory verdict is "
            "checked up to 500 B/cell)." % b3d_unstr,
            "Iterations to converge = 1.5 x the measured 200k 2-D count (more cells along a vehicle plus wake; no multigrid). "
            "If the 2-D runs stalled at the f32 floor, the stall iteration is used.",
            "Memory bandwidth bound, as in 2-D; no time for meshing, which RPL's case also needed (weeks of 3-D grid work).",
            "VRAM from dxdiag/registry; Windows, the desktop and WebView2 also use part of it.",
        ],
    }


def build_metrics() -> dict:
    import post
    info = jload(RAW / "gpu_info.json") or {}
    gpus, runs, timing = {}, {}, {}
    f64 = jload(RAW / "cpu" / "sod_f64.json")
    for run in RUNS:
        d = RAW / run
        ad = jload(d / f"{run}_adapters.json")
        if not ad:
            continue
        gpus[run] = gpu_entry(run, ad, info)
        mem = jload(d / "gpu_mem.json")
        rr = {}
        for c in CASES:
            dump = jload(d / f"{run}_{c}.json")
            if not dump:
                continue
            m = {k: v for k, v in post.POST[c](dump).items() if not isinstance(v, list)}  # profiles go to figures
            m.update({"status": dump.get("status"), "ms_per_iter": dump.get("ms_per_iter"),
                      "run_s": (dump.get("total_ms") or 0) / 1000.0, "cells": dump["ni"] * dump["nj"]})
            if c == "sod" and f64:
                m.update(post.sod_vs_ref(dump, f64))
            rr[c] = m
        tt = {}
        for p in PRESETS:
            dump = jload(d / f"{run}_conical15_{p}.json")
            if not dump:
                continue
            tt[p] = timing_entry(dump, mem)
            m = post.conical(dump)
            m["status"] = dump.get("status")
            tt[p]["conical"] = m
            if p == "100k":
                rr["conical15"] = m
        rr["timing"] = tt
        runs[run] = rr
        timing[run] = tt
    x = extrap3d(gpus, timing)
    m = {"task": "T4", "code_hash": code_hash(), "gpus": list(gpus.values()), "runs": runs,
         "gpu_info": {"dxdiag": info.get("dxdiag"), "registry": info.get("registry"), "wmi": info.get("wmi"),
                      "ram_bytes": info.get("ram_bytes"), "os": info.get("os")}}
    if x:
        keep = x["time_min"] < 30.0 and (x["mem_frac"] or 1.0) < 0.70
        m["extrap3d"] = x
        m["cfd05"] = {"rule": "keep CFD-05 as P3 stretch only if the extrapolated 3-D inviscid steady case is < 30 min "
                              "and < 70 % of VRAM (PLAN 4.4)", "time_min": x["time_min"], "vram_frac": x["mem_frac"],
                      "keep": keep, "decision": "P3 stretch" if keep else "backlog"}
    return m


def fmt(x, f="{:.4g}"):
    return "-" if x is None else (f.format(x) if isinstance(x, (int, float)) else str(x))


def summary_tables(m) -> str:
    """Generated part of summary.md: checks table, GPUs, analytic cases, timings, 3-D extrapolation."""
    import verify_T4 as v
    ctx = v.Ctx(m)
    checks = [("K1", "GPU inventory", v.check_k1), ("K2", "Sod vs exact (f32 GPU)", v.check_k2),
              ("K3", "Sod f32 GPU vs f64 CPU", v.check_k3), ("K4", "quasi-1D nozzle", v.check_k4),
              ("K5", "normal shock position", v.check_k5), ("K6", "15 deg conical nozzle", v.check_k6),
              ("K7", "wedge oblique shock", v.check_k7), ("K8", "timings 25k/100k/200k", v.check_k8),
              ("K9", "memory <= 70 %", v.check_k9), ("K10", "3-D extrapolation + CFD-05 rule", v.check_k10)]
    L = ["## Checks (verify_T4; K11 'results current' is checked on the committed files)", "",
         "| Check | Result | Measured |", "|---|---|---|"]
    for cid, label, fn in checks:
        try:
            ok, msg = fn(ctx)
        except Exception as e:
            ok, msg = False, f"error {e}"
        L.append(f"| {cid} {label} | {'PASS' if ok else 'FAIL'} | {msg.replace('|', '/')} |")
    L += ["", "## GPUs", "", "| Run | WebGPU adapter | Driver | Dedicated VRAM | Shared | Budget for SET-07 | maxBufferSize | maxStorageBufferBindingSize |",
          "|---|---|---|---|---|---|---|---|"]
    gib = lambda b: "-" if not b else f"{b / 2**30:.2f} GiB"
    for g in m["gpus"]:
        lim = g.get("limits") or {}
        L.append(f"| {g['run']} | {g.get('description') or g.get('label')} ({g.get('vendor')}, {g.get('architecture')}) | {g.get('driver')} | "
                 f"{gib(g.get('vram_dedicated_bytes'))} | {gib(g.get('shared_bytes'))} | {gib(g.get('memory_budget_bytes'))} ({g.get('memory_budget_kind')}) | "
                 f"{gib(lim.get('maxBufferSize'))} | {gib(lim.get('maxStorageBufferBindingSize'))} |")
    L += ["", "## Analytic cases (each GPU)", "",
          "| Case | Quantity | Reference | " + " | ".join(g.get("label") or g["run"] for g in m["gpus"]) + " |",
          "|---|---|---|" + "---|" * len(m["gpus"])]
    rows = [("sod", "shock / contact error (cells)", lambda c: "0", lambda c: f"{c['shock_err_cells']:.2f} / {c['contact_err_cells']:.2f}"),
            ("sod", "L1(rho)", lambda c: "exact", lambda c: f"{c['l1_rho']:.2e}"),
            ("sod", "max / L1 vs NumPy f64", lambda c: "same scheme", lambda c: f"{c.get('f64_linf', float('nan')):.1e} / {c.get('f64_l1', float('nan')):.1e}"),
            ("nozzle_q1d", "exit Mach (mass-avg)", lambda c: f"{c['mach_exit_ref']:.4f}", lambda c: f"{c['mach_exit']:.4f} ({100 * c['mach_rel_err']:+.2f} %)"),
            ("nozzle_q1d", "Cd / mass balance", lambda c: "1 / 0", lambda c: f"{c['cd']:.5f} / {100 * c['mass_balance']:+.3f} %"),
            ("nozzle_shock", "shock x", lambda c: f"{c['x_shock_ref']:.3f}", lambda c: f"{c['x_shock']:.3f}"),
            ("wedge", "beta (deg)", lambda c: f"{c['beta_ref_deg']:.2f}", lambda c: f"{c['beta_deg']:.2f}"),
            ("wedge", "p2/p1", lambda c: f"{c['p_ratio_ref']:.4f}", lambda c: f"{c['p_ratio']:.4f}"),
            ("conical15", "exit Mach on cap (100k)", lambda c: f"{c['mach_ref']:.4f}", lambda c: f"{c['mach_exit']:.4f} ({100 * c['mach_rel_err']:+.2f} %)"),
            ("conical15", "lambda (100k)", lambda c: f"{c['lambda_ref']:.5f}", lambda c: f"{c['lambda']:.5f} ({100 * c['lambda_rel_err']:+.3f} %)"),
            ("conical15", "Cd / mass balance (100k)", lambda c: "- / 0", lambda c: f"{c['cd']:.4f} / {100 * c['mass_balance']:+.3f} %")]
    for case, q, ref, val in rows:
        cells, rv = [], "-"
        for g in m["gpus"]:
            c = (m["runs"].get(g["run"]) or {}).get(case)
            try:
                cells.append(val(c)); rv = ref(c)
            except Exception:
                cells.append("-")
        L.append(f"| {case} | {q} | {rv} | " + " | ".join(cells) + " |")
    L += ["", "Residual (density, RMS of d rho/dt, normalised by the max of the first 5 iterations):", "",
          "| Case | " + " | ".join(g.get("label") or g["run"] for g in m["gpus"]) + " |", "|---|" + "---|" * len(m["gpus"])]
    for case in ("nozzle_q1d", "nozzle_shock", "wedge", "conical15"):
        cells = []
        for g in m["gpus"]:
            c = (m["runs"].get(g["run"]) or {}).get(case) or {}
            cells.append(f"{fmt(c.get('res_drop_orders'), '{:.2f}')} orders, {c.get('status', '-')} at {c.get('iters', '-')} it")
        L.append(f"| {case} | " + " | ".join(cells) + " |")
    L += ["", "## Timings: 15 deg conical nozzle, axisymmetric (PLAN 8.10 presets)", "",
          "| GPU | Preset | Cells | ms/iteration | Iterations (4 orders, else to the f32 floor) | Orders reached | Time to that point | Buffers | Bytes/cell | Peak GPU memory (counter) |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for g in m["gpus"]:
        t = ((m["runs"].get(g["run"]) or {}).get("timing")) or {}
        for p in PRESETS:
            r = t.get(p)
            if not r:
                continue
            pk = r.get("mem_peak_dedicated_bytes") if g.get("vendor") == "amd" else r.get("mem_peak_shared_bytes")
            L.append(f"| {g.get('label') or g['run']} | {p} | {r['cells']:,} | {fmt(r.get('ms_per_iter'), '{:.2f}')} | "
                     f"{fmt(r.get('iters_to_4'), '{:,.0f}')} ({r.get('status')}) | {fmt(r.get('res_drop_orders'), '{:.2f}')} | "
                     f"{fmt(r.get('total_s'), '{:.0f}')} s | {r['mem_alloc_bytes'] / 1e6:.1f} MB | {r['bytes_per_cell']:.0f} | "
                     f"{'-' if not pk else f'{pk / 1e6:.0f} MB'} |")
    x = m.get("extrap3d")
    if x:
        L += ["", "## 3-D extrapolation (2,183,040 cells, inviscid)", "",
              "| Quantity | Structured hexahedra | Unstructured (vehicle with fins) |", "|---|---|---|",
              f"| Bytes per cell | {x['bytes_per_cell_3d_structured']:.0f} | {x['bytes_per_cell_3d_unstructured']:.0f} |",
              f"| Memory | {x['mem_bytes_structured'] / 2**30:.2f} GiB | {x['mem_bytes'] / 2**30:.2f} GiB ({100 * (x['mem_frac'] or 0):.0f} % of RX 540 VRAM) |",
              f"| ms per iteration | {x['ms_per_iter_structured']:.0f} | {x['ms_per_iter']:.0f} |",
              f"| Iterations | {x['iters']:,.0f} | {x['iters']:,.0f} |",
              f"| Time | {x['time_min_structured']:.0f} min | {x['time_min']:.0f} min |",
              f"| Time if it converged within PLAN's 50,000-iteration cap (x1.5 = 75,000) | {x['sensitivity']['time_min_at_plan_cap_structured']:.0f} min | {x['sensitivity']['time_min_at_plan_cap_unstructured']:.0f} min |",
              f"| Iterations that would fit in 30 min | {x['sensitivity']['iters_for_30_min_structured']:,.0f} | {x['sensitivity']['iters_for_30_min_unstructured']:,.0f} |",
              f"| Memory at 500 B/cell (pessimistic) | - | {100 * (x['sensitivity']['mem_frac_at_500_B_per_cell'] or 0):.0f} % of VRAM |",
              "", "Assumptions:", ""]
        L += [f"{k + 1}. {a}" for k, a in enumerate(x["assumptions"])]
        d = m.get("cfd05") or {}
        L += ["", f"CFD-05 rule (PLAN 4.4): {d.get('rule')}. Measured: {x['time_min']:.0f} min, "
                  f"{100 * (x['mem_frac'] or 0):.0f} % VRAM -> **{d.get('decision')}**."]
    return "\n".join(L) + "\n"


def cmd_report() -> int:
    m = build_metrics()
    (OUT / "metrics.json").write_text(json.dumps(m, indent=1, default=float), encoding="utf-8")
    print(f"metrics.json: {len(m['gpus'])} GPU runs, code hash {m['code_hash'][:12]}")
    tables = summary_tables(m)
    (OUT / "summary_tables.md").write_text(tables, encoding="utf-8")
    head = OUT / "summary_head.md"  # hand-written findings; summary.md = head + generated tables
    if head.is_file():
        (OUT / "summary.md").write_text(head.read_text(encoding="utf-8").rstrip() + "\n\n" + tables, encoding="utf-8")
        print("summary.md written")
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        print("matplotlib not installed: figures skipped")
        return 0
    import t4_figures
    t4_figures.make_all(m, RAW, FIG, jload)
    return 0


def main(argv) -> int:
    cmds = {"gpuinfo": cmd_gpuinfo, "cpuref": cmd_cpuref, "pack": cmd_pack, "report": cmd_report}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    return cmds[argv[0]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
