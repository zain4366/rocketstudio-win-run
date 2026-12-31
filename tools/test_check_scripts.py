"""Every check script starts the way tools/verify_T<n>.ps1 starts it: python -I, which leaves the script's own folder off the import path."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
SCRIPTS = sorted(TOOLS.glob("verify_T*.py"), key=lambda p: (int(re.sub(r"\D", "", p.stem)), p.stem))          # T21a after T21


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.stem)
def test_a_check_script_loads_in_isolated_mode(script):
    r = subprocess.run([sys.executable, "-I", "-c", "import runpy, sys; runpy.run_path(sys.argv[1], run_name='loaded')", str(script)],
                       cwd=TOOLS.parent, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
