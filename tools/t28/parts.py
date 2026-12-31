"""The measurements of T28 that need no graphics card (tools/run_T28.py engine; verify_T28 reads what they return from results/T28/engine.json).

Every part drives the code the app runs: rocketstudio.cfd_host, the page's own monitor in Node, and the sidecar over HTTP. What the numbers should be is worked out in verify_T28 itself."""

from __future__ import annotations

import http.client
import json
import math
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "engine" / "tests" / "unit", ROOT / "tools", ROOT / "tools" / "t28"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import before_t28 as before  # noqa: E402
import histories  # noqa: E402

FILES = ROOT / "results" / "T28" / "logs" / "files"
CARD = {"name": "A graphics card", "max_buffer_bytes": 1 << 30}


# ----------------------------------------------------------------------------- the monitor (C1)

NODE = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const { Monitor } = await import(pathToFileURL(process.argv[2]));
const out = [];
for (const h of JSON.parse(readFileSync(process.argv[3], "utf8"))) {
  const m = new Monitor(h.options);
  for (const [iteration, residual, thrust, mach, mass_in, mass_out] of h.samples) if (m.add({ iteration, residual, thrust, mach, mass_in, mass_out })) break;
  out.push([m.verdict ?? "not_converged", m.at ?? h.samples.at(-1)[0]]);
}
console.log(JSON.stringify(out));
"""


def p_monitor() -> dict:
    from rocketstudio.cfd_host import monitor as mon
    cases, rows = histories.cases(), []
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "run.mjs").write_text(NODE, encoding="utf-8")
        (Path(tmp) / "histories.json").write_text(json.dumps(cases), encoding="utf-8")
        p = subprocess.run(["node", str(Path(tmp) / "run.mjs"), str(ROOT / "app/ui/shell/js/cfd/monitor.js"), str(Path(tmp) / "histories.json")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    if p.returncode:
        raise RuntimeError(p.stderr[-600:])
    for h, (verdict, at) in zip(cases, json.loads(p.stdout)):
        m = mon.judge([[math.nan if x is None else x for x in r] for r in h["samples"]], **h["options"])
        rows.append({"case": h["case"], "want": h["want"], "page": verdict, "page_at": at, "engine": m.verdict or "not_converged", "engine_at": m.at if m.at is not None else h["samples"][-1][0]})
    return {"rows": rows}


# ----------------------------------------------------------------------------- a sidecar

@contextmanager
def sidecar(folder: Path):
    """get, post and run against a sidecar of its own, and the blocks of bytes of a flow field."""
    from t6_helpers import TOKEN, req, start, stop
    from t7_helpers import DownEngines, wait_job
    old = {k: os.environ.get(k) for k in ("ROCKETSTUDIO_EXPORT_DIR", "ROCKETSTUDIO_USER_DATA")}
    os.environ.update(ROCKETSTUDIO_EXPORT_DIR=str(folder / "saved"), ROCKETSTUDIO_USER_DATA=str(folder / "user"))
    httpd, sc, _ = start(folder, engines=DownEngines())
    port = httpd.server_port

    class Api:
        side = sc

        @staticmethod
        def get(path):
            st, b = req(port, "GET", path)
            if st != 200:
                raise RuntimeError(f"{path}: {st} {json.dumps(b)[:300]}")
            return b

        @staticmethod
        def ask(path, body=None):
            return req(port, "POST", path, body or {})

        @classmethod
        def post(cls, path, body=None):
            st, b = cls.ask(path, body)
            if st not in (200, 202):
                raise RuntimeError(f"{path}: {st} {json.dumps(b)[:300]}")
            return b

        @staticmethod
        def raw(method, path, data=None, kind="application/octet-stream"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
            c.request(method, path, data, {"X-RS-Token": TOKEN, **({"Content-Type": kind} if data is not None else {})})
            r = c.getresponse()
            return r.status, r.read()

        @classmethod
        def solve(cls, module):
            return wait_job(port, cls.post("/v1/project/solve", {"module": module})["job_id"], timeout=300.0)

        @classmethod
        def run(cls, module):
            return cls.solve(module)["result"]["outcomes"]

        @classmethod
        def put(cls, module, inputs):
            return cls.post("/v1/project/inputs", {"module": module, "inputs": inputs})

        @classmethod
        def change(cls, module, **changes):
            return cls.post("/v1/project/inputs", {"module": module, "set": changes})

        @classmethod
        def case(cls, adapter=None):
            """(status, head, arrays) of the case the page would run."""
            from rocketstudio.cfd_host import case as C
            st, b = cls.raw("POST", "/v1/cfd/case", json.dumps({"adapter": adapter or CARD}).encode(), "application/json")
            return (st, *C.unpack(b)) if st == 200 else (st, json.loads(b), {})

        @classmethod
        def finish(cls, head, U, history, **more):
            from rocketstudio.cfd_host import case as C
            st, b = cls.raw("POST", "/v1/cfd/finish", C.pack({"id": head.get("id"), "adapter": CARD["name"], "seconds": 1.0, "ms_per_iteration": 2.0, "bytes": 1_000_000, "stopped": False, **more}, {"U": np.asarray(U), "history": np.asarray(history)}))
            return st, json.loads(b)
    try:
        yield Api
    finally:
        stop(httpd)
        for k, v in old.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def by_hand(api, head: dict, iterations: int) -> dict:
    """What a graphics card would do with the case handed out: the engine's own solver works it out."""
    from rocketstudio.cfd_host import module as cm
    return cm.march(api.side.cfd_state["cases"][head["id"]]["case"], iterations, 4.0)


def new_nozzle(api, name: str = "flow") -> None:
    api.post("/v1/project/new", {"name": name, "discard": True})
    api.put("nozzle", api.get("/v1/nozzle/defaults")["standalone"])


# ----------------------------------------------------------------------------- meshes and the memory limit (R1)

def p_meshes() -> dict:
    from rocketstudio.core import gpus
    from rocketstudio.core import settings_file as S
    rows = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sidecar(Path(tmp)) as api:
        new_nozzle(api)
        assert api.run("nozzle")[-1]["status"] == "solved"
        api.post("/v1/cfd/create")
        for domain in ("nozzle", "nozzle_plume"):
            for preset in ("draft", "coarse", "medium", "fine"):
                api.change("cfd", domain=domain, mesh=preset)
                e = api.post("/v1/cfd/estimate", {"adapter": CARD})
                rows.append({"domain": domain, "preset": preset, "cells": e["cells"], "bytes": e["memory"]["bytes"]})
        size, whole = rows[-1]["bytes"], gpus.listing
        got = {}
        try:
            for name, total in (("too_small", size / 0.70 * 0.99), ("large_enough", size / 0.70 * 1.01)):
                gpus.listing = lambda total=total: [{"name": CARD["name"], "vendor": "", "driver": "", "memory_bytes": int(total)}]
                got[name] = (api.post("/v1/cfd/estimate", {"adapter": CARD})["memory"], *api.case()[:2])
        finally:
            gpus.listing = whole
    m, st, err = got["too_small"]
    refused = m["fits"] is False and st == 409 and err.get("code") == "NO_MEMORY" and bool(err.get("fix")) and 2000 <= m["largest_cells"] < rows[-1]["cells"]
    m, st, head = got["large_enough"]
    return {"rows": rows, "limit_refused": refused, "below_limit_allowed": m["fits"] is True and st == 200 and head.get("cells") == rows[-1]["cells"], "limit_default": S.get({}, "gpu.memory_percent") / 100}


# ----------------------------------------------------------------------------- the file for ParaView (X1)

def p_vtk() -> dict:
    """The draft mesh with its plume after 300 iterations: a real field with a jump at the jet's edge. The file waits for tools/t28/vtk_read.py."""
    import flows
    from rocketstudio.cfd_host import module as cm
    from rocketstudio.cfd_host import post, vtk
    i = cm.CfdInputs.model_validate({**cm.default_inputs(), "mesh": "draft", "max_iterations": 300, "molar_mass_kg_mol": 0.024})
    v = cm.solve(i, {"nozzle": flows.own_nozzle(exit_=0.04)}, {}, None).values
    f = post.Flow.of(v)
    FILES.mkdir(parents=True, exist_ok=True)
    (FILES / "flow_field.vtk").write_bytes(vtk.dumps(f, vtk.title(v, "test")))
    return {"file": "logs/files/flow_field.vtk", "bytes": (FILES / "flow_field.vtk").stat().st_size, **vtk.expected(f)}


# ----------------------------------------------------------------------------- every route (A1)

def p_api() -> dict:
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import mesh as M
    from rocketstudio.cfd_host import module as cm
    from rocketstudio.cfd_host import post
    from rocketstudio.core.store import RunStore
    from rocketstudio.help import search
    res: dict = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sidecar(Path(tmp)) as api:
        api.post("/v1/project/new", {"name": "flow"})
        p = api.get("/v1/cfd/page")
        res["page_absent"] = p["status"] == "absent" and p["results"] is None and p["inputs"] is None and p["defaults"]["mesh"] == "medium" and p["nozzle"]["status"] == "absent" and p["nozzle"]["contour"] is None
        api.post("/v1/settings/set", {"values": {"solver_defaults.cfd_mesh": "coarse", "solver_defaults.cfd_iterations": 1234}})
        a = api.post("/v1/cfd/create")["inputs"]
        res["defaults_from_settings"] = a["mesh"] == "coarse" and a["max_iterations"] == 1234 and a["model"] == "euler"
        api.post("/v1/settings/set", {"values": {"solver_defaults.cfd_mesh": None, "solver_defaults.cfd_iterations": None}})
        st, b = api.ask("/v1/cfd/estimate", {})
        st2, b2, _ = api.case()
        res["no_nozzle_said"] = st == 409 and b["code"] == "NO_NOZZLE" and bool(b["fix"]) and st2 == 409 and b2["code"] == "NOZZLE_NOT_SOLVED" and bool(b2["fix"])

        new_nozzle(api)
        api.run("nozzle")
        d = api.post("/v1/cfd/create")["inputs"]
        n, op = api.get("/v1/cfd/page")["nozzle"], api.get("/v1/nozzle/view")["operating"]
        res["inputs_from_nozzle"] = n["status"] == "solved" and all(n[k] == op[k] for k in ("pc_Pa", "gamma", "cstar_m_s", "ambient_p_Pa", "exit_mach")) and bool(n["contour"])
        sizes = {}
        for k in M.PRESETS:
            api.change("cfd", mesh=k)
            sizes[k] = api.post("/v1/cfd/estimate", {"adapter": CARD})
        res["estimate_presets"] = d["mesh"] == "medium" and all(abs(sizes[k]["cells"] / x - 1) < 0.05 and sizes[k]["memory"]["bytes"] > 0 and sizes[k]["time"]["iterations"] > 0 for k, x in M.PRESETS.items())
        api.post("/v1/settings/set", {"values": {"gpu.memory_percent": 10}})
        small = {"name": "A small card", "max_buffer_bytes": int(sizes["fine"]["memory"]["bytes"] * 5)}
        m = api.post("/v1/cfd/estimate", {"adapter": small})["memory"]
        st, b, _ = api.case(small)
        res["estimate_memory_limit"] = m["percent"] == 10 and m["fits"] is False and st == 409 and b["code"] == "NO_MEMORY" and f"{m['largest_cells']:,}" in b["fix"] or f"{st} {json.dumps(b)[:200]} {m}"
        api.post("/v1/settings/set", {"values": {"gpu.memory_percent": None}})

        # a small case, worked out here in the place of a card
        api.put("cfd", {**d, "mesh": "custom", "cells": 2000, "domain": "nozzle_plume", "max_iterations": 1000})
        st, head, arrays = api.case()
        cells = head["ni"] * head["nj"]
        res["case_and_arrays"] = st == 200 and head["cells"] == int(arrays["there"].sum()) and arrays["U"].size == 4 * cells and arrays["nodes"].size == 2 * (head["ni"] + 1) * (head["nj"] + 1) and head["rules"]["cap"] == 1000 and head["rules"]["orders"] == 4.0 and head["model"] == "euler" and bool(head["id"])
        done = by_hand(api, head, 1000)
        st, b = api.finish(head, done["U"].ravel()[:-4], done["history"])
        res["finish_wrong_size_refused"] = st == 400 and b["code"] == "BAD_FIELD" and bool(b["fix"])
        st, b = api.finish({"id": "case-77"}, done["U"], done["history"])
        res["finish_unknown_case_refused"] = st == 409 and b["code"] == "UNKNOWN_CASE" and bool(b["fix"])
        st, page = api.finish(head, done["U"], done["history"], verdict="converged", converged=True)
        r = page.get("results") or {}
        res["finish_stores_result"] = st == 200 and page["status"] == "solved" and r["mesh"]["cells"] == head["cells"] and r["solver"]["adapter"] == CARD["name"] and r["solver"]["id"] == "webgpu" and "field" not in r and abs(r["exit"]["mach"] / n["exit_mach"] - 1) < 0.1 and api.get("/v1/cfd/page")["results"]["exit"] == r["exit"]
        res["finish_judges_itself"] = r["convergence"]["verdict"] == "not_converged" and r["convergence"]["converged"] is False and r["convergence"]["iterations"] == 1000 and any("not converged" in w for w in page["warnings"])

        flow = post.Flow.of(json.loads(api.get("/v1/project/document")["text"])["results"]["cfd"]["values"])
        there, bad = ~flow.case.mesh.blank, []
        for f in post.FIELDS:
            st, b = api.raw("GET", f"/v1/cfd/field?name={f}")
            h, arr = C.unpack(b)
            want = flow.field(f)
            if st != 200 or h["label"] != post.FIELDS[f][0] or not np.array_equal(arr["q"].reshape(want.shape)[there], want[there].astype("f4")) or not h["range"]["min"] <= h["range"]["low"] < h["range"]["high"] <= h["range"]["max"]:
                bad.append(f)
        st, b = api.raw("GET", "/v1/cfd/field?name=vorticity")
        res["field_every_name"] = not bad and st == 400 and json.loads(b)["code"] == "UNKNOWN_FIELD" or bad
        x = r["mesh"]["exit_x_m"]
        q = api.post("/v1/cfd/probe", {"x_m": 0.5 * x, "r_m": 0.0})
        res["probe"] = q["inside"] is True and set(q["values"]) == set(post.FIELDS) and q["values"]["mach"] == flow.probe(0.5 * x, 0.0)["values"]["mach"] > 1 and api.post("/v1/cfd/probe", {"x_m": 0.5 * x, "r_m": -1e-5})["inside"] is True
        st, b = api.ask("/v1/cfd/probe", {"x_m": "a"})
        res["probe_outside"] = api.post("/v1/cfd/probe", {"x_m": 0.0, "r_m": 1.5 * r["mesh"]["throat_radius_m"]})["inside"] is False and st == 400
        ln = api.post("/v1/cfd/line", {"from": [0.5 * x, 0.0], "to": [0.5 * x, 3 * r["mesh"]["exit_radius_m"]], "points": 40})
        st, b = api.ask("/v1/cfd/line", {"from": [0, 0], "to": [0, 0]})
        res["line"] = len(ln["distance_m"]) == 40 and set(ln["fields"]) == set(post.FIELDS) and ln["fields"]["mach"][0] > 1 and ln["fields"]["mach"][-1] is None and st == 400
        f = Path(api.post("/v1/cfd/line", {"from": [0, 0], "to": [x, 0], "points": 25, "save": True})["path"])
        rows = f.read_text(encoding="ascii").splitlines()
        res["line_csv"] = f.suffix == ".csv" and len(rows) == 26 and rows[0].split(",") == ["distance_m", "x_m", "r_m", *post.FIELDS] and abs(float(rows[-1].split(",")[1]) - x) < 1e-7
        s = api.post("/v1/cfd/streamlines", {"count": 8})["lines"]
        res["streamlines"] = len(s) == 8 and all(ln[0][0] < 0 < ln[-1][0] for ln in s) and all(a[0][1] < b[0][1] for a, b in zip(s, s[1:]))
        v = api.post("/v1/cfd/vtk")
        raw = Path(v["path"]).read_bytes()
        res["vtk"] = v["path"].endswith(".vtk") and raw.startswith(b"# vtk DataFile") and f"CELLS {r['mesh']['cells']} ".encode() in raw and raw.count(b"SCALARS") + raw.count(b"VECTORS") == v["fields"]
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
        st, b = api.raw("POST", "/v1/cfd/picture?name=mach", png)
        saved = Path(json.loads(b)["path"])
        st2, b2 = api.raw("POST", "/v1/cfd/picture?name=mach", b"GIF89a")
        res["picture_saved"] = st == 200 and saved.read_bytes() == png and "mach" in saved.name and st2 == 400 and json.loads(b2)["code"] == "NOT_A_PNG"
        e = api.post("/v1/cfd/estimate", {"adapter": CARD})["time"]
        st, b = api.ask("/v1/cfd/rate", {"adapter": CARD, "cells": 2000, "model": "euler", "plume": True, "ms_per_iteration": -1})
        kept = api.post("/v1/cfd/rate", {"adapter": CARD, "cells": 100000, "model": "euler", "plume": True, "ms_per_iteration": 7.5})
        api.change("cfd", mesh="medium")
        e2 = api.post("/v1/cfd/estimate", {"adapter": CARD})["time"]
        res["rate_kept"] = e["ms_per_iteration"] == 2.0 and e["measured_near"] is True and e["low_s"] < e["seconds"] < e["high_s"] and st == 400 and kept["rows"] == 2 and abs(e2["ms_per_iteration"] / 7.5 - 1) < 0.05 and any((Path(tmp) / "user").rglob("cfd_rates.json"))
        api.change("cfd", mesh="custom")

        # what is said and kept
        steps = {}
        for k, want in (("cells", r["mesh"]["cells"]), ("orders", r["convergence"]["orders"]), ("mach", r["exit"]["mach"]), ("thrust", r["exit"]["thrust_N"]), ("isp", r["exit"]["isp_s"])):
            st, b = api.ask("/v1/help/calc", {"id": f"cfd-kpi-{k}"})
            steps[k] = st == 200 and bool(b["formula"]) and len(b["inputs"]) >= 2 and all(x.get("value") is not None for x in b["inputs"]) and abs(b["result"]["value"] - want) <= 1e-9 * abs(want) and bool(b["references"]) or f"{st} {json.dumps(b)[:200]}"
        res["calc_steps"] = all(x is True for x in steps.values()) or steps
        found = {q: json.dumps(search.find(q, None, None, 12)) for q in ("CFD", "Mach disk", "paraview", "schlieren", "residual")}
        res["search_finds"] = all('"flowfield"' in found[q] for q in ("CFD", "Mach disk", "paraview", "residual")) and "Schlieren" in found["schlieren"] and "Mach disk" in found["Mach disk"] or found
        listed = json.dumps(api.get("/v1/settings"))
        res["settings_texts"] = all(k in listed for k in ("Flow field mesh", "Flow field model", "Flow field iterations", "Flow field residual, orders of ten", "Flow field memory limit", "solver_defaults.cfd_mesh")) and "gpu.preference" in listed
        res["unavailable_cases_say_why"] = [x["id"] for x in page["choices"]["sources"]] == ["nozzle", "solid", "design"] and all(x["available"] or len(x["why"]) > 10 for x in page["choices"]["sources"]) and sum(x["available"] for x in page["choices"]["sources"]) == 1
        doc = json.loads(api.side.session.document(photos=False))["results"]["cfd"]["values"]
        res["document_without_field"] = "field" not in doc and doc["exit"] == r["exit"] and "field" in json.loads(api.get("/v1/project/document")["text"])["results"]["cfd"]["values"]
        with RunStore() as store:
            runs = store.list("cfd")
            kept = store.get(runs[0]["id"]) if runs else {}
        text = json.dumps(kept, default=str)
        res["history_without_field"] = bool(runs) and "float32, little endian" not in text and "thrust_vac_N" in text or text[:300]

        # a change while the card works, then runs without a card
        st, head, _ = api.case()
        done = by_hand(api, head, 100)
        api.change("cfd", ambient="own", ambient_p_Pa=90000.0)
        st, page = api.finish(head, done["U"], done["history"], stopped=True)
        res["finish_after_change_is_outdated"] = st == 200 and page["status"] == "stale" and page["results"]["case"]["ambient_p_Pa"] == op["ambient_p_Pa"] and bool(page["why"]) and page["results"]["convergence"]["stopped"] is True
        api.change("cfd", ambient_p_Pa=1.0)
        st, b = api.ask("/v1/cfd/estimate", {"adapter": CARD})
        res["ambient_too_low_refused"] = st == 409 and b["code"] == "AMBIENT_TOO_LOW" and b["field"] == "domain" and bool(b["fix"])
        api.change("cfd", ambient="engine", max_iterations=200, domain="nozzle")
        out = api.run("cfd")[-1]
        page = api.get("/v1/cfd/page")
        res["cpu_solve"] = out["status"] == "solved" and page["status"] == "solved" and page["results"]["solver"]["id"] == "numpy" and page["results"]["solver"]["adapter"] is None and page["results"]["convergence"]["iterations"] == 200
        api.change("cfd", mesh="medium")
        out = api.solve("cfd")
        err = ((out.get("result") or {}).get("outcomes") or [{}])[-1].get("error") or {}
        res["cpu_too_large_refused"] = err.get("code") == "TOO_LARGE_FOR_CPU" and f"{cm.CPU_CELLS_MAX:,}" in err["message"] and bool(err["fix"]) or json.dumps(out)[:300]
        n = api.get("/v1/nozzle/defaults")["standalone"]
        api.put("nozzle", {**n, "contour": {**n["contour"], "type": "conical" if n["contour"]["type"] != "conical" else "bell"}})
        out = api.solve("all")["result"]["outcomes"]
        res["solve_all_leaves_it"] = "cfd" not in [x["module"] for x in out if x["status"] == "solved"] and "nozzle" in [x["module"] for x in out] or json.dumps(out)[:300]
    return res


# ----------------------------------------------------------------------------- golden cases, old projects

def p_golden() -> dict:
    import verify_T28 as V
    from rocketstudio.core import golden
    rep = golden.run(golden.CASES_DIR, golden.GOLDEN_DIR, only=list(V.GOLDEN_CASES), seed_missing=False)
    rows = []
    for c in rep["cases"]:
        ref, gold = c.get("reference") or {}, c.get("golden") or {}
        ok = ref.get("status") == "pass" and gold.get("status") == "pass"
        rows.append({"id": c.get("id") or c.get("case"), "status": "pass" if ok else "fail", "summary": f"{ref.get('summary')}; golden values: {gold.get('status')}"})
    return {"cases": rows}


def p_unchanged() -> dict:
    """verify_T28 Z1 against tools/t28/before.json. Another system rounds the last bits of a sine its own way: there the old commit is solved again, where it is at hand."""
    doc = json.loads(before.FILE.read_text(encoding="utf-8"))
    old = doc if doc.get("system") == before.system() else before.of_commit(doc["commit"])
    now, rows = before.hashes(), []
    for name, kinds in old["cases"].items():
        rows += [{"case": name, "what": k, "before": h, "now": (now.get(name) or {}).get(k)} for k, h in kinds.items()]
    return {"before_commit": doc["commit"], "system": before.system(), "rows": rows}


PARTS = [("monitor", p_monitor), ("meshes", p_meshes), ("vtk", p_vtk), ("api", p_api), ("golden", p_golden), ("unchanged", p_unchanged)]


if __name__ == "__main__":
    for name in sys.argv[1:] or [n for n, _ in PARTS]:
        print(name, json.dumps(dict(PARTS)[name](), indent=1, default=str))
