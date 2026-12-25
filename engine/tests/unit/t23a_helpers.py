"""Shared helpers for the T23a tests: the made-up motor library of tools/t23a/motors.py, the shipped examples as solved cases, and a running sidecar
with one of them open."""

from __future__ import annotations

import sys
import time
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.append(str(ROOT / "tools" / "t23a"))          # after the others: their tests import tools of their own by short names

import motors as made_up  # noqa: E402, F401

EXAMPLES = ROOT / "examples"
PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def text(name: str) -> str:
    return (EXAMPLES / f"{name}.rocketstudio").read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def case(name: str, recovery: bool = False) -> dict:
    """An example solved up to its flight (not to be changed by a test: copy it)."""
    from rocketstudio.flight import case as C
    from rocketstudio.io import project_file
    return C.of_project(project_file.loads(text(name)), recovery)


@lru_cache(maxsize=None)
def library() -> tuple:
    return made_up.records()


def ok(port, method, path, body=None):
    from t6_helpers import req
    st, out = req(port, method, path, body)
    assert st in (200, 202), (path, st, out)
    return out


def refused(port, method, path, body=None):
    from t6_helpers import req
    st, out = req(port, method, path, body)
    assert 400 <= st < 500, (path, st, out)
    return out


def job(port, path, body=None, timeout_s: float = 120.0) -> dict:
    j, end = ok(port, "POST", path, body or {}), time.monotonic() + timeout_s
    while time.monotonic() < end:
        s = ok(port, "GET", f"/v1/jobs/{j['job_id']}")
        if s["state"] in ("done", "failed", "cancelled"):
            return s
        time.sleep(0.03)
    raise AssertionError(f"{path} did not finish")


def open_example(tmp_path, name: str, engines=None):
    """(httpd, sidecar) with an example open and the made-up library in place."""
    from t6_helpers import start
    from test_api_flight_t15 import FlightDown
    made_up.install(tmp_path / "user")
    httpd, sc, _ = start(tmp_path, engines=engines or FlightDown())
    sc.session.open_text(text(name), f"{name}.rocketstudio")
    return httpd, sc
