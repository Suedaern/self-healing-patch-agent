from cart import cart_total


def test_cart_total():
    assert cart_total([(2, 3), (1, 4)]) == 10
