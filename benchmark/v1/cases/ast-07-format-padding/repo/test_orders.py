from orders import order_code


def test_order_code():
    assert order_code(7) == "ORD-0007"
    assert order_code(1234) == "ORD-1234"
