from geometry.rect import perimeter, rectangle_area


def test_area():
    assert rectangle_area(3, 4) == 12


def test_perimeter():
    assert perimeter(3, 4) == 14
