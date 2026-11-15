from webshop.checkout import receipt_line


def test_receipt_line():
    assert receipt_line("green  apple", 1.5) == "Green Apple: 1.50"
