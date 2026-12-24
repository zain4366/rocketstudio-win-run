"""Generated fixtures in the shape of the ThrustCurve.org API v1 (ADR-010 decision 6): synthetic
motors made here, labelled "generated fixture, not ThrustCurve data" in every file. Used by the unit
tests, the fuzz seeds, the engine stage of run_T10 (no network) and the development sidecar
(ROCKETSTUDIO_NET_FIXTURE); never by the installed app (transport.default_transport refuses it).

Behaviour copied from the live API (checked 2026-11-14, ADR-010 amendment 1): the search criteria
hasDataFiles and dataUpdatedSince match nothing whatever their value; some motors list dataFiles 0
and have no file; download results carry relative infoUrl/dataUrl links.

ROCKETSTUDIO_NET_FIXTURE: "1" or "seed=7,motors=120,latency=0.3,fail=503:2" (fail: answer the first
request(s) with that status and Retry-After seconds, for the retry test).
"""

from __future__ import annotations

import base64
import json
import random
from typing import Any
from urllib.parse import parse_qsl, urlsplit

HOST = "www.thrustcurve.org"
LABEL = "generated fixture, not ThrustCurve data"
CLASSES = "ABCDEFGHIJKLM"
DIAMETERS = (13, 18, 24, 29, 38, 54, 75, 98)
LICENCES = ("PD", "free", "other", None)
SOURCES = ("cert", "mfr", "user")


def _curve(rng: random.Random, it: float, tb: float, shape: int) -> list[list[float]]:
    n = rng.randint(12, 36)
    ts = [tb * (k + 1) / n for k in range(n)]
    prof = []
    for t in ts:
        x = t / tb
        if shape == 0:      # regressive with an ignition spike
            y = 1.4 - 0.6 * x + (0.5 if x < 0.08 else 0.0)
        elif shape == 1:    # progressive
            y = 0.7 + 0.6 * x
        else:               # neutral with a rise
            y = min(1.0, x / 0.1)
        if x > 0.9:
            y *= max(0.0, (1.0 - x) / 0.1)
        prof.append(max(y, 0.0))
    prof[-1] = 0.0
    tt, ff = [0.0] + ts, [0.0] + prof
    area = sum(0.5 * (ff[i] + ff[i + 1]) * (tt[i + 1] - tt[i]) for i in range(n))
    k = it / area
    return [[round(t, 4), round(f * k, 3)] for t, f in zip(ts, prof)]


def _impulse(points: list[list[float]]) -> float:
    pts = ([[0.0, 0.0]] if points[0][0] > 0 else []) + points
    return sum(0.5 * (pts[i][1] + pts[i + 1][1]) * (pts[i + 1][0] - pts[i][0]) for i in range(len(pts) - 1))


def eng_text(m: dict, points: list[list[float]]) -> str:
    lines = [f"; {m['designation']} {LABEL}", f"; seed motor {m['motorId']}",
             "{} {} {} {} {:.4f} {:.4f} {}".format(m["designation"], m["diameter"], m["length"], m["delays"].replace(",", "-") or "P",
                                                   m["propWeightG"] / 1000.0, m["totalWeightG"] / 1000.0, m["manufacturerAbbrev"])]
    lines += [f"   {t:.4f} {f:.3f}" for t, f in points]
    return "\n".join(lines) + "\n;\n"


def rse_text(m: dict, points: list[list[float]]) -> str:
    it = _impulse(points)
    rows = [f'<eng-data t="0.0" f="0.0" m="{m["propWeightG"]:.2f}" cg="{m["length"] / 2:.1f}"/>']
    for t, f in points:
        frac = max(0.0, 1.0 - t / points[-1][0])
        rows.append(f'<eng-data t="{t:.4f}" f="{f:.3f}" m="{m["propWeightG"] * frac:.2f}" cg="{m["length"] / 2:.1f}"/>')
    return ('<engine-database><engine-list><engine mfg="{mfg}" code="{code}" Type="{typ}" dia="{dia}" len="{len_}" initWt="{iw:.2f}" '
            'propWt="{pw:.2f}" delays="{dl}" Itot="{it:.3f}" avgThrust="{avg:.3f}" peakThrust="{pk:.3f}" burn-time="{tb:.4f}">'
            "<comments>{label}</comments><data>{rows}</data></engine></engine-list></engine-database>\n").format(
        mfg=m["manufacturer"], code=m["designation"], typ=m["type"], dia=m["diameter"], len_=m["length"], iw=m["totalWeightG"],
        pw=m["propWeightG"], dl=m["delays"], it=it, avg=it / points[-1][0], pk=max(f for _, f in points), tb=points[-1][0],
        label=LABEL, rows="".join(rows))


def make_motors(seed: int = 7, n: int = 120) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        cls = CLASSES[i % len(CLASSES)]
        hi = 2.5 * 2 ** CLASSES.index(cls)
        it = hi * rng.uniform(0.55, 0.98)
        tb = rng.uniform(0.6, 4.0) if cls > "C" else rng.uniform(0.3, 1.2)
        avg = it / tb
        dia = DIAMETERS[min(len(DIAMETERS) - 1, CLASSES.index(cls) // 2)]
        pts = _curve(rng, it, tb, i % 3)
        prop = it / 9.81 / rng.uniform(140, 210) * 1000.0
        mid = f"{0x5f000000 + i:08x}" + f"{seed:016x}"
        m = {"motorId": mid, "manufacturer": "Fixture Motors", "manufacturerAbbrev": "FX", "designation": f"{cls}{avg:.0f}FX{i}",
             "commonName": f"{cls}{avg:.0f}", "impulseClass": cls, "certOrg": "None", "diameter": dia, "length": round(60 + it ** 0.5 * 9, 1),
             "type": ("SU", "reload", "hybrid")[i % 3], "avgThrustN": round(avg * rng.uniform(0.95, 1.05), 1),
             "maxThrustN": round(max(f for _, f in pts), 1), "totImpulseNs": round(it * rng.uniform(0.93, 1.07), 1),
             "burnTimeS": round(tb, 2), "dataFiles": 2 if i % 2 == 0 else 1, "infoUrl": f"https://{HOST}/motors/FX/{cls}{i}/",
             "totalWeightG": round(prop * 1.8, 1), "propWeightG": round(prop, 1), "delays": "4,6,8" if i % 4 else "P",
             "delayAdjustable": i % 5 == 0, "caseInfo": "", "propInfo": ("White", "Blue Thunder", "Black", "Redline")[i % 4],
             "sparky": i % 7 == 0, "updatedOn": "2026-01-01", "availability": "regular"}
        files = [{"format": "RASP", "points": pts}]
        if i % 2 == 0:
            files.append({"format": "RockSim", "points": pts})
        if i % 9 == 8:                     # listed without a data file, as some real motors are
            files = []
            m["dataFiles"] = 0
        m["_files"] = files
        out.append(m)
    return out


class FixtureTransport:
    name = "fixture"

    def __init__(self, seed: int = 7, motors: int = 120, latency: float = 0.0, fail: tuple[int, float, int] | None = None,
                 redirect_to: str | None = None, sleep=None):
        import time
        self.motors = make_motors(seed, motors)
        self.by_id = {m["motorId"]: m for m in self.motors}
        self.latency = latency
        self.fail = list(fail) if fail else None          # [status, retry_after_s, times]
        self.redirect_to = redirect_to
        self.calls: list[dict[str, Any]] = []
        self._sleep = sleep or time.sleep

    @classmethod
    def from_env(cls, spec: str) -> "FixtureTransport":
        kw: dict[str, Any] = {}
        for part in str(spec).split(","):
            if "=" not in part:
                continue
            k, v = (x.strip() for x in part.split("=", 1))
            if k in ("seed", "motors"):
                kw[k] = int(v)
            elif k == "latency":
                kw[k] = float(v)
            elif k == "fail":
                st, ra = v.split(":")
                kw[k] = (int(st), float(ra), 1)
        return cls(**kw)

    def request(self, method: str, url: str, headers: dict, data: bytes, timeout: float, max_bytes: int):
        if self.latency:
            self._sleep(self.latency)
        if method == "GET":                               # T23: weather and terrain, generated files in the sources' own formats
            from ..weather.fixture import answer
            u = urlsplit(url)
            self.calls.append({"path": u.path, "body": {}, "headers": dict(headers)})
            return (*answer(u.path, dict(parse_qsl(u.query)), headers), url)
        body = json.loads(data.decode("utf-8")) if data else {}
        path = urlsplit(url).path
        self.calls.append({"path": path, "body": body, "headers": dict(headers)})
        if self.fail and self.fail[2] > 0:
            self.fail[2] -= 1
            return self.fail[0], {"Retry-After": str(self.fail[1])}, b'{"error":"busy"}', url
        if self.redirect_to:
            return 200, {}, b"{}", self.redirect_to
        if path.endswith("/metadata.json"):
            ans = {"manufacturers": [{"name": "Fixture Motors", "abbrev": "FX"}], "certOrgs": [], "types": ["SU", "reload", "hybrid"],
                   "diameters": sorted({m["diameter"] for m in self.motors}), "impulseClasses": sorted({m["impulseClass"] for m in self.motors})}
        elif path.endswith("/search.json"):
            ms = [m for m in self.motors if body.get("impulseClass") in (None, m["impulseClass"])]
            crit = [{"name": k, "value": v, "matches": len(ms)} for k, v in body.items() if k != "availability"]
            if "hasDataFiles" in body or "dataUpdatedSince" in body:      # what the live API does with them
                for c in crit:
                    if c["name"] in ("hasDataFiles", "dataUpdatedSince"):
                        c["matches"] = 0
                ms = []
            ms = ms[: int(body.get("maxResults") or 20)]
            ans = {"criteria": crit, "matches": len(ms),
                   "results": [{k: v for k, v in m.items() if not k.startswith("_")} for m in ms]}
        elif path.endswith("/download.json"):
            res = []
            for mid in body.get("motorIds") or []:
                m = self.by_id.get(mid)
                if not m:
                    continue
                for j, f in enumerate(m["_files"]):
                    text = eng_text(m, f["points"]) if f["format"] == "RASP" else rse_text(m, f["points"])
                    sid = mid[:16] + f"{j:08x}"
                    k = int(mid[:8], 16) + j
                    ext = "eng" if f["format"] == "RASP" else "rse"
                    item = {"motorId": mid, "simfileId": sid, "format": f["format"], "source": SOURCES[k % 3],
                            "infoUrl": f"/simfiles/{sid}/", "dataUrl": f"/simfiles/{sid}/download/data.{ext}",
                            "source_url": f"http://{HOST}/simfiles/{sid}/"}
                    lic = LICENCES[k % 4]
                    if lic is not None:
                        item["license"] = lic
                    if body.get("data") in ("file", "both", None):
                        item["data"] = base64.b64encode(text.encode("utf-8")).decode("ascii")
                    if body.get("data") in ("samples", "both"):
                        item["samples"] = [{"time": 0.0, "thrust": 0.0}] + [{"time": t, "thrust": fv} for t, fv in f["points"]]
                    res.append(item)
            ans = {"results": res}
        else:
            return 404, {}, b'{"error":"no such action"}', url
        raw = json.dumps(ans).encode("utf-8")
        return 200, {"Content-Type": "application/json"}, raw, url


def is_fixture_text(text: str) -> bool:
    return LABEL in text

