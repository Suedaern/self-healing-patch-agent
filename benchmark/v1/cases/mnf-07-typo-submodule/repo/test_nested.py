from nested import flatten


def test_flatten():
    assert list(flatten([1, [2, [3, "ab"]], (4,)])) == [1, 2, 3, "ab", 4]
