from textkit.urls import make_url


def test_make_url():
    assert make_url("Hello,  World!") == "/posts/hello-world"
