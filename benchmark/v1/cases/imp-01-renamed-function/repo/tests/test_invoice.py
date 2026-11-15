from billing.invoice import compute_total


def test_total_includes_vat():
    assert compute_total([(10.0, 2), (5.0, 1)]) == 29.5


def test_empty_invoice():
    assert compute_total([]) == 0
