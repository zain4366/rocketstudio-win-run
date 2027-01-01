"""FLT-02 downloads (T23): the readers, the plans, the refusals before any request, the cache and the conversion. No network: generated files in
the sources' own formats (rocketstudio.weather.fixture). Real files against independent readers: run_T23, verify_T23 W1 and W2."""

from __future__ import annotations

import math
import struct
from datetime import datetime, timezone

import numpy as np
import pytest

from rocketstudio.flight import environment
from rocketstudio.net import BUTTONS, Client, NetError, OnlineSettings, grant_for_button, read_log
from rocketstudio.net.fixture import FixtureTransport
from rocketstudio.weather import WeatherError, cache, cdf, fixture, geotiff, grib2, grids, profile, sources

NOW = datetime(2026, 6, 21, 12, 0, tzinfo=timezone.utc)
SITE = {"latitude_deg": 32.99, "longitude_deg": -106.97, "elevation_m": 1400.0, "valid_utc": "2026-06-20T15:10"}
WEATHER = ("weather.hrrr", "weather.gfs", "weather.era5", "weather.sounding")


def client(tmp_path, button):
    s = OnlineSettings(tmp_path)
    s.set_enabled(True)
    return Client(grant_for_button(button, s), transport=FixtureTransport(motors=1), min_gap_s=0.0)


def got(tmp_path, button, **kw):
    c = client(tmp_path, button)
    return sources.fetch(sources.prepare(button, {**SITE, **kw}, NOW), c), c


@pytest.mark.parametrize("button", WEATHER)
def test_every_button_gives_a_profile_that_becomes_valid_inputs(tmp_path, button):
    p, c = got(tmp_path, button)
    assert p["hosts"] == [BUTTONS[button]["hosts"][0]] and p["requests"] == len(c.requests)
    assert p["valid_utc"] == ("2026-06-20T12:00" if button == "weather.sounding" else "2026-06-20T15:00")
    lv = next(r for r in p["levels"] if r["hpa"] == 500.0)
    w = fixture.truth(500)
    assert lv["z_gpm"] == pytest.approx(w["HGT"], abs=0.02) and lv["t_k"] == pytest.approx(w["TMP"], abs=0.005)
    if button in ("weather.gfs", "weather.era5"):
        assert (lv["u_m_s"], lv["v_m_s"]) == (pytest.approx(w["UGRD"], abs=0.005), pytest.approx(w["VGRD"], abs=0.005))
    if button == "weather.hrrr":                                           # the same speed, turned from the grid's axes to East and North
        a = math.sin(math.radians(38.5)) * math.radians(p["grid"]["lon"] + 97.5)
        assert lv["u_m_s"] == pytest.approx(math.cos(a) * w["UGRD"] + math.sin(a) * w["VGRD"], abs=0.005)
        assert math.hypot(lv["u_m_s"], lv["v_m_s"]) == pytest.approx(math.hypot(w["UGRD"], w["VGRD"]), abs=0.005)
        assert p["grid"]["distance_m"] < 2200.0
    i = profile.to_inputs(p, 1400.0)
    v = environment.resolve({"atmosphere": i["atmosphere"], "wind": i["wind"], "site": {"elevation_m": 1400.0}})
    assert len(v["wind"]["levels"]) >= 5 and len(v["atmosphere"]["source"]) <= 200 and p["valid_utc"] in v["atmosphere"]["source"]
    z = profile.geometric(lv["z_gpm"])
    T, P = environment.profile_of(v).at(z)[:2]
    assert T == pytest.approx(lv["t_k"], abs=1e-9) and P == pytest.approx(50000.0, rel=1e-9)
    if lv["u_m_s"] is not None:
        assert environment.profile_of(v).wind(z) == (pytest.approx(lv["u_m_s"], abs=1e-9), pytest.approx(lv["v_m_s"], abs=1e-9))


class FirstAddressGone(FixtureTransport):
    """The sounding service's first address sends callers to another one (`to`), or does not answer (None); every address asked is kept."""

    def __init__(self, to):
        super().__init__(motors=1)
        self.to, self.asked = to, []

    def request(self, method, url, headers, data, timeout, limit):
        self.asked.append(url.split("/")[2])
        if self.asked[-1] != "mesonet.agron.iastate.edu":
            return super().request(method, url, headers, data, timeout, limit)
        if self.to is None:
            raise TimeoutError("no answer")
        return 200, {}, b"{}", url.replace("mesonet.agron.iastate.edu", self.to)


@pytest.mark.parametrize("to, asks", [("iem.weather.im", 1), ("example.com", 1), (None, 3)])
def test_a_sounding_comes_from_the_second_address_when_the_first_is_gone(tmp_path, to, asks):
    """Wherever the first address sends its callers, the app goes only to the second address of its own list."""
    s = OnlineSettings(tmp_path)
    s.set_enabled(True)
    t = FirstAddressGone(to)
    p = sources.fetch(sources.prepare("weather.sounding", SITE, NOW), Client(grant_for_button("weather.sounding", s), transport=t, min_gap_s=0.0, backoff_s=(0.0,)))
    assert t.asked[:asks] == ["mesonet.agron.iastate.edu"] * asks and set(t.asked[asks:]) == {"iem.weather.im"}
    assert len(p["levels"]) >= 5 and p["file"].startswith("https://iem.weather.im/") and p["hosts"] == sorted(BUTTONS["weather.sounding"]["hosts"])


def test_other_faults_of_the_first_address_do_not_lead_to_the_second(tmp_path):
    class Gone(FirstAddressGone):
        def request(self, method, url, headers, data, timeout, limit):
            self.asked.append(url.split("/")[2])
            return 404, {}, b"", url
    s = OnlineSettings(tmp_path)
    s.set_enabled(True)
    t = Gone(None)
    with pytest.raises((NetError, WeatherError)):
        sources.fetch(sources.prepare("weather.sounding", SITE, NOW), Client(grant_for_button("weather.sounding", s), transport=t, min_gap_s=0.0))
    assert set(t.asked) == {"mesonet.agron.iastate.edu"}


def test_a_site_outside_hrrr_is_refused_before_a_grant_or_a_request(tmp_path):
    for lat, lon in ((51.5, -0.1), (64.1, -150.0), (19.6, -155.5), (-33.0, -70.0), (90.0, 0.0), (-90.0, 0.0)):
        with pytest.raises(WeatherError) as e:
            sources.prepare("weather.hrrr", {**SITE, "latitude_deg": lat, "longitude_deg": lon}, NOW)
        assert e.value.code == "OUTSIDE_HRRR_DOMAIN" and "GFS" in e.value.fix
    assert read_log(OnlineSettings(tmp_path))["requests"] == 0


@pytest.mark.parametrize("button, change, code", [
    ("weather.hrrr", {"latitude_deg": None}, "NO_SITE"), ("weather.gfs", {"longitude_deg": 400.0}, "BAD_VALUE"), ("weather.gfs", {"valid_utc": "tomorrow"}, "BAD_TIME"),
    ("weather.hrrr", {"valid_utc": "2026-06-25T12:00"}, "TOO_FAR_AHEAD"), ("weather.gfs", {"valid_utc": "2026-07-25T12:00"}, "TOO_FAR_AHEAD"),
    ("weather.hrrr", {"valid_utc": "2010-06-25T12:00"}, "TOO_EARLY"), ("weather.era5", {"valid_utc": "2026-06-25T12:00"}, "IN_THE_FUTURE"),
    ("weather.era5", {"valid_utc": None}, "NO_DATE"), ("weather.era5", {"valid_utc": "1935-06-25T12:00"}, "TOO_EARLY"), ("weather.sounding", {"valid_utc": "2026-06-25T12:00"}, "IN_THE_FUTURE"),
    ("weather.sounding", {"station": "../x"}, "BAD_STATION"), ("weather.gfs", {"top_m": True}, "BAD_VALUE"), ("nope", {}, "UNKNOWN_BUTTON")])
def test_refusals_before_the_network(button, change, code):
    with pytest.raises(WeatherError) as e:
        sources.prepare(button, {**SITE, **change}, NOW)
    assert e.value.code == code


def test_runs_past_present_and_future():
    p = lambda b, t: [(r.strftime("%dT%H"), f) for r, f in sources.prepare(b, {**SITE, "valid_utc": t}, NOW)["runs"]]
    assert p("weather.hrrr", "2026-06-20T15:10")[0] == ("20T15", 0) and p("weather.gfs", "2026-06-20T15:10")[0] == ("20T12", 3)
    assert p("weather.hrrr", "2026-06-21T18:00")[0] == ("21T10", 8)         # the 11 and 12 UTC runs are not out yet
    assert p("weather.hrrr", "2026-06-22T20:00")[0] == ("21T06", 38)        # only the 6-hourly runs reach that far
    assert p("weather.gfs", "2026-06-24T18:00")[0] == ("21T06", 84)


def test_an_unpublished_run_falls_back_and_none_at_all_is_said(tmp_path):
    class Late(FixtureTransport):
        def request(self, method, url, headers, data, timeout, max_bytes):
            if any(x in url for x in self.missing):
                return 404, {}, b"", url
            return super().request(method, url, headers, data, timeout, max_bytes)
    s = OnlineSettings(tmp_path)
    s.set_enabled(True)
    tr = Late(motors=1)
    tr.missing = ("t15z",)
    p = sources.fetch(sources.prepare("weather.hrrr", SITE, NOW), Client(grant_for_button("weather.hrrr", s), transport=tr, min_gap_s=0.0))
    assert (p["run_utc"], p["forecast_h"], p["valid_utc"]) == ("2026-06-20T14:00", 1, "2026-06-20T15:00")
    tr.missing = ("grib2", "pgrb2", ".nc", "raob.py", ".tif")
    for b, code in (("weather.hrrr", "NOT_PUBLISHED"), ("weather.gfs", "NOT_PUBLISHED"), ("weather.era5", "NOT_PUBLISHED"), ("terrain.dem", "NO_TILE")):
        with pytest.raises(WeatherError) as e:
            sources.fetch(sources.prepare(b, SITE, NOW), Client(grant_for_button(b, s), transport=tr, min_gap_s=0.0))
        assert e.value.code == code


def test_a_server_that_ignores_the_range_is_an_error(tmp_path):
    c = client(tmp_path, "weather.gfs")
    c.transport = type("Whole", (), {"request": lambda self, m, u, h, d, t, n: (200, {}, b"x" * 100, u)})()
    with pytest.raises(NetError) as e:
        c.get("https://noaa-gfs-bdp-pds.s3.amazonaws.com/x", 0, 9)
    assert e.value.code == "BAD_RESPONSE"
    with pytest.raises(NetError) as e:
        c.get("https://noaa-hrrr-bdp-pds.s3.amazonaws.com/x", 0, 9)
    assert e.value.code == "HOST_NOT_ALLOWED"


def test_terrain_and_cache(tmp_path):
    t, _ = got(tmp_path, "terrain.dem")
    ca = cache.Cache(tmp_path)
    row, col = round((33.0 - 32.99) * 64 - 0.5), round((-106.97 + 107.0) * 64 - 0.5)
    assert t["elevation_m"] == pytest.approx(1000.0 + row + col / 100.0, abs=1e-3)
    d = ca.store(t)
    assert "_raw" not in d and ca.load(d["id"])["elevation_m"] == t["elevation_m"]
    assert ca.elevation(32.5, -106.5) == pytest.approx(1000.0 + round(0.5 * 64 - 0.5) + round(0.5 * 64 - 0.5) / 100.0, abs=1.02) and ca.elevation(10.0, 10.0) is None
    p, _ = got(tmp_path, "weather.gfs")
    e = ca.store(p)
    assert {x["id"] for x in ca.entries()} == {d["id"], e["id"]}
    f = tmp_path / "cache" / "weather" / f"{e['id']}.json"
    f.write_text(f.read_text().replace("280", "281", 1).replace("50", "51", 1))
    with pytest.raises(WeatherError) as x:
        ca.load(e["id"])
    assert x.value.code == "DAMAGED" and any("error" in r for r in ca.entries())
    for bad in ("../x", "gfs_../../x", None, "gfs_nothing"):
        with pytest.raises(WeatherError):
            ca.load(bad)
    ca.remove(d["id"])
    assert ca.remove() == 3 and ca.entries() == []


def test_level_choice():
    lv = sources.choose_levels(list(range(1000, 25, -25)), 860.0, 10000.0)
    assert lv[0] == 850 and lv[1] == 825 and all(a > b for a, b in zip(lv, lv[1:])) and lv[-1] <= 265 and lv[-2] > 264 and len(lv) <= 18


def _complex_record(x: np.ndarray, order: int) -> bytes:
    """A 5.3 record written here from the WMO's rules, groups of 7, so that the reader is tested away from the sources' own files."""
    d = np.diff(x, n=order)
    least = int(d.min())
    v = np.concatenate([np.zeros(order, dtype=np.int64), d - least])
    groups = [v[i:i + 7] for i in range(0, len(v), 7)]
    refs = [int(g.min()) for g in groups]
    widths = [int((g - r).max()).bit_length() for g, r in zip(groups, refs)]
    bits = max(1, max(refs).bit_length())
    pack = lambda vals, ws: int("1" + "".join(f"{a:0{w}b}" if w else "" for a, w in zip(vals, ws)).ljust(-(-sum(ws) // 8) * 8, "0"), 2).to_bytes(1 + -(-sum(ws) // 8), "big")[1:]
    sm = lambda a: ((1 << 31) | -a if a < 0 else a).to_bytes(4, "big")
    s7 = b"".join(sm(int(a)) for a in x[:order]) + sm(least) + pack(refs, [bits] * len(refs)) + pack(widths, [5] * len(refs)) + pack([0] * len(refs), [1] * len(refs)) \
        + pack([int(a) for g, r in zip(groups, refs) for a in g - r], [w for g, w in zip(groups, widths) for _ in g])
    s5 = len(x).to_bytes(4, "big") + (3).to_bytes(2, "big") + struct.pack(">f", 5.0) + b"\x80\x01" + b"\x00\x01" + bytes([bits, 0, 1, 0]) + b"\xff" * 8 + len(refs).to_bytes(4, "big") \
        + bytes([0, 5]) + (7).to_bytes(4, "big") + b"\x01" + len(groups[-1]).to_bytes(4, "big") + bytes([1, order, 4])
    return b"\x00" * 4 + b"\x05" + s5, s7


@pytest.mark.parametrize("order", [1, 2])
def test_complex_packing_with_differencing(order):
    x = (1000 * np.sin(np.arange(500) / 9.0) + np.random.default_rng(1).integers(-9, 9, 500)).astype(np.int64)
    s5, s7 = _complex_record(x, order)
    want = (5.0 + x * 0.5) / 10.0
    s7 = b"\x00" * 5 + s7
    assert np.allclose(grib2._unpack(s5, b"\x00" * 5 + b"\xff", s7, 500, 500), want, rtol=0, atol=1e-12)
    for i in (0, 1, 2, 6, 7, 250, 499):
        assert grib2._unpack(s5, b"\x00" * 5 + b"\xff", s7, 500, i + 1)[i] == pytest.approx(want[i], abs=1e-12)


def test_damaged_files_end_in_a_weather_error():
    run = datetime(2026, 6, 20, 12)
    rec = fixture.grib("TMP", (100, 50000.0), 260.0, run, 0, True)
    tif = fixture.dem_file("Copernicus_DSM_COG_10_N32_00_W107_00_DEM")
    nc = fixture.era5_part("temperature", 500, datetime(2026, 6, 20), 0, 20479)
    rng = np.random.default_rng(5)
    for k in range(1500):
        for raw, read in ((rec, lambda b: [f.value(5) for f in grib2.fields(b)]), (nc, lambda b: cdf.header(b)), (tif, lambda b: geotiff.decode(h := geotiff.header(b), b[h.tiles[0][0]:]))):
            b = bytearray(raw[: rng.integers(1, len(raw) + 1)] if k % 2 else raw)
            for _ in range(rng.integers(1, 6)):
                b[rng.integers(min(len(b), 1200))] = rng.integers(256)
            try:
                with np.errstate(all="ignore"):
                    read(bytes(b))
            except WeatherError:
                pass


def test_nearest_grid_point_round_trip():
    g = sources.HRRR_GRID
    for lat, lon in ((32.99, -106.97), (47.0, -69.0), (25.0, -81.0), (45.0, -123.0)):
        p = grids.nearest(g, lat, lon)
        q = grids.nearest(g, p["lat"], p["lon"])
        assert q["index"] == p["index"] and q["lat"] == pytest.approx(p["lat"], abs=1e-9)
    g = {"kind": "latlon", "nx": 1440, "ny": 721, "lat1": 90.0, "lon1": 0.0, "dx": 0.25, "dy": 0.25, "scan": 0}
    assert grids.nearest(g, 0.0, 359.9)["i"] == 0 and grids.nearest(g, -90.0, -0.2)["j"] == 720


def test_get_keeps_one_connection_and_refuses_redirects_and_short_answers(monkeypatch):
    """The real transport's GET against a scripted connection (no socket is opened)."""
    from rocketstudio.net import transport

    made = []

    class Resp:
        def __init__(self, status, body, headers, close=False):
            self.status, self._b, self.headers, self.will_close = status, body, headers, close

        def read(self, n):
            return self._b[:n]

        def isclosed(self):
            return True

    class Conn:
        script: list = []
        debuglevel = 0

        def __init__(self, host, port, timeout, context):
            self.host, self.sent, self.closed = host, [], False
            made.append(self)

        def request(self, method, target, headers):
            assert "Connection" not in headers
            self.sent.append(target)

        def getresponse(self):
            x = Conn.script.pop(0)
            if isinstance(x, Exception):
                raise x
            return x

        def close(self):
            self.closed = True

    monkeypatch.setattr(transport.http.client, "HTTPSConnection", Conn)
    monkeypatch.setattr(transport, "_proxy", lambda h: False)
    t = transport.UrllibTransport()
    ask = lambda url="https://a.example/x?y=1", n=100: t.request("GET", url, {"User-Agent": "t"}, None, 5.0, n)
    ok = lambda b=b"abc", **h: Resp(206, b, h)
    Conn.script = [ok(), ok(), ConnectionResetError(), ok(), ok()]
    ask(), ask()
    assert len(made) == 1 and made[0].sent == ["/x?y=1"] * 2
    ask()                                                                   # the server had closed the idle connection: opened again, once
    assert len(made) == 2 and made[0].closed
    ask("https://b.example/")
    assert len(made) == 3 and made[1].closed and made[2].host == "b.example"
    Conn.script = [Resp(302, b"", {"Location": "https://c.example"}), ok(b"abc", **{"Content-Length": "9"}), ok(b"x" * 11), ConnectionResetError()]
    with pytest.raises(NetError) as e:
        ask()
    assert e.value.code == "REDIRECT_REFUSED"
    with pytest.raises(ConnectionError):
        ask()
    with pytest.raises(NetError) as e:
        ask(n=10)
    assert e.value.code == "RESPONSE_TOO_LARGE"
    with pytest.raises(ConnectionResetError):
        ask()
