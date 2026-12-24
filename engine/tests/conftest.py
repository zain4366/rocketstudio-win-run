"""Test configuration: make the engine package importable from the repo checkout."""

import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))


# Temporary folders for tests, made without pytest's tmp_path machinery.
#
# On the laptop (Windows, Python 3.12), folders pytest creates for tmp_path became unreadable to
# the next run: first %TEMP%\\pytest-of-<user>\\pytest-current, then build\\pytest-tmp
# ("[WinError 5] Access is denied", even for listing). pytest creates them with mode 0o700,
# which on Windows Python 3.12.4+ sets a restrictive access list. All tests passed, but the next
# run crashed while pytest cleaned up (T2 session 2, verify_T2 K9). This fixture replaces
# tmp_path with a plain folder (default mode) under build/test-tmp, removed after each test.
import shutil  # noqa: E402
import uuid  # noqa: E402

import pytest  # noqa: E402

TEST_TMP = ENGINE.parent / "build" / "test-tmp"


@pytest.fixture
def tmp_path():
    p = TEST_TMP / uuid.uuid4().hex
    p.mkdir(parents=True)
    yield p
    shutil.rmtree(p, ignore_errors=True)
