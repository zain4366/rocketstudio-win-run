"""The measurements of T29 that need no graphics card (tools/run_T29.py engine; verify_T29 reads what they return from results/T29/engine.json).

Every part drives the code the app runs, most of it over HTTP against a sidecar of its own. What the numbers should be is worked out in verify_T29 itself. The engine's own solver stands in for the
graphics card (by_hand); flows on a card are in tools/t29/flows.py."""

from __future__ import annotations

import copy
import json
import math
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "engine" / "tests" / "unit", ROOT / "tools", ROOT / "tools" / "t29"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import before_t29 as before  # noqa: E402
import flows  # noqa: E402

t28 = flows.t28("parts")
CARD, by_hand, sidecar = t28.CARD, t28.by_hand, t28.sidecar
KNSB, SMALL_ROCKET = "knsb-dual-deploy", "l1-generic-h"
TINY = {"mesh": "custom", "cells": 2000, "max_iterations": 100}
LONG = {"max_iterations": 20000}                             # for a run whose samples are settled_history(): the cap must not end it
PORT = {"geometry_source": "solid", "instant": "peak", "t_burn_s": None, "gap_m": None, "machs": None, **TINY}
BODY = {"geometry_source": "design", "instant": None, "t_burn_s": None, "gap_m": None, "machs": [1.5], "altitude_m": None, **TINY}


@contextmanager
def app():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sidecar(Path(tmp)) as api:
        api.folder = Path(tmp)
        yield api


def new_project(api, name: str = "flow", **modules) -> None:
    """An empty project with these inputs, not solved."""
    api.post("/v1/project/new", {"name": name, "discard": True})
    for m, inputs in modules.items():
        api.put(m, inputs)


def open_example(api, name: str, solve: tuple[str, ...] = ()) -> None:
    api.post("/v1/project/open", {"path": str(ROOT / "examples" / f"{name}.rocketstudio"), "discard": True})
    for m in solve:
        solved(api, m)


def solved(api, module: str) -> dict:
    out = api.run(module)[-1]
    if out["status"] != "solved":
        raise RuntimeError(f"{module}: {json.dumps(out)[:400]}")
    return out


def results(api, module: str) -> dict:
    return json.loads(api.get("/v1/project/document")["text"])["results"][module]


def flown(api) -> dict:
    """The flight of the project as it is now. In this process: the sidecar's flight engine is a program of its own, which these parts do not start."""
    from rocketstudio.core import pipeline
    from rocketstudio.io import project_file
    p = project_file.loads(api.get("/v1/project/document")["text"])
    out = pipeline.solve(p, "flight", use_cache=False)[-1]
    if out.status != "solved":
        raise RuntimeError(f"flight: {out}")
    return p.results["flight"].values


def refused(api, path: str, body, status: int, code: str) -> bool:
    """The route refuses with this code and says what to do."""
    st, b = api.ask(path, body)
    return st == status and b.get("code") == code and bool(b.get("message")) and (bool(b.get("fix")) or bool(b.get("field"))) or f"{st} {json.dumps(b)[:200]}"


def estimate(api, **changes) -> dict:
    api.change("cfd", **changes)
    return api.post("/v1/cfd/estimate", {"adapter": CARD})


def next_point(api, head: dict, done: dict) -> tuple[dict, dict]:
    from rocketstudio.cfd_host import case as C
    st, b = api.raw("POST", "/v1/cfd/next", C.pack({"id": head["id"], "adapter": CARD["name"], "seconds": 1.0, "ms_per_iteration": 2.0, "bytes": 1000}, {"U": np.asarray(done["U"]), "history": np.asarray(done["history"], float)}))
    if st != 200:
        raise RuntimeError(b[:300])
    return C.unpack(b)


def run(api, iterations: int = 100, history=None, stop_at: int | None = None) -> tuple[dict, dict, list[float]]:
    """A run as the page does it: (page, head of the first case, Mach numbers worked out). history: what the points' monitor says instead of the hundred iterations it really took; stop_at: the point the user
    stops in."""
    st, head, arrays = api.case()
    if st != 200:
        raise RuntimeError(f"case: {st} {json.dumps(head)[:300]}")
    seen, at = [head.get("mach")], 0
    while True:
        done = by_hand(api, head, iterations)
        rows = history if history is not None and at != stop_at else done["history"]
        if at == stop_at or at + 1 >= len(head.get("machs") or [0]):
            st, page = api.finish(head, done["U"], rows, stopped=at == stop_at)
            if st != 200:
                raise RuntimeError(f"finish: {st} {json.dumps(page)[:300]}")
            return page, {**head, "arrays": arrays}, seen
        h, _ = next_point(api, head, {**done, "history": rows})
        at += 1
        seen.append(h["mach"])


def settled_history() -> list[list[float]]:
    """The samples of a run that settled: what comes after a sweep does not depend on how the flow got there, and a hundred iterations are not enough for it."""
    return [[n, 10.0 ** (-n / 1000), 1.0 + math.exp(-n / 300), 1.5, 1.0, 1.0, 0.0] for n in range(0, 5001, 50)]


# ----------------------------------------------------------------------------- meshes (R1)

def p_meshes() -> dict:
    rows = []
    with app() as api:
        open_example(api, KNSB, ("solid", "design"))
        api.post("/v1/cfd/create")
        for source, base in (("solid", PORT), ("design", BODY)):
            for preset in ("draft", "coarse", "medium", "fine"):
                e = estimate(api, **{**base, "mesh": preset})
                rows.append({"source": source, "preset": preset, "cells": e["cells"], "bytes": e["memory"]["bytes"]})
    return {"rows": rows}


# ----------------------------------------------------------------------------- the drag table in Aerodynamics and in the flight (D1)

MACHS = [0.6, 1.2, 1.6, 2.2]


def p_drag_table() -> dict:
    """A sweep worked out to its end by the engine's own solver, sent to Aerodynamics, chosen, flown."""
    from rocketstudio.aero import drag as D
    from rocketstudio.aero import geometry as geo
    from rocketstudio.aero import module as am
    with app() as api:
        open_example(api, SMALL_ROCKET, ("aero",))
        first, plain = results(api, "aero")["values"], flown(api)
        api.post("/v1/cfd/create")
        api.change("cfd", **{**BODY, "machs": MACHS, "max_iterations": 20000})
        solved(api, "cfd")
        sweep = api.get("/v1/cfd/page")["results"]["sweep"]
        api.post("/v1/cfd/send", {})
        solved(api, "aero")
        waiting = results(api, "aero")["values"]
        api.post("/v1/aero/source", {"cd": "cfd", "cna": "builtin"})
        solved(api, "aero")
        aero, fl = results(api, "aero"), flown(api)
        curve, inputs = aero["values"]["flight_curves"]["cd"], json.loads(api.get("/v1/project/document")["text"])["modules"]
        design = inputs["design"]["inputs"]
        table = inputs["aero"]["inputs"]["cfd"]
        model, air = geo.build(design, am.configuration(design, None)[0]), D.isa(0.0)
        parts, rows = {p["id"]: p["cd"] for p in table["parts"]}, []
        for k, m in enumerate(table["mach"]):
            up = D.build_up(model, m, air)
            body = sum(r["pressure"] for r in up["rows"] if r["id"] in parts)
            rows.append({"mach": m, "cd": curve["power_off"][curve["mach"].index(m)], "cd_without_body_pressure": up["cd"] - body, "cd_body_pressure": sum(cd[k] for cd in parts.values()), "cd_body_pressure_build_up": body,
                         "verdict": sweep[k]["verdict"], "iterations": sweep[k]["iterations"]})
        at = dict(zip(curve["mach"], curve["body_pressure"]))
        lo, hi = table["mach"][0], table["mach"][-1]
        ends = [v == at[lo] for m, v in at.items() if m < lo] + [v == at[hi] for m, v in at.items() if m > hi]
        name = fl["adapter"]["drag_source"]
        api.post("/v1/aero/source", {"cd": "builtin", "cna": "builtin"})
        again = flown(api)
        api.post("/v1/aero/source", {"cd": "cfd", "cna": "builtin"})
        same_shape = api.get("/v1/aero/state")["cfd"]["other_shape"] is False and not any(w["code"] == "CFD_OTHER_SHAPE" for w in aero["values"]["warnings"])
        nose = next(c for c in design["rocket"]["children"][0]["children"] if c["type"] == "nose_cone")
        nose["length_m"] *= 1.2
        api.put("design", design)
        solved(api, "aero")
        warned = [w for w in results(api, "aero")["values"]["warnings"] if w["code"] == "CFD_OTHER_SHAPE"]
    return {"rows": rows, "build_up_as_before": waiting["drag"] == first["drag"] == aero["values"]["drag"] and "flight_curves" not in waiting and again["summary"]["apogee_agl_m"] == plain["summary"]["apogee_agl_m"],
            "flight_source_named": "flow field" in name and name != plain["adapter"]["drag_source"], "ends_held": len(ends) > 2 and all(ends), "other_shape_warned": same_shape and bool(warned), "drag_source": name,
            "apogee_build_up_m": plain["summary"]["apogee_agl_m"], "apogee_cfd_m": fl["summary"]["apogee_agl_m"], "max_mach": fl["summary"]["max_mach"]}


# ----------------------------------------------------------------------------- every route (A1)

def _empty_project(api, res: dict) -> None:
    api.post("/v1/project/new", {"name": "empty", "discard": True})
    api.post("/v1/cfd/create")
    p = api.get("/v1/cfd/page")
    why = {s["id"]: (s["available"], s["why"]) for s in p["choices"]["sources"]}
    res["three_cases_offered"] = list(why) == ["nozzle", "solid", "design"] and why["nozzle"][0] and not why["solid"][0] and "Solid Motor" in why["solid"][1] and not why["design"][0] and "Rocket Designer" in why["design"][1] or why
    api.change("cfd", **PORT)
    a, b = refused(api, "/v1/cfd/estimate", {}, 409, "NO_MOTOR"), api.case()
    res["port_without_grain_said"] = a is True and b[0] == 409 and b[1]["code"] == "MOTOR_NOT_SOLVED" and bool(b[1]["fix"]) or f"{a} {b[:2]}"
    api.change("cfd", **BODY)
    a, b = refused(api, "/v1/cfd/estimate", {}, 409, "NO_ROCKET"), api.case()
    res["body_without_rocket_said"] = a is True and b[0] == 409 and b[1]["code"] == "ROCKET_NOT_SOLVED" and bool(b[1]["fix"]) or f"{a} {b[:2]}"
    res["send_without_table_refused"] = refused(api, "/v1/cfd/send", {}, 409, "NO_TABLE")


def _views(api, r: dict, at: tuple[float, float]) -> dict:
    """The routes that look at a finished field, for whichever case it is."""
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import post
    f = post.Flow.of(results(api, "cfd")["values"])
    there, bad = ~f.case.mesh.blank, []
    for name in post.FIELDS:
        st, b = api.raw("GET", f"/v1/cfd/field?name={name}")
        h, a = C.unpack(b)
        want = f.field(name)
        if st != 200 or not np.array_equal(a["q"].reshape(want.shape)[there], want[there].astype("f4")) or not h["range"]["min"] <= h["range"]["low"] < h["range"]["high"] <= h["range"]["max"]:
            bad.append(name)
    x, y = at
    q, out = api.post("/v1/cfd/probe", {"x_m": x, "r_m": y}), api.post("/v1/cfd/probe", {"x_m": x, "r_m": 1e3})
    ln = api.post("/v1/cfd/line", {"from": [x, 0.6 * y], "to": [x, 1.4 * y], "points": 30})
    csv = Path(api.post("/v1/cfd/line", {"from": [x, 0.6 * y], "to": [x, 1.4 * y], "points": 30, "save": True})["path"]).read_text(encoding="ascii").splitlines()
    v = api.post("/v1/cfd/vtk")
    raw = Path(v["path"]).read_bytes()
    s = api.post("/v1/cfd/streamlines", {"count": 8})["lines"]
    return {"field_every_name": not bad or bad, "probe": q["inside"] is True and q["values"]["mach"] == f.probe(x, y)["values"]["mach"] and out["inside"] is False,
            "line": len(ln["distance_m"]) == 30 and set(ln["fields"]) == set(post.FIELDS) and any(m is not None for m in ln["fields"]["mach"]) and len(csv) == 31,
            "vtk": raw.startswith(b"# vtk DataFile") and f"CELLS {r['mesh']['cells']} ".encode() in raw and v["fields"] == raw.count(b"SCALARS") + raw.count(b"VECTORS"), "streamlines": len(s) == 8 and all(len(q) > 3 for q in s), "lines": s}


def _both(res: dict, a: dict, b: dict) -> None:
    for k in ("field_every_name", "probe", "line", "vtk", "streamlines"):
        res[k] = a[k] is True and b[k] is True or f"port {a[k]}, body {b[k]}"


def _port(api, res: dict) -> dict:
    """The motor of the KNSB example: four BATES segments."""
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import mesh as M
    open_example(api, KNSB)
    api.post("/v1/cfd/create")
    api.change("cfd", **PORT)
    a = refused(api, "/v1/cfd/estimate", {}, 409, "NO_MOTOR")
    res["port_unsolved_grain_said"] = a is True and "not been simulated" in api.ask("/v1/cfd/estimate", {})[1]["message"] or a
    solved(api, "solid")
    solid = results(api, "solid")["values"]
    inst, seg = api.get("/v1/cfd/page")["solid"]["instants"], solid["geometry"]["segments"][0]
    t = {k: estimate(api, instant=k)["port"]["t_s"] for k in ("start", "peak", "end")}
    n = solid["nominal"]
    res["port_instants"] = t == {k: inst[k] for k in t} and t["start"] == n["t_ignition_s"] and t["start"] < t["end"] <= n["t_web_burnout_s"] and t["start"] <= t["peak"] <= inst["to"] or f"{t} {inst}"
    own = 0.4 * t["start"] + 0.6 * t["end"]
    e = estimate(api, instant="custom", t_burn_s=own)["port"]
    pc = float(np.interp(own, n["curves"]["t_s"], n["curves"]["pc_Pa"]))
    res["port_custom_time"] = e["t_s"] == own and abs(e["motor_pressure_Pa"] / pc - 1) < 1e-9 or e
    api.change("cfd", t_burn_s=99.0)
    res["port_custom_outside_refused"] = refused(api, "/v1/cfd/estimate", {}, 409, "TIME_OUTSIDE_BURN")
    api.change("cfd", **PORT)

    sizes = {k: estimate(api, mesh=k) for k in M.PRESETS}
    ok = {"port": all(abs(sizes[k]["cells"] / x - 1) < 0.05 and sizes[k]["memory"]["bytes"] > 0 and sizes[k]["time"]["iterations"] > 0 for k, x in M.PRESETS.items())}
    api.post("/v1/settings/set", {"values": {"gpu.memory_percent": 10}})
    small = {"name": "A small card", "max_buffer_bytes": int(sizes["fine"]["memory"]["bytes"] * 5)}
    api.change("cfd", mesh="fine")
    m, (st, b, _) = api.post("/v1/cfd/estimate", {"adapter": small})["memory"], api.case(small)
    res["estimate_memory_limit"] = m["fits"] is False and st == 409 and b["code"] == "NO_MEMORY" and f"{m['largest_cells']:,}" in b["fix"] or f"{st} {json.dumps(b)[:200]}"
    api.post("/v1/settings/set", {"values": {"gpu.memory_percent": None}})

    e = estimate(api, **{**PORT, "max_iterations": 3000})    # far enough that the gas made and the gas that leaves are the same: the lines of the flow need that
    page, head, _ = run(api, 3000)
    r, arrays = page["results"], head["arrays"]
    cells = head["ni"] * head["nj"]
    res["port_estimate_and_case"] = head["cells"] == e["cells"] == int(arrays["there"].sum()) and head["watch"] == "port" and arrays["U"].size == 4 * cells and [o["kind"] for o in head["outline"]].count("grain") == 4 and head["rules"]["cap"] == 3000
    res["port_finish"] = page["status"] == "solved" and r["case"]["source"] == "solid" and r["solver"]["adapter"] == CARD["name"] and "field" not in r and len(r["port"]["core"]) == 4 and len(r["lines"]) > 0 and r["case"]["t_s"] == inst["peak"]
    res["finish_judges_itself"] = r["convergence"]["verdict"] == "not_converged" and any("not converged" in w for w in page["warnings"])
    grains = r["port"]["state"]["grains"]                    # x from the head end; the picture's x begins at the throat
    drawn = [o for o in C.unpack(api.raw("GET", "/v1/cfd/mesh")[1])[0]["outline"] if o["kind"] == "grain"]
    web = r["port"]["state"]["web"][0]
    core = api.get("/v1/project/document")["text"]
    core = json.loads(core)["modules"]["solid"]["inputs"]["segments"][0]
    res["port_round_ports_exact"] = r["port"]["estimate"] is False and all(abs(g["radius"] - (core["core_diameter_m"] / 2 + web)) < 0.01 * g["radius"] for g in grains) and all(abs((g["x1"] - g["x0"]) - (core["length_m"] - 2 * web)) < 1e-9 for g in grains) or f"web {web} {grains[0]}"
    st, b = api.finish({"id": api.case()[1]["id"]}, np.zeros(12), [[0, 1, 1, 1, 1, 1, 0]])
    res["finish_wrong_size_refused"] = st == 400 and b["code"] == "BAD_FIELD" and bool(b["fix"])
    ids = [c["id"] for c in r["compare"]]
    res["port_compared_with_one_dimensional"] = ids[:2] == ["mdot_kg_s", "nozzle_total_pressure_Pa"] and ids.count("core_mach_4") == 1 and all(c["one_dimensional"] > 0 and abs(c["flow"] / c["one_dimensional"] - 1 - c["difference"]) < 1e-9 for c in r["compare"])
    box = [(o["points"][0][0], o["points"][1][0], o["points"][0][1]) for o in drawn]                          # each grain's two faces and its bore
    seen = _views(api, r, (0.5 * (box[-1][0] + box[-1][1]), 0.6 * box[-1][2]))

    def on_wall(x, y):
        return any((x0 - 1e-3 <= x <= x1 + 1e-3 and abs(y - bore) < 0.06 * bore) or (y > 0.94 * bore and min(abs(x - x0), abs(x - x1)) < 1.5e-3) for x0, x1, bore in box)
    starts = [s[0] for s in seen["lines"]]
    res["port_lines_start_at_the_wall"] = all(on_wall(*p) for p in starts) and all(s[-1][0] > 0 for s in seen["lines"]) or [starts, box]
    for k in ("core", "head", "mdot"):
        want = {"core": max(q["mach"] for q in r["port"]["core"]), "head": r["port"]["head_pressure_Pa"], "mdot": r["port"]["mdot_kg_s"]}[k]
        ok[k] = _calc(api, k, want)
    api.change("cfd", **PORT)
    st, head, _ = api.case()
    done = by_hand(api, head, 100)
    solid_in = json.loads(api.get("/v1/project/document")["text"])["modules"]["solid"]["inputs"]
    api.put("solid", {**solid_in, "segments": [{**s, "length_m": s["length_m"] * 0.9} for s in solid_in["segments"]]})
    st, page = api.finish(head, done["U"], done["history"])
    res["port_after_change_is_outdated"] = st == 200 and page["status"] == "stale" and bool(page["why"]) or f"{st} {page.get('status')}"
    api.put("solid", solid_in)
    solved(api, "solid")
    out = solved(api, "cfd")
    page = api.get("/v1/cfd/page")
    res["cpu_port"] = out["status"] == "solved" and page["results"]["solver"]["id"] == "numpy" and page["results"]["solver"]["adapter"] is None and page["results"]["case"]["source"] == "solid"
    res["_report_port"] = _section(api)
    return {"views": seen, "ok": ok, "sizes": sizes}


def _other_motors(api, res: dict) -> None:
    from t21a_helpers import segment_sum
    from rocketstudio.solid import checks
    demo = checks.demo_motors()

    def with_motor(m: dict) -> None:
        new_project(api, "motor", solid=copy.deepcopy(m))
        solved(api, "solid")
        api.post("/v1/cfd/create")
        api.change("cfd", **PORT)
    with_motor(demo["Star"])
    e = api.post("/v1/cfd/estimate", {"adapter": CARD})["port"]
    r = run(api)[0]["results"]["port"]
    k = int(np.argmin(np.abs(np.array((s := results(api, "solid")["values"])["by_segment"]["curves"]["t_s"]) - r["t_s"])))
    area = math.pi * r["state"]["grains"][0]["radius"] ** 2
    first = s["geometry"]["segments"][0]["port_area_initial_m2"]
    res["port_other_ports_equivalent_said"] = e["estimate"] is True and r["estimate"] is True and any("round port of the same area" in n for n in r["notes"]) and area > first and k >= 0 or r["notes"]
    with_motor(demo["Rod and tube"])
    res["port_shape_refused"] = refused(api, "/v1/cfd/estimate", {}, 409, "PORT_NOT_ROUND")
    m = copy.deepcopy(demo["BATES x3"])
    for s in m["segments"]:
        s["inhibited"] = {"forward": True, "aft": True}
    with_motor(m)
    r = run(api)[0]["results"]["port"]["state"]["grains"]
    res["port_inhibited_faces"] = len(r) == 3 and all(g["flow"]["fore"] == g["flow"]["aft"] == 0 < g["flow"]["bore"] and abs(g["x1"] - g["x0"] - s["length_m"]) < 1e-9 for g, s in zip(r, m["segments"])) or r
    with_motor(segment_sum.motor_inputs(segment_sum.STACKS["different_gas"]))
    p = run(api)[0]["results"]
    theta, made = [g["theta"] for g in p["port"]["state"]["grains"]], sum(sum(g["flow"].values()) for g in p["port"]["state"]["grains"])
    res["port_two_propellants"] = len({round(q, 6) for q in theta}) > 1 and abs(made / p["port"]["motor_mdot_kg_s"] - 1) < 1e-9 or f"{theta} {made}"


def _calc(api, which: str, want: float) -> bool:
    st, b = api.ask("/v1/help/calc", {"id": f"cfd-kpi-{which}"})
    return st == 200 and bool(b["formula"]) and len(b["inputs"]) >= 2 and all(x.get("value") is not None for x in b["inputs"]) and abs(b["result"]["value"] - want) <= 1e-9 * abs(want) and bool(b["references"]) or f"{st} {json.dumps(b)[:300]}, wanted {want}"


def _section(api) -> str:
    """The flow field's part of the report, as text."""
    from rocketstudio.reports import full
    from rocketstudio.reports.doc import Document, Formatter
    from rocketstudio.reports.kinds import Ctx
    ctx = Ctx(api.side, Formatter(api.side.prefs.get()))
    return json.dumps([str(b.data) for b in full.topic(ctx, Document(kind="full", title="", subtitle="", fmt=ctx.fmt, status={}), "cfd").blocks])


def _body(api, res: dict, port: dict) -> None:
    from rocketstudio.aero import drag as D
    from rocketstudio.cfd_host import mesh as M
    from rocketstudio.core.store import RunStore
    open_example(api, KNSB, ("solid", "design"))
    api.post("/v1/cfd/create")
    design = results(api, "design")["values"]["design"]
    parts = [c for s in design["rocket"]["children"] for c in s["children"] if c["type"] in ("nose_cone", "body_tube", "transition")]
    p = api.get("/v1/cfd/page")["design"]
    res["body_from_rocket"] = p["status"] == "solved" and abs(p["length_m"] - sum(c["length_m"] for c in parts)) < 1e-6 and p["diameter_m"] > 0 and bool(p["name"]) or p
    sizes = {k: estimate(api, **{**BODY, "mesh": k}) for k in M.PRESETS}
    port["ok"]["body"] = all(abs(sizes[k]["cells"] / x - 1) < 0.05 and sizes[k]["time"]["iterations"] > 0 for k, x in M.PRESETS.items())
    res["estimate_presets"] = port["ok"]["port"] and port["ok"]["body"]
    e = estimate(api, **BODY)
    res["body_fins_left_out_said"] = any("fin" in x.lower() for x in e["body"]["left_out"]) and bool(p["left_out"])
    st, b = api.ask("/v1/cfd/estimate", {"adapter": CARD, "inputs": {"geometry_source": "design", "model": "laminar", "machs": [1.5]}})
    res["body_friction_refused"] = st == 400 and b["code"] == "BAD_INPUTS" and "without friction" in b["message"] or b
    wrong = {}
    for name, machs in (("range", [0.01, 1.5]), ("high", [1.5, 9]), ("none", []), ("many", [0.3 + 0.01 * k for k in range(60)])):
        st, b = api.ask("/v1/cfd/estimate", {"adapter": CARD, "inputs": {"geometry_source": "design", "machs": machs}})
        wrong[name] = st == 400 and b["code"] == "BAD_INPUTS" and str(b["field"]).startswith("machs") or b
    res["sweep_wrong_points_refused"] = all(v is True for v in wrong.values()) or wrong

    page, head, _ = run(api)
    r = page["results"]
    res["body_estimate_and_case"] = head["cells"] == e["cells"] and head["watch"] == "body" and head["machs"] == [1.5] and head["point"] == 0 and e["body"]["length_m"] == p["length_m"] and e["time_points"] == 1
    res["body_finish"] = page["status"] == "solved" and r["case"]["source"] == "design" and r["case"]["mach"] == 1.5 and "field" not in r and len(r["sweep"]) == 1 and any("Not in this flow" in w for w in page["warnings"])
    res["body_no_angle_said"] = e["body"]["alpha_deg"] == r["body"]["alpha_deg"] == 0.0 and "angle of attack" in next(s for s in api.get("/v1/aero/state")["sources"] if s["id"] == "cfd")["why"]["cna"]
    got = r["drag"]
    res["body_drag_by_part"] = {q["id"] for q in got["parts"] if not q["step"]} == {c["id"] for c in parts} and abs(sum(q["cd"] for q in got["parts"] if not q["step"]) - got["cd"]) < 1e-12
    _both(res, port["views"], _views(api, r, (0.3 * r["body"]["length_m"], 1.5 * r["body"]["diameter_m"])))
    calc = {k: v for k, v in port["ok"].items() if k in ("core", "head", "mdot")}
    calc.update(at=_calc(api, "at", r["case"]["mach"]), cd=_calc(api, "cd", r["body"]["cd"]))
    api.change("cfd", altitude_m=5000.0)
    r5 = run(api)[0]["results"]
    air = D.isa(5000.0)
    res["body_altitude"] = r5["body"]["altitude_m"] == 5000.0 and abs(r5["gas"]["p0_Pa"] / air.pressure_Pa - 1) < 1e-3 and "5000 m" in r5["gas"]["p0_from"] or [r5["gas"], air.pressure_Pa]
    api.change("cfd", **{**BODY, "machs": [1.0]})
    res["body_mach_near_one_said"] = any("0.95 and 1.05" in w for w in run(api)[0]["warnings"])
    out = solved(api, "cfd")
    res["cpu_body"] = out["status"] == "solved" and api.get("/v1/cfd/page")["results"]["solver"]["id"] == "numpy"

    good = settled_history()
    api.change("cfd", **{**BODY, **LONG, "machs": [2.0, 0.6, 1.2]})
    page, head, seen = run(api, stop_at=1, history=good)
    r = page["results"]
    res["sweep_stopped_keeps_points"] = [q["mach"] for q in r["sweep"]] == [0.6] and r["sweep"][0]["converged"] and any("stopped after 1 of 3" in w for w in page["warnings"]) or f"{[q['mach'] for q in r['sweep']]} {page['warnings']}"
    res["send_leaves_out_unsettled_points"] = refused(api, "/v1/cfd/send", {}, 409, "TOO_FEW_POINTS")
    page, head, seen = run(api, history=good)
    r = page["results"]
    res["sweep_points"] = seen == head["machs"] == [0.6, 1.2, 2.0] and len(r["histories"]) == 3
    calc["points"] = _calc(api, "points", 3)
    res["calc_steps"] = all(v is True for v in calc.values()) or calc
    f = Path(api.post("/v1/cfd/table", {})["path"]).read_text(encoding="utf-8-sig").splitlines()
    res["sweep_table"] = len(f) == 4 and all(abs(q["total"] - (q["build_up_total"] - q["build_up_body_pressure"] + q["cd"])) < 1e-9 for q in r["sweep"]) and [float(x.split(",")[0]) for x in f[1:]] == [0.6, 1.2, 2.0] or f
    whole = results(api, "cfd")["values"]
    res["sweep_one_field_kept"] = whole["case"]["mach"] == 2.0 and len(json.dumps(whole["field"])) < 1.5 * len(json.dumps(whole["field"]["data"] if isinstance(whole["field"], dict) and "data" in whole["field"] else whole["field"])) and "field" not in json.dumps(whole["sweep"])
    res["report_section"] = "Whole rocket" in (text := _section(api)) and "Not in this flow" in text and "Pressure at the head end" in res["_report_port"] and "One-dimensional" in res["_report_port"]
    with RunStore() as store:
        rows = store.list("cfd")
        kept = json.dumps(store.get(rows[0]["id"]) if rows else {}, default=str)
    res["history_without_field"] = bool(rows) and "float32, little endian" not in kept and "build_up_body_pressure" in kept
    _aerodynamics(api, res, r)


def _aerodynamics(api, res: dict, r: dict) -> None:
    st, b = api.ask("/v1/aero/source", {"cd": "cfd", "cna": "builtin"})
    res["aero_source_cfd_needs_table"] = st == 422 and b["code"] == "SOURCE_UNAVAILABLE" and "Flowfield Studio" in b["fix"] and next(s for s in api.get("/v1/aero/state")["sources"] if s["id"] == "cfd")["available"] is False or b
    solved(api, "aero")
    before_cna = results(api, "aero")["values"]
    got = api.post("/v1/cfd/send", {})
    page = api.get("/v1/cfd/page")["drag_table"]
    res["send_table"] = got["sent"]["machs"] == [0.6, 1.2, 2.0] and got["used_by_the_flight"] is False and page["sent"] is True and page["used"] is False or [got["sent"], page]
    api.post("/v1/aero/source", {"cd": "cfd", "cna": "builtin"})
    a = api.get("/v1/aero/state")
    res["aero_source_cfd"] = a["flight_source"] == {"cd": "cfd", "cna": "builtin"} and api.get("/v1/cfd/page")["drag_table"]["used"] is True
    st, b = api.ask("/v1/aero/source", {"cd": "cfd", "cna": "cfd"})
    solved(api, "aero")
    now = results(api, "aero")["values"]
    res["aero_normal_force_stays"] = st == 422 and now["cna"] == before_cna["cna"] and now["cp_x_m"] == before_cna["cp_x_m"] and "cna" not in now["flight_curves"]
    w = api.post("/v1/aero/sweep", {"variable": "mach", "start": 0.3, "stop": 2.4, "points": 22})
    o = next(x for x in w["overlays"] if x["id"] == "cfd")
    inside = [k for k, m in enumerate(w["values"] if "values" in w else np.linspace(0.3, 2.4, 22)) if 0.6 - 1e-9 <= m <= 2.0 + 1e-9]
    res["aero_overlay"] = all((o["cd"][k] is not None) == (k in inside) for k in range(22)) and abs(o["cd"][inside[0]] - r["sweep"][0]["total"]) < 1e-6 or o["cd"]
    f = flown(api)
    res["flight_uses_table"] = "flow field" in f["adapter"]["drag_source"] or f["adapter"]["drag_source"]
    design = json.loads(api.get("/v1/project/document")["text"])["modules"]["design"]["inputs"]
    longer = copy.deepcopy(design)
    next(c for c in longer["rocket"]["children"][0]["children"] if c["type"] == "nose_cone")["length_m"] *= 1.1
    api.put("design", longer)
    a = api.get("/v1/aero/state")["cfd"]
    solved(api, "aero")
    res["aero_table_of_another_shape_said"] = a["other_shape"] is True and any(x["code"] == "CFD_OTHER_SHAPE" for x in results(api, "aero")["values"]["warnings"]) or a
    api.put("design", design)
    api.post("/v1/project/undo", {})
    api.post("/v1/project/undo", {})
    was = api.get("/v1/aero/state")["flight_source"]["cd"]                          # the two changes of the rocket are undone: the choice and the table are left
    api.post("/v1/project/undo", {})
    api.post("/v1/project/undo", {})
    a = api.get("/v1/aero/state")
    res["undo_send"] = was == "cfd" and a["cfd"] is None and a["flight_source"]["cd"] == "builtin" or f"{was} {a['flight_source']} {bool(a['cfd'])}"


def _nozzle_and_older(api, res: dict) -> None:
    from rocketstudio.help import search
    t28.new_nozzle(api)
    solved(api, "nozzle")
    d = api.post("/v1/cfd/create")["inputs"]
    api.put("cfd", {**d, **TINY})
    page = run(api)[0]
    r = page["results"]
    new = {"instant", "t_burn_s", "gap_m", "machs"}
    res["nozzle_case_as_before"] = not new & set(d) and page["status"] == "solved" and r["case"]["source"] == "nozzle" and r["exit"]["thrust_N"] > 0 and page["drag_table"] is None and not {"port", "body", "sweep"} & set(r)
    path = ROOT / "tools" / "t29" / "t28_flow.rocketstudio"
    api.post("/v1/project/open", {"path": str(path), "discard": True})
    page = api.get("/v1/cfd/page")
    x = page["results"]["mesh"]["exit_x_m"]
    q, s = api.post("/v1/cfd/probe", {"x_m": 0.5 * x, "r_m": 0.0}), api.post("/v1/cfd/streamlines", {"count": 6})["lines"]
    again = json.loads(api.get("/v1/project/document")["text"])
    was = json.loads(path.read_text(encoding="utf-8"))
    res["t28_project_opens"] = page["status"] == "solved" and page["inputs"]["geometry_source"] == "nozzle" and q["values"]["mach"] > 1 and len(s) == 6 and again["modules"] == was["modules"] and again["results"] == was["results"]
    found = {w: json.dumps(search.find(w, None, None, 12)) for w in ("port flow", "drag table", "Mach sweep")}
    res["search_finds"] = '"Port flow"' in found["port flow"] and '"Drag table"' in found["drag table"] and '"flowfield"' in found["Mach sweep"] or found


def p_api() -> dict:
    res: dict = {}
    with app() as api:
        _empty_project(api, res)
        port = _port(api, res)
        _other_motors(api, res)
        _body(api, res, port)
        _nozzle_and_older(api, res)
    res.pop("_report_port", None)
    return res


# ----------------------------------------------------------------------------- golden cases, old projects

def p_golden() -> dict:
    import verify_T29 as V
    from rocketstudio.core import golden
    rep = golden.run(golden.CASES_DIR, golden.GOLDEN_DIR, only=list(V.GOLDEN_CASES), seed_missing=False)
    rows = []
    for c in rep["cases"]:
        ref, gold = c.get("reference") or {}, c.get("golden") or {}
        rows.append({"id": c.get("id") or c.get("case"), "status": "pass" if ref.get("status") == gold.get("status") == "pass" else "fail", "summary": f"{ref.get('summary')}; golden values: {gold.get('status')}"})
    return {"cases": rows}


def p_unchanged() -> dict:
    """verify_T29 Z1 against tools/t29/before.json. Another system rounds the last bits of a sine its own way: there the old commit is solved again, where it is at hand."""
    doc = json.loads(before.FILE.read_text(encoding="utf-8"))
    old = doc if doc.get("system") == before.system() else before.of_commit(doc["commit"])
    now, rows = before.hashes(), []
    for name, kinds in old["cases"].items():
        rows += [{"case": name, "what": k, "before": h, "now": (now.get(name) or {}).get(k)} for k, h in kinds.items()]
    return {"before_commit": doc["commit"], "system": before.system(), "rows": rows}


# ----------------------------------------------------------------------------- for the page run

def finished_projects() -> dict[str, str]:
    """{port, body}: the KNSB example with a finished flow in its motor's port, and with a finished sweep round its outside, worked out on this machine's adapter."""
    out = {}
    with app() as api:
        for name, inputs in (("port", {**PORT, "mesh": "draft", "max_iterations": 60000}), ("body", {**BODY, "mesh": "draft", "max_iterations": 60000, "machs": [0.6, 1.2, 1.5, 2.0]})):
            open_example(api, KNSB, ("solid", "design"))
            api.post("/v1/cfd/create")
            api.change("cfd", **inputs)
            st, head, _ = api.case()
            if st != 200:
                raise RuntimeError(head)
            for k in range(len(head.get("machs") or [0])):
                (h, U), = flows.gpu([(api.side.cfd_state["cases"][head["id"]]["case"], {"cap": inputs["max_iterations"], "orders": 4.0})])
                done = {"U": U, "history": [[r[0], r[1], r[2], r[3], r[4], r[5], r[7]] for r in h["history"]]}
                if k + 1 < len(head.get("machs") or [0]):
                    next_point(api, head, done)
            st, page = api.finish(head, done["U"], done["history"], adapter=h["adapter"], seconds=h["seconds"], ms_per_iteration=h["ms_per_iteration"], bytes=h["bytes"])
            if st != 200 or not all(q["converged"] for q in page["results"].get("sweep") or [page["results"]["convergence"]]):
                raise RuntimeError(f"{name}: {st} {json.dumps(page)[:400]}")
            print(f"{name}: {page['results']['convergence']['words']}, {page['results']['convergence']['iterations']} iterations")
            path = api.folder / f"{name}.rocketstudio"
            api.post("/v1/project/save", {"path": str(path)})
            out[name] = path.read_text(encoding="utf-8")
    return out


PARTS = [("meshes", p_meshes), ("drag_table", p_drag_table), ("api", p_api), ("golden", p_golden), ("unchanged", p_unchanged)]


if __name__ == "__main__":
    for name in sys.argv[1:] or [n for n, _ in PARTS]:
        print(name, json.dumps(dict(PARTS)[name](), indent=1, default=str))
