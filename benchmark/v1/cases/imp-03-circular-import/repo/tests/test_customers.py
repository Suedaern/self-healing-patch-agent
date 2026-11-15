from crm.customers import customer_orders

CUSTOMER = {"first": "Grace", "last": "Hopper", "orders": [7]}


def test_customer_orders():
    assert customer_orders(CUSTOMER, [7, 8]) == ["ORD-7"]
