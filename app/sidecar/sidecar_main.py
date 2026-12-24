"""PyInstaller entry script of the sidecar (ADR-007): the same code as `python -m rocketstudio.api`."""

import sys

from rocketstudio.api.main import main

if __name__ == "__main__":
    sys.exit(main())
