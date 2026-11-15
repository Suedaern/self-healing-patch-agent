def total_units(items):
    return sum(qty for _, qty in items)


def restock(items, name, amount):
    return [(n, q + amount if n == name else q) for n, q in items]
