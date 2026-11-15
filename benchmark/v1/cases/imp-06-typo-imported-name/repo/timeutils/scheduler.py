from timeutils.parse import parse_duraton


def total_minutes(durations):
    return sum(parse_duraton(d) for d in durations)
