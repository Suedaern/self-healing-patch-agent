import pytest

from thermo.convert import to_kelvin


def test_celsius():
    assert to_kelvin(0, "C") == pytest.approx(273.15)


def test_fahrenheit():
    assert to_kelvin(32, "F") == pytest.approx(273.15)
