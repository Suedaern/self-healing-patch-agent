from timeutils.parse import parse_duration


def total_minutes(durations):
    return sum(parse_duration(d) for d in durations)
