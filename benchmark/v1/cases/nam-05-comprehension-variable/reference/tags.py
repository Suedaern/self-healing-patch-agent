def normalize_tags(tags):
    lowered = [tag.lower() for tag in tags]
    return list(dict.fromkeys(lowered))
