import pytest

from bank import BankAccount


def test_withdraw():
    account = BankAccount(100)
    account.withdraw(30)
    assert account.balance == 70


def test_overdraft():
    with pytest.raises(ValueError):
        BankAccount(10).withdraw(20)


def test_deposit():
    account = BankAccount()
    account.deposit(5)
    assert account.balance == 5
