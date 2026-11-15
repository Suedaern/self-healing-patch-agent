from billing.tax import apply_tax


def compute_total(lines):
    subtotal = sum(price * qty for price, qty in lines)
    return apply_tax(subtotal)
