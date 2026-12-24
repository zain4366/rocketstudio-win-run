"""f32 residual floor of the T4 scheme (cloud measurement behind FR-T4-01; NumPy, CPU).

Converges a case in f64 with tools/t4/euler_ref.py, then evaluates the residual of that converged
state in f64 and in f32. The f32 value is the lowest residual an f32 solver can show at the exact
discrete solution: no f32 run can drop further than log10(res_max5 / floor) orders.

Usage: python tools/t4/f32_floor.py <case.json from export_case.mjs> <max iterations> <out.json>
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import euler_ref as E  # noqa: E402


def main(argv):
    d = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    n = int(argv[1])
    cs = E.Case(d, np.float64)
    rmax, hist, r, k = 0.0, [], None, 0
    for k in range(1, n + 1):
        r = cs.step()
        if k <= 5:
            rmax = max(rmax, r)
        if k % 1000 == 0:
            hist.append([k, r / rmax])
        if r < rmax * 1e-7:
            break
    res = {"case": d["name"], "ni": cs.ni, "nj": cs.nj, "iters": k, "res_max5": rmax, "f64_final_rel": r / rmax,
           "f64_hist_rel": hist}
    for dt in (np.float64, np.float32):
        c2 = E.Case(d, dt)
        c2.U = cs.U.astype(dt)
        R, _, _ = c2.residual(c2.U)
        res[f"res_{np.dtype(dt).name}_at_f64_state_rel"] = float(np.sqrt(np.mean((R[..., 0].astype(float) / cs.V) ** 2))) / rmax
    res["max_orders_f32"] = float(-np.log10(res["res_float32_at_f64_state_rel"]))
    Path(argv[2]).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "f64_hist_rel"}))


if __name__ == "__main__":
    main(sys.argv[1:])
