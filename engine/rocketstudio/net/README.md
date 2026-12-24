# rocketstudio.net

The only module allowed to make network calls (ADR-003; downloader decisions in ADR-010).

- `core.py`: the Online data master switch (`OnlineSettings`, file `online_data.json` in the user's data
  folder, OFF unless it says `true`), the button grant (`grant_for_button`, called only by the
  Download route of `api/t10.py`), and `Client` (HTTPS only, the grant's hosts only, no redirects,
  >= 1.0 s between requests, 3 attempts with Retry-After, a local request log `logs/net_log.jsonl`).
- `transport.py`: the urllib transport (the only file that opens a connection off the machine) and
  the development fixture switch.
- `fixture.py`: generated motors in the ThrustCurve API's shape (not ThrustCurve data) for tests and
  the development sidecar; refused in the installed app.
- **Feature IDs:** SET-06, MOT-02; FLT-02 weather downloads later (T23) through the same grant.
