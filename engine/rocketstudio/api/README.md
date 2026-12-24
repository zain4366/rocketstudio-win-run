# rocketstudio.api

- **Purpose:** Sidecar HTTP API on 127.0.0.1 with per-launch token; routes /v1/<module>/<action>; jobs over WebSocket (T5).
- **T2 (ADR-007):** `server.py` (stdlib HTTP, token cookie, Host check, CSP, routes), `engines.py` (one worker process per engine, line protocol, crash/timeout restart), `worker.py` (thermo = CEA, flight = RocketPy, echo test engines), `winproc.py` (Job Object check, parent watchdog), `paths.py` (dev vs frozen layout), `selfcheck.py` (`--selfcheck`, headless).
- **Run in development:** `python -m rocketstudio.api` from `engine/` (prints a URL with a dev token).
