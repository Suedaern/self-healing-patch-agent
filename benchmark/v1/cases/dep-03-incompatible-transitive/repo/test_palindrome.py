from palindrome import is_palindrome


def test_palindrome():
    assert is_palindrome("Never odd or even")
    assert not is_palindrome("pytest")
