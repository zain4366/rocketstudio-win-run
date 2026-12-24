"""T13 fixtures (our own rockets, never an OpenRocket example file; verify_T12 X1 / PLAN 4.1):

  big_rocket.json   a two-stage rocket of >= 200 components (verify_T13 P1: 2-D view fps; L1: live numbers on a
                    large tree): body tubes full of centering rings, bulkheads, masses, couplers, lugs and rail
                    buttons, four fin sets, recovery
Built with rocketstudio.design.edit commands (the page's own edits), so it is a design the Designer can make.

Usage:  python tools/t13/make_fixtures.py        (writes tools/t13/big_rocket.json)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "engine"))

from rocketstudio.design import edit, model  # noqa: E402

TARGET = 200


def big_rocket() -> dict:
    d = edit.starter("empty")
    d["rocket"]["name"] = "T13 big test rocket (rocketstudio, not an example file)"
    booster = edit.apply(d, {"op": "add", "type": "stage", "fields": {"name": "Booster"}})
    d = booster[0]
    st = [c["id"] for c in d["rocket"]["children"]]

    def add(t, parent, **f):
        nonlocal d
        d, info = edit.apply(d, {"op": "add", "type": t, "parent": parent, "fields": f})
        return info["id"]

    add("nose_cone", st[0], aft_radius_m=0.049, length_m=0.45, shape="ogive")
    tubes = []
    for k in range(3):
        tubes.append(add("body_tube", st[0], outer_radius_m=0.049, length_m=0.6, thickness_m=0.0015, name=f"Sustainer tube {k + 1}"))
    add("transition", st[1], fore_radius_m=0.049, aft_radius_m=0.049, length_m=0.05, name="Interstage")
    for k in range(3):
        tubes.append(add("body_tube", st[1], outer_radius_m=0.049, length_m=0.6, thickness_m=0.0015, name=f"Booster tube {k + 1}"))
    for i, t in enumerate(tubes):
        mm = add("inner_tube", t, outer_radius_m=0.0195, length_m=0.3, position={"method": "bottom", "offset": 0.0},
                 motor_mount=dict(model.MOTOR_MOUNT), name=f"Mount {i + 1}") if i in (2, 5) else None
        for j in range(8):
            add("centering_ring", t, position={"method": "top", "offset": 0.02 + j * 0.07}, name=f"Ring {i + 1}.{j + 1}")
        for j in range(4):
            add("bulkhead", t, position={"method": "top", "offset": 0.05 + j * 0.15}, name=f"Bulkhead {i + 1}.{j + 1}")
        for j in range(9):
            add("mass_component", t, mass_kg=0.02, packed_length_m=0.03, packed_radius_m=0.02,
                position={"method": "top", "offset": 0.04 + j * 0.06}, name=f"Ballast {i + 1}.{j + 1}")
        for j in range(3):
            add("tube_coupler", t, length_m=0.08, position={"method": "top", "offset": 0.1 + j * 0.18}, name=f"Coupler {i + 1}.{j + 1}")
        for j in range(5):
            add("rail_button", t, position={"method": "top", "offset": 0.05 + j * 0.11}, name=f"Button {i + 1}.{j + 1}")
        add("launch_lug", t, position={"method": "middle", "offset": 0.0}, name=f"Lug {i + 1}")
        if mm is not None:
            for j in range(3):
                add("centering_ring", mm, position={"method": "top", "offset": 0.01 + j * 0.13}, name=f"Mount ring {i + 1}.{j + 1}")
        if i in (2, 5):
            add("trapezoid_fins", t, root_chord_m=0.2, tip_chord_m=0.08, sweep_m=0.12, span_m=0.11, fin_count=4, name=f"Fins {i + 1}")
            add("elliptical_fins", t, root_chord_m=0.12, span_m=0.05, fin_count=3, position={"method": "top", "offset": 0.05},
                name=f"Canards {i + 1}")
        if i == 1:
            add("parachute", t, position={"method": "top", "offset": 0.05}, name="Main")
            add("shock_cord", t, position={"method": "top", "offset": 0.2}, name="Shock cord")
            add("streamer", t, position={"method": "top", "offset": 0.3}, name="Drogue streamer")
    n = sum(1 for c, _ in model.walk(d["rocket"]) if c["type"] not in ("rocket", "stage"))
    assert n >= TARGET, n
    return d


def main() -> int:
    d = big_rocket()
    n = sum(1 for c, _ in model.walk(d["rocket"]) if c["type"] not in ("rocket", "stage"))
    out = HERE / "big_rocket.json"
    out.write_text(json.dumps({"note": "T13 fixture: our own rocket (tools/t13/make_fixtures.py), never an example file",
                               "components": n, "design": d}, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {out.name}: {n} components")
    return 0


if __name__ == "__main__":
    sys.exit(main())
