import math

from shapes import Circle, Square


def test_square():
    assert Square(3).area() == 9


def test_circle():
    assert Circle(1).area() == math.pi
