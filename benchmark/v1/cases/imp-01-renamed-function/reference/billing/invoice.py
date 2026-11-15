from billing.tax import add_tax


def compute_total(lines):
    subtotal = sum(price * qty for price, qty in lines)
    return add_tax(subtotal)
