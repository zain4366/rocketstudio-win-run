# rocketstudio.io

- **Purpose:** Project file read/write (canonical JSON, PLAN 8.12) and data-only importers: .ork, .orc (user's own install), .ric, .eng/.rse.
- **Feature IDs:** SH-03, SH-12 (T5); DES-13, CERT-06 (T11); SOL-10 (T8); MOT-02 (T10)
- **Built in:** T5 (`project_file.py`), T8, T10, T11
- `project_file.py`: `load`, `save` (atomic), `loads`, `dumps`. Save -> open -> save is byte-identical; invalid inputs never stop a save.
