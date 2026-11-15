from textkit.utils import slugify


def make_url(title):
    return f"/posts/{slugify(title)}"
