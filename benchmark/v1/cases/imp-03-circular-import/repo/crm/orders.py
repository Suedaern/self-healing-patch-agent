from crm.customers import display_name

ORDER_PREFIX = "ORD-"


def order_summary(order_id, customer):
    return f"{ORDER_PREFIX}{order_id} for {display_name(customer)}"
