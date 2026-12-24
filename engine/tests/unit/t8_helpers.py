"""Shared helpers of the T8 solid motor tests."""

import os

import pytest

from rocketstudio.solid import fmm


def need_skfmm():
    """Skip without scikit-fmm, except when ROCKET_REQUIRE_SKFMM=1 (verify_T8 U1 on the laptop),
    where a missing scikit-fmm fails the test instead."""
    if fmm.have_skfmm():
        return
    if os.environ.get("ROCKET_REQUIRE_SKFMM") == "1":
        pytest.fail("scikit-fmm is required here (ROCKET_REQUIRE_SKFMM=1) but is not installed")
    pytest.skip("scikit-fmm not installed")
