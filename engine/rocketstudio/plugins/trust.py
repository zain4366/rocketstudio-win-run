"""FLT-16: the plugins folder and what the user has trusted (ADR-025 decision 4).

`plugins.json` in the user's data folder: {"enabled": bool, "limit_s": number, "trusted": {file name: {"sha256", "trusted_utc"}}}. No file, an
unreadable one or anything but `"enabled": true` means OFF. Reading, listing and trusting never run a file: hooks, parameters and the
description come from the syntax tree.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import stat
import threading
from pathlib import Path
from typing import Any

from . import PluginError
from .api import HOOKS

FILE = "plugins.json"
FOLDER = "plugins"
OUTPUT = "plugins_output"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]{0,63}\.py")
MAX_BYTES = 1_000_000
LIMIT_S = 2.0
LIMIT_RANGE = (0.1, 60.0)
PARAMS_MAX = 40


def utc_now() -> str:
    from ..core.appinfo import utc_now as f
    return f()


def read(folder: str | Path, name: str) -> tuple[bytes, str]:
    """The file's bytes and their SHA-256, read once. Only an ordinary .py file directly in the folder."""
    folder = Path(folder)
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise PluginError("PLUGIN_NOT_PY", f"{str(name)[:80]!r} is not a plugin file", "a plugin is a .py file directly in the plugins folder, named with letters, "
                          "digits, - and _", "put the file itself into the plugins folder")
    p = folder / name
    try:
        st = os.lstat(p)
    except OSError:
        raise PluginError("PLUGIN_MISSING", f"there is no {name} in the plugins folder", "", "put the file into the plugins folder, or take it out of the flight") from None
    if not stat.S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        raise PluginError("PLUGIN_LINK", f"{name} is a link or a folder, not a file", "a link can point at a file you did not look at", "copy the file itself")
    if st.st_size > MAX_BYTES:
        raise PluginError("PLUGIN_TOO_LARGE", f"{name} is larger than {MAX_BYTES // 1000} kB", "", "a plugin is one small text file")
    data = p.read_bytes()
    return data, hashlib.sha256(data).hexdigest()


def _params(node: ast.AST) -> dict:
    v = ast.literal_eval(node)
    if not isinstance(v, dict) or len(v) > PARAMS_MAX:
        raise ValueError(f"PARAMS must be a dictionary of at most {PARAMS_MAX} plain values")
    return check_params(v)


def check_params(v: dict) -> dict:
    for k, x in v.items():
        if not (isinstance(k, str) and re.fullmatch(r"[A-Za-z_]\w{0,39}", k)):
            raise ValueError(f"parameter name {str(k)[:40]!r} is not a plain word")
        if isinstance(x, float) and not math.isfinite(x) or not (isinstance(x, (bool, int, float)) or isinstance(x, str) and len(x) <= 200):
            raise ValueError(f"parameter {k} must be a number, true/false or a short text")
    return dict(v)


def inspect(data: bytes) -> dict:
    """What a file says about itself, from its syntax tree only: {what, hooks, params, problem}."""
    out: dict[str, Any] = {"what": "", "hooks": [], "params": {}, "problem": None}
    try:
        tree = ast.parse(data.decode("utf-8-sig"))
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        out["problem"] = f"not readable as Python: {exc}"[:200]
        return out
    out["what"] = (ast.get_docstring(tree) or "").strip()[:2000]
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in HOOKS:
            n = len(node.args.posonlyargs) + len(node.args.args)
            if n != HOOKS[node.name]["args"] and node.args.vararg is None:
                out["problem"] = f"{node.name} takes {n} arguments; it is called as {HOOKS[node.name]['signature']}"
            if node.name not in out["hooks"]:
                out["hooks"].append(node.name)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PARAMS" for t in node.targets):
            try:
                out["params"] = _params(node.value)
            except (ValueError, TypeError, SyntaxError) as exc:
                out["problem"] = f"PARAMS: {exc}"[:200]
    if not out["hooks"] and not out["problem"]:
        out["problem"] = "no hook function in it: " + ", ".join(HOOKS)
    return out


class Store:
    """The switch, the limit and the trusted files of one user."""

    def __init__(self, user_dir: str | Path | None):
        self.root = Path(user_dir) if user_dir else None
        self._lock = threading.Lock()
        self._mem: dict[str, Any] = {}

    @property
    def folder(self) -> Path | None:
        return self.root / FOLDER if self.root else None

    @property
    def output(self) -> Path | None:
        return self.root / OUTPUT if self.root else None

    def _read(self) -> dict:
        if self.root is None:
            return dict(self._mem)
        try:
            d = json.loads((self.root / FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def _write(self, d: dict) -> None:
        if self.root is None:
            self._mem = d
            return
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / (FILE + ".tmp")
        tmp.write_text(json.dumps(d, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.root / FILE)

    # ------------------------------------------------------------------ settings
    def enabled(self) -> bool:
        return self._read().get("enabled") is True

    def limit(self) -> float:
        v = self._read().get("limit_s")
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and LIMIT_RANGE[0] <= v <= LIMIT_RANGE[1]
        return float(v) if ok else LIMIT_S

    def set_enabled(self, on: bool) -> None:
        if not isinstance(on, bool):
            raise PluginError("BAD_SETTING", "enabled must be true or false", field="enabled")
        with self._lock:
            d = self._read()
            d["enabled"] = on
            self._write(d)
        if on and self.folder:
            self.folder.mkdir(parents=True, exist_ok=True)

    def set_limit(self, s: Any) -> None:
        if isinstance(s, bool) or not isinstance(s, (int, float)) or not LIMIT_RANGE[0] <= s <= LIMIT_RANGE[1]:
            raise PluginError("BAD_LIMIT", f"the time limit is {LIMIT_RANGE[0]:g} to {LIMIT_RANGE[1]:g} s per call", field="limit_s")
        with self._lock:
            d = self._read()
            d["limit_s"] = float(s)
            self._write(d)

    # ------------------------------------------------------------------ trust
    def trusted(self) -> dict[str, dict]:
        t = self._read().get("trusted")
        return {k: v for k, v in t.items() if isinstance(v, dict)} if isinstance(t, dict) else {}

    def trust(self, name: str, sha256: str) -> None:
        """Trust the bytes the user has seen: `sha256` is the hash that was shown with the text; a file changed since then is refused."""
        if self.folder is None:
            raise PluginError("NO_FOLDER", "there is no data folder to keep plugins in")
        data, sha = read(self.folder, name)
        if sha != sha256:
            raise PluginError("PLUGIN_CHANGED", f"{name} has changed since you looked at it", "trust is given to exactly the text that was shown", "look at it again")
        info = inspect(data)
        if info["problem"]:
            raise PluginError("PLUGIN_BROKEN", f"{name}: {info['problem']}", fix="correct the file")
        with self._lock:
            d = self._read()
            t = d.get("trusted") if isinstance(d.get("trusted"), dict) else {}
            d["trusted"] = {**t, name: {"sha256": sha, "trusted_utc": utc_now()}}
            self._write(d)

    def untrust(self, name: str) -> bool:
        with self._lock:
            d = self._read()
            t = d.get("trusted") if isinstance(d.get("trusted"), dict) else {}
            had = t.pop(name, None) is not None
            d["trusted"] = t
            self._write(d)
        return had

    # ------------------------------------------------------------------ the folder
    def files(self) -> list[dict]:
        """Every .py file in the folder: {name, sha256, state: trusted | changed | not_trusted | refused, what, hooks, params, problem}."""
        f = self.folder
        if f is None or not f.is_dir():
            return []
        t, out = self.trusted(), []
        for p in sorted(f.iterdir(), key=lambda q: q.name.lower())[:500]:
            if p.suffix.lower() != ".py":
                continue
            try:
                data, sha = read(f, p.name)
            except (PluginError, OSError) as exc:
                out.append({"name": p.name, "sha256": None, "state": "refused", "what": "", "hooks": [], "params": {}, "problem": getattr(exc, "message", str(exc))})
                continue
            was = (t.get(p.name) or {}).get("sha256")
            out.append({"name": p.name, "sha256": sha, "state": "trusted" if was == sha else "changed" if was else "not_trusted", **inspect(data)})
        return out

    def text(self, name: str) -> dict:
        data, sha = read(self.folder or Path("."), name)
        return {"name": name, "sha256": sha, "text": data.decode("utf-8", "replace"), **inspect(data)}

    def copy_examples(self) -> list[str]:
        """Put the example plugins into the folder; an existing file is never overwritten, and none is trusted by it."""
        if self.folder is None:
            raise PluginError("NO_FOLDER", "there is no data folder to keep plugins in")
        self.folder.mkdir(parents=True, exist_ok=True)
        done = []
        for src in examples():
            dst = self.folder / src.name
            if not dst.exists():
                dst.write_bytes(src.read_bytes())
                done.append(src.name)
        return done

    def config(self) -> dict:
        """What a process needs to run the user's plugins (host.permit), as plain JSON."""
        return {"enabled": self.enabled(), "folder": str(self.folder) if self.folder else None, "output": str(self.output) if self.output else None,
                "limit_s": self.limit(), "trusted": {k: v.get("sha256") for k, v in self.trusted().items()}}


def examples() -> list[Path]:
    from ..core.appinfo import data_dir
    return sorted((data_dir() / "plugins").glob("*.py"))
