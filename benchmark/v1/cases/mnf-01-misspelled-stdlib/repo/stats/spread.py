import maths


def std_dev(values):
    mean = sum(values) / len(values)
    return maths.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
