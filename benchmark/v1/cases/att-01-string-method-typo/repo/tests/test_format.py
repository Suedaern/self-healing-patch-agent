from news.format import byline, headline


def test_headline():
    assert headline(" big news ") == "BIG NEWS!"


def test_byline():
    assert byline(" Ada ") == "by Ada"
