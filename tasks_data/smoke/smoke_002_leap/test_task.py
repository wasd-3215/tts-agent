from calendar_utils import is_leap_year


def test_regular_leap():
    assert is_leap_year(2024) is True


def test_regular_non_leap():
    assert is_leap_year(2023) is False


def test_century_not_leap():
    assert is_leap_year(1900) is False
    assert is_leap_year(2100) is False


def test_century_leap():
    assert is_leap_year(2000) is True
    assert is_leap_year(1600) is True
