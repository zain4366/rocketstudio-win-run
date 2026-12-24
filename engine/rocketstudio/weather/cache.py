"""Downloaded weather and terrain in the user's data folder: <data folder>/cache/weather/<id>.json (one profile or terrain point each) and
cache/terrain/<tile>.<number>.{head,tile} (the terrain tile's own bytes, so that other points on it need no network).

The files carry a checksum; a damaged one is reported and never used. Nothing here is read by a flight (profile.py)."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from . import WeatherError, geotiff
from .sources import tile_name

ID = re.compile(r"[a-z0-9]{3,10}_[A-Za-z0-9_.+-]{1,80}")
KEEP = 200


class Cache:
    def __init__(self, folder: str | Path | None):
        self.root = Path(folder) / "cache" if folder else None

    def _need(self) -> Path:
        if self.root is None:
            raise WeatherError("NO_DATA_FOLDER", "there is no data folder to keep the downloaded files in", status=409)
        return self.root

    @staticmethod
    def _digest(doc: dict[str, Any]) -> str:
        return hashlib.sha256(json.dumps({k: v for k, v in doc.items() if k != "sha256"}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    @staticmethod
    def _write(p: Path, raw: bytes) -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, p)

    def store(self, doc: dict[str, Any]) -> dict[str, Any]:
        root = self._need()
        head, raw = doc.pop("_head", None), doc.pop("_raw", None)
        if raw is not None:
            stem = root / "terrain" / f"{doc['tile']['name']}.{doc['tile']['number']}"
            self._write(stem.with_name(stem.name + ".head"), head)
            self._write(stem.with_name(stem.name + ".tile"), raw)
            doc["tile"]["sha256"] = hashlib.sha256(raw).hexdigest()
        when = re.sub(r"[^0-9T]", "", doc.get("valid_utc") or "")
        doc["id"] = f"{doc['source']}_{when + '_' if when else ''}{doc['lat']:.4f}_{doc['lon']:.4f}"
        doc["sha256"] = self._digest(doc)
        self._write(root / "weather" / f"{doc['id']}.json", json.dumps(doc, indent=1, sort_keys=True).encode("utf-8"))
        old = sorted((root / "weather").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]
        for p in old:
            p.unlink(missing_ok=True)
        return doc

    def load(self, ident: Any) -> dict[str, Any]:
        root = self._need()
        if not isinstance(ident, str) or not ID.fullmatch(ident) or ".." in ident:
            raise WeatherError("UNKNOWN_PROFILE", "no such download", field="id", status=404)
        try:
            doc = json.loads((root / "weather" / f"{ident}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise WeatherError("UNKNOWN_PROFILE", "this download is no longer there", fix="download it again", field="id", status=404) from None
        except (OSError, ValueError):
            doc = None
        if not isinstance(doc, dict) or doc.get("sha256") != self._digest(doc):
            raise WeatherError("DAMAGED", "this downloaded file is damaged", fix="download it again", field="id", status=422)
        return doc

    def entries(self) -> list[dict[str, Any]]:
        if self.root is None or not (self.root / "weather").is_dir():
            return []
        out = []
        for p in sorted((self.root / "weather").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                d = self.load(p.stem)
            except WeatherError as exc:
                out.append({"id": p.stem, "error": exc.message})
                continue
            out.append({k: d.get(k) for k in ("id", "source", "title", "valid_utc", "run_utc", "forecast_h", "lat", "lon", "grid", "elevation_m", "downloaded_utc", "licence")}
                       | {"levels": len(d.get("levels") or [])})
        return out

    def remove(self, ident: str | None = None) -> int:
        """One download, or all of them with the terrain tiles."""
        root, n = self._need(), 0
        if ident is not None:
            self.load(ident) if not (root / "weather" / f"{ident}.json").exists() or not ID.fullmatch(ident) else None
            (root / "weather" / f"{ident}.json").unlink(missing_ok=True)
            return 1
        for sub, pat in (("weather", "*.json"), ("terrain", "*.head"), ("terrain", "*.tile")):
            for p in (root / sub).glob(pat) if (root / sub).is_dir() else ():
                p.unlink(missing_ok=True)
                n += 1
        return n

    def summary(self) -> dict[str, dict[str, Any]]:
        """{source: {files, bytes, last_download_utc}} of what lies here (Settings, Online data; T25, SET-06)."""
        out: dict[str, dict[str, Any]] = {}
        if self.root is None:
            return out
        tiles = [p for p in (self.root / "terrain").glob("*.*") if p.suffix in (".head", ".tile")] if (self.root / "terrain").is_dir() else []
        for e in self.entries():
            src = str(e.get("source") or str(e["id"]).split("_")[0])
            r = out.setdefault(src, {"files": 0, "bytes": sum(p.stat().st_size for p in tiles) if src == "terrain" else 0, "last_download_utc": None})
            r["files"] += 1
            r["bytes"] += (self.root / "weather" / f"{e['id']}.json").stat().st_size
            r["last_download_utc"] = max(filter(None, (r["last_download_utc"], e.get("downloaded_utc"))), default=None)
        return out

    def elevation(self, lat: float, lon: float) -> float | None:
        """The terrain height from a tile that is already on this computer; None when it is not."""
        if self.root is None:
            return None
        for hd in (self.root / "terrain").glob(f"{tile_name(lat, lon)}.*.head") if (self.root / "terrain").is_dir() else ():
            try:
                h = geotiff.header(hd.read_bytes())
                k, r, c, _, _ = h.locate(lat, lon)
                t = hd.with_name(f"{hd.name.rsplit('.', 2)[0]}.{k}.tile")
                return float(geotiff.decode(h, t.read_bytes())[r, c]) if t.is_file() else None
            except (OSError, WeatherError):
                return None
        return None
