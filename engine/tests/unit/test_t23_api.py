"""T23 sidecar routes (UX-F1, F3, F6, F7; FLT-02, FLT-11, FLT-13, FLT-14, FLT-19..22): downloads into the environment as one undo step with
nothing requested when the switch is off or the site is outside a model's area, launch sites, the table, comparison, logs, map and sensor files."""

from __future__ import annotations

import base64
import csv
import io
from pathlib import Path

import pytest

pytest.importorskip("rocketpy")

from t6_helpers import req, start, stop  # noqa: E402
from t7_helpers import wait_job  # noqa: E402
from test_api_flight_t15 import FlightDown, _rocket, _solve  # noqa: E402
from rocketstudio.core.appinfo import app_ref  # noqa: E402
from rocketstudio.design import model  # noqa: E402

LOGS = Path(__file__).resolve().parents[3] / "validation" / "flight_ext" / "logs"
SITE = {"name": "North field", "latitude_deg": 39.5, "longitude_deg": -98.5, "elevation_m": 1200.0, "ceiling_agl_m": 1500.0,
        "field_boundary_m": [[-500, -500], [500, -500], [500, 500], [-500, 500]]}


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    monkeypatch.setenv("ROCKETSTUDIO_NET_FIXTURE", "seed=5,motors=5")
    httpd, sc, _ = start(tmp_path, engines=FlightDown())
    req(httpd.server_port, "POST", "/v1/project/new", {"name": "t23"})
    yield httpd.server_port, sc
    stop(httpd)


@pytest.fixture(scope="module")
def flown(tmp_path_factory):
    """One project with a solved flight at a site with a position, for the tests that only read it."""
    tmp = tmp_path_factory.mktemp("t23")
    mp = pytest.MonkeyPatch()
    mp.setenv("ROCKETSTUDIO_USER_DATA", str(tmp / "user"))
    httpd, sc, _ = start(tmp, engines=FlightDown())
    port = httpd.server_port
    req(port, "POST", "/v1/project/new", {"name": "t23 flown"})
    _rocket(port)
    # the starter's motor has no ejection charge, so its parachute is set to open at the apogee: the event bar then has a deployment to show
    chute = next(c for c, _ in model.walk(sc.session.inputs_of("design")["rocket"]) if c["type"] == "parachute")
    assert req(port, "POST", "/v1/design/edit", {"command": {"op": "set", "ids": [chute["id"]], "path": "deploy.event", "value": "apogee"}})[0] == 200
    st, s = req(port, "POST", "/v1/flight/sites/save", {"site": SITE})
    assert st == 200 and req(port, "POST", "/v1/flight/sites/use", {"id": s["site"]["id"]})[0] == 200
    req(port, "POST", "/v1/flight/inputs", {"inputs": {"failure": {"enabled": False}}})
    assert _solve(port)["state"] == "done"
    yield port, sc
    stop(httpd)
    mp.undo()


def ok(port, method, path, body=None):
    st, out = req(port, method, path, body)
    assert st in (200, 202), (path, st, out)
    return out


def requests_made(port) -> int:
    return ok(port, "GET", "/v1/online/status")["net_log"]["requests"]


def test_nothing_is_requested_while_off_or_outside_the_area(up):
    port, _ = up
    p = {"latitude_deg": 39.5, "longitude_deg": -98.5}
    for b in ("weather.hrrr", "weather.gfs", "weather.era5", "weather.sounding", "terrain.dem"):
        st, e = req(port, "POST", "/v1/online/download", {"button": b, "params": p})
        assert st == 409 and e["code"] == "ONLINE_OFF"
    assert not any(s["ready"] for s in ok(port, "GET", "/v1/flight/extras")["downloads"]["sources"])
    ok(port, "PUT", "/v1/online/settings", {"enabled": True})
    st, e = req(port, "POST", "/v1/online/download", {"button": "weather.hrrr", "params": {"latitude_deg": 47.0, "longitude_deg": 8.0}})
    assert st == 422 and e["code"] == "OUTSIDE_HRRR_DOMAIN" and "GFS" in e["fix"]
    assert requests_made(port) == 0
    ok(port, "POST", "/v1/flight/environment", {"inputs": {"site": {"latitude_deg": 47.0, "longitude_deg": 8.0}}})
    by = {s["id"]: s for s in ok(port, "GET", "/v1/flight/extras")["downloads"]["sources"]}
    assert not by["hrrr"]["ready"] and "outside the area" in by["hrrr"]["why_not"] and by["gfs"]["ready"]
    # ERA5 is past weather: ready only with a launch date in the past, whatever the minute of the hour
    assert not by["era5"]["ready"] and "date" in by["era5"]["why_not"]
    for when, ready in (("2023-06-20T15:00", True), ("2099-06-20T15:00", False)):
        ok(port, "POST", "/v1/flight/environment", {"inputs": {"site": {"latitude_deg": 47.0, "longitude_deg": 8.0, "date_utc": when}}})
        by = {s["id"]: s for s in ok(port, "GET", "/v1/flight/extras")["downloads"]["sources"]}
        assert by["era5"]["ready"] is ready and by["sounding"]["ready"] is ready, (when, by["era5"], by["sounding"])
    assert requests_made(port) == 0


def test_a_download_becomes_project_inputs_in_one_undo_step(up):
    port, sc = up
    ok(port, "PUT", "/v1/online/settings", {"enabled": True})
    ok(port, "POST", "/v1/flight/environment", {"inputs": {"site": {k: SITE[k] for k in ("latitude_deg", "longitude_deg", "elevation_m")}}})
    before = sc.session.inputs_of("environment")
    j = ok(port, "POST", "/v1/online/download", {"button": "weather.hrrr", "params": {k: SITE[k] for k in ("latitude_deg", "longitude_deg", "elevation_m")}})
    job = wait_job(port, j["job_id"], 60)
    assert job["state"] == "done", job
    ent = ok(port, "GET", "/v1/flight/extras")["downloads"]["entries"]
    assert len(ent) == 1 and ent[0]["source"] == "hrrr" and ent[0]["levels"] > 3
    ok(port, "PUT", "/v1/online/settings", {"enabled": False})
    n = requests_made(port)
    ok(port, "POST", "/v1/flight/weather/apply", {"id": ent[0]["id"]})
    env = sc.session.inputs_of("environment")
    assert env["atmosphere"]["model"] == "custom" and "HRRR" in env["atmosphere"]["source"] and len(env["wind"]["levels"]) > 3
    ok(port, "POST", "/v1/project/undo", {})
    assert sc.session.inputs_of("environment") == before
    assert requests_made(port) == n
    st, e = req(port, "POST", "/v1/flight/weather/apply", {"id": "../../secret"})
    assert st == 404 and e["code"] == "UNKNOWN_PROFILE"
    ok(port, "POST", "/v1/flight/weather/remove", {"id": ent[0]["id"]})
    assert ok(port, "GET", "/v1/flight/extras")["downloads"]["entries"] == []


def test_launch_sites(up):
    port, sc = up
    s = ok(port, "POST", "/v1/flight/sites/save", {"site": SITE})["site"]
    assert req(port, "POST", "/v1/flight/sites/save", {"site": dict(SITE, name="NORTH field")})[1]["code"] == "NAME_TAKEN"
    assert req(port, "POST", "/v1/flight/sites/save", {"site": dict(SITE, name="x", latitude_deg=95)})[1]["field"] == "latitude_deg"
    ok(port, "POST", "/v1/flight/sites/use", {"id": s["id"]})
    env = sc.session.inputs_of("environment")["site"]
    assert env["name"] == "North field" and env["ceiling_agl_m"] == 1500.0 and len(env["field_boundary_m"]) == 4
    x = ok(port, "GET", "/v1/flight/extras")
    assert abs(x["declination"]["declination_deg"] - ok(port, "POST", "/v1/flight/declination", {k: SITE[k] for k in ("latitude_deg", "longitude_deg", "elevation_m")})["declination_deg"]) < 1e-9
    ok(port, "POST", "/v1/flight/sites/remove", {"id": s["id"]})
    assert ok(port, "GET", "/v1/flight/extras")["sites"] == [] and sc.session.inputs_of("environment")["site"]["name"] == "North field"


def test_event_bar_track_and_map_file(flown):
    from rocketstudio.flight import kml as K
    port, sc = flown
    x = ok(port, "GET", "/v1/flight/extras")
    v = sc.session.result_values("flight")
    kinds = [e["kind"] for e in x["timeline"]["events"]]
    assert kinds[0] == "ignition" and {"rail_exit", "burnout", "apogee", "deployment", "landing"} <= set(kinds)
    ph = x["timeline"]["phases"]
    assert ph[0]["t0_s"] == 0.0 and all(a["t1_s"] == b["t0_s"] for a, b in zip(ph, ph[1:])) and ph[-1]["t1_s"] == x["timeline"]["t_end_s"]
    t = ok(port, "POST", "/v1/flight/track3d", {})
    top = next(e for e in t["events"] if e["kind"] == "apogee")
    assert abs(t["top_m"] - v["summary"]["apogee_agl_m"]) < 0.5 and abs(top["at"][2] - v["summary"]["apogee_agl_m"]) < 0.5
    k = ok(port, "POST", "/v1/flight/kml", {"title": "A <test> & more"})
    assert k["filename"].endswith(".kml") and "A &lt;test&gt; &amp; more" in k["text"]
    deg, alt = K.read_back_error(v, k["text"])
    assert deg <= 1e-8 and alt <= 1e-3
    assert "http" not in k["text"].replace(K.NS, "")


def test_simulation_table(flown):
    port, sc = flown
    rows = [{"id": "a", "name": "As it is", "changes": {}}, {"id": "b", "name": "=Windy", "changes": {"environment": {"wind": {"levels": [{"height_agl_m": 0, "speed_m_s": 8, "from_deg": 270}]}}}},
            {"id": "c", "name": "No such motor", "changes": {"flight": {"configuration": "nope"}}}]
    out = ok(port, "POST", "/v1/flight/simulations/rows", {"rows": rows})
    assert [r["status"] for r in out["rows"]] == ["not_run"] * 3
    assert req(port, "POST", "/v1/flight/simulations/rows", {"rows": [{"id": "x", "changes": {"design": {}}}]})[1]["code"] == "BAD_CHANGES"
    j = ok(port, "POST", "/v1/flight/simulations/run", {})
    assert wait_job(port, j["job_id"], 120)["state"] == "done"
    r = {x["id"]: x for x in ok(port, "GET", "/v1/flight/extras")["simulations"]["rows"]}
    assert [r[k]["status"] for k in "abc"] == ["up_to_date", "up_to_date", "aborted"] and r["c"]["result"]["error"]["code"] == "NO_CONFIGURATION"
    assert "nope" in r["c"]["result"]["error"]["message"] and "summary" not in r["c"]["result"]
    from rocketstudio.flight import simtable
    assert r["a"]["result"]["digest"] == simtable.digest(sc.session.result_values("flight"))
    assert r["b"]["result"]["summary"]["landing_distance_m"] != r["a"]["result"]["summary"]["landing_distance_m"]
    text = ok(port, "POST", "/v1/flight/simulations/csv", {})["text"]
    back = simtable.read_csv(text)
    assert back[0]["summary"]["apogee_agl_m"] == r["a"]["result"]["summary"]["apogee_agl_m"] and list(csv.reader(io.StringIO(text)))[2][0] == "'=Windy"
    c = ok(port, "POST", "/v1/flight/compare", {"items": [{"kind": "flight"}, {"kind": "row", "id": "a"}, {"kind": "row", "id": "b"}]})
    assert c["reference"] == "flight" and [d["id"] for d in c["differences"]] == ["row:a", "row:b"]
    assert c["curves"][1]["key_difference"]["apogee_agl_m"] == 0.0
    env = sc.session.inputs_of("environment")
    env["rail"] = {**(env.get("rail") or {}), "length_m": 3.3}
    ok(port, "POST", "/v1/flight/environment", {"inputs": env})
    assert [x["status"] for x in ok(port, "GET", "/v1/flight/extras")["simulations"]["rows"]] == ["outdated", "outdated", "outdated"]
    ok(port, "POST", "/v1/project/undo", {})
    assert [x["status"] for x in ok(port, "GET", "/v1/flight/extras")["simulations"]["rows"]] == ["up_to_date", "up_to_date", "aborted"]


def _upload(port, name, raw):
    uid = None
    for i in range(0, len(raw), 600_000):
        out = ok(port, "POST", "/v1/flight/logs/upload", {"name": name, "base64": base64.b64encode(raw[i:i + 600_000]).decode(), **({"upload_id": uid} if uid else {})})
        uid = out["upload_id"]
    return uid


def test_import_a_log_and_compare(flown):
    port, sc = flown
    v = sc.session.result_values("flight")
    s = v["series"]
    k = [i for i, t in enumerate(s["t"]) if s["vars"]["altitude"][i] is not None]
    text = "wann;hoch\n" + "\n".join(f"{s['t'][i] + 1.25:.4f};{s['vars']['altitude'][i]:.4f}".replace(".", ",") for i in k)
    uid = _upload(port, "mine.csv", text.encode())
    pv = ok(port, "POST", "/v1/flight/logs/preview", {"upload_id": uid, "name": "mine.csv"})
    assert pv["read"] is None and pv["problem"]["code"] == "NEEDS_MAPPING" and pv["table"]["delimiter"] == ";" and pv["table"]["decimal"] == ","
    mp = {"columns": [{"index": 0, "quantity": "time", "unit": "s"}, {"index": 1, "quantity": "height_m", "unit": "m"}]}
    pv = ok(port, "POST", "/v1/flight/logs/preview", {"upload_id": uid, "name": "mine.csv", "mapping": mp})
    assert abs(pv["read"]["summary"]["max_height_m"] - v["summary"]["apogee_agl_m"]) < 0.5
    log = ok(port, "POST", "/v1/flight/logs/import", {"upload_id": uid, "names": ["mine.csv"], "mappings": {"mine.csv": mp}})["log"]
    al = ok(port, "POST", "/v1/flight/compare/align", {"reference": {"kind": "flight"}, "log": log["id"]})
    assert abs(al["offset_s"] + 1.25) < 0.02
    c = ok(port, "POST", "/v1/flight/compare", {"items": [{"kind": "flight"}, {"kind": "log", "id": log["id"]}]})
    assert c["differences"][0]["vars"]["altitude"]["max_abs"] < 2.0
    ok(port, "POST", "/v1/flight/logs/offset", {"id": log["id"], "offset_s": 3.0})
    assert ok(port, "GET", "/v1/flight/extras")["logs"][0]["offset_s"] == 3.0
    assert ok(port, "POST", "/v1/flight/compare", {"items": [{"kind": "flight"}, {"kind": "log", "id": log["id"]}]})["differences"][0]["vars"]["altitude"]["max_abs"] > 20.0
    assert req(port, "POST", "/v1/flight/logs/offset", {"id": "nolog", "offset_s": 1.0})[0] == 404
    assert req(port, "POST", "/v1/flight/logs/offset", {"id": log["id"], "offset_s": "late"})[0] == 422
    ok(port, "POST", "/v1/flight/logs/remove", {"id": log["id"]})
    assert ok(port, "GET", "/v1/flight/extras")["logs"] == []


def test_import_a_tracker_track(flown):
    port, _ = flown
    pts = "".join(f'<trkpt lat="{39.5 + 0.0001 * min(i, 20):.6f}" lon="-98.5"><ele>1200</ele></trkpt>' for i in range(40))
    uid = _upload(port, "t.gpx", f'<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>{pts}</trkseg></trk></gpx>'.encode())
    assert ok(port, "POST", "/v1/flight/logs/preview", {"upload_id": uid, "name": "t.gpx"})["kind"] == "track"
    log = ok(port, "POST", "/v1/flight/logs/import", {"upload_id": uid, "names": ["t.gpx"]})["log"]
    assert abs(log["landing_m"][0]) < 0.1 and 200 < log["landing_m"][1] < 240
    ok(port, "POST", "/v1/flight/logs/remove", {"id": log["id"]})


def test_sensor_file(flown):
    port, sc = flown
    j = ok(port, "POST", "/v1/jobs", {"kind": "flight.avionics", "params": {"config": {"seed": 4, "accelerometer": {"rate_hz": 20}, "gyroscope": {"rate_hz": 20}, "barometer": {"rate_hz": 20}}}})
    job = wait_job(port, j["job_id"], 120)
    assert job["state"] == "done", job
    r = job["result"]
    text = Path(r["path"]).read_text(encoding="utf-8")
    assert r["path"].startswith(str(sc.export_dir)) and text.startswith(f"# {app_ref()['name']} avionics data: made from a simulated flight") and r["rows"] > 100
    assert {s["id"] for s in r["sensors"]} == {"accelerometer", "gyroscope", "barometer", "gnss"}


def test_what_makes_the_flight_out_of_date(flown):
    """The sensors of the export and the site's name change nothing in the flight; the air brakes do. The routes take the whole inputs, as the page sends them."""
    port, sc = flown

    def send(route, module, **part):
        now = sc.session.inputs_of(module) or {}
        ok(port, "POST", route, {"inputs": {**now, **{k: {**(now.get(k) or {}), **v} for k, v in part.items()}}})
    status = lambda: ok(port, "GET", "/v1/flight/extras")["status"]          # noqa: E731
    assert status() == "solved"
    send("/v1/flight/inputs", "flight", avionics={"seed": 9})
    assert sc.session.inputs_of("flight")["avionics"]["seed"] == 9 and status() == "solved"
    send("/v1/flight/environment", "environment", site={"name": "Another name"})
    site = sc.session.inputs_of("environment")["site"]
    assert site["name"] == "Another name" and site["latitude_deg"] == SITE["latitude_deg"] and status() == "solved"
    send("/v1/flight/inputs", "flight", air_brakes={"enabled": True, "cd_full": 1.2})
    assert status() == "stale"
    ok(port, "POST", "/v1/project/undo", {})
    assert status() == "solved"


def test_a_staged_flight_through_the_routes(up):
    """FLT-05, SH-09: the three-stage example opened, flown and shown by the same routes the pages use."""
    port, sc = up
    assert ok(port, "POST", "/v1/examples/open", {"id": "three-stage-model"})["example"] == "three-stage-model"
    assert ok(port, "GET", "/v1/flight/extras")["status"] != "solved"
    job = _solve(port)
    assert job["state"] == "done", job
    v, x = sc.session.result_values("flight"), ok(port, "GET", "/v1/flight/extras")
    assert x["status"] == "solved" and len(v["staging"]["burns"]) == 3 and len(v["staging"]["parts"]) == 2
    kinds = [e["kind"] for e in x["timeline"]["events"]]
    assert kinds.count("ignition") == 3 and kinds.count("separation") == 2 and kinds[-1] == "landing"
    ts = [e["t_s"] for e in x["timeline"]["events"]]
    assert ts == sorted(ts)
    parts = v["staging"]["parts"]                                          # every dropped stage is followed down to the ground
    assert all(p["landing"] and p["landing"]["t_s"] > 0 for p in parts)
    k = ok(port, "POST", "/v1/flight/kml", {"title": "Three stages"})["text"]
    assert all(p["name"] in k for p in parts)


def test_formula_check_and_unknown_routes(up):
    port, _ = up
    assert ok(port, "POST", "/v1/flight/airbrakes/check", {"expression": "(apogee - 500*m) / (100*m)"})["ok"]
    assert not ok(port, "POST", "/v1/flight/airbrakes/check", {"expression": "(apogee - 500 m) / 100 m"})["ok"]
    assert not ok(port, "POST", "/v1/flight/airbrakes/check", {"expression": "altitude"})["ok"]
    assert not ok(port, "POST", "/v1/flight/airbrakes/check", {"expression": "__import__('os')"})["ok"]
    assert req(port, "GET", "/v1/flight/kml")[0] == 405 and req(port, "POST", "/v1/flight/kml", {})[0] == 409
    assert req(port, "GET", "/v1/flight/nothing")[0] == 404
