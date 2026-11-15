from mathutil.mid import midpoint


def test_midpoint():
    assert midpoint(2, 6) == 4
    assert midpoint(-1, 1) == 0
