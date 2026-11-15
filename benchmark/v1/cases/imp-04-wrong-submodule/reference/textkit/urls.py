from textkit.slug import slugify


def make_url(title):
    return f"/posts/{slugify(title)}"
