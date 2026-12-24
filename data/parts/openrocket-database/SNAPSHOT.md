# openrocket-database snapshot (bundled, Apache-2.0)

Pinned copy of the OpenRocket parts database, the `orc/` folder of
https://github.com/openrocket/openrocket-database at commit c2e7c291c06b4a9c2ed7cf8179bc70856e8bfe64
(2026-10-10), with its `LICENSE` (Apache License 2.0) and `README.md`, copied on 2026-11-15 (T11;
PLAN C5 and 4.1, decided at G1).

- Every `.orc` file is byte-for-byte the upstream file: the authors' header comments are kept.
  `manifest.json` lists each file's SHA-256; verify_T11 D1 checks them.
- If a file is ever changed here, its header comment must say "Modified by" with what changed, and
  the file must be listed under `modified` in `manifest.json` (Apache-2.0 section 4(b)).
- The repository has no NOTICE file, so there is none to carry (docs/licences.md).
- The app reads these files as data (rocketstudio.design.presets). A user's own OpenRocket `.orc`
  files are read too; for the same manufacturer and part number the newer file wins (CERT-06).
- Upgrading the pin is a deliberate change: copy the new commit's files, update `manifest.json`, and
  re-run verify_T11.
