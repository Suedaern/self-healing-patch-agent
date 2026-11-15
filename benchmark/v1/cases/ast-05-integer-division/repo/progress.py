def completion_rate(done, total):
    if total == 0:
        return 0.0
    return round(done * 100 // total, 1)
