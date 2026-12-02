from text_utils import reverse_words


def test_basic():
    assert reverse_words("hello world") == "world hello"


def test_three_words():
    assert reverse_words("the quick fox") == "fox quick the"


def test_single_word():
    assert reverse_words("solo") == "solo"


def test_empty():
    assert reverse_words("") == ""


def test_collapses_multiple_spaces():
    assert reverse_words("a  b   c") == "c b a"
