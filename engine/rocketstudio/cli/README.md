# rocketstudio.cli

- **Purpose:** Command-line interface; calls the same functions as the API, never the HTTP layer.
- **Feature IDs:** API-01, QA-01
- **Built in:** T5
- `python -m rocketstudio solve thermo project.rocketstudio` (also `solve all`), `status`, `modules`, `units parse|list`, `golden run|list`, `runs list|show|rerun`, `new`. `--json` on every command. Exit 0 ok, 1 a solve/check failed, 2 usage/file/pipeline error.
- Later tasks add commands with `register_command()` and an entry in `COMMAND_PROVIDERS`.
