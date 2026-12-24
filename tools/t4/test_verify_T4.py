"""Negative tests for verify_T4: a synthetic metrics file that passes, then one planted violation per
check must fail exactly that check. Run: python tools/t4/test_verify_T4.py (standard library only)."""
from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("verify_T4", ROOT / "tools" / "verify_T4.py")
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


def good():
    run = {
        "sod": {"shock_err_cells": 0.5, "contact_err_cells": 1.0, "l1_rho": 3e-3, "f64_linf": 1e-6, "f64_l1": 1e-8},
        "nozzle_q1d": {"mach_exit": 2.19, "mach_exit_ref": 2.19, "mach_rel_err": 0.001, "cd": 0.999,
                       "mass_balance": 1e-4, "res_drop_orders": 4.5, "iters": 9000},
        "nozzle_shock": {"x_shock": 11.2, "mass_balance": 1e-4, "x_shock_ref": 11.18, "dx": 0.05, "l_div": 16.0, "res_drop_orders": 4.2, "iters": 20000},
        "conical15": {"preset": "100k", "mach_rel_err": 0.002, "lambda": 0.982, "lambda_ref": 0.98296,
                      "lambda_rel_err": -0.001, "mass_balance": 2e-4, "res_drop_orders": 4.1, "iters": 15000},
        "wedge": {"beta_deg": 37.0, "beta_ref_deg": 36.94, "p_ratio": 2.47, "p_ratio_ref": 2.468, "res_drop_orders": 4.3, "iters": 4000},
        "timing": {p: {"cells": c, "ms_per_iter": 2.0, "iters_to_4": 10000, "total_s": 20.0, "mem_alloc_bytes": c * 140,
                       "res_drop_orders": 4.0} for p, c in (("25k", 25600), ("100k", 102400), ("200k", 200704))},
    }
    return {
        "gpus": [{"run": "hp", "vendor": "amd", "description": "AMD Radeon RX 540", "vram_dedicated_bytes": 2 * 2**30,
                  "limits": {"maxBufferSize": 2**28, "maxStorageBufferBindingSize": 2**27},
                  "memory_budget_bytes": 2 * 2**30, "memory_budget_kind": "dedicated"},
                 {"run": "lp", "vendor": "intel", "description": "Intel UHD 620", "shared_bytes": 8 * 2**30,
                  "limits": {"maxBufferSize": 2**28, "maxStorageBufferBindingSize": 2**27},
                  "memory_budget_bytes": 8 * 2**30, "memory_budget_kind": "shared"}],
        "runs": {"hp": run, "lp": copy.deepcopy(run)},
        "extrap3d": {"cells": 2183040, "mem_bytes": 1.0e9, "mem_frac": 0.47, "ms_per_iter": 80.0, "iters": 40000,
                     "time_min": 53.0, "assumptions": ["a", "b", "c"]},
        "cfd05": {"keep": False},
        "code_hash": v.code_hash(),
    }


PLANTS_EXTRA = {  # FR-T4-01 decision B: a stall counts only with mass balance <= 0.5 %
    "K4": lambda m: m["runs"]["hp"]["nozzle_q1d"].update(res_drop_orders=2.1, status="stalled", mass_balance=0.006),
    "K6": lambda m: m["runs"]["lp"]["conical15"].update(res_drop_orders=3.0, status="max_iters"),
}

PLANTS = {
    "K1": lambda m: m["gpus"][0].pop("vram_dedicated_bytes"),
    "K2": lambda m: m["runs"]["lp"]["sod"].update(shock_err_cells=2.5),
    "K3": lambda m: m["runs"]["hp"]["sod"].update(f64_linf=2e-4),
    "K4": lambda m: m["runs"]["hp"]["nozzle_q1d"].update(cd=1.006),
    "K5": lambda m: m["runs"]["lp"]["nozzle_shock"].update(x_shock=11.4),
    "K6": lambda m: m["runs"]["hp"]["conical15"].update(lambda_rel_err=0.006),
    "K7": lambda m: m["runs"]["lp"]["wedge"].update(beta_deg=37.5),
    "K8": lambda m: m["runs"]["lp"]["timing"]["200k"].update(iters_to_4=200001),
    "K9": lambda m: m["gpus"][0].update(memory_budget_bytes=30e6),
    "K10": lambda m: m["cfd05"].update(keep=True),
    "K11": lambda m: m.update(code_hash="0" * 64),
}

CHECKS = {"K1": v.check_k1, "K2": v.check_k2, "K3": v.check_k3, "K4": v.check_k4, "K5": v.check_k5,
          "K6": v.check_k6, "K7": v.check_k7, "K8": v.check_k8, "K9": v.check_k9, "K10": v.check_k10,
          "K11": v.check_k11}


def main() -> int:
    bad = 0
    base = good()
    for cid, fn in CHECKS.items():
        ok, msg = fn(v.Ctx(base))
        if not ok:
            print(f"good metrics fail {cid}: {msg}"); bad += 1
    for cid, plant in PLANTS.items():
        m = copy.deepcopy(base)
        plant(m)
        failed = [c for c, fn in CHECKS.items() if not fn(v.Ctx(m))[0]]
        if failed != [cid]:
            print(f"planted {cid}: failed {failed}, expected [{cid}]"); bad += 1
    for cid, plant in PLANTS_EXTRA.items():
        m = copy.deepcopy(base)
        plant(m)
        failed = [c for c, fn in CHECKS.items() if not fn(v.Ctx(m))[0]]
        if failed != [cid]:
            print(f"planted (extra) {cid}: failed {failed}, expected [{cid}]"); bad += 1
    m = copy.deepcopy(base)  # an approved f32-floor stall passes
    m["runs"]["hp"]["nozzle_q1d"].update(res_drop_orders=2.1, status="stalled", mass_balance=1e-4)
    if not v.check_k4(v.Ctx(m))[0]:
        print("f32-floor stall with good mass balance should pass K4"); bad += 1
    print("test_verify_T4:", "PASS" if bad == 0 else f"FAIL ({bad})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
