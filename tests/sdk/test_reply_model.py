import pytest
from pydantic import ValidationError

from jarvis.sdk.reply_model import ReplyModel


class Item(ReplyModel):
    """A reply item with a required field and defaulted ones."""

    text: str
    importance: int = 5
    refs: list[str] = []
    target: str | None = None


def test_a_null_takes_the_default_of_its_field():
    item = Item.model_validate(
        {"text": "A fact.", "importance": None, "refs": None, "target": None}
    )
    assert (item.importance, item.refs, item.target) == (5, [], None)


def test_a_written_value_is_kept_as_written():
    item = Item.model_validate({"text": "A fact.", "importance": 9, "refs": ["T-1"]})
    assert (item.importance, item.refs) == (9, ["T-1"])


def test_a_null_on_a_required_field_fails():
    with pytest.raises(ValidationError):
        Item.model_validate({"text": None})
