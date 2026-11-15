def normalize_tags(tags):
    lowered = [w.lower() for tag in tags]
    return list(dict.fromkeys(lowered))
