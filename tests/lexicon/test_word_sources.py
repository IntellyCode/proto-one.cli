import json
from pathlib import Path

import pytest

from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.lexicon.word_sources import dictionary_keys, vocabulary_keys


@pytest.fixture(autouse=True)
def empty_caches():
    """Starts each test with both caches empty and leaves them empty."""
    dictionary_keys.cache_clear()
    vocabulary_keys.cache_clear()
    yield
    dictionary_keys.cache_clear()
    vocabulary_keys.cache_clear()


def test_dictionary_keys_hold_lower_case_entries_only(tmp_path: Path):
    path = tmp_path / "words"
    path.write_text("apple\nBoston\npear\n")
    assert dictionary_keys(path) == {
        PhoneticKey.spelling("apple"),
        PhoneticKey.spelling("pear"),
    }


def test_dictionary_keys_read_the_file_once(tmp_path: Path):
    path = tmp_path / "words"
    path.write_text("apple\n")
    first = dictionary_keys(path)
    second = dictionary_keys(path)
    path.write_text("plum\n")
    third = dictionary_keys(path)
    assert second == first
    assert third == first


def test_vocabulary_keys_take_whole_word_pieces_of_two_letters_or_more(tmp_path: Path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"joint": {"vocabulary": ["▁the", "▁a", "ing", "▁knight"]}}))
    assert vocabulary_keys(path) == {
        PhoneticKey.spelling("the"),
        PhoneticKey.spelling("knight"),
    }
