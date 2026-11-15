from geo.circle import circle_area, diameter


def test_area():
    assert circle_area(2) == 12.57


def test_diameter():
    assert diameter(2) == 4
