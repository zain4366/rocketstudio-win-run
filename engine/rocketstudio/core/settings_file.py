"""SET-01..SET-08 (T25): the user's settings in one place: what there is, what each may hold, the file they travel in (SET-05), and what a new
project takes from them (SET-03, SET-04, SET-08; ADR-025 decisions 10 and 11).

SETTINGS lists every setting with its section on the Settings page; the page, the search index (rocketstudio.help.search), "Reset section", the
file and the checks all read this list. A setting lives in the preferences (ui_prefs.json, api/ui_routes.Prefs) under its key; a key with a
dot is one entry of a group ("solver_defaults.mc_runs"). `plugins.limit_s` lives with the plugins (plugins.Store).

The switches that open a door (Online data, plugins, a plugin's trust, the agent server) are never in a file: an import from somebody else must
not turn them on. DOORS names them, and an import says that it left them alone.
"""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

FORMAT = "rocketstudio-settings"
VERSION = 1
MAX_BYTES = 2_000_000
LOGO_MAX_CHARS = 700_000
DOORS = {"online_data": "Online data", "plugins_on": "Plugins", "plugin_trust": "Trusted plugins", "mcp_on": "AI agents"}
SECTIONS = ("Appearance", "Units", "Solvers", "Launch site defaults", "Libraries & data folder", "Online data", "GPU", "Reports", "Safety checks", "Plugins",
            "AI agents", "Shortcuts", "Advanced")
THERMO_MODELS = {"shifting": "Shifting equilibrium", "frozen_chamber": "Frozen from the chamber", "frozen_throat": "Frozen from the throat"}


class SettingsError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field_: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field_, status

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@dataclass(frozen=True)
class Setting:
    key: str
    section: str
    label: str
    default: Any
    ok: Callable[[Any], bool]
    what: str = ""                                      # one plain sentence for the page and the search
    choices: dict[Any, str] = field(default_factory=dict)
    unit: str = ""
    lo: float | None = None
    hi: float | None = None
    words: str = ""                                     # more words the search should find it by


def _choice(d: dict) -> Callable[[Any], bool]:
    return lambda v: isinstance(v, (str, int, float)) and not isinstance(v, bool) and v in d


def _num(lo: float, hi: float, whole: bool = False, none: bool = False) -> Callable[[Any], bool]:
    def ok(v: Any) -> bool:
        if v is None:
            return none
        return isinstance(v, int if whole else (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi
    return ok


def _bool(v: Any) -> bool:
    return isinstance(v, bool)


def _text(n: int) -> Callable[[Any], bool]:
    return lambda v: isinstance(v, str) and len(v) <= n and not any(ord(c) < 32 for c in v)


def _pick(key: str, section: str, label: str, choices: dict, default: Any, what: str = "", words: str = "") -> Setting:
    return Setting(key, section, label, default, _choice(choices), what, choices, words=words)


def _range(key: str, section: str, label: str, default: Any, lo: float, hi: float, what: str = "", unit: str = "", whole: bool = False, none: bool = False,
           words: str = "") -> Setting:
    return Setting(key, section, label, default, _num(lo, hi, whole, none), what, unit=unit, lo=lo, hi=hi, words=words)


def _logo(v: Any) -> bool:
    """A small PNG or JPEG as a data address, or nothing."""
    if v is None or v == "":
        return True
    m = re.fullmatch(r"data:image/(png|jpeg);base64,([A-Za-z0-9+/]+=*)", v) if isinstance(v, str) and len(v) <= LOGO_MAX_CHARS else None
    if not m:
        return False
    import base64
    import binascii
    try:
        head = base64.b64decode(m.group(2)[:64] + "=" * (-len(m.group(2)[:64]) % 4))
    except (binascii.Error, ValueError):
        return False
    return head.startswith(b"\x89PNG\r\n\x1a\n" if m.group(1) == "png" else b"\xff\xd8\xff")


def _sections(v: Any) -> bool:
    """{report kind: [section ids]}"""
    if not isinstance(v, dict):
        return False
    from ..reports.kinds import SECTIONS as REPORT_SECTIONS
    return all(k in REPORT_SECTIONS and isinstance(x, list) and x and len(x) == len(set(map(str, x))) and set(x) <= {i for i, _ in REPORT_SECTIONS[k]} for k, x in v.items())


def _atmosphere(v: Any) -> bool:
    """None (the standard atmosphere) or a custom table, as the environment's inputs hold it."""
    if v is None:
        return True
    from ..flight.environment import Atmosphere
    try:
        return isinstance(v, dict) and Atmosphere.model_validate(v).model == "custom"
    except ValueError:
        return False


KEYS = r"(?:Ctrl\+)?(?:Alt\+)?(?:Shift\+)?(?:[!-~]|F(?:[1-9]|1[0-2])|Enter|Space|Tab|Insert|Delete|Home|End|PageUp|PageDown|Arrow(?:Up|Down|Left|Right))"


def _shortcuts(v: Any) -> bool:
    """{action: keys} for the shortcuts the user changed; "" takes a shortcut away. No two actions share their keys."""
    if not isinstance(v, dict) or len(v) > 100:
        return False
    if not all(isinstance(k, str) and re.fullmatch(r"[a-z0-9_]{2,40}", k) and isinstance(x, str) and re.fullmatch(KEYS + "|", x) for k, x in v.items()):
        return False
    used = [x.lower() for x in v.values() if x]
    return len(used) == len(set(used))


A, U, S, L, G, R = "Appearance", "Units", "Solvers", "Launch site defaults", "GPU", "Reports"
SETTINGS: tuple[Setting, ...] = (
    _pick("theme", A, "Theme", {"dark": "Dark", "light": "Light", "hc-dark": "High contrast dark", "hc-light": "High contrast light"}, "dark",
          "The colours of the whole window.", "color colour night day"),
    Setting("contrast_follow", A, "Follow a Windows contrast theme", True, _bool, "While Windows uses a contrast theme, the app shows its high-contrast theme in the colours you chose in Windows.", words="high contrast accessibility"),
    _pick("accent", A, "Accent colour", {"blue": "Blue", "teal": "Teal", "violet": "Violet", "orange": "Orange", "green": "Green"}, "blue",
          "The colour of buttons, links and the selected row. Status colours never change.", "color"),
    _range("zoom", A, "Zoom", 1.0, 0.9, 1.5, "The size of everything, beside Windows' own scaling (Ctrl and + or -).", words="scale bigger smaller"),
    _pick("font_size", A, "Text size", {"small": "Small", "normal": "Normal", "large": "Large", "larger": "Larger"}, "normal",
          "The size of the text alone; rows grow with it.", "font letters readable"),
    _pick("density", A, "Density", {"comfortable": "Comfortable", "compact": "Compact"}, "comfortable", "How close rows and fields stand."),
    Setting("reduce_motion", A, "Reduce motion", False, _bool, "Stops slides and fades.", words="animation"),
    _pick("plot_style.lines", A, "Plot lines", {"thin": "Thin", "normal": "Normal", "thick": "Thick"}, "normal", "The width of the curves in every plot.", "chart curve width"),
    Setting("plot_style.grid", A, "Plot grid", True, _bool, "Grid lines behind the curves.", words="chart"),
    Setting("plot_style.points", A, "Plot points", False, _bool, "A dot on every value that a curve is drawn through.", words="chart marker"),
    Setting("sidebar_collapsed", A, "Narrow sidebar", False, _bool, "Shows only the icons of the pages."),
    _pick("unit_system", U, "Unit system", {"SI": "SI", "Imperial": "Imperial", "Custom": "Custom"}, "SI", "Projects always store SI; only what you see changes.", "metric feet"),
    Setting("unit_overrides", U, "Unit of each quantity", {}, lambda v: isinstance(v, dict) and all(isinstance(x, str) for x in v.values()), "Used when the unit system is Custom."),
    _pick("decimals", U, "Decimal places", {-1: "By quantity", 0: "0", 1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6"}, -1,
          "How many decimals a number shows. The engine always works with every digit.", "digits precision rounding"),
    Setting("sci_notation", U, "Scientific notation", True, _bool, "Writes very small and very large numbers as 1.230e-4.", words="exponent"),
    _pick("solver_defaults.thermo_model", S, "Combustion model", THERMO_MODELS, "shifting", "How the gas composition behaves in the nozzle.", "thermochemistry frozen equilibrium"),
    _pick("solver_defaults.flight_engine", S, "Flight engine", {"6dof": "6-DOF (RocketPy)", "3dof": "3-DOF (fast)"}, "6dof", "What flies a new project."),
    _range("solver_defaults.flight_rtol", S, "Flight tolerance", 1e-6, 1e-10, 1e-3, "The relative error the integrator allows in one step.", words="accuracy integrator"),
    _range("solver_defaults.flight_max_step_s", S, "Longest flight time step", None, 1e-3, 10.0, "Empty: the integrator chooses.", "s", none=True, words="integrator dt"),
    _range("solver_defaults.flight_max_time_s", S, "Longest flight", 600.0, 10.0, 7200.0, "A flight that is still in the air then is stopped.", "s"),
    _range("solver_defaults.mc_runs", S, "Monte Carlo runs", 500, 10, 10000, "How many flights a new Monte Carlo flies.", whole=True, words="dispersion"),
    _range("solver_defaults.mc_seed", S, "Monte Carlo seed", 42, 0, 2**31 - 1, "The same seed gives the same flights.", whole=True, words="random"),
    _pick("solver_defaults.cfd_mesh", S, "Flow field mesh", {"draft": "Draft, 6,000 cells", "coarse": "Coarse, 25,000", "medium": "Medium, 100,000", "fine": "Fine, 200,000"}, "medium",
          "The mesh a new flow field starts with.", "cfd grid cells"),
    _pick("solver_defaults.cfd_model", S, "Flow field model", {"euler": "Inviscid (Euler)", "laminar": "Laminar", "turbulent": "Turbulent"}, "euler", "Whether a new flow field has friction, and turbulence.", "cfd viscous"),
    _range("solver_defaults.cfd_iterations", S, "Flow field iterations", 200000, 100, 200000, "A run that has not converged by then ends, and says so.", whole=True, words="cfd"),
    _range("solver_defaults.cfd_orders", S, "Flow field residual, orders of ten", 4.0, 4.0, 8.0, "How far the residual has to fall. 32-bit numbers often stop before that; a run also ends when thrust and Mach number stand still.",
           words="cfd convergence"),
    _range("launch_site.elevation_m", L, "Elevation", None, -500.0, 9000.0, "The ground's height above sea level.", "m", none=True, words="altitude"),
    _range("launch_site.latitude_deg", L, "Latitude", None, -90.0, 90.0, "North is positive.", "deg", none=True, words="position"),
    _range("launch_site.longitude_deg", L, "Longitude", None, -180.0, 180.0, "East is positive.", "deg", none=True, words="position"),
    _range("launch_site.rail_length_m", L, "Rail length", None, 0.0, 30.0, "The length the rocket is guided over.", "m", none=True, words="rod launch rail"),
    _range("launch_site.inclination_deg", L, "Rail inclination", None, 30.0, 90.0, "90 is straight up.", "deg", none=True, words="angle tilt"),
    _range("launch_site.heading_deg", L, "Rail heading", None, 0.0, 360.0, "Clockwise from north.", "deg", none=True, words="azimuth direction"),
    Setting("atmosphere_default", L, "Atmosphere", None, _atmosphere, "The standard atmosphere, or a table of your own.", words="pressure temperature isa"),
    _pick("gpu.preference", G, "Graphics card", {"auto": "Leave it to Windows", "high-performance": "The fast one", "low-power": "The one that saves power"}, "auto",
          "Which graphics card the app asks Windows for. Windows has the last word: its own settings, Display, Graphics, can choose one for every program.", "gpu nvidia intel amd"),
    _range("gpu.memory_percent", G, "Flow field memory limit", 70, 10, 90, "The share of the graphics card's memory a flow field may use.", "%", whole=True, words="gpu vram cfd"),
    Setting("report_defaults.author", R, "Your name", "", _text(120), "Printed on the first page of a new project's reports.", words="author cover"),
    Setting("report_defaults.organisation", R, "Organisation", "", _text(120), "Printed on the first page of a new project's reports.", words="club team university"),
    _pick("report_defaults.page_size", R, "Page size", {"A4": "A4", "Letter": "Letter"}, "A4", "The paper of a new project's reports.", "paper print"),
    Setting("report_defaults.logo", R, "Logo", "", _logo, "A PNG or JPEG for the first page of every report made on this computer.", words="picture image"),
    Setting("report_defaults.sections", R, "Sections of each report", {}, _sections, "Which parts a new project's reports have.", words="template"),
    Setting("shortcuts", "Shortcuts", "Keyboard shortcuts", {}, _shortcuts, "The shortcuts you gave other keys.", words="keys hotkey"),
    _range("plugins.limit_s", "Plugins", "Time limit of one plugin call", 2.0, 0.1, 60.0, "A plugin that takes longer is stopped, and the flight with it.", "s", words="python"),
)
BY_KEY = {s.key: s for s in SETTINGS}
# Settings of older versions that did nothing yet; a file or a folder that still has them is read without them (T28).
RETIRED = ("solver_defaults.cfd_max_iterations", "solver_defaults.cfd_residual")
RETIRED_VALUES = {("solver_defaults.cfd_model", "rans"): "euler"}


def of_today(values: dict) -> dict:
    """{key: value} of an older version as this one keeps it."""
    return {k: RETIRED_VALUES.get((k, v), v) if isinstance(v, str) else v for k, v in values.items() if k not in RETIRED}
GROUPS = tuple(dict.fromkeys(s.key.split(".")[0] for s in SETTINGS if "." in s.key and not s.key.startswith("plugins.")))


def default_prefs() -> dict:
    """The preferences' part of the defaults: groups as dictionaries, without the entries that are None."""
    out: dict[str, Any] = {}
    for s in SETTINGS:
        if s.key.startswith("plugins."):
            continue
        g, _, k = s.key.partition(".")
        if not k:
            out[g] = copy.deepcopy(s.default)
        else:
            out.setdefault(g, {})
            if s.default is not None and g != "launch_site":
                out[g][k] = copy.deepcopy(s.default)
    out["launch_site"] = None                           # as before T25: no default site
    return out


def get(prefs: dict, key: str) -> Any:
    """A setting's value: what the user chose, or its default."""
    s = BY_KEY[key]
    g, _, k = key.partition(".")
    v = prefs.get(g)
    if k:
        v = (v or {}).get(k)
    return copy.deepcopy(s.default) if v is None else v


def check(key: str, v: Any) -> None:
    s = BY_KEY.get(key)
    if s is None:
        raise SettingsError("UNKNOWN_SETTING", f"there is no setting {key[:60]!r}", field_=key[:60])
    ok = False
    try:
        ok = s.ok(v)
        if ok and key == "unit_overrides":
            from .. import units
            for q, u in v.items():
                units.display_unit(q, "SI", {q: u})
    except Exception:  # noqa: BLE001 - whatever a validator trips over is a bad value
        ok = False
    if not ok:
        hint = f"one of: {', '.join(map(str, s.choices))}" if s.choices else f"from {s.lo:g} to {s.hi:g}" if s.lo is not None else ""
        raise SettingsError("BAD_SETTING", f"{s.section}, {s.label}: {json.dumps(v)[:60]} is not a value it can have", "", hint, key)


# ----------------------------------------------------------------------------- the file

def everything(prefs: dict, plugin_limit: float) -> dict:
    return {s.key: plugin_limit if s.key == "plugins.limit_s" else get(prefs, s.key) for s in SETTINGS}


def dumps(prefs: dict, plugin_limit: float, app_version: str = "") -> str:
    from .appinfo import utc_now
    doc = {"format": FORMAT, "version": VERSION, "app_version": app_version, "saved_utc": utc_now(), "settings": everything(prefs, plugin_limit)}
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def loads(text: str) -> dict:
    """{key: value} of a settings file, every value checked; SettingsError names what is wrong. Nothing is changed here."""
    if not isinstance(text, str) or len(text.encode("utf-8", "replace")) > MAX_BYTES:
        raise SettingsError("SETTINGS_TOO_LARGE", "that file is too large to be a settings file", fix="choose a file made with Export settings", status=413)
    try:
        d = json.loads(text)
    except (ValueError, RecursionError):
        raise SettingsError("SETTINGS_NOT_JSON", "that file is not a settings file", "it cannot be read as JSON", "choose a file made with Export settings") from None
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise SettingsError("SETTINGS_OTHER_FORMAT", "that file is not a settings file", "it does not name the settings format", "choose a file made with Export settings")
    v = d.get("version")
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise SettingsError("SETTINGS_OTHER_FORMAT", "that settings file has no version", fix="export it again")
    if v > VERSION:
        raise SettingsError("SETTINGS_NEWER", f"that settings file is of a newer version ({v}) than this app reads ({VERSION})", fix="update the app")
    s = d.get("settings")
    if not isinstance(s, dict) or not s:
        raise SettingsError("SETTINGS_EMPTY", "there are no settings in that file", fix="export it again")
    s = of_today(s)
    for k, x in s.items():
        check(str(k), x)
    return s


def to_patch(values: dict) -> tuple[dict, float | None]:
    """(a patch for the preferences, the plugin limit or None) from {key: value}."""
    patch: dict[str, Any] = {}
    limit = None
    for key, v in values.items():
        g, _, k = key.partition(".")
        if g == "plugins":
            limit = float(v)
        elif k:
            patch.setdefault(g, {})[k] = copy.deepcopy(v)
        else:
            patch[g] = copy.deepcopy(v)
    return patch, limit


def section_defaults(section: str) -> dict:
    """{key: default} of one section (Reset section)."""
    if section not in SECTIONS:
        raise SettingsError("UNKNOWN_SECTION", f"there is no settings section {section[:40]!r}", field_="section")
    return {s.key: copy.deepcopy(s.default) for s in SETTINGS if s.section == section}


# ----------------------------------------------------------------------------- what a new project takes

def module_defaults(prefs: dict, module: str) -> dict:
    """The inputs a module starts with (SET-03, SET-04): only what differs from the engine's own defaults, so that a user who never touched the
    settings gets the inputs of before T25, and the project gives the same result on every computer."""
    def own(key: str) -> Any:
        v = get(prefs, key)
        return None if v == BY_KEY[key].default else v
    if module == "flight":
        integ = {f: own(f"solver_defaults.{k}") for k, f in (("flight_rtol", "rtol"), ("flight_max_time_s", "max_time_s"), ("flight_max_step_s", "max_step_s"))}
        integ = {k: v for k, v in integ.items() if v is not None}
        return {**({"engine": own("solver_defaults.flight_engine")} if own("solver_defaults.flight_engine") else {}), **({"integrator": integ} if integ else {})}
    if module == "mc":
        return {f: own(f"solver_defaults.{k}") for k, f in (("mc_runs", "runs"), ("mc_seed", "seed")) if own(f"solver_defaults.{k}") is not None}
    if module == "cfd":
        return {f: own(f"solver_defaults.{k}") for k, f in (("cfd_mesh", "mesh"), ("cfd_model", "model"), ("cfd_iterations", "max_iterations"), ("cfd_orders", "orders")) if own(f"solver_defaults.{k}") is not None}
    if module == "environment":
        from ..flight import environment
        try:
            out = environment.from_site_default(prefs.get("launch_site"))
        except ValueError:                              # a bad stored default never blocks a project
            out = {}
        if prefs.get("atmosphere_default"):
            out["atmosphere"] = copy.deepcopy(prefs["atmosphere_default"])
        return out
    return {}


def report_defaults(prefs: dict) -> dict | None:
    """The report choices of a new project (SET-08), or None. The logo is this computer's and stays out of projects."""
    cover = {k: get(prefs, f"report_defaults.{k}") for k in ("author", "organisation")}
    cover = {k: v for k, v in cover.items() if v}
    size, sec = get(prefs, "report_defaults.page_size"), get(prefs, "report_defaults.sections")
    out = {**({"cover": cover} if cover else {}), **({"page_size": size} if size != "A4" else {}), **({"sections": copy.deepcopy(sec)} if sec else {})}
    return out or None


def new_project_parts(prefs: dict) -> tuple[dict, dict | None]:
    """({module: inputs} with only the modules that a default changes, the report choices or None)."""
    mods = {m: module_defaults(prefs, m) for m in ("environment", "flight", "mc")}
    return {m: v for m, v in mods.items() if v}, report_defaults(prefs)
