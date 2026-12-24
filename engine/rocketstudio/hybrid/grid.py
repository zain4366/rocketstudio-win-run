"""Thermochemistry for the hybrid chamber (HYB-04; ADR-019 decision 6): a precomputed O/F x Pc grid per propellant pair.

A grid (data/hybrid/grids/<id>.json, schema rocketstudio.hybrid-grid/2) holds NASA CEA results from our own T1 engine for one
library hybrid pair, shifting equilibrium: Tc, M, chamber gamma, c* and the vacuum thrust coefficient at the grid's reference area
ratio. tools/t19/make_grids.py writes it on the laptop with the CEA version and `generator_hash()` (the hash of the code and data
the values depend on); verify_T19 G1 compares interpolated values with direct CEA and the stored hash with the hash now.

Blocks (ADR-019 decision 14): fuel-rich equilibrium holds solid carbon. Where it disappears from the chamber the equilibrium gamma
jumps (about 4 %), and c* and Cf_vac have kinks where it disappears from the throat and from the exit; no interpolation across
those limits is accurate. The O/F of each limit is found at every Pc node and stored (`of_edges`), and the grid is one block
between each pair of limits, smooth inside. A block's O/F nodes are lo(Pc) * (hi(Pc)/lo(Pc))^t at the block's fixed t values.

Interpolation: four-point Lagrange (cubic) in t and in ln Pc through the nearest nodes of the block the point is in. Outside the
grid the point is clamped to the edge and flagged (`Thermo.clamped`); the motor warns, never silently. The nozzle at the motor's own
area ratio: a constant-gamma nozzle whose gamma reproduces the grid's Cf_vac at eps_ref (as the T7 tables do), precomputed per area
ratio on the grid nodes and interpolated the same way (`Grid.at_eps`).
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..core.appinfo import REPO, data_dir
from ..propellants import ideal

SCHEMA = "rocketstudio.hybrid-grid/2"
QUANTITIES = ("Tc_K", "M_kg_mol", "gamma", "cstar_m_s", "Cf_vac")
# The axes (ADR-019): Pc 0.1-10 MPa log-spaced; O/F from OF_MIN to OF_MAX in four blocks, BLOCK_NODES nodes each
DEFAULT_PC = [1e5 * 100.0 ** (i / 24.0) for i in range(25)]
EDGES = ("lowest O/F", "no solid carbon in the chamber", "no solid carbon at the throat", "no solid carbon at the exit", "highest O/F")
BLOCK_NODES = (14, 6, 10, 46)
# No node sits on a solid-carbon limit: within about 1 % of a block of the throat limit CEA's throat search stops at Mach 0.98-1.001
# and c* scatters by about 0.1 %. The nodes start this fraction of the block inside the limit; the cubic carries on to it
LIMIT_GAP = 0.02
OF_MAX = 20.0
EPS_REF = 8.0
PAIRS = {"N2O/HTPB": "n2o_htpb", "N2O/paraffin": "n2o_paraffin", "N2O/ABS": "n2o_abs", "GOX/HTPB": "gox_htpb"}
# The lowest O/F of each pair's grid, from which NASA CEA solves at every pressure of DEFAULT_PC. Below it CEA's exit state at EPS_REF
# has no solution at low pressure (exhaust below about 850 K, a quarter or more of it graphite; ADR-019 decision 14). The engine
# clamps to this edge and warns, as at every other edge
OF_MIN = {"N2O/HTPB": 1.6, "N2O/paraffin": 1.0, "N2O/ABS": 1.2, "GOX/HTPB": 0.7}
HASH_PATTERNS = ("tools/t19/make_grids.py", "engine/rocketstudio/hybrid/grid.py", "engine/rocketstudio/thermo/*.py",
                 "engine/rocketstudio/propellants/sources.py", "engine/rocketstudio/propellants/library.py",
                 "engine/rocketstudio/propellants/module.py", "data/propellants/library.json", "data/propellants/ingredients*.json")


class GridError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def generator_hash(root: Path = REPO) -> str:
    """Hash of everything a grid's values depend on (POSIX path order, LF line ends)."""
    files = sorted({f for p in HASH_PATTERNS for f in root.glob(p) if f.is_file()}, key=lambda f: f.relative_to(root).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(root).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _lagrange_table(xs: list[float]) -> list[tuple[float, ...]]:
    """Per four-node window of the axis: its nodes and the reciprocal denominators of their Lagrange weights."""
    out = []
    for i in range(len(xs) - 3):
        w = xs[i:i + 4]
        out.append((*w, *(1.0 / math.prod(a - b for b in w if b != a) for a in w)))
    return out


def _weights4(xs: list[float], table: list[tuple[float, ...]], x: float) -> tuple[int, float, float, float, float]:
    """The first of the four nodes around x and the four Lagrange weights (the solver's inner loop: no loops here)."""
    i = min(max(bisect_right(xs, x) - 2, 0), len(table) - 1)
    x0, x1, x2, x3, c0, c1, c2, c3 = table[i]
    a, b, c, d = x - x0, x - x1, x - x2, x - x3
    ab, cd = a * b, c * d
    return i, b * cd * c0, a * cd * c1, ab * d * c2, ab * c * c3


@dataclass(frozen=True)
class Thermo:
    Tc: float
    M: float
    gamma: float
    cstar: float
    cf_vac: float            # at the motor's area ratio
    pe_over_pc: float
    clamped: str             # "" or what was clamped ("O/F 0.31 below 0.5", ...)


def block_t(k: int) -> list[float]:
    """The t values of block k's nodes: evenly spaced, LIMIT_GAP inside the solid-carbon limits, on the grid's own two ends."""
    n, last = BLOCK_NODES[k], len(BLOCK_NODES) - 1
    a, b = (0.0 if k == 0 else LIMIT_GAP), (1.0 if k == last else 1.0 - LIMIT_GAP)
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def node_of(lo: float, hi: float, t: float) -> float:
    """O/F of the node at t (0..1) of a block that spans lo..hi at this Pc."""
    return lo * (hi / lo) ** t


class Grid:
    def __init__(self, doc: dict, name: str = "grid"):
        if doc.get("schema") != SCHEMA:
            raise GridError("GRID_SCHEMA", f"{name}: not a {SCHEMA} file")
        self.doc = doc
        self.pair = doc["pair"]
        self.pc = [float(v) for v in doc["axes"]["pc_Pa"]]
        self.lpc = [math.log(v) for v in self.pc]
        n = len(self.pc)
        self.edges = [[float(x) for x in e] for e in doc["of_edges"]]
        self.t = [[float(x) for x in b["t"]] for b in doc["blocks"]]
        if n < 4 or self.pc != sorted(self.pc) or any(len(t) < 4 or t != sorted(t) or t[0] < 0.0 or t[-1] > 1.0 for t in self.t):
            raise GridError("GRID_AXES", f"{name}: axes need at least four increasing values (t within 0 to 1)")
        if len(self.edges) != len(self.t) + 1 or any(len(e) != n for e in self.edges):
            raise GridError("GRID_SHAPE", f"{name}: of_edges is not {len(self.t) + 1} x {n}")
        if any(not 0.0 < a < b for lo, hi in zip(self.edges, self.edges[1:]) for a, b in zip(lo, hi)):
            raise GridError("GRID_AXES", f"{name}: the block limits do not increase in O/F")
        if len(set(self.edges[0])) != 1 or len(set(self.edges[-1])) != 1:
            raise GridError("GRID_AXES", f"{name}: the grid's lowest and highest O/F must not depend on Pc")
        self.of = [self.edges[0][0], self.edges[-1][0]]         # the O/F range
        self.eps_ref = float(doc["eps_ref"])
        self.v: dict[str, list] = {}                            # quantity -> block -> t node -> Pc node
        for q in QUANTITIES:
            self.v[q] = []
            for t, b in zip(self.t, doc["blocks"]):
                rows = b["values"][q]
                if len(rows) != len(t) or any(len(r) != n for r in rows):
                    raise GridError("GRID_SHAPE", f"{name}: {q} is not {len(t)} x {n}")
                if any(not (isinstance(x, (int, float)) and math.isfinite(x)) for r in rows for x in r):
                    raise GridError("GRID_VALUE", f"{name}: {q} holds a non-finite value")
                self.v[q].append([[float(x) for x in r] for r in rows])
        self.g_noz = [[[ideal.gamma_from_cf_vac(x, self.eps_ref) for x in r] for r in b] for b in self.v["Cf_vac"]]
        self._lpc4 = _lagrange_table(self.lpc)
        self._t4 = [_lagrange_table(t) for t in self.t]
        self._eps: dict[float, tuple[list, list]] = {}
        self._lock = threading.Lock()

    def at_eps(self, eps: float) -> tuple[list, list]:
        """Cf_vac and pe/pc on the nodes (block, t node, Pc node) at area ratio eps (cached per eps)."""
        key = round(float(eps), 12)
        with self._lock:
            got = self._eps.get(key)
            if got is None:
                same = abs(eps - self.eps_ref) <= 1e-12 * self.eps_ref
                nz = [[[ideal.nozzle(g, 1.0, eps=eps) for g in r] for r in b] for b in self.g_noz]
                cf = self.v["Cf_vac"] if same else [[[z["Cf_vac"] for z in r] for r in b] for b in nz]
                got = (cf, [[[z["pe_Pa"] for z in r] for r in b] for b in nz])
                self._eps[key] = got
            return got

    def locate(self, of: float, pc: float) -> tuple[int, tuple, tuple]:
        """The block of a point clamped to the grid, and its first node and four weights in t and in ln Pc: (block, in t, in ln Pc)."""
        pj = _weights4(self.lpc, self._lpc4, math.log(min(max(pc, self.pc[0]), self.pc[-1])))
        j, w0, w1, w2, w3 = pj
        k, lo, last, top = 0, self.of[0], len(self.t) - 1, self.of[1]
        of = min(max(of, lo), top)
        while True:
            if k == last:
                hi = top
                break
            e = self.edges[k + 1]
            hi = w0 * e[j] + w1 * e[j + 1] + w2 * e[j + 2] + w3 * e[j + 3]
            if of < hi:
                break
            k, lo = k + 1, hi
        return k, _weights4(self.t[k], self._t4[k], math.log(of / lo) / math.log(hi / lo)), pj

    @staticmethod
    def _at(table: list, at: tuple) -> float:
        k, (i, a0, a1, a2, a3), (j, b0, b1, b2, b3) = at
        rows = table[k]
        p, q, r, s = rows[i], rows[i + 1], rows[i + 2], rows[i + 3]
        j1, j2, j3 = j + 1, j + 2, j + 3
        return (a0 * (b0 * p[j] + b1 * p[j1] + b2 * p[j2] + b3 * p[j3]) + a1 * (b0 * q[j] + b1 * q[j1] + b2 * q[j2] + b3 * q[j3])
                + a2 * (b0 * r[j] + b1 * r[j1] + b2 * r[j2] + b3 * r[j3]) + a3 * (b0 * s[j] + b1 * s[j1] + b2 * s[j2] + b3 * s[j3]))

    def cstar(self, of: float, pc: float) -> float:
        """c* alone, clamped to the grid (the chamber solve's inner loop)."""
        return self._at(self.v["cstar_m_s"], self.locate(of, pc))

    def _note(self, of: float, pc: float) -> str:
        note = []
        if of < self.of[0] or of > self.of[-1]:
            note.append(f"O/F {of:.4g} outside the grid ({self.of[0]:g}-{self.of[-1]:g})")
        if pc < self.pc[0] or pc > self.pc[-1]:
            note.append(f"Pc {pc:.4g} Pa outside the grid ({self.pc[0]:.3g}-{self.pc[-1]:.3g} Pa)")
        return "; ".join(note)

    def raw(self, of: float, pc: float) -> tuple[dict[str, float], str]:
        """Interpolated grid quantities at (of, pc) with the clamp note."""
        at = self.locate(of, pc)
        return {q: self._at(self.v[q], at) for q in QUANTITIES}, self._note(of, pc)

    def point(self, of: float, pc: float, eps: float) -> Thermo:
        cf, pr = self.at_eps(eps)
        at = self.locate(of, pc)
        r = {q: self._at(self.v[q], at) for q in QUANTITIES}
        return Thermo(r["Tc_K"], r["M_kg_mol"], r["gamma"], r["cstar_m_s"], self._at(cf, at), self._at(pr, at), self._note(of, pc))

    def cell_centres(self) -> list[tuple[float, float]]:
        """The middle (t, ln Pc) of every cell of every block, the narrow cells between the last nodes and a block's limits included."""
        out = []
        for j in range(len(self.pc) - 1):
            x = 0.5 * (self.lpc[j] + self.lpc[j + 1])
            i, *w = _weights4(self.lpc, self._lpc4, x)
            e = [sum(a * b for a, b in zip(w, row[i:i + 4])) for row in self.edges]
            for k, ts in enumerate(self.t):
                out += [(node_of(e[k], e[k + 1], 0.5 * (a + b)), math.exp(x)) for a, b in zip([0.0, *ts], [*ts, 1.0]) if b > a]
        return out

    def summary(self) -> dict[str, Any]:
        d = self.doc
        return {"pair": self.pair, "file": d.get("file"), "of_range": list(self.of), "pc_range_Pa": [self.pc[0], self.pc[-1]],
                "nodes": [sum(len(t) for t in self.t), len(self.pc)], "eps_ref": self.eps_ref, "cea_version": d.get("cea_version"),
                "generator_code_hash": d.get("generator_code_hash"), "generated_by": d.get("generated_by"),
                "generated_source": d.get("generated_source"), "source": d.get("source")}


def grids_dir() -> Path:
    return data_dir() / "hybrid" / "grids"


@lru_cache(maxsize=16)
def _load(path: str) -> Grid:
    p = Path(path)
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["file"] = p.name
    return Grid(doc, p.name)


def shipped(folder: Path | None = None) -> list[str]:
    d = Path(folder or grids_dir())
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            out.append(json.loads(f.read_text(encoding="utf-8"))["pair"])
        except (OSError, ValueError, KeyError):
            continue
    return out


def for_pair(pair: str, folder: Path | None = None) -> Grid:
    if pair not in PAIRS:
        raise GridError("HYBRID_PAIR", f"no thermochemistry grid for {pair!r}",
                        why="GOX/PMMA has no NASA CEA data yet (PMMA's heat of formation is unresolved, T7)" if pair == "GOX/PMMA" else "",
                        fix="one of: " + ", ".join(PAIRS), field="propellant.pair")
    p = Path(folder or grids_dir()) / f"{PAIRS[pair]}.json"
    if not p.is_file():
        raise GridError("GRID_MISSING", f"the thermochemistry grid for {pair} is not installed ({p.name})",
                        fix="tools\\run_T19.ps1 -Stage grids generates it on the laptop", field="propellant.pair")
    return _load(str(p))
