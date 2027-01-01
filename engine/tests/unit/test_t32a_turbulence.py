"""T32a: turbulent flow in the engine and what the page gets of it (CFD-02; ADR-037 decisions 21 to 23). The plates, the nozzle and the graphics card: tools/t32a/turbulence.py."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from rocketstudio.cfd_host import known as K
from rocketstudio.cfd_host import mesh as M
from rocketstudio.cfd_host import turbulence as T
from rocketstudio.cfd_host import vtk
from t28_helpers import GAS, C, F, cm, finished, flow_of, nozzle_values, post, simple

KERNELS = Path(__file__).resolve().parents[3] / "app" / "ui" / "shell" / "js" / "cfd" / "kernels.wgsl"


def nozzle(cells: int = 1500, **kw):
    return C.nozzle_case(simple(), GAS, cells=cells, domain=kw.pop("domain", "nozzle"), turbulent=True, **kw)


# ----------------------------------------------------------------------------- the wall

def test_the_law_of_the_wall_is_the_models_own():
    """du+/dy+ (1 + chi f_v1) = 1 with chi = kappa y+, from the sublayer, where u+ is y+, to the logarithm."""
    y = np.geomspace(0.5, 1e4, 60)
    h = 1e-5 * y
    chi = T.KAPPA * y
    assert np.abs((T.law(y + h) - T.law(y - h)) / (2 * h) * (1 + chi * T.fv1(chi)) - 1).max() < 1e-4
    assert T.law(np.array([0.5]))[0] == pytest.approx(0.5, rel=1e-4) and T.law(np.array([1e4]))[0] == pytest.approx(np.log(1e4) / 0.41 + 5.0, abs=0.06)


@pytest.mark.parametrize(("kind", "off"), [(np.float64, 1e-7), (np.float32, 3e-5)])
def test_the_distance_follows_from_the_reynolds_number_of_the_cell(kind, off):
    y = np.geomspace(0.2, 1e5, 200)
    assert np.abs(T.y_plus((y * T.law(y)).astype(kind)) / y - 1).max() < off


def test_shear_of_a_slow_flow_is_viscosity_times_slope():
    one = np.ones(1)
    tau, yp = T.at_wall(1e-3 * one, 0.1, one, one / 1.4, 1.4, 0.72, lambda t: 1e-3 * np.ones_like(t))
    assert tau[0] == pytest.approx(1e-3 * 1e-3 / 0.1, rel=1e-3) and yp[0] < 1
    assert T.at_wall(0 * one, 0.1, one, one, 1.4, 0.72, lambda t: 1e-3 * np.ones_like(t))[0][0] == 0


def test_between_two_cells_the_flux_is_that_of_the_layers_between_them():
    """Against a fine sum over the same straight line of nu~."""
    for a, b in ((0.5, 3.0), (8.0, 30.0), (200.0, 260.0)):
        x = np.linspace(a, b, 20001)
        q = 1 / (1 + x * T.fv1(x))
        fine = (b - a) / (0.5 * (q[1:] + q[:-1]) * np.diff(x)).sum()
        assert T.on_face(np.array([a]), np.array([b]), 1.0, 1.0)[0] + 1 == pytest.approx(fine, rel=6e-3)


def test_distances_from_a_wall():
    c = nozzle()
    s = F.Solver(c)
    there, d, g = ~c.mesh.blank, s.turb.d, s.geo64
    wall = np.interp(g["cx"][0], c.mesh.x[0], np.asarray(c.mesh.spec["wall"]))
    assert (d[there] > 0).all() and (d <= wall - g["cy"] + 1e-9)[there].all()
    j = int(np.argmin(np.abs(g["cx"][0] - 0.0)))
    assert d[:, j] == pytest.approx((1.0 - g["cy"])[:, j], rel=0.02, abs=3e-4)                     # at the throat the wall runs along the axis
    free = K.block(*np.meshgrid(np.linspace(0, 1, 5), np.linspace(0, 1, 5)), [(F.FIXED, (1, 0.5, 0, 0.7))] * 4, 1.4, np.array([1.0, 0.5, 0.0, 0.7]), "free", mu0=1e-4, turbulent=True)
    assert (F.Solver(free).turb.d == T.FAR).all()


# ----------------------------------------------------------------------------- the equation

def test_an_even_flow_keeps_the_turbulence_it_brings():
    sides = [(F.FIXED, (1, 0.5, 0.1, 0.7))] * 4
    c = K.block(*np.meshgrid(np.linspace(0, 1, 9), np.linspace(0, 1, 7)), sides, 1.4, np.array([1.0, 0.5, 0.1, 0.7]), "free", mu0=1e-4, turbulent=True)
    s = F.Solver(c)
    for _ in range(50):
        s.step()
    assert s.turb.nu == pytest.approx(T.NU_IN * 1e-4 * 0.7 ** 0.6, rel=1e-9)


def test_turbulence_never_turns_negative_and_grows_along_the_wall():
    c = nozzle(domain="nozzle_plume")
    s = F.Solver(c)
    for _ in range(300):
        s.step()
        assert (s.turb.nu[~c.mesh.blank] > 0).all()
    ratio = s.turb.nu / s.turb._nu(F.primitive(s.U, c.gamma))
    assert ratio[c.mesh.nj_in - 1, :c.mesh.i_exit].mean() > 3 * T.NU_IN and np.isfinite(s.U).all()


def test_it_takes_a_viscosity_a_steady_flow_and_a_wall_without_heat():
    c = nozzle()
    c.mu0 = 0.0
    with pytest.raises(ValueError, match="viscosity"):
        F.Solver(c)
    with pytest.raises(ValueError, match="steady"):
        F.Solver(nozzle(t_end_s=1e-5))
    c = nozzle()
    c.slots[C.WALL - 1] = (F.WALL, (0.0, 0.0, 0.5, 0.0))
    with pytest.raises(ValueError, match="no heat"):
        F.Solver(c)
    with pytest.raises(ValidationError, match="steady flow only"):
        cm.CfdInputs(model="turbulent", start="sudden")


def test_van_driests_second_theory_at_its_ends():
    """Constant density: the Karman-Schoenherr law; faster flow has less friction."""
    cf = K.van_driest_2(1e7, 1e-6)
    lo, hi = 1e-4, 1e-1
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if 0.242 / mid ** 0.5 > np.log10(1e7 * mid) else (lo, mid)
    assert cf == pytest.approx(0.242 * lo / (0.242 + 0.8686 * lo ** 0.5), rel=1e-9) and 0.0023 < cf < 0.0025
    assert K.van_driest_2(1e7, 3.0) / cf == pytest.approx(0.64, abs=0.03)


# ----------------------------------------------------------------------------- what is kept and shown

def test_a_result_keeps_its_turbulence_and_opens_with_it():
    v = finished(model="turbulent", iterations=400)
    f = flow_of(model="turbulent", iterations=400)
    assert v["case"]["model_name"] == "Turbulent" and "eddy_viscosity_ratio" in v["ranges"] and set(v["boundary_layer"]["y_plus"]) == {"throat", "exit", "least", "most"}
    assert f.forces()["rows"] == v["forces"]["rows"] and next(r for r in v["forces"]["rows"] if r["id"] == "friction")["axial_N"] < 0
    assert set(f.probe(0.0, 0.005)["values"]) == set(post.EVERY) and f.field("eddy_viscosity_ratio")[~f.case.mesh.blank].min() >= 0
    assert b"SCALARS eddy_viscosity_ratio float" in vtk.dumps(f, "t")
    kept = cm.without_field(v)
    assert "field" not in kept and "eddy" not in kept


def test_other_models_have_no_such_quantity():
    v, f = finished(model="laminar", iterations=300), flow_of(model="laminar", iterations=300)
    assert "eddy" not in v and set(f.names) == set(post.FIELDS)
    with pytest.raises(KeyError):
        f.field("eddy_viscosity_ratio")
    with pytest.raises(ValueError, match="mesh"):
        post.decode_eddy(finished(model="turbulent", iterations=400)["eddy"], np.ones((3, 3), bool))


def test_a_field_without_its_turbulence_or_with_odd_one_is_refused():
    i = cm.CfdInputs(domain="nozzle", model="turbulent", mesh="custom", cells=2000)
    c, k = cm.build(i, nozzle_values())
    done = {"case": c, "conditions": k, "U": c.U0, "nu": np.full(c.mesh.shape, np.nan), "history": [[1, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0]], "solver": {"id": "x", "name": "x"}}

    class Ctx:
        finished_flow = done
    with pytest.raises(cm.ModuleError) as e:
        cm.solve(i, {"nozzle": nozzle_values()}, {}, Ctx())
    assert e.value.code == "DIVERGED"


def test_the_arrays_for_the_graphics_card():
    c = nozzle(domain="nozzle_plume")
    a, h = C.arrays(c), C.header(c)
    assert h["turbulent"] is True and "turbulent" not in C.header(C.nozzle_case(simple(), GAS, cells=1500, laminar=True))
    assert a["turb"].shape == (*c.mesh.shape, 2) and a["spread"].shape == (*c.mesh.shape, 4) and (a["spread"] >= 0).all()
    nj, ni = c.mesh.shape
    assert C.memory_bytes(ni, nj, True, True, turbulent=True) - C.memory_bytes(ni, nj, True, True) == 32 * ni * nj


def test_the_kernels_have_the_same_constants():
    """A number changed on one side only would be seen by the comparison with the graphics card; this one needs none."""
    text = KERNELS.read_text(encoding="utf-8")
    n = {m[1]: m[2] for m in re.finditer(r"const (\w+) : f32 = ([\d.]+);", text)}
    assert (float(n["KAPPA"]), float(n["CB1"]), float(n["CB2"]), float(n["PRANDTL_T"]), float(n["NU_IN"])) == (T.KAPPA, T.CB1, T.CB2, T.PRANDTL_T, T.NU_IN)
    assert float(n["CV1_3"]) == pytest.approx(T.CV1 ** 3, rel=1e-9)
    law = text[text.index("fn law("):text.index("// Shear at a wall")]
    there = [float(v) for v in re.findall(r"\d+\.\d+", law)]
    for x in (*T.LAW, T.B_LAW):
        assert abs(x) in there, x
    for x in (T.LAW[2], T.LAW[3]):
        assert any(v == pytest.approx(x * x, rel=1e-8) for v in there)
    for t, w in T.GAUSS:
        both = [float(v) for v in re.findall(r"0\.\d{10,}", text[text.index("fn halves("):text.index("fn law(")])]
        assert min(abs(v - t) for v in both) < 1e-12 and min(abs(v - w) for v in both) < 1e-12


def test_slopes_across_faces_are_those_of_a_straight_mesh():
    x, y = np.meshgrid(np.linspace(0, 1, 5), np.linspace(0, 1, 6))
    c = K.block(x, y, [(F.FIXED, (1, 0.5, 0, 0.7))] * 4, 1.4, np.array([1.0, 0.5, 0.0, 0.7]), "free", mu0=1e-4, turbulent=True)
    s = F.Solver(c).turb.spread
    assert s[2, 1] == pytest.approx([0.2 / 0.25, 0.2 / 0.25, 0.25 / 0.2, 0.25 / 0.2]) and s[0, 0][0] == 0 and s[0, 0][2] == 0
    assert M.CLOSED == 99
