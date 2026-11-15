import pytest

from units.distance import km_to_miles, miles_to_km


def test_miles_to_km():
    assert miles_to_km(1) == pytest.approx(1.609344, rel=1e-6)


def test_km_to_miles():
    assert km_to_miles(1.609344) == pytest.approx(1.0, rel=1e-6)
