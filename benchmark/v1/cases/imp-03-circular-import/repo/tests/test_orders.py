from crm.orders import order_summary

CUSTOMER = {"first": "Grace", "last": "Hopper", "orders": [7]}


def test_summary():
    assert order_summary(7, CUSTOMER) == "ORD-7 for Grace Hopper"
