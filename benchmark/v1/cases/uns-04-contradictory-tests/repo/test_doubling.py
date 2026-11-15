from doubling import double


def test_double():
    assert double(2) == 4


def test_double_wrong_expectation():
    assert double(2) == 5
