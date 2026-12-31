// When a run is finished (CFD-07; PLAN 8.10 and 8.18, ADR-031 decision 11). The page's half: it stops the run. The engine's cfd_host/monitor.py has the same rule and gives the verdict; both are
// held against the same histories (tools/t28/histories.py).
//   converged      the residual fell by `orders` (4 or more) from the largest of the first five iterations
//   floor          it stopped falling (no 10 % in max(5,000, min(N / 2, 20,000)) iterations) at least MIN_ORDERS down, what flows in flows out, and exit thrust and Mach number stand still
//   not_converged  the most iterations are used up
//   diverged       a number is not finite

export const RULE = { FIRST: 5, ORDERS_MIN: 4, FLOOR_ORDERS: 2, STALL_MIN: 5000, STALL_MAX: 20000, BETTER: 0.9, WINDOW: 2000, STEADY: 1e-4, BALANCE: 5e-3, CAP: 200000 };

export class Monitor {
  constructor({ max_iterations = RULE.CAP, orders = RULE.ORDERS_MIN } = {}) {
    Object.assign(this, { cap: Math.min(max_iterations, RULE.CAP), orders: Math.max(orders, RULE.ORDERS_MIN), start: 0, best: Infinity, mark: 0, last: null, window: [], verdict: null, at: null });
  }

  /** One sample {iteration, residual, thrust, mach, mass_in, mass_out}; returns the verdict once there is one. */
  add(s) {
    if (this.verdict) return this.verdict;
    const n = s.iteration;
    if (![s.residual, s.thrust, s.mach, s.mass_in, s.mass_out].every((x) => typeof x === "number" && Number.isFinite(x))) return this.end("diverged", n);
    this.last = s;
    if (n <= RULE.FIRST) { this.start = Math.max(this.start, s.residual); this.best = this.start; this.mark = n; }
    this.window.push([n, s.thrust, s.mach]);
    while (this.window.length > 1 && this.window[1][0] <= n - RULE.WINDOW) this.window.shift();
    if (n <= RULE.FIRST) return null;
    if (s.residual < RULE.BETTER * this.best) { this.best = s.residual; this.mark = n; }
    if (s.residual <= this.start * 10 ** -this.orders) { this.best = Math.min(this.best, s.residual); return this.end("converged", n); }
    if (this.stalled && this.fallen >= RULE.FLOOR_ORDERS && this.balanced && this.steady) return this.end("floor", n);
    if (n >= this.cap) return this.end("not_converged", n);
    return null;
  }

  end(verdict, n) { this.verdict = verdict; this.at = n; return verdict; }
  get fallen() { return this.last && this.start > 0 && this.best > 0 ? Math.log10(this.start / this.best) : 0; }
  get stalled() { const n = this.last.iteration; return n - this.mark >= Math.max(RULE.STALL_MIN, Math.min(n / 2, RULE.STALL_MAX)); }
  get balance() { return this.last ? this.last.mass_out / this.last.mass_in - 1 : NaN; }
  get balanced() { return Math.abs(this.balance) <= RULE.BALANCE; }
  /** Largest change of thrust and Mach number over the last 2,000 iterations, relative; Infinity before there are that many. */
  get change() {
    const w = this.window;
    if (!w.length || w[w.length - 1][0] - w[0][0] < RULE.WINDOW) return Infinity;
    const span = (k) => { let lo = Infinity, hi = -Infinity; for (const r of w) { lo = Math.min(lo, r[k]); hi = Math.max(hi, r[k]); } return (hi - lo) / Math.abs(w[w.length - 1][k]); };
    return Math.max(span(1), span(2));
  }
  get steady() { return this.change < RULE.STEADY; }
}
