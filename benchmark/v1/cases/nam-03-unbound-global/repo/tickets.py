_last_ticket = 0


def next_ticket():
    _last_ticket += 1
    return _last_ticket
