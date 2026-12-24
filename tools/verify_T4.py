"""verify_T4: CFD spike checks (PLAN 11.0 rule 4; PLAN 8.10; tolerances proposed in T4 before any
run, frozen at G1). Standard library only.

Reads results/T4/metrics.json, which `tools/run_T4.py report` builds from the laptop runs
(results/T4/raw/). Every analytic check must pass on BOTH GPUs (RX 540 and UHD 620): the same
WGSL code runs on each, and a driver can break one of them.

Checks (tolerances and the reasons for them are in results/T4/summary.md, section "Tolerances")
  K1  GPU inventory: one run on an AMD adapter and one on an Intel adapter (WebGPU adapter info);
      RX 540 dedicated VRAM in bytes from dxdiag or the display-driver registry key; WebGPU
      limits recorded for both adapters
  K2  Sod shock tube, f32 on the GPU, 400 cells, t = 0.2, vs the exact Riemann solution:
      shock position error <= 2 cells, contact position error <= 3 cells, L1(rho) <= 5e-3
  K3  Same Sod case, GPU f32 vs NumPy f64 running the same scheme (tools/t4/euler_ref.py):
      max |d rho| <= 1e-4 and L1(d rho) <= 1e-5
  K4  Quasi-1D convergent-divergent nozzle (planar, gentle walls, A_e/A* = 2.024): mass-averaged
      exit Mach vs the area-Mach relation <= 1 % relative; discharge coefficient
      m_dot / m_dot_ideal within 1 +/- 0.005; outflow/inflow mass balance <= 0.5 %;
      density residual dropped >= 4 orders
  K5  Same nozzle with a back pressure that puts the normal shock at A/A* = 1.5 (quasi-1D theory):
      |x_shock - x_1D| <= max(2 cells, 1 % of the divergent length); residual >= 4 orders
  K6  15 deg conical nozzle (axisymmetric, eps = 10, gamma = 1.2), medium preset (100k cells):
      mass-averaged Mach on the spherical exit cap vs area-Mach (cap area / effective throat area
      from the measured mass flow) <= 1 %; divergence factor lambda = axial / total momentum flux
      on the cap vs (1 + cos 15 deg)/2 <= 0.5 % relative; mass balance <= 0.5 %; residual >= 4 orders
  K7  Wedge, M = 2.5, theta = 15 deg (planar): fitted shock angle within 0.5 deg of theta-beta-M;
      post-shock p2/p1 within 1 %; residual >= 4 orders
  K8  Timings on both GPUs at 25k / 100k / 200k cells (conical nozzle, the PLAN 8.10 presets):
      ms/iteration, iterations to convergence, total time and memory are recorded, and the case
      converges (see below) within 200,000 iterations

Convergence (K4-K8), as changed by the FR-T4-01 decision B (2026-11-10, delegated to the
assistant; was: 4-order drop, and within 50,000 iterations for K8): the density residual drops
>= 4 orders, OR it stalls at the f32 round-off floor (solver.js stall rule) with the outflow/inflow
mass balance <= 0.5 %. The steady-integral monitor of option B is a T28 solver feature.
  K9  Memory: buffers of the 200k case <= 70 % of the GPU's memory (SET-07; RX 540: dedicated
      VRAM; UHD 620: the shared-memory budget dxdiag reports)
  K10 3-D extrapolation (2,183,040 cells, inviscid) with its assumptions written out, and the
      CFD-05 rule of PLAN 4.4 applied consistently: keep as P3 stretch only if time < 30 min AND
      memory < 70 % of the RX 540's VRAM, otherwise backlog
  K11 Results current: metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T4: PASS" only if all pass.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T4"

# ---- tolerances (proposed in T4 before any run; G1 freezes them; never loosened afterwards) ----
SOD_SHOCK_CELLS = 2.0
SOD_CONTACT_CELLS = 3.0
SOD_L1_RHO = 5.0e-3
SOD_F64_LINF = 1.0e-4
SOD_F64_L1 = 1.0e-5
NOZ_MACH_REL = 0.01
NOZ_CD_TOL = 0.005
MASS_BAL = 0.005
RES_ORDERS = 4.0
SHOCK_CELLS = 2.0
SHOCK_FRAC_LDIV = 0.01
CON_MACH_REL = 0.01
CON_LAMBDA_REL = 0.005
WEDGE_BETA_DEG = 0.5
WEDGE_P_REL = 0.01
MAX_ITERS = 200_000  # FR-T4-01 decision B (was 50,000)
MEM_FRAC = 0.70
CFD05_MIN = 30.0
PRESETS = ("25k", "100k", "200k")
VENDORS = ("amd", "intel")
K6_PRESET = "100k"


def code_hash() -> str:
    """Hash of everything the T4 numbers depend on. Line endings normalised; POSIX path order."""
    pats = ["app/ui/gpu/*", "app/gpu-spike/src/*.rs", "app/gpu-spike/Cargo.toml",
            "app/gpu-spike/tauri.conf.json", "app/gpu-spike/build.rs", "tools/t4/*.py",
            "tools/t4/*.mjs", "tools/run_T4.py", "tools/run_T4.ps1"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def fr_refs(check_id: str) -> str:
    p = OUT / "failure_reports.md"
    if not p.is_file():
        return ""
    ids = sorted(set(re.findall(r"### (FR-T4-\d+)[^\n]*\b" + re.escape(check_id) + r"\b",
                                p.read_text(encoding="utf-8"))))
    return f" [failure report: {', '.join(ids)}]" if ids else ""


class Ctx:
    def __init__(self, m):
        self.m = m
        self.gpus = {g.get("run"): g for g in m.get("gpus", []) if isinstance(g, dict)}
        self.runs = m.get("runs", {}) if isinstance(m.get("runs"), dict) else {}

    def gpu_runs(self):
        """(run id, vendor) for the AMD and Intel runs; missing vendors give None."""
        out = []
        for v in VENDORS:
            rid = next((r for r, g in self.gpus.items() if str(g.get("vendor", "")).lower() == v), None)
            out.append((rid, v))
        return out

    def case(self, rid, name):
        return (self.runs.get(rid) or {}).get(name) or {}


def per_gpu(ctx: Ctx, fn):
    msgs, ok = [], True
    for rid, v in ctx.gpu_runs():
        if rid is None:
            return False, f"no {v} run"
        good, msg = fn(rid)
        ok &= good
        msgs.append(f"{v}: {msg}")
    return ok, "; ".join(msgs)


def check_k1(ctx: Ctx):
    missing = [v for r, v in ctx.gpu_runs() if r is None]
    if missing:
        return False, f"no run on a {'/'.join(missing)} adapter (runs: " + \
            ", ".join(f"{r}={g.get('vendor')}" for r, g in ctx.gpus.items()) + ")"
    amd = ctx.gpus[ctx.gpu_runs()[0][0]]
    intel = ctx.gpus[ctx.gpu_runs()[1][0]]
    vram = amd.get("vram_dedicated_bytes")
    if not (num(vram) and vram > 0):
        return False, "RX 540 dedicated VRAM not recorded"
    for g in (amd, intel):
        lim = g.get("limits") or {}
        if not (num(lim.get("maxBufferSize")) and num(lim.get("maxStorageBufferBindingSize"))):
            return False, f"WebGPU limits missing for {g.get('vendor')}"
    return True, (f"AMD '{amd.get('description') or amd.get('label')}' VRAM {vram / 2**30:.2f} GiB; "
                  f"Intel '{intel.get('description') or intel.get('label')}' shared "
                  f"{(intel.get('shared_bytes') or 0) / 2**30:.2f} GiB; limits recorded")


def check_k2(ctx: Ctx):
    def f(rid):
        s = ctx.case(rid, "sod")
        vals = [s.get(k) for k in ("shock_err_cells", "contact_err_cells", "l1_rho")]
        if not all(num(x) for x in vals):
            return False, "missing"
        ok = vals[0] <= SOD_SHOCK_CELLS and vals[1] <= SOD_CONTACT_CELLS and vals[2] <= SOD_L1_RHO
        return ok, f"shock {vals[0]:.2f} cells, contact {vals[1]:.2f} cells, L1 {vals[2]:.2e}"
    return per_gpu(ctx, f)


def check_k3(ctx: Ctx):
    def f(rid):
        s = ctx.case(rid, "sod")
        a, b = s.get("f64_linf"), s.get("f64_l1")
        if not (num(a) and num(b)):
            return False, "missing"
        return a <= SOD_F64_LINF and b <= SOD_F64_L1, f"max {a:.2e}, L1 {b:.2e}"
    return per_gpu(ctx, f)


def converged(c, mass_balance=None) -> tuple[bool, str]:
    """FR-T4-01 decision B: 4-order drop, or stalled at the f32 floor with mass balance <= 0.5 %."""
    o = c.get("res_drop_orders")
    if not num(o):
        return False, "residual drop missing"
    mb = c.get("mass_balance") if mass_balance is None else mass_balance
    if o >= RES_ORDERS:
        return True, f"{o:.2f} orders in {c.get('iters')} it"
    floor = c.get("status") == "stalled" and num(mb) and abs(mb) <= MASS_BAL
    return floor, f"{o:.2f} orders, {'f32 floor' if floor else c.get('status')} at {c.get('iters')} it"


def check_k4(ctx: Ctx):
    def f(rid):
        c = ctx.case(rid, "nozzle_q1d")
        e, cd, mb = c.get("mach_rel_err"), c.get("cd"), c.get("mass_balance")
        if not all(num(x) for x in (e, cd, mb)):
            return False, "missing"
        cv, cm = converged(c)
        ok = abs(e) <= NOZ_MACH_REL and abs(cd - 1.0) <= NOZ_CD_TOL and abs(mb) <= MASS_BAL and cv
        return ok, f"Me {c.get('mach_exit'):.4f} vs {c.get('mach_exit_ref'):.4f} ({100 * e:+.2f} %), " \
                   f"Cd {cd:.4f}, mass {100 * mb:+.3f} %, {cm}"
    return per_gpu(ctx, f)


def check_k5(ctx: Ctx):
    def f(rid):
        c = ctx.case(rid, "nozzle_shock")
        xs, xr, dx, ld = c.get("x_shock"), c.get("x_shock_ref"), c.get("dx"), c.get("l_div")
        if not all(num(x) for x in (xs, xr, dx, ld)):
            return False, "missing"
        tol = max(SHOCK_CELLS * dx, SHOCK_FRAC_LDIV * ld)
        cv, cm = converged(c)
        return abs(xs - xr) <= tol and cv, f"x_s {xs:.3f} vs {xr:.3f} (|err| {abs(xs - xr):.3f} <= {tol:.3f}), {cm}"
    return per_gpu(ctx, f)


def check_k6(ctx: Ctx):
    def f(rid):
        c = ctx.case(rid, "conical15")
        if c.get("preset") != K6_PRESET:
            return False, f"evaluated on preset {c.get('preset')}, expected {K6_PRESET}"
        e, l, mb = c.get("mach_rel_err"), c.get("lambda_rel_err"), c.get("mass_balance")
        if not all(num(x) for x in (e, l, mb)):
            return False, "missing"
        cv, cm = converged(c)
        ok = abs(e) <= CON_MACH_REL and abs(l) <= CON_LAMBDA_REL and abs(mb) <= MASS_BAL and cv
        return ok, f"Me {100 * e:+.2f} %, lambda {c.get('lambda'):.5f} vs {c.get('lambda_ref'):.5f} " \
                   f"({100 * l:+.3f} %), mass {100 * mb:+.3f} %, {cm}"
    return per_gpu(ctx, f)


def check_k7(ctx: Ctx):
    def f(rid):
        c = ctx.case(rid, "wedge")
        b, br, p, pr = c.get("beta_deg"), c.get("beta_ref_deg"), c.get("p_ratio"), c.get("p_ratio_ref")
        if not all(num(x) for x in (b, br, p, pr)):
            return False, "missing"
        cv, cm = converged(c)
        ok = abs(b - br) <= WEDGE_BETA_DEG and abs(p / pr - 1) <= WEDGE_P_REL and cv
        return ok, f"beta {b:.2f} vs {br:.2f} deg, p2/p1 {p:.4f} vs {pr:.4f} ({100 * (p / pr - 1):+.2f} %), {cm}"
    return per_gpu(ctx, f)


def check_k8(ctx: Ctx):
    def f(rid):
        t = ctx.case(rid, "timing")
        parts, ok = [], True
        for p in PRESETS:
            r = t.get(p) or {}
            need = ("cells", "ms_per_iter", "iters_to_4", "total_s", "mem_alloc_bytes")
            if not all(num(r.get(k)) for k in need):
                ok = False
                parts.append(f"{p} missing")
                continue
            cv, cm = converged({"res_drop_orders": r.get("res_drop_orders"), "status": r.get("status"),
                                "iters": r.get("iters_to_4")}, (r.get("conical") or {}).get("mass_balance"))
            good = r["iters_to_4"] <= MAX_ITERS and cv
            ok &= good
            parts.append(f"{p} {r['ms_per_iter']:.2f} ms/it, {int(r['iters_to_4'])} it, {r['total_s']:.0f} s"
                         + ("" if good else f" ({cm})"))
        return ok, ", ".join(parts)
    return per_gpu(ctx, f)


def check_k9(ctx: Ctx):
    def f(rid):
        g = ctx.gpus.get(rid) or {}
        r = (ctx.case(rid, "timing").get("200k")) or {}
        budget, used = g.get("memory_budget_bytes"), r.get("mem_alloc_bytes")
        if not (num(budget) and budget > 0 and num(used)):
            return False, "missing"
        frac = used / budget
        return frac <= MEM_FRAC, f"{used / 1e6:.1f} MB of {budget / 2**30:.2f} GiB ({g.get('memory_budget_kind')}) = {100 * frac:.2f} %"
    return per_gpu(ctx, f)


def check_k10(ctx: Ctx):
    x = ctx.m.get("extrap3d") or {}
    d = ctx.m.get("cfd05") or {}
    need = ("cells", "mem_bytes", "mem_frac", "ms_per_iter", "iters", "time_min")
    if not all(num(x.get(k)) for k in need):
        return False, "3-D extrapolation numbers missing"
    if not (isinstance(x.get("assumptions"), list) and len(x["assumptions"]) >= 3):
        return False, "assumptions not written out"
    if x["cells"] != 2_183_040:
        return False, f"cells {x['cells']} != 2,183,040"
    keep = x["time_min"] < CFD05_MIN and x["mem_frac"] < MEM_FRAC
    if d.get("keep") is not keep:
        return False, f"decision keep={d.get('keep')} disagrees with the rule (keep={keep})"
    return True, (f"{x['mem_bytes'] / 2**30:.2f} GiB ({100 * x['mem_frac']:.0f} % VRAM), "
                  f"{x['time_min']:.0f} min -> {'P3 stretch' if keep else 'backlog'}")


def check_k11(ctx: Ctx):
    want, have = ctx.m.get("code_hash"), code_hash()
    return want == have, f"hash {str(want)[:12]} vs code {have[:12]}"


def main() -> int:
    p = OUT / "metrics.json"
    if not p.is_file():
        print(f"[FAIL] metrics: {p} not found (run tools/run_T4.ps1, then tools/run_T4.py report)")
        print("verify_T4: FAIL")
        return 1
    ctx = Ctx(json.loads(p.read_text(encoding="utf-8")))
    checks = [("K1", "GPU inventory", check_k1), ("K2", "Sod vs exact (f32 GPU)", check_k2),
              ("K3", "Sod f32 GPU vs f64 CPU", check_k3), ("K4", "quasi-1D nozzle", check_k4),
              ("K5", "normal shock position", check_k5), ("K6", "15 deg conical nozzle", check_k6),
              ("K7", "wedge oblique shock", check_k7), ("K8", "timings 25k/100k/200k", check_k8),
              ("K9", "memory <= 70 %", check_k9), ("K10", "3-D extrapolation + CFD-05 rule", check_k10),
              ("K11", "results current", check_k11)]
    all_ok = True
    for cid, label, fn in checks:
        try:
            ok, msg = fn(ctx)
        except Exception as e:  # a malformed metrics file is a failure, not a crash
            ok, msg = False, f"error: {type(e).__name__}: {e}"
        all_ok &= ok
        print(f"[{'PASS' if ok else 'FAIL'}] {cid} {label}: {msg}{'' if ok else fr_refs(cid)}")
    print(f"verify_T4: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
