def top_players(scores, n=3):
    ranked = sorted(scores.items(), key=lambda item: item[1])
    return [name for name, _ in ranked[:n]]
