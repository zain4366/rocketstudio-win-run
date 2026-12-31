"""Made-up histories of a run for the convergence monitor (verify_T28 C1, PLAN 8.10), each with the verdict it must get. The page's monitor and the engine's read the same ones.

One sample every EVERY iterations: iteration, residual, exit thrust, exit Mach number, mass flow in and out. A missing number (None) is one that is not finite.
Written in "T28: checks", before either monitor existed."""

from __future__ import annotations

import math

EVERY = 100
CAP = 200_000


def _run(name: str, want: str, residual, thrust=lambda n: 1.0, mach=lambda n: 3.0, out=lambda n: 1.0, cap: int = CAP, orders: float = 4.0) -> dict:
    """Residual relative to its start; thrust and flows relative to 1. The first five iterations are single, as the solver takes them."""
    rows = [[n, 1.0 - 0.01 * n, 1.2, 2.5, 1.0, 1.1] for n in range(1, 6)]
    rows += [[n, residual(n), thrust(n), mach(n), 1.0, out(n)] for n in range(EVERY, cap + 1, EVERY)]
    return {"case": name, "want": want, "options": {"max_iterations": cap, "orders": orders}, "samples": rows}


def _noise(n: int) -> float:
    """A repeatable jitter between -1 and 1."""
    return math.sin(0.7131 * n) * math.cos(0.0391 * n)


def _fall(orders: float, by: int, jitter: float = 0.03):
    """Falls `orders` until iteration `by`, then stays there with a jitter."""
    return lambda n: 10.0 ** (-orders * min(n, by) / by) * (1.0 + (jitter * _noise(n) if n >= by else 0.0))


def _settle(tau: float, first: float = 0.2):
    return lambda n: 1.0 + first * math.exp(-n / tau)


def cases() -> list[dict]:
    floor = _fall(3.3, 20_000)
    return [
        _run("falls_four_orders", "converged", _fall(5.0, 25_000), _settle(1500)),
        _run("falls_four_orders_late", "converged", _fall(4.2, 150_000), _settle(9000)),
        _run("stalls_steady", "floor", floor, _settle(1500), lambda n: 3.0 - 0.3 * math.exp(-n / 1500)),
        _run("stalls_steady_with_jitter", "floor", floor, lambda n: 1.0 + 2e-5 * _noise(n), lambda n: 3.0 * (1 + 2e-5 * _noise(n + 7)), lambda n: 0.996),
        _run("stalls_then_settles", "floor", floor, _settle(12_000)),
        _run("tighter_target_ends_on_the_floor", "floor", floor, _settle(1500), orders=6.0),
        _run("stalled_drifting_thrust", "not_converged", floor, lambda n: 1.0 + 1e-7 * n),
        _run("stalled_drifting_mach", "not_converged", floor, _settle(1500), lambda n: 3.0 - 3e-7 * n),
        _run("stalled_swinging_thrust", "not_converged", floor, lambda n: 1.0 + 2e-4 * math.sin(n / 900)),
        _run("stalled_losing_mass", "not_converged", floor, _settle(1500), out=lambda n: 0.993),
        _run("stalled_high", "not_converged", _fall(1.2, 8_000), _settle(1500)),
        _run("creeps_to_the_cap", "not_converged", lambda n: 10.0 ** (-n / 90_000), _settle(1500)),
        _run("too_few_iterations", "not_converged", _fall(5.0, 25_000), _settle(1500), cap=3_000),
        _run("residual_blows_up", "diverged", lambda n: 1.0 + n / 100 if n < 2_000 else None),
        _run("thrust_not_finite", "diverged", floor, lambda n: 1.0 if n < 4_000 else None),
    ]
