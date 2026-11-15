from ulid import ULID

from jarvis.ids import new_id


def test_new_id_is_prefixed_ulid():
    prefix, _, body = new_id("T").partition("-")
    assert prefix == "T"
    assert str(ULID.from_str(body)) == body
