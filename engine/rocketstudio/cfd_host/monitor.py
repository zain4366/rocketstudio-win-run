"""When a run is finished (CFD-07; PLAN 8.10 and 8.18, ADR-031 decision 11). The engine's half: it gives the verdict that is stored. The page's app/ui/shell/js/cfd/monitor.js has the same rule and
stops the run; both are held against the same histories (tools/t28/histories.py).

  converged      the residual fell by `orders` (4 or more) from the largest of the first five iterations
  floor          it stopped falling (no 10 % in max(5,000, min(N / 2, 20,000)) iterations) at least FLOOR_ORDERS down, what flows in flows out, and exit thrust and Mach number stand still
  not_converged  the most iterations are used up, or the user stopped the run
  diverged       a number is not finite"""

from __future__ import annotations

import math
from collections import deque

FIRST, ORDERS_MIN, FLOOR_ORDERS = 5, 4.0, 2.0
STALL_MIN, STALL_MAX, BETTER = 5_000, 20_000, 0.9
WINDOW, STEADY, BALANCE, CAP = 2_000, 1e-4, 5e-3, 200_000
EVERY = 100                                                  # iterations between two samples


class Monitor:
    def __init__(self, max_iterations: int = CAP, orders: float = ORDERS_MIN):
        self.cap, self.orders = min(max_iterations, CAP), max(orders, ORDERS_MIN)
        self.start, self.best, self.mark = 0.0, math.inf, 0
        self.last, self.verdict, self.at = None, None, None
        self.window: deque = deque()

    def add(self, iteration, residual, thrust, mach, mass_in, mass_out) -> str | None:
        """One sample; returns the verdict once there is one."""
        if self.verdict:
            return self.verdict
        n, s = iteration, (residual, thrust, mach, mass_in, mass_out)
        if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in s):
            return self._end("diverged", n)
        self.last = (n, *s)
        if n <= FIRST:
            self.start = self.best = max(self.start, residual)
            self.mark = n
        self.window.append((n, thrust, mach))
        while len(self.window) > 1 and self.window[1][0] <= n - WINDOW:
            self.window.popleft()
        if n <= FIRST:
            return None
        if residual < BETTER * self.best:
            self.best, self.mark = residual, n
        if residual <= self.start * 10 ** -self.orders:
            self.best = min(self.best, residual)
            return self._end("converged", n)
        if self.stalled and self.fallen >= FLOOR_ORDERS and abs(self.balance) <= BALANCE and self.change < STEADY:
            return self._end("floor", n)
        if n >= self.cap:
            return self._end("not_converged", n)
        return None

    def _end(self, verdict: str, n: int) -> str:
        self.verdict, self.at = verdict, n
        return verdict

    @property
    def fallen(self) -> float:
        """Orders of ten the residual has fallen."""
        return math.log10(self.start / self.best) if self.start > 0 and 0 < self.best < math.inf else 0.0

    @property
    def stalled(self) -> bool:
        n = self.last[0]
        return n - self.mark >= max(STALL_MIN, min(n / 2, STALL_MAX))

    @property
    def balance(self) -> float:
        return self.last[5] / self.last[4] - 1 if self.last and self.last[4] else math.nan

    @property
    def change(self) -> float:
        """Largest change of thrust and Mach number over the last 2,000 iterations, relative; infinite before there are that many."""
        w = self.window
        if not w or w[-1][0] - w[0][0] < WINDOW:
            return math.inf
        return max((max(r[k] for r in w) - min(r[k] for r in w)) / abs(w[-1][k]) if w[-1][k] else math.inf for k in (1, 2))


def judge(rows, max_iterations: int = CAP, orders: float = ORDERS_MIN) -> Monitor:
    """The monitor after a whole history of (iteration, residual, thrust, mach, mass in, mass out)."""
    m = Monitor(max_iterations, orders)
    for r in rows:
        if m.add(*r):
            break
    return m


WORDS = {"converged": "converged", "floor": "converged to the 32-bit floor", "not_converged": "not converged", "diverged": "diverged"}


def words(verdict: str, fallen: float) -> str:
    if verdict == "floor":
        return f"converged to the 32-bit floor at {fallen:.1f} orders"
    return WORDS[verdict] + (f", {fallen:.1f} orders" if verdict in ("converged", "not_converged") else "")
