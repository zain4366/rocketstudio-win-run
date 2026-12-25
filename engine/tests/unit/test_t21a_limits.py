"""T21a, SET-09: the core Mach limits are safety settings that the solid motor pages read; the flight checks never see them."""

from __future__ import annotations

import pytest

from rocketstudio.recovery import limits


def test_defaults_and_their_source():
    assert limits.resolve_solid(None) == {"core_mach": {"enabled": True, "warn_above": 0.5, "strong_above": 0.7}}
    assert limits.all_defaults()["core_mach"] == limits.SOLID_DEFAULTS["core_mach"]
    assert "core_mach" in limits.all_titles()


def test_the_flight_checks_do_not_get_a_solid_limit():
    assert "core_mach" not in limits.resolve(None) and "core_mach" not in limits.resolve({"core_mach": {"warn_above": 0.4}})


def test_only_what_differs_is_stored():
    a = limits.merge(None, {"core_mach": {"warn_above": 0.4}})
    assert a == {"core_mach": {"warn_above": 0.4}}
    assert not limits.merge(a, {"core_mach": {"warn_above": 0.5}})
    assert limits.resolve_solid(a)["core_mach"]["strong_above"] == 0.7


@pytest.mark.parametrize("patch", [{"warn_above": 1.2}, {"strong_above": -0.1}, {"warn_above": 0.8}, {"strong_above": 0.3}, {"warn_above": "x"}, {"nothing": 1}])
def test_bad_values_are_refused(patch):
    with pytest.raises(Exception) as e:                               # noqa: B017 - the module's own error, checked by its text
        limits.merge(None, {"core_mach": patch})
    assert "core_mach" in str(getattr(e.value, "field", "")) + str(e.value) + str(getattr(e.value, "message", ""))


def test_a_flight_limit_and_a_solid_limit_live_side_by_side():
    a = limits.merge({"rail_exit": {"min_m_s": 18.0}}, {"core_mach": {"enabled": False}})
    assert limits.resolve(a)["rail_exit"]["min_m_s"] == 18.0 and limits.resolve_solid(a)["core_mach"]["enabled"] is False
