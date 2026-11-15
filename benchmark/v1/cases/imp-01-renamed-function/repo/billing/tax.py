VAT = 0.18


def add_tax(amount):
    return round(amount * (1 + VAT), 2)
