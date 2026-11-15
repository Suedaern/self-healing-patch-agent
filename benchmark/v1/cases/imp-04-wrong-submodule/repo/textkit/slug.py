import re

from textkit.utils import collapse_spaces


def slugify(title):
    cleaned = re.sub(r"[^a-z0-9 ]", "", collapse_spaces(title).lower())
    return cleaned.replace(" ", "-")
