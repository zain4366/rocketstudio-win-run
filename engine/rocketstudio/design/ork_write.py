"""DES-13 (T32a): an OpenRocket design file (.ork) written by our own code.

The format is the one `ork.py` reads: a zip archive with rocket.ork, XML, format 1.10 (OpenRocket 24.12). Its tags, their order and their values were taken from the example files that OpenRocket
publishes (read as data, PLAN 4.1); nothing of OpenRocket's code is used. Our rocket model keeps the same parts in the same way, so nearly everything has its own place in the file.

What has none is written as the nearest thing and named in the fidelity report (interchange.fidelity: the file is read back with our own reader and every field that differs gets a line):
  a bevelled fin section or an imported airfoil   airfoil section, with the mass and CG of our fins as known values
  a cluster pattern of the user's own             single tubes at the same places, each with what is in it
  an add-on standing on the body                  a mass at its place; its drag is not in the file
  a parachute released by an accelerometer        released at apogee
Ids: OpenRocket wants UUIDs. An id that is none becomes one that is always the same for it, so motors and deployments stay tied to their parts."""

from __future__ import annotations

import copy
import io
import math
import uuid
import zipfile
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from . import interchange as X
from . import massprops as mp
from . import model, ork
from .interchange import ExchangeError

FMT = "OpenRocket"
FORMAT_VERSION = "1.10"
TAGS = {v: k for k, v in ork.ORK_TYPES.items()}
NAMESPACE = uuid.UUID("7d8f2b54-5d0e-4a37-9f0c-3b1f5f0a9c11")            # for ids that are no UUID
NEAREST_SECTION = {"bevelled": "airfoil"}
AUTO_NUMBER = ("aft_radius_m", "fore_radius_m", "packed_radius_m")                      # OpenRocket reads "auto 0.012" for these (and a body tube's radius), the word alone for the others
ONE_BY_ONE = ("inner_tube", "tube_coupler", "engine_block")                               # the format repeats rings, bulkheads, lugs and buttons, not these
RULES = {"hidden": "What is hidden or locked in the views is not in the file", "locked": "What is hidden or locked in the views is not in the file",
         "appearance": "Patterns, decals, a second colour and the colours of single fin sides stay behind; a part's own colour is written"}


def uid(s: str) -> str:
    """The id as OpenRocket takes it."""
    try:
        return str(uuid.UUID(s))
    except (ValueError, AttributeError, TypeError):
        return str(uuid.uuid5(NAMESPACE, str(s)))


def _num(v: float) -> str:
    return repr(float(v)) if v else "0.0"


def _deg(v: float) -> str:
    return _num(math.degrees(v))


def _bool(v: Any) -> str:
    return "true" if v else "false"


def _clean(s: Any) -> str:
    """Text that XML 1.0 can hold."""
    return "".join(ch for ch in str(s) if ch in "\t\n" or 0x20 <= ord(ch) <= 0xD7FF or 0xE000 <= ord(ch) <= 0xFFFD or ord(ch) >= 0x10000)


class _Writer:
    def __init__(self, rocket: dict, places: dict, masses: dict[str, X.PartMass], configs: list[dict]):
        self.rocket, self.places, self.masses, self.configs = rocket, places, masses, configs
        self.out: list[str] = []
        self.depth = 0
        self.origin: list[str | None] = []
        self.report = X.Report()

    # ---- lines
    def el(self, tag: str, value: Any = None, **attr: Any) -> None:
        a = "".join(f" {k}={quoteattr(_clean(v))}" for k, v in attr.items())
        self.out.append("  " * self.depth + (f"<{tag}{a}/>" if value is None else f"<{tag}{a}>{escape(_clean(value))}</{tag}>"))

    def open(self, tag: str, **attr: Any) -> None:
        a = "".join(f" {k}={quoteattr(_clean(v))}" for k, v in attr.items())
        self.out.append("  " * self.depth + f"<{tag}{a}>")
        self.depth += 1

    def close(self, tag: str) -> None:
        self.depth -= 1
        self.out.append("  " * self.depth + f"</{tag}>")

    # ---- what many parts have
    def material(self, m: dict, tag: str = "material", kind: str = "bulk") -> None:
        name = str(m.get("name") or "").strip()
        if not name:
            name = "Custom"
            self.report.add("A material without a name is called Custom")
        self.el(tag, name, type=kind, density=_num(m.get("density") or 0.0))

    def place(self, method: str, offset: float) -> None:
        self.el("axialoffset", _num(offset), method=method)
        self.el("position", _num(offset), type=method)

    def head(self, c: dict, cid: str) -> None:
        self.el("name", c["name"])
        self.el("id", uid(cid))
        ap = c.get("appearance") or {}
        if ap.get("color"):
            r, g, b = (int(ap["color"][i:i + 2], 16) for i in (1, 3, 5))
            self.open("appearance")
            self.el("paint", None, red=r, green=g, blue=b, alpha=round(255 * ap.get("opacity", 1.0)))
            self.el("shine", "0.3")
            self.close("appearance")

    def overrides(self, c: dict) -> None:
        o = c.get("overrides") or {}
        for key, sub, tag in (("mass_kg", "mass_subtree", "mass"), ("cg_m", "cg_subtree", "cg"), ("cd", "cd_subtree", "cd")):
            if o.get(key) is not None:
                self.el(f"override{tag}", _num(o[key]))
            if o.get(key) is not None or o.get(sub):
                self.el(f"overridesubcomponents{tag}", _bool(o.get(sub)))
        if c.get("comment"):
            self.el("comment", c["comment"])

    def inner(self, c: dict) -> None:
        self.el("radialposition", _num(c["radial_position_m"]))
        self.el("radialdirection", _deg(c["radial_direction_rad"]))

    def shoulder(self, end: str, s: dict) -> None:
        for k in ("radius", "length", "thickness"):
            self.el(f"{end}shoulder{k}", _num(s[k]))
        self.el(f"{end}shouldercapped", _bool(s["capped"]))

    def auto(self, tag: str, c: dict, key: str) -> None:
        """A radius, or the word "auto" where OpenRocket finds it itself."""
        word = f"auto {_num(c[key])}" if key in AUTO_NUMBER or c["type"] == "body_tube" else "auto"
        self.el(tag, word if c.get(key[:-2] + "_auto") else _num(c[key]))

    def wall(self, c: dict) -> None:
        self.el("thickness", "filled" if c.get("filled") else _num(c["thickness_m"]))

    def shape(self, c: dict) -> None:
        self.el("shape", c["shape"])
        self.el("shapeclipped", _bool(c["clipped"]))
        self.el("shapeparameter", _num(c["shape_param"]))

    def deploy(self, d: dict, c: dict) -> None:
        ev = d["event"]
        if ev == "accelerometer":
            ev = "apogee"
            self.report.add("A parachute that an accelerometer releases at the top is written as released at apogee", c, "deploy", "deploy_by_config")
        self.el("deployevent", ev)
        self.el("deployaltitude", _num(d["altitude_m"]))
        self.el("deploydelay", _num(d["delay_s"]))

    def separation(self, s: dict) -> None:
        def one(x: dict) -> None:
            self.el("separationevent", x["event"])
            self.el("separationaltitude", "200.0")
            self.el("separationdelay", _num(x["delay_s"]))
        one(s)
        for cfg, x in (s.get("by_config") or {}).items():
            self.open("separationconfiguration", configid=uid(cfg))
            one(x)
            self.close("separationconfiguration")

    def mount(self, c: dict, cid: str) -> None:
        mm = c.get("motor_mount")
        if mm is None:
            return
        self.open("motormount")
        self.el("ignitionevent", mm["ignition_event"])
        self.el("ignitiondelay", _num(mm["ignition_delay_s"]))
        self.el("overhang", _num(mm["overhang_m"]))
        for cfg in self.configs:
            m = (cfg.get("mounts") or {}).get(c["id"])
            if not m:
                continue
            self.open("motor", configid=uid(cfg["id"]))
            if m.get("type"):
                self.el("type", m["type"])
            for k in ("manufacturer", "digest", "designation"):
                if m.get(k):
                    self.el(k, m[k])
            self.el("diameter", _num(m.get("diameter_m") or 0.0))
            self.el("length", _num(m.get("length_m") or 0.0))
            d = m.get("delay")
            self.el("delay", _num(d) if isinstance(d, (int, float)) and not isinstance(d, bool) else "none")
            self.close("motor")
            ig = m.get("ignition")
            if ig:
                self.open("ignitionconfiguration", configid=uid(cfg["id"]))
                self.el("ignitionevent", ig.get("event") or "automatic")
                self.el("ignitiondelay", _num(ig.get("delay_s") or 0.0))
                self.close("ignitionconfiguration")
        self.close("motormount")

    # ---- the parts
    def children(self, c: dict, mark: str = "") -> None:
        kids = c["children"]
        if not kids:
            return
        self.open("subcomponents")
        for ch in kids:
            self.part(ch, c, mark)
        self.close("subcomponents")

    def part(self, c: dict, parent: dict, mark: str = "") -> None:
        """One part with everything in it. `mark` tells the copies apart when a pattern of tubes is written one by one."""
        t = c["type"]
        if t == "add_on":
            return self.add_on(c, parent, mark)
        if t in ONE_BY_ONE and c["instance_count"] > 1:
            self.report.add("A tube, a coupler or an engine block that repeats along the body is written as single parts at the same places", c, "instance_count", "instance_separation_m")
            for i in range(c["instance_count"]):
                one = {**c, "instance_count": 1, "position": {**c["position"], "offset": c["position"]["offset"] + i * c["instance_separation_m"]}}
                self.part(one, parent, mark + (f"~{i}" if i else ""))
            return
        if t == "inner_tube" and c["cluster"] == "custom":
            return self.pattern(c, parent, mark)
        if t in ("booster", "pod_set") and parent["type"] == "stage":
            self.report.add("Pods and boosters that hang on a stage as a whole are written on its first body part", c, "position", "radius_offset")
        self.write(c, c["id"] + mark, mark)

    def write(self, c: dict, cid: str, mark: str = "", **change: Any) -> None:
        c = {**c, **change}
        t, tag = c["type"], TAGS[c["type"]]
        self.origin.append(c["id"])
        self.open(tag)
        self.head(c, cid)
        getattr(self, "_" + {"trapezoid_fins": "fins", "elliptical_fins": "fins", "freeform_fins": "fins", "booster": "pods", "pod_set": "pods", "tube_coupler": "ring", "centering_ring": "ring",
                             "bulkhead": "ring", "engine_block": "ring", "launch_lug": "lug", "rail_button": "lug", "streamer": "parachute"}.get(t, t))(c, cid)
        self.children(c, mark)
        self.close(tag)

    def _stage(self, c: dict, cid: str) -> None:
        self.overrides(c)
        self.separation(c["separation"])

    def _pods(self, c: dict, cid: str) -> None:
        self.el("instancecount", c["instance_count"])
        self.el("radiusoffset", _num(c["radius_offset"]["value_m"]), method=c["radius_offset"]["method"])
        self.el("angleoffset", _deg(c["angle_offset_rad"]), method="relative")
        self.place(c["position"]["method"], c["position"]["offset"])
        self.overrides(c)
        if c["type"] == "booster":
            self.separation(c["separation"])

    def _nose_cone(self, c: dict, cid: str) -> None:
        self.overrides(c)
        self.el("finish", c["finish"])
        self.material(c["material"])
        self.el("length", _num(c["length_m"]))
        self.wall(c)
        self.shape(c)
        self.auto("aftradius", c, "aft_radius_m")
        self.shoulder("aft", c["aft_shoulder"])
        self.el("isflipped", _bool(c["flipped"]))

    def _transition(self, c: dict, cid: str) -> None:
        self.overrides(c)
        self.el("finish", c["finish"])
        self.material(c["material"])
        self.el("length", _num(c["length_m"]))
        self.wall(c)
        self.shape(c)
        for end in ("fore", "aft"):
            self.auto(f"{end}radius", c, f"{end}_radius_m")
        for end in ("fore", "aft"):
            self.shoulder(end, c[f"{end}_shoulder"])

    def _body_tube(self, c: dict, cid: str) -> None:
        self.overrides(c)
        self.el("finish", c["finish"])
        self.material(c["material"])
        self.el("length", _num(c["length_m"]))
        self.wall(c)
        self.auto("radius", c, "outer_radius_m")
        self.mount(c, cid)

    def _inner_tube(self, c: dict, cid: str) -> None:
        self.place(c["position"]["method"], c["position"]["offset"])
        self.overrides(c)
        self.material(c["material"])
        self.el("length", _num(c["length_m"]))
        self.inner(c)
        self.el("outerradius", _num(c["outer_radius_m"]))
        self.el("thickness", _num(c["thickness_m"]))
        self.el("clusterconfiguration", c["cluster"])
        self.el("clusterscale", _num(c["cluster_scale"]))
        self.el("clusterrotation", _deg(c["cluster_rotation_rad"]))
        self.mount(c, cid)

    def _ring(self, c: dict, cid: str) -> None:
        if c["type"] not in ONE_BY_ONE:
            self.el("instancecount", c["instance_count"])
            self.el("instanceseparation", _num(c["instance_separation_m"]))
        self.place(c["position"]["method"], c["position"]["offset"])
        self.overrides(c)
        self.material(c["material"])
        self.el("length", _num(c["length_m"]))
        self.inner(c)
        self.auto("outerradius", c, "outer_radius_m")
        if c["type"] == "centering_ring":
            self.auto("innerradius", c, "inner_radius_m")
        elif c["type"] != "bulkhead":
            self.el("thickness", _num(c["thickness_m"]))

    def _lug(self, c: dict, cid: str) -> None:
        self.el("instancecount", c["instance_count"])
        self.el("instanceseparation", _num(c["instance_separation_m"]))
        self.el("angleoffset", _deg(c["angle_offset_rad"]), method="relative")
        if c["radial_direction_rad"]:
            self.el("radialdirection", _deg(c["radial_direction_rad"]))
        self.place(c["position"]["method"], c["position"]["offset"])
        self.overrides(c)
        self.el("finish", c["finish"])
        self.material(c["material"])
        if c["type"] == "launch_lug":
            self.el("radius", _num(c["outer_radius_m"]))
            self.el("length", _num(c["length_m"]))
            self.el("thickness", _num(c["thickness_m"]))
            return
        for tag, k in (("outerdiameter", "outer_diameter_m"), ("innerdiameter", "inner_diameter_m"), ("height", "height_m"), ("baseheight", "base_height_m"), ("flangeheight", "flange_height_m"),
                       ("screwheight", "screw_height_m")):
            self.el(tag, _num(c[k]))

    def _fins(self, c: dict, cid: str) -> None:
        o, section = c["overrides"], c["cross_section"]
        if section in NEAREST_SECTION or c.get("airfoil"):
            what = "A bevelled fin" if section == "bevelled" else "An imported airfoil"
            self.report.add(f"{what} is written with the airfoil section, the nearest in the file: the drag differs, mass and CG are kept as known values", c, "cross_section", "airfoil", "bevel_length_m",
                            *(("overrides",) if o["mass_kg"] is None or o["cg_m"] is None else ()))
            section, own = NEAREST_SECTION.get(section, section), self.masses[c["id"]]
            c = {**c, "overrides": {**o, "mass_kg": own.mass_kg if o["mass_kg"] is None else o["mass_kg"], "cg_m": own.cg_m if o["cg_m"] is None else o["cg_m"]}}
        self.el("instancecount", c["fin_count"])
        self.el("fincount", c["fin_count"])
        self.el("radiusoffset", "0.0", method="surface")
        self.el("angleoffset", _deg(c["angle_offset_rad"]), method="relative")
        self.el("rotation", _deg(c["angle_offset_rad"]))
        self.place(c["position"]["method"], c["position"]["offset"])
        self.overrides(c)
        self.el("finish", c["finish"])
        self.material(c["material"])
        self.el("thickness", _num(c["thickness_m"]))
        self.el("crosssection", section)
        self.el("cant", _deg(c["cant_rad"]))
        tab = c["tab"]
        if tab["height"] > 0 or tab["length"] > 0 or tab["position"] != model.TAB["position"]:
            self.el("tabheight", _num(tab["height"]))
            self.el("tablength", _num(tab["length"]))
            meth = tab["position"]["method"]
            for name in ({"top": "front", "middle": "center", "bottom": "end"}.get(meth, "center"), meth):           # the old word and the new one, as OpenRocket writes them
                self.el("tabposition", _num(tab["position"]["offset"]), relativeto=name)
        self.el("filletradius", _num(c["fillet_radius_m"]))
        if c["fillet_material"]["name"] or c["fillet_radius_m"] > 0:
            self.material(c["fillet_material"], "filletmaterial")
        if c["type"] == "freeform_fins":
            self.open("finpoints")
            for x, y in c["points"]:
                self.el("point", None, x=_num(x), y=_num(y))
            self.close("finpoints")
            return
        self.el("rootchord", _num(c["root_chord_m"]))
        if c["type"] == "trapezoid_fins":
            self.el("tipchord", _num(c["tip_chord_m"]))
            self.el("sweeplength", _num(c["sweep_m"]))
        self.el("height", _num(c["span_m"]))

    def _tube_fins(self, c: dict, cid: str) -> None:
        self.el("instancecount", c["fin_count"])
        self.el("fincount", c["fin_count"])
        self.el("radiusoffset", "0.0", method="coaxial")
        self.el("angleoffset", _deg(c["angle_offset_rad"]), method="fixed")
        self.el("rotation", _deg(c["angle_offset_rad"]))
        self.auto("radius", c, "outer_radius_m")
        self.el("length", _num(c["length_m"]))
        self.el("thickness", _num(c["thickness_m"]))
        self.place(c["position"]["method"], c["position"]["offset"])
        self.overrides(c)
        self.el("finish", c["finish"])
        self.material(c["material"])

    def packed(self, c: dict) -> None:
        self.place(c["position"]["method"], c["position"]["offset"])
        self.overrides(c)
        self.el("packedlength", _num(c["packed_length_m"]))
        self.auto("packedradius", c, "packed_radius_m")
        self.inner(c)

    def _parachute(self, c: dict, cid: str) -> None:
        self.packed(c)
        self.el("cd", "auto" if c["cd_auto"] else _num(c["cd"]))
        self.material(c["material"], kind="surface")
        self.deploy(c["deploy"], c)
        for cfg, d in c["deploy_by_config"].items():
            self.open("deploymentconfiguration", configid=uid(cfg))
            self.deploy(d, c)
            self.close("deploymentconfiguration")
        if c["type"] == "streamer":
            self.el("striplength", _num(c["strip_length_m"]))
            self.el("stripwidth", _num(c["strip_width_m"]))
            return
        self.el("diameter", _num(c["diameter_m"]))
        self.el("linecount", c["line_count"])
        self.el("linelength", _num(c["line_length_m"]))
        self.material(c["line_material"], "linematerial", "line")

    def _shock_cord(self, c: dict, cid: str) -> None:
        self.packed(c)
        self.el("cordlength", _num(c["cord_length_m"]))
        self.material(c["material"], kind="line")

    def _mass_component(self, c: dict, cid: str) -> None:
        self.packed(c)
        self.el("mass", _num(c["mass_kg"]))
        self.el("masscomponenttype", c["kind"])

    # ---- what the format has no place for
    def pattern(self, c: dict, parent: dict, mark: str) -> None:
        """A cluster of the user's own pattern: one tube per point, each with what is in it."""
        y0, z0 = c["radial_position_m"] * math.cos(c["radial_direction_rad"]), c["radial_position_m"] * math.sin(c["radial_direction_rad"])
        self.report.add("A cluster with a pattern of your own is written as single tubes at the same places", c, "cluster", "cluster_points", "cluster_scale", "cluster_rotation_rad", "radial_position_m", "radial_direction_rad")
        inst = self.places[c["id"]].instances
        at = self.places[parent["id"]].instances[0]
        for k in range(len(c["cluster_points"])):
            y, z = (inst[k][1] - at[1], inst[k][2] - at[2]) if k < len(inst) else (y0, z0)
            r = math.hypot(y, z)
            kids = mark + (f"#{k}" if k else "")
            self.write(c, c["id"] + kids, kids, cluster="single", cluster_scale=1.0, cluster_rotation_rad=0.0, radial_position_m=r, radial_direction_rad=math.atan2(z, y) if r > 1e-12 else 0.0)

    def add_on(self, c: dict, parent: dict, mark: str) -> None:
        """A part standing on the body: a mass at its place, one per instance."""
        fields = [*model.FIELDS["add_on"], "overrides", "type"]
        self.report.add("An add-on is written as a mass at its place; its drag is not in the file", c, *fields)
        own, at = self.masses[c["id"]], self.places[parent["id"]].instances[0]
        n = max(len(self.places[c["id"]].instances) // max(len(self.places[parent["id"]].instances), 1), 1)
        for k, (x, y, z, *_rest) in enumerate(self.places[c["id"]].instances[:n]):
            m = model.component("mass_component", c["name"], mass_kg=own.mass_kg, packed_length_m=c["length_m"], packed_radius_m=min(c["width_m"], c["height_m"]) / 2, kind="masscomponent",
                                position={"method": "top", "offset": x - at[0]}, radial_position_m=math.hypot(y - at[1], z - at[2]), radial_direction_rad=math.atan2(z - at[2], y - at[1]),
                                comment=c["comment"], overrides={**c["overrides"], "cd": None, "cd_subtree": False, "mass_kg": None, "mass_subtree": False, "cg_m": own.cg_m, "cg_subtree": False})
            self.write({**m, "id": c["id"], "appearance": c["appearance"]}, c["id"] + mark + (f"#{k}" if k else ""))


def _rules(c: dict, f: str, b: dict | None) -> str | None:
    if f == "preset":
        return "The link to a parts catalogue is not written; the part's own sizes and material are"
    if f in ("material", "fillet_material", "line_material"):
        return "A material without a name is called Custom"
    if f == "deploy" or f == "deploy_by_config":
        return "A deployment for a motor configuration that does not exist is not written" if f == "deploy_by_config" else None
    return RULES.get(f)


def _hang_on_bodies(rocket: dict, places: dict) -> None:
    """OpenRocket hangs pods and boosters on a body part. One that our model hangs on a stage itself moves to the stage's first body part, to the same place."""
    for s in (c for c, _ in model.walk(rocket) if c["type"] in model.ASSEMBLY_TYPES):
        body = next((c for c in s["children"] if c["type"] in model.BODY_TYPES), None)
        for ch in [c for c in s["children"] if c["type"] in ("booster", "pod_set")]:
            if body is None:
                raise ExchangeError("NO_BODY", f"'{ch['name']}' hangs on '{s['name']}', which has no body part", "an OpenRocket file hangs pods and boosters on a body part", "add a body tube to that stage")
            a, b, p = places[ch["id"]].instances[0], places[body["id"]].instances[0], places[s["id"]].instances[0]
            s["children"].remove(ch)
            ch["position"] = {"method": "top", "offset": a[0] - b[0]}
            if ch["radius_offset"]["method"] != "coaxial":
                ch["radius_offset"] = {"method": "absolute", "value_m": math.hypot(a[1] - p[1], a[2] - p[2])}
            body["children"].append(ch)


def library_configurations(design: dict, ml: dict | None) -> list[dict]:
    """The motor configurations of the motor library's result in the form of `design["configurations"]`; the active one is the default."""
    from . import mounts as M
    out = []
    holders = {c["id"]: c for c in M.mount_components(design)}
    for conf in (ml or {}).get("configurations") or []:
        got: dict[str, dict] = {}
        for st in conf.get("stages") or []:
            for m in st.get("mounts") or []:
                name = (m.get("name") or "").strip()
                cid = name if name in holders else next(iter(holders)) if not name and len(holders) == 1 else None
                if cid is None:
                    continue
                e = m.get("ejection_delay", m.get("delay_s"))
                got[cid] = {"designation": m.get("designation") or "", "manufacturer": m.get("manufacturer") or "", "diameter_m": m.get("diameter_m"), "length_m": m.get("length_m"),
                            "delay": e if isinstance(e, (int, float)) and not isinstance(e, bool) else None, "own": m.get("origin") in ("project", "generic"),
                            "ignition": {"event": (holders[cid].get("motor_mount") or {}).get("ignition_event") or "automatic", "delay_s": float(m.get("ignition_delay_s") or 0.0)}}
        out.append({"id": conf["id"], "name": conf.get("name") or "", "default": conf["id"] == (ml or {}).get("active"), "stages_active": None, "mounts": got})
    return out


def _numbers_of_auto(rocket: dict) -> dict:
    """Put into every automatic radius the number it has now. The same rocket, and its resolved copy, come back."""
    resolved = model.clone(rocket)
    mp.resolve_auto(resolved)
    for (a, _), (r, _) in zip(model.walk(rocket), model.walk(resolved)):
        for k in r:
            if k.endswith("_radius_m") and a.get(k[:-2] + "_auto"):
                a[k] = r[k]
                if k == "packed_radius_m":                                          # a packed part keeps its volume: another radius is another length
                    a["packed_length_m"] = r["packed_length_m"]
    return resolved


def write_project(design: dict, ml: dict | None) -> dict[str, Any]:
    """The file of a project's rocket, with the motor configurations of its motor library (`ml`: the result of that module), or the design's own where there is none."""
    return write(design, library_configurations(design, ml) or None)


def write(design: dict, configurations: list[dict] | None = None) -> dict[str, Any]:
    """{data, report, back}: the .ork bytes, the fidelity report and the design our reader makes of the file. `configurations`: the motor configurations to write
    (default: the design's own)."""
    rocket = model.normalize_design({"rocket": design["rocket"]})["rocket"]
    resolved = _numbers_of_auto(rocket)
    places = mp.place(resolved)
    stages = [s for s in rocket["children"] if s["type"] == "stage"]
    if not any(c["type"] in model.BODY_TYPES for s in stages for c in s["children"]):
        raise ExchangeError("NO_PARTS", "the rocket has no body parts yet", fix="add a nose cone or a body tube first")
    masses, _ = X.flat_masses(model.clone(resolved), places)
    before = model.clone(rocket)
    for c, _ in model.walk(before):
        if c.get("filled"):                                                         # the file says "filled" in the place of the wall's thickness, which then means nothing
            c["thickness_m"] = 0.0
    _hang_on_bodies(rocket, places)
    configs = copy.deepcopy(configurations if configurations is not None else design.get("configurations") or [])
    w = _Writer(rocket, places, masses, configs)
    from ..core import appinfo
    app = appinfo.app_ref()
    w.out = ["<?xml version='1.0' encoding='utf-8'?>"]
    w.open("openrocket", version=FORMAT_VERSION, creator=f"{app['name']} {app['version']}")
    w.open("rocket")
    w.origin.append(rocket["id"])
    w.head(rocket, rocket["id"])
    w.place("absolute", 0.0)
    w.overrides(rocket)
    for k in ("designer", "revision"):
        if rocket[k]:
            w.el(k, rocket[k])
    for i, cfg in enumerate(configs):
        default = cfg.get("default") or (i == 0 and not any(c.get("default") for c in configs))
        w.open("motorconfiguration", configid=uid(cfg["id"]), **({"default": "true"} if default else {}))
        if cfg.get("name"):
            w.el("name", cfg["name"])
        on = cfg.get("stages_active")
        for n in range(len([c for c, _ in model.walk(rocket) if c["type"] in ("stage", "booster")])):
            w.el("stage", None, number=n, active=_bool(on is None or n in on))
        w.close("motorconfiguration")
    w.el("referencetype", rocket["reference"]["type"])
    if rocket["reference"]["type"] == "custom":
        w.el("customreference", _num(rocket["reference"]["length_m"]))
    w.children(rocket)
    w.close("rocket")
    w.el("simulations", "")
    w.close("openrocket")
    xml = ("\n".join(w.out) + "\n").encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        info = zipfile.ZipInfo("rocket.ork", (1980, 1, 1, 0, 0, 0))               # the same design gives the same bytes
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        z.writestr(info, xml)
    data = buf.getvalue()
    try:
        back = ork.import_ork(data)
    except ork.OrkError as exc:
        raise ExchangeError(exc.code, exc.message, exc.why, exc.fix) from None
    if len([1 for _ in model.walk(back["rocket"])]) != len(w.origin):
        raise ExchangeError("ROUND_TRIP", "the written file does not read back as the same parts")
    read = model.clone(back["rocket"])
    _numbers_of_auto(read)
    for c, _ in (*model.walk(before), *model.walk(read)):                           # the motors come from the configurations above, which the design need not hold itself
        if c.get("motor_mount"):
            c["motor_mount"]["motors"] = {}
    X.fidelity(before, read, w.origin, FMT, _rules, w.report)
    if any(m.get("own") for cfg in configs for m in (cfg.get("mounts") or {}).values()):
        w.report.add("A motor of your own, or one of this app's, is written by its name only: export its .eng file and add that to OpenRocket's motors")
    w.report.add("Simulations, the launch site and every result stay in the project")
    return {"data": data, "xml": xml, "report": w.report.as_list(), "back": back, "origin": w.origin}
