from progress import completion_rate


def test_fractional_rate():
    assert completion_rate(1, 3) == 33.3


def test_empty():
    assert completion_rate(0, 0) == 0.0
