def display_name(customer):
    return f"{customer['first']} {customer['last']}"


def customer_orders(customer, orders):
    from crm.orders import ORDER_PREFIX

    return [f"{ORDER_PREFIX}{o}" for o in orders if o in customer["orders"]]
