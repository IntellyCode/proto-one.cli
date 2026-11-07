from ulid import ULID

from jarvis.ids import new_id


def test_new_id_is_prefixed_ulid():
    prefix, _, body = new_id("T").partition("-")
    assert prefix == "T"
    assert str(ULID.from_str(body)) == body


def test_new_ids_are_unique():
    assert len({new_id("M") for _ in range(1000)}) == 1000
