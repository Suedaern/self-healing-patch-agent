_last_ticket = 0


def next_ticket():
    global _last_ticket
    _last_ticket += 1
    return _last_ticket
