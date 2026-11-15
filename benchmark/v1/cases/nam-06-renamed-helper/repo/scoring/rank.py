def normalize(value, maximum):
    return value / maximum if maximum else 0.0


def score(points, maximum=100):
    return round(normalise(points, maximum), 3)
