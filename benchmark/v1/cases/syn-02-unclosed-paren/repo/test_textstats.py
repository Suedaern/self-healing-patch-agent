from textstats import longest_word, word_count


def test_word_count():
    assert word_count("a quick brown fox") == 4


def test_longest_word():
    assert longest_word("a quick brown fox") == "quick"
