import pytest

from jarvis.tools.args import Args


class Page(Args):
    """A page."""

    n: int = 20
    seconds: float = 1.0


def test_an_integer_field_takes_a_whole_number_written_with_a_point():
    page = Page.read({"n": 5.0, "seconds": 2})
    assert (page.n, page.seconds) == (5, 2.0)


def test_an_integer_field_refuses_a_fraction_by_name():
    with pytest.raises(ValueError, match="`n`"):
        Page.read({"n": 5.5})
