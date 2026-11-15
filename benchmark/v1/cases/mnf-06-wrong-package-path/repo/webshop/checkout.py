from webshop.utils.text import normalize


def receipt_line(name, price):
    return f"{normalize(name)}: {price:.2f}"
