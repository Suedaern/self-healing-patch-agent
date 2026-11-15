from slugger import slug


def test_slug():
    assert slug("Hello World") == "hello-world"


def test_custom_separator():
    assert slug("a b", "_") == "a_b"
