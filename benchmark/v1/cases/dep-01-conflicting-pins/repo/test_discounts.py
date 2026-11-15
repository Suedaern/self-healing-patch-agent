from discounts import discount


def test_discounts():
    assert discount(80, 25) == 60.0
