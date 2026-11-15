from stats.spread import std_dev


def test_std_dev():
    assert std_dev([2, 4, 4, 4, 5, 5, 7, 9]) == 2.0
