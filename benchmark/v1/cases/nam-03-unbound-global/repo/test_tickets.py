import tickets


def test_sequence():
    first = tickets.next_ticket()
    assert tickets.next_ticket() == first + 1
