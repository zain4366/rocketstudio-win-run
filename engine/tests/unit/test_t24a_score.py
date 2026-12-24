"""T24a (CERT-08): the Rocketry Challenge's score, what an altimeter shows, the spread of the score."""

import itertools
import math
import random

import pytest

import t24a_helpers as H
from rocketstudio.cert import CertError, arc
from rocketstudio.flight import environment

L = H.limits()


@pytest.mark.parametrize("reading, times, goal, points", [
    (800, [38.5, 38.5], 800, 0.0), (812, [36.5, 36.5], 800, 14.0), (795, [38.6], 800, 5.0), (842, [36.0], 800, 46.0), (812, [41.5], 800, 18.0), (800, [36.99, 36.99], 800, 0.04),
    (800, [40.01, 40.02], 800, 0.08), (800, [36.0, None], 800, 4.0), (815, [40.0, 40.0], 825, 10.0)])
def test_a_flight_is_scored_as_the_rules_say(reading, times, goal, points):
    s = arc.score(reading, times, goal, L)
    assert s["points"] == points and s["why"] == "" and s["points"] == pytest.approx(s["altitude_points"] + s["time_points"], abs=1e-12)


@pytest.mark.parametrize("reading, times, eggs, why", [(None, [38, 38], True, "altimeter"), (800, [None, None], True, "stopwatch"), (800, [], True, "stopwatch"), (800, [38, 38], False, "broken"), (math.nan, [38], True, "altimeter")])
def test_a_flight_that_does_not_count_has_no_score_but_a_reason(reading, times, eggs, why):
    s = arc.score(reading, times, 800, L, eggs)
    assert s["points"] is None and why in s["why"]


def test_binary_fractions_do_not_move_a_score():
    """0.1 + 0.2 is not 0.3 for a computer; for the rules it is."""
    assert arc.score(800, [40.1, 40.2], 800, L)["points"] == 0.6           # the mean is 40.15 s
    assert arc.score(800, [36.995, 36.995], 800, L)["points"] == 0.0       # half a hundredth up: 37.00 s


def test_best_two_need_two():
    assert arc.best([46.0, 14.0, 5.0], 2) == 19.0 and arc.best([14.0, None], 2) is None and arc.best([], 2) is None


@pytest.mark.parametrize("flown, counted", [(3, 2), (3, 1), (3, 3), (2, 2), (4, 2)])
def test_expected_best_equals_every_draw(flown, counted):
    pts = [random.Random(4).uniform(0, 80) for _ in range(6)]
    every = [sum(sorted(x)[:counted]) for x in itertools.product(pts, repeat=flown)]
    assert arc.expected_best(pts, flown, counted) == pytest.approx(math.fsum(every) / len(every), rel=1e-12)


def test_expected_best_of_nothing():
    assert arc.expected_best([], 3, 2) is None and arc.expected_best([1.0], 2, 3) is None and arc.expected_best([7.0], 3, 2) == pytest.approx(14.0)


def test_an_altimeter_shows_whole_feet_and_less_on_a_warm_day():
    def day(c, z0=0.0):
        t0 = 273.15 + c + 0.0065 * z0
        rows = [{"altitude_asl_m": float(z), "pressure_Pa": 101325.0 * ((t0 - 0.0065 * z) / t0) ** (0.034163195 / 0.0065), "temperature_K": t0 - 0.0065 * z} for z in range(0, 5001, 100)]
        return environment.resolve({"site": {"elevation_m": z0}, "atmosphere": {"model": "custom", "rows": rows}})
    agl = 800 * arc.FT
    cold, standard, warm = (arc.reading_ft(day(c), agl) for c in (-5, 15, 35))
    assert warm < standard < cold and standard == 800.0 and all(x.is_integer() for x in (cold, warm))
    assert abs(warm - 800 * 288.15 / 308.15) <= 1.0                         # the handbook's formula
    assert arc.reading_ft(environment.resolve(H.env(elevation_m=1500.0)), agl) == 800.0      # the standard day at any field


def test_distribution_counts_what_it_says():
    rows = [(800.0, 38.0), (810.0, 36.0), (790.0, 41.0), (805.0, 40.0)]
    d = arc.distribution(rows, 800.0, L)
    assert [r[2] for r in d["runs"]] == [0.0, 14.0, 14.0, 5.0] and d["n"] == 4 and d["points"]["mean"] == 33.0 / 4
    assert (d["in_time"], d["too_short"], d["too_long"], d["too_low"]) == (0.5, 0.25, 0.25, 0.25) and d["best"]["flown"] == 3
    assert sum(d["histogram"]["counts"]) == 4


def test_a_long_monte_carlo_is_thinned_for_the_page_only():
    rows = [(800.0 + i % 40, 38.0) for i in range(5000)]
    d = arc.distribution(rows, 800.0, L)
    assert d["n"] == 5000 and len(d["runs"]) <= arc.POINTS_SHOWN and d["points"]["n"] == 5000


def test_the_rules_file_names_its_source(tmp_path):
    r = arc.load()
    assert r["source"]["year"] == 2027 and r["source"]["url"].startswith("https://www.rocketrychallenge.org/") and all(x["section"] for x in r["rules"])
    bad = tmp_path / "arc_rules.json"
    bad.write_text('{"source": {"year": 2027}, "rules": []}', encoding="utf-8")
    with pytest.raises(CertError) as e:
        arc.load(bad)
    assert e.value.code == "RULES_INCOMPLETE"
    with pytest.raises(CertError):
        arc.load(tmp_path / "none.json")
