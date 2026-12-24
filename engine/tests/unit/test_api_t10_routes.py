"""T10 sidecar routes and job kinds (UI_SPEC 5.8, SET-06; T9 carry-overs): the library views, the
Download button route as the only grant (refused while Online data is OFF), upload + import and
re-index as cancellable jobs that store nothing when cancelled, "Use in flight" into the project's
motor configurations, the project's own solved motor in the library."""

import base64
import json
import time
from pathlib import Path

import pytest

from t6_helpers import req, start, stop
from t7_helpers import DownEngines, wait_job

ROOT = Path(__file__).resolve().parents[3]
GEN = ROOT / "data" / "motors" / "generic"


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    monkeypatch.setenv("ROCKETSTUDIO_NET_FIXTURE", "seed=5,motors=40")
    httpd, sc, eng = start(tmp_path, engines=DownEngines())
    req(httpd.server_port, "POST", "/v1/project/new", {"name": "t10"})
    yield httpd.server_port, sc, tmp_path
    stop(httpd)


def files(n, tag=""):
    data = (GEN / "generic-h.eng").read_bytes()
    return [{"name": f"m{i}.eng", "base64": base64.b64encode(data + f"; {tag}{i}\n".encode()).decode()} for i in range(n)]


def upload(port, n, tag=""):
    """In chunks of 200 files (each request stays under the sidecar's 1 MB body limit)."""
    uid = None
    fs = files(n, tag)
    for k in range(0, n, 200):
        st, body = req(port, "POST", "/v1/motors/upload", {"files": fs[k:k + 200], **({"upload_id": uid} if uid else {})})
        assert st == 200, body
        uid = body["upload_id"]
    return uid


def test_query_record_compare(up):
    port, sc, _ = up
    st, q = req(port, "POST", "/v1/motors/query", {"filters": {}})
    assert st == 200 and q["total"] == 3 and {r["class"] for r in q["records"]} == {"H", "J", "M"}
    assert all(r["badge"] == "ESTIMATE" and "generic - not a real product" in r["labels"] for r in q["records"])
    st, rec = req(port, "POST", "/v1/motors/record", {"key": "generic:generic-j"})
    assert st == 200 and rec["inspector"]["licence"] == "app" and rec["table"]["rows"] == rec["points"]
    st, cmp_ = req(port, "POST", "/v1/motors/compare", {"keys": [r["key"] for r in q["records"]]})
    assert st == 200 and len(cmp_["series"]) == 3
    st, err = req(port, "POST", "/v1/motors/compare", {"keys": ["generic:generic-j"] * 7})
    assert st == 409 and err["code"] == "TOO_MANY"
    assert req(port, "POST", "/v1/motors/record", {"key": "nope"})[0] == 404


def test_download_refused_while_off_then_runs_from_the_button(up):
    port, sc, tmp = up
    st, s = req(port, "GET", "/v1/online/status")
    assert st == 200 and s["enabled"] is False and s["net_log"]["requests"] == 0
    st, err = req(port, "POST", "/v1/online/download", {"button": "thrustcurve.download"})
    assert st == 409 and err["code"] == "ONLINE_OFF"
    assert req(port, "POST", "/v1/jobs", {"kind": "thrustcurve.download", "params": {}})[0] == 400      # not a generic job
    st, s = req(port, "PUT", "/v1/online/settings", {"enabled": True})
    assert st == 200 and s["enabled"] is True
    st, err = req(port, "POST", "/v1/online/download", {"button": "weather"})
    assert st == 400 and err["code"] == "UNKNOWN_BUTTON"
    st, j = req(port, "POST", "/v1/online/download", {"button": "thrustcurve.download"})
    assert st == 202 and j["origin"] == "button:thrustcurve.download"
    job = wait_job(port, j["job_id"], 60)
    assert job["state"] == "done", job
    st, s = req(port, "GET", "/v1/online/status")
    tc = s["sources"]["thrustcurve"]
    assert tc["files"] > 40 and set(tc["licence_counts"]) == {"PD", "free", "other", "unknown"}
    assert s["net_log"]["hosts"] == ["www.thrustcurve.org"] and s["last_download"]["state"] == "done"
    st, q = req(port, "POST", "/v1/motors/query", {"filters": {"origins": ["thrustcurve"]}})
    st, rec = req(port, "POST", "/v1/motors/record", {"key": q["records"][0]["key"]})
    ins = rec["inspector"]
    assert ins["licence"] in ("PD", "free", "other", "unknown") and ins["data_source"] in ("cert", "mfr", "user") and ins["info_url"]
    req(port, "PUT", "/v1/online/settings", {"enabled": False})
    st, c = req(port, "POST", "/v1/online/clear-cache", {"source": "thrustcurve"})
    assert st == 200 and c["status"]["sources"]["thrustcurve"]["files"] == 0


def test_import_job_and_cancel_store_nothing(up):
    port, sc, tmp = up
    uid = upload(port, 400)
    st, j = req(port, "POST", "/v1/motors/import", {"upload_id": uid})
    assert st == 202
    assert wait_job(port, j["job_id"])["result"]["added"] == 400
    from rocketstudio.api import t10
    lib = t10.state(sc).library
    before = lib.state_hash()
    for kind in ("import", "reindex"):
        uid = None
        if kind == "import":
            uid = upload(port, 600, "c")
            st, j = req(port, "POST", "/v1/motors/import", {"upload_id": uid})
        else:
            st, j = req(port, "POST", "/v1/motors/reindex", {})
        assert st == 202
        time.sleep(0.02)
        t0 = time.perf_counter()
        assert req(port, "DELETE", f"/v1/jobs/{j['job_id']}")[0] == 200
        job = wait_job(port, j["job_id"])
        dt = time.perf_counter() - t0
        assert job["state"] == "cancelled" and dt < 0.5             # the 200 ms gate is measured on the laptop
        assert lib.state_hash() == before and lib.staging_left() == 0


def test_use_in_flight_and_configs(up):
    port, sc, _ = up
    st, out = req(port, "POST", "/v1/motors/use", {"key": "generic:generic-j"})
    assert st == 200 and out["used"]["key"] == "generic:generic-j"
    inp = out["inputs"]
    assert inp["active"] == "default" and inp["configurations"][0]["stages"][0]["mounts"][0]["motor"] == "generic:generic-j"
    assert inp["motors"]["generic:generic-j"]["origin"] == "generic"
    bad = json.loads(json.dumps(inp))
    bad["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = -1
    st, err = req(port, "POST", "/v1/motors/configs", {"inputs": bad})
    assert st == 422 and "ejection_delay" in err["field"]
    good = json.loads(json.dumps(inp))
    good["configurations"][0]["stages"][0]["mounts"][0].update(count=2, ejection_delay="plugged")
    st, out = req(port, "POST", "/v1/motors/configs", {"inputs": good})
    assert st == 200 and out["inputs"]["configurations"][0]["stages"][0]["mounts"][0]["count"] == 2
    st, s = req(port, "GET", "/v1/project/status")
    assert s["modules"]["motor_library"]["status"] == "unsolved"
    st, j = req(port, "POST", "/v1/project/solve", {"module": "motor_library"})
    assert st == 202
    job = wait_job(port, j["job_id"], 60)
    st, cfg = req(port, "GET", "/v1/motors/configs")
    assert job["state"] == "done" and cfg["status"] == "solved", (job, cfg)
    assert cfg["values"]["configurations"][0]["stages"][0]["mounts"][0]["count"] == 2


def test_status_names_the_tour_kind(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    monkeypatch.setenv("ROCKETSTUDIO_TOUR_KIND", "download")
    httpd, sc, _ = start(tmp_path, engines=DownEngines(), tour_path=tmp_path / "tour.json")
    try:
        st, s = req(httpd.server_port, "GET", "/v1/status")
        assert s["tour_kind"] == "download"
    finally:
        stop(httpd)
